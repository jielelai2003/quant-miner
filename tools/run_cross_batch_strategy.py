"""Merge strict shortlists across factor batches and backtest a composite."""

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
from tools.run_composite_strategy import (
    _annual_returns,
    _backtest_long_only,
    _benchmark_excess_summary,
    _build_report,
    _composite_signal,
    _load_benchmark,
)
from tools.run_fifty_factor_study import _available_end, _evaluate_wide_factor, _round_numeric, _simple_markdown_table
from tools.run_strict_factor_research import _backtest_wide, _direction_adjust, _neutralize_size_industry


DEFAULT_SHORTLISTS = [
    "factors.fifty_alpha|data/lake/gold/research_runs/2026-06-29_strict_factor_research/artifacts/final_shortlist.csv|data/lake/gold/fifty_factor_study/fifty_alpha_current_data/horizon=5/ranking.csv",
    "factors.fifty_alpha_v2|data/lake/gold/research_runs/2026-06-29_strict_factor_research_v2/artifacts/final_shortlist.csv|data/lake/gold/fifty_factor_study/fifty_alpha_v2_current_data/horizon=5/ranking.csv",
    "factors.fifty_alpha_v3|data/lake/gold/research_runs/2026-06-30_strict_factor_research_v3/artifacts/final_shortlist.csv|data/lake/gold/fifty_factor_study/fifty_alpha_v3_current_data/horizon=5/ranking.csv",
    "factors.fifty_alpha_v4|data/lake/gold/research_runs/2026-07-01_strict_factor_research_v4/artifacts/final_shortlist.csv|data/lake/gold/fifty_factor_study/fifty_alpha_v4_current_data/horizon=5/ranking.csv",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="data/lake")
    parser.add_argument("--shortlist-spec", action="append", default=None, help="module|shortlist_csv|ranking_csv")
    parser.add_argument("--start", default="2021-01-01")
    parser.add_argument("--test-end", default="2023-12-31")
    parser.add_argument("--validation-start", default="2024-01-01")
    parser.add_argument("--validation-end")
    parser.add_argument("--horizon", type=int, default=5)
    parser.add_argument("--quantile", type=float, default=0.2)
    parser.add_argument("--cost-bps", type=float, default=5.0)
    parser.add_argument("--correlation-threshold", type=float, default=0.80)
    parser.add_argument("--benchmark", default="data/lake/gold/benchmarks/csi300_daily.parquet")
    parser.add_argument("--out-dir", default="data/lake/gold/strategies")
    parser.add_argument("--name", default="cross_batch_composite_v3")
    return parser.parse_args()


def _module(name: str):
    return importlib.import_module(name)


def _read_candidates(specs: list[str]) -> pd.DataFrame:
    rows = []
    for spec in specs:
        module_name, shortlist_path, ranking_path = spec.split("|", 2)
        shortlist = pd.read_csv(shortlist_path)
        ranking = pd.read_csv(ranking_path)
        ic = dict(zip(ranking["factor"], ranking["validation_rank_ic_mean"]))
        for _, row in shortlist.iterrows():
            item = row.to_dict()
            item["module"] = module_name
            item["shortlist_path"] = shortlist_path
            item["ranking_path"] = ranking_path
            item["ranking_validation_rank_ic_mean"] = ic.get(item["factor"], np.nan)
            rows.append(item)
    return pd.DataFrame(rows)


def _rank_matrix(factors: dict[str, pd.DataFrame], start: str, end: str) -> pd.DataFrame:
    start_ts = pd.Timestamp(start)
    end_ts = pd.Timestamp(end)
    pieces = []
    for factor, wide in factors.items():
        sliced = wide.loc[(wide.index >= start_ts) & (wide.index <= end_ts)]
        pieces.append(sliced.rank(axis=1, pct=True).stack(future_stack=True).rename(factor))
    return pd.concat(pieces, axis=1) if pieces else pd.DataFrame()


def _correlation_outputs(factors: dict[str, pd.DataFrame], start: str, end: str, threshold: float) -> tuple[pd.DataFrame, pd.DataFrame]:
    matrix = _rank_matrix(factors, start, end)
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


