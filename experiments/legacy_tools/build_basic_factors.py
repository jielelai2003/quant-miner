"""Build basic daily factors into the gold layer."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from qm.data_store import DataStore
from qm.research import build_basic_daily_factors


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="data/lake")
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--out", default="data/lake/gold/factors/basic_daily.parquet")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    store = DataStore(Path(args.root))
    factors = build_basic_daily_factors(store, args.start, args.end)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    factors.to_parquet(out, index=False)
    print(f"wrote {len(factors)} rows to {out}")
    print(factors.groupby('factor')['value'].count().to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
