"""Liquidity bucket diagnostics for factor research."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from qm.data_store import DataStore


@dataclass(frozen=True)
class FactorLiquidityDiagnostics:
    factor: str
    bucket_returns: pd.DataFrame
    summary: pd.DataFrame


def _safe_ratio(numerator: float, denominator: float) -> float:
    if pd.isna(numerator) or pd.isna(denominator) or denominator == 0:
        return np.nan
    return numerator / denominator


def _future_return(close: pd.DataFrame, horizon: int) -> pd.DataFrame:
    return close.shift(-horizon) / close - 1.0


def _rank_ic(group: pd.DataFrame) -> float:
    if group["value"].nunique(dropna=True) < 2 or group["forward_return"].nunique(dropna=True) < 2:
        return np.nan
    return group["value"].corr(group["forward_return"], method="spearman")


def _assign_liquidity_bucket(group: pd.DataFrame, buckets: int) -> pd.DataFrame:
    valid = group.dropna(subset=["amount_mean_20d"]).copy()
    if valid["amount_mean_20d"].nunique(dropna=True) < buckets:
        valid["liquidity_bucket"] = np.nan
    else:
        valid["liquidity_bucket"] = pd.qcut(valid["amount_mean_20d"], buckets, labels=False, duplicates="drop") + 1
    return valid


def analyze_factor_liquidity(
    store: DataStore,
    factors: pd.DataFrame,
    factor: str,
    start: str,
    end: str,
    horizon: int = 5,
    buckets: int = 3,
    factor_quantile: float = 0.2,
) -> FactorLiquidityDiagnostics:
    """Evaluate factor performance inside rolling traded-amount buckets."""

    warmup = store.previous_trading_day(start, 25).strftime("%Y-%m-%d")
    bars = store.daily_bars(warmup, end, fields=["amount", "close"], adjusted=True)
    if bars.empty:
        return FactorLiquidityDiagnostics(factor, pd.DataFrame(), pd.DataFrame())

    amount = bars.pivot(index="date", columns="asset", values="amount").sort_index()
    amount_mean = (
        amount.rolling(20, min_periods=10)
        .mean()
        .stack(future_stack=True)
        .rename("amount_mean_20d")
        .reset_index()
        .rename(columns={"level_0": "date", "level_1": "asset"})
    )

    close_end = store.trading_calendar(start=end)
    trading_days = close_end.loc[close_end["is_trading_day"], "date"].sort_values().tolist()
    if len(trading_days) <= horizon:
        raise ValueError("Not enough future trading days to compute labels.")
    label_end = pd.Timestamp(trading_days[min(horizon, len(trading_days) - 1)])
    close = store.close_matrix(start, label_end.strftime("%Y-%m-%d"), adjusted=True)
    forward = _future_return(close, horizon).stack(future_stack=True).rename("forward_return").reset_index()
    forward = forward.rename(columns={"level_0": "date", "level_1": "asset"})

    signals = factors[factors["factor"] == factor][["date", "asset", "value"]].copy()
    signals["date"] = pd.to_datetime(signals["date"])
    signals = signals[(signals["date"] >= pd.Timestamp(start)) & (signals["date"] <= pd.Timestamp(end))]
    frame = (
        signals.merge(forward, on=["date", "asset"], how="inner")
        .merge(amount_mean, on=["date", "asset"], how="left")
        .dropna(subset=["value", "forward_return", "amount_mean_20d"])
    )
    if frame.empty:
        return FactorLiquidityDiagnostics(factor, pd.DataFrame(), pd.DataFrame())

    bucketed = pd.concat(
        [_assign_liquidity_bucket(group, buckets) for _, group in frame.groupby("date", sort=True)],
        ignore_index=True,
    ).dropna(subset=["liquidity_bucket"])
    bucketed["liquidity_bucket"] = bucketed["liquidity_bucket"].astype(int)

    rows = []
    for (date_value, bucket), group in bucketed.groupby(["date", "liquidity_bucket"], sort=True):
        if group["value"].nunique(dropna=True) < 5:
            continue
        low_cut = group["value"].quantile(factor_quantile)
        high_cut = group["value"].quantile(1.0 - factor_quantile)
        high = group[group["value"] >= high_cut]
        low = group[group["value"] <= low_cut]
        rows.append(
            {
                "date": date_value,
                "factor": factor,
                "horizon": horizon,
                "liquidity_bucket": bucket,
                "observations": len(group),
                "amount_mean_20d_mean": group["amount_mean_20d"].mean(),
                "rank_ic": _rank_ic(group),
                "high_factor_return": high["forward_return"].mean() if not high.empty else np.nan,
                "low_factor_return": low["forward_return"].mean() if not low.empty else np.nan,
                "long_short_return": (
                    high["forward_return"].mean() - low["forward_return"].mean()
                    if not high.empty and not low.empty
                    else np.nan
                ),
            }
        )
    bucket_returns = pd.DataFrame(rows)
    if bucket_returns.empty:
        return FactorLiquidityDiagnostics(factor, bucket_returns, pd.DataFrame())

    summaries = []
    for bucket, group in bucket_returns.groupby("liquidity_bucket", sort=True):
        ic = group["rank_ic"].dropna()
        ls = group["long_short_return"].dropna()
        summaries.append(
            {
                "factor": factor,
                "horizon": horizon,
                "liquidity_bucket": bucket,
                "dates": group["date"].nunique(),
                "avg_observations": group["observations"].mean(),
                "amount_mean_20d_mean": group["amount_mean_20d_mean"].mean(),
                "rank_ic_mean": ic.mean(),
                "rank_ic_ir": _safe_ratio(ic.mean(), ic.std()),
                "rank_ic_positive_rate": (ic > 0).mean() if not ic.empty else np.nan,
                "long_short_mean": ls.mean(),
                "long_short_win_rate": (ls > 0).mean() if not ls.empty else np.nan,
            }
        )
    summary = pd.DataFrame(summaries)
    return FactorLiquidityDiagnostics(factor, bucket_returns, summary)
