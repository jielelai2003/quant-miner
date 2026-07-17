from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from qm.duckdb_store import DuckDBDataStore
from qm.research.liquidity import analyze_factor_liquidity
from qm.sample_data import generate_sample_lake


def _forward_factor(store: DuckDBDataStore, start: str, end: str) -> pd.DataFrame:
    calendar = store.trading_calendar(start=end)
    label_end = calendar.loc[calendar["is_trading_day"], "date"].sort_values().iloc[1]
    close = store.close_matrix(start, label_end.date().isoformat())
    values = close.shift(-1) / close - 1.0
    values = values.loc[(values.index >= pd.Timestamp(start)) & (values.index <= pd.Timestamp(end))]
    frame = values.stack(future_stack=True).rename("value").reset_index()
    frame = frame.rename(columns={"level_0": "date", "level_1": "asset"})
    frame["factor"] = "perfect_forward"
    return frame


def test_liquidity_buckets_preserve_perfect_signal_ic(tmp_path: Path) -> None:
    generate_sample_lake(tmp_path, periods=60, assets=20)
    store = DuckDBDataStore(tmp_path)
    calendar = store.trading_calendar()
    start = calendar.loc[25, "date"].date().isoformat()
    end = calendar.loc[35, "date"].date().isoformat()
    factors = _forward_factor(store, start, end)

    diagnostics = analyze_factor_liquidity(
        store,
        factors,
        "perfect_forward",
        start,
        end,
        horizon=1,
        buckets=2,
        factor_quantile=0.2,
    )

    assert set(diagnostics.bucket_returns["liquidity_bucket"]) == {1, 2}
    np.testing.assert_allclose(diagnostics.bucket_returns["rank_ic"], 1.0, atol=1e-12)
    assert (diagnostics.bucket_returns["long_short_return"] > 0).all()
    assert set(diagnostics.summary["liquidity_bucket"]) == {1, 2}
    np.testing.assert_allclose(diagnostics.summary["rank_ic_mean"], 1.0, atol=1e-12)


def test_liquidity_returns_empty_for_missing_factor(tmp_path: Path) -> None:
    generate_sample_lake(tmp_path, periods=45, assets=10)
    store = DuckDBDataStore(tmp_path)
    calendar = store.trading_calendar()
    start = calendar.loc[25, "date"].date().isoformat()
    end = calendar.loc[30, "date"].date().isoformat()

    diagnostics = analyze_factor_liquidity(
        store,
        pd.DataFrame(columns=["date", "asset", "factor", "value"]),
        "missing",
        start,
        end,
        horizon=1,
        buckets=2,
    )

    assert diagnostics.bucket_returns.empty
    assert diagnostics.summary.empty

