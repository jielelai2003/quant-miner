"""Run stricter second-round research for top 50-factor-study candidates."""

from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from qm.data_store import DataStore
from qm.research.universe import build_daily_universe
from tools.run_fifty_factor_study import (
    _available_end,
    _evaluate_wide_factor,
    _round_numeric,
    _simple_markdown_table,
    _t_stat,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="data/lake")
    parser.add_argument("--module", default="factors.fifty_alpha")
    parser.add_argument("--ranking", default="data/lake/gold/fifty_factor_study/fifty_alpha_current_data/horizon=5/ranking.csv")
    parser.add_argument("--start", default="2021-01-01")
    parser.add_argument("--test-end", default="2023-12-31")
    parser.add_argument("--validation-start", default="2024-01-01")
    parser.add_argument("--validation-end")
    parser.add_argument("--horizon", type=int, default=5)
    parser.add_argument("--top-n", type=int, default=20)
    parser.add_argument("--quantile", type=float, default=0.2)
    parser.add_argument("--cost-bps", type=float, default=5.0)
    parser.add_argument("--out-dir", default="data/lake/gold/strict_factor_research")
    parser.add_argument("--name", default="fifty_alpha_top20_strict")
    return parser.parse_args()


def _load_factor_module(module_name: str):
    if module_name.endswith(".py") or "\\" in module_name or "/" in module_name:
        module_path = Path(module_name)
        if not module_path.exists():
            raise FileNotFoundError(module_path)
        module_import = ".".join(module_path.with_suffix("").parts)
    else:
        module_import = module_name
    return importlib.import_module(module_import)


def _wide_to_rank_matrix(factors: dict[str, pd.DataFrame], start: str, end: str) -> pd.DataFrame:
    pieces = []
    start_ts = pd.Timestamp(start)
    end_ts = pd.Timestamp(end)
    for factor, wide in factors.items():
        sliced = wide.loc[(wide.index >= start_ts) & (wide.index <= end_ts)]
        piece = sliced.rank(axis=1, pct=True).stack(future_stack=True).rename(factor)
        pieces.append(piece)
    return pd.concat(pieces, axis=1) if pieces else pd.DataFrame()


def _correlation_outputs(factors: dict[str, pd.DataFrame], start: str, end: str, threshold: float = 0.80) -> tuple[pd.DataFrame, pd.DataFrame]:
    matrix = _wide_to_rank_matrix(factors, start, end)
    if matrix.empty or len(matrix.columns) < 2:
        return pd.DataFrame(), pd.DataFrame()
    corr = matrix.corr(min_periods=60)
    corr_table = corr.reset_index().rename(columns={"index": "factor"})
    pairs = []
    columns = list(corr.columns)
    for left_index, left in enumerate(columns):
        for right in columns[left_index + 1 :]:
            value = corr.loc[left, right]
            if pd.notna(value) and abs(value) >= threshold:
                pairs.append({"factor_left": left, "factor_right": right, "rank_corr": value, "abs_rank_corr": abs(value)})
    redundancy = pd.DataFrame(pairs)
    if not redundancy.empty:
        redundancy = redundancy.sort_values("abs_rank_corr", ascending=False).reset_index(drop=True)
    return corr_table, redundancy


def _direction_adjust(wide: pd.DataFrame, rank_ic_mean: float) -> tuple[pd.DataFrame, str]:
    if pd.notna(rank_ic_mean) and rank_ic_mean < 0:
        return -wide, "long_low_original"
    return wide, "long_high_original"


def _neutralize_size_industry(
    wide: pd.DataFrame,
    log_size: pd.DataFrame,
    industry: pd.Series,
    start: str,
    end: str,
) -> pd.DataFrame:
    start_ts = pd.Timestamp(start)
    end_ts = pd.Timestamp(end)
    frame = wide.loc[(wide.index >= start_ts) & (wide.index <= end_ts)]
    size = log_size.reindex(index=frame.index, columns=frame.columns)
    industry = industry.reindex(frame.columns).fillna("UNKNOWN")
    out_rows = []
    for date_value in frame.index:
        y = frame.loc[date_value]
        s = size.loc[date_value]
        valid = y.notna() & s.notna()
        if valid.sum() < 80:
            out_rows.append(pd.Series(np.nan, index=frame.columns, name=date_value))
            continue
        yv = y[valid].astype("float64")
        x = pd.DataFrame({"log_total_mv": s[valid].astype("float64")}, index=yv.index)
        dummies = pd.get_dummies(industry.loc[yv.index], dtype="float64")
        if dummies.shape[1] > 1:
            dummies = dummies.iloc[:, 1:]
            x = pd.concat([x, dummies], axis=1)
        x.insert(0, "intercept", 1.0)
        beta, *_ = np.linalg.lstsq(x.to_numpy(dtype="float64"), yv.to_numpy(dtype="float64"), rcond=None)
        residual = yv - x.to_numpy(dtype="float64") @ beta
        row = pd.Series(np.nan, index=frame.columns, name=date_value, dtype="float64")
        row.loc[yv.index] = residual
        out_rows.append(row)
    return pd.DataFrame(out_rows)


