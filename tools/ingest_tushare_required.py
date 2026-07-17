"""Ingest the required Tushare datasets for the first data lake milestone.

The token is read from TUSHARE_TOKEN so credentials are not written to the
repository. The default mode seeds the lake with full stock metadata, a full
trading calendar, and one all-market trading-day snapshot for the three daily
datasets: daily, adj_factor, and daily_basic.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import tushare as ts

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from qm.data_lake import LakeLayout  # noqa: E402
from qm.data_quality import (  # noqa: E402
    DailyBarQualityReport,
    DataQualityError,
    normalize_daily_bars,
)

VENDOR = "tushare"
MARKET = "cn"
DEFAULT_SECRET_FILE = ROOT / "config" / "tushare.local.env"


@dataclass(frozen=True)
class IngestResult:
    dataset: str
    layer: str
    path: Path
    row_count: int
    status: str
    message: str = ""
    start_date: date | None = None
    end_date: date | None = None
    input_row_count: int | None = None
    quality_report: DailyBarQualityReport | None = None


def parse_yyyymmdd(value: Any) -> date | None:
    if value is None or pd.isna(value):
        return None
    text = str(value).strip()
    if not text:
        return None
    return datetime.strptime(text, "%Y%m%d").date()


def normalize_date_column(frame: pd.DataFrame, column: str) -> pd.Series:
    return frame[column].map(parse_yyyymmdd)


def write_parquet(frame: pd.DataFrame, path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    out = path / "part-000.parquet"
    frame.to_parquet(out, index=False)
    return out


def write_named_parquet(frame: pd.DataFrame, path: Path, filename: str) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    out = path / filename
    frame.to_parquet(out, index=False)
    return out


def write_metadata(frame: pd.DataFrame, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path, index=False)
    return path


def raw_path(layout: LakeLayout, dataset: str, day: date) -> Path:
    return layout.raw(VENDOR, dataset, MARKET, day.year)


def raw_trade_date_file(layout: LakeLayout, dataset: str, trade_date: str) -> Path:
    trade_day = parse_yyyymmdd(trade_date)
    if trade_day is None:
        raise ValueError(f"Invalid trade date: {trade_date}")
    return raw_path(layout, dataset, trade_day) / f"trade_date={trade_date}.parquet"


def raw_trade_dates(layout: LakeLayout, dataset: str) -> set[str]:
    dates: set[str] = set()
    base = layout.root / "raw" / f"vendor={VENDOR}" / f"dataset={dataset}" / f"market={MARKET}"
    for path in base.glob("year=*/trade_date=*.parquet"):
        name = path.name
        if name.startswith("trade_date=") and name.endswith(".parquet"):
            dates.add(name.removeprefix("trade_date=").removesuffix(".parquet"))
    return dates


def add_audit_columns(frame: pd.DataFrame, fetched_at: datetime) -> pd.DataFrame:
    out = frame.copy()
    out["source"] = VENDOR
    out["ingested_at"] = fetched_at
    return out


def fetch_stock_basic(pro: Any, fetched_at: datetime) -> pd.DataFrame:
    fields = ",".join(
        [
            "ts_code",
            "symbol",
            "name",
            "area",
            "industry",
            "market",
            "exchange",
            "curr_type",
            "list_status",
            "list_date",
            "delist_date",
            "is_hs",
            "act_name",
            "act_ent_type",
        ]
    )
    frames = []
    for status in ["L", "D", "P"]:
        frame = pro.stock_basic(exchange="", list_status=status, fields=fields)
        if not frame.empty:
            frames.append(frame)
    if not frames:
        return pd.DataFrame()
    frame = pd.concat(frames, ignore_index=True).drop_duplicates("ts_code", keep="last")
    return add_audit_columns(frame, fetched_at)


def to_symbols(stock_basic: pd.DataFrame, fetched_at: datetime) -> pd.DataFrame:
    symbols = pd.DataFrame(
        {
            "asset": stock_basic["ts_code"],
            "exchange": stock_basic.get("exchange", pd.Series(index=stock_basic.index, dtype="object")),
            "name": stock_basic["name"],
            "asset_class": "equity",
            "list_date": normalize_date_column(stock_basic, "list_date"),
            "delist_date": normalize_date_column(stock_basic, "delist_date") if "delist_date" in stock_basic else None,
            "status": stock_basic["list_status"],
            "updated_at": fetched_at,
        }
    )
    return symbols.sort_values("asset").reset_index(drop=True)


def fetch_trade_cal(pro: Any, start_date: str, end_date: str, fetched_at: datetime) -> pd.DataFrame:
    frame = pro.trade_cal(exchange="", start_date=start_date, end_date=end_date)
    return add_audit_columns(frame, fetched_at)


def to_trading_calendar(trade_cal: pd.DataFrame) -> pd.DataFrame:
    cal = trade_cal[["cal_date", "is_open"]].drop_duplicates("cal_date").copy()
    cal = cal.sort_values("cal_date").reset_index(drop=True)
    open_dates = [parse_yyyymmdd(value) for value in cal.loc[cal["is_open"].astype(str) == "1", "cal_date"]]

    previous_by_date: dict[date, date | None] = {}
    next_by_date: dict[date, date | None] = {}
    last_open: date | None = None
    open_idx = 0
    for value in cal["cal_date"]:
        current = parse_yyyymmdd(value)
        while open_idx < len(open_dates) and open_dates[open_idx] <= current:
            last_open = open_dates[open_idx]
            open_idx += 1
        previous_by_date[current] = last_open

    next_open: date | None = None
    for value in reversed(cal["cal_date"].tolist()):
        current = parse_yyyymmdd(value)
        next_by_date[current] = next_open
        if current in open_dates:
            next_open = current

    dates = [parse_yyyymmdd(value) for value in cal["cal_date"]]
    return pd.DataFrame(
        {
            "date": dates,
            "market": MARKET,
            "is_trading_day": cal["is_open"].astype(str) == "1",
            "previous_trading_day": [previous_by_date[value] for value in dates],
            "next_trading_day": [next_by_date[value] for value in dates],
        }
    )


def latest_open_trade_date(trade_cal: pd.DataFrame, today: date) -> str:
    cal = trade_cal[trade_cal["is_open"].astype(str) == "1"].copy()
    cal = cal[cal["cal_date"] <= today.strftime("%Y%m%d")]
    if cal.empty:
        raise RuntimeError("No open trading date found in trade_cal.")
    return str(cal["cal_date"].max())


def fetch_daily_snapshot(pro: Any, dataset: str, trade_date: str, fetched_at: datetime) -> pd.DataFrame:
    if dataset == "daily":
        frame = pro.daily(trade_date=trade_date)
    elif dataset == "adj_factor":
        frame = pro.adj_factor(trade_date=trade_date)
    elif dataset == "daily_basic":
        frame = pro.daily_basic(ts_code="", trade_date=trade_date)
    else:
        raise ValueError(f"Unsupported daily snapshot dataset: {dataset}")
    return add_audit_columns(frame, fetched_at)


def build_bronze_daily_bar(
    daily: pd.DataFrame,
    fetched_at: datetime,
) -> tuple[pd.DataFrame, DailyBarQualityReport]:
    ingested_at = (
        pd.to_datetime(daily["ingested_at"], errors="coerce")
        if "ingested_at" in daily
        else pd.Series(fetched_at, index=daily.index)
    )
    frame = pd.DataFrame(
        {
            "date": normalize_date_column(daily, "trade_date"),
            "asset": daily["ts_code"],
            "open": pd.to_numeric(daily["open"], errors="coerce"),
            "high": pd.to_numeric(daily["high"], errors="coerce"),
            "low": pd.to_numeric(daily["low"], errors="coerce"),
            "close": pd.to_numeric(daily["close"], errors="coerce"),
            "volume": pd.to_numeric(daily["vol"], errors="coerce"),
            "amount": pd.to_numeric(daily["amount"], errors="coerce"),
            "vwap": None,
            "pre_close": pd.to_numeric(daily["pre_close"], errors="coerce"),
            "adj_factor": None,
            "is_suspended": False,
            "source": VENDOR,
            "ingested_at": ingested_at,
        }
    )
    return normalize_daily_bars(frame)


def to_bronze_daily_bar(daily: pd.DataFrame, fetched_at: datetime) -> pd.DataFrame:
    """Compatibility wrapper returning only validated bronze rows."""

    frame, _report = build_bronze_daily_bar(daily, fetched_at)
    return frame


def to_silver_daily_bar(bronze: pd.DataFrame, adj_factor: pd.DataFrame) -> pd.DataFrame:
    adj = pd.DataFrame(
        {
            "date": normalize_date_column(adj_factor, "trade_date"),
            "asset": adj_factor["ts_code"],
            "adj_factor": adj_factor["adj_factor"].astype("float64"),
        }
    )
    frame = bronze.drop(columns=["adj_factor"]).merge(adj, on=["date", "asset"], how="left")
    if frame["adj_factor"].notna().any():
        factor = frame["adj_factor"]
        for column in ["open", "high", "low", "close", "pre_close"]:
            frame[column] = frame[column] * factor
    return frame[bronze.columns].sort_values(["date", "asset"]).reset_index(drop=True)


def append_ingestion_log(layout: LakeLayout, run_id: str, results: list[IngestResult]) -> None:
    created_at = datetime.now(UTC).replace(tzinfo=None)
    rows = [
        {
            "run_id": run_id,
            "vendor": VENDOR,
            "dataset": result.dataset,
            "market": MARKET,
            "start_date": result.start_date,
            "end_date": result.end_date,
            "layer": result.layer,
            "path": str(result.path),
            "input_row_count": (result.input_row_count if result.input_row_count is not None else result.row_count),
            "row_count": result.row_count,
            "status": result.status,
            "checksum": "",
            "message": result.message,
            "duplicate_rows_removed": (
                result.quality_report.duplicate_rows_removed if result.quality_report is not None else None
            ),
            "missing_key_rows": (result.quality_report.missing_key_rows if result.quality_report is not None else None),
            "missing_price_rows": (
                result.quality_report.missing_price_rows if result.quality_report is not None else None
            ),
            "invalid_ohlc_rows": (
                result.quality_report.invalid_ohlc_rows if result.quality_report is not None else None
            ),
            "was_out_of_order": (result.quality_report.was_out_of_order if result.quality_report is not None else None),
            "created_at": created_at,
        }
        for result in results
    ]
    path = layout.metadata_file("ingestion_log")
    new_log = pd.DataFrame(rows)
    if path.exists():
        old_log = pd.read_parquet(path)
        new_log = pd.concat([old_log, new_log], ignore_index=True)
    for column in [
        "input_row_count",
        "row_count",
        "duplicate_rows_removed",
        "missing_key_rows",
        "missing_price_rows",
        "invalid_ohlc_rows",
    ]:
        new_log[column] = new_log[column].astype("Int64")
    new_log["was_out_of_order"] = new_log["was_out_of_order"].astype("boolean")
    write_metadata(new_log, path)


def trade_dates_between(trade_cal: pd.DataFrame, start_date: str, end_date: str) -> list[str]:
    cal = trade_cal[trade_cal["is_open"].astype(str) == "1"].copy()
    cal = cal[(cal["cal_date"] >= start_date) & (cal["cal_date"] <= end_date)]
    return sorted(cal["cal_date"].astype(str).tolist())


def month_key(trade_date: str) -> tuple[int, int]:
    trade_day = parse_yyyymmdd(trade_date)
    if trade_day is None:
        raise ValueError(f"Invalid trade date: {trade_date}")
    return trade_day.year, trade_day.month


def collect_month_raw(layout: LakeLayout, dataset: str, year: int, month: int) -> pd.DataFrame:
    folder = layout.raw(VENDOR, dataset, MARKET, year)
    files = sorted(folder.glob(f"trade_date={year:04d}{month:02d}*.parquet"))
    if not files:
        return pd.DataFrame()
    return pd.concat((pd.read_parquet(path) for path in files), ignore_index=True)


def build_month_outputs(layout: LakeLayout, year: int, month: int, fetched_at: datetime) -> list[IngestResult]:
    results: list[IngestResult] = []
    daily = collect_month_raw(layout, "daily", year, month)
    adj_factor = collect_month_raw(layout, "adj_factor", year, month)
    daily_basic = collect_month_raw(layout, "daily_basic", year, month)

    if not daily.empty:
        try:
            bronze_daily, quality_report = build_bronze_daily_bar(daily, fetched_at)
        except DataQualityError as exc:
            results.append(
                IngestResult(
                    "daily_bar",
                    "bronze",
                    layout.bronze_daily_bar(year, month) / "part-000.parquet",
                    0,
                    "failed",
                    message=str(exc),
                    input_row_count=len(daily),
                    quality_report=exc.report,
                )
            )
        else:
            bronze_file = write_parquet(bronze_daily, layout.bronze_daily_bar(year, month))
            results.append(
                IngestResult(
                    "daily_bar",
                    "bronze",
                    bronze_file,
                    len(bronze_daily),
                    "success",
                    input_row_count=len(daily),
                    quality_report=quality_report,
                )
            )

            if not adj_factor.empty:
                silver_daily = to_silver_daily_bar(bronze_daily, adj_factor)
                silver_file = write_parquet(silver_daily, layout.silver_daily_bar(year, month))
                results.append(
                    IngestResult(
                        "daily_bar_adjusted",
                        "silver",
                        silver_file,
                        len(silver_daily),
                        "success",
                        input_row_count=len(bronze_daily),
                    )
                )

    if not daily_basic.empty:
        bronze_daily_basic_path = (
            layout.root
            / "bronze"
            / "asset_class=equity"
            / "market=cn"
            / "dataset=daily_basic"
            / f"year={year:04d}"
            / f"month={month:02d}"
        )
        daily_basic_file = write_parquet(daily_basic, bronze_daily_basic_path)
        results.append(IngestResult("daily_basic", "bronze", daily_basic_file, len(daily_basic), "success"))

    if not adj_factor.empty:
        adj_bronze_path = (
            layout.root
            / "bronze"
            / "asset_class=equity"
            / "market=cn"
            / "dataset=adjustment_factors"
            / f"year={year:04d}"
            / f"month={month:02d}"
        )
        adj_bronze = pd.DataFrame(
            {
                "date": normalize_date_column(adj_factor, "trade_date"),
                "asset": adj_factor["ts_code"],
                "adj_factor": adj_factor["adj_factor"].astype("float64"),
                "source": VENDOR,
                "updated_at": fetched_at,
            }
        ).sort_values(["date", "asset"])
        adj_file = write_parquet(adj_bronze, adj_bronze_path)
        results.append(IngestResult("adjustment_factors", "bronze", adj_file, len(adj_bronze), "success"))

    return results


def fetch_with_retries(
    pro: Any, dataset: str, trade_date: str, fetched_at: datetime, retries: int, sleep_seconds: float
) -> pd.DataFrame:
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            return fetch_daily_snapshot(pro, dataset, trade_date, fetched_at)
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if attempt < retries:
                time.sleep(sleep_seconds)
    assert last_error is not None
    raise last_error


def run_backfill(args: argparse.Namespace, pro: Any, layout: LakeLayout) -> int:
    fetched_at = datetime.now(UTC).replace(tzinfo=None)
    run_id = str(uuid.uuid4())
    results: list[IngestResult] = []

    stock_basic = fetch_stock_basic(pro, fetched_at)
    stock_raw_file = write_parquet(stock_basic, raw_path(layout, "stock_basic", fetched_at.date()))
    results.append(IngestResult("stock_basic", "raw", stock_raw_file, len(stock_basic), "success"))
    symbols_file = write_metadata(to_symbols(stock_basic, fetched_at), layout.metadata_file("symbols"))
    results.append(IngestResult("symbols", "metadata", symbols_file, len(stock_basic), "success"))

    trade_cal = fetch_trade_cal(pro, args.calendar_start, args.calendar_end, fetched_at)
    trade_cal_raw_file = write_parquet(trade_cal, raw_path(layout, "trade_cal", fetched_at.date()))
    start_day = parse_yyyymmdd(args.calendar_start)
    end_day = parse_yyyymmdd(args.calendar_end)
    results.append(
        IngestResult(
            "trade_cal", "raw", trade_cal_raw_file, len(trade_cal), "success", start_date=start_day, end_date=end_day
        )
    )
    calendar_file = write_metadata(to_trading_calendar(trade_cal), layout.metadata_file("trading_calendar"))
    results.append(
        IngestResult(
            "trading_calendar",
            "metadata",
            calendar_file,
            len(trade_cal),
            "success",
            start_date=start_day,
            end_date=end_day,
        )
    )
    append_ingestion_log(layout, run_id, results)

    latest = args.end_date or latest_open_trade_date(trade_cal, date.today())
    trade_dates = trade_dates_between(trade_cal, args.start_date, latest)
    if args.max_days:
        trade_dates = trade_dates[: args.max_days]
    if args.reverse:
        trade_dates = list(reversed(trade_dates))

    total = len(trade_dates)
    print(f"run_id={run_id}")
    print(f"backfill_start={args.start_date}")
    print(f"backfill_end={latest}")
    print(f"trade_days={total}")

    month_touched: set[tuple[int, int]] = set()
    dataset_failures: dict[str, int] = defaultdict(int)
    monthly_quality_failures = 0
    day_results: list[IngestResult] = []

    datasets = ["daily", "adj_factor"]
    if not args.skip_daily_basic:
        datasets.append("daily_basic")

    if args.missing_only:
        expected = set(trade_dates)
        missing_by_dataset = {dataset: expected - raw_trade_dates(layout, dataset) for dataset in datasets}
        missing_union = set().union(*missing_by_dataset.values())
        trade_dates = [trade_date for trade_date in trade_dates if trade_date in missing_union]
        total = len(trade_dates)
        print("missing_only=true")
        for dataset in datasets:
            print(f"missing_{dataset}={len(missing_by_dataset[dataset])}")
        print(f"missing_trade_days={total}")

    for idx, trade_date in enumerate(trade_dates, start=1):
        trade_day = parse_yyyymmdd(trade_date)
        if trade_day is None:
            continue
        month_touched.add(month_key(trade_date))

        row_parts = []
        for dataset in datasets:
            out_file = raw_trade_date_file(layout, dataset, trade_date)
            if out_file.exists() and not args.force:
                row_parts.append(f"{dataset}=skip")
                continue

            try:
                frame = fetch_with_retries(pro, dataset, trade_date, fetched_at, args.retries, args.sleep_seconds)
                out_file = write_named_parquet(frame, out_file.parent, out_file.name)
                day_results.append(
                    IngestResult(
                        dataset, "raw", out_file, len(frame), "success", start_date=trade_day, end_date=trade_day
                    )
                )
                row_parts.append(f"{dataset}={len(frame)}")
                if args.sleep_seconds:
                    time.sleep(args.sleep_seconds)
            except Exception as exc:  # noqa: BLE001
                dataset_failures[dataset] += 1
                day_results.append(
                    IngestResult(
                        dataset,
                        "raw",
                        out_file,
                        0,
                        "failed",
                        message=str(exc),
                        start_date=trade_day,
                        end_date=trade_day,
                    )
                )
                row_parts.append(f"{dataset}=failed")
                if args.stop_on_error:
                    append_ingestion_log(layout, run_id, day_results)
                    raise

        if idx == 1 or idx == total or idx % args.progress_every == 0 or any("failed" in part for part in row_parts):
            print(f"[{idx}/{total}] {trade_date} " + " ".join(row_parts), flush=True)

        if len(day_results) >= args.log_batch_size:
            append_ingestion_log(layout, run_id, day_results)
            day_results.clear()

        if args.build_monthly and idx % args.monthly_batch_days == 0:
            monthly_results: list[IngestResult] = []
            for year, month in sorted(month_touched):
                monthly_results.extend(build_month_outputs(layout, year, month, fetched_at))
            if monthly_results:
                monthly_quality_failures += sum(result.status == "failed" for result in monthly_results)
                append_ingestion_log(layout, run_id, monthly_results)

    if day_results:
        append_ingestion_log(layout, run_id, day_results)

    if args.build_monthly:
        monthly_results = []
        for year, month in sorted(month_touched):
            monthly_results.extend(build_month_outputs(layout, year, month, fetched_at))
        if monthly_results:
            monthly_quality_failures += sum(result.status == "failed" for result in monthly_results)
            append_ingestion_log(layout, run_id, monthly_results)
        print(f"monthly_partitions_built={len(month_touched)}")

    if dataset_failures:
        print("failures=" + ",".join(f"{dataset}:{count}" for dataset, count in sorted(dataset_failures.items())))
        return 2
    if monthly_quality_failures:
        print(f"monthly_quality_failures={monthly_quality_failures}")
        return 2
    return 0


def positive_int(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return parsed


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mode",
        choices=["snapshot", "backfill"],
        default="snapshot",
        help="snapshot pulls one trading day; backfill pulls all trading days in a range.",
    )
    parser.add_argument("--root", default="data/lake", help="Data lake root path.")
    parser.add_argument(
        "--env-file",
        default=str(DEFAULT_SECRET_FILE),
        help="Local env file containing TUSHARE_TOKEN. Environment variables still take precedence.",
    )
    parser.add_argument("--calendar-start", default="19900101", help="Trading calendar start date.")
    parser.add_argument(
        "--calendar-end",
        default=date.today().strftime("%Y%m%d"),
        help="Trading calendar end date.",
    )
    parser.add_argument("--trade-date", help="Snapshot trading date. Defaults to latest open date in trade_cal.")
    parser.add_argument("--start-date", default="20000101", help="Backfill start trading date.")
    parser.add_argument("--end-date", help="Backfill end trading date. Defaults to latest open trading date.")
    parser.add_argument("--max-days", type=int, help="Limit backfill to the first N selected trading days.")
    parser.add_argument("--reverse", action="store_true", help="Backfill newest dates first.")
    parser.add_argument(
        "--missing-only", action="store_true", help="Only fetch trade-date dataset files missing from raw."
    )
    parser.add_argument("--force", action="store_true", help="Refetch raw trade-date files even if they already exist.")
    parser.add_argument("--stop-on-error", action="store_true", help="Stop the backfill on the first dataset failure.")
    parser.add_argument(
        "--build-monthly", action="store_true", help="Build monthly bronze/silver partitions from raw files."
    )
    parser.add_argument(
        "--monthly-batch-days", type=positive_int, default=120, help="Build monthly outputs every N processed days."
    )
    parser.add_argument(
        "--log-batch-size", type=positive_int, default=200, help="Append ingestion log every N raw dataset results."
    )
    parser.add_argument(
        "--progress-every", type=positive_int, default=20, help="Print progress every N processed trading days."
    )
    parser.add_argument(
        "--sleep-seconds", type=float, default=0.0, help="Sleep after each successful Tushare daily dataset call."
    )
    parser.add_argument(
        "--skip-daily-basic",
        action="store_true",
        help="Skip daily_basic if the account hits Tushare total-volume limits.",
    )
    parser.add_argument(
        "--retries",
        type=positive_int,
        default=1,
        help="Reserved for future retry policy; currently informational.",
    )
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

    layout = LakeLayout(Path(args.root))
    pro = ts.pro_api(token)
    if args.mode == "backfill":
        return run_backfill(args, pro, layout)

    fetched_at = datetime.now(UTC).replace(tzinfo=None)
    run_id = str(uuid.uuid4())
    results: list[IngestResult] = []

    stock_basic = fetch_stock_basic(pro, fetched_at)
    stock_raw_file = write_parquet(stock_basic, raw_path(layout, "stock_basic", fetched_at.date()))
    results.append(IngestResult("stock_basic", "raw", stock_raw_file, len(stock_basic), "success"))
    symbols_file = write_metadata(to_symbols(stock_basic, fetched_at), layout.metadata_file("symbols"))
    results.append(IngestResult("symbols", "metadata", symbols_file, len(stock_basic), "success"))

    trade_cal = fetch_trade_cal(pro, args.calendar_start, args.calendar_end, fetched_at)
    trade_cal_raw_file = write_parquet(trade_cal, raw_path(layout, "trade_cal", fetched_at.date()))
    start_day = parse_yyyymmdd(args.calendar_start)
    end_day = parse_yyyymmdd(args.calendar_end)
    results.append(
        IngestResult(
            "trade_cal", "raw", trade_cal_raw_file, len(trade_cal), "success", start_date=start_day, end_date=end_day
        )
    )
    trading_calendar = to_trading_calendar(trade_cal)
    calendar_file = write_metadata(trading_calendar, layout.metadata_file("trading_calendar"))
    results.append(
        IngestResult(
            "trading_calendar",
            "metadata",
            calendar_file,
            len(trading_calendar),
            "success",
            start_date=start_day,
            end_date=end_day,
        )
    )

    trade_date = args.trade_date or latest_open_trade_date(trade_cal, date.today())
    trade_day = parse_yyyymmdd(trade_date)
    if trade_day is None:
        raise RuntimeError(f"Invalid trade date: {trade_date}")

    daily = fetch_daily_snapshot(pro, "daily", trade_date, fetched_at)
    daily_raw_file = write_parquet(daily, raw_path(layout, "daily", trade_day))
    results.append(
        IngestResult("daily", "raw", daily_raw_file, len(daily), "success", start_date=trade_day, end_date=trade_day)
    )

    adj_factor = fetch_daily_snapshot(pro, "adj_factor", trade_date, fetched_at)
    adj_raw_file = write_parquet(adj_factor, raw_path(layout, "adj_factor", trade_day))
    results.append(
        IngestResult(
            "adj_factor", "raw", adj_raw_file, len(adj_factor), "success", start_date=trade_day, end_date=trade_day
        )
    )

    adjustment_factors = pd.DataFrame(
        {
            "date": normalize_date_column(adj_factor, "trade_date"),
            "asset": adj_factor["ts_code"],
            "adj_factor": adj_factor["adj_factor"].astype("float64"),
            "source": VENDOR,
            "updated_at": fetched_at,
        }
    )
    adj_meta_file = write_metadata(adjustment_factors, layout.metadata_file("adjustment_factors"))
    results.append(
        IngestResult(
            "adjustment_factors",
            "metadata",
            adj_meta_file,
            len(adjustment_factors),
            "success",
            start_date=trade_day,
            end_date=trade_day,
        )
    )

    try:
        bronze_daily, quality_report = build_bronze_daily_bar(daily, fetched_at)
    except DataQualityError as exc:
        results.append(
            IngestResult(
                "daily_bar",
                "bronze",
                layout.bronze_daily_bar(trade_day.year, trade_day.month) / "part-000.parquet",
                0,
                "failed",
                message=str(exc),
                start_date=trade_day,
                end_date=trade_day,
                input_row_count=len(daily),
                quality_report=exc.report,
            )
        )
        append_ingestion_log(layout, run_id, results)
        print(f"run_id={run_id}")
        print(f"daily_bar_quality=failed message={exc}")
        return 2
    bronze_file = write_parquet(bronze_daily, layout.bronze_daily_bar(trade_day.year, trade_day.month))
    results.append(
        IngestResult(
            "daily_bar",
            "bronze",
            bronze_file,
            len(bronze_daily),
            "success",
            start_date=trade_day,
            end_date=trade_day,
            input_row_count=len(daily),
            quality_report=quality_report,
        )
    )

    silver_daily = to_silver_daily_bar(bronze_daily, adj_factor)
    silver_file = write_parquet(silver_daily, layout.silver_daily_bar(trade_day.year, trade_day.month))
    results.append(
        IngestResult(
            "daily_bar_adjusted",
            "silver",
            silver_file,
            len(silver_daily),
            "success",
            start_date=trade_day,
            end_date=trade_day,
        )
    )

    if not args.skip_daily_basic:
        daily_basic = fetch_daily_snapshot(pro, "daily_basic", trade_date, fetched_at)
        daily_basic_raw_file = write_parquet(daily_basic, raw_path(layout, "daily_basic", trade_day))
        results.append(
            IngestResult(
                "daily_basic",
                "raw",
                daily_basic_raw_file,
                len(daily_basic),
                "success",
                start_date=trade_day,
                end_date=trade_day,
            )
        )

        bronze_daily_basic_path = (
            layout.root
            / "bronze"
            / "asset_class=equity"
            / "market=cn"
            / "dataset=daily_basic"
            / f"year={trade_day.year:04d}"
            / f"month={trade_day.month:02d}"
        )
        daily_basic_bronze_file = write_parquet(daily_basic, bronze_daily_basic_path)
        results.append(
            IngestResult(
                "daily_basic",
                "bronze",
                daily_basic_bronze_file,
                len(daily_basic),
                "success",
                start_date=trade_day,
                end_date=trade_day,
            )
        )

    append_ingestion_log(layout, run_id, results)
    print(f"run_id={run_id}")
    print(f"trade_date={trade_date}")
    for result in results:
        print(f"{result.status}\t{result.layer}\t{result.dataset}\trows={result.row_count}\t{result.path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
