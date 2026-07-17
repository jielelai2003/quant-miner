"""DuckDB-backed read APIs for the local Parquet data lake."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import duckdb
import pandas as pd

from qm.data_store import DataStore, _month_starts, _to_date

DAILY_BAR_COLUMNS = {
    "date",
    "asset",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "amount",
    "vwap",
    "pre_close",
    "adj_factor",
    "is_suspended",
    "source",
    "ingested_at",
}


def _quoted_columns(columns: list[str]) -> str:
    invalid = sorted(set(columns) - DAILY_BAR_COLUMNS)
    if invalid:
        raise ValueError(f"Unknown daily-bar columns: {', '.join(invalid)}")
    return ", ".join(f'"{column}"' for column in columns)


@dataclass(frozen=True)
class DuckDBDataStore(DataStore):
    """A DataStore-compatible reader using DuckDB for Parquet scans."""

    root: Path = Path("data/lake")

    def _daily_bar_files(self, start: pd.Timestamp, end: pd.Timestamp, adjusted: bool) -> list[str]:
        files: list[str] = []
        for month in _month_starts(start, end):
            partition = (
                self.layout.silver_daily_bar(month.year, month.month)
                if adjusted
                else self.layout.bronze_daily_bar(month.year, month.month)
            )
            path = partition / "part-000.parquet"
            if path.exists():
                files.append(str(path.resolve()))
        return files

    def daily_bars(
        self,
        start: str,
        end: str,
        fields: Iterable[str] | None = None,
        adjusted: bool = True,
    ) -> pd.DataFrame:
        return self.query_daily_bars(start, end, fields=fields, adjusted=adjusted)

    def query_daily_bars(
        self,
        start: str,
        end: str,
        fields: Iterable[str] | None = None,
        adjusted: bool = True,
        limit: int | None = None,
    ) -> pd.DataFrame:
        """Query bars with optional SQL-level limiting for service callers."""

        start_date = _to_date(start)
        end_date = _to_date(end)
        if end_date < start_date:
            raise ValueError("end must be on or after start")
        if limit is not None and limit < 1:
            raise ValueError("limit must be >= 1")
        columns = list(fields) if fields is not None else sorted(DAILY_BAR_COLUMNS)
        columns = list(dict.fromkeys(["date", "asset", *columns]))
        files = self._daily_bar_files(start_date, end_date, adjusted)
        if not files:
            return pd.DataFrame(columns=columns)

        limit_clause = "LIMIT ?" if limit is not None else ""
        query = f"""
            SELECT {_quoted_columns(columns)}
            FROM read_parquet(?, hive_partitioning = false)
            WHERE date >= ? AND date <= ?
            ORDER BY date, asset
            {limit_clause}
        """
        parameters: list[object] = [files, start_date.date(), end_date.date()]
        if limit is not None:
            parameters.append(limit)
        with duckdb.connect(database=":memory:") as connection:
            frame = connection.execute(query, parameters).fetchdf()
        # DataStore historically exposes nanosecond Pandas timestamps. DuckDB
        # may return microseconds for Arrow date32 input, so normalize the API.
        frame["date"] = pd.to_datetime(frame["date"]).astype("datetime64[ns]")
        return frame.reset_index(drop=True)
