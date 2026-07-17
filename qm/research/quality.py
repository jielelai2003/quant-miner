"""Data quality checks for daily research inputs."""

from __future__ import annotations

import pandas as pd

from qm.data_quality import DailyBarQualityPolicy, normalize_daily_bars
from qm.data_store import DataStore


def daily_quality_report(store: DataStore, start: str, end: str) -> dict[str, pd.DataFrame]:
    """Return compact data quality tables for daily bars and daily_basic."""

    bars = store.daily_bars(start, end, fields=["open", "high", "low", "close", "volume", "amount"], adjusted=False)
    basic = store.daily_basic(start, end, fields=["pe_ttm", "pb", "total_mv", "turnover_rate"])

    if bars.empty:
        audited_bars = bars
        bar_quality = None
    else:
        audited_bars, bar_quality = normalize_daily_bars(
            bars,
            DailyBarQualityPolicy(
                reject_missing_keys=False,
                reject_missing_prices=False,
                reject_invalid_ohlc=False,
            ),
        )
    bar_dupes = bar_quality.duplicate_rows_removed if bar_quality is not None else 0
    basic_dupes = basic.duplicated(["date", "asset"]).sum() if not basic.empty else 0
    bar_summary = pd.DataFrame(
        [
            {
                "dataset": "daily_bar",
                "rows": len(bars),
                "dates": bars["date"].nunique() if not bars.empty else 0,
                "assets": bars["asset"].nunique() if not bars.empty else 0,
                "duplicates": int(bar_dupes),
                "rows_after_key_dedup": len(audited_bars),
                "missing_key_rows": bar_quality.missing_key_rows if bar_quality is not None else 0,
                "missing_price_rows": bar_quality.missing_price_rows if bar_quality is not None else 0,
                "invalid_ohlc_rows": bar_quality.invalid_ohlc_rows if bar_quality is not None else 0,
                "was_out_of_order": bar_quality.was_out_of_order if bar_quality is not None else False,
                "bad_price_rows": bar_quality.invalid_ohlc_rows if bar_quality is not None else 0,
                "missing_close": int(bars["close"].isna().sum()) if not bars.empty else 0,
                "missing_amount": int(bars["amount"].isna().sum()) if not bars.empty else 0,
            },
            {
                "dataset": "daily_basic",
                "rows": len(basic),
                "dates": basic["date"].nunique() if not basic.empty else 0,
                "assets": basic["asset"].nunique() if not basic.empty else 0,
                "duplicates": int(basic_dupes),
                "rows_after_key_dedup": len(basic) - int(basic_dupes),
                "missing_key_rows": (
                    int(basic[["date", "asset"]].isna().any(axis=1).sum()) if not basic.empty else 0
                ),
                "missing_price_rows": 0,
                "invalid_ohlc_rows": 0,
                "was_out_of_order": False,
                "bad_price_rows": 0,
                "missing_close": 0,
                "missing_amount": 0,
            },
        ]
    )

    by_date = audited_bars.groupby("date").agg(rows=("asset", "count"), assets=("asset", "nunique")).reset_index()
    if not audited_bars.empty:
        close = audited_bars.pivot(index="date", columns="asset", values="close").sort_index()
        ret = close.pct_change(fill_method=None)
        extreme = ret.stack(future_stack=True).rename("return").reset_index()
        extreme = extreme.rename(columns={"level_0": "date", "level_1": "asset"})
        extreme = extreme[extreme["return"].abs() > 0.35].sort_values("return", key=lambda s: s.abs(), ascending=False)
    else:
        extreme = pd.DataFrame(columns=["date", "asset", "return"])

    return {
        "summary": bar_summary,
        "coverage_by_date": by_date,
        "extreme_returns": extreme.head(500).reset_index(drop=True),
    }
