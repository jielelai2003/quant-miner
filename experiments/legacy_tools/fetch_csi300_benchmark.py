"""Fetch CSI 300 daily benchmark returns from Tushare."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import pandas as pd
import tushare as ts

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


DEFAULT_ENV_FILE = ROOT / "config" / "tushare.local.env"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ts-code", default="000300.SH", help="Tushare index code for CSI 300.")
    parser.add_argument("--start-date", default="20210101")
    parser.add_argument("--end-date")
    parser.add_argument("--env-file", default=str(DEFAULT_ENV_FILE))
    parser.add_argument("--out", default="data/lake/gold/benchmarks/csi300_daily.parquet")
    return parser.parse_args()


def load_token(env_file: str) -> str | None:
    token = os.environ.get("TUSHARE_TOKEN")
    if token:
        return token
    path = Path(env_file)
    if not path.exists():
        return None
    for line in path.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        key, value = text.split("=", 1)
        if key.strip() == "TUSHARE_TOKEN":
            return value.strip().strip("'\"")
    return None


def main() -> int:
    args = parse_args()
    token = load_token(args.env_file)
    if not token:
        raise RuntimeError(f"Set TUSHARE_TOKEN or create {args.env_file}.")

    end_date = args.end_date or pd.Timestamp.today().strftime("%Y%m%d")
    pro = ts.pro_api(token)
    frame = pro.index_daily(ts_code=args.ts_code, start_date=args.start_date, end_date=end_date)
    if frame.empty:
        raise RuntimeError(f"No index_daily rows returned for {args.ts_code}.")

    frame = frame.copy()
    frame["date"] = pd.to_datetime(frame["trade_date"], format="%Y%m%d")
    frame = frame.sort_values("date").reset_index(drop=True)
    frame["return"] = frame["close"].astype("float64").pct_change(fill_method=None)
    frame["benchmark"] = args.ts_code
    out = frame[
        [
            "date",
            "benchmark",
            "ts_code",
            "trade_date",
            "open",
            "high",
            "low",
            "close",
            "pre_close",
            "change",
            "pct_chg",
            "vol",
            "amount",
            "return",
        ]
    ]

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out.to_parquet(out_path, index=False)
    out.to_csv(out_path.with_suffix(".csv"), index=False)
    print(f"rows: {len(out)}")
    print(f"start: {out['date'].min().date()}")
    print(f"end: {out['date'].max().date()}")
    print(f"out: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
