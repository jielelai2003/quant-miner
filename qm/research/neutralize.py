"""Cross-sectional factor neutralization."""

from __future__ import annotations

import numpy as np
import pandas as pd

from qm.data_store import DataStore


def _residualize(y: pd.Series, exposures: pd.DataFrame) -> pd.Series:
    valid = y.notna()
    x = exposures.loc[valid].copy()
    yv = y.loc[valid].astype("float64")
    x = x.replace([np.inf, -np.inf], np.nan).fillna(0.0)
    if len(yv) <= x.shape[1] + 2:
        return pd.Series(np.nan, index=y.index)
    x.insert(0, "intercept", 1.0)
    beta, *_ = np.linalg.lstsq(x.to_numpy(dtype="float64"), yv.to_numpy(dtype="float64"), rcond=None)
    fitted = pd.Series(x.to_numpy(dtype="float64") @ beta, index=yv.index)
    out = pd.Series(np.nan, index=y.index, dtype="float64")
    out.loc[yv.index] = yv - fitted
    return out


def neutralize_factor(
    store: DataStore,
    factors: pd.DataFrame,
    factor: str,
    start: str,
    end: str,
    by_size: bool = True,
    by_industry: bool = True,
) -> pd.DataFrame:
    """Neutralize one factor cross-sectionally by log market cap and industry."""

    frame = factors[factors["factor"] == factor][["date", "asset", "value"]].copy()
    if frame.empty:
        return frame
    frame["date"] = pd.to_datetime(frame["date"])
    frame = frame[(frame["date"] >= pd.Timestamp(start)) & (frame["date"] <= pd.Timestamp(end))]

    exposures = frame[["date", "asset"]].copy()
    if by_size:
        basic = store.daily_basic(start, end, fields=["total_mv"])
        basic["log_total_mv"] = np.log(basic["total_mv"].where(basic["total_mv"] > 0))
        exposures = exposures.merge(basic[["date", "asset", "log_total_mv"]], on=["date", "asset"], how="left")
    if by_industry:
        stock_basic = store.stock_basic()
        industry = stock_basic[["asset", "industry"]].drop_duplicates("asset", keep="last")
        exposures = exposures.merge(industry, on="asset", how="left")

    merged = frame.merge(exposures, on=["date", "asset"], how="left")

    neutralized_frames = []
    for _date_value, group in merged.groupby("date", sort=True):
        x_parts = []
        if by_size and "log_total_mv" in group:
            x_parts.append(group[["log_total_mv"]])
        if by_industry and "industry" in group:
            dummies = pd.get_dummies(group["industry"].fillna("UNKNOWN"), prefix="industry", dtype="float64")
            if dummies.shape[1] > 1:
                dummies = dummies.iloc[:, 1:]
            x_parts.append(dummies)
        if not x_parts:
            residual = group["value"]
        else:
            x = pd.concat(x_parts, axis=1)
            residual = _residualize(group["value"], x)
        out = group[["date", "asset"]].copy()
        out["value"] = residual.to_numpy()
        neutralized_frames.append(out)

    result = pd.concat(neutralized_frames, ignore_index=True)
    suffix = []
    if by_size:
        suffix.append("size")
    if by_industry:
        suffix.append("industry")
    result["factor"] = factor + "__neutral_" + ("_".join(suffix) if suffix else "none")
    result["asof_date"] = result["date"]
    result["version"] = "neutral_v1"
    return result[["date", "asset", "factor", "value", "asof_date", "version"]].sort_values(["date", "asset"])
