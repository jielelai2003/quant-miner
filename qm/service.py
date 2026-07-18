"""FastAPI service boundary for market-data queries."""

from __future__ import annotations

import json
import logging
import os
import re
import time
import uuid
from datetime import date
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Histogram, generate_latest
from pydantic import BaseModel, Field, model_validator

from qm.backtest_service import PriceFactor, run_price_factor_backtest
from qm.duckdb_store import DAILY_BAR_COLUMNS, DuckDBDataStore

LOGGER = logging.getLogger("quant_miner.api")
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


class BacktestRequest(BaseModel):
    start: date
    end: date
    factor: PriceFactor = "momentum_5d"
    quantile: float = Field(default=0.2, gt=0.0, le=0.5)
    cost_bps: float = Field(default=5.0, ge=0.0, le=100.0)

    @model_validator(mode="after")
    def dates_are_ordered(self) -> BacktestRequest:
        if self.end <= self.start:
            raise ValueError("end must be after start")
        return self


def _fields(value: str) -> list[str]:
    fields = [field.strip() for field in value.split(",") if field.strip()]
    invalid = sorted(set(fields) - DAILY_BAR_COLUMNS)
    if invalid:
        raise HTTPException(status_code=400, detail=f"Unknown fields: {', '.join(invalid)}")
    return fields


def _request_id(value: str | None) -> str:
    return value if value is not None and REQUEST_ID_PATTERN.fullmatch(value) else uuid.uuid4().hex


def create_app(data_root: str | Path | None = None) -> FastAPI:
    root = Path(data_root or os.getenv("QM_DATA_ROOT", "data/lake"))
    store = DuckDBDataStore(root)
    registry = CollectorRegistry()
    request_count = Counter(
        "qm_http_requests_total",
        "HTTP requests handled by Quant Miner.",
        ("method", "path", "status"),
        registry=registry,
    )
    request_latency = Histogram(
        "qm_http_request_duration_seconds",
        "HTTP request latency.",
        ("method", "path"),
        registry=registry,
    )
    rows_returned = Counter(
        "qm_market_data_rows_returned_total",
        "Market-data rows returned by the API.",
        registry=registry,
    )
    backtest_count = Counter(
        "qm_backtests_total",
        "Backtest requests by terminal status.",
        ("status",),
        registry=registry,
    )
    backtest_duration = Histogram(
        "qm_backtest_duration_seconds",
        "Backtest execution duration.",
        registry=registry,
    )

    application = FastAPI(
        title="Quant Miner API",
        version="0.1.0",
        description="Market-data query and backtesting service.",
    )

    @application.middleware("http")
    async def observe_request(request: Request, call_next):
        started = time.perf_counter()
        status = 500
        request_id = _request_id(request.headers.get("X-Request-ID"))
        request.state.request_id = request_id
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            elapsed = time.perf_counter() - started
            route = request.scope.get("route")
            path = getattr(route, "path", request.url.path)
            request_count.labels(request.method, path, str(status)).inc()
            request_latency.labels(request.method, path).observe(elapsed)
            LOGGER.info(
                json.dumps(
                    {
                        "event": "http_request",
                        "request_id": request_id,
                        "method": request.method,
                        "path": path,
                        "status": status,
                        "duration_ms": round(elapsed * 1000, 3),
                    }
                )
            )

    @application.get("/health", tags=["operations"])
    def health() -> dict[str, str | bool]:
        return {
            "status": "ok",
            "service": "quant-miner",
            "data_root_exists": root.exists(),
        }

    @application.get("/metrics", include_in_schema=False)
    def metrics() -> Response:
        return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)

    @application.get("/v1/bars", tags=["market-data"])
    def bars(
        start: date,
        end: date,
        fields: str = "open,high,low,close,volume,amount",
        adjusted: bool = True,
        limit: int = Query(default=1000, ge=1, le=10_000),
    ) -> dict[str, object]:
        try:
            frame = store.query_daily_bars(
                start.isoformat(),
                end.isoformat(),
                fields=_fields(fields),
                adjusted=adjusted,
                limit=limit,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        rows_returned.inc(len(frame))
        records = jsonable_encoder(frame.to_dict(orient="records"))
        return {
            "start": start,
            "end": end,
            "adjusted": adjusted,
            "limit": limit,
            "rows": len(records),
            "data": records,
        }

    @application.post("/v1/backtests", tags=["backtests"])
    def run_backtest(parameters: BacktestRequest, request: Request) -> dict[str, object]:
        started = time.perf_counter()
        run_id = uuid.uuid4().hex
        terminal_status = "failed"
        error: str | None = None
        try:
            result = run_price_factor_backtest(
                store,
                start=parameters.start.isoformat(),
                end=parameters.end.isoformat(),
                factor=parameters.factor,
                quantile=parameters.quantile,
                cost_bps=parameters.cost_bps,
            )
            terminal_status = "completed"
            return {
                "run_id": run_id,
                "status": terminal_status,
                "parameters": parameters.model_dump(mode="json"),
                "duration_seconds": round(time.perf_counter() - started, 6),
                "result": result,
            }
        except ValueError as exc:
            error = f"{type(exc).__name__}: {exc}"
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            elapsed = time.perf_counter() - started
            backtest_count.labels(terminal_status).inc()
            backtest_duration.observe(elapsed)
            LOGGER.info(
                json.dumps(
                    {
                        "event": "backtest_finished",
                        "request_id": request.state.request_id,
                        "run_id": run_id,
                        "status": terminal_status,
                        "duration_ms": round(elapsed * 1000, 3),
                        "error": error,
                    }
                )
            )

    return application


app = create_app()
