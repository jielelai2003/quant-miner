from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from qm.research.preprocess import preprocess_factor, winsorize_series, zscore_series


def _factor_frame(values_by_date: list[list[float]]) -> pd.DataFrame:
    rows = []
    for date_index, values in enumerate(values_by_date):
        for asset_index, value in enumerate(values):
            rows.append(
                {
                    "date": pd.Timestamp("2024-01-02") + pd.Timedelta(days=date_index),
                    "asset": f"{asset_index + 1:06d}.SZ",
                    "factor": "alpha",
                    "value": value,
                }
            )
    return pd.DataFrame(rows)


def test_preprocess_is_cross_sectional_and_standardized_per_date() -> None:
    factors = _factor_frame(
        [
            [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 1_000.0],
            [10.0, 9.0, 8.0, 7.0, 6.0, 5.0, 4.0, 3.0, 2.0, -1_000.0],
        ]
    )

    result = preprocess_factor(factors, "alpha", lower=0.1, upper=0.9)

    assert set(result["factor"]) == {"alpha__winsor_zscore"}
    grouped = result.groupby("date")["value"]
    assert grouped.mean().abs().max() < 1e-12
    assert np.allclose(grouped.std().to_numpy(), 1.0)
    assert result.groupby("date")["asset"].count().tolist() == [10, 10]


def test_small_cross_section_is_not_winsorized() -> None:
    values = pd.Series([1.0, 2.0, 100.0, np.nan])

    result = winsorize_series(values)

    pd.testing.assert_series_equal(result, values)


def test_constant_cross_section_zscore_is_nan() -> None:
    result = zscore_series(pd.Series([3.0, 3.0, 3.0]))

    assert result.isna().all()


def test_missing_factor_returns_empty_frame() -> None:
    factors = _factor_frame([[1.0, 2.0, 3.0]])

    result = preprocess_factor(factors, "does_not_exist")

    assert result.empty


def test_preprocess_can_preserve_raw_values() -> None:
    factors = _factor_frame([[3.0, 1.0, 2.0]])

    result = preprocess_factor(factors, "alpha", winsorize=False, standardize=False)

    assert result["value"].tolist() == pytest.approx([3.0, 1.0, 2.0])
    assert set(result["factor"]) == {"alpha"}

