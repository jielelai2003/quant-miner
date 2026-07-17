"""Basic daily cross-sectional factor builders."""

from __future__ import annotations

import pandas as pd

from qm.data_store import DataStore


def _long_from_wide(frame: pd.DataFrame, name: str) -> pd.DataFrame:
    return (
        frame.stack(future_stack=True)
        .rename(name)
        .reset_index()
        .rename(columns={"level_0": "date", "level_1": "asset"})
    )


def build_basic_daily_factors(
    store: DataStore,
    start: str,
    end: str,
    lookback_days: int = 80,
) -> pd.DataFrame:
    """Build a first-pass factor panel for daily cross-sectional research.

    Output columns are `date`, `asset`, `factor`, `value`, `asof_date`,
    `version`. All factors use only same-day or earlier data. The returned
    frame is long-form to match the data lake factor schema.
    """

    warmup_start = store.previous_trading_day(start, lookback_days).strftime("%Y-%m-%d")
    close = store.close_matrix(warmup_start, end, adjusted=True)
    bars = store.daily_bars(warmup_start, end, fields=["amount", "volume"], adjusted=True)
    basic = store.daily_basic(
        start,
        end,
        fields=["turnover_rate", "turnover_rate_f", "volume_ratio", "pe", "pe_ttm", "pb", "total_mv", "circ_mv"],
    )

    factor_frames = []
    returns = close.pct_change(fill_method=None)
    definitions = {
        "ret_5d": close.pct_change(5, fill_method=None),
        "ret_20d": close.pct_change(20, fill_method=None),
        "ret_60d": close.pct_change(60, fill_method=None),
        "reversal_5d": -close.pct_change(5, fill_method=None),
        "volatility_20d": returns.rolling(20, min_periods=10).std(),
    }

    amount = bars.pivot(index="date", columns="asset", values="amount").sort_index()
    volume = bars.pivot(index="date", columns="asset", values="volume").sort_index()
    definitions["amount_mean_20d"] = amount.rolling(20, min_periods=10).mean()
    definitions["volume_mean_20d"] = volume.rolling(20, min_periods=10).mean()

    start_ts = pd.Timestamp(start)
    end_ts = pd.Timestamp(end)
    for name, wide in definitions.items():
        wide = wide[(wide.index >= start_ts) & (wide.index <= end_ts)]
        factor_frames.append(_long_from_wide(wide, name))

    if not basic.empty:
        for column in ["turnover_rate", "turnover_rate_f", "volume_ratio", "pe", "pe_ttm", "pb", "total_mv", "circ_mv"]:
            if column in basic:
                factor_name = column if column != "total_mv" else "size_total_mv"
                factor_frames.append(
                    basic[["date", "asset", column]].rename(columns={column: factor_name})
                )

    factors = pd.concat(
        [
            frame.melt(id_vars=["date", "asset"], var_name="factor", value_name="value")
            if "factor" not in frame.columns
            else frame.rename(columns={frame.columns[-1]: "value"}).assign(factor=frame.columns[-1])
            for frame in factor_frames
        ],
        ignore_index=True,
    )
    factors["date"] = pd.to_datetime(factors["date"])
    factors = factors[(factors["date"] >= start_ts) & (factors["date"] <= end_ts)]
    factors["asof_date"] = factors["date"]
    factors["version"] = "basic_v1"
    return factors[["date", "asset", "factor", "value", "asof_date", "version"]].sort_values(
        ["factor", "date", "asset"]
    )
