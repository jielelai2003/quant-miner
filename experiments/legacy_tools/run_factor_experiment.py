"""Run a custom factor research experiment: build factors and rank them."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from qm.data_store import DataStore
from qm.research import build_custom_factors, evaluate_factor


def _available_end(store: DataStore, start: str, requested_end: str, horizon: int) -> str:
    requested = pd.Timestamp(requested_end).normalize()
    data_probe_end = max(requested, pd.Timestamp.today().normalize()).strftime("%Y-%m-%d")
    bars = store.daily_bars(start, data_probe_end, fields=["close"], adjusted=True)
    if bars.empty:
        raise ValueError("No daily bars found for the requested experiment period.")

    last_bar_date = pd.Timestamp(bars["date"].max()).normalize()
    calendar = store.trading_calendar(start=start, end=last_bar_date.strftime("%Y-%m-%d"))
    trading_days = calendar.loc[calendar["is_trading_day"], "date"].sort_values().tolist()
    if len(trading_days) <= horizon:
        raise ValueError("Not enough trading days to reserve future labels.")

    safe_end = pd.Timestamp(trading_days[-(horizon + 1)]).normalize()
    return min(requested, safe_end).strftime("%Y-%m-%d")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="data/lake")
    parser.add_argument("--module", required=True, help="Path to a Python factor module under factors/")
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--horizon", type=int, default=5)
    parser.add_argument("--name", help="Experiment name. Defaults to the module file name.")
    parser.add_argument("--out-dir", default="data/lake/gold/experiments")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    module_path = Path(args.module)
    experiment = args.name or module_path.stem
    store = DataStore(Path(args.root))
    base_dir = Path(args.out_dir) / experiment / f"horizon={args.horizon}"
    base_dir.mkdir(parents=True, exist_ok=True)

    evaluation_end = _available_end(store, args.start, args.end, args.horizon)
    if evaluation_end != args.end:
        print(
            f"requested end {args.end} does not have {args.horizon} future trading-day labels; "
            f"evaluating through {evaluation_end}"
        )

    factors = build_custom_factors(store, module_path, args.start, evaluation_end)
    factors_path = base_dir / "factors.parquet"
    factors.to_parquet(factors_path, index=False)

    summaries = []
    names = sorted(factors["factor"].dropna().unique().tolist())
    for index, name in enumerate(names, start=1):
        result = evaluate_factor(store, factors, name, args.start, evaluation_end, horizon=args.horizon)
        factor_dir = base_dir / f"factor={name}"
        factor_dir.mkdir(parents=True, exist_ok=True)
        result.ic.to_parquet(factor_dir / "ic.parquet", index=False)
        result.quantile_returns.to_parquet(factor_dir / "quantile_returns.parquet", index=False)
        result.long_short.to_parquet(factor_dir / "long_short.parquet", index=False)
        result.period_summary.to_parquet(factor_dir / "period_summary.parquet", index=False)
        result.summary.to_parquet(factor_dir / "summary.parquet", index=False)
        summaries.append(result.summary)
        print(f"[{index}/{len(names)}] {name}")

    ranking = pd.concat(summaries, ignore_index=True) if summaries else pd.DataFrame()
    if not ranking.empty:
        ranking["rank_ic_ir_abs"] = ranking["rank_ic_ir"].abs()
        ranking = ranking.sort_values(["rank_ic_ir_abs", "rank_ic_mean"], ascending=[False, False]).reset_index(drop=True)
        ranking.to_parquet(base_dir / "ranking.parquet", index=False)
        ranking.to_csv(base_dir / "ranking.csv", index=False)

    print(f"factors: {factors_path}")
    if ranking.empty:
        print("no ranking generated")
    else:
        print(ranking.to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
