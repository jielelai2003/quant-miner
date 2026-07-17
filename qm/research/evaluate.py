"""Factor evaluation helpers for daily cross-sectional mining."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from qm.data_store import DataStore

DEFAULT_DECAY_HORIZONS = (1, 3, 5, 10, 20)


@dataclass(frozen=True)
class FactorEvaluation:
    factor: str
    horizon: int
    ic: pd.DataFrame
    quantile_returns: pd.DataFrame
    long_short: pd.DataFrame
    period_summary: pd.DataFrame
    summary: pd.DataFrame
    coverage: pd.DataFrame
    factor_stats: pd.DataFrame
    autocorrelation: pd.DataFrame
    ic_decay: pd.DataFrame


def _future_return(close: pd.DataFrame, horizon: int) -> pd.DataFrame:
    return close.shift(-horizon) / close - 1.0


def _safe_ratio(numerator: float, denominator: float) -> float:
    if pd.isna(numerator) or pd.isna(denominator) or denominator == 0:
        return np.nan
    return numerator / denominator


def _t_stat(values: pd.Series) -> float:
    clean = values.dropna()
    if len(clean) < 2:
        return np.nan
    return _safe_ratio(clean.mean(), clean.std() / np.sqrt(len(clean)))


def _ic_value(group: pd.DataFrame, method: str) -> float:
    if group["value"].nunique(dropna=True) < 2 or group["forward_return"].nunique(dropna=True) < 2:
        return np.nan
    return group["value"].corr(group["forward_return"], method=method)


def _ic_table(frame: pd.DataFrame, factor: str, horizon: int) -> pd.DataFrame:
    columns = ["date", "factor", "horizon", "observations", "rank_ic", "pearson_ic"]
    if frame.empty:
        return pd.DataFrame(columns=columns)
    rows = []
    for date_value, group in frame.groupby("date", sort=True):
        rows.append(
            {
                "date": date_value,
                "factor": factor,
                "horizon": horizon,
                "observations": len(group),
                "rank_ic": _ic_value(group, "spearman"),
                "pearson_ic": _ic_value(group, "pearson"),
            }
        )
    return pd.DataFrame(rows, columns=columns)


def _ic_stats(series: pd.Series, prefix: str) -> dict[str, float]:
    clean = series.dropna()
    mean = clean.mean()
    std = clean.std()
    return {
        f"{prefix}_mean": mean,
        f"{prefix}_abs_mean": clean.abs().mean(),
        f"{prefix}_std": std,
        f"{prefix}_ir": _safe_ratio(mean, std),
        f"{prefix}_t": _t_stat(clean),
        f"{prefix}_positive_rate": (clean > 0).mean() if not clean.empty else np.nan,
    }


def _series_stats(series: pd.Series, prefix: str) -> dict[str, float]:
    clean = series.dropna()
    mean = clean.mean()
    std = clean.std()
    return {
        f"{prefix}_mean": mean,
        f"{prefix}_std": std,
        f"{prefix}_t": _t_stat(clean),
        f"{prefix}_positive_rate": (clean > 0).mean() if not clean.empty else np.nan,
    }


def _empty_summary(factor: str, horizon: int, signal_observations: int) -> pd.DataFrame:
    row: dict[str, object] = {
        "factor": factor,
        "horizon": horizon,
        "observations": 0,
        "signal_observations": signal_observations,
        "label_coverage": _safe_ratio(0, signal_observations),
        "dates": 0,
        "avg_assets_per_date": np.nan,
        "quantile_monotonicity": np.nan,
        "recommended_direction": "unknown",
    }
    for prefix in ["rank_ic", "pearson_ic", "long_short"]:
        empty = pd.Series(dtype="float64")
        row.update(_series_stats(empty, prefix) if prefix == "long_short" else _ic_stats(empty, prefix))
    row.update(
        {
            "directional_long_short_mean": np.nan,
            "long_short_win_rate": np.nan,
            "factor_non_null_rate_mean": np.nan,
            "factor_unique_rate_mean": np.nan,
            "factor_outlier_mad_rate_mean": np.nan,
            "factor_rank_autocorr_mean": np.nan,
            "factor_top_turnover_mean": np.nan,
            "factor_bottom_turnover_mean": np.nan,
            "ic_half_life_horizon": np.nan,
        }
    )
    return pd.DataFrame([row])


def _quantile_monotonicity(quantile_returns: pd.DataFrame) -> float:
    if quantile_returns.empty:
        return np.nan
    correlations = []
    for _, group in quantile_returns.groupby("date", sort=True):
        if group["quantile"].nunique(dropna=True) < 2 or group["forward_return"].nunique(dropna=True) < 2:
            continue
        correlations.append(group["quantile"].corr(group["forward_return"], method="spearman"))
    return pd.Series(correlations, dtype="float64").mean()


def _factor_stats(frame: pd.DataFrame, factor: str) -> pd.DataFrame:
    columns = [
        "date",
        "factor",
        "rows",
        "observations",
        "non_null_rate",
        "unique_values",
        "unique_rate",
        "mean",
        "std",
        "min",
        "p01",
        "p05",
        "p50",
        "p95",
        "p99",
        "max",
        "skew",
        "kurtosis",
        "zero_rate",
        "outlier_mad_rate",
    ]
    if frame.empty:
        return pd.DataFrame(columns=columns)

    rows = []
    for date_value, group in frame.groupby("date", sort=True):
        values = group["value"].dropna()
        rows_count = len(group)
        observations = len(values)
        median = values.median()
        mad = (values - median).abs().median()
        scaled_mad = 1.4826 * mad
        if observations and pd.notna(scaled_mad) and scaled_mad > 0:
            outlier_rate = ((values - median).abs() > 5.0 * scaled_mad).mean()
        else:
            outlier_rate = np.nan
        quantiles = values.quantile([0.01, 0.05, 0.50, 0.95, 0.99]) if observations else pd.Series(dtype="float64")
        rows.append(
            {
                "date": date_value,
                "factor": factor,
                "rows": rows_count,
                "observations": observations,
                "non_null_rate": _safe_ratio(observations, rows_count),
                "unique_values": values.nunique(dropna=True),
                "unique_rate": _safe_ratio(values.nunique(dropna=True), observations),
                "mean": values.mean(),
                "std": values.std(),
                "min": values.min() if observations else np.nan,
                "p01": quantiles.get(0.01, np.nan),
                "p05": quantiles.get(0.05, np.nan),
                "p50": quantiles.get(0.50, np.nan),
                "p95": quantiles.get(0.95, np.nan),
                "p99": quantiles.get(0.99, np.nan),
                "max": values.max() if observations else np.nan,
                "skew": values.skew(),
                "kurtosis": values.kurtosis(),
                "zero_rate": (values == 0).mean() if observations else np.nan,
                "outlier_mad_rate": outlier_rate,
            }
        )
    return pd.DataFrame(rows, columns=columns)


def _coverage_table(factor_frame: pd.DataFrame, merged: pd.DataFrame, factor: str, horizon: int) -> pd.DataFrame:
    signal = (
        factor_frame.groupby("date", sort=True)
        .agg(signal_rows=("value", "size"), signal_observations=("value", lambda s: s.notna().sum()))
        .reset_index()
    )
    if merged.empty:
        signal["label_observations"] = 0
    else:
        labels = merged.groupby("date", sort=True).size().rename("label_observations").reset_index()
        signal = signal.merge(labels, on="date", how="left")
    signal["label_observations"] = signal["label_observations"].fillna(0).astype(int)
    signal["factor"] = factor
    signal["horizon"] = horizon
    signal["signal_non_null_rate"] = signal["signal_observations"] / signal["signal_rows"].replace(0, np.nan)
    signal["label_coverage"] = signal["label_observations"] / signal["signal_observations"].replace(0, np.nan)
    return signal[
        [
            "date",
            "factor",
            "horizon",
            "signal_rows",
            "signal_observations",
            "label_observations",
            "signal_non_null_rate",
            "label_coverage",
        ]
    ]


def _factor_autocorrelation(frame: pd.DataFrame, factor: str, quantile: float = 0.2) -> pd.DataFrame:
    columns = [
        "date",
        "factor",
        "overlap_assets",
        "rank_autocorr",
        "top_retention",
        "bottom_retention",
        "top_turnover",
        "bottom_turnover",
    ]
    if frame.empty:
        return pd.DataFrame(columns=columns)

    daily = {
        date_value: group.dropna(subset=["value"])[["asset", "value"]].copy()
        for date_value, group in frame.groupby("date", sort=True)
    }
    rows = []
    prev_group = None
    for date_value in sorted(daily):
        group = daily[date_value]
        if prev_group is None or prev_group.empty or group.empty:
            prev_group = group
            continue
        overlap = prev_group.merge(group, on="asset", suffixes=("_prev", "_current"))
        rank_autocorr = np.nan
        if overlap["value_prev"].nunique(dropna=True) >= 2 and overlap["value_current"].nunique(dropna=True) >= 2:
            rank_autocorr = overlap["value_prev"].corr(overlap["value_current"], method="spearman")

        def retained(previous: pd.DataFrame, current: pd.DataFrame, high: bool) -> float:
            if previous.empty or current.empty:
                return np.nan
            prev_cut = previous["value"].quantile(1.0 - quantile if high else quantile)
            curr_cut = current["value"].quantile(1.0 - quantile if high else quantile)
            previous_mask = previous["value"] >= prev_cut if high else previous["value"] <= prev_cut
            current_mask = current["value"] >= curr_cut if high else current["value"] <= curr_cut
            prev_set = set(previous.loc[previous_mask, "asset"])
            curr_set = set(current.loc[current_mask, "asset"])
            return _safe_ratio(len(prev_set & curr_set), len(prev_set))

        top_retention = retained(prev_group, group, True)
        bottom_retention = retained(prev_group, group, False)
        rows.append(
            {
                "date": date_value,
                "factor": factor,
                "overlap_assets": len(overlap),
                "rank_autocorr": rank_autocorr,
                "top_retention": top_retention,
                "bottom_retention": bottom_retention,
                "top_turnover": 1.0 - top_retention if pd.notna(top_retention) else np.nan,
                "bottom_turnover": 1.0 - bottom_retention if pd.notna(bottom_retention) else np.nan,
            }
        )
        prev_group = group
    return pd.DataFrame(rows, columns=columns)


def _period_summary(
    factor: str,
    horizon: int,
    ic: pd.DataFrame,
    long_short: pd.DataFrame,
) -> pd.DataFrame:
    columns = [
        "factor",
        "horizon",
        "period_type",
        "period",
        "dates",
        "rank_ic_mean",
        "rank_ic_ir",
        "rank_ic_t",
        "rank_ic_positive_rate",
        "pearson_ic_mean",
        "pearson_ic_ir",
        "pearson_ic_t",
        "pearson_ic_positive_rate",
        "long_short_mean",
        "long_short_t",
        "long_short_win_rate",
    ]
    if ic.empty and long_short.empty:
        return pd.DataFrame(columns=columns)

    frames = []
    if not ic.empty:
        ic_frame = ic.copy()
        ic_frame["date"] = pd.to_datetime(ic_frame["date"])
        frames.append(ic_frame[["date", "rank_ic", "pearson_ic"]])
    if not long_short.empty:
        ls_frame = long_short.copy()
        ls_frame["date"] = pd.to_datetime(ls_frame["date"])
        frames.append(ls_frame[["date", "long_short_return"]])
    merged = frames[0]
    for frame in frames[1:]:
        merged = merged.merge(frame, on="date", how="outer")

    rows = []
    for period_type, freq in [("year", "Y"), ("month", "M")]:
        period_frame = merged.copy()
        period_frame["period"] = period_frame["date"].dt.to_period(freq).astype(str)
        for period, group in period_frame.groupby("period", sort=True):
            rank_ic = group["rank_ic"].dropna() if "rank_ic" in group else pd.Series(dtype="float64")
            pearson_ic = group["pearson_ic"].dropna() if "pearson_ic" in group else pd.Series(dtype="float64")
            ls_series = (
                group["long_short_return"].dropna()
                if "long_short_return" in group
                else pd.Series(dtype="float64")
            )
            rank_ic_mean = rank_ic.mean()
            pearson_ic_mean = pearson_ic.mean()
            rows.append(
                {
                    "factor": factor,
                    "horizon": horizon,
                    "period_type": period_type,
                    "period": period,
                    "dates": group["date"].nunique(),
                    "rank_ic_mean": rank_ic_mean,
                    "rank_ic_ir": _safe_ratio(rank_ic_mean, rank_ic.std()),
                    "rank_ic_t": _t_stat(rank_ic),
                    "rank_ic_positive_rate": (rank_ic > 0).mean() if not rank_ic.empty else np.nan,
                    "pearson_ic_mean": pearson_ic_mean,
                    "pearson_ic_ir": _safe_ratio(pearson_ic_mean, pearson_ic.std()),
                    "pearson_ic_t": _t_stat(pearson_ic),
                    "pearson_ic_positive_rate": (pearson_ic > 0).mean() if not pearson_ic.empty else np.nan,
                    "long_short_mean": ls_series.mean(),
                    "long_short_t": _t_stat(ls_series),
                    "long_short_win_rate": (ls_series > 0).mean() if not ls_series.empty else np.nan,
                }
            )
    return pd.DataFrame(rows, columns=columns)


def _ic_decay_table(
    factor_frame: pd.DataFrame,
    forward_by_horizon: dict[int, pd.DataFrame],
    factor: str,
) -> pd.DataFrame:
    rows = []
    for horizon, forward in sorted(forward_by_horizon.items()):
        merged = factor_frame.merge(forward, on=["date", "asset"], how="inner").dropna(
            subset=["value", "forward_return"]
        )
        ic = _ic_table(merged, factor, horizon)
        rank_ic = ic["rank_ic"].dropna() if not ic.empty else pd.Series(dtype="float64")
        pearson_ic = ic["pearson_ic"].dropna() if not ic.empty else pd.Series(dtype="float64")
        rows.append(
            {
                "factor": factor,
                "horizon": horizon,
                "observations": len(merged),
                "dates": merged["date"].nunique() if not merged.empty else 0,
                "avg_assets_per_date": (
                    _safe_ratio(len(merged), merged["date"].nunique()) if not merged.empty else np.nan
                ),
                **_ic_stats(rank_ic, "rank_ic"),
                **_ic_stats(pearson_ic, "pearson_ic"),
            }
        )
    return pd.DataFrame(rows)


def _ic_half_life(decay: pd.DataFrame) -> float:
    if decay.empty or "rank_ic_abs_mean" not in decay:
        return np.nan
    rows = decay.dropna(subset=["rank_ic_abs_mean"]).sort_values("horizon")
    if rows.empty:
        return np.nan
    baseline = rows.iloc[0]["rank_ic_abs_mean"]
    if pd.isna(baseline) or baseline <= 0:
        return np.nan
    below = rows[rows["rank_ic_abs_mean"] <= baseline * 0.5]
    return below.iloc[0]["horizon"] if not below.empty else np.nan


def evaluate_factor(
    store: DataStore,
    factors: pd.DataFrame,
    factor: str,
    start: str,
    end: str,
    horizon: int = 5,
    quantiles: int = 5,
    decay_horizons: tuple[int, ...] = DEFAULT_DECAY_HORIZONS,
) -> FactorEvaluation:
    """Evaluate one factor with IC, decay, data quality, and long-short spread."""

    decay_horizons = tuple(sorted({int(value) for value in decay_horizons if int(value) > 0} | {int(horizon)}))
    max_horizon = max(decay_horizons)

    close_end = store.trading_calendar(start=end)
    trading_days = close_end.loc[close_end["is_trading_day"], "date"].sort_values().tolist()
    if len(trading_days) <= max_horizon:
        raise ValueError("Not enough future trading days to compute labels.")
    label_end = pd.Timestamp(trading_days[min(max_horizon, len(trading_days) - 1)])
    close = store.close_matrix(start, label_end.strftime("%Y-%m-%d"), adjusted=True)
    forward_by_horizon = {}
    for label_horizon in decay_horizons:
        forward = _future_return(close, label_horizon).stack(future_stack=True).rename("forward_return").reset_index()
        forward_by_horizon[label_horizon] = forward.rename(columns={"level_0": "date", "level_1": "asset"})

    factor_frame = factors[factors["factor"] == factor][["date", "asset", "value"]].copy()
    factor_frame["date"] = pd.to_datetime(factor_frame["date"])
    start_ts = pd.Timestamp(start)
    end_ts = pd.Timestamp(end)
    factor_frame = factor_frame[(factor_frame["date"] >= start_ts) & (factor_frame["date"] <= end_ts)]
    signal_observations = len(factor_frame.dropna(subset=["value"]))
    factor_stats = _factor_stats(factor_frame, factor)
    autocorrelation = _factor_autocorrelation(factor_frame, factor)

    forward = forward_by_horizon[horizon]
    merged = factor_frame.merge(forward, on=["date", "asset"], how="inner").dropna(subset=["value", "forward_return"])
    coverage = _coverage_table(factor_frame, merged, factor, horizon)
    ic_decay = _ic_decay_table(factor_frame, forward_by_horizon, factor)

    if merged.empty:
        ic = _ic_table(merged, factor, horizon)
        quantile_returns = pd.DataFrame(columns=["date", "quantile", "forward_return"])
        long_short = pd.DataFrame(columns=["date", "long_short_return"])
        period_summary = _period_summary(factor, horizon, ic, long_short)
        summary = _empty_summary(factor, horizon, signal_observations)
        return FactorEvaluation(
            factor,
            horizon,
            ic,
            quantile_returns,
            long_short,
            period_summary,
            summary,
            coverage,
            factor_stats,
            autocorrelation,
            ic_decay,
        )

    ic = _ic_table(merged, factor, horizon)

    def assign_quantile(group: pd.DataFrame) -> pd.DataFrame:
        valid = group.dropna(subset=["value"]).copy()
        if valid["value"].nunique() < quantiles:
            valid["quantile"] = np.nan
        else:
            valid["quantile"] = pd.qcut(valid["value"], quantiles, labels=False, duplicates="drop") + 1
        return valid

    quantile_frames = [assign_quantile(group) for _, group in merged.groupby("date", sort=True)]
    qframe = pd.concat(quantile_frames, ignore_index=True) if quantile_frames else pd.DataFrame(columns=merged.columns)
    quantile_returns = (
        qframe.dropna(subset=["quantile"])
        .groupby(["date", "quantile"])["forward_return"]
        .mean()
        .reset_index()
    )

    pivot = quantile_returns.pivot(index="date", columns="quantile", values="forward_return").sort_index()
    if not pivot.empty and 1 in pivot.columns and pivot.columns.max() in pivot.columns:
        long_short = (pivot[pivot.columns.max()] - pivot[1]).rename("long_short_return").reset_index()
    else:
        long_short = pd.DataFrame(columns=["date", "long_short_return"])

    rank_ic = ic["rank_ic"].dropna()
    pearson_ic = ic["pearson_ic"].dropna()
    long_short_series = long_short["long_short_return"].dropna() if not long_short.empty else pd.Series(dtype="float64")
    dates = merged["date"].nunique()
    rank_ic_mean = rank_ic.mean()
    direction = "long_high" if pd.notna(rank_ic_mean) and rank_ic_mean >= 0 else "long_low"
    direction_sign = 1.0 if direction == "long_high" else -1.0
    stats_summary = (
        factor_stats.select_dtypes(include=[np.number]).mean(numeric_only=True)
        if not factor_stats.empty
        else pd.Series(dtype="float64")
    )
    autocorr_summary = (
        autocorrelation.select_dtypes(include=[np.number]).mean(numeric_only=True)
        if not autocorrelation.empty
        else pd.Series(dtype="float64")
    )

    summary_row = {
        "factor": factor,
        "horizon": horizon,
        "observations": len(merged),
        "signal_observations": signal_observations,
        "label_coverage": _safe_ratio(len(merged), signal_observations),
        "dates": dates,
        "avg_assets_per_date": _safe_ratio(len(merged), dates),
        **_ic_stats(rank_ic, "rank_ic"),
        **_ic_stats(pearson_ic, "pearson_ic"),
        **_series_stats(long_short_series, "long_short"),
        "long_short_win_rate": (long_short_series > 0).mean() if not long_short_series.empty else np.nan,
        "directional_long_short_mean": direction_sign * long_short_series.mean(),
        "quantile_monotonicity": _quantile_monotonicity(quantile_returns),
        "recommended_direction": direction,
        "factor_non_null_rate_mean": stats_summary.get("non_null_rate", np.nan),
        "factor_unique_rate_mean": stats_summary.get("unique_rate", np.nan),
        "factor_zero_rate_mean": stats_summary.get("zero_rate", np.nan),
        "factor_outlier_mad_rate_mean": stats_summary.get("outlier_mad_rate", np.nan),
        "factor_rank_autocorr_mean": autocorr_summary.get("rank_autocorr", np.nan),
        "factor_top_turnover_mean": autocorr_summary.get("top_turnover", np.nan),
        "factor_bottom_turnover_mean": autocorr_summary.get("bottom_turnover", np.nan),
        "ic_half_life_horizon": _ic_half_life(ic_decay),
    }
    summary = pd.DataFrame([summary_row])
    period_summary = _period_summary(factor, horizon, ic, long_short)
    return FactorEvaluation(
        factor,
        horizon,
        ic,
        quantile_returns,
        long_short,
        period_summary,
        summary,
        coverage,
        factor_stats,
        autocorrelation,
        ic_decay,
    )
