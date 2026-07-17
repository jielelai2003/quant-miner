from __future__ import annotations

import numpy as np
import pandas as pd

from qm.research.neutralize import neutralize_factor


class ExposureStore:
    def __init__(self, basic: pd.DataFrame, symbols: pd.DataFrame):
        self._basic = basic
        self._symbols = symbols

    def daily_basic(self, start: str, end: str, fields: list[str]) -> pd.DataFrame:
        assert fields == ["total_mv"]
        return self._basic.copy()

    def stock_basic(self) -> pd.DataFrame:
        return self._symbols.copy()


def _inputs() -> tuple[ExposureStore, pd.DataFrame]:
    assets = [f"{index + 1:06d}.SZ" for index in range(12)]
    date = pd.Timestamp("2024-01-02")
    log_size = np.linspace(8.0, 12.0, len(assets))
    industry = np.array(["bank"] * 6 + ["tech"] * 6)
    idiosyncratic = np.array([-1.0, 0.5, 0.2, 0.4, -0.3, 0.2, 0.8, -0.2, 0.1, -0.6, 0.3, -0.4])
    value = 2.5 * log_size + (industry == "tech") * 4.0 + idiosyncratic
    factors = pd.DataFrame({"date": date, "asset": assets, "factor": "alpha", "value": value})
    basic = pd.DataFrame({"date": date, "asset": assets, "total_mv": np.exp(log_size)})
    symbols = pd.DataFrame({"asset": assets, "industry": industry})
    return ExposureStore(basic, symbols), factors


def test_neutralized_residual_is_orthogonal_to_size_and_industry() -> None:
    store, factors = _inputs()

    result = neutralize_factor(
        store,
        factors,
        "alpha",
        "2024-01-02",
        "2024-01-02",
        by_size=True,
        by_industry=True,
    )

    merged = result.merge(store._basic, on=["date", "asset"]).merge(store._symbols, on="asset")
    merged["log_size"] = np.log(merged["total_mv"])
    assert abs(merged["value"].corr(merged["log_size"])) < 1e-10
    assert merged.groupby("industry")["value"].mean().abs().max() < 1e-10
    assert set(result["factor"]) == {"alpha__neutral_size_industry"}
    assert (result["asof_date"] == result["date"]).all()


def test_neutralization_without_exposures_preserves_values() -> None:
    store, factors = _inputs()

    result = neutralize_factor(
        store,
        factors,
        "alpha",
        "2024-01-02",
        "2024-01-02",
        by_size=False,
        by_industry=False,
    )

    np.testing.assert_allclose(result["value"], factors["value"])
    assert set(result["factor"]) == {"alpha__neutral_none"}


def test_too_small_cross_section_returns_nan_residuals() -> None:
    store, factors = _inputs()
    small = factors.iloc[:4].copy()

    result = neutralize_factor(
        store,
        small,
        "alpha",
        "2024-01-02",
        "2024-01-02",
        by_size=True,
        by_industry=True,
    )

    assert result["value"].isna().all()