def _backtest_wide(
    factor: pd.DataFrame,
    close: pd.DataFrame,
    universe: pd.DataFrame,
    start: str,
    end: str,
    quantile: float,
    cost_bps: float,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    start_ts = pd.Timestamp(start)
    end_ts = pd.Timestamp(end)
    factor = factor.loc[(factor.index >= start_ts) & (factor.index <= end_ts)]
    next_return = close.shift(-1) / close - 1.0
    next_return = next_return.reindex(index=factor.index, columns=factor.columns)
    if not universe.empty:
        uni = universe[universe["in_universe"]].copy()
        uni["date"] = pd.to_datetime(uni["date"])
        uni["flag"] = True
        uni_wide = (
            uni.pivot(index="date", columns="asset", values="flag")
            .reindex(index=factor.index, columns=factor.columns)
            == True
        )
        factor = factor.where(uni_wide)
    rows = []
    prev_weights: pd.Series | None = None
    for date_value in factor.index:
        signal = factor.loc[date_value]
        ret = next_return.loc[date_value]
        valid = signal.notna() & ret.notna()
        if valid.sum() < 100 or signal[valid].nunique() < 5:
            continue
        ranks = signal[valid].rank(pct=True)
        longs = ranks[ranks >= 1.0 - quantile].index
        shorts = ranks[ranks <= quantile].index
        if len(longs) == 0 or len(shorts) == 0:
            continue
        weights = pd.Series(0.0, index=signal[valid].index)
        weights.loc[longs] = 0.5 / len(longs)
        weights.loc[shorts] = -0.5 / len(shorts)
        gross = (weights * ret.loc[weights.index]).sum()
        turnover = 1.0
        if prev_weights is not None:
            aligned = pd.concat([prev_weights.rename("prev"), weights.rename("current")], axis=1).fillna(0.0)
            turnover = (aligned["current"] - aligned["prev"]).abs().sum()
        prev_weights = weights
        cost = turnover * cost_bps / 10000.0
        rows.append(
            {
                "date": date_value,
                "portfolio_return": gross - cost,
                "gross_return": gross,
                "cost": cost,
                "turnover": turnover,
                "long_count": len(longs),
                "short_count": len(shorts),
            }
        )
    daily = pd.DataFrame(rows)
    if daily.empty:
        return daily, pd.DataFrame()
    daily["equity"] = (1.0 + daily["portfolio_return"].fillna(0.0)).cumprod()
    returns = daily["portfolio_return"].dropna()
    gross = daily["gross_return"].dropna()
    years = len(returns) / 252.0
    total_return = daily["equity"].iloc[-1] - 1.0
    annual_return = (1.0 + total_return) ** (1.0 / years) - 1.0 if years > 0 else np.nan
    gross_total = (1.0 + gross.fillna(0.0)).prod() - 1.0
    gross_annual = (1.0 + gross_total) ** (1.0 / years) - 1.0 if years > 0 else np.nan
    annual_vol = returns.std() * np.sqrt(252)
    drawdown = daily["equity"] / daily["equity"].cummax() - 1.0
    summary = pd.DataFrame(
        [
            {
                "days": len(returns),
                "total_return": total_return,
                "gross_total_return": gross_total,
                "annual_return": annual_return,
                "gross_annual_return": gross_annual,
                "annual_vol": annual_vol,
                "sharpe": annual_return / annual_vol if pd.notna(annual_vol) and annual_vol else np.nan,
                "max_drawdown": drawdown.min(),
                "calmar": annual_return / abs(drawdown.min()) if pd.notna(drawdown.min()) and drawdown.min() else np.nan,
                "daily_return_t": _t_stat(returns),
                "win_rate": (returns > 0).mean(),
                "avg_turnover": daily["turnover"].mean(),
                "cost_drag_annual": daily["cost"].mean() * 252,
                "avg_long_count": daily["long_count"].mean(),
                "avg_short_count": daily["short_count"].mean(),
            }
        ]
    )
    return daily, summary


def _size_exposure(factor: pd.DataFrame, log_size: pd.DataFrame, start: str, end: str) -> tuple[float, float]:
    start_ts = pd.Timestamp(start)
    end_ts = pd.Timestamp(end)
    factor = factor.loc[(factor.index >= start_ts) & (factor.index <= end_ts)]
    size = log_size.reindex(index=factor.index, columns=factor.columns)
    corrs = factor.rank(axis=1, pct=True).corrwith(size.rank(axis=1, pct=True), axis=1)
    return corrs.mean(), corrs.abs().mean()


def _liquidity_bucket_ic(factor: pd.DataFrame, forward_return: pd.DataFrame, amount_mean: pd.DataFrame, start: str, end: str) -> pd.DataFrame:
    start_ts = pd.Timestamp(start)
    end_ts = pd.Timestamp(end)
    factor = factor.loc[(factor.index >= start_ts) & (factor.index <= end_ts)]
    label = forward_return.reindex(index=factor.index, columns=factor.columns)
    amount = amount_mean.reindex(index=factor.index, columns=factor.columns)
    rows = []
    for date_value in factor.index:
        f = factor.loc[date_value]
        y = label.loc[date_value]
        a = amount.loc[date_value]
        valid = f.notna() & y.notna() & a.notna()
        if valid.sum() < 300:
            continue
        try:
            buckets = pd.qcut(a[valid], 3, labels=False, duplicates="drop") + 1
        except ValueError:
            continue
        for bucket in sorted(buckets.dropna().unique()):
            idx = buckets[buckets == bucket].index
            if len(idx) < 50 or f.loc[idx].nunique() < 2 or y.loc[idx].nunique() < 2:
                continue
            rows.append({"date": date_value, "liquidity_bucket": int(bucket), "rank_ic": f.loc[idx].corr(y.loc[idx], method="spearman")})
    bucket_returns = pd.DataFrame(rows)
    if bucket_returns.empty:
        return pd.DataFrame()
    return (
        bucket_returns.groupby("liquidity_bucket")
        .agg(dates=("date", "nunique"), rank_ic_mean=("rank_ic", "mean"), rank_ic_ir=("rank_ic", lambda s: s.mean() / s.std() if s.std() else np.nan))
        .reset_index()
    )


def _strict_decision(row: pd.Series) -> tuple[str, str]:
    reasons = []
    if not row.get("same_direction_raw", False):
        reasons.append("test/validation direction mismatch")
    if abs(row.get("validation_rank_ic_mean", np.nan)) < 0.025:
        reasons.append("weak validation IC")
    if abs(row.get("neutral_validation_rank_ic_mean", np.nan)) < 0.015:
        reasons.append("weak neutralized IC")
    if row.get("neutral_same_sign", False) is False:
        reasons.append("neutralized IC changes sign")
    if row.get("validation_annual_return", np.nan) < 0.03:
        reasons.append("weak costed annual return")
    if row.get("validation_sharpe", np.nan) < 0.5:
        reasons.append("weak costed Sharpe")
    if row.get("validation_max_drawdown", np.nan) < -0.20:
        reasons.append("large drawdown")
    if row.get("validation_cost_drag_annual", np.nan) > 0.20:
        reasons.append("high cost drag")
    if row.get("size_rank_corr_abs_mean", np.nan) > 0.45:
        reasons.append("large size exposure")
    if row.get("liquidity_concentration", np.nan) > 2.5:
        reasons.append("IC concentrated by liquidity")
    if not reasons:
        return "promote", "passes strict gates"
    if len(reasons) <= 2 and row.get("validation_annual_return", np.nan) > 0:
        return "review", "; ".join(reasons)
    return "reject", "; ".join(reasons)


def _build_report(args: argparse.Namespace, validation_end: str, decisions: pd.DataFrame, redundancy: pd.DataFrame) -> str:
    display = [
        "factor",
        "idea",
        "strict_decision",
        "strict_reasons",
        "validation_rank_ic_mean",
        "neutral_validation_rank_ic_mean",
        "validation_annual_return",
        "validation_sharpe",
        "validation_max_drawdown",
        "size_rank_corr_abs_mean",
        "liquidity_concentration",
    ]
    counts = decisions["strict_decision"].value_counts().to_dict() if not decisions.empty else {}
    return "\n".join(
        [
            "# 下一轮严格因子研究总结",
            "",
            "## 配置",
            "",
            f"- 输入排名: `{args.ranking}`",
            f"- 因子模块: `{args.module}`",
            f"- 候选数量: top `{args.top_n}`",
            f"- 测试集: `{args.start}` 到 `{args.test_end}`",
            f"- 验证集: `{args.validation_start}` 到 `{validation_end}`",
            f"- horizon: `{args.horizon}` 个交易日",
            f"- 回测: top/bottom `{args.quantile:g}`，交易成本 `{args.cost_bps:g}` bps，使用股票池过滤",
            f"- 严格项: 原始IC、size+industry中性化IC、验证集成本后多空回测、规模暴露、流动性分桶、候选相关性",
            "",
            "## 结论",
            "",
            f"- promote: `{counts.get('promote', 0)}`；review: `{counts.get('review', 0)}`；reject: `{counts.get('reject', 0)}`。",
            "- `promote` 仍表示研究推进，不表示直接实盘；下一步应做组合层去冗余和更细交易约束。",
            "",
            "## 候选决策",
            "",
            _simple_markdown_table(decisions[display] if not decisions.empty else decisions),
            "",
            "## 高相关候选对",
            "",
            _simple_markdown_table(redundancy.head(30) if not redundancy.empty else pd.DataFrame({"note": ["No pairs above threshold."]})),
            "",
        ]
    )


def main() -> int:
    args = parse_args()
    store = DataStore(Path(args.root))
    factor_module = _load_factor_module(args.module)
    build_named_factor = factor_module.build_named_factor
    factor_specs = factor_module.factor_specs
    load_inputs = factor_module.load_inputs
    ranking = pd.read_csv(args.ranking)
    selected = ranking.head(args.top_n).copy()
    names = selected["factor"].tolist()
    ideas = {spec.name: spec.idea for spec in factor_specs()}
    previous_ic = dict(zip(ranking["factor"], ranking["validation_rank_ic_mean"]))

    validation_end = _available_end(store, args.validation_start, args.validation_end, args.horizon)
    input_end = args.validation_end or pd.Timestamp.today().strftime("%Y-%m-%d")
    out_dir = Path(args.out_dir) / args.name / f"horizon={args.horizon}"
    out_dir.mkdir(parents=True, exist_ok=True)

    print("loading inputs")
    data = load_inputs(store, args.start, input_end)
    close = data["close"]
    forward_return = close.shift(-args.horizon) / close - 1.0
    log_size = np.log(data["total_mv"].where(data["total_mv"] > 0))
    amount_mean = data["amount"].rolling(20, min_periods=10).mean()
    stock_basic = store.stock_basic()
    industry = stock_basic[["asset", "industry"]].drop_duplicates("asset", keep="last").set_index("asset")["industry"]
    print("building universe")
    universe = build_daily_universe(store, args.start, validation_end)

    adjusted_factors = {}
    rows = []
    for index, factor in enumerate(names, start=1):
        print(f"[{index}/{len(names)}] strict research {factor}")
        wide = build_named_factor(data, factor)
        adjusted, original_direction = _direction_adjust(wide, previous_ic.get(factor, np.nan))
        adjusted_factors[factor] = adjusted

        test_summary, test_ic, _ = _evaluate_wide_factor(adjusted, forward_return, factor, ideas.get(factor, ""), "test_adjusted", args.start, args.test_end, args.horizon)
        validation_summary, validation_ic, _ = _evaluate_wide_factor(
            adjusted,
            forward_return,
            factor,
            ideas.get(factor, ""),
            "validation_adjusted",
            args.validation_start,
            validation_end,
            args.horizon,
        )
        neutral = _neutralize_size_industry(adjusted, log_size, industry, args.validation_start, validation_end)
        neutral_summary, neutral_ic, _ = _evaluate_wide_factor(
            neutral,
            forward_return,
            factor,
            ideas.get(factor, ""),
            "validation_neutral",
            args.validation_start,
            validation_end,
            args.horizon,
        )
        daily_returns, backtest_summary = _backtest_wide(
            adjusted,
            close,
            universe,
            args.validation_start,
            validation_end,
            args.quantile,
            args.cost_bps,
        )
        size_mean, size_abs = _size_exposure(adjusted, log_size, args.validation_start, validation_end)
        liquidity = _liquidity_bucket_ic(adjusted, forward_return, amount_mean, args.validation_start, validation_end)
        liq_concentration = np.nan
        if not liquidity.empty and liquidity["rank_ic_mean"].abs().min() > 0:
            liq_concentration = liquidity["rank_ic_mean"].abs().max() / liquidity["rank_ic_mean"].abs().min()

        factor_dir = out_dir / f"factor={factor}"
        factor_dir.mkdir(parents=True, exist_ok=True)
        pd.concat([test_summary, validation_summary, neutral_summary], ignore_index=True).to_csv(factor_dir / "summary.csv", index=False)
        test_ic.to_parquet(factor_dir / "test_adjusted_ic.parquet", index=False)
        validation_ic.to_parquet(factor_dir / "validation_adjusted_ic.parquet", index=False)
        neutral_ic.to_parquet(factor_dir / "validation_neutral_ic.parquet", index=False)
        daily_returns.to_csv(factor_dir / "validation_backtest_daily.csv", index=False)
        backtest_summary.to_csv(factor_dir / "validation_backtest_summary.csv", index=False)
        liquidity.to_csv(factor_dir / "liquidity_bucket_summary.csv", index=False)

        row = {
            "factor": factor,
            "idea": ideas.get(factor, ""),
            "original_direction": original_direction,
            "test_rank_ic_mean": test_summary.iloc[0]["rank_ic_mean"],
            "validation_rank_ic_mean": validation_summary.iloc[0]["rank_ic_mean"],
            "validation_rank_ic_t": validation_summary.iloc[0]["rank_ic_t"],
            "neutral_validation_rank_ic_mean": neutral_summary.iloc[0]["rank_ic_mean"],
            "neutral_validation_rank_ic_t": neutral_summary.iloc[0]["rank_ic_t"],
            "same_direction_raw": np.sign(test_summary.iloc[0]["rank_ic_mean"]) == np.sign(validation_summary.iloc[0]["rank_ic_mean"]),
            "neutral_same_sign": np.sign(validation_summary.iloc[0]["rank_ic_mean"]) == np.sign(neutral_summary.iloc[0]["rank_ic_mean"]),
            "size_rank_corr_mean": size_mean,
            "size_rank_corr_abs_mean": size_abs,
            "liquidity_concentration": liq_concentration,
        }
        if not backtest_summary.empty:
            for column in backtest_summary.columns:
                row[f"validation_{column}"] = backtest_summary.iloc[0][column]
        decision, reasons = _strict_decision(pd.Series(row))
        row["strict_decision"] = decision
        row["strict_reasons"] = reasons
        rows.append(row)

    decisions = pd.DataFrame(rows).sort_values(
        ["strict_decision", "validation_sharpe", "neutral_validation_rank_ic_mean"],
        ascending=[True, False, False],
    )
    decision_order = {"promote": 0, "review": 1, "reject": 2}
    decisions["_decision_order"] = decisions["strict_decision"].map(decision_order).fillna(9)
    decisions = decisions.sort_values(["_decision_order", "validation_sharpe"], ascending=[True, False]).drop(columns=["_decision_order"])
    decisions.to_parquet(out_dir / "strict_decisions.parquet", index=False)
    decisions.to_csv(out_dir / "strict_decisions.csv", index=False)

    correlation, redundancy = _correlation_outputs(adjusted_factors, args.validation_start, validation_end)
    if not correlation.empty:
        correlation.to_csv(out_dir / "candidate_rank_correlation.csv", index=False)
        correlation.to_parquet(out_dir / "candidate_rank_correlation.parquet", index=False)
    if not redundancy.empty:
        redundancy.to_csv(out_dir / "candidate_redundancy.csv", index=False)
        redundancy.to_parquet(out_dir / "candidate_redundancy.parquet", index=False)
    else:
        redundancy = pd.DataFrame(columns=["factor_left", "factor_right", "rank_corr", "abs_rank_corr"])
        redundancy.to_csv(out_dir / "candidate_redundancy.csv", index=False)

    report = _build_report(args, validation_end, decisions, redundancy)
    (out_dir / "strict_summary.md").write_text(report, encoding="utf-8")
    print(f"decisions: {out_dir / 'strict_decisions.csv'}")
    print(f"summary: {out_dir / 'strict_summary.md'}")
    print(_round_numeric(decisions[["factor", "strict_decision", "validation_rank_ic_mean", "neutral_validation_rank_ic_mean", "validation_annual_return", "validation_sharpe", "strict_reasons"]]).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
