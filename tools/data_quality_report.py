"""Generate a daily data quality report."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from qm.data_store import DataStore
from qm.research.quality import daily_quality_report


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="data/lake")
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--out-dir", default="data/lake/gold/data_quality")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    report = daily_quality_report(DataStore(Path(args.root)), args.start, args.end)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, frame in report.items():
        frame.to_parquet(out_dir / f"{name}.parquet", index=False)
    print(report["summary"].to_string(index=False))
    print(f"wrote report tables to {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

