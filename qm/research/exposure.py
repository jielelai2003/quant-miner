"""Factor exposure diagnostics for daily cross-sectional research."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from qm.data_store import DataStore


@dataclass(frozen=True)
class FactorExposureDiagnostics:
    factor: str
    daily: pd.DataFrame
    summary: pd.DataFrame


def _safe_ratio(numerator: float, denominator: float) -> float:
    if pd.isna(numerator) or pd.isna(denominator) or denominator == 0:
        return np.nan
    return numerator / denominator


def _t_stat(values: pd.Series) -> float:
    clean = values.dropna()
    if len(clean) < 2:
        return np.nan
    return _safe_ratio(clean.mean(), clean.std() / np.sqrt(len(clean)))


def _industry_r2(group: pd.DataFrame) -> float:
    valid = group.dropna(subset=["value"])
    if valid.empty or valid["value"].nunique(dropna=True) < 2 or valid["industry"].nunique(dropna=True) < 2:
        return np.nan
    dummies = pd.get_dummies(valid["industry"].fillna("UNKNOWN"), dtype="float64")
    if dummies.shape[1] <= 1:
        return np.nan
    x = dummies.to_numpy(dtype="float64")
    y = valid["value"].to_numpy(dtype="float64")
    y = y - np.nanmean(y)
    total = float(np.sum(y * y))
    if total == 0:
        return np.nan
    beta, *_ = np.linalg.lstsq(x, y, rcond=None)
    fitted = x @ beta
    residual = y - fitted
    return 1.0 - float(np.sum(residual * residual)) / total


def analyze_factor_exposure(
    store: DataStore,
    factors: pd.DataFrame,
    factor: str,
    start: str,
    end: str,
) -> FactorExposureDiagnostics:
    """Measure size and industry exposure for one factor."""

    frame = factors[factors["factor"] == factor][["date", "asset", "value"]].copy()
    frame["date"] = pd.to_datetime(frame["date"])
    frame = frame[(frame["date"] >= pd.Timestamp(start)) & (frame["date"] <= pd.Timestamp(end))]
    if frame.empty:
        empty_daily = pd.DataFrame(columns=["date", "factor", "observations", "size_rank_corr", "industry_r2"])
        empty_summary = pd.DataFrame(columns=["factor"])
        return FactorExposureDiagnostics(factor, empty_daily, empty_summary)

    basic = store.daily_basic(start, end, fields=["total_mv"])
    basic["log_total_mv"] = np.log(basic["total_mv"].where(basic["total_mv"] > 0))
    stock_basic = store.stock_basic()
    industry = stock_basic[["asset", "industry"]].drop_duplicates("asset", keep="last")

    merged = (
        frame.merge(basic[["date", "asset", "log_total_mv"]], on=["date", "asset"], how="left")
        .merge(industry, on="asset", how="left")
        .dropna(subset=["value"])
    )

    rows = []
    for date_value, group in merged.groupby("date", sort=True):
        size_corr = np.nan
        size_valid = group.dropna(subset=["value", "log_total_mv"])
        if size_valid["value"].nunique(dropna=True) >= 2 and size_valid["log_total_mv"].nunique(dropna=True) >= 2:
            size_corr = size_valid["value"].corr(size_valid["log_total_mv"], method="spearman")
        rows.append(
            {
                "date": date_value,
                "factor": factor,
                "observations": len(group),
                "size_rank_corr": size_corr,
                "industry_r2": _industry_r2(group),
            }
        )

    daily = pd.DataFrame(rows)
    size = daily["size_rank_corr"].dropna()
    industry_r2 = daily["industry_r2"].dropna()
    summary = pd.DataFrame(
        [
            {
                "factor": factor,
                "dates": daily["date"].nunique(),
                "avg_observations": daily["observations"].mean(),
                "size_rank_corr_mean": size.mean(),
                "size_rank_corr_abs_mean": size.abs().mean(),
                "size_rank_corr_t": _t_stat(size),
                "size_rank_corr_positive_rate": (size > 0).mean() if not size.empty else np.nan,
                "industry_r2_mean": industry_r2.mean(),
                "industry_r2_max": industry_r2.max() if not industry_r2.empty else np.nan,
            }
        ]
    )
    return FactorExposureDiagnostics(factor, daily, summary)
