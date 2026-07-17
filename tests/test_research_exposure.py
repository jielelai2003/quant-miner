from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from qm.research.exposure import analyze_factor_exposure


class ExposureDiagnosticStore:
    def __init__(self, basic: pd.DataFrame, symbols: pd.DataFrame):
        self._basic = basic
        self._symbols = symbols

    def daily_basic(self, start: str, end: str, fields: list[str]) -> pd.DataFrame:
        assert fields == ["total_mv"]
        return self._basic.copy()

    def stock_basic(self) -> pd.DataFrame:
        return self._symbols.copy()


def _exposure_inputs(kind: str) -> tuple[ExposureDiagnosticStore, pd.DataFrame]:
    dates = pd.to_datetime(["2024-01-02", "2024-01-03"])
    assets = [f"{index + 1:06d}.SZ" for index in range(12)]
    log_size = np.linspace(8.0, 12.0, len(assets))
    industries = np.array(["bank", "tech"] * 6)
    factor_rows = []
    basic_rows = []
    for date in dates:
        values = log_size if kind == "size" else (industries == "tech").astype(float)
        for asset, size, value in zip(assets, log_size, values, strict=True):
            factor_rows.append({"date": date, "asset": asset, "factor": kind, "value": value})
            basic_rows.append({"date": date, "asset": asset, "total_mv": np.exp(size)})
    symbols = pd.DataFrame({"asset": assets, "industry": industries})
    return ExposureDiagnosticStore(pd.DataFrame(basic_rows), symbols), pd.DataFrame(factor_rows)


def test_size_factor_reports_unit_rank_correlation() -> None:
    store, factors = _exposure_inputs("size")

    diagnostics = analyze_factor_exposure(store, factors, "size", "2024-01-02", "2024-01-03")

    np.testing.assert_allclose(diagnostics.daily["size_rank_corr"], 1.0, atol=1e-12)
    assert diagnostics.summary.loc[0, "size_rank_corr_mean"] == pytest.approx(1.0)
    assert diagnostics.summary.loc[0, "dates"] == 2


def test_industry_factor_reports_unit_industry_r2() -> None:
    store, factors = _exposure_inputs("industry")

    diagnostics = analyze_factor_exposure(store, factors, "industry", "2024-01-02", "2024-01-03")

    np.testing.assert_allclose(diagnostics.daily["industry_r2"], 1.0, atol=1e-12)
    assert diagnostics.summary.loc[0, "industry_r2_mean"] == pytest.approx(1.0)


def test_missing_factor_returns_stable_empty_schemas() -> None:
    store, factors = _exposure_inputs("size")

    diagnostics = analyze_factor_exposure(store, factors, "missing", "2024-01-02", "2024-01-03")

    assert diagnostics.daily.empty
    assert list(diagnostics.daily.columns) == [
        "date",
        "factor",
        "observations",
        "size_rank_corr",
        "industry_r2",
    ]
    assert diagnostics.summary.empty

