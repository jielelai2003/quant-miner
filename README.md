# Quant Miner

[![CI](https://github.com/jielelai2003/quant-miner/actions/workflows/ci.yml/badge.svg)](https://github.com/jielelai2003/quant-miner/actions/workflows/ci.yml)

**A reproducible A-share market-data, factor-research, backtesting, and C++
execution platform.**

Quant Miner 将 Tushare A 股日频数据整理成可审计的
`raw -> bronze -> silver -> gold` Parquet 数据湖，通过 Python/DuckDB
提供研究和查询接口，通过 FastAPI 暴露市场数据与回测任务，并用经过
golden parity 验证的 C++20 内核加速订单执行模拟。

```text
Tushare / deterministic sample
          ↓
quality contract + deduplication
          ↓
Parquet data lake (raw / bronze / silver / gold)
          ↓
DuckDB + Python research + FastAPI
          ↓
factor evaluation / backtesting / metrics
          ↓
C++20 execution kernel + reproducible benchmarks
```

平台仍在持续扩展，当前完成状态和剩余生产化边界见
[`docs/platform_roadmap.md`](docs/platform_roadmap.md)。

当前已经落地的平台基础：

- `pyproject.toml` 声明运行、API 和开发依赖；
- `qm.data_quality` 定义日线唯一键、缺失值、重复值、OHLC 合法性和乱序处理策略；
- `qm.duckdb_store.DuckDBDataStore` 提供与现有 `DataStore.daily_bars()` 兼容的 DuckDB 查询；
- `qm.service` 提供 health、bars、backtest jobs 和 Prometheus metrics；
- `qm.execution` + `cpp/` 提供 Python reference 与 C++20/pybind11 执行内核；
- `tests/` 覆盖数据质量、查询一致性、研究时序、API、回测和 Python/C++ parity；
- `benchmarks/results/` 保存数据规模、查询、回测和执行内核的正式 JSON 证据；
- Docker/Compose、GitHub Actions、structured HTTP logs 和 90% coverage gate 已配置。

安装开发环境并运行测试：

```powershell
python -m pip install -e ".[api,dev,ingest]"
python -m pytest
```

需要采集真实 Tushare 数据时，将
[`config/tushare.env.example`](config/tushare.env.example) 复制为
`config/tushare.local.env` 并在本地填写 Token；`*.local.env` 不会进入 Git。

运行查询 benchmark：

```powershell
python tools\benchmark_query_engines.py `
  --start 2024-01-01 `
  --end 2024-12-31 `
  --warmups 1 `
  --repeats 5
```

README 中的性能数字只会引用上述脚本生成的正式结果；未运行前不使用估算值。

启动 API：

```powershell
uvicorn qm.service:app --host 0.0.0.0 --port 8000
```

主要端点：

- `GET /health`：服务和数据目录状态；
- `GET /v1/bars?start=2024-01-01&end=2024-01-31&fields=close,volume&limit=1000`：
  通过 DuckDB 查询日线，`limit` 在 SQL 层执行；
- `POST /v1/backtests`：提交 `momentum_5d` 或 `reversal_5d` 回测；
- `GET /v1/backtests/{run_id}`：查询任务状态、摘要、日收益和回撤；
- `GET /metrics`：Prometheus 文本格式的请求数、延迟和返回行数。

所有 HTTP 响应返回 `X-Request-ID`。合法的调用方 ID 会透传，非法或缺失
ID 会替换为随机 32 位 ID；请求日志和回测终态日志使用相同 ID，并同时记录
回测 `run_id/status/duration/error`。

完整接口、请求示例和当前单进程任务模型见
[`docs/api.md`](docs/api.md)。

不使用 Tushare Token 运行公开演示：

```powershell
python tools\generate_sample_data.py --root data\sample_lake
python tools\smoke_api.py --root data\sample_lake
```

默认样例使用固定随机种子生成 20 个合成资产、130 个交易日和 2,600 行
调整后日线，并同时生成 symbols 与交易日历。样例数据只用于正确性、API 和
部署演示，不用于展示投资收益。

Docker 启动：

```powershell
python tools\generate_sample_data.py --root data\sample_lake
docker compose up --build
```

Compose 默认把可复现的 `data/sample_lake` 以只读方式挂载到容器的
`/data/lake`。如需查询本地完整数据湖：

```powershell
$env:QM_DATA_ROOT_HOST = "./data/lake"
docker compose up --build
```

镜像和 Compose 都定义了 `/health` 健康检查。

### 已验证的工程基线（2026-07-17）

- pytest（加载 C++ 扩展）：`63 passed`；
- CTest：`1/1 passed`，且原生测试使用不会被 Release/NDEBUG 移除的显式检查；
- 整体语句覆盖率：`93%`；CI 使用 `--cov-fail-under=90` 阻止覆盖率回退；
  新增的 execution、sample data、DuckDB、
  data quality、backtest service 和 API 模块覆盖率为 `88%–98%`；
- 研究模块中 preprocess 为 `100%`，neutralize/universe/custom factors
  为 `98%`，evaluate 为 `96%`，exposure/liquidity 为 `92%/90%`；
- Ruff：核心包、测试和 benchmark 脚本全部通过；
- 数据质量边界：缺失键、缺失 OHLC、非法 OHLC、重复键和乱序输入；
- 查询一致性：Pandas 与 DuckDB 通过 `assert_frame_equal` 严格比较；
- API：健康检查、字段白名单、SQL limit、回测任务、结果查询、request ID
  correlation、结构化终态日志和 metrics；
- 公开样例端到端回测：HTTP 202、任务完成、102 个回测日、总成本 `0.027125`；
- wheel：成功构建 `quant_miner-0.1.0-py3-none-any.whl`（48,103 bytes）；
- CI：安装 `.[api,dev,ingest]`，运行 Ruff、pytest、90% coverage gate、
  样例/API smoke、CMake build、CTest 和 Python/C++ parity。

Dockerfile 与 Compose 配置解析已通过。2026-07-17 使用 Docker Desktop
29.5.2 成功构建 `quant-miner:local`；以只读方式挂载公开样例湖后，容器
healthcheck 为 `healthy`，`/health` 返回 `ok`，`/metrics` 返回 HTTP 200，
`/v1/bars` 真实查询返回 5 行。

### 本地数据湖规模（2026-07-17）

可复现 inventory 保存在
[`benchmarks/results/data_lake_inventory.json`](benchmarks/results/data_lake_inventory.json)。
统计范围是 `raw/bronze/silver/gold/metadata` 下的全部普通文件：

| Layer | Files | Bytes | Decimal GB |
| --- | ---: | ---: | ---: |
| raw | 19,236 | 3,157,778,320 | 3.1578 |
| bronze | 955 | 1,806,743,698 | 1.8067 |
| silver | 319 | 1,087,103,281 | 1.0871 |
| gold | 5,071 | 1,010,918,352 | 1.0109 |
| metadata | 5 | 920,236 | 0.0009 |
| **total** | **25,586** | **7,063,463,887** | **7.0635** |

重新生成：

```powershell
python tools\data_lake_inventory.py --root data\lake
```

### 端到端回测 benchmark（2026-07-17）

正式结果保存在
[`benchmarks/results/backtest.json`](benchmarks/results/backtest.json)。
benchmark 使用固定 seed 的 2,600 行公开样例，在计时前生成数据；计时范围
包含 DuckDB 读取、`momentum_5d` 构建、组合模拟、换手/5 bps 成本和报告
序列化。1 次预热、10 次测量：

| Backtest scope | Median | p95 | Input throughput |
| --- | ---: | ---: | ---: |
| 20 assets / 130 data days / 102 portfolio days | 0.317213 s | 0.326538 s | 8,196.40 rows/s |

10 次测量的完整结果 JSON 指纹完全一致。该合成样例的总成本为 `0.027125`；
收益率、Sharpe 等策略指标只用于验证计算链路，不构成研究或投资结论。

重新生成：

```powershell
python tools\benchmark_backtest.py `
  --root data\sample_lake `
  --warmups 1 `
  --repeats 10
```

### 查询 benchmark（2026-07-17）

正式结果保存在
[`benchmarks/results/query_engines.json`](benchmarks/results/query_engines.json)。

测试范围为 2024-01-01 至 2024-12-31，读取 12 个 Parquet 文件，共
84,478,095 字节（0.0787 GiB），物化 1,293,893 行、8 列。运行方式为
1 次预热、5 次测量，使用中位数：

| Reader | Median | p95 | Throughput |
| --- | ---: | ---: | ---: |
| Pandas/PyArrow | 0.355893 s | 0.369228 s | 3,635,623.63 rows/s |
| DuckDB | 0.376780 s | 0.450758 s | 3,434,084.54 rows/s |

该场景下 DuckDB/Pandas 为 `0.945×`，即 DuckDB 完整物化并没有更快。当前
引入 DuckDB 的原因是 SQL 查询、列/时间过滤和服务边界，而不是宣称全量
读取加速。后续会增加聚合查询和小结果集查询 benchmark，与全量物化结果
分开报告。

### Python/C++ execution benchmark（2026-07-17）

Python reference 与 C++20 执行内核分别位于
[`qm/execution.py`](qm/execution.py) 和 [`cpp/`](cpp/)，构建、撮合语义及
golden parity 规则见 [`docs/cpp_execution.md`](docs/cpp_execution.md)。
正式结果保存在
[`benchmarks/results/execution_kernel.json`](benchmarks/results/execution_kernel.json)。

测试使用固定 seed `42` 生成 1,000,000 个订单事件、1,000 个资产和
37,000,000 字节输入。事件包含 market/limit、buy/sell、部分成交、不成交、
费用、现金及逐资产持仓更新。Release 构建使用 g++ 16.1.0 和 C++20，
预热 10,000 个事件，然后测量 5 次：

| Kernel | Median | p95 | Throughput |
| --- | ---: | ---: | ---: |
| Python reference | 1.090921 s | 1.342346 s | 916,656.58 events/s |
| C++/pybind11 | 0.034100 s | 0.039784 s | 29,325,513.21 events/s |

C++ 中位数加速为 **31.992×**。benchmark 在计时结束后比较每个事件的
成交量、成交价、费用、现金、持仓和状态，并比较最终现金及全部资产持仓；
状态和 key 要求完全相同，数值绝对误差上限为 `1e-9`。

## 当前状态

已完成 Tushare 2000 积分权限下的核心日频数据回填：

```text
范围: 2000-01-04 到 2026-06-18
交易日: 6410

daily:       6410/6410
adj_factor:  6410/6410
daily_basic: 6410/6410
```

已生成：

- raw Tushare 原始数据
- bronze 标准化日线和 daily_basic
- silver 前复权日线
- 基础因子生成器
- 单因子评价器
- 批量因子评价和排行榜
- 市值/行业中性化
- ST、新股、停牌/无价、涨跌停、低流动性股票池过滤
- 数据质量报告
- 日频截面多空回测器和年度/月度/回撤报告

## 目录结构

```text
config/
  data_lake.yaml              # 数据湖路径和分区约定
  tushare.local.env           # 本地 Tushare token，不应提交

data/lake/
  raw/                        # Tushare 原始落地数据
  bronze/                     # 标准化后的中间层
  silver/                     # 可直接用于研究的清洗层
  gold/                       # 因子、评价、回测输出
    research_runs/            # 当前主线研究结果入口
    research_registry.csv     # 主线研究结果索引
  metadata/                   # 股票列表、交易日历、ingestion log

docs/
  data_lake.md                # 数据湖设计和 Tushare 积分方案
  research_framework.md       # 日频截面研究框架说明
  results_organization.md     # 研究结果目录规范
  current_research_status.md  # 当前主线研究状态
  tushare-md/                 # Tushare 文档导出

factors/
  example_alpha.py            # 研究员自定义因子示例
  fifty_alpha.py              # 50 个价量/基本面探索因子

qm/
  data_lake/                  # 数据湖 schema 和布局
  data_store.py               # 统一读取 Data Lake
  research/                   # 因子、评价、预处理、股票池、回测

tools/
  ingest_tushare_required.py  # Tushare 核心数据采集/回填
  check_tushare_backfill.py   # 回填覆盖检查
  build_basic_factors.py      # 生成基础日频因子
  build_custom_factors.py     # 生成研究员自定义因子
  run_factor_experiment.py    # 一键构建自定义因子并生成排行榜
  evaluate_factor.py          # 单因子评价
  batch_evaluate_factors.py   # 批量评价所有因子并生成排行榜
  data_quality_report.py      # 数据质量报告
  preprocess_factor.py        # 因子去极值和标准化
  neutralize_factor.py        # 因子市值/行业中性化
  analyze_factor_exposure.py  # 因子市值/行业暴露诊断
  analyze_factor_liquidity.py # 因子流动性分桶诊断
  backtest_factor.py          # 多空回测和组合报告
  run_factor_test_suite.py    # 一键跑测试集/验证集/回测/汇总报告
  run_fifty_factor_study.py   # 50 因子逐项探索
  run_strict_factor_research.py # Top 候选严格研究
  run_composite_strategy.py   # 合成因子策略原型
  fetch_csi300_benchmark.py   # 拉取沪深300 benchmark
  plot_factor_test_suite.py   # 为测试套件生成无依赖 SVG 图表
  research_dashboard.py       # 本地结果可视化 dashboard
```

## 数据分层

本项目使用 `raw -> bronze -> silver -> gold`：

- `raw`: 保留 Tushare 原始字段，例如 `ts_code`、`trade_date`。
- `bronze`: 字段和类型初步标准化，按月分区。
- `silver`: 研究层主输入，例如前复权日线。
- `gold`: 因子、标签、评价、回测结果。

研究代码应通过 `qm.data_store.DataStore` 读取数据，不应直接拼 Parquet 路径。

## Gold 目录说明

`data/lake/gold/` 是研究产物层。当前目录既包含正式产物目录，也包含用于快速验证的 `*_smoke`、`*_diagnostics_smoke`、`*_period_smoke` 等冒烟输出；后者和对应正式目录结构相同，只是通常由 README 中的小窗口命令生成。

日常查看研究结论时，优先打开主线索引，而不是直接在所有 gold 子目录里找文件：

```text
docs/current_research_status.md
docs/results_organization.md
data/lake/gold/research_registry.csv
data/lake/gold/research_runs/
```

`research_runs/` 只保存当前主线研究的核心配置、报告和关键 CSV；完整明细仍保留在原始 source output 目录中。

| 目录 | 作用 | 主要生成命令 |
| --- | --- | --- |
| `research_runs/` | 人优先查看的主线研究入口，每个 run 包含 `config.yaml`、`report.md` 和核心 `artifacts/`。 | 手动从正式研究输出归档；详见 `docs/results_organization.md` |
| `research_registry.csv` | 当前主线研究索引，指向 discovery、strict research、strategy prototype 等关键 run。 | 新主线 run 产生后同步更新 |
| `benchmarks/` | 保存基准指数数据，例如沪深300日线，用于纯多策略超额评价。 | `python tools\fetch_csi300_benchmark.py` |
| `factors/` | 保存基础因子、自定义因子、预处理因子、中性化因子等长表因子文件。 | `python tools\build_basic_factors.py`、`python tools\build_custom_factors.py`、`python tools\preprocess_factor.py`、`python tools\neutralize_factor.py` |
| `fifty_factor_study/` | 50 因子第一轮逐项探索的完整 source output。主线摘要已归档到 `research_runs/2026-06-29_50_factor_discovery/`。 | `python tools\run_fifty_factor_study.py --name fifty_alpha_current_data` |
| `strict_factor_research/` | Top 候选严格筛选、中性化、流动性、去冗余等完整 source output。主线摘要已归档到 `research_runs/2026-06-29_strict_factor_research/`。 | `python tools\run_strict_factor_research.py --top-n 20 --name fifty_alpha_top20_strict` |
| `strategies/` | 合成因子策略原型、多空/纯多、沪深300超额等完整 source output。主线摘要已归档到 `research_runs/2026-06-29_composite_strategy/`。 | `python tools\run_composite_strategy.py` |
| `experiments/` | 保存一次自定义因子实验的完整输出，包括 `factors.parquet`、`ranking.csv` 和每个因子的评价明细。 | `python tools\run_factor_experiment.py --out-dir data\lake\gold\experiments` |
| `experiments_smoke/` | 自定义因子实验的冒烟输出，用于快速检查实验链路是否正常。 | `python tools\run_factor_experiment.py --out-dir data\lake\gold\experiments_smoke` |
| `evaluation_smoke/` | 单因子评价冒烟输出，包含 IC、分组收益、多空收益、分段稳定性和摘要。 | `python tools\evaluate_factor.py --out-dir data\lake\gold\evaluation_smoke` |
| `evaluation_diagnostics_smoke/` | 单因子评价诊断字段的冒烟输出，用于检查覆盖率、IC t 值、分组单调性等指标。 | `python tools\evaluate_factor.py --out-dir data\lake\gold\evaluation_diagnostics_smoke` |
| `evaluation_period_smoke/` | 单因子年度/月度稳定性诊断的冒烟输出，重点检查 `period_summary.parquet`。 | `python tools\evaluate_factor.py --out-dir data\lake\gold\evaluation_period_smoke` |
| `evaluation_batch_smoke/` | 批量评价多个因子并生成排行榜的冒烟输出。 | `python tools\batch_evaluate_factors.py --out-dir data\lake\gold\evaluation_batch_smoke` |
| `evaluation_example_alpha_smoke/` | `factors/example_alpha.py` 示例因子的批量评价冒烟输出，包含 `ranking` 和各因子的评价明细。 | `python tools\batch_evaluate_factors.py --out-dir data\lake\gold\evaluation_example_alpha_smoke` |
| `backtests_smoke/` | 单因子多空回测冒烟输出，包含日收益、持仓、年度/月度收益、回撤和摘要。 | `python tools\backtest_factor.py --out-dir data\lake\gold\backtests_smoke` |
| `backtests_neutral_smoke/` | 中性化因子的多空回测冒烟输出，用于比较中性化前后的可交易表现。 | `python tools\backtest_factor.py --factors <neutralized_factor.parquet> --out-dir data\lake\gold\backtests_neutral_smoke` |
| `backtests_diagnostics_smoke/` | 回测交易可行性诊断的冒烟输出，重点检查换手、成本拖累、净/毛收益和 Calmar。 | `python tools\backtest_factor.py --out-dir data\lake\gold\backtests_diagnostics_smoke` |
| `data_quality_smoke/` | 数据质量报告冒烟输出，检查重复行、坏价格、覆盖率和异常收益。 | `python tools\data_quality_report.py --out-dir data\lake\gold\data_quality_smoke` |
| `factor_exposures_smoke/` | 单因子市值/行业暴露诊断冒烟输出，包含日度暴露和汇总表。 | `python tools\analyze_factor_exposure.py --out-dir data\lake\gold\factor_exposures_smoke` |
| `factor_liquidity_smoke/` | 单因子流动性分桶诊断冒烟输出，按 20 日平均成交额分桶统计 IC 和多空收益。 | `python tools\analyze_factor_liquidity.py --out-dir data\lake\gold\factor_liquidity_smoke` |
| `factor_test_suites/` | 完整因子测试套件输出，包含测试/验证评价、候选决策、相关性、冗余、暴露、流动性、回测汇总和报告。 | `python tools\run_factor_test_suite.py --out-dir data\lake\gold\factor_test_suites` |
| `factor_test_suites_smoke/` | 完整测试套件的短窗口冒烟输出，用于验证整条研究链路。 | `python tools\run_factor_test_suite.py --out-dir data\lake\gold\factor_test_suites_smoke` |
| `labels/` | 预留标签目录，目前只有占位文件；当前评价器会按 `horizon` 动态计算 forward return，尚未固定落盘标签。 | 预留；后续可由独立标签生成脚本写入 |
| `universe/` | 预留股票池目录，目前只有占位文件；当前股票池由 `qm.research.universe.build_daily_universe()` 在回测时动态生成。 | 预留；当前由 `python tools\backtest_factor.py --use-universe` 或 `python tools\run_factor_test_suite.py` 运行时使用 |

## 常用命令

检查 Tushare 回填覆盖：

```powershell
python tools\check_tushare_backfill.py --start-date 20000101
```

生成基础因子：

```powershell
python tools\build_basic_factors.py `
  --start 2024-01-02 `
  --end 2024-03-29 `
  --out data\lake\gold\factors\basic_daily_smoke.parquet
```

运行一个自定义因子实验：

```powershell
python tools\run_factor_experiment.py `
  --module factors\example_alpha.py `
  --start 2024-01-02 `
  --end 2024-03-29 `
  --horizon 5 `
  --name example_alpha
```

这个命令会同时生成：

```text
data/lake/gold/experiments/example_alpha/horizon=5/
  factors.parquet
  ranking.csv
  ranking.parquet
  factor=<factor_name>/
    ic.parquet
    quantile_returns.parquet
    long_short.parquet
    period_summary.parquet
    summary.parquet
```

单独生成自定义因子：

```powershell
python tools\build_custom_factors.py `
  --module factors\example_alpha.py `
  --start 2024-01-02 `
  --end 2024-03-29 `
  --out data\lake\gold\factors\example_alpha.parquet
```

评价单个因子：

```powershell
python tools\evaluate_factor.py `
  --factors data\lake\gold\factors\basic_daily_smoke.parquet `
  --factor ret_20d `
  --start 2024-01-02 `
  --end 2024-03-29 `
  --horizon 5 `
  --out-dir data\lake\gold\evaluation_smoke
```

批量评价所有基础因子并生成排行榜：

```powershell
python tools\batch_evaluate_factors.py `
  --factors data\lake\gold\factors\basic_daily_smoke.parquet `
  --start 2024-01-02 `
  --end 2024-03-29 `
  --horizon 5 `
  --out-dir data\lake\gold\evaluation_batch_smoke
```

输出位置：

```text
data/lake/gold/evaluation_batch_smoke/horizon=5/
  ranking.csv
  ranking.parquet
  factor=<factor_name>/
    ic.parquet
    quantile_returns.parquet
    long_short.parquet
    period_summary.parquet
    coverage.parquet
    factor_stats.parquet
    autocorrelation.parquet
    ic_decay.parquet
    summary.parquet
```

`summary.parquet` 和 `ranking.csv` 会包含面向研究筛选的诊断指标：

- `rank_ic_mean` / `rank_ic_abs_mean` / `rank_ic_ir` / `rank_ic_t`: Rank IC 的方向、强度、稳定性和显著性。
- `pearson_ic_mean` / `pearson_ic_abs_mean` / `pearson_ic_ir` / `pearson_ic_t`: Pearson IC，用来补充观察线性预测关系。
- `rank_ic_positive_rate`: 日度 Rank IC 为正的比例，用来观察信号胜率。
- `long_short_mean` / `long_short_t` / `long_short_win_rate`: 分组多空收益的均值、t 值和胜率。
- `recommended_direction` / `directional_long_short_mean`: 根据信号方向给出 `long_high` 或 `long_low`，并把多空收益调整到推荐方向后观察。
- `quantile_monotonicity`: 分组收益随分位数递增的平均 Spearman 相关，越接近 1 越单调。
- `label_coverage` / `avg_assets_per_date`: 标签覆盖率和平均截面股票数，用来排查样本不足或数据对齐问题。
- `factor_non_null_rate_mean` / `factor_unique_rate_mean` / `factor_outlier_mad_rate_mean`: 因子截面覆盖、离散度和极端值诊断。
- `factor_rank_autocorr_mean` / `factor_top_turnover_mean` / `factor_bottom_turnover_mean`: 因子日间稳定性和头尾组合换手诊断。
- `ic_half_life_horizon`: 默认 1/3/5/10/20 日 IC 衰减里，绝对 IC 均值首次降到首个 horizon 一半以下的 horizon。

`coverage.parquet` 按日输出信号行数、非空信号数、可计算标签数和标签覆盖率。

`factor_stats.parquet` 按日输出因子截面的均值、标准差、分位数、偏度、峰度、零值率和 MAD 异常值率，用来检查因子是否被缺失值、常数值或极端值污染。

`autocorrelation.parquet` 按日输出相邻交易日截面 rank 自相关、头部/尾部留存率和头部/尾部换手，用来判断信号是否过快衰减、是否可能被交易成本吃掉。

`ic_decay.parquet` 默认评估 1、3、5、10、20 个交易日 forward return 的 Rank IC 和 Pearson IC，用来观察因子在哪个持有周期最有效。

`period_summary.parquet` 会按年度和月份汇总 Rank IC、Pearson IC、多空收益、t 值和胜率，用于检查信号是否只集中在少数年份或月份。

生成数据质量报告：

```powershell
python tools\data_quality_report.py `
  --start 2024-01-02 `
  --end 2024-03-29 `
  --out-dir data\lake\gold\data_quality_smoke
```

`summary.parquet` 会同时报告输入行数、按键去重后的行数、重复数、缺失键、
缺失 OHLC、非法 OHLC envelope、乱序标记、缺失 close 和缺失 amount。
真实 ingestion 在写入 bronze 前执行相同的严格契约：

- `(date, asset)` 重复时按 `ingested_at` 保留最新版本；
- 非数字价格先转换为缺失值，再由契约拒绝并记录，而不是产生未审计异常；
- `high < max(open, close, low)`、`low > min(open, close, high)` 或非正价格均拒绝；
- 失败分区不会覆盖已有 bronze/silver 文件，命令返回非零状态；
- `metadata/ingestion_log.parquet` 保存输入/输出行数、去重数、缺失数、
  非法 OHLC 数和原输入是否乱序。

无需 Token 验证报告命令：

```powershell
python tools\generate_sample_data.py --root data\sample_lake
python tools\data_quality_report.py `
  --root data\sample_lake `
  --start 2024-01-02 `
  --end 2024-07-01 `
  --out-dir data\sample_lake\gold\data_quality
```

默认公开样例的已验证结果为 2,600 行、130 个交易日、20 个资产，重复、
缺失键、缺失价格和非法 OHLC 均为 0。

预处理因子：

```powershell
python tools\preprocess_factor.py `
  --factors data\lake\gold\factors\basic_daily_smoke.parquet `
  --factor ret_20d `
  --out data\lake\gold\factors\ret_20d_processed_smoke.parquet
```

市值和行业中性化：

```powershell
python tools\neutralize_factor.py `
  --factors data\lake\gold\factors\basic_daily_smoke.parquet `
  --factor ret_20d `
  --start 2024-01-02 `
  --end 2024-03-29 `
  --out data\lake\gold\factors\ret_20d_neutral_smoke.parquet
```

默认会对因子做横截面回归，剔除 `log(total_mv)` 和行业哑变量暴露。输出因子名类似：

```text
ret_20d__neutral_size_industry
```

分析因子的市值和行业暴露：

```powershell
python tools\analyze_factor_exposure.py `
  --factors data\lake\gold\factors\basic_daily_smoke.parquet `
  --factor ret_20d `
  --start 2024-01-02 `
  --end 2024-03-29 `
  --out-dir data\lake\gold\factor_exposures_smoke
```

输出包括：

```text
daily_exposure.parquet
daily_exposure.csv
summary.parquet
summary.csv
```

分析因子在不同流动性桶里的表现：

```powershell
python tools\analyze_factor_liquidity.py `
  --factors data\lake\gold\factors\basic_daily_smoke.parquet `
  --factor ret_20d `
  --start 2024-01-02 `
  --end 2024-03-29 `
  --horizon 5 `
  --out-dir data\lake\gold\factor_liquidity_smoke
```

输出包括：

```text
bucket_returns.parquet
bucket_returns.csv
summary.parquet
summary.csv
```

运行简单日频截面多空回测：

```powershell
python tools\backtest_factor.py `
  --factors data\lake\gold\factors\basic_daily_smoke.parquet `
  --factor ret_20d `
  --start 2024-01-02 `
  --end 2024-03-29 `
  --quantile 0.2 `
  --cost-bps 5 `
  --use-universe `
  --out-dir data\lake\gold\backtests_smoke
```

回测输出：

```text
daily_returns.parquet
positions.parquet
summary.parquet
annual_returns.parquet
monthly_returns.parquet
drawdown.parquet
```

`summary.parquet` 会同时汇总交易可行性诊断：

- `total_return` / `gross_total_return`: 成本后和成本前累计收益。
- `annual_return` / `gross_annual_return`: 成本后和成本前年化收益。
- `sharpe` / `calmar` / `max_drawdown`: 风险调整表现和回撤。
- `avg_turnover` / `annualized_turnover`: 日均换手和年化换手。
- `total_cost` / `avg_daily_cost` / `cost_drag_annual`: 成本消耗及年化成本拖累。
- `daily_return_t` / `win_rate`: 日收益显著性和胜率。

启动结果可视化界面：

```powershell
python -m streamlit run tools\research_dashboard.py
```

默认打开：

```text
http://localhost:8501
```

界面支持：

- 查看完整因子测试套件，包括测试集/验证集 IC 对比、稳定性表、候选因子净值、回撤和年度收益
- 查看实验排行榜 `ranking.csv`
- 查看单因子 Rank IC 曲线和 20 日均线
- 查看分组收益和多空净值曲线
- 查看回测摘要、年度收益、月度收益、净值曲线和回撤曲线

一键运行当前默认完整测试套件：

```powershell
python tools\run_factor_test_suite.py
```

输出位置：

```text
data/lake/gold/factor_test_suites/<suite_name>/horizon=<horizon>/
  combined_metrics.csv
  candidate_decisions.csv
  factor_correlation.csv
  factor_redundancy.csv
  factor_exposure_summary.csv
  factor_liquidity_summary.csv
  backtest_summary.csv
  report.md
  test_2015_2023/
  validation_after_2023/
```

`candidate_decisions.csv` 会把测试集、验证集、回测、成本、风格暴露和流动性分桶指标汇总成研究建议：

- `decision`: `promote`、`review` 或 `reject`。
- `decision_score`: 基于验证 IC、IC IR、IC t 值、夏普、Calmar、收益、成本拖累、测试/验证方向一致性、风格暴露和低流动性依赖的综合分。
- `recommended_direction`: `long_high` 表示高因子值做多，`long_low` 表示建议反向使用。
- `reasons`: 默认研究门槛下需要注意的原因，例如方向不一致、验证 IC t 值弱、分组单调性弱、成本拖累高、市值/行业暴露大、收益集中在低流动性桶等。

`factor_correlation.csv` 使用同一日期截面 rank 后的因子值计算相关性；`factor_redundancy.csv` 列出绝对相关性不低于 0.80 的因子对，用来识别同一类信号的重复候选。

`factor_exposure_summary.csv` 汇总每个因子的市值 rank 相关和行业解释度，帮助识别因子是否主要是市值、行业或流动性代理。

`factor_liquidity_summary.csv` 按 20 日平均成交额分桶汇总 IC 和多空收益，用来检查因子是否主要依赖低流动性股票。

生成测试套件 SVG 图：

```powershell
python tools\plot_factor_test_suite.py
```

## 当前基础因子

`build_basic_daily_factors.py` 会生成：

- `ret_5d`
- `ret_20d`
- `ret_60d`
- `reversal_5d`
- `volatility_20d`
- `amount_mean_20d`
- `volume_mean_20d`
- `turnover_rate`
- `turnover_rate_f`
- `volume_ratio`
- `pe`
- `pe_ttm`
- `pb`
- `size_total_mv`
- `circ_mv`

## 自定义因子

研究员日常写因子时，优先复制 [`factors/example_alpha.py`](C:/Users/Jiele%20Lai/CodeProjects/jll/quant_miner/factors/example_alpha.py)，只改 `build_factors()` 里的公式。

最简单的写法是返回一个 `dict[str, DataFrame]`，其中每个 DataFrame 是 `date x asset` 的宽表：

```python
VERSION = "my_alpha_v1"


def build_factors(store, start: str, end: str):
    warmup = store.previous_trading_day(start, 80).strftime("%Y-%m-%d")
    close = store.close_matrix(warmup, end, adjusted=True)
    bars = store.daily_bars(warmup, end, fields=["amount"], adjusted=True)
    amount = bars.pivot(index="date", columns="asset", values="amount").sort_index()

    ret_20d = close.pct_change(20, fill_method=None)
    amount_shock = amount / amount.rolling(20, min_periods=10).mean() - 1.0

    return {
        "my_momentum_20d": ret_20d,
        "my_amount_shock_20d": amount_shock,
    }
```

也可以返回已经整理好的长表，只要包含：

```text
date, asset, factor, value
```

框架会自动补 `asof_date` 和 `version`，并统一写成 gold 层因子 schema。

## 标准研究流程

当前数据最新到 `2026-06-18`。默认采用：

```text
测试集 test:       2016-06-20 到 2024-06-18
验证集 validation: 2024-06-19 到 2026-06-18
```

先新建一个自定义因子文件，例如 `factors/my_alpha.py`：

```python
VERSION = "my_alpha_v1"


def build_factors(store, start: str, end: str):
    warmup = store.previous_trading_day(start, 80).strftime("%Y-%m-%d")

    close = store.close_matrix(warmup, end, adjusted=True)
    bars = store.daily_bars(warmup, end, fields=["amount"], adjusted=True)
    amount = bars.pivot(index="date", columns="asset", values="amount").sort_index()

    ret_20d = close.pct_change(20, fill_method=None)
    ret_5d = close.pct_change(5, fill_method=None)
    amount_shock = amount / amount.rolling(20, min_periods=10).mean() - 1.0

    return {
        "my_momentum_20d": ret_20d,
        "my_momentum_20d_ex_5d": ret_20d - ret_5d,
        "my_amount_shock_20d": amount_shock,
    }
```

跑近八年测试集 IC、分组收益和排行榜：

```powershell
python tools\run_factor_experiment.py `
  --module factors\my_alpha.py `
  --start 2016-06-20 `
  --end 2024-06-18 `
  --horizon 5 `
  --name my_alpha_test_8y
```

跑近两年验证集：

```powershell
python tools\run_factor_experiment.py `
  --module factors\my_alpha.py `
  --start 2024-06-19 `
  --end 2026-06-18 `
  --horizon 5 `
  --name my_alpha_validation_2y
```

重点看两个排行榜：

```text
data/lake/gold/experiments/my_alpha_test_8y/horizon=5/ranking.csv
data/lake/gold/experiments/my_alpha_validation_2y/horizon=5/ranking.csv
```

如果某个因子进入候选，例如 `my_momentum_20d_ex_5d`，再分别跑测试集和验证集回测：

```powershell
python tools\backtest_factor.py `
  --factors data\lake\gold\experiments\my_alpha_test_8y\horizon=5\factors.parquet `
  --factor my_momentum_20d_ex_5d `
  --start 2016-06-20 `
  --end 2024-06-18 `
  --quantile 0.2 `
  --cost-bps 5 `
  --use-universe `
  --out-dir data\lake\gold\backtests\my_alpha_test_8y

python tools\backtest_factor.py `
  --factors data\lake\gold\experiments\my_alpha_validation_2y\horizon=5\factors.parquet `
  --factor my_momentum_20d_ex_5d `
  --start 2024-06-19 `
  --end 2026-06-18 `
  --quantile 0.2 `
  --cost-bps 5 `
  --use-universe `
  --out-dir data\lake\gold\backtests\my_alpha_validation_2y
```

回测结果看：

```text
summary.parquet
annual_returns.parquet
monthly_returns.parquet
drawdown.parquet
daily_returns.parquet
positions.parquet
```

研究判断顺序：

1. 先看 `candidate_decisions.csv` 的 `decision`、`decision_score`、`recommended_direction` 和 `reasons`，快速分流 promote/review/reject。
2. 再看测试集 `rank_ic_mean`、`rank_ic_ir`、`rank_ic_t`，确认方向、稳定性和显著性。
3. 检查 `rank_ic_positive_rate`、`quantile_monotonicity` 和分组收益，避免只靠少数极端日期支撑。
4. 看 `period_summary.parquet`，确认年度和月度表现没有明显只靠单一阶段贡献。
5. 检查验证集方向是否一致，IC 是否明显衰减，`label_coverage` 是否正常。
6. 检查 `factor_exposure_summary.csv`，确认收益不是单纯来自市值或行业暴露。
7. 检查 `factor_liquidity_summary.csv`，确认有效性不是主要来自低流动性桶。
8. 检查 `factor_redundancy.csv`，高度相关的因子优先保留验证期更稳、成本更低、解释更清楚的一个。
9. 最后看多空回测的收益、回撤、换手和成本后表现。
10. 测试集漂亮但验证集塌掉的因子，不进入组合。

## 回测说明

当前回测器是轻量日频截面回测：

- 每日使用当日因子值排序。
- 做多 top quantile，做空 bottom quantile。
- 等权组合。
- 使用下一交易日 close-to-close 收益。
- 可设置简单双边换手成本 `cost_bps`。
- 可使用研究股票池过滤 ST、新股、低流动性、停牌/无价、涨跌停样本。
- 输出年度收益、月度收益、回撤曲线、换手、成本拖累、Calmar 和净/毛收益对比。

它用于因子挖掘阶段的快速筛选，不是完整交易系统。后续可以接入 Qlib、vectorbt 或其它开源库做更完整的组合回测和实验管理。

## Python 代码示例

直接在 Python 中构建基础因子、做中性化、评价和回测：

```python
from pathlib import Path

import pandas as pd

from qm.data_store import DataStore
from qm.research import (
    backtest_long_short_factor,
    build_basic_daily_factors,
    build_daily_universe,
    evaluate_factor,
    neutralize_factor,
)

store = DataStore(Path("data/lake"))
start = "2024-01-02"
end = "2024-03-29"

factors = build_basic_daily_factors(store, start, end)
factors.to_parquet("data/lake/gold/factors/basic_daily_example.parquet", index=False)

neutral = neutralize_factor(
    store,
    factors,
    factor="ret_20d",
    start=start,
    end=end,
    by_size=True,
    by_industry=True,
)

evaluation = evaluate_factor(
    store,
    neutral,
    factor="ret_20d__neutral_size_industry",
    start=start,
    end=end,
    horizon=5,
)
print(evaluation.summary)

universe = build_daily_universe(
    store,
    start,
    end,
    min_list_days=120,
    min_amount_20d=30_000,
    exclude_st=True,
    exclude_limit=True,
)

result = backtest_long_short_factor(
    store,
    neutral,
    factor="ret_20d__neutral_size_industry",
    start=start,
    end=end,
    quantile=0.2,
    universe=universe,
    cost_bps=5,
)

print(result.summary)
print(result.annual_returns)
print(result.monthly_returns)
print(result.drawdown.tail())
```

## Qlib 关系

Qlib 默认使用自己的数据格式，不直接读取当前 Parquet 数据湖。

本项目当前策略是：

1. 先保持自己的 DataStore、因子和评价逻辑可控。
2. 后续再做 Qlib adapter，把本地 Parquet 转换为 Qlib 格式。

这样不会被单一框架锁住。

## Tushare Token

本地 token 放在：

```text
config/tushare.local.env
```

该文件已被 `.gitignore` 忽略。脚本会优先读取环境变量 `TUSHARE_TOKEN`，没有环境变量时读取这个本地文件。

## 下一步

优先级建议：

1. 生成多因子组合分数。
2. 把中性化、预处理、评价和回测串成一键实验流水线。
3. 接入 vectorbt 或 Qlib adapter 做对照回测和实验管理。
4. 增加更完整的报告渲染，例如 HTML/Markdown 研究报告。
