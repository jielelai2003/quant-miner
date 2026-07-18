"""Streamlit dashboard for factor research results."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

try:
    import streamlit as st
except ModuleNotFoundError as exc:  # pragma: no cover - only used at app startup
    raise SystemExit("streamlit is not installed. Run: pip install streamlit plotly") from exc


ROOT = Path("data/lake/gold")


def _read_table(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    if path.suffix == ".csv":
        return pd.read_csv(path)
    return pd.read_parquet(path)


def _experiment_dirs(root: Path) -> list[Path]:
    base = root / "experiments"
    smoke = root / "experiments_smoke"
    dirs: list[Path] = []
    for parent in [base, smoke]:
        if parent.exists():
            dirs.extend(sorted(path for path in parent.glob("*/*") if path.is_dir() and path.name.startswith("horizon=")))
    return dirs


def _suite_dirs(root: Path) -> list[Path]:
    base = root / "factor_test_suites"
    if not base.exists():
        return []
    return sorted(path for path in base.glob("*/*") if path.is_dir() and path.name.startswith("horizon="))


def _backtest_dirs(root: Path) -> list[Path]:
    base = root / "backtests"
    smoke = root / "backtests_smoke"
    neutral_smoke = root / "backtests_neutral_smoke"
    dirs: list[Path] = []
    for parent in [base, smoke, neutral_smoke]:
        if parent.exists():
            dirs.extend(sorted(path for path in parent.glob("factor=*/quantile=*") if path.is_dir()))
            dirs.extend(sorted(path for path in parent.glob("*/*/factor=*/quantile=*") if path.is_dir()))
    return dirs


def _label(path: Path, root: Path = ROOT) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def _factor_dirs(experiment_dir: Path) -> list[Path]:
    return sorted(path for path in experiment_dir.glob("factor=*") if path.is_dir())


def _factor_name(path: Path) -> str:
    return path.name.split("=", 1)[1] if "=" in path.name else path.name


def _format_percent_frame(frame: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    out = frame.copy()
    for column in columns:
        if column in out:
            out[column] = out[column].map(lambda value: f"{value:.2%}" if pd.notna(value) else "")
    return out


def _format_numeric_frame(frame: pd.DataFrame, digits: int = 4) -> pd.DataFrame:
    out = frame.copy()
    for column in out.select_dtypes(include="number").columns:
        out[column] = out[column].map(lambda value: f"{value:.{digits}f}" if pd.notna(value) else "")
    return out


def _backtest_path(suite_dir: Path, split: str, factor: str) -> Path | None:
    base = suite_dir / split / "backtests" / f"factor={factor}"
    if not base.exists():
        return None
    candidates = sorted(path for path in base.glob("quantile=*") if path.is_dir())
    return candidates[0] if candidates else None


def system_health_view(root: Path) -> None:
    st.subheader("System Health")
    data_root = root.parent
    calendar = _read_table(data_root / "metadata" / "trading_calendar.parquet")
    symbols = _read_table(data_root / "metadata" / "symbols.parquet")
    suites = _suite_dirs(root)
    experiments = _experiment_dirs(root)
    backtests = _backtest_dirs(root)

    c1, c2, c3, c4 = st.columns(4)
    if not calendar.empty and "date" in calendar:
        calendar["date"] = pd.to_datetime(calendar["date"])
        trading = calendar[calendar["is_trading_day"]] if "is_trading_day" in calendar else calendar
        c1.metric("Trading Days", f"{len(trading):,}")
        c2.metric("Latest Calendar Date", str(calendar["date"].max().date()))
    else:
        c1.metric("Trading Days", "N/A")
        c2.metric("Latest Calendar Date", "N/A")
    c3.metric("Symbols", f"{len(symbols):,}" if not symbols.empty else "N/A")
    c4.metric("Gold Artifacts", f"{len(list(root.glob('*'))):,}" if root.exists() else "0")

    a1, a2, a3 = st.columns(3)
    a1.metric("Test Suites", len(suites))
    a2.metric("Experiments", len(experiments))
    a3.metric("Backtests", len(backtests))

    if suites:
        rows = []
        for suite in suites:
            combined = _read_table(suite / "combined_metrics.csv")
            report = suite / "report.md"
            rows.append(
                {
                    "suite": _label(suite, root),
                    "factors": combined["factor"].nunique() if not combined.empty and "factor" in combined else 0,
                    "rows": len(combined),
                    "has_report": report.exists(),
                    "modified": pd.Timestamp.fromtimestamp(max(path.stat().st_mtime for path in suite.rglob("*") if path.is_file())),
                }
            )
        st.caption("Latest Test Suites")
        st.dataframe(pd.DataFrame(rows).sort_values("modified", ascending=False), use_container_width=True, hide_index=True)

    with st.expander("Useful Commands", expanded=True):
        st.code(
            "\n".join(
                [
                    "python -m streamlit run tools\\research_dashboard.py",
                    "python tools\\run_factor_test_suite.py",
                    "python tools\\plot_factor_test_suite.py",
                    "python tools\\check_tushare_backfill.py --start-date 20000101",
                ]
            ),
            language="powershell",
        )


def ranking_view(experiment_dir: Path) -> str | None:
    ranking = _read_table(experiment_dir / "ranking.csv")
    if ranking.empty:
        ranking = _read_table(experiment_dir / "ranking.parquet")
    if ranking.empty:
        st.info("当前实验目录没有 ranking 文件。")
        return None

    st.subheader("Factor Ranking")
    metric_cols = [
        col
        for col in [
            "rank_ic_mean",
            "rank_ic_ir",
            "rank_ic_t",
            "rank_ic_positive_rate",
            "long_short_mean",
            "long_short_t",
            "long_short_win_rate",
            "quantile_monotonicity",
            "label_coverage",
            "rank_ic_ir_abs",
        ]
        if col in ranking
    ]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Factors", len(ranking))
    if "rank_ic_ir_abs" in ranking:
        c2.metric("Best |IC IR|", f"{ranking['rank_ic_ir_abs'].max():.3f}")
    if "observations" in ranking:
        c3.metric("Observations", f"{int(ranking['observations'].sum()):,}")
    if "dates" in ranking:
        c4.metric("Dates", f"{int(ranking['dates'].max()):,}")

    sort_col = st.selectbox("Sort by", metric_cols or ranking.columns.tolist(), index=0)
    ascending = st.toggle("Ascending", value=False)
    display = ranking.sort_values(sort_col, ascending=ascending)
    st.dataframe(display, use_container_width=True, hide_index=True)

    factors = ranking["factor"].dropna().astype(str).tolist() if "factor" in ranking else []
    return st.selectbox("Factor", factors, index=0) if factors else None


def factor_detail_view(experiment_dir: Path, factor: str) -> None:
    factor_dir = experiment_dir / f"factor={factor}"
    st.subheader(factor)

    ic = _read_table(factor_dir / "ic.parquet")
    qret = _read_table(factor_dir / "quantile_returns.parquet")
    long_short = _read_table(factor_dir / "long_short.parquet")
    period_summary = _read_table(factor_dir / "period_summary.parquet")
    summary = _read_table(factor_dir / "summary.parquet")

    if not summary.empty:
        st.caption("Summary")
        st.dataframe(summary, use_container_width=True, hide_index=True)

    left, right = st.columns(2)
    with left:
        if not ic.empty and {"date", "rank_ic"}.issubset(ic.columns):
            ic["date"] = pd.to_datetime(ic["date"])
            ic["rank_ic_ma20"] = ic["rank_ic"].rolling(20, min_periods=5).mean()
            fig = go.Figure()
            fig.add_trace(go.Scatter(x=ic["date"], y=ic["rank_ic"], name="Rank IC", mode="lines"))
            fig.add_trace(go.Scatter(x=ic["date"], y=ic["rank_ic_ma20"], name="20D MA", mode="lines"))
            fig.update_layout(height=320, margin=dict(l=10, r=10, t=30, b=10), yaxis_title="Rank IC")
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("没有 IC 数据。")

    with right:
        long_short_col = (
            "long_short_return"
            if "long_short_return" in long_short.columns
            else "long_short"
            if "long_short" in long_short.columns
            else None
        )
        if not long_short.empty and "date" in long_short.columns and long_short_col:
            long_short["date"] = pd.to_datetime(long_short["date"])
            long_short["equity"] = (1.0 + long_short[long_short_col].fillna(0.0)).cumprod()
            fig = px.line(long_short, x="date", y="equity", title="Long-Short Equity")
            fig.update_layout(height=320, margin=dict(l=10, r=10, t=30, b=10), yaxis_title="Equity")
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("没有多空收益数据。")

    if not qret.empty:
        st.caption("Quantile Returns")
        date_col = "date" if "date" in qret else None
        quantile_col = "quantile" if "quantile" in qret else None
        return_col = (
            "forward_return"
            if "forward_return" in qret
            else "return"
            if "return" in qret
            else "mean_return"
            if "mean_return" in qret
            else None
        )
        if date_col and quantile_col and return_col:
            qret[date_col] = pd.to_datetime(qret[date_col])
            fig = px.line(qret, x=date_col, y=return_col, color=quantile_col, title="Quantile Return")
            fig.update_layout(height=360, margin=dict(l=10, r=10, t=30, b=10))
            st.plotly_chart(fig, use_container_width=True)
        st.dataframe(qret, use_container_width=True, hide_index=True)

    if not period_summary.empty:
        st.caption("Period Stability")
        yearly = period_summary[period_summary["period_type"] == "year"] if "period_type" in period_summary else pd.DataFrame()
        if not yearly.empty and {"period", "rank_ic_mean"}.issubset(yearly.columns):
            fig = px.bar(yearly, x="period", y="rank_ic_mean", title="Yearly Rank IC Mean")
            fig.update_layout(height=320, margin=dict(l=10, r=10, t=30, b=10))
            st.plotly_chart(fig, use_container_width=True)
        st.dataframe(_format_numeric_frame(period_summary), use_container_width=True, hide_index=True)


def suite_overview_view(suite_dir: Path) -> str | None:
    combined = _read_table(suite_dir / "combined_metrics.csv")
    if combined.empty:
        combined = _read_table(suite_dir / "combined_metrics.parquet")
    decisions = _read_table(suite_dir / "candidate_decisions.csv")
    if decisions.empty:
        decisions = _read_table(suite_dir / "candidate_decisions.parquet")
    redundancy = _read_table(suite_dir / "factor_redundancy.csv")
    if redundancy.empty:
        redundancy = _read_table(suite_dir / "factor_redundancy.parquet")
    correlation = _read_table(suite_dir / "factor_correlation.csv")
    if correlation.empty:
        correlation = _read_table(suite_dir / "factor_correlation.parquet")
    exposure_summary = _read_table(suite_dir / "factor_exposure_summary.csv")
    if exposure_summary.empty:
        exposure_summary = _read_table(suite_dir / "factor_exposure_summary.parquet")
    liquidity_summary = _read_table(suite_dir / "factor_liquidity_summary.csv")
    if liquidity_summary.empty:
        liquidity_summary = _read_table(suite_dir / "factor_liquidity_summary.parquet")
    if combined.empty:
        st.info("当前测试套件没有 combined_metrics 文件。")
        return None

    st.subheader("Factor Test Suite")
    factors = combined["factor"].dropna().astype(str).unique().tolist()
    splits = combined["split"].dropna().astype(str).unique().tolist()
    validation = combined[combined["split"].astype(str).str.contains("validation", case=False, na=False)]

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Factors", len(factors))
    c2.metric("Splits", len(splits))
    if "rank_ic_mean" in validation and not validation.empty:
        best = validation.sort_values("rank_ic_mean", ascending=False).iloc[0]
        c3.metric("Best Validation IC", f"{best['rank_ic_mean']:.4f}", best["factor"])
    if "sharpe" in validation and not validation.empty:
        best_bt = validation.sort_values("sharpe", ascending=False).iloc[0]
        c4.metric("Best Validation Sharpe", f"{best_bt['sharpe']:.2f}", best_bt["factor"])

    left, right = st.columns([1.2, 1.0])
    with left:
        if {"factor", "split", "rank_ic_mean"}.issubset(combined.columns):
            fig = px.bar(
                combined,
                x="factor",
                y="rank_ic_mean",
                color="split",
                barmode="group",
                title="Rank IC Mean: Test vs Validation",
                color_discrete_sequence=px.colors.qualitative.Set2,
            )
            fig.update_layout(height=360, margin=dict(l=10, r=10, t=40, b=80), yaxis_title="Rank IC Mean")
            st.plotly_chart(fig, use_container_width=True)
    with right:
        if {"factor", "split", "rank_ic_mean"}.issubset(combined.columns):
            pivot = combined.pivot(index="factor", columns="split", values="rank_ic_mean").reset_index()
            split_cols = [col for col in pivot.columns if col != "factor"]
            if len(split_cols) >= 2:
                fig = px.scatter(
                    pivot,
                    x=split_cols[0],
                    y=split_cols[1],
                    text="factor",
                    title="IC Stability",
                )
                fig.add_shape(type="line", x0=0, y0=0, x1=1, y1=1, xref="paper", yref="paper", line=dict(color="#999", dash="dot"))
                fig.update_traces(textposition="top center")
                fig.update_layout(height=360, margin=dict(l=10, r=10, t=40, b=10))
                st.plotly_chart(fig, use_container_width=True)

    stability = _suite_stability_table(combined)
    if not decisions.empty:
        st.caption("Candidate Decisions")
        st.dataframe(_format_numeric_frame(decisions), use_container_width=True, hide_index=True)

    if not redundancy.empty:
        st.caption("Factor Redundancy")
        st.dataframe(_format_numeric_frame(redundancy), use_container_width=True, hide_index=True)

    if not exposure_summary.empty:
        st.caption("Factor Exposure")
        st.dataframe(_format_numeric_frame(exposure_summary), use_container_width=True, hide_index=True)

    if not liquidity_summary.empty:
        st.caption("Factor Liquidity")
        st.dataframe(_format_numeric_frame(liquidity_summary), use_container_width=True, hide_index=True)

    if not correlation.empty:
        factor_col = "factor" if "factor" in correlation.columns else correlation.columns[0]
        heatmap = correlation.set_index(factor_col)
        numeric_heatmap = heatmap.apply(pd.to_numeric, errors="coerce")
        if not numeric_heatmap.empty:
            fig = px.imshow(
                numeric_heatmap,
                color_continuous_scale="RdBu_r",
                zmin=-1,
                zmax=1,
                title="Cross-Sectional Rank Correlation",
            )
            fig.update_layout(height=360, margin=dict(l=10, r=10, t=40, b=10))
            st.plotly_chart(fig, use_container_width=True)

    if not stability.empty:
        st.caption("Stability Table")
        st.dataframe(_format_numeric_frame(stability), use_container_width=True, hide_index=True)

    report = suite_dir / "report.md"
    if report.exists():
        with st.expander("Research Report", expanded=False):
            st.markdown(report.read_text(encoding="utf-8"))

    default_factor = (
        decisions.iloc[0]["factor"]
        if not decisions.empty and "factor" in decisions
        else stability.iloc[0]["factor"]
        if not stability.empty and "factor" in stability
        else factors[0]
    )
    index = factors.index(default_factor) if default_factor in factors else 0
    return st.selectbox("Factor Detail", factors, index=index)


def _suite_stability_table(combined: pd.DataFrame) -> pd.DataFrame:
    if combined.empty or not {"factor", "split"}.issubset(combined.columns):
        return pd.DataFrame()

    rows = []
    for factor, group in combined.groupby("factor"):
        test = group[group["split"].astype(str).str.contains("test", case=False, na=False)]
        validation = group[group["split"].astype(str).str.contains("validation", case=False, na=False)]
        if test.empty or validation.empty:
            continue
        test_row = test.iloc[0]
        validation_row = validation.iloc[0]
        test_ic = test_row.get("rank_ic_mean", float("nan"))
        validation_ic = validation_row.get("rank_ic_mean", float("nan"))
        rows.append(
            {
                "factor": factor,
                "test_ic": test_ic,
                "validation_ic": validation_ic,
                "ic_decay": validation_ic - test_ic,
                "test_ic_ir": test_row.get("rank_ic_ir", float("nan")),
                "validation_ic_ir": validation_row.get("rank_ic_ir", float("nan")),
                "validation_ic_t": validation_row.get("rank_ic_t", float("nan")),
                "validation_ic_positive_rate": validation_row.get("rank_ic_positive_rate", float("nan")),
                "validation_monotonicity": validation_row.get("quantile_monotonicity", float("nan")),
                "validation_label_coverage": validation_row.get("label_coverage", float("nan")),
                "test_sharpe": test_row.get("sharpe", float("nan")),
                "validation_sharpe": validation_row.get("sharpe", float("nan")),
                "validation_calmar": validation_row.get("calmar", float("nan")),
                "validation_max_drawdown": validation_row.get("max_drawdown", float("nan")),
                "validation_avg_turnover": validation_row.get("avg_turnover", float("nan")),
                "validation_cost_drag_annual": validation_row.get("cost_drag_annual", float("nan")),
            }
        )
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    out["score"] = out["validation_ic"].fillna(0) + 0.25 * out["validation_ic_ir"].fillna(0) + 0.10 * out["validation_sharpe"].fillna(0)
    return out.sort_values("score", ascending=False).drop(columns=["score"]).reset_index(drop=True)


def suite_factor_detail_view(suite_dir: Path, factor: str) -> None:
    st.subheader(factor)
    split_dirs = [path for path in [suite_dir / "test_2015_2023", suite_dir / "validation_after_2023"] if path.exists()]
    if not split_dirs:
        split_dirs = sorted(path for path in suite_dir.iterdir() if path.is_dir() and (path / f"factor={factor}").exists())

    tabs = st.tabs(["IC & Quantiles", "Backtest", "Raw Tables"])
    with tabs[0]:
        left, right = st.columns(2)
        with left:
            fig = go.Figure()
            for split_dir in split_dirs:
                ic = _read_table(split_dir / f"factor={factor}" / "ic.parquet")
                if ic.empty or not {"date", "rank_ic"}.issubset(ic.columns):
                    continue
                ic["date"] = pd.to_datetime(ic["date"])
                ic["rank_ic_ma20"] = ic["rank_ic"].rolling(20, min_periods=5).mean()
                fig.add_trace(go.Scatter(x=ic["date"], y=ic["rank_ic_ma20"], name=f"{split_dir.name} 20D IC", mode="lines"))
            fig.update_layout(height=360, margin=dict(l=10, r=10, t=30, b=10), title="Rank IC 20D MA", yaxis_title="Rank IC")
            st.plotly_chart(fig, use_container_width=True)
        with right:
            qframes = []
            for split_dir in split_dirs:
                qret = _read_table(split_dir / f"factor={factor}" / "quantile_returns.parquet")
                if not qret.empty:
                    qret = qret.copy()
                    qret["split"] = split_dir.name
                    qframes.append(qret)
            if qframes:
                qret = pd.concat(qframes, ignore_index=True)
                ret_col = "forward_return" if "forward_return" in qret else "return" if "return" in qret else None
                if ret_col and "quantile" in qret:
                    grouped = qret.groupby(["split", "quantile"])[ret_col].mean().reset_index()
                    fig = px.bar(grouped, x="quantile", y=ret_col, color="split", barmode="group", title="Average Quantile Forward Return")
                    fig.update_layout(height=360, margin=dict(l=10, r=10, t=30, b=10), yaxis_tickformat=".2%")
                    st.plotly_chart(fig, use_container_width=True)

    with tabs[1]:
        _suite_backtest_view(suite_dir, factor)

    with tabs[2]:
        combined = _read_table(suite_dir / "combined_metrics.csv")
        if not combined.empty:
            st.caption("Combined Metrics")
            st.dataframe(combined[combined["factor"] == factor], use_container_width=True, hide_index=True)
        for split_dir in split_dirs:
            summary = _read_table(split_dir / f"factor={factor}" / "summary.parquet")
            if not summary.empty:
                st.caption(f"{split_dir.name} Evaluation Summary")
                st.dataframe(summary, use_container_width=True, hide_index=True)
            period_summary = _read_table(split_dir / f"factor={factor}" / "period_summary.parquet")
            if not period_summary.empty:
                st.caption(f"{split_dir.name} Period Stability")
                st.dataframe(_format_numeric_frame(period_summary), use_container_width=True, hide_index=True)


def _suite_backtest_view(suite_dir: Path, factor: str) -> None:
    daily_frames = []
    drawdown_frames = []
    annual_frames = []
    summary_frames = []
    for split in ["test_2015_2023", "validation_after_2023"]:
        backtest_dir = _backtest_path(suite_dir, split, factor)
        if backtest_dir is None:
            continue
        daily = _read_table(backtest_dir / "daily_returns.parquet")
        drawdown = _read_table(backtest_dir / "drawdown.parquet")
        annual = _read_table(backtest_dir / "annual_returns.parquet")
        summary = _read_table(backtest_dir / "summary.parquet")
        if not daily.empty:
            daily["date"] = pd.to_datetime(daily["date"])
            daily["split"] = split
            daily_frames.append(daily)
        if not drawdown.empty:
            drawdown["date"] = pd.to_datetime(drawdown["date"])
            drawdown["split"] = split
            drawdown_frames.append(drawdown)
        if not annual.empty:
            annual["split"] = split
            annual_frames.append(annual)
        if not summary.empty:
            summary["split"] = split
            summary_frames.append(summary)

    if summary_frames:
        summary = pd.concat(summary_frames, ignore_index=True)
        st.dataframe(_format_numeric_frame(summary), use_container_width=True, hide_index=True)

    left, right = st.columns(2)
    with left:
        if daily_frames:
            daily = pd.concat(daily_frames, ignore_index=True)
            fig = px.line(daily, x="date", y="equity", color="split", title="Long-Short Equity")
            fig.update_layout(height=360, margin=dict(l=10, r=10, t=30, b=10))
            st.plotly_chart(fig, use_container_width=True)
    with right:
        if drawdown_frames:
            drawdown = pd.concat(drawdown_frames, ignore_index=True)
            fig = px.area(drawdown, x="date", y="drawdown", color="split", title="Drawdown")
            fig.update_layout(height=360, margin=dict(l=10, r=10, t=30, b=10), yaxis_tickformat=".1%")
            st.plotly_chart(fig, use_container_width=True)

    if annual_frames:
        annual = pd.concat(annual_frames, ignore_index=True)
        fig = px.bar(annual, x="year", y="return", color="split", barmode="group", title="Annual Returns")
        fig.update_layout(height=360, margin=dict(l=10, r=10, t=30, b=10), yaxis_tickformat=".1%")
        st.plotly_chart(fig, use_container_width=True)


def backtest_view(backtest_dir: Path) -> None:
    st.subheader("Backtest Report")
    summary = _read_table(backtest_dir / "summary.parquet")
    daily = _read_table(backtest_dir / "daily_returns.parquet")
    annual = _read_table(backtest_dir / "annual_returns.parquet")
    monthly = _read_table(backtest_dir / "monthly_returns.parquet")
    drawdown = _read_table(backtest_dir / "drawdown.parquet")

    if not summary.empty:
        row = summary.iloc[0]
        c1, c2, c3, c4, c5, c6 = st.columns(6)
        c1.metric("Annual Return", f"{row.get('annual_return', float('nan')):.2%}")
        c2.metric("Annual Vol", f"{row.get('annual_vol', float('nan')):.2%}")
        c3.metric("Sharpe", f"{row.get('sharpe', float('nan')):.2f}")
        c4.metric("Max DD", f"{row.get('max_drawdown', float('nan')):.2%}")
        c5.metric("Turnover", f"{row.get('avg_turnover', float('nan')):.2f}")
        c6.metric("Cost Drag", f"{row.get('cost_drag_annual', float('nan')):.2%}")
        st.dataframe(summary, use_container_width=True, hide_index=True)
    else:
        st.info("当前回测目录没有 summary.parquet。")

    left, right = st.columns(2)
    with left:
        if not daily.empty and {"date", "equity"}.issubset(daily.columns):
            daily["date"] = pd.to_datetime(daily["date"])
            fig = px.line(daily, x="date", y="equity", title="Equity Curve")
            fig.update_layout(height=330, margin=dict(l=10, r=10, t=30, b=10))
            st.plotly_chart(fig, use_container_width=True)
        if not annual.empty:
            fig = px.bar(annual, x="year", y="return", title="Annual Returns")
            fig.update_layout(height=330, margin=dict(l=10, r=10, t=30, b=10), yaxis_tickformat=".1%")
            st.plotly_chart(fig, use_container_width=True)
            st.dataframe(_format_percent_frame(annual, ["return"]), use_container_width=True, hide_index=True)

    with right:
        if not drawdown.empty and {"date", "drawdown"}.issubset(drawdown.columns):
            drawdown["date"] = pd.to_datetime(drawdown["date"])
            fig = px.area(drawdown, x="date", y="drawdown", title="Drawdown")
            fig.update_layout(height=330, margin=dict(l=10, r=10, t=30, b=10), yaxis_tickformat=".1%")
            st.plotly_chart(fig, use_container_width=True)
        if not monthly.empty:
            monthly_frame = monthly.copy()
            if "month" in monthly_frame:
                monthly_frame["month"] = monthly_frame["month"].astype(str)
            fig = px.bar(monthly_frame, x="month", y="return", title="Monthly Returns")
            fig.update_layout(height=330, margin=dict(l=10, r=10, t=30, b=10), yaxis_tickformat=".1%")
            st.plotly_chart(fig, use_container_width=True)
            st.dataframe(_format_percent_frame(monthly_frame, ["return"]), use_container_width=True, hide_index=True)


def main() -> None:
    st.set_page_config(page_title="Quant Miner Dashboard", layout="wide")
    st.title("Quant Miner Research Dashboard")

    root = Path(st.sidebar.text_input("Gold root", str(ROOT)))
    suites = _suite_dirs(root)
    experiments = _experiment_dirs(root)
    backtests = _backtest_dirs(root)

    views = ["Factor Test Suite", "Factor Experiment", "Backtest Report", "System Health"]
    default_index = 0 if suites else 1 if experiments else 2
    tab = st.sidebar.radio("View", views, index=default_index)

    if tab == "Factor Test Suite":
        if not suites:
            st.warning("没有找到完整测试套件。先运行 tools/run_factor_test_suite.py。")
            return
        selected = st.sidebar.selectbox("Suite", suites, format_func=lambda path: _label(path, root))
        factor = suite_overview_view(selected)
        if factor:
            suite_factor_detail_view(selected, factor)
    elif tab == "Factor Experiment":
        if not experiments:
            st.warning("没有找到实验目录。先运行 tools/run_factor_experiment.py。")
            return
        selected = st.sidebar.selectbox("Experiment", experiments, format_func=lambda path: _label(path, root))
        factor = ranking_view(selected)
        if factor:
            factor_detail_view(selected, factor)
    else:
        if tab == "System Health":
            system_health_view(root)
            return
        if not backtests:
            st.warning("没有找到回测目录。先运行 tools/backtest_factor.py。")
            return
        selected = st.sidebar.selectbox("Backtest", backtests, format_func=lambda path: _label(path, root))
        backtest_view(selected)


if __name__ == "__main__":
    main()
