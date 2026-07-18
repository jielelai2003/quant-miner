"""Application-level price-factor backtests."""

from __future__ import annotations

import json
from typing import Literal

import pandas as pd

from qm.data_store import DataStore
from qm.research.backtest import backtest_long_short_factor

PriceFactor = Literal["momentum_5d", "reversal_5d"]


def build_price_factor(
    store: DataStore,
    start: str,
    end: str,
    factor: PriceFactor,
) -> pd.DataFrame:
    """Build a five-day price factor using only information available at t."""

    warmup_start = store.previous_trading_day(start, 5).strftime("%Y-%m-%d")
    close = store.close_matrix(warmup_start, end, adjusted=True)
    if close.empty:
        return pd.DataFrame(columns=["date", "asset", "factor", "value", "asof_date", "version"])
    values = close.pct_change(5, fill_method=None)
    if factor == "reversal_5d":
        values = -values
    elif factor != "momentum_5d":
        raise ValueError(f"Unsupported factor: {factor}")
    values = values.loc[(values.index >= pd.Timestamp(start)) & (values.index <= pd.Timestamp(end))]
    output = values.stack(future_stack=True).rename("value").reset_index()
    output = output.rename(columns={"level_0": "date", "level_1": "asset"})
    output["factor"] = factor
    output["asof_date"] = output["date"]
    output["version"] = "price_factor_v1"
    return output[["date", "asset", "factor", "value", "asof_date", "version"]]


def _records(frame: pd.DataFrame) -> list[dict[str, object]]:
    return json.loads(frame.to_json(orient="records", date_format="iso"))


def run_price_factor_backtest(
    store: DataStore,
    *,
    start: str,
    end: str,
    factor: PriceFactor,
    quantile: float,
    cost_bps: float,
) -> dict[str, object]:
    factors = build_price_factor(store, start, end, factor)
    if factors.empty:
        raise ValueError("No factor observations are available for the requested range")
    result = backtest_long_short_factor(
        store,
        factors,
        factor,
        start,
        end,
        quantile=quantile,
        cost_bps=cost_bps,
    )
    return {
        "factor": factor,
        "summary": _records(result.summary)[0],
        "daily_returns": _records(result.daily_returns),
        "annual_returns": _records(result.annual_returns),
        "monthly_returns": _records(result.monthly_returns),
        "drawdown": _records(result.drawdown),
    }
