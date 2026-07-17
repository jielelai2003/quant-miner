"""Preprocess one factor into a new parquet file."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from qm.research.preprocess import preprocess_factor


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--factors", required=True)
    parser.add_argument("--factor", required=True)
    parser.add_argument("--out", required=True)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    factors = pd.read_parquet(args.factors)
    processed = preprocess_factor(factors, args.factor)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    processed.to_parquet(out, index=False)
    print(f"wrote {len(processed)} rows to {out}")
    print(processed[["factor", "value"]].groupby("factor").agg(["count", "mean", "std"]).to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

