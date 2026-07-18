# Quant Miner API

## Run locally

Install the API and development dependencies:

```powershell
python -m pip install -e ".[api,dev,research]"
```

Generate the deterministic public lake:

```powershell
qm sample --root data\sample_lake
```

Docker Compose uses this public sample path by default:

```powershell
docker compose up --build
```

To mount the private full lake instead:

```powershell
$env:QM_DATA_ROOT_HOST = "./data/lake"
docker compose up --build
```

Start the server against that lake:

```powershell
$env:QM_DATA_ROOT = "data/sample_lake"
uvicorn qm.service:app --host 0.0.0.0 --port 8000
```

Interactive OpenAPI documentation is available at `http://localhost:8000/docs`.

## Operations

### Request correlation

Every response includes `X-Request-ID`.

- A caller-provided ID matching `[A-Za-z0-9._-]{1,128}` is preserved.
- Missing or invalid IDs are replaced by a random 32-character hexadecimal ID.
- The same ID is written to the structured HTTP log.
- Backtest completion logs include `request_id`, `run_id`, terminal `status`,
  `duration_ms`, and `error`.

Example terminal event:

```json
{
  "event": "backtest_finished",
  "request_id": "interview-demo.42",
  "run_id": "<opaque id>",
  "status": "completed",
  "duration_ms": 301.4,
  "error": null
}
```

### `GET /health`

Returns service liveness and whether the configured data root exists. It does
not scan every Parquet partition.

### `GET /metrics`

Returns Prometheus text exposition for:

- request count by method, route, and status;
- request latency;
- market-data rows returned;
- completed and failed backtest requests;
- backtest duration.

## Market data

### `GET /v1/bars`

Parameters:

- `start`, `end`: inclusive ISO dates;
- `fields`: comma-separated field whitelist;
- `adjusted`: use forward-adjusted silver bars by default;
- `limit`: SQL-level result cap from 1 to 10,000.

Example:

```text
/v1/bars?start=2024-01-02&end=2024-01-31&fields=close,volume&limit=100
```

Unknown fields are rejected with HTTP 400 rather than interpolated into SQL.

## Backtests

### `POST /v1/backtests`

The first public API supports `momentum_5d` and `reversal_5d`. Both signals use
five prior trading days and set `asof_date` equal to the signal date. The
existing long-short engine then applies next-trading-day returns, turnover,
and basis-point costs.

Example request:

```json
{
  "start": "2024-02-01",
  "end": "2024-06-21",
  "factor": "momentum_5d",
  "quantile": 0.2,
  "cost_bps": 5.0
}
```

The service runs this bounded portfolio backtest synchronously and responds
with HTTP 200:

```json
{
  "run_id": "<opaque id>",
  "status": "completed",
  "parameters": {
    "start": "2024-02-01",
    "end": "2024-06-21",
    "factor": "momentum_5d",
    "quantile": 0.2,
    "cost_bps": 5.0
  },
  "duration_seconds": 0.31,
  "result": {
    "summary": {}
  }
}
```

The result contains the summary, daily returns, annual/monthly returns, and
drawdown. A request with no usable observations returns HTTP 400. The API does
not pretend to provide a durable queue: callers receive the result from the
same request that performs the work.

## Public sample data

`qm.sample_data.generate_sample_lake()` creates fixed-seed synthetic adjusted
bars, symbols, and a trading calendar. The default dataset contains:

- 20 synthetic assets;
- 130 trading days;
- 2,600 daily-bar rows;
- monthly Parquet partitions;
- no licensed data or credentials.

The data is for correctness and deployment demonstrations, not for investment
claims. The generated directory is ignored by Git because it is reproducible.

The recorded end-to-end benchmark over this sample covers DuckDB reads,
five-day momentum construction, portfolio simulation, costs, and report
serialization. Its 2026-07-17 median is 0.317213 seconds and p95 is 0.326538
seconds over ten measured runs. The artifact is
`benchmarks/results/backtest.json`; synthetic strategy returns are not
investment evidence.

Run the full API smoke test:

```powershell
python tools\smoke_api.py --root data\sample_lake
```

## Current execution model

Backtests run synchronously because the deterministic public workload has a
recorded median of about 0.317 seconds. This removes the misleading semantics
of an in-memory queue and works consistently across multiple API workers.

If workloads become long-running, the next design is a separate versioned
asynchronous endpoint backed by PostgreSQL and a durable worker. That expansion
is intentionally outside the current single-container scope.
