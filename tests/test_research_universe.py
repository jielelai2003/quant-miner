from __future__ import annotations

import pandas as pd

from qm.research.universe import build_daily_universe


class UniverseStore:
    def __init__(self, bars: pd.DataFrame, symbols: pd.DataFrame, first_date: pd.Timestamp):
        self._bars = bars
        self._symbols = symbols
        self._first_date = first_date

    def previous_trading_day(self, date: str, n: int) -> pd.Timestamp:
        return self._first_date

    def daily_bars(self, start: str, end: str, fields: list[str], adjusted: bool) -> pd.DataFrame:
        assert adjusted is False
        assert fields == ["amount", "close", "pre_close"]
        return self._bars.copy()

    def stock_basic(self) -> pd.DataFrame:
        return self._symbols.copy()


def _store() -> tuple[UniverseStore, pd.DatetimeIndex]:
    dates = pd.bdate_range("2024-01-02", periods=30)
    assets = ["GOOD", "NEW", "DELIST", "ILLIQUID", "BADPRICE", "STOCK_ST", "LIMIT"]
    rows = []
    for date in dates:
        for asset in assets:
            amount = 50_000.0
            close = 10.0
            pre_close = 10.0
            if asset == "ILLIQUID":
                amount = 1_000.0
            if asset == "BADPRICE":
                close = 0.0
            if asset == "LIMIT" and date == dates[-1]:
                close = 11.0
            rows.append(
                {
                    "date": date,
                    "asset": asset,
                    "amount": amount,
                    "close": close,
                    "pre_close": pre_close,
                }
            )
    old = dates[0] - pd.Timedelta(days=500)
    symbols = pd.DataFrame(
        [
            {"asset": "GOOD", "list_date": old, "delist_date": pd.NaT, "name": "Good", "industry": "A"},
            {
                "asset": "NEW",
                "list_date": dates[-1] - pd.Timedelta(days=10),
                "delist_date": pd.NaT,
                "name": "New",
                "industry": "A",
            },
            {
                "asset": "DELIST",
                "list_date": old,
                "delist_date": dates[-1] - pd.Timedelta(days=1),
                "name": "Delisted",
                "industry": "A",
            },
            {
                "asset": "ILLIQUID",
                "list_date": old,
                "delist_date": pd.NaT,
                "name": "Illiquid",
                "industry": "B",
            },
            {
                "asset": "BADPRICE",
                "list_date": old,
                "delist_date": pd.NaT,
                "name": "Bad Price",
                "industry": "B",
            },
            {
                "asset": "STOCK_ST",
                "list_date": old,
                "delist_date": pd.NaT,
                "name": "*ST Example",
                "industry": "B",
            },
            {
                "asset": "LIMIT",
                "list_date": old,
                "delist_date": pd.NaT,
                "name": "Limit",
                "industry": "B",
            },
        ]
    )
    return UniverseStore(pd.DataFrame(rows), symbols, dates[0]), dates


def test_universe_reason_precedence_on_final_date() -> None:
    store, dates = _store()
    final = dates[-1].date().isoformat()

    result = build_daily_universe(store, final, final)
    final_rows = result.set_index("asset")

    assert bool(final_rows.loc["GOOD", "in_universe"]) is True
    assert final_rows.loc["GOOD", "reason"] == ""
    assert final_rows.loc["NEW", "reason"] == "new_listing"
    assert final_rows.loc["DELIST", "reason"] == "delisted"
    assert final_rows.loc["ILLIQUID", "reason"] == "illiquid"
    assert final_rows.loc["BADPRICE", "reason"] == "bad_price"
    assert final_rows.loc["STOCK_ST", "reason"] == "st"
    assert final_rows.loc["LIMIT", "reason"] == "limit"


def test_universe_can_disable_st_and_limit_filters() -> None:
    store, dates = _store()
    final = dates[-1].date().isoformat()

    result = build_daily_universe(store, final, final, exclude_st=False, exclude_limit=False)
    final_rows = result.set_index("asset")

    assert bool(final_rows.loc["STOCK_ST", "in_universe"]) is True
    assert bool(final_rows.loc["LIMIT", "in_universe"]) is True

