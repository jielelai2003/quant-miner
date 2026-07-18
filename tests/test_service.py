import json
import logging
from pathlib import Path

import pandas as pd
from fastapi.testclient import TestClient

from qm.sample_data import generate_sample_lake
from qm.service import create_app


def _data_root(tmp_path: Path) -> Path:
    partition = (
        tmp_path
        / "silver"
        / "asset_class=equity"
        / "market=cn"
        / "dataset=daily_bar_adjusted"
        / "adj=forward"
        / "year=2024"
        / "month=01"
    )
    partition.mkdir(parents=True)
    pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-02", "2024-01-02", "2024-01-03"]),
            "asset": ["000001.SZ", "000002.SZ", "000001.SZ"],
            "close": [8.0, 9.0, 8.2],
            "volume": [100.0, 200.0, 110.0],
        }
    ).to_parquet(partition / "part-000.parquet", index=False)
    return tmp_path


def test_health_reports_data_root(tmp_path: Path) -> None:
    client = TestClient(create_app(_data_root(tmp_path)))

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "quant-miner", "data_root_exists": True}


def test_bars_applies_limit_in_stable_order(tmp_path: Path) -> None:
    client = TestClient(create_app(_data_root(tmp_path)))

    response = client.get(
        "/v1/bars",
        params={"start": "2024-01-01", "end": "2024-01-31", "fields": "close,volume", "limit": 2},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["rows"] == 2
    assert [row["asset"] for row in payload["data"]] == ["000001.SZ", "000002.SZ"]
    assert set(payload["data"][0]) == {"date", "asset", "close", "volume"}


def test_bars_rejects_unknown_field(tmp_path: Path) -> None:
    client = TestClient(create_app(_data_root(tmp_path)))

    response = client.get(
        "/v1/bars",
        params={"start": "2024-01-01", "end": "2024-01-31", "fields": "close,password"},
    )

    assert response.status_code == 400
    assert "Unknown fields" in response.json()["detail"]


def test_metrics_exposes_request_and_row_counters(tmp_path: Path) -> None:
    client = TestClient(create_app(_data_root(tmp_path)))
    client.get(
        "/v1/bars",
        params={"start": "2024-01-01", "end": "2024-01-31", "fields": "close", "limit": 1},
    )

    response = client.get("/metrics")

    assert response.status_code == 200
    assert "qm_http_requests_total" in response.text
    assert "qm_market_data_rows_returned_total 1.0" in response.text


def test_backtest_runs_synchronously(tmp_path: Path) -> None:
    generate_sample_lake(tmp_path, periods=70, assets=12)
    client = TestClient(create_app(tmp_path))

    response = client.post(
        "/v1/backtests",
        json={
            "start": "2024-01-16",
            "end": "2024-03-19",
            "factor": "momentum_5d",
            "quantile": 0.2,
            "cost_bps": 5.0,
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "completed"
    assert payload["duration_seconds"] > 0
    assert payload["result"]["summary"]["days"] > 30
    assert payload["result"]["summary"]["total_cost"] > 0


def test_backtest_request_validates_dates_and_parameters(tmp_path: Path) -> None:
    client = TestClient(create_app(tmp_path))

    response = client.post(
        "/v1/backtests",
        json={
            "start": "2024-02-01",
            "end": "2024-01-01",
            "factor": "momentum_5d",
            "quantile": 0.0,
        },
    )

    assert response.status_code == 422


def test_backtest_without_observations_returns_400(tmp_path: Path) -> None:
    generate_sample_lake(tmp_path, periods=40, assets=10)
    client = TestClient(create_app(tmp_path))

    response = client.post(
        "/v1/backtests",
        json={
            "start": "2025-01-01",
            "end": "2025-02-01",
            "factor": "momentum_5d",
            "quantile": 0.2,
            "cost_bps": 5.0,
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "No factor observations are available for the requested range"


def test_request_id_is_validated_and_returned(tmp_path: Path) -> None:
    client = TestClient(create_app(_data_root(tmp_path)))

    supplied = client.get("/health", headers={"X-Request-ID": "interview-demo.42"})
    generated = client.get("/health", headers={"X-Request-ID": "invalid request id"})

    assert supplied.headers["X-Request-ID"] == "interview-demo.42"
    assert generated.headers["X-Request-ID"] != "invalid request id"
    assert len(generated.headers["X-Request-ID"]) == 32


def test_backtest_terminal_log_contains_request_and_run_ids(tmp_path: Path, caplog) -> None:
    generate_sample_lake(tmp_path, periods=70, assets=12)
    client = TestClient(create_app(tmp_path))

    with caplog.at_level(logging.INFO, logger="quant_miner.api"):
        response = client.post(
            "/v1/backtests",
            headers={"X-Request-ID": "request-123"},
            json={
                "start": "2024-01-16",
                "end": "2024-03-19",
                "factor": "momentum_5d",
                "quantile": 0.2,
                "cost_bps": 5.0,
            },
        )

    payloads = [json.loads(record.message) for record in caplog.records]
    terminal = next(payload for payload in payloads if payload["event"] == "backtest_finished")
    assert terminal["request_id"] == "request-123"
    assert terminal["run_id"] == response.json()["run_id"]
    assert terminal["status"] == "completed"
    assert terminal["error"] is None
    assert terminal["duration_ms"] > 0
