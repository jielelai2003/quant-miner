"""Factor preprocessing for daily cross-sectional research."""

from __future__ import annotations

import numpy as np
import pandas as pd


def winsorize_series(series: pd.Series, lower: float = 0.01, upper: float = 0.99) -> pd.Series:
    """Clip one cross-section by quantiles."""

    if series.notna().sum() < 5:
        return series
    lo = series.quantile(lower)
    hi = series.quantile(upper)
    return series.clip(lo, hi)


def zscore_series(series: pd.Series) -> pd.Series:
    """Z-score one cross-section."""

    std = series.std()
    if std == 0 or np.isnan(std):
        return series * np.nan
    return (series - series.mean()) / std


def preprocess_factor(
    factors: pd.DataFrame,
    factor: str,
    winsorize: bool = True,
    standardize: bool = True,
    lower: float = 0.01,
    upper: float = 0.99,
) -> pd.DataFrame:
    """Preprocess one factor by date.

    Input and output use the long factor schema: `date`, `asset`, `factor`,
    `value`. The output factor name is suffixed to make provenance explicit.
    """

    frame = factors[factors["factor"] == factor].copy()
    if frame.empty:
        return frame
    frame["date"] = pd.to_datetime(frame["date"])

    def transform(group: pd.DataFrame) -> pd.DataFrame:
        values = group["value"].astype("float64")
        if winsorize:
            values = winsorize_series(values, lower=lower, upper=upper)
        if standardize:
            values = zscore_series(values)
        out = group.copy()
        out["value"] = values
        return out

    processed = pd.concat([transform(group) for _, group in frame.groupby("date", sort=True)], ignore_index=True)
    suffix = []
    if winsorize:
        suffix.append("winsor")
    if standardize:
        suffix.append("zscore")
    processed["factor"] = factor + "__" + "_".join(suffix) if suffix else factor
    return processed.sort_values(["date", "asset"]).reset_index(drop=True)

