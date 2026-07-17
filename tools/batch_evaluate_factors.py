"""Evaluate every factor in a factor parquet and build a ranking table."""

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
    parser.add_argument("--factors", required=True)
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--horizon", type=int, default=5)
    parser.add_argument("--out-dir", default="data/lake/gold/evaluation_batch")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    factors = pd.read_parquet(args.factors)
    store = DataStore(Path(args.root))
    out_dir = Path(args.out_dir) / f"horizon={args.horizon}"
    out_dir.mkdir(parents=True, exist_ok=True)
    summaries = []
    names = sorted(factors["factor"].dropna().unique().tolist())
    for index, name in enumerate(names, start=1):
        result = evaluate_factor(store, factors, name, args.start, args.end, horizon=args.horizon)
        factor_dir = out_dir / f"factor={name}"
        factor_dir.mkdir(parents=True, exist_ok=True)
        result.ic.to_parquet(factor_dir / "ic.parquet", index=False)
        result.quantile_returns.to_parquet(factor_dir / "quantile_returns.parquet", index=False)
        result.long_short.to_parquet(factor_dir / "long_short.parquet", index=False)
        result.period_summary.to_parquet(factor_dir / "period_summary.parquet", index=False)
        result.summary.to_parquet(factor_dir / "summary.parquet", index=False)
        result.coverage.to_parquet(factor_dir / "coverage.parquet", index=False)
        result.factor_stats.to_parquet(factor_dir / "factor_stats.parquet", index=False)
        result.autocorrelation.to_parquet(factor_dir / "autocorrelation.parquet", index=False)
        result.ic_decay.to_parquet(factor_dir / "ic_decay.parquet", index=False)
        summaries.append(result.summary)
        print(f"[{index}/{len(names)}] {name}")
    ranking = pd.concat(summaries, ignore_index=True)
    ranking["rank_ic_ir_abs"] = ranking["rank_ic_ir"].abs()
    ranking = ranking.sort_values(["rank_ic_ir_abs", "rank_ic_mean"], ascending=[False, False]).reset_index(drop=True)
    ranking.to_parquet(out_dir / "ranking.parquet", index=False)
    ranking.to_csv(out_dir / "ranking.csv", index=False)
    print(ranking.to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
