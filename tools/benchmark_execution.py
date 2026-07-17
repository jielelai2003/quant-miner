"""Benchmark Python and C++ execution kernels over identical event arrays."""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from qm.execution import cpp_available, execute_events_cpp, execute_events_python


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=int, default=1_000_000)
    parser.add_argument("--assets", type=int, default=1_000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--warmups", type=int, default=1)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--out", default="benchmarks/results/execution_kernel.json")
    return parser.parse_args()


def _event_arrays(size: int, assets: int, seed: int) -> tuple[np.ndarray, ...]:
    rng = np.random.default_rng(seed)
    asset_id = rng.integers(0, assets, size=size, dtype=np.int32)
    side = rng.choice(np.array([-1, 1], dtype=np.int8), size=size)
    quantity = rng.uniform(1.0, 100.0, size=size)
    market_price = rng.uniform(5.0, 500.0, size=size)
    offset = rng.normal(0.0, 0.002, size=size)
    limit_price = market_price * (1.0 + side * offset)
    limit_price[rng.random(size) < 0.3] = 0.0
    available_quantity = quantity * rng.uniform(0.0, 1.5, size=size)
    return asset_id, side, quantity, limit_price, market_price, available_quantity


def _measure(operation, warmup_args: tuple[np.ndarray, ...], args: tuple[np.ndarray, ...], warmups: int, repeats: int):
    for _ in range(warmups):
        operation(*warmup_args, initial_cash=10_000_000.0, fee_bps=2.5)
    samples = []
    result = None
    for _ in range(repeats):
        started = time.perf_counter()
        result = operation(*args, initial_cash=10_000_000.0, fee_bps=2.5)
        samples.append(time.perf_counter() - started)
    return result, samples


def _stats(samples: list[float], events: int) -> dict[str, float | list[float]]:
    median = statistics.median(samples)
    ordered = sorted(samples)
    p95_index = min(len(ordered) - 1, max(0, round(0.95 * len(ordered) + 0.5) - 1))
    return {
        "samples_seconds": [round(sample, 6) for sample in samples],
        "median_seconds": round(median, 6),
        "p95_seconds": round(ordered[p95_index], 6),
        "events_per_second": round(events / median, 2),
    }


def _verify(cpp_result, python_result) -> None:
    for key in ["filled_quantity", "fill_price", "fee", "cash_after", "position_after"]:
        np.testing.assert_allclose(cpp_result[key], python_result[key], rtol=0.0, atol=1e-9)
    np.testing.assert_array_equal(cpp_result["status"], python_result["status"])
    np.testing.assert_allclose(cpp_result["final_cash"], python_result["final_cash"], rtol=0.0, atol=1e-9)
    if cpp_result["final_positions"].keys() != python_result["final_positions"].keys():
        raise AssertionError("Final position keys differ")
    for asset, position in python_result["final_positions"].items():
        np.testing.assert_allclose(cpp_result["final_positions"][asset], position, rtol=0.0, atol=1e-9)


def _compiler() -> str:
    try:
        result = subprocess.run(["g++", "--version"], check=True, capture_output=True, text=True)
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return result.stdout.splitlines()[0]


def main() -> None:
    args = parse_args()
    if args.events < 1 or args.assets < 1 or args.repeats < 1 or args.warmups < 0:
        raise ValueError("events, assets, and repeats must be positive; warmups must be non-negative")
    if not cpp_available():
        raise RuntimeError("C++ module is unavailable; follow docs/cpp_execution.md before benchmarking")

    events = _event_arrays(args.events, args.assets, args.seed)
    warmup_size = min(args.events, 10_000)
    warmup = tuple(array[:warmup_size] for array in events)
    python_result, python_samples = _measure(
        execute_events_python,
        warmup,
        events,
        args.warmups,
        args.repeats,
    )
    cpp_result, cpp_samples = _measure(
        execute_events_cpp,
        warmup,
        events,
        args.warmups,
        args.repeats,
    )
    _verify(cpp_result, python_result)

    python_stats = _stats(python_samples, args.events)
    cpp_stats = _stats(cpp_samples, args.events)
    payload = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "workload": {
            "events": args.events,
            "assets": args.assets,
            "seed": args.seed,
            "input_bytes": sum(array.nbytes for array in events),
            "market_order_rate": 0.3,
            "fee_bps": 2.5,
        },
        "methodology": {
            "warmup_events": warmup_size,
            "warmups": args.warmups,
            "repeats": args.repeats,
            "statistic": "median; nearest-rank p95",
            "correctness": "exact status/keys; numeric outputs all-close at atol=1e-9",
        },
        "environment": {
            "platform": platform.platform(),
            "processor": platform.processor(),
            "python": sys.version.split()[0],
            "numpy": np.__version__,
            "compiler": _compiler(),
            "build_type": "Release",
            "cpp_standard": "C++20",
        },
        "results": {
            "python": python_stats,
            "cpp": cpp_stats,
            "cpp_speedup": round(python_stats["median_seconds"] / cpp_stats["median_seconds"], 3),
        },
    }
    output = Path(args.out)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()

