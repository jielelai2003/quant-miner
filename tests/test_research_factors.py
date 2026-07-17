from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from qm.duckdb_store import DuckDBDataStore
from qm.research.factors import build_basic_daily_factors
from qm.sample_data import generate_sample_lake


def test_basic_factor_builder_produces_expected_price_volume_factors(tmp_path: Path) -> None:
    generate_sample_lake(tmp_path, periods=105, assets=10)
    store = DuckDBDataStore(tmp_path)
    calendar = store.trading_calendar()
    start = calendar.loc[80, "date"].date().isoformat()
    end = calendar.loc[90, "date"].date().isoformat()

    factors = build_basic_daily_factors(store, start, end)

    assert set(factors["factor"]) == {
        "ret_5d",
        "ret_20d",
        "ret_60d",
        "reversal_5d",
        "volatility_20d",
        "amount_mean_20d",
        "volume_mean_20d",
    }
    assert list(factors.columns) == ["date", "asset", "factor", "value", "asof_date", "version"]
    assert factors["date"].min().date().isoformat() == start
    assert factors["date"].max().date().isoformat() == end
    assert (factors["asof_date"] == factors["date"]).all()
    assert set(factors["version"]) == {"basic_v1"}


def test_ret_5d_matches_only_current_and_prior_close(tmp_path: Path) -> None:
    generate_sample_lake(tmp_path, periods=40, assets=10)
    store = DuckDBDataStore(tmp_path)
    calendar = store.trading_calendar()
    start_index = 10
    start = calendar.loc[start_index, "date"].date().isoformat()
    end = calendar.loc[start_index + 2, "date"].date().isoformat()
    factors = build_basic_daily_factors(store, start, end, lookback_days=10)
    first_asset = factors["asset"].min()
    actual = factors[
        (factors["factor"] == "ret_5d")
        & (factors["date"] == pd.Timestamp(start))
        & (factors["asset"] == first_asset)
    ].iloc[0]["value"]
    close = store.close_matrix(
        calendar.loc[start_index - 5, "date"].date().isoformat(),
        start,
    )
    expected = close.loc[pd.Timestamp(start), first_asset] / close.iloc[0][first_asset] - 1.0

    assert actual == pytest.approx(expected)

