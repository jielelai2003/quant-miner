from pathlib import Path

import pandas as pd
from pandas.testing import assert_frame_equal

from qm.data_store import DataStore
from qm.duckdb_store import DuckDBDataStore


def test_duckdb_daily_bars_matches_pandas_reader(tmp_path: Path) -> None:
    partition = (
        tmp_path
        / "silver"
        / "asset_class=equity"
        / "market=cn"
        / "dataset=daily_bar_adjusted"
        / "adj=forward"
        / "year=2024"
        / "month=01"
    )
    partition.mkdir(parents=True)
    bars = pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-03", "2024-01-02", "2024-01-02"]),
            "asset": ["000002.SZ", "000002.SZ", "000001.SZ"],
            "close": [10.0, 9.5, 8.0],
            "volume": [300.0, 200.0, 100.0],
        }
    )
    bars.to_parquet(partition / "part-000.parquet", index=False)

    pandas_result = DataStore(tmp_path).daily_bars("2024-01-02", "2024-01-03", fields=["close", "volume"])
    duckdb_result = DuckDBDataStore(tmp_path).daily_bars("2024-01-02", "2024-01-03", fields=["close", "volume"])

    assert_frame_equal(duckdb_result, pandas_result)
    assert str(duckdb_result["date"].dtype) == "datetime64[ns]"


def test_duckdb_daily_bars_returns_stable_empty_schema(tmp_path: Path) -> None:
    result = DuckDBDataStore(tmp_path).daily_bars("2024-01-01", "2024-01-31", fields=["close"])

    assert result.empty
    assert list(result.columns) == ["date", "asset", "close"]