def _greedy_keep(candidates: pd.DataFrame, corr_table: pd.DataFrame, threshold: float) -> pd.DataFrame:
    order = candidates.copy()
    order["selection_score"] = (
        order["validation_sharpe"].fillna(-999.0)
        + order["neutral_validation_rank_ic_mean"].abs().fillna(0.0) * 10.0
        + order["validation_rank_ic_mean"].abs().fillna(0.0) * 5.0
    )
    order = order.sort_values(["selection_score", "validation_sharpe"], ascending=[False, False]).reset_index(drop=True)
    corr = corr_table.set_index("factor") if not corr_table.empty and "factor" in corr_table else pd.DataFrame()
    kept = []
    dropped = []
    for _, row in order.iterrows():
        factor = row["factor"]
        drop_reason = ""
        for kept_factor in kept:
            if not corr.empty and factor in corr.index and kept_factor in corr.columns:
                value = corr.loc[factor, kept_factor]
                if pd.notna(value) and abs(value) >= threshold:
                    drop_reason = f"redundant with {kept_factor} rank_corr={value:.4f}"
                    break
        if drop_reason:
            out = row.to_dict()
            out["selection"] = "drop"
            out["selection_reason"] = drop_reason
            dropped.append(out)
        else:
            kept.append(factor)
            out = row.to_dict()
            out["selection"] = "keep"
            out["selection_reason"] = "selected by greedy de-redundancy"
            dropped.append(out)
    return pd.DataFrame(dropped)


