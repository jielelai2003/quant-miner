"""Benchmark the reproducible end-to-end sample factor backtest."""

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

from qm.backtest_service import run_price_factor_backtest
from qm.duckdb_store import DuckDBDataStore
from qm.sample_data import generate_sample_lake


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="data/sample_lake")
    parser.add_argument("--start", default="2024-02-01")
    parser.add_argument("--end", default="2024-06-21")
    parser.add_argument("--warmups", type=int, default=1)
    parser.add_argument("--repeats", type=int, default=10)
    parser.add_argument("--out", default="benchmarks/results/backtest.json")
    return parser.parse_args()


def _stats(samples: list[float], input_rows: int) -> dict[str, float | list[float]]:
    median = statistics.median(samples)
    ordered = sorted(samples)
    p95_index = min(len(ordered) - 1, max(0, round(0.95 * len(ordered) + 0.5) - 1))
    return {
        "samples_seconds": [round(sample, 6) for sample in samples],
        "median_seconds": round(median, 6),
        "p95_seconds": round(ordered[p95_index], 6),
        "input_rows_per_second": round(input_rows / median, 2),
    }


def main() -> None:
    args = parse_args()
    if args.repeats < 1 or args.warmups < 0:
        raise ValueError("repeats must be >= 1 and warmups must be >= 0")

    summary = generate_sample_lake(args.root, periods=130, assets=20, seed=7)
    store = DuckDBDataStore(Path(args.root))

    def operation() -> dict[str, object]:
        return run_price_factor_backtest(
            store,
            start=args.start,
            end=args.end,
            factor="momentum_5d",
            quantile=0.2,
            cost_bps=5.0,
        )

    for _ in range(args.warmups):
        operation()
    samples = []
    fingerprints = []
    result: dict[str, object] = {}
    for _ in range(args.repeats):
        started = time.perf_counter()
        result = operation()
        samples.append(time.perf_counter() - started)
        fingerprints.append(json.dumps(result, sort_keys=True, allow_nan=False))
    if len(set(fingerprints)) != 1:
        raise AssertionError("Backtest output changed across identical measured runs")

    payload = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "workload": {
            "root": str(summary.root),
            "dataset_start": summary.start,
            "dataset_end": summary.end,
            "bar_rows": summary.bar_rows,
            "assets": summary.assets,
            "trading_days": summary.trading_days,
            "backtest_start": args.start,
            "backtest_end": args.end,
            "factor": "momentum_5d",
            "quantile": 0.2,
            "cost_bps": 5.0,
        },
        "methodology": {
            "warmups": args.warmups,
            "repeats": args.repeats,
            "statistic": "median; nearest-rank p95",
            "scope": "DuckDB reads + factor construction + portfolio simulation + report serialization",
            "correctness": "all measured result JSON fingerprints must be identical",
        },
        "environment": {
            "platform": platform.platform(),
            "processor": platform.processor(),
            "python": sys.version.split()[0],
            "pandas": pd.__version__,
            "duckdb": duckdb.__version__,
        },
        "result_summary": result["summary"],
        "performance": _stats(samples, summary.bar_rows),
    }
    output = Path(args.out)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

