"""Fill specific Tushare daily raw files by querying in stock-code chunks."""

from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Iterable

import pandas as pd
import tushare as ts

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.ingest_tushare_required import DEFAULT_SECRET_FILE, load_token, parse_yyyymmdd, raw_trade_date_file, write_named_parquet
from qm.data_lake import LakeLayout


def chunks(values: list[str], size: int) -> Iterable[list[str]]:
    for index in range(0, len(values), size):
        yield values[index : index + size]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trade_dates", nargs="+", help="Trade dates to fill, YYYYMMDD.")
    parser.add_argument("--root", default="data/lake", help="Data lake root path.")
    parser.add_argument("--env-file", default=str(DEFAULT_SECRET_FILE), help="Local env file containing TUSHARE_TOKEN.")
    parser.add_argument("--chunk-size", type=int, default=500, help="Number of stock codes per request.")
    parser.add_argument("--retries", type=int, default=3, help="Retries per stock-code chunk.")
    parser.add_argument("--sleep-seconds", type=float, default=0.2, help="Sleep between requests.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    token = load_token(args.env_file) or os.environ.get("TUSHARE_TOKEN")
    if not token:
        raise RuntimeError(f"Set TUSHARE_TOKEN or create {args.env_file}.")

    layout = LakeLayout(Path(args.root))
    symbols_path = layout.metadata_file("symbols")
    symbols = pd.read_parquet(symbols_path)
    fallback_codes = sorted(symbols["asset"].dropna().unique().tolist())
    pro = ts.pro_api(token)
    fetched_at = datetime.now(UTC).replace(tzinfo=None)

    for trade_date in args.trade_dates:
        if parse_yyyymmdd(trade_date) is None:
            raise ValueError(f"Invalid trade date: {trade_date}")
        daily_basic_file = raw_trade_date_file(layout, "daily_basic", trade_date)
        if daily_basic_file.exists():
            daily_basic = pd.read_parquet(daily_basic_file, columns=["ts_code"])
            codes = sorted(daily_basic["ts_code"].dropna().unique().tolist())
        else:
            codes = fallback_codes
        frames = []
        for code_chunk in chunks(codes, args.chunk_size):
            last_error: Exception | None = None
            for attempt in range(1, args.retries + 1):
                try:
                    frame = pro.daily(ts_code=",".join(code_chunk), start_date=trade_date, end_date=trade_date)
                    break
                except Exception as exc:  # noqa: BLE001
                    last_error = exc
                    if attempt < args.retries:
                        time.sleep(args.sleep_seconds * attempt)
            else:
                assert last_error is not None
                raise last_error
            if not frame.empty:
                frames.append(frame)
            if args.sleep_seconds:
                time.sleep(args.sleep_seconds)
        daily = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
        if not daily.empty:
            daily = daily.drop_duplicates(["ts_code", "trade_date"], keep="last")
        daily["source"] = "tushare"
        daily["ingested_at"] = fetched_at
        out_file = raw_trade_date_file(layout, "daily", trade_date)
        write_named_parquet(daily, out_file.parent, out_file.name)
        print(f"{trade_date}\trows={len(daily)}\t{out_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
