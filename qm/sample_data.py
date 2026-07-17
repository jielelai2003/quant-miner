"""Deterministic public sample data for tests, demos, and clean checkouts."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from qm.data_lake import LakeLayout


@dataclass(frozen=True)
class SampleDataSummary:
    root: Path
    start: str
    end: str
    assets: int
    trading_days: int
    bar_rows: int


def generate_sample_lake(
    root: str | Path,
    *,
    start: str = "2024-01-02",
    periods: int = 130,
    assets: int = 20,
    seed: int = 7,
) -> SampleDataSummary:
    """Generate a small, deterministic adjusted daily-bar lake.

    The sample is synthetic and intentionally contains cross-sectional trend
    differences so momentum/reversal examples have non-constant signals.
    """

    if periods < 30:
        raise ValueError("periods must be >= 30")
    if assets < 10:
        raise ValueError("assets must be >= 10")

    root = Path(root)
    layout = LakeLayout(root)
    dates = pd.bdate_range(start=start, periods=periods)
    rng = np.random.default_rng(seed)
    rows: list[dict[str, object]] = []
    for asset_index in range(assets):
        asset = f"{asset_index + 1:06d}.SZ"
        base = 8.0 + asset_index * 0.45
        drift = (asset_index - (assets - 1) / 2) * 0.00018
        shocks = rng.normal(0.0, 0.003, len(dates))
        seasonal = 0.0015 * np.sin(np.arange(len(dates)) / 5.0 + asset_index * 0.4)
        returns = drift + seasonal + shocks
        close = base * np.cumprod(1.0 + returns)
        open_price = close * (1.0 + rng.normal(0.0, 0.001, len(dates)))
        high = np.maximum(open_price, close) * 1.004
        low = np.minimum(open_price, close) * 0.996
        volume = 100_000.0 + asset_index * 5_000.0 + np.arange(len(dates)) * 20.0
        for index, date_value in enumerate(dates):
            rows.append(
                {
                    "date": date_value,
                    "asset": asset,
                    "open": float(open_price[index]),
                    "high": float(high[index]),
                    "low": float(low[index]),
                    "close": float(close[index]),
                    "volume": float(volume[index]),
                    "amount": float(volume[index] * close[index]),
                    "vwap": float((open_price[index] + close[index]) / 2.0),
                    "pre_close": float(close[index - 1] if index else close[index]),
                    "adj_factor": 1.0,
                    "is_suspended": False,
                    "source": "synthetic",
                    "ingested_at": pd.Timestamp("2024-01-01", tz="UTC").tz_localize(None),
                }
            )

    bars = pd.DataFrame(rows).sort_values(["date", "asset"]).reset_index(drop=True)
    for (year, month), partition in bars.groupby([bars["date"].dt.year, bars["date"].dt.month]):
        for path in [
            layout.bronze_daily_bar(int(year), int(month)),
            layout.silver_daily_bar(int(year), int(month)),
        ]:
            path.mkdir(parents=True, exist_ok=True)
            partition.to_parquet(path / "part-000.parquet", index=False)

    metadata = layout.metadata()
    metadata.mkdir(parents=True, exist_ok=True)
    calendar = pd.DataFrame(
        {
            "date": dates,
            "market": "cn",
            "is_trading_day": True,
            "previous_trading_day": pd.Series(dates).shift(1),
            "next_trading_day": pd.Series(dates).shift(-1),
        }
    )
    calendar.to_parquet(layout.metadata_file("trading_calendar"), index=False)
    symbols = pd.DataFrame(
        {
            "asset": [f"{index + 1:06d}.SZ" for index in range(assets)],
            "exchange": "SZ",
            "name": [f"Synthetic {index + 1:02d}" for index in range(assets)],
            "asset_class": "equity",
            "list_date": dates[0],
            "delist_date": pd.NaT,
            "status": "listed",
            "updated_at": pd.Timestamp("2024-01-01"),
        }
    )
    symbols.to_parquet(layout.metadata_file("symbols"), index=False)
    return SampleDataSummary(
        root=root,
        start=dates[0].date().isoformat(),
        end=dates[-1].date().isoformat(),
        assets=assets,
        trading_days=len(dates),
        bar_rows=len(bars),
    )
