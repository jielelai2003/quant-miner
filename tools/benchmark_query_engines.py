"""Reproducibly benchmark Pandas and DuckDB reads over identical partitions."""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import pandas as pd
from pandas.testing import assert_frame_equal

from qm.data_store import DataStore
from qm.duckdb_store import DuckDBDataStore


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default="data/lake")
    parser.add_argument("--start", default="2024-01-01")
    parser.add_argument("--end", default="2024-12-31")
    parser.add_argument("--warmups", type=int, default=1)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--out", default="benchmarks/results/query_engines.json")
    return parser.parse_args()


def _measure(load, warmups: int, repeats: int) -> tuple[pd.DataFrame, list[float]]:
    for _ in range(warmups):
        load()
    samples = []
    result = pd.DataFrame()
    for _ in range(repeats):
        started = time.perf_counter()
        result = load()
        samples.append(time.perf_counter() - started)
    return result, samples


def _stats(samples: list[float], rows: int) -> dict[str, float | list[float]]:
    median = statistics.median(samples)
    ordered = sorted(samples)
    p95_index = min(len(ordered) - 1, max(0, round(0.95 * len(ordered) + 0.5) - 1))
    return {
        "samples_seconds": [round(value, 6) for value in samples],
        "median_seconds": round(median, 6),
        "p95_seconds": round(ordered[p95_index], 6),
        "records_per_second": round(rows / median, 2) if median else 0.0,
    }


def main() -> None:
    args = parse_args()
    if args.repeats < 1 or args.warmups < 0:
        raise ValueError("repeats must be >= 1 and warmups must be >= 0")

    root = Path(args.root)
    fields = ["open", "high", "low", "close", "volume", "amount"]
    pandas_store = DataStore(root)
    duckdb_store = DuckDBDataStore(root)
    parquet_files = duckdb_store._daily_bar_files(pd.Timestamp(args.start), pd.Timestamp(args.end), adjusted=True)
    parquet_bytes = sum(Path(path).stat().st_size for path in parquet_files)
    pandas_result, pandas_samples = _measure(
        lambda: pandas_store.daily_bars(args.start, args.end, fields=fields),
        args.warmups,
        args.repeats,
    )
    duckdb_result, duckdb_samples = _measure(
        lambda: duckdb_store.daily_bars(args.start, args.end, fields=fields),
        args.warmups,
        args.repeats,
    )
    assert_frame_equal(duckdb_result, pandas_result)

    pandas_stats = _stats(pandas_samples, len(pandas_result))
    duckdb_stats = _stats(duckdb_samples, len(duckdb_result))
    speedup = pandas_stats["median_seconds"] / duckdb_stats["median_seconds"]
    payload = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "dataset": {
            "root": str(root),
            "start": args.start,
            "end": args.end,
            "rows": len(pandas_result),
            "columns": list(pandas_result.columns),
            "parquet_files": len(parquet_files),
            "parquet_bytes": parquet_bytes,
            "parquet_gib": round(parquet_bytes / (1024**3), 4),
        },
        "methodology": {
            "warmups": args.warmups,
            "repeats": args.repeats,
            "statistic": "median; nearest-rank p95",
            "correctness": "pandas.testing.assert_frame_equal",
        },
        "environment": {
            "platform": platform.platform(),
            "processor": platform.processor(),
            "python": sys.version.split()[0],
            "pandas": pd.__version__,
            "duckdb": duckdb.__version__,
        },
        "results": {
            "pandas": pandas_stats,
            "duckdb": duckdb_stats,
            "duckdb_speedup": round(speedup, 3),
        },
    }
    output = Path(args.out)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
