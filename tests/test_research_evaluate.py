from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from qm.duckdb_store import DuckDBDataStore
from qm.research.evaluate import evaluate_factor
from qm.sample_data import generate_sample_lake


def _perfect_forward_factor(
    store: DuckDBDataStore,
    start: str,
    end: str,
    horizon: int = 1,
) -> pd.DataFrame:
    calendar = store.trading_calendar(start=end)
    future = calendar.loc[calendar["is_trading_day"], "date"].sort_values().tolist()
    label_end = pd.Timestamp(future[horizon]).date().isoformat()
    close = store.close_matrix(start, label_end)
    value = close.shift(-horizon) / close - 1.0
    value = value.loc[(value.index >= pd.Timestamp(start)) & (value.index <= pd.Timestamp(end))]
    frame = value.stack(future_stack=True).rename("value").reset_index()
    frame = frame.rename(columns={"level_0": "date", "level_1": "asset"})
    frame["factor"] = "perfect_forward"
    return frame[["date", "asset", "factor", "value"]]


def test_perfect_forward_signal_has_unit_ic_and_positive_spread(tmp_path: Path) -> None:
    generate_sample_lake(tmp_path, periods=55, assets=20)
    store = DuckDBDataStore(tmp_path)
    calendar = store.trading_calendar()
    start = calendar.loc[10, "date"].date().isoformat()
    end = calendar.loc[25, "date"].date().isoformat()
    factors = _perfect_forward_factor(store, start, end)

    evaluation = evaluate_factor(
        store,
        factors,
        "perfect_forward",
        start,
        end,
        horizon=1,
        quantiles=5,
        decay_horizons=(1, 3),
    )

    np.testing.assert_allclose(evaluation.ic["rank_ic"], 1.0, atol=1e-12)
    np.testing.assert_allclose(evaluation.ic["pearson_ic"], 1.0, atol=1e-12)
    assert (evaluation.long_short["long_short_return"] > 0).all()
    assert evaluation.summary.loc[0, "recommended_direction"] == "long_high"
    assert evaluation.summary.loc[0, "label_coverage"] == pytest.approx(1.0)
    assert evaluation.coverage["label_coverage"].min() == pytest.approx(1.0)
    assert set(evaluation.quantile_returns["quantile"]) == {1, 2, 3, 4, 5}


def test_evaluation_uses_t_plus_horizon_close_not_same_day_close(tmp_path: Path) -> None:
    generate_sample_lake(tmp_path, periods=45, assets=20)
    store = DuckDBDataStore(tmp_path)
    calendar = store.trading_calendar()
    start = calendar.loc[8, "date"].date().isoformat()
    end = calendar.loc[18, "date"].date().isoformat()
    factors = _perfect_forward_factor(store, start, end, horizon=1)
    factors["value"] = -factors["value"]

    evaluation = evaluate_factor(
        store,
        factors,
        "perfect_forward",
        start,
        end,
        horizon=1,
        decay_horizons=(1,),
    )

    np.testing.assert_allclose(evaluation.ic["rank_ic"], -1.0, atol=1e-12)
    assert evaluation.summary.loc[0, "recommended_direction"] == "long_low"
    assert evaluation.summary.loc[0, "directional_long_short_mean"] > 0


def test_empty_factor_produces_explicit_empty_summary(tmp_path: Path) -> None:
    generate_sample_lake(tmp_path, periods=40, assets=10)
    store = DuckDBDataStore(tmp_path)
    calendar = store.trading_calendar()
    start = calendar.loc[5, "date"].date().isoformat()
    end = calendar.loc[10, "date"].date().isoformat()
    factors = pd.DataFrame(columns=["date", "asset", "factor", "value"])

    evaluation = evaluate_factor(
        store,
        factors,
        "missing",
        start,
        end,
        horizon=1,
        decay_horizons=(1,),
    )

    assert evaluation.summary.loc[0, "observations"] == 0
    assert evaluation.summary.loc[0, "recommended_direction"] == "unknown"
    assert evaluation.coverage.empty


def test_evaluation_rejects_range_without_future_trading_days(tmp_path: Path) -> None:
    generate_sample_lake(tmp_path, periods=30, assets=10)
    store = DuckDBDataStore(tmp_path)
    last = store.trading_calendar().iloc[-1]["date"].date().isoformat()

    with pytest.raises(ValueError, match="future trading days"):
        evaluate_factor(
            store,
            pd.DataFrame(columns=["date", "asset", "factor", "value"]),
            "missing",
            last,
            last,
            horizon=1,
            decay_horizons=(1,),
        )

