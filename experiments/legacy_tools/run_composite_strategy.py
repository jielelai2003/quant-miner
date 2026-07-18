"""Build and backtest a composite strategy from the strict factor shortlist."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from factors.fifty_alpha import build_named_factor, load_inputs
from qm.data_store import DataStore
from qm.research.universe import build_daily_universe
from tools.run_fifty_factor_study import _available_end, _evaluate_wide_factor, _round_numeric, _simple_markdown_table, _t_stat
from tools.run_strict_factor_research import _backtest_wide, _direction_adjust, _neutralize_size_industry


DEFAULT_SHORTLIST = "data/lake/gold/strict_factor_research/fifty_alpha_top20_strict/horizon=5/final_shortlist.csv"
DEFAULT_RANKING = "data/lake/gold/fifty_factor_study/fifty_alpha_current_data/horizon=5/ranking.csv"
DEFAULT_BENCHMARK = "data/lake/gold/benchmarks/csi300_daily.parquet"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="data/lake")
    parser.add_argument("--shortlist", default=DEFAULT_SHORTLIST)
    parser.add_argument("--ranking", default=DEFAULT_RANKING)
    parser.add_argument("--start", default="2021-01-01")
    parser.add_argument("--test-end", default="2023-12-31")
    parser.add_argument("--validation-start", default="2024-01-01")
    parser.add_argument("--validation-end")
    parser.add_argument("--horizon", type=int, default=5)
    parser.add_argument("--quantile", type=float, default=0.2)
    parser.add_argument("--cost-bps", type=float, default=5.0)
    parser.add_argument("--benchmark", default=DEFAULT_BENCHMARK)
    parser.add_argument("--neutralize", action="store_true")
    parser.add_argument("--out-dir", default="data/lake/gold/strategies")
    parser.add_argument("--name", default="fifty_alpha_composite_v1")
    return parser.parse_args()


def _cs_zscore(frame: pd.DataFrame) -> pd.DataFrame:
    mean = frame.mean(axis=1)
    std = frame.std(axis=1).replace(0.0, np.nan)
    return frame.sub(mean, axis=0).div(std, axis=0)


def _composite_signal(factors: dict[str, pd.DataFrame]) -> pd.DataFrame:
    standardized = [_cs_zscore(wide) for wide in factors.values()]
    panel = pd.concat(standardized, keys=list(factors), names=["factor", "date"])
    return panel.groupby(level="date").mean()


def _summary_from_daily(daily: pd.DataFrame, prefix: str) -> pd.DataFrame:
    if daily.empty:
        return pd.DataFrame([{"strategy": prefix, "days": 0}])
    returns = daily["portfolio_return"].dropna()
    gross = daily["gross_return"].dropna()
    years = len(returns) / 252.0
    equity = (1.0 + returns.fillna(0.0)).cumprod()
    total_return = equity.iloc[-1] - 1.0
    annual_return = (1.0 + total_return) ** (1.0 / years) - 1.0 if years > 0 else np.nan
    gross_total = (1.0 + gross.fillna(0.0)).prod() - 1.0
    gross_annual = (1.0 + gross_total) ** (1.0 / years) - 1.0 if years > 0 else np.nan
    annual_vol = returns.std() * np.sqrt(252)
    drawdown = equity / equity.cummax() - 1.0
    return pd.DataFrame(
        [
            {
                "strategy": prefix,
                "start": daily["date"].min(),
                "end": daily["date"].max(),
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
                "avg_long_count": daily.get("long_count", pd.Series(dtype="float64")).mean(),
                "avg_short_count": daily.get("short_count", pd.Series(dtype="float64")).mean(),
            }
        ]
    )


def _backtest_long_only(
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
        uni_wide = uni.pivot(index="date", columns="asset", values="flag").reindex(index=factor.index, columns=factor.columns) == True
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
        if len(longs) == 0:
            continue
        weights = pd.Series(1.0 / len(longs), index=longs)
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
                "short_count": 0,
            }
        )

    daily = pd.DataFrame(rows)
    if daily.empty:
        return daily, pd.DataFrame()
    daily["equity"] = (1.0 + daily["portfolio_return"].fillna(0.0)).cumprod()
    return daily, _summary_from_daily(daily, "long_only_top")


def _annual_returns(daily: pd.DataFrame, strategy: str) -> pd.DataFrame:
    if daily.empty:
        return pd.DataFrame(columns=["strategy", "year", "return"])
    frame = daily[["date", "portfolio_return"]].copy()
    frame["date"] = pd.to_datetime(frame["date"])
    frame["year"] = frame["date"].dt.year
    out = frame.groupby("year")["portfolio_return"].apply(lambda s: (1.0 + s.fillna(0.0)).prod() - 1.0).reset_index(name="return")
    out.insert(0, "strategy", strategy)
    return out


def _load_benchmark(path: str) -> pd.DataFrame:
    benchmark_path = Path(path)
    if not benchmark_path.exists():
        return pd.DataFrame(columns=["date", "benchmark_return"])
    if benchmark_path.suffix.lower() == ".csv":
        frame = pd.read_csv(benchmark_path)
    else:
        frame = pd.read_parquet(benchmark_path)
    frame = frame.copy()
    frame["date"] = pd.to_datetime(frame["date"])
    if "close" not in frame:
        raise ValueError("Benchmark file must contain close prices so returns can align to signal-date next returns.")
    frame["benchmark_return"] = frame["close"].astype("float64").shift(-1) / frame["close"].astype("float64") - 1.0
    return frame[["date", "benchmark_return"]].dropna().sort_values("date").reset_index(drop=True)


def _benchmark_excess_summary(daily: pd.DataFrame, benchmark: pd.DataFrame, strategy: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    columns = [
        "strategy",
        "benchmark",
        "days",
        "portfolio_annual_return",
        "benchmark_annual_return",
        "excess_annual_return",
        "tracking_error",
        "information_ratio",
        "beta",
        "alpha_annual",
        "excess_max_drawdown",
        "excess_win_rate",
    ]
    if daily.empty or benchmark.empty:
        return pd.DataFrame(columns=columns), pd.DataFrame()
    merged = daily[["date", "portfolio_return"]].copy()
    merged["date"] = pd.to_datetime(merged["date"])
    merged = merged.merge(benchmark, on="date", how="inner").dropna()
    if merged.empty:
        return pd.DataFrame(columns=columns), merged
    merged["excess_return"] = merged["portfolio_return"] - merged["benchmark_return"]
    merged["portfolio_equity"] = (1.0 + merged["portfolio_return"]).cumprod()
    merged["benchmark_equity"] = (1.0 + merged["benchmark_return"]).cumprod()
    merged["excess_equity"] = (1.0 + merged["excess_return"]).cumprod()
    years = len(merged) / 252.0
    portfolio_total = merged["portfolio_equity"].iloc[-1] - 1.0
    benchmark_total = merged["benchmark_equity"].iloc[-1] - 1.0
    excess_total = merged["excess_equity"].iloc[-1] - 1.0
    portfolio_annual = (1.0 + portfolio_total) ** (1.0 / years) - 1.0 if years > 0 else np.nan
    benchmark_annual = (1.0 + benchmark_total) ** (1.0 / years) - 1.0 if years > 0 else np.nan
    excess_annual = (1.0 + excess_total) ** (1.0 / years) - 1.0 if years > 0 else np.nan
    tracking_error = merged["excess_return"].std() * np.sqrt(252)
    variance = merged["benchmark_return"].var()
    beta = merged["portfolio_return"].cov(merged["benchmark_return"]) / variance if pd.notna(variance) and variance else np.nan
    alpha_annual = portfolio_annual - beta * benchmark_annual if pd.notna(beta) else np.nan
    excess_dd = merged["excess_equity"] / merged["excess_equity"].cummax() - 1.0
    summary = pd.DataFrame(
        [
            {
                "strategy": strategy,
                "benchmark": "CSI300",
                "days": len(merged),
                "portfolio_annual_return": portfolio_annual,
                "benchmark_annual_return": benchmark_annual,
                "excess_annual_return": excess_annual,
                "tracking_error": tracking_error,
                "information_ratio": excess_annual / tracking_error if pd.notna(tracking_error) and tracking_error else np.nan,
                "beta": beta,
                "alpha_annual": alpha_annual,
                "excess_max_drawdown": excess_dd.min(),
                "excess_win_rate": (merged["excess_return"] > 0).mean(),
            }
        ]
    )
    return summary, merged


def _build_report(
    args: argparse.Namespace,
    validation_end: str,
    names: list[str],
    signal_summary: pd.DataFrame,
    backtest_summary: pd.DataFrame,
    annual_returns: pd.DataFrame,
    excess_summary: pd.DataFrame,
) -> str:
    verdict = "可以做研究型策略原型"
    ls = backtest_summary[backtest_summary["strategy"] == "long_short_top_bottom"]
    lo = backtest_summary[backtest_summary["strategy"] == "long_only_top"]
    if not ls.empty and ls.iloc[0].get("sharpe", np.nan) < 0.5:
        verdict = "暂时只适合作为因子组合观察，不建议直接策略化"
    return "\n".join(
        [
            "# 组合因子策略原型报告",
            "",
            "## 结论",
            "",
            f"- 判断: {verdict}。",
            "- 当前策略是研究原型：使用去冗余 shortlist，方向统一后截面 zscore 等权合成。",
            "- 多空组合用于检验截面 alpha 纯度；长端组合更接近 A 股可执行口径，但仍未加入行业/指数风险预算、停牌成交冲击、容量约束和调仓延迟。",
            "",
            "## 配置",
            "",
            f"- 因子: `{', '.join(names)}`",
            f"- 测试集: `{args.start}` 到 `{args.test_end}`",
            f"- 验证集: `{args.validation_start}` 到 `{validation_end}`",
            f"- horizon: `{args.horizon}` 个交易日",
            f"- 调仓/收益: 日频 close-to-close",
            f"- 股票池过滤: ST/新股/低流动性/涨跌停等基础过滤",
            f"- 交易成本: `{args.cost_bps:g}` bps turnover",
            f"- 组合分位: top/bottom `{args.quantile:g}`",
            f"- 中性化合成: `{args.neutralize}`",
            f"- Benchmark: `{args.benchmark}`",
            "",
            "## 信号评价",
            "",
            _simple_markdown_table(signal_summary),
            "",
            "## 回测摘要",
            "",
            _simple_markdown_table(backtest_summary),
            "",
            "## 年度收益",
            "",
            _simple_markdown_table(annual_returns),
            "",
            "## 沪深300超额",
            "",
            _simple_markdown_table(excess_summary if not excess_summary.empty else pd.DataFrame({"note": ["Benchmark data not found. Run tools/fetch_csi300_benchmark.py first."]})),
            "",
        ]
    )


def main() -> int:
    args = parse_args()
    store = DataStore(Path(args.root))
    shortlist = pd.read_csv(args.shortlist)
    ranking = pd.read_csv(args.ranking)
    previous_ic = dict(zip(ranking["factor"], ranking["validation_rank_ic_mean"]))
    names = shortlist["factor"].tolist()

    validation_end = _available_end(store, args.validation_start, args.validation_end, args.horizon)
    input_end = args.validation_end or pd.Timestamp.today().strftime("%Y-%m-%d")
    out_dir = Path(args.out_dir) / args.name / f"horizon={args.horizon}"
    out_dir.mkdir(parents=True, exist_ok=True)

    print("loading inputs")
    data = load_inputs(store, args.start, input_end)
    close = data["close"]
    forward_return = close.shift(-args.horizon) / close - 1.0
    log_size = np.log(data["total_mv"].where(data["total_mv"] > 0))
    stock_basic = store.stock_basic()
    industry = stock_basic[["asset", "industry"]].drop_duplicates("asset", keep="last").set_index("asset")["industry"]

    print("building component signals")
    components = {}
    component_rows = []
    for name in names:
        wide = build_named_factor(data, name)
        adjusted, direction = _direction_adjust(wide, previous_ic.get(name, np.nan))
        if args.neutralize:
            adjusted = _neutralize_size_industry(adjusted, log_size, industry, args.start, validation_end)
        components[name] = adjusted
        component_rows.append({"factor": name, "direction": direction, "weight": 1.0 / len(names)})
    composite = _composite_signal(components)

    print("evaluating composite signal")
    signal_rows = []
    for split, start, end in [
        ("test", args.start, args.test_end),
        ("validation", args.validation_start, validation_end),
    ]:
        summary, ic, long_short = _evaluate_wide_factor(composite, forward_return, "composite_alpha", "shortlist equal-weight composite", split, start, end, args.horizon)
        summary.to_csv(out_dir / f"{split}_signal_summary.csv", index=False)
        ic.to_csv(out_dir / f"{split}_signal_ic.csv", index=False)
        long_short.to_csv(out_dir / f"{split}_signal_long_short.csv", index=False)
        signal_rows.append(summary)
    signal_summary = pd.concat(signal_rows, ignore_index=True)
    signal_summary.to_csv(out_dir / "signal_summary.csv", index=False)

    print("building universe and backtesting")
    universe = build_daily_universe(store, args.start, validation_end)
    ls_daily, ls_summary = _backtest_wide(composite, close, universe, args.validation_start, validation_end, args.quantile, args.cost_bps)
    ls_summary.insert(0, "strategy", "long_short_top_bottom")
    if not ls_daily.empty:
        ls_summary["start"] = ls_daily["date"].min()
        ls_summary["end"] = ls_daily["date"].max()
    lo_daily, lo_summary = _backtest_long_only(composite, close, universe, args.validation_start, validation_end, args.quantile, args.cost_bps)
    backtest_summary = pd.concat([ls_summary, lo_summary], ignore_index=True)

    ls_daily.to_csv(out_dir / "long_short_daily_returns.csv", index=False)
    lo_daily.to_csv(out_dir / "long_only_daily_returns.csv", index=False)
    backtest_summary.to_csv(out_dir / "backtest_summary.csv", index=False)
    pd.DataFrame(component_rows).to_csv(out_dir / "components.csv", index=False)

    annual_returns = pd.concat(
        [_annual_returns(ls_daily, "long_short_top_bottom"), _annual_returns(lo_daily, "long_only_top")],
        ignore_index=True,
    )
    annual_returns.to_csv(out_dir / "annual_returns.csv", index=False)
    benchmark = _load_benchmark(args.benchmark)
    excess_frames = []
    excess_daily_frames = []
    for strategy, daily in [("long_short_top_bottom", ls_daily), ("long_only_top", lo_daily)]:
        summary, merged = _benchmark_excess_summary(daily, benchmark, strategy)
        if not summary.empty:
            excess_frames.append(summary)
        if not merged.empty:
            merged.insert(0, "strategy", strategy)
            excess_daily_frames.append(merged)
    excess_summary = pd.concat(excess_frames, ignore_index=True) if excess_frames else pd.DataFrame()
    excess_daily = pd.concat(excess_daily_frames, ignore_index=True) if excess_daily_frames else pd.DataFrame()
    excess_summary.to_csv(out_dir / "benchmark_excess_summary.csv", index=False)
    excess_daily.to_csv(out_dir / "benchmark_excess_daily.csv", index=False)

    report = _build_report(
        args,
        validation_end,
        names,
        _round_numeric(signal_summary),
        _round_numeric(backtest_summary),
        _round_numeric(annual_returns),
        _round_numeric(excess_summary),
    )
    (out_dir / "strategy_report.md").write_text(report, encoding="utf-8")
    print(f"summary: {out_dir / 'backtest_summary.csv'}")
    print(f"report: {out_dir / 'strategy_report.md'}")
    print(_round_numeric(backtest_summary).to_string(index=False))
    if not excess_summary.empty:
        print(_round_numeric(excess_summary).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
