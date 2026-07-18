# Market Data / Backtesting Platform Roadmap

## Product positioning

Quant Miner is evolving from a local factor-research repository into a
reproducible market-data and backtesting platform. The target architecture
keeps Python for ingestion and research, uses DuckDB to query the existing
Parquet lake, exposes stable APIs, and reserves C++ for a measured
performance-sensitive execution kernel.

The project must remain useful while this migration happens. Existing
`DataStore`, factor research, and backtest commands are compatibility
boundaries rather than disposable prototypes.

## Delivery stages

### Stage 1: engineering and correctness baseline

- [x] Package metadata and dependency groups.
- [x] Unified `qm` CLI for sample generation, queries, quality reports,
  backtests, service startup, and C++ availability.
- [x] Deterministic daily-bar quality contract.
- [x] pytest unit and boundary tests.
- [x] DuckDB-backed `DataStore` implementation with parity tests.
- [x] Reproducible query benchmark with machine and methodology metadata.

### Stage 2: service boundary

- [x] FastAPI health and bars endpoints.
- [x] Synchronous bounded backtest endpoint with no process-local pseudo queue.
- [x] Structured HTTP logs with request attributes.
- [x] Prometheus-compatible request, row-count, and backtest metrics.
- [x] Dockerfile and local compose configuration.
- [x] Successful Docker image build and runtime verification. On 2026-07-17,
  Docker Desktop 29.5.2 built `quant-miner:local`; the sample lake was mounted
  read-only, the container became `healthy`, `/health` returned `ok`,
  `/metrics` returned HTTP 200, and `/v1/bars` returned five rows.

### Stage 3: execution kernel

- [x] Reference Python order/execution state machine.
- [x] C++20 implementation exposed through pybind11.
- [x] Native tests and golden tests proving identical fills, cash, positions,
  status, and fees.
- [x] Benchmarks over deterministic synthetic event streams.
- [x] `scikit-build-core` source packaging installs the extension as
  `qm._execution_cpp`.
- [x] Multi-stage production image compiles and verifies the C++ extension.

### Stage 4: release evidence

- [x] Independent GitHub Actions jobs for all-source lint, Python 3.11/3.13,
  native CTest, and Docker runtime smoke tests.
- [x] Versioned query, backtest, execution, and lake-inventory benchmark JSON
  with README summaries.
- [x] Public deterministic generator; private Tushare data is
  never required to run the test suite.
- [x] Public `jielelai2003/quant-miner` repository on `main`; private lake data, local
  token files, Chrome session data, generated samples, and vendor-doc exports
  are ignored.
- [x] Platform wheel with packaged C++ extension verified on Windows
  (`quant_miner-0.1.0-cp313-cp313-win_amd64.whl`, 198,322 bytes) and Linux
  inside Docker (`cp313-cp313-linux_x86_64`, 124,975 bytes).

## Current verified evidence

As of 2026-07-18:

- 65 pytest tests pass with the compiled extension loaded, including golden
  parity; native CTest passes 1/1.
- Overall statement coverage is 91.98%, and CI enforces a 90% minimum.
  Preprocess is at 100%; neutralize, universe, and custom factors are at 98%;
  evaluate is at 96%; exposure and liquidity are at 92% and 90%.
- Ruff passes over the complete maintained surface: `qm`, `tests`, and `tools`.
- The service tests cover health, stable limited queries, invalid fields,
  Prometheus output, synchronous backtest results, validation, and failures.
- The default public sample contains 20 assets, 130 trading days, and 2,600
  rows. The API smoke test completes a 102-day momentum backtest with explicit
  turnover costs.
- The 2024 full-materialization benchmark covers 1,293,893 rows in 12 Parquet
  files (84,478,095 bytes). Pandas median latency is 0.355893 seconds and
  DuckDB median latency is 0.376780 seconds. DuckDB is 0.945 times Pandas in
  this specific workload, so no acceleration claim is made.
- The compared query outputs pass strict `assert_frame_equal` validation,
  including nanosecond timestamp compatibility.
- The C++ execution kernel processes 29,325,513.21 events/second versus
  916,656.58 for the Python reference on the recorded one-million-event
  workload, a 31.992-times median speedup. Native tests and compiled golden
  parity pass before the result is accepted.
- The full local lake inventory records 25,586 files and 7,063,463,887 bytes
  (7.0635 decimal GB), split by raw/bronze/silver/gold/metadata.
- The deterministic 2,600-row end-to-end sample backtest has a 0.317213-second
  median and 0.326538-second p95 over ten runs. Timing includes DuckDB reads,
  factor construction, portfolio simulation, costs, and report serialization;
  all result fingerprints are identical.
- Release verification passes 65 pytest tests, a 90% coverage gate (91.98%
  measured), Ruff, CTest, binary wheel build, Compose config parsing, and API
  smoke. The read-only Docker runtime uses UID 10001, loads the packaged C++
  extension, returns five bars, and completes the 102-day sample backtest.
  A global `pip check` still reports an unrelated shared-environment conflict:
  installed Torch 2.12.0 requires setuptools below 82 while the Conda
  environment has 82.0.1; Quant Miner's declared runtime dependencies and wheel
  build succeed, so the project does not mutate the user's global Torch stack.

## Data-quality policy

The bronze daily-bar boundary uses `(date, asset)` as its unique key.

- Dates are parsed and normalized before comparison.
- Empty assets and invalid dates are rejected in strict mode.
- Duplicate keys deterministically keep the last observation by default.
- Output is stably sorted by `date, asset`, so unordered vendor responses
  produce reproducible files.
- Missing OHLC values and impossible/non-positive OHLC envelopes are rejected
  in strict mode.
- Non-strict mode is available for audits and produces explicit counts; it
  does not silently turn bad prices into valid observations.

The implementation and its report schema live in `qm/data_quality.py`.

This contract is now enforced by both snapshot and monthly Tushare bronze
builds. Successful ingestion logs persist input/output counts, duplicate
removals, missing keys/prices, invalid OHLC rows, and source-order status.
Strict failures preserve raw data, do not overwrite bronze/silver output, and
produce a non-zero command result. Integration tests exercise both success and
failed-partition paths.

## Benchmark rules

Numbers shown publicly must come from a committed benchmark artifact, not an
interactive timing or an estimate.

Every result records:

- dataset range, row count, and selected columns;
- warm-up and measured run counts;
- all timing samples, median, p95, and records/second;
- OS, processor string, Python, Pandas, and DuckDB versions;
- a correctness check over the compared outputs.

Run the first query benchmark with:

```powershell
python tools\benchmark_query_engines.py `
  --start 2024-01-01 `
  --end 2024-12-31 `
  --warmups 1 `
  --repeats 5
```

The output is written to `benchmarks/results/query_engines.json`.

## Definition of done for the platform conversion

The conversion is complete only when a clean checkout can:

1. install from declared dependencies;
2. run all Python and C++ correctness tests;
3. start the API and pass its health smoke test;
4. run a documented example backtest without private credentials;
5. regenerate benchmark artifacts;
6. build and run through Docker;
7. pass the same gates in GitHub Actions.
