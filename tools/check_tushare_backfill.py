"""Check Tushare 2000-point backfill progress in the local data lake."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import pandas as pd


DATASETS = ["daily", "adj_factor", "daily_basic"]
TRADE_DATE_RE = re.compile(r"trade_date=(\d{8})\.parquet$")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="data/lake", help="Data lake root path.")
    parser.add_argument("--start-date", default="20000101", help="Coverage start date.")
    parser.add_argument("--end-date", help="Coverage end date. Defaults to latest trading date in metadata calendar.")
    return parser.parse_args()


def raw_dates(root: Path, dataset: str) -> set[str]:
    base = root / "raw" / "vendor=tushare" / f"dataset={dataset}" / "market=cn"
    dates: set[str] = set()
    for path in base.glob("year=*/trade_date=*.parquet"):
        match = TRADE_DATE_RE.search(path.name)
        if match:
            dates.add(match.group(1))
    return dates


def expected_dates(root: Path, start_date: str, end_date: str | None) -> list[str]:
    calendar_path = root / "metadata" / "trading_calendar.parquet"
    if not calendar_path.exists():
        raise FileNotFoundError(f"Missing {calendar_path}")
    calendar = pd.read_parquet(calendar_path)
    frame = calendar[calendar["is_trading_day"]].copy()
    frame["ymd"] = pd.to_datetime(frame["date"]).dt.strftime("%Y%m%d")
    if end_date is None:
        end_date = frame["ymd"].max()
    frame = frame[(frame["ymd"] >= start_date) & (frame["ymd"] <= end_date)]
    return frame["ymd"].sort_values().tolist()


def main() -> int:
    args = parse_args()
    root = Path(args.root)
    expected = expected_dates(root, args.start_date, args.end_date)
    expected_set = set(expected)
    print(f"expected_trade_days={len(expected)}")
    print(f"range={expected[0] if expected else ''}..{expected[-1] if expected else ''}")

    complete_sets = []
    for dataset in DATASETS:
        dates = raw_dates(root, dataset)
        covered = dates & expected_set
        missing = sorted(expected_set - dates)
        complete_sets.append(covered)
        print(
            f"{dataset}: files={len(dates)} covered={len(covered)} "
            f"first={min(covered) if covered else ''} last={max(covered) if covered else ''} "
            f"missing={len(missing)}"
        )
        if missing:
            print(f"  next_missing={missing[0]}")

    common = set.intersection(*complete_sets) if complete_sets else set()
    print(f"complete_all_datasets={len(common)}")
    print(f"complete_last={max(common) if common else ''}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
