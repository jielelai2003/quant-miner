import pandas as pd
import pytest

from qm.data_quality import DailyBarQualityPolicy, DataQualityError, normalize_daily_bars


def _bars() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"date": "2024-01-03", "asset": "000002.SZ", "open": 10.0, "high": 11.0, "low": 9.0, "close": 10.5},
            {"date": "2024-01-02", "asset": "000001.SZ", "open": 8.0, "high": 9.0, "low": 7.5, "close": 8.5},
            {"date": "2024-01-02", "asset": "000001.SZ", "open": 8.1, "high": 9.1, "low": 7.6, "close": 8.6},
        ]
    )


def test_normalize_daily_bars_sorts_and_keeps_last_duplicate() -> None:
    clean, report = normalize_daily_bars(_bars())

    assert list(clean["asset"]) == ["000001.SZ", "000002.SZ"]
    assert clean.loc[0, "close"] == 8.6
    assert report.input_rows == 3
    assert report.output_rows == 2
    assert report.duplicate_rows_removed == 1
    assert report.was_out_of_order is True


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("date", None),
        ("asset", " "),
        ("close", None),
    ],
)
def test_strict_policy_rejects_missing_required_values(column: str, value: object) -> None:
    frame = _bars().iloc[:1].copy()
    frame.loc[frame.index[0], column] = value

    with pytest.raises(DataQualityError):
        normalize_daily_bars(frame)


def test_invalid_ohlc_is_reported_when_non_strict() -> None:
    frame = _bars().iloc[:1].copy()
    frame.loc[frame.index[0], "high"] = 9.5
    policy = DailyBarQualityPolicy(reject_invalid_ohlc=False)

    clean, report = normalize_daily_bars(frame, policy)

    assert len(clean) == 1
    assert report.invalid_ohlc_rows == 1


def test_strict_error_carries_auditable_report() -> None:
    frame = _bars().iloc[:1].copy()
    frame.loc[frame.index[0], "close"] = None

    with pytest.raises(DataQualityError) as captured:
        normalize_daily_bars(frame)

    assert captured.value.report is not None
    assert captured.value.report.input_rows == 1
    assert captured.value.report.missing_price_rows == 1


def test_duplicate_resolution_prefers_latest_ingestion_timestamp() -> None:
    frame = pd.concat([_bars().iloc[[1]], _bars().iloc[[2]]], ignore_index=True)
    frame["ingested_at"] = pd.to_datetime(["2024-01-03", "2024-01-02"])

    clean, report = normalize_daily_bars(frame)

    assert report.duplicate_rows_removed == 1
    assert clean.loc[0, "close"] == 8.5
