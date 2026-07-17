"""Run a lightweight long-short daily cross-sectional backtest."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from qm.data_store import DataStore
from qm.research.backtest import backtest_long_short_factor
from qm.research.universe import build_daily_universe


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="data/lake")
    parser.add_argument("--factors", required=True)
    parser.add_argument("--factor", required=True)
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--quantile", type=float, default=0.2)
    parser.add_argument("--cost-bps", type=float, default=0.0)
    parser.add_argument("--use-universe", action="store_true")
    parser.add_argument("--out-dir", default="data/lake/gold/backtests")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    store = DataStore(Path(args.root))
    factors = pd.read_parquet(args.factors)
    universe = build_daily_universe(store, args.start, args.end) if args.use_universe else None
    result = backtest_long_short_factor(
        store,
        factors,
        args.factor,
        args.start,
        args.end,
        quantile=args.quantile,
        universe=universe,
        cost_bps=args.cost_bps,
    )
    out_dir = Path(args.out_dir) / f"factor={args.factor}" / f"quantile={args.quantile:g}"
    out_dir.mkdir(parents=True, exist_ok=True)
    result.daily_returns.to_parquet(out_dir / "daily_returns.parquet", index=False)
    result.positions.to_parquet(out_dir / "positions.parquet", index=False)
    result.summary.to_parquet(out_dir / "summary.parquet", index=False)
    result.annual_returns.to_parquet(out_dir / "annual_returns.parquet", index=False)
    result.monthly_returns.to_parquet(out_dir / "monthly_returns.parquet", index=False)
    result.drawdown.to_parquet(out_dir / "drawdown.parquet", index=False)
    print(result.summary.to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
