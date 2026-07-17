"""Analyze factor performance across traded-amount liquidity buckets."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from qm.data_store import DataStore
from qm.research import analyze_factor_liquidity


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="data/lake")
    parser.add_argument("--factors", required=True)
    parser.add_argument("--factor", required=True)
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--horizon", type=int, default=5)
    parser.add_argument("--buckets", type=int, default=3)
    parser.add_argument("--factor-quantile", type=float, default=0.2)
    parser.add_argument("--out-dir", default="data/lake/gold/factor_liquidity")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    factors = pd.read_parquet(args.factors)
    result = analyze_factor_liquidity(
        DataStore(Path(args.root)),
        factors,
        args.factor,
        args.start,
        args.end,
        horizon=args.horizon,
        buckets=args.buckets,
        factor_quantile=args.factor_quantile,
    )
    out_dir = Path(args.out_dir) / f"factor={args.factor}" / f"horizon={args.horizon}"
    out_dir.mkdir(parents=True, exist_ok=True)
    result.bucket_returns.to_parquet(out_dir / "bucket_returns.parquet", index=False)
    result.bucket_returns.to_csv(out_dir / "bucket_returns.csv", index=False)
    result.summary.to_parquet(out_dir / "summary.parquet", index=False)
    result.summary.to_csv(out_dir / "summary.csv", index=False)
    print(result.summary.to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
