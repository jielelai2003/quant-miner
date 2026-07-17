from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest

from qm.data_lake import LakeLayout
from qm.data_quality import DataQualityError
from qm.data_store import DataStore
from qm.research.quality import daily_quality_report
from tools.ingest_tushare_required import (
    append_ingestion_log,
    build_bronze_daily_bar,
    build_month_outputs,
)


def _raw_daily() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "trade_date": "20240103",
                "ts_code": "000002.SZ",
                "open": 10.0,
                "high": 11.0,
                "low": 9.0,
                "close": 10.5,
                "vol": 100.0,
                "amount": 1_050.0,
                "pre_close": 10.0,
                "ingested_at": "2024-01-03 18:00:00",
            },
            {
                "trade_date": "20240102",
                "ts_code": "000001.SZ",
                "open": 8.0,
                "high": 9.0,
                "low": 7.5,
                "close": 8.4,
                "vol": 200.0,
                "amount": 1_680.0,
                "pre_close": 8.0,
                "ingested_at": "2024-01-02 18:00:00",
            },
            {
                "trade_date": "20240102",
                "ts_code": "000001.SZ",
                "open": 8.1,
                "high": 9.1,
                "low": 7.6,
                "close": 8.6,
                "vol": 210.0,
                "amount": 1_806.0,
                "pre_close": 8.0,
                "ingested_at": "2024-01-04 18:00:00",
            },
        ]
    )


def test_bronze_transform_audits_order_and_keeps_latest_revision() -> None:
    bronze, report = build_bronze_daily_bar(_raw_daily(), datetime(2024, 1, 5))

    assert len(bronze) == 2
    assert bronze.loc[0, "close"] == 8.6
    assert report.input_rows == 3
    assert report.output_rows == 2
    assert report.duplicate_rows_removed == 1
    assert report.was_out_of_order is True


def test_bronze_transform_turns_non_numeric_price_into_audited_failure() -> None:
    raw = _raw_daily().iloc[:1].copy()
    raw["close"] = raw["close"].astype("object")
    raw.loc[raw.index[0], "close"] = "not-a-number"

    with pytest.raises(DataQualityError) as captured:
        build_bronze_daily_bar(raw, datetime(2024, 1, 5))

    assert captured.value.report is not None
    assert captured.value.report.missing_price_rows == 1


def test_month_build_logs_quality_failure_without_writing_bronze(tmp_path: Path) -> None:
    layout = LakeLayout(tmp_path)
    raw = _raw_daily().iloc[:1].copy()
    raw.loc[raw.index[0], "high"] = 9.0
    raw_path = layout.raw("tushare", "daily", "cn", 2024)
    raw_path.mkdir(parents=True)
    raw.to_parquet(raw_path / "trade_date=20240103.parquet", index=False)

    results = build_month_outputs(layout, 2024, 1, datetime(2024, 1, 5))

    failure = next(result for result in results if result.dataset == "daily_bar")
    assert failure.status == "failed"
    assert failure.quality_report is not None
    assert failure.quality_report.invalid_ohlc_rows == 1
    assert not (layout.bronze_daily_bar(2024, 1) / "part-000.parquet").exists()

    append_ingestion_log(layout, "quality-test", results)
    log = pd.read_parquet(layout.metadata_file("ingestion_log"))
    assert log.loc[0, "status"] == "failed"
    assert log.loc[0, "invalid_ohlc_rows"] == 1
    assert log.loc[0, "input_row_count"] == 1


def test_daily_quality_report_uses_full_ohlc_envelope_check(tmp_path: Path) -> None:
    layout = LakeLayout(tmp_path)
    partition = layout.bronze_daily_bar(2024, 1)
    partition.mkdir(parents=True)
    bars = pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-02"]),
            "asset": ["000001.SZ"],
            "open": [10.0],
            "high": [9.0],
            "low": [8.0],
            "close": [10.0],
            "volume": [100.0],
            "amount": [1_000.0],
        }
    )
    bars.to_parquet(partition / "part-000.parquet", index=False)

    report = daily_quality_report(
        store=DataStore(tmp_path),
        start="2024-01-01",
        end="2024-01-31",
    )

    summary = report["summary"].set_index("dataset")
    assert summary.loc["daily_bar", "invalid_ohlc_rows"] == 1
    assert summary.loc["daily_bar", "bad_price_rows"] == 1
