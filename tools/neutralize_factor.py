"""Neutralize one factor by size and/or industry."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from qm.data_store import DataStore
from qm.research.neutralize import neutralize_factor


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="data/lake")
    parser.add_argument("--factors", required=True)
    parser.add_argument("--factor", required=True)
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--no-size", action="store_true")
    parser.add_argument("--no-industry", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    factors = pd.read_parquet(args.factors)
    result = neutralize_factor(
        DataStore(Path(args.root)),
        factors,
        args.factor,
        args.start,
        args.end,
        by_size=not args.no_size,
        by_industry=not args.no_industry,
    )
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    result.to_parquet(out, index=False)
    print(f"wrote {len(result)} rows to {out}")
    print(result.groupby("factor")["value"].agg(["count", "mean", "std"]).to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
