"""Run a complete custom factor test, validation, and backtest suite."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from qm.data_store import DataStore
from qm.research import (
    analyze_factor_exposure,
    analyze_factor_liquidity,
    build_custom_factors,
    build_daily_universe,
    evaluate_factor,
)
from qm.research.backtest import backtest_long_short_factor


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="data/lake")
    parser.add_argument("--module", default="factors/price_volume_alpha.py")
    parser.add_argument("--name", default="price_volume_alpha_suite")
    parser.add_argument("--test-start", default="2015-01-01")
    parser.add_argument("--test-end", default="2023-12-31")
    parser.add_argument("--validation-start", default="2024-01-01")
    parser.add_argument("--validation-end")
    parser.add_argument("--horizon", type=int, default=5)
    parser.add_argument("--quantile", type=float, default=0.2)
    parser.add_argument("--cost-bps", type=float, default=5.0)
    parser.add_argument("--top-n", type=int, default=3)
    parser.add_argument("--no-universe", action="store_true")
    parser.add_argument("--report-only", action="store_true")
    parser.add_argument("--out-dir", default="data/lake/gold/factor_test_suites")
    return parser.parse_args()


def _available_end(store: DataStore, start: str, requested_end: str | None, horizon: int) -> str:
    end = requested_end or pd.Timestamp.today().strftime("%Y-%m-%d")
    bars = store.daily_bars(start, end, fields=["close"], adjusted=True)
    if bars.empty:
        raise ValueError("No daily bars found for the requested validation period.")
    last_bar_date = pd.Timestamp(bars["date"].max()).normalize()
    calendar = store.trading_calendar(start=start, end=last_bar_date.strftime("%Y-%m-%d"))
    trading_days = calendar.loc[calendar["is_trading_day"], "date"].sort_values().tolist()
    if len(trading_days) <= horizon:
        raise ValueError("Not enough trading days to reserve future labels.")
    safe_end = pd.Timestamp(trading_days[-(horizon + 1)]).normalize()
    if requested_end is not None:
        safe_end = min(safe_end, pd.Timestamp(requested_end).normalize())
    return safe_end.strftime("%Y-%m-%d")


def _write_evaluation(
    store: DataStore,
    factors: pd.DataFrame,
    factor_names: list[str],
    split_name: str,
    start: str,
    end: str,
    horizon: int,
    split_dir: Path,
) -> pd.DataFrame:
    summaries = []
    for index, factor in enumerate(factor_names, start=1):
        result = evaluate_factor(store, factors, factor, start, end, horizon=horizon)
        factor_dir = split_dir / f"factor={factor}"
        factor_dir.mkdir(parents=True, exist_ok=True)
        result.ic.to_parquet(factor_dir / "ic.parquet", index=False)
        result.quantile_returns.to_parquet(factor_dir / "quantile_returns.parquet", index=False)
        result.long_short.to_parquet(factor_dir / "long_short.parquet", index=False)
        result.period_summary.to_parquet(factor_dir / "period_summary.parquet", index=False)
        result.summary.to_parquet(factor_dir / "summary.parquet", index=False)
        result.coverage.to_parquet(factor_dir / "coverage.parquet", index=False)
        result.factor_stats.to_parquet(factor_dir / "factor_stats.parquet", index=False)
        result.autocorrelation.to_parquet(factor_dir / "autocorrelation.parquet", index=False)
        result.ic_decay.to_parquet(factor_dir / "ic_decay.parquet", index=False)
        summaries.append(result.summary.assign(split=split_name))
        print(f"[{split_dir.name} {index}/{len(factor_names)}] evaluated {factor}")

    ranking = pd.concat(summaries, ignore_index=True) if summaries else pd.DataFrame()
    if not ranking.empty:
        ranking["rank_ic_ir_abs"] = ranking["rank_ic_ir"].abs()
        ranking = ranking.sort_values(["rank_ic_ir_abs", "rank_ic_mean"], ascending=[False, False]).reset_index(drop=True)
        ranking.to_parquet(split_dir / "ranking.parquet", index=False)
        ranking.to_csv(split_dir / "ranking.csv", index=False)
    return ranking


def _write_backtest(
    store: DataStore,
    factors: pd.DataFrame,
    factor: str,
    start: str,
    end: str,
    quantile: float,
    cost_bps: float,
    use_universe: bool,
    out_dir: Path,
) -> pd.DataFrame:
    universe = build_daily_universe(store, start, end) if use_universe else None
    result = backtest_long_short_factor(
        store,
        factors,
        factor,
        start,
        end,
        quantile=quantile,
        universe=universe,
        cost_bps=cost_bps,
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    result.daily_returns.to_parquet(out_dir / "daily_returns.parquet", index=False)
    result.positions.to_parquet(out_dir / "positions.parquet", index=False)
    result.summary.to_parquet(out_dir / "summary.parquet", index=False)
    result.annual_returns.to_parquet(out_dir / "annual_returns.parquet", index=False)
    result.monthly_returns.to_parquet(out_dir / "monthly_returns.parquet", index=False)
    result.drawdown.to_parquet(out_dir / "drawdown.parquet", index=False)
    return result.summary


def _markdown_report(
    args: argparse.Namespace,
    module_path: Path,
    test_end: str,
    validation_end: str,
    candidates: list[str],
    combined: pd.DataFrame,
    decisions: pd.DataFrame,
    redundancy: pd.DataFrame,
    exposure_summary: pd.DataFrame,
    liquidity_summary: pd.DataFrame,
) -> str:
    rows = combined.copy()
    numeric_cols = rows.select_dtypes(include=[np.number]).columns
    rows[numeric_cols] = rows[numeric_cols].round(6)
    table = _simple_markdown_table(rows) if not rows.empty else "No combined metrics generated."
    decision_rows = decisions.copy()
    decision_numeric_cols = decision_rows.select_dtypes(include=[np.number]).columns
    decision_rows[decision_numeric_cols] = decision_rows[decision_numeric_cols].round(6)
    decision_table = _simple_markdown_table(decision_rows) if not decision_rows.empty else "No candidate decisions generated."
    redundancy_rows = redundancy.copy()
    redundancy_numeric_cols = redundancy_rows.select_dtypes(include=[np.number]).columns
    redundancy_rows[redundancy_numeric_cols] = redundancy_rows[redundancy_numeric_cols].round(6)
    redundancy_table = _simple_markdown_table(redundancy_rows) if not redundancy_rows.empty else "No highly correlated factor pairs found."
    exposure_rows = exposure_summary.copy()
    exposure_numeric_cols = exposure_rows.select_dtypes(include=[np.number]).columns
    exposure_rows[exposure_numeric_cols] = exposure_rows[exposure_numeric_cols].round(6)
    exposure_table = _simple_markdown_table(exposure_rows) if not exposure_rows.empty else "No exposure diagnostics generated."
    liquidity_rows = liquidity_summary.copy()
    liquidity_numeric_cols = liquidity_rows.select_dtypes(include=[np.number]).columns
    liquidity_rows[liquidity_numeric_cols] = liquidity_rows[liquidity_numeric_cols].round(6)
    liquidity_table = _simple_markdown_table(liquidity_rows) if not liquidity_rows.empty else "No liquidity diagnostics generated."
    return "\n".join(
        [
            "# Factor Test Suite Report",
            "",
            "## Research Logic",
            "",
            "The default factor module tests whether medium-term price strength is more reliable when it is supported by improving traded amount and lower realized volatility. The suite first ranks factors on the 2015-2023 test period, then checks whether the same candidates survive after 2023.",
            "",
            "## Configuration",
            "",
            f"- Module: `{module_path}`",
            f"- Test set: `{args.test_start}` to `{test_end}`",
            f"- Validation set: `{args.validation_start}` to `{validation_end}`",
            f"- Forward return horizon: `{args.horizon}` trading days",
            f"- Backtest: top/bottom `{args.quantile:g}` long-short, `{args.cost_bps:g}` bps turnover cost",
            f"- Universe filter: `{not args.no_universe}`",
            "",
            "## Test-Selected Candidates",
            "",
            "\n".join(f"- `{factor}`" for factor in candidates) if candidates else "- No candidates selected.",
            "",
            "## Candidate Decisions",
            "",
            decision_table,
            "",
            "## Factor Redundancy",
            "",
            redundancy_table,
            "",
            "## Factor Exposure",
            "",
            exposure_table,
            "",
            "## Factor Liquidity",
            "",
            liquidity_table,
            "",
            "## Combined Metrics",
            "",
            table,
            "",
        ]
    )


def _factor_rank_matrix(factors: pd.DataFrame) -> pd.DataFrame:
    if factors.empty:
        return pd.DataFrame()
    frame = factors[["date", "asset", "factor", "value"]].dropna(subset=["value"]).copy()
    if frame.empty:
        return pd.DataFrame()
    frame["date"] = pd.to_datetime(frame["date"])
    frame["rank_value"] = frame.groupby(["date", "factor"])["value"].rank(pct=True)
    return frame.pivot_table(index=["date", "asset"], columns="factor", values="rank_value", aggfunc="mean")


def _factor_correlation_outputs(factors: pd.DataFrame, threshold: float = 0.80) -> tuple[pd.DataFrame, pd.DataFrame]:
    redundancy_columns = [
        "factor_left",
        "factor_right",
        "rank_corr",
        "abs_rank_corr",
        "overlap_observations",
        "overlap_dates",
    ]
    matrix = _factor_rank_matrix(factors)
    if matrix.empty or len(matrix.columns) < 2:
        return pd.DataFrame(), pd.DataFrame(columns=redundancy_columns)
    corr = matrix.corr(min_periods=20)
    corr.index.name = "factor"
    corr_table = corr.reset_index()

    pairs = []
    columns = list(corr.columns)
    for left_index, left in enumerate(columns):
        for right in columns[left_index + 1 :]:
            value = corr.loc[left, right]
            if pd.isna(value) or abs(value) < threshold:
                continue
            overlap = matrix[[left, right]].dropna()
            pairs.append(
                {
                    "factor_left": left,
                    "factor_right": right,
                    "rank_corr": value,
                    "abs_rank_corr": abs(value),
                    "overlap_observations": len(overlap),
                    "overlap_dates": overlap.index.get_level_values("date").nunique(),
                }
            )
    redundancy = pd.DataFrame(pairs, columns=redundancy_columns)
    if not redundancy.empty:
        redundancy = redundancy.sort_values("abs_rank_corr", ascending=False).reset_index(drop=True)
    return corr_table, redundancy


def _write_exposure_summary(
    store: DataStore,
    factors: pd.DataFrame,
    factor_names: list[str],
    start: str,
    end: str,
    suite_dir: Path,
) -> pd.DataFrame:
    summaries = []
    exposure_dir = suite_dir / "factor_exposure"
    exposure_dir.mkdir(parents=True, exist_ok=True)
    for factor in factor_names:
        result = analyze_factor_exposure(store, factors, factor, start, end)
        factor_dir = exposure_dir / f"factor={factor}"
        factor_dir.mkdir(parents=True, exist_ok=True)
        result.daily.to_parquet(factor_dir / "daily_exposure.parquet", index=False)
        result.daily.to_csv(factor_dir / "daily_exposure.csv", index=False)
        result.summary.to_parquet(factor_dir / "summary.parquet", index=False)
        result.summary.to_csv(factor_dir / "summary.csv", index=False)
        summaries.append(result.summary)
    summary = pd.concat(summaries, ignore_index=True) if summaries else pd.DataFrame()
    if not summary.empty:
        summary = summary.sort_values(["size_rank_corr_abs_mean", "industry_r2_mean"], ascending=[False, False])
        summary.to_parquet(suite_dir / "factor_exposure_summary.parquet", index=False)
        summary.to_csv(suite_dir / "factor_exposure_summary.csv", index=False)
    return summary


def _write_liquidity_summary(
    store: DataStore,
    factors: pd.DataFrame,
    factor_names: list[str],
    start: str,
    end: str,
    horizon: int,
    suite_dir: Path,
) -> pd.DataFrame:
    summaries = []
    liquidity_dir = suite_dir / "factor_liquidity"
    liquidity_dir.mkdir(parents=True, exist_ok=True)
    for factor in factor_names:
        result = analyze_factor_liquidity(store, factors, factor, start, end, horizon=horizon)
        factor_dir = liquidity_dir / f"factor={factor}" / f"horizon={horizon}"
        factor_dir.mkdir(parents=True, exist_ok=True)
        result.bucket_returns.to_parquet(factor_dir / "bucket_returns.parquet", index=False)
        result.bucket_returns.to_csv(factor_dir / "bucket_returns.csv", index=False)
        result.summary.to_parquet(factor_dir / "summary.parquet", index=False)
        result.summary.to_csv(factor_dir / "summary.csv", index=False)
        if not result.summary.empty:
            summaries.append(result.summary)
    summary = pd.concat(summaries, ignore_index=True) if summaries else pd.DataFrame()
    if not summary.empty:
        summary.to_parquet(suite_dir / "factor_liquidity_summary.parquet", index=False)
        summary.to_csv(suite_dir / "factor_liquidity_summary.csv", index=False)
    return summary


def _same_sign(left: float, right: float) -> bool:
    if pd.isna(left) or pd.isna(right) or left == 0 or right == 0:
        return False
    return np.sign(left) == np.sign(right)


def _decision_reasons(row: dict[str, object]) -> list[str]:
    reasons = []
    test_ic = row.get("test_rank_ic_mean", np.nan)
    validation_ic = row.get("validation_rank_ic_mean", np.nan)
    validation_t = abs(row.get("validation_rank_ic_t", np.nan))
    positive_rate = row.get("validation_rank_ic_positive_rate", np.nan)
    monotonicity = row.get("validation_quantile_monotonicity", np.nan)
    coverage = row.get("validation_label_coverage", np.nan)
    annual_return = row.get("validation_annual_return", np.nan)
    max_drawdown = row.get("validation_max_drawdown", np.nan)
    cost_drag = row.get("validation_cost_drag_annual", np.nan)
    turnover = row.get("validation_avg_turnover", np.nan)
    size_abs = row.get("size_rank_corr_abs_mean", np.nan)
    industry_r2 = row.get("industry_r2_mean", np.nan)
    low_liquidity_ic = row.get("low_liquidity_rank_ic_mean", np.nan)
    high_liquidity_ic = row.get("high_liquidity_rank_ic_mean", np.nan)
    low_liquidity_ls = row.get("low_liquidity_long_short_mean", np.nan)
    high_liquidity_ls = row.get("high_liquidity_long_short_mean", np.nan)

    if pd.isna(test_ic):
        reasons.append("missing test IC")
    elif pd.isna(validation_ic):
        reasons.append("missing validation IC")
    elif not _same_sign(test_ic, validation_ic):
        reasons.append("test/validation IC direction mismatch")
    if pd.notna(validation_t) and validation_t < 1.0:
        reasons.append("weak validation IC t-stat")
    if pd.notna(positive_rate) and positive_rate < 0.52:
        reasons.append("low validation IC hit rate")
    if pd.notna(monotonicity) and abs(monotonicity) < 0.15:
        reasons.append("weak quantile monotonicity")
    if pd.notna(coverage) and coverage < 0.95:
        reasons.append("low label coverage")
    if pd.notna(annual_return) and annual_return < 0:
        reasons.append("negative validation backtest return")
    if pd.notna(max_drawdown) and max_drawdown < -0.25:
        reasons.append("large validation drawdown")
    if pd.notna(cost_drag) and cost_drag > 0.10:
        reasons.append("high annualized cost drag")
    if pd.notna(turnover) and turnover > 1.0:
        reasons.append("high daily turnover")
    if pd.notna(size_abs) and size_abs > 0.30:
        reasons.append("large size exposure")
    if pd.notna(industry_r2) and industry_r2 > 0.20:
        reasons.append("large industry exposure")
    if pd.notna(low_liquidity_ic) and pd.notna(high_liquidity_ic) and abs(low_liquidity_ic) > abs(high_liquidity_ic) * 2.0:
        reasons.append("IC concentrated in low-liquidity bucket")
    if pd.notna(low_liquidity_ls) and pd.notna(high_liquidity_ls) and abs(low_liquidity_ls) > abs(high_liquidity_ls) * 2.0:
        reasons.append("long-short return concentrated in low-liquidity bucket")
    return reasons


def _factor_exposure_row(exposure_summary: pd.DataFrame, factor: str) -> pd.Series:
    if exposure_summary.empty or "factor" not in exposure_summary:
        return pd.Series(dtype="object")
    rows = exposure_summary[exposure_summary["factor"] == factor]
    return rows.iloc[0] if not rows.empty else pd.Series(dtype="object")


def _factor_liquidity_stats(liquidity_summary: pd.DataFrame, factor: str) -> dict[str, float]:
    if liquidity_summary.empty or not {"factor", "liquidity_bucket"}.issubset(liquidity_summary.columns):
        return {}
    rows = liquidity_summary[liquidity_summary["factor"] == factor].copy()
    if rows.empty:
        return {}
    rows = rows.sort_values("liquidity_bucket")
    low = rows.iloc[0]
    high = rows.iloc[-1]
    return {
        "low_liquidity_bucket": low.get("liquidity_bucket", np.nan),
        "high_liquidity_bucket": high.get("liquidity_bucket", np.nan),
        "low_liquidity_rank_ic_mean": low.get("rank_ic_mean", np.nan),
        "high_liquidity_rank_ic_mean": high.get("rank_ic_mean", np.nan),
        "low_liquidity_long_short_mean": low.get("long_short_mean", np.nan),
        "high_liquidity_long_short_mean": high.get("long_short_mean", np.nan),
    }


def _build_candidate_decisions(
    combined: pd.DataFrame,
    exposure_summary: pd.DataFrame | None = None,
    liquidity_summary: pd.DataFrame | None = None,
) -> pd.DataFrame:
    if combined.empty or not {"factor", "split"}.issubset(combined.columns):
        return pd.DataFrame()

    exposure_summary = exposure_summary if exposure_summary is not None else pd.DataFrame()
    liquidity_summary = liquidity_summary if liquidity_summary is not None else pd.DataFrame()
    rows = []
    for factor, group in combined.groupby("factor"):
        test = group[group["split"].astype(str).str.contains("test", case=False, na=False)]
        validation = group[group["split"].astype(str).str.contains("validation", case=False, na=False)]
        if test.empty or validation.empty:
            continue
        test_row = test.iloc[0]
        validation_row = validation.iloc[0]
        test_ic = test_row.get("rank_ic_mean", np.nan)
        validation_ic = validation_row.get("rank_ic_mean", np.nan)
        validation_ir = validation_row.get("rank_ic_ir", np.nan)
        validation_t = validation_row.get("rank_ic_t", np.nan)
        validation_sharpe = validation_row.get("sharpe", np.nan)
        validation_calmar = validation_row.get("calmar", np.nan)
        validation_annual_return = validation_row.get("annual_return", np.nan)
        validation_cost_drag = validation_row.get("cost_drag_annual", np.nan)
        exposure_row = _factor_exposure_row(exposure_summary, factor)
        liquidity_stats = _factor_liquidity_stats(liquidity_summary, factor)
        size_abs = exposure_row.get("size_rank_corr_abs_mean", np.nan)
        industry_r2 = exposure_row.get("industry_r2_mean", np.nan)

        score = 0.0
        score += min(abs(validation_ic) * 100.0, 3.0) if pd.notna(validation_ic) else 0.0
        score += min(abs(validation_ir), 2.0) if pd.notna(validation_ir) else 0.0
        score += min(abs(validation_t) / 2.0, 1.5) if pd.notna(validation_t) else 0.0
        score += max(min(validation_sharpe, 2.0), -2.0) * 0.5 if pd.notna(validation_sharpe) else 0.0
        score += max(min(validation_calmar, 2.0), -2.0) * 0.25 if pd.notna(validation_calmar) else 0.0
        score += min(max(validation_annual_return, -0.5), 0.5) if pd.notna(validation_annual_return) else 0.0
        score -= min(max(validation_cost_drag, 0.0), 0.25) * 2.0 if pd.notna(validation_cost_drag) else 0.0
        score -= min(max(size_abs - 0.20, 0.0), 0.40) if pd.notna(size_abs) else 0.0
        score -= min(max(industry_r2 - 0.10, 0.0), 0.40) if pd.notna(industry_r2) else 0.0
        if _same_sign(test_ic, validation_ic):
            score += 1.0
        else:
            score -= 1.0

        row = {
            "factor": factor,
            "decision_score": score,
            "decision": "",
            "recommended_direction": "long_high" if pd.notna(validation_ic) and validation_ic >= 0 else "long_low",
            "test_rank_ic_mean": test_ic,
            "validation_rank_ic_mean": validation_ic,
            "validation_rank_ic_ir": validation_ir,
            "validation_rank_ic_t": validation_t,
            "validation_rank_ic_positive_rate": validation_row.get("rank_ic_positive_rate", np.nan),
            "validation_quantile_monotonicity": validation_row.get("quantile_monotonicity", np.nan),
            "validation_label_coverage": validation_row.get("label_coverage", np.nan),
            "validation_annual_return": validation_annual_return,
            "validation_sharpe": validation_sharpe,
            "validation_calmar": validation_calmar,
            "validation_max_drawdown": validation_row.get("max_drawdown", np.nan),
            "validation_avg_turnover": validation_row.get("avg_turnover", np.nan),
            "validation_cost_drag_annual": validation_cost_drag,
            "size_rank_corr_abs_mean": size_abs,
            "industry_r2_mean": industry_r2,
        }
        row.update(liquidity_stats)
        reasons = _decision_reasons(row)
        if score >= 2.0 and not reasons:
            row["decision"] = "promote"
        elif score <= 0.0 or len(reasons) >= 5:
            row["decision"] = "reject"
        else:
            row["decision"] = "review"
        row["reasons"] = "; ".join(reasons) if reasons else "passes default research gates"
        rows.append(row)

    out = pd.DataFrame(rows)
    if out.empty:
        return out
    return out.sort_values(["decision_score", "validation_rank_ic_mean"], ascending=[False, False]).reset_index(drop=True)


def _simple_markdown_table(frame: pd.DataFrame) -> str:
    if frame.empty:
        return ""
    text = frame.fillna("").astype(str)
    columns = list(text.columns)
    header = "| " + " | ".join(columns) + " |"
    separator = "| " + " | ".join("---" for _ in columns) + " |"
    body = ["| " + " | ".join(row[column] for column in columns) + " |" for _, row in text.iterrows()]
    return "\n".join([header, separator] + body)


def main() -> int:
    args = parse_args()
    store = DataStore(Path(args.root))
    module_path = Path(args.module)
    suite_dir = Path(args.out_dir) / args.name / f"horizon={args.horizon}"
    suite_dir.mkdir(parents=True, exist_ok=True)

    validation_end = _available_end(store, args.validation_start, args.validation_end, args.horizon)
    test_end = min(pd.Timestamp(args.test_end), pd.Timestamp("2023-12-31")).strftime("%Y-%m-%d")

    if args.report_only:
        combined_path = suite_dir / "combined_metrics.csv"
        ranking_path = suite_dir / "test_2015_2023" / "ranking.csv"
        if not combined_path.exists() or not ranking_path.exists():
            raise FileNotFoundError("report-only mode requires existing combined_metrics.csv and test ranking.csv")
        combined = pd.read_csv(combined_path)
        test_ranking = pd.read_csv(ranking_path)
        candidates = test_ranking["factor"].head(args.top_n).tolist() if not test_ranking.empty else []
        exposure_summary_path = suite_dir / "factor_exposure_summary.csv"
        exposure_summary = pd.read_csv(exposure_summary_path) if exposure_summary_path.exists() else pd.DataFrame()
        liquidity_summary_path = suite_dir / "factor_liquidity_summary.csv"
        liquidity_summary = pd.read_csv(liquidity_summary_path) if liquidity_summary_path.exists() else pd.DataFrame()
        decisions = _build_candidate_decisions(combined, exposure_summary, liquidity_summary)
        if not decisions.empty:
            decisions.to_parquet(suite_dir / "candidate_decisions.parquet", index=False)
            decisions.to_csv(suite_dir / "candidate_decisions.csv", index=False)
        factors_path = suite_dir / "factors.parquet"
        correlation = pd.DataFrame()
        redundancy = pd.DataFrame()
        if factors_path.exists():
            factors_for_corr = pd.read_parquet(factors_path)
            correlation, redundancy = _factor_correlation_outputs(factors_for_corr)
            if not correlation.empty:
                correlation.to_parquet(suite_dir / "factor_correlation.parquet", index=False)
                correlation.to_csv(suite_dir / "factor_correlation.csv", index=False)
            redundancy.to_parquet(suite_dir / "factor_redundancy.parquet", index=False)
            redundancy.to_csv(suite_dir / "factor_redundancy.csv", index=False)
        report = _markdown_report(
            args,
            module_path,
            test_end,
            validation_end,
            candidates,
            combined,
            decisions,
            redundancy,
            exposure_summary,
            liquidity_summary,
        )
        (suite_dir / "report.md").write_text(report, encoding="utf-8")
        print(f"report: {suite_dir / 'report.md'}")
        return 0

    factors = build_custom_factors(store, module_path, args.test_start, validation_end)
    factors_path = suite_dir / "factors.parquet"
    factors.to_parquet(factors_path, index=False)
    factor_names = sorted(factors["factor"].dropna().unique().tolist())
    print(f"built {len(factors):,} factor rows for {len(factor_names)} factors: {factors_path}")

    split_ranges = {
        "test_2015_2023": (args.test_start, test_end),
        "validation_after_2023": (args.validation_start, validation_end),
    }
    rankings = {}
    for split_name, (start, end) in split_ranges.items():
        split_dir = suite_dir / split_name
        split_dir.mkdir(parents=True, exist_ok=True)
        rankings[split_name] = _write_evaluation(
            store,
            factors,
            factor_names,
            split_name,
            start,
            end,
            args.horizon,
            split_dir,
        )

    test_ranking = rankings["test_2015_2023"]
    candidates = test_ranking["factor"].head(args.top_n).tolist() if not test_ranking.empty else []
    backtest_summaries = []
    for split_name, (start, end) in split_ranges.items():
        for factor in candidates:
            out_dir = suite_dir / split_name / "backtests" / f"factor={factor}" / f"quantile={args.quantile:g}"
            summary = _write_backtest(
                store,
                factors,
                factor,
                start,
                end,
                args.quantile,
                args.cost_bps,
                not args.no_universe,
                out_dir,
            )
            backtest_summaries.append(summary.assign(split=split_name))
            print(f"[{split_name}] backtested {factor}")

    backtest_summary = pd.concat(backtest_summaries, ignore_index=True) if backtest_summaries else pd.DataFrame()
    if not backtest_summary.empty:
        backtest_summary.to_parquet(suite_dir / "backtest_summary.parquet", index=False)
        backtest_summary.to_csv(suite_dir / "backtest_summary.csv", index=False)

    eval_summary = pd.concat(rankings.values(), ignore_index=True) if rankings else pd.DataFrame()
    combined = eval_summary.merge(
        backtest_summary,
        on=["split", "factor"],
        how="left",
        suffixes=("_eval", "_backtest"),
    )
    if not combined.empty:
        combined.to_parquet(suite_dir / "combined_metrics.parquet", index=False)
        combined.to_csv(suite_dir / "combined_metrics.csv", index=False)

    correlation, redundancy = _factor_correlation_outputs(factors)
    if not correlation.empty:
        correlation.to_parquet(suite_dir / "factor_correlation.parquet", index=False)
        correlation.to_csv(suite_dir / "factor_correlation.csv", index=False)
    redundancy.to_parquet(suite_dir / "factor_redundancy.parquet", index=False)
    redundancy.to_csv(suite_dir / "factor_redundancy.csv", index=False)

    exposure_summary = _write_exposure_summary(store, factors, factor_names, args.test_start, validation_end, suite_dir)
    liquidity_summary = _write_liquidity_summary(
        store,
        factors,
        factor_names,
        args.test_start,
        validation_end,
        args.horizon,
        suite_dir,
    )

    decisions = _build_candidate_decisions(combined, exposure_summary, liquidity_summary)
    if not decisions.empty:
        decisions.to_parquet(suite_dir / "candidate_decisions.parquet", index=False)
        decisions.to_csv(suite_dir / "candidate_decisions.csv", index=False)

    report = _markdown_report(
        args,
        module_path,
        test_end,
        validation_end,
        candidates,
        combined,
        decisions,
        redundancy,
        exposure_summary,
        liquidity_summary,
    )
    (suite_dir / "report.md").write_text(report, encoding="utf-8")

    print(f"report: {suite_dir / 'report.md'}")
    if not decisions.empty:
        print(decisions.to_string(index=False))
    if not redundancy.empty:
        print(redundancy.to_string(index=False))
    if not exposure_summary.empty:
        print(exposure_summary.to_string(index=False))
    if not liquidity_summary.empty:
        print(liquidity_summary.to_string(index=False))
    if not combined.empty:
        print(combined.to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
