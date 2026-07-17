"""Universe construction for daily cross-sectional research."""

from __future__ import annotations

import pandas as pd

from qm.data_store import DataStore


def build_daily_universe(
    store: DataStore,
    start: str,
    end: str,
    min_list_days: int = 120,
    min_amount_20d: float = 30_000.0,
    exclude_st: bool = True,
    exclude_limit: bool = True,
    limit_pct: float = 0.095,
) -> pd.DataFrame:
    """Build a simple liquid A-share universe.

    `amount` follows Tushare daily convention and is measured in thousand RMB.
    The default `min_amount_20d=30000` means 30 million RMB average daily value.
    """

    warmup = store.previous_trading_day(start, max(min_list_days, 25)).strftime("%Y-%m-%d")
    bars = store.daily_bars(warmup, end, fields=["amount", "close", "pre_close"], adjusted=False)
    if bars.empty:
        return pd.DataFrame(columns=["date", "asset", "in_universe", "reason"])
    stock_basic = store.stock_basic()
    symbol_cols = ["asset", "list_date", "delist_date"]
    for optional in ["status", "list_status", "name", "industry"]:
        if optional in stock_basic:
            symbol_cols.append(optional)
    symbols = stock_basic[symbol_cols].drop_duplicates("asset", keep="last")
    frame = bars.merge(symbols, on="asset", how="left")
    frame["date"] = pd.to_datetime(frame["date"])
    frame["list_date"] = pd.to_datetime(frame["list_date"])
    frame["delist_date"] = pd.to_datetime(frame["delist_date"])
    frame["listed_days"] = (frame["date"] - frame["list_date"]).dt.days

    amount_20d = (
        frame.pivot(index="date", columns="asset", values="amount")
        .sort_index()
        .rolling(20, min_periods=10)
        .mean()
        .stack(future_stack=True)
        .rename("amount_mean_20d")
        .reset_index()
        .rename(columns={"level_0": "date", "level_1": "asset"})
    )
    frame = frame.merge(amount_20d, on=["date", "asset"], how="left")
    start_ts = pd.Timestamp(start)
    end_ts = pd.Timestamp(end)
    frame = frame[(frame["date"] >= start_ts) & (frame["date"] <= end_ts)]

    listed_ok = frame["listed_days"] >= min_list_days
    delisted_ok = frame["delist_date"].isna() | (frame["date"] <= frame["delist_date"])
    liquid_ok = frame["amount_mean_20d"] >= min_amount_20d
    price_ok = frame["close"] > 0
    st_ok = (
        ~frame.get("name", pd.Series("", index=frame.index)).fillna("").str.upper().str.contains("ST")
        if exclude_st
        else pd.Series(True, index=frame.index)
    )
    daily_ret = frame["close"] / frame["pre_close"] - 1.0
    limit_ok = daily_ret.abs() < limit_pct if exclude_limit else pd.Series(True, index=frame.index)
    in_universe = listed_ok & delisted_ok & liquid_ok & price_ok & st_ok & limit_ok

    reason = pd.Series("", index=frame.index, dtype="object")
    reason = reason.mask(~listed_ok, "new_listing")
    reason = reason.mask(listed_ok & ~delisted_ok, "delisted")
    reason = reason.mask(listed_ok & delisted_ok & ~liquid_ok, "illiquid")
    reason = reason.mask(listed_ok & delisted_ok & liquid_ok & ~price_ok, "bad_price")
    reason = reason.mask(listed_ok & delisted_ok & liquid_ok & price_ok & ~st_ok, "st")
    reason = reason.mask(listed_ok & delisted_ok & liquid_ok & price_ok & st_ok & ~limit_ok, "limit")
    reason = reason.mask(in_universe, "")

    return (
        pd.DataFrame(
            {
                "date": frame["date"],
                "asset": frame["asset"],
                "in_universe": in_universe,
                "reason": reason,
                "industry": frame["industry"] if "industry" in frame else "",
            }
        )
        .sort_values(["date", "asset"])
        .reset_index(drop=True)
    )
