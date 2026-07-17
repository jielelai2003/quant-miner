"""Read APIs for the local Quant Miner data lake."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from qm.data_lake import LakeLayout


def _to_date(value: str | pd.Timestamp) -> pd.Timestamp:
    return pd.Timestamp(value).normalize()


def _datetime_ns(values: object, **kwargs: object) -> pd.Series:
    """Normalize public date columns across Pandas/Arrow versions."""

    return pd.to_datetime(values, **kwargs).astype("datetime64[ns]")


def _month_starts(start: pd.Timestamp, end: pd.Timestamp) -> list[pd.Timestamp]:
    months = pd.date_range(start=start.replace(day=1), end=end.replace(day=1), freq="MS")
    return [pd.Timestamp(month) for month in months]


@dataclass(frozen=True)
class DataStore:
    """Small, explicit reader for the local Parquet data lake.

    This intentionally stays narrower than a general query engine. The first
    research loop is daily cross-sectional factor mining, so the APIs return
    tidy long-form frames keyed by `date` and `asset`.
    """

    root: Path = Path("data/lake")

    @property
    def layout(self) -> LakeLayout:
        return LakeLayout(self.root)

    def trading_calendar(self, start: str | None = None, end: str | None = None) -> pd.DataFrame:
        path = self.layout.metadata_file("trading_calendar")
        frame = pd.read_parquet(path)
        frame["date"] = _datetime_ns(frame["date"])
        if start is not None:
            frame = frame[frame["date"] >= _to_date(start)]
        if end is not None:
            frame = frame[frame["date"] <= _to_date(end)]
        return frame.sort_values("date").reset_index(drop=True)

    def symbols(self) -> pd.DataFrame:
        frame = pd.read_parquet(self.layout.metadata_file("symbols"))
        for column in ["list_date", "delist_date"]:
            if column in frame:
                frame[column] = _datetime_ns(frame[column])
        return frame.sort_values("asset").reset_index(drop=True)

    def stock_basic(self) -> pd.DataFrame:
        """Return the latest raw Tushare stock_basic snapshot if available."""

        base = self.root / "raw" / "vendor=tushare" / "dataset=stock_basic" / "market=cn"
        files = sorted(base.glob("year=*/part-000.parquet"))
        if not files:
            return self.symbols()
        frame = pd.read_parquet(files[-1]).rename(columns={"ts_code": "asset"})
        for column in ["list_date", "delist_date"]:
            if column in frame:
                frame[column] = _datetime_ns(frame[column], format="%Y%m%d", errors="coerce")
        return frame.sort_values("asset").reset_index(drop=True)

    def previous_trading_day(self, date: str, n: int) -> pd.Timestamp:
        calendar = self.trading_calendar(end=date)
        trading_days = calendar.loc[calendar["is_trading_day"], "date"].sort_values().tolist()
        if not trading_days:
            raise ValueError(f"No trading days before {date}.")
        index = max(0, len(trading_days) - 1 - n)
        return pd.Timestamp(trading_days[index])

    def daily_bars(
        self,
        start: str,
        end: str,
        fields: Iterable[str] | None = None,
        adjusted: bool = True,
    ) -> pd.DataFrame:
        start_date = _to_date(start)
        end_date = _to_date(end)
        columns = list(fields) if fields is not None else None
        required = ["date", "asset"]
        if columns is not None:
            columns = list(dict.fromkeys(required + columns))

        frames = []
        for month in _month_starts(start_date, end_date):
            path = (
                self.layout.silver_daily_bar(month.year, month.month)
                if adjusted
                else self.layout.bronze_daily_bar(month.year, month.month)
            ) / "part-000.parquet"
            if not path.exists():
                continue
            frame = pd.read_parquet(path, columns=columns)
            frame["date"] = _datetime_ns(frame["date"])
            frame = frame[(frame["date"] >= start_date) & (frame["date"] <= end_date)]
            frames.append(frame)

        if not frames:
            return pd.DataFrame(columns=columns or [])
        return pd.concat(frames, ignore_index=True).sort_values(["date", "asset"]).reset_index(drop=True)

    def daily_basic(
        self,
        start: str,
        end: str,
        fields: Iterable[str] | None = None,
    ) -> pd.DataFrame:
        start_date = _to_date(start)
        end_date = _to_date(end)
        requested = list(fields) if fields is not None else None
        parquet_columns = None
        if requested is not None:
            parquet_columns = list(dict.fromkeys(["ts_code", "trade_date"] + requested))

        frames = []
        for month in _month_starts(start_date, end_date):
            path = (
                self.root
                / "bronze"
                / "asset_class=equity"
                / "market=cn"
                / "dataset=daily_basic"
                / f"year={month.year:04d}"
                / f"month={month.month:02d}"
                / "part-000.parquet"
            )
            if not path.exists():
                continue
            frame = pd.read_parquet(path, columns=parquet_columns)
            frame = frame.rename(columns={"ts_code": "asset", "trade_date": "date"})
            frame["date"] = _datetime_ns(frame["date"], format="%Y%m%d")
            frame = frame[(frame["date"] >= start_date) & (frame["date"] <= end_date)]
            frames.append(frame)

        if not frames:
            cols = ["date", "asset"] + (requested or [])
            return pd.DataFrame(columns=cols)
        return pd.concat(frames, ignore_index=True).sort_values(["date", "asset"]).reset_index(drop=True)

    def close_matrix(self, start: str, end: str, adjusted: bool = True) -> pd.DataFrame:
        bars = self.daily_bars(start, end, fields=["close"], adjusted=adjusted)
        if bars.empty:
            return pd.DataFrame()
        return bars.pivot(index="date", columns="asset", values="close").sort_index()
