"""Application-level factor backtests and in-memory run tracking."""

from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

import pandas as pd

from qm.data_store import DataStore
from qm.research.backtest import backtest_long_short_factor

PriceFactor = Literal["momentum_5d", "reversal_5d"]


def build_price_factor(
    store: DataStore,
    start: str,
    end: str,
    factor: PriceFactor,
) -> pd.DataFrame:
    """Build a five-day price factor using only information available at t."""

    warmup_start = store.previous_trading_day(start, 5).strftime("%Y-%m-%d")
    close = store.close_matrix(warmup_start, end, adjusted=True)
    if close.empty:
        return pd.DataFrame(columns=["date", "asset", "factor", "value", "asof_date", "version"])
    values = close.pct_change(5, fill_method=None)
    if factor == "reversal_5d":
        values = -values
    elif factor != "momentum_5d":
        raise ValueError(f"Unsupported factor: {factor}")
    values = values.loc[(values.index >= pd.Timestamp(start)) & (values.index <= pd.Timestamp(end))]
    output = values.stack(future_stack=True).rename("value").reset_index()
    output = output.rename(columns={"level_0": "date", "level_1": "asset"})
    output["factor"] = factor
    output["asof_date"] = output["date"]
    output["version"] = "price_factor_v1"
    return output[["date", "asset", "factor", "value", "asof_date", "version"]]


def _records(frame: pd.DataFrame) -> list[dict[str, object]]:
    return json.loads(frame.to_json(orient="records", date_format="iso"))


def run_price_factor_backtest(
    store: DataStore,
    *,
    start: str,
    end: str,
    factor: PriceFactor,
    quantile: float,
    cost_bps: float,
) -> dict[str, object]:
    factors = build_price_factor(store, start, end, factor)
    if factors.empty:
        raise ValueError("No factor observations are available for the requested range")
    result = backtest_long_short_factor(
        store,
        factors,
        factor,
        start,
        end,
        quantile=quantile,
        cost_bps=cost_bps,
    )
    return {
        "factor": factor,
        "summary": _records(result.summary)[0],
        "daily_returns": _records(result.daily_returns),
        "annual_returns": _records(result.annual_returns),
        "monthly_returns": _records(result.monthly_returns),
        "drawdown": _records(result.drawdown),
    }


@dataclass
class BacktestJobStore:
    """Thread-safe local job registry for the single-process demo service."""

    _jobs: dict[str, dict[str, object]] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def create(self, parameters: dict[str, object]) -> str:
        run_id = uuid.uuid4().hex
        now = datetime.now(UTC).isoformat()
        with self._lock:
            self._jobs[run_id] = {
                "run_id": run_id,
                "status": "queued",
                "parameters": parameters,
                "created_at": now,
                "started_at": None,
                "finished_at": None,
                "duration_seconds": None,
                "result": None,
                "error": None,
            }
        return run_id

    def get(self, run_id: str) -> dict[str, object] | None:
        with self._lock:
            job = self._jobs.get(run_id)
            return dict(job) if job is not None else None

    def execute(self, run_id: str, operation) -> None:
        started = time.perf_counter()
        with self._lock:
            job = self._jobs[run_id]
            job["status"] = "running"
            job["started_at"] = datetime.now(UTC).isoformat()
        try:
            result = operation()
        except Exception as exc:  # task boundary records failure for later retrieval
            with self._lock:
                job = self._jobs[run_id]
                job["status"] = "failed"
                job["error"] = f"{type(exc).__name__}: {exc}"
        else:
            with self._lock:
                job = self._jobs[run_id]
                job["status"] = "completed"
                job["result"] = result
        finally:
            with self._lock:
                job = self._jobs[run_id]
                job["finished_at"] = datetime.now(UTC).isoformat()
                job["duration_seconds"] = round(time.perf_counter() - started, 6)