def _write_strategy_variant(
    args: argparse.Namespace,
    name: str,
    components: dict[str, pd.DataFrame],
    close: pd.DataFrame,
    forward_return: pd.DataFrame,
    universe: pd.DataFrame,
    benchmark: pd.DataFrame,
    validation_end: str,
    out_dir: Path,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    composite = _composite_signal(components)
    signal_rows = []
    for split, start, end in [
        ("test", args.start, args.test_end),
        ("validation", args.validation_start, validation_end),
    ]:
        summary, ic, long_short = _evaluate_wide_factor(composite, forward_return, name, "cross-batch composite", split, start, end, args.horizon)
        summary.to_csv(out_dir / f"{name}_{split}_signal_summary.csv", index=False)
        ic.to_csv(out_dir / f"{name}_{split}_signal_ic.csv", index=False)
        long_short.to_csv(out_dir / f"{name}_{split}_signal_long_short.csv", index=False)
        signal_rows.append(summary)
    signal_summary = pd.concat(signal_rows, ignore_index=True)

    ls_daily, ls_summary = _backtest_wide(composite, close, universe, args.validation_start, validation_end, args.quantile, args.cost_bps)
    ls_summary.insert(0, "strategy", f"{name}_long_short")
    if not ls_daily.empty:
        ls_summary["start"] = ls_daily["date"].min()
        ls_summary["end"] = ls_daily["date"].max()
    lo_daily, lo_summary = _backtest_long_only(composite, close, universe, args.validation_start, validation_end, args.quantile, args.cost_bps)
    lo_summary["strategy"] = f"{name}_long_only"
    backtest_summary = pd.concat([ls_summary, lo_summary], ignore_index=True)

    ls_daily.to_csv(out_dir / f"{name}_long_short_daily_returns.csv", index=False)
    lo_daily.to_csv(out_dir / f"{name}_long_only_daily_returns.csv", index=False)
    annual_returns = pd.concat(
        [_annual_returns(ls_daily, f"{name}_long_short"), _annual_returns(lo_daily, f"{name}_long_only")],
        ignore_index=True,
    )

    excess_frames = []
    for strategy, daily in [(f"{name}_long_short", ls_daily), (f"{name}_long_only", lo_daily)]:
        summary, merged = _benchmark_excess_summary(daily, benchmark, strategy)
        if not summary.empty:
            excess_frames.append(summary)
        if not merged.empty:
            merged.insert(0, "strategy", strategy)
            merged.to_csv(out_dir / f"{strategy}_benchmark_excess_daily.csv", index=False)
    excess_summary = pd.concat(excess_frames, ignore_index=True) if excess_frames else pd.DataFrame()
    return signal_summary, backtest_summary, annual_returns, excess_summary


def _report(args, validation_end, selection, redundancy, signal_summary, backtest_summary, annual_returns, excess_summary) -> str:
    kept = selection[selection["selection"] == "keep"]
    dropped = selection[selection["selection"] == "drop"]
    return "\n".join(
        [
            "# 跨批次合成策略报告",
            "",
            "## 配置",
            "",
            f"- 输入候选: `{len(selection)}` 个",
            f"- 去冗余保留: `{len(kept)}` 个，剔除 `{len(dropped)}` 个",
            f"- 相关性阈值: `{args.correlation_threshold}`",
            f"- 测试集: `{args.start}` 到 `{args.test_end}`",
            f"- 验证集: `{args.validation_start}` 到 `{validation_end}`",
            f"- horizon: `{args.horizon}`",
            f"- 成本: `{args.cost_bps:g}` bps turnover",
            "",
            "## 保留因子",
            "",
            _simple_markdown_table(kept[["factor", "module", "idea", "validation_rank_ic_mean", "neutral_validation_rank_ic_mean", "validation_sharpe", "selection_reason"]]),
            "",
            "## 剔除因子",
            "",
            _simple_markdown_table(dropped[["factor", "module", "idea", "validation_sharpe", "selection_reason"]]) if not dropped.empty else "None.",
            "",
            "## 高相关候选对",
            "",
            _simple_markdown_table(redundancy.head(30)) if not redundancy.empty else "None.",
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
            _simple_markdown_table(excess_summary),
            "",
        ]
    )


def main() -> int:
    args = parse_args()
    specs = args.shortlist_spec or DEFAULT_SHORTLISTS
    candidates = _read_candidates(specs)
    store = DataStore(Path(args.root))
    validation_end = _available_end(store, args.validation_start, args.validation_end, args.horizon)
    input_end = args.validation_end or pd.Timestamp.today().strftime("%Y-%m-%d")
    out_dir = Path(args.out_dir) / args.name / f"horizon={args.horizon}"
    out_dir.mkdir(parents=True, exist_ok=True)

    modules = {name: _module(name) for name in candidates["module"].unique()}
    data_by_module = {name: mod.load_inputs(store, args.start, input_end) for name, mod in modules.items()}
    close = next(iter(data_by_module.values()))["close"]
    forward_return = close.shift(-args.horizon) / close - 1.0
    log_size = np.log(next(iter(data_by_module.values()))["total_mv"].where(next(iter(data_by_module.values()))["total_mv"] > 0))
    stock_basic = store.stock_basic()
    industry = stock_basic[["asset", "industry"]].drop_duplicates("asset", keep="last").set_index("asset")["industry"]

    adjusted = {}
    components = []
    for _, row in candidates.iterrows():
        mod = modules[row["module"]]
        data = data_by_module[row["module"]]
        wide = mod.build_named_factor(data, row["factor"])
        signal, direction = _direction_adjust(wide, row["ranking_validation_rank_ic_mean"])
        adjusted[row["factor"]] = signal
        item = row.to_dict()
        item["direction"] = direction
        components.append(item)
    components_frame = pd.DataFrame(components)

    corr_table, redundancy = _correlation_outputs(adjusted, args.validation_start, validation_end, args.correlation_threshold)
    selection = _greedy_keep(components_frame, corr_table, args.correlation_threshold)
    kept_names = selection.loc[selection["selection"] == "keep", "factor"].tolist()
    kept_raw = {name: adjusted[name] for name in kept_names}

    neutral = {
        name: _neutralize_size_industry(wide, log_size, industry, args.start, validation_end)
        for name, wide in kept_raw.items()
    }

    universe = build_daily_universe(store, args.start, validation_end)
    benchmark = _load_benchmark(args.benchmark)

    raw_signal, raw_backtest, raw_annual, raw_excess = _write_strategy_variant(
        args, "raw_cross_batch", kept_raw, close, forward_return, universe, benchmark, validation_end, out_dir
    )
    neutral_signal, neutral_backtest, neutral_annual, neutral_excess = _write_strategy_variant(
        args, "neutral_cross_batch", neutral, close, forward_return, universe, benchmark, validation_end, out_dir
    )
    signal_summary = pd.concat([raw_signal, neutral_signal], ignore_index=True)
    backtest_summary = pd.concat([raw_backtest, neutral_backtest], ignore_index=True)
    annual_returns = pd.concat([raw_annual, neutral_annual], ignore_index=True)
    excess_summary = pd.concat([raw_excess, neutral_excess], ignore_index=True)

    components_frame.to_csv(out_dir / "input_candidates.csv", index=False)
    selection.to_csv(out_dir / "cross_batch_selection.csv", index=False)
    corr_table.to_csv(out_dir / "cross_batch_rank_correlation.csv", index=False)
    redundancy.to_csv(out_dir / "cross_batch_redundancy.csv", index=False)
    signal_summary.to_csv(out_dir / "signal_summary.csv", index=False)
    backtest_summary.to_csv(out_dir / "backtest_summary.csv", index=False)
    annual_returns.to_csv(out_dir / "annual_returns.csv", index=False)
    excess_summary.to_csv(out_dir / "benchmark_excess_summary.csv", index=False)
    report = _report(
        args,
        validation_end,
        _round_numeric(selection),
        _round_numeric(redundancy),
        _round_numeric(signal_summary),
        _round_numeric(backtest_summary),
        _round_numeric(annual_returns),
        _round_numeric(excess_summary),
    )
    (out_dir / "cross_batch_strategy_report.md").write_text(report, encoding="utf-8")
    print(f"out: {out_dir}")
    print(_round_numeric(selection[["factor", "selection", "validation_sharpe", "selection_reason"]]).to_string(index=False))
    print(_round_numeric(backtest_summary).to_string(index=False))
    print(_round_numeric(excess_summary).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
