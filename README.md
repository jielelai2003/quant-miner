# Quant Miner

[![CI](https://github.com/jielelai2003/quant-miner/actions/workflows/ci.yml/badge.svg)](https://github.com/jielelai2003/quant-miner/actions/workflows/ci.yml)

A reproducible A-share market-data and backtesting platform with a Python
research layer, DuckDB/Parquet storage, FastAPI service boundary, and a
packaged C++20 execution kernel.

The repository is designed as a software-engineering portfolio project. It
prioritizes reproducible evidence, explicit data-quality rules, stable
interfaces, and honest benchmark reporting over strategy-return claims.

## Architecture

```text
Tushare or deterministic public generator
                    |
                    v
       raw -> bronze -> silver -> gold
              partitioned Parquet
                    |
          +---------+----------+
          |                    |
     DuckDB query API     Python research API
          |                    |
          +---------+----------+
                    |
             FastAPI / qm CLI
                    |
          C++20 execution kernel
          (Python golden reference)
```

Core boundaries:

- Python: ingestion, normalization, research, backtesting, API, and CLI.
- DuckDB + Parquet: local analytical storage and predicate/projection pushdown.
- C++20 + pybind11: deterministic order-event execution.
- FastAPI: synchronous bounded market-data and backtest requests.
- Prometheus + structured logs: request and backtest observability.
- Docker and GitHub Actions: reproducible builds and independent quality gates.

## Five-minute demo

With the local Python environment and Docker Desktop:

```powershell
python tools\generate_sample_data.py --root data\sample_lake
docker compose up --build
```

Then open:

- OpenAPI: `http://localhost:8000/docs`
- health: `http://localhost:8000/health`
- metrics: `http://localhost:8000/metrics`

The production image is a non-root, read-only container. Its multi-stage build
compiles and installs `qm._execution_cpp`; the build fails if the C++ module
cannot be imported.

For local source development, install a C++ compiler, CMake, and Ninja, then:

```powershell
python -m pip install -e ".[api,dev,ingest,research]"
qm cpp-status
qm sample --root data\sample_lake
qm bars --root data\sample_lake --start 2024-01-02 --end 2024-01-31 --limit 5
qm backtest --root data\sample_lake --start 2024-02-01 --end 2024-06-21
```

Run the API without Docker:

```powershell
qm serve --data-root data\sample_lake
```

## Supported CLI

`qm` is the maintained public command surface:

| Command | Purpose |
| --- | --- |
| `qm sample` | Generate deterministic public Parquet data |
| `qm bars` | Query daily bars through DuckDB |
| `qm quality` | Write data-quality report tables |
| `qm backtest` | Run a synchronous price-factor backtest |
| `qm serve` | Start the FastAPI service |
| `qm cpp-status` | Verify the packaged C++ acceleration module |

`tools/` contains only CI, ingestion, benchmark, and compatibility entry
points. Earlier one-off research programs are preserved under
`experiments/legacy_tools/` and are not part of the supported platform API.

## HTTP API

### Market data

```http
GET /v1/bars?start=2024-01-02&end=2024-01-31&fields=close,volume&limit=100
```

The service validates the field whitelist and applies `limit` inside DuckDB.
Unknown fields return HTTP 400 instead of being interpolated into SQL.

### Backtest

```http
POST /v1/backtests
Content-Type: application/json

{
  "start": "2024-02-01",
  "end": "2024-06-21",
  "factor": "momentum_5d",
  "quantile": 0.2,
  "cost_bps": 5.0
}
```

The endpoint returns HTTP 200 with the completed result. It is intentionally
synchronous: the public workload has a measured median of about 0.317 seconds,
so the service does not pretend that an in-memory dictionary is a durable job
queue. A future long-running API would use PostgreSQL and a separate worker.

Every response includes `X-Request-ID`. Structured completion logs correlate
request ID, run ID, status, duration, and error. `/metrics` exposes request
counts/latency, returned rows, backtest status, and duration.

See [API documentation](docs/api.md).

## Data-quality contract

Daily-bar ingestion applies deterministic rules before a partition becomes
research-visible:

- normalize vendor names and timestamp types;
- reject missing `date` or `asset` keys;
- deduplicate by `date, asset` with an explicit keep-last policy;
- stably sort by `date, asset`, even when the vendor response is unordered;
- reject missing OHLC values in strict mode;
- reject non-positive or impossible OHLC envelopes;
- record duplicate, missing-value, invalid-price, and ordering counts;
- preserve raw input and avoid publishing bronze/silver output on strict
  validation failure.

The deterministic generator contains no licensed market data or credentials.
Private `data/lake`, generated `data/sample_lake`, `.env`, and local Tushare
token files are excluded from Git.

See [data-lake design](docs/data_lake.md) and
[platform roadmap](docs/platform_roadmap.md).

## Verified evidence

Recorded on 2026-07-17. Benchmark JSON includes workload, machine, dependency,
warm-up, sample, median, and p95 metadata.

### Correctness and delivery

- 65-test baseline spanning data quality, DuckDB parity, factor research,
  backtesting, API behavior, and Python/C++ golden parity.
- Overall statement coverage: approximately 92%; CI rejects coverage below 90%.
- Native CTest: 1/1 passed.
- CI gates: all-source lint, Python 3.11/3.13 package tests, native C++ tests,
  Docker build, compiled-extension check, container health, and API smoke.
- Docker Desktop 29.5.2: image built; container became `healthy`; `/health`
  returned `ok`; `/metrics` returned HTTP 200; `/v1/bars` returned five rows.

### Data lake

| Measure | Value |
| --- | ---: |
| Files | 25,586 |
| Bytes | 7,063,463,887 |
| Decimal GB | 7.0635 |

Artifact:
[data_lake_inventory.json](benchmarks/results/data_lake_inventory.json)

### End-to-end backtest

The 2,600-row public sample contains 20 assets and 130 trading days. Timing
includes DuckDB reads, five-day factor construction, portfolio simulation,
turnover costs, and result serialization.

| Measure | Value |
| --- | ---: |
| Median | 0.317213 s |
| p95 | 0.326538 s |

Artifact: [backtest.json](benchmarks/results/backtest.json)

### Query engines

The compared 2024 query materializes 1,293,893 identical rows.

| Engine | Median | Relative result |
| --- | ---: | ---: |
| Pandas | 0.355893 s | baseline |
| DuckDB | 0.376780 s | 0.945x Pandas |

DuckDB was not faster for this full-materialization workload, so the project
makes no acceleration claim. It remains the service engine because it provides
SQL-level projection, filtering, and limiting without loading unrelated
columns into Python.

Artifact: [query_engines.json](benchmarks/results/query_engines.json)

### Python versus C++

One million deterministic order events, 1,000 assets, seed 42, one warm-up,
and five measured runs:

| Kernel | Median | Events/second |
| --- | ---: | ---: |
| Python | 1.090921 s | 916,656.58 |
| C++20 | 0.034100 s | 29,325,513.21 |

Measured median speedup: **31.992x**. Every event output and final state passes
golden parity before the benchmark is accepted.

Artifact:
[execution_kernel.json](benchmarks/results/execution_kernel.json)

## Repository layout

```text
qm/                       maintained Python package and CLI
cpp/                      C++20 kernel, pybind11 binding, native tests
tests/                    unit, boundary, integration, and parity tests
tools/                    maintained ingestion/benchmark/smoke entry points
benchmarks/results/       versioned machine-readable evidence
docs/                     architecture and operational documentation
experiments/legacy_tools/ archived research programs
factors/                  example factor modules
```

## Engineering decisions

- DuckDB instead of PostgreSQL for read-heavy local analytics and a
  single-container demo.
- Synchronous backtests instead of a non-durable pseudo queue.
- C++ only behind a measured boundary with a readable Python reference.
- Synthetic public data for reproducibility; licensed/private data stays local.
- Benchmark regressions are reported honestly, including workloads where
  DuckDB does not beat Pandas.

Detailed references:

- [API and operations](docs/api.md)
- [C++ build and benchmark contract](docs/cpp_execution.md)
- [data-lake design](docs/data_lake.md)
- [legacy research reference](docs/research_framework.md)
- [platform roadmap](docs/platform_roadmap.md)

## Scope

This repository is not a brokerage gateway, production exchange simulator, or
investment recommendation. The next justified expansion is durable
PostgreSQL-backed asynchronous work only when backtests become too long for the
bounded synchronous API.
