"""Evaluate one factor from a factor parquet file."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from qm.data_store import DataStore
from qm.research import evaluate_factor


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="data/lake")
    parser.add_argument("--factors", default="data/lake/gold/factors/basic_daily.parquet")
    parser.add_argument("--factor", required=True)
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--horizon", type=int, default=5)
    parser.add_argument("--out-dir", default="data/lake/gold/evaluation")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    store = DataStore(Path(args.root))
    factors = pd.read_parquet(args.factors)
    result = evaluate_factor(store, factors, args.factor, args.start, args.end, horizon=args.horizon)

    out_dir = Path(args.out_dir) / f"factor={args.factor}" / f"horizon={args.horizon}"
    out_dir.mkdir(parents=True, exist_ok=True)
    result.ic.to_parquet(out_dir / "ic.parquet", index=False)
    result.quantile_returns.to_parquet(out_dir / "quantile_returns.parquet", index=False)
    result.long_short.to_parquet(out_dir / "long_short.parquet", index=False)
    result.period_summary.to_parquet(out_dir / "period_summary.parquet", index=False)
    result.summary.to_parquet(out_dir / "summary.parquet", index=False)
    result.coverage.to_parquet(out_dir / "coverage.parquet", index=False)
    result.factor_stats.to_parquet(out_dir / "factor_stats.parquet", index=False)
    result.autocorrelation.to_parquet(out_dir / "autocorrelation.parquet", index=False)
    result.ic_decay.to_parquet(out_dir / "ic_decay.parquet", index=False)
    print(result.summary.to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
