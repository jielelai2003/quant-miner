# Quant Miner Data Lake Design

本文档定义 Quant Miner 的日度数据湖结构。当前目标是支持 A 股/股票日频多因子研究，优先保证：

- 方便追加每日增量数据
- 原始数据可追溯
- 研究层读取简单稳定
- 后续可以平滑迁移到 Delta Lake / Iceberg / 云存储

## 1. 总体分层

数据湖采用 `raw -> bronze -> silver -> gold -> metadata` 分层。

```text
data/
  lake/
    raw/       # 原始供应商数据，尽量不改字段
    bronze/    # 字段名、类型、日期格式标准化后的数据
    silver/    # 可直接用于研究和回测的清洗数据
    gold/      # 因子、标签、股票池、组合权重等研究产物
    metadata/  # 证券主数据、交易日历、复权因子、写入日志
```

### raw

`raw` 保存供应商原始数据，原则上只做最小处理，例如保存为 Parquet 或 CSV，不修改字段语义。

典型路径：

```text
data/lake/raw/vendor=akshare/dataset=stock_daily/market=cn/year=2026/part-000.parquet
```

用途：

- 保留审计线索
- 供应商数据出错时可回溯
- 未来重建清洗逻辑时可从 raw 重新生成

### bronze

`bronze` 保存统一字段名、统一类型、统一交易日期后的数据，但不做复杂金融处理。

典型路径：

```text
data/lake/bronze/asset_class=equity/market=cn/dataset=daily_bar/year=2026/month=06/part-000.parquet
```

用途：

- 把不同 vendor 的数据转换成统一 schema
- 作为 silver 清洗层的输入

### silver

`silver` 保存可直接用于研究、因子计算和回测的数据。

典型路径：

```text
data/lake/silver/asset_class=equity/market=cn/dataset=daily_bar_adjusted/adj=forward/year=2026/month=06/part-000.parquet
```

用途：

- 复权行情
- 停牌标记
- 去重后的日线
- 交易日对齐后的宽/长表数据

### gold

`gold` 保存研究产物，不保存供应商原始字段。

典型路径：

```text
data/lake/gold/factors/asset_class=equity/market=cn/freq=1d/factor=momentum_20d/year=2026/month=06/part-000.parquet
data/lake/gold/labels/asset_class=equity/market=cn/freq=1d/label=return_5d/year=2026/month=06/part-000.parquet
data/lake/gold/universe/market=cn/universe=all_a/year=2026/part-000.parquet
data/lake/gold/research_runs/<run_id>/config.yaml
data/lake/gold/research_registry.csv
```

用途：

- 因子值
- 未来收益标签
- 股票池
- 模型打分
- 目标权重
- 回测输入快照
- 主线研究报告和结果索引

`research_runs/` 是给人优先查看的研究结果入口；完整工具输出仍保留在各自 source output 目录。详细规则见 `docs/results_organization.md`。

### metadata

`metadata` 保存全局元数据。

```text
data/lake/metadata/symbols.parquet
data/lake/metadata/trading_calendar.parquet
data/lake/metadata/adjustment_factors.parquet
data/lake/metadata/ingestion_log.parquet
```

用途：

- 证券主数据
- 交易日历
- 复权因子
- 数据写入日志

## 2. 分区原则

当前只做日度数据，推荐按日期分区，不按股票代码分区。

原因是多因子研究中最常见的查询是：

- 某个交易日的全市场横截面
- 某段时间的全市场历史数据
- 某个股票池在一段时间内的因子矩阵

因此行情数据推荐路径：

```text
year=YYYY/month=MM/
```

不推荐第一版使用：

```text
asset=000001.SZ/
```

如果未来单票长历史查询非常频繁，可以额外生成一份按 asset 优化的派生视图，但不要替代主数据布局。

## 3. 标准 Schema

### 3.1 日度行情 daily_bar

主键逻辑：

```text
date + asset
```

Parquet 本身不强制主键，写入流程必须在应用层去重。

字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| date | date | 交易日 |
| asset | string | 标准证券代码，例如 `000001.SZ` |
| open | float64 | 开盘价 |
| high | float64 | 最高价 |
| low | float64 | 最低价 |
| close | float64 | 收盘价 |
| volume | float64 | 成交量 |
| amount | float64 | 成交额 |
| vwap | float64 | 成交均价，可为空 |
| pre_close | float64 | 前收盘价 |
| adj_factor | float64 | 复权因子 |
| is_suspended | bool | 是否停牌 |
| source | string | 数据来源 |
| ingested_at | timestamp | 写入时间 |

### 3.2 因子 factor

主键逻辑：

```text
date + asset + factor
```

如果采用一因子一目录，文件内可以不保存 `factor` 字段，但推荐保留，方便合并调试。

字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| date | date | 因子所属交易日 |
| asset | string | 标准证券代码 |
| factor | string | 因子名 |
| value | float64 | 因子值 |
| asof_date | date | 数据可见日期，防止未来函数 |
| version | string | 因子版本 |
| created_at | timestamp | 生成时间 |

### 3.3 标签 label

主键逻辑：

```text
date + asset + label
```

字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| date | date | 特征观察日 |
| asset | string | 标准证券代码 |
| label | string | 标签名，例如 `return_5d` |
| value | float64 | 标签值 |
| horizon | int32 | 预测窗口，单位为交易日 |
| created_at | timestamp | 生成时间 |

### 3.4 股票池 universe

字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| date | date | 交易日 |
| asset | string | 标准证券代码 |
| universe | string | 股票池名称 |
| in_universe | bool | 是否属于该股票池 |
| reason | string | 纳入/剔除原因，可为空 |
| created_at | timestamp | 生成时间 |

### 3.5 证券主数据 symbols

字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| asset | string | 标准证券代码 |
| exchange | string | 交易所 |
| name | string | 证券名称 |
| asset_class | string | 资产类型 |
| list_date | date | 上市日期 |
| delist_date | date | 退市日期，可为空 |
| status | string | 状态 |
| updated_at | timestamp | 更新时间 |

### 3.6 交易日历 trading_calendar

字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| date | date | 自然日 |
| market | string | 市场，例如 `cn` |
| is_trading_day | bool | 是否交易日 |
| previous_trading_day | date | 上一个交易日 |
| next_trading_day | date | 下一个交易日 |

### 3.7 写入日志 ingestion_log

字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| run_id | string | 本次写入任务 ID |
| vendor | string | 数据供应商 |
| dataset | string | 数据集名称 |
| market | string | 市场 |
| start_date | date | 数据开始日期 |
| end_date | date | 数据结束日期 |
| layer | string | 写入层级 |
| path | string | 写入路径 |
| input_row_count | int64 | 进入本层转换前的行数 |
| row_count | int64 | 写入行数 |
| status | string | `success` / `failed` |
| checksum | string | 数据校验值，可为空 |
| message | string | 错误或备注信息 |
| duplicate_rows_removed | int64 | 按唯一键删除的重复行数 |
| missing_key_rows | int64 | 缺失 `date` 或 `asset` 的行数 |
| missing_price_rows | int64 | 任一 OHLC 缺失的行数 |
| invalid_ohlc_rows | int64 | 非正价格或 OHLC envelope 不合法的行数 |
| was_out_of_order | bool | 供应商原始响应是否未按 `date, asset` 排序 |
| created_at | timestamp | 写入时间 |

## 4. 追加与去重策略

普通 Parquet 不支持原生 upsert。第一版建议使用“月分区重写”策略。

每日追加流程：

```text
1. 下载新数据
2. 写入 raw 新分区
3. 标准化生成 bronze
4. 读取目标 silver 月分区已有数据
5. 合并新数据
6. 按 date + asset 去重，保留 ingested_at 最新记录
7. 重写目标 year/month 分区
8. 更新 metadata/ingestion_log.parquet
```

对于日频股票数据，重写一个月分区通常足够快，工程复杂度远低于一开始接入湖仓表格式。

去重规则：

```text
sort by date, asset, ingested_at
drop duplicated(date, asset), keep last
```

如果同一数据源对历史数据发生修正，重新跑受影响月份即可。

### 4.1 bronze 日线质量门

`tools/ingest_tushare_required.py` 在写入 bronze 月分区前调用
`qm.data_quality.normalize_daily_bars()`。这不是只用于报告的旁路检查，而是
真实写入路径的强制门：

1. 日期解析并归一化，asset 去除首尾空格；
2. 数字字段使用容错转换，无法转换的价格进入“缺失价格”审计；
3. 记录供应商响应是否乱序；
4. 按 `date, asset, ingested_at` 排序，同键保留最新抓取版本；
5. 检查 OHLC 均为正数，并满足：
   `high >= max(open, close, low)` 与
   `low <= min(open, close, high)`；
6. 输出稳定按 `date, asset` 排序。

缺失键、缺失 OHLC 或非法 OHLC 会使 bronze 结果标记为 `failed`，不写入
目标 bronze，也不会继续生成对应 silver 分区。raw 文件仍保留以便排查和
重跑；质量计数与错误信息写入 `metadata/ingestion_log.parquet`。snapshot
和 backfill monthly build 都会返回非零退出码，避免调度系统把质量失败误报
为成功。

公开样例数据可复现验证同一报告：

```powershell
python tools\generate_sample_data.py --root data\sample_lake
python tools\data_quality_report.py `
  --root data\sample_lake `
  --start 2024-01-02 `
  --end 2024-07-01 `
  --out-dir data\sample_lake\gold\data_quality
```

2026-07-17 的默认样例结果为 2,600 行、130 个交易日、20 个资产；重复、
缺失键、缺失 OHLC、非法 OHLC 均为 0。

## 5. 读取约定

研究层不要直接拼路径读取 Parquet，应该通过 DataStore API。

目标接口示例：

```python
bars = store.get_daily_bars(
    assets=["000001.SZ", "600000.SH"],
    start="2025-01-01",
    end="2025-12-31",
    fields=["open", "close", "volume"],
    adjusted=True,
)

factor = store.get_factor(
    name="momentum_20d",
    start="2025-01-01",
    end="2025-12-31",
)

calendar = store.get_trading_calendar(market="cn")
```

这样后续即使底层从本地 Parquet 换成 S3、DuckDB、Delta Lake，也不影响研究代码。

## 6. 命名规范

### asset

推荐使用：

```text
000001.SZ
600000.SH
```

不要混用：

```text
SZ000001
000001
000001.XSHE
```

### market

推荐：

```text
cn
us
hk
```

### asset_class

推荐：

```text
equity
fund
index
future
option
crypto
```

### adj

推荐：

```text
none
forward
backward
```

### freq

推荐：

```text
1d
1m
5m
1h
```

当前项目第一阶段只使用 `1d`。

## 7. 防未来函数约定

所有 derived 数据必须区分：

- `date`: 数据所属的交易日
- `asof_date`: 这条数据在什么时候可见

例如，2026-06-19 收盘后才能计算完整的 2026-06-19 日线因子，则可以约定：

```text
date = 2026-06-19
asof_date = 2026-06-20
```

如果你的策略是在收盘后调仓，则也可以定义为：

```text
date = 2026-06-19
asof_date = 2026-06-19
```

关键是全项目保持同一套可见性规则，并在回测中严格使用 `asof_date <= decision_date` 的数据。

## 8. 第一阶段最小可用版本

建议先实现以下内容：

```text
data/lake/raw/
data/lake/bronze/
data/lake/silver/
data/lake/gold/factors/
data/lake/gold/labels/
data/lake/gold/universe/
data/lake/metadata/
```

以及以下 metadata 表：

```text
symbols.parquet
trading_calendar.parquet
adjustment_factors.parquet
ingestion_log.parquet
```

第一阶段可以暂时不引入 Delta Lake / Iceberg。等出现以下需求后再升级：

- 多人并发写入
- 需要 ACID 事务
- 需要历史版本回滚
- 月分区重写变慢
- 数据规模明显超过本地单机舒适区

## 9. 推荐工具

第一阶段推荐：

- `pyarrow`: Parquet schema 和读写
- `polars`: 快速清洗、去重、因子计算
- `duckdb`: 跨分区 SQL 查询和交互式研究
- `pandas`: 兼容回测库和 notebook

不要让策略层依赖具体文件路径；路径和 schema 应该收敛到 `qm.data_lake` 模块中。

## 10. Tushare 2000 积分落地方案

当前 Tushare 账号只有 2000 积分，因此数据湖第一阶段应定位为：

```text
低成本 A 股日频研究数据湖
```

目标不是一次性采集 Tushare 的全部数据，而是先把最有研究价值、权限可用、增量稳定的日频核心数据打通。分钟、实时、新闻公告、专业因子、特色题材等高阶数据暂时只保留接口设计，不作为第一阶段依赖。

### 10.1 必建数据集

以下数据集是 2000 积分下最值得优先入湖的骨架。

| Tushare 接口 | 建议数据集名 | 用途 | 权限/限制要点 |
| --- | --- | --- | --- |
| `stock_basic` | `symbols` | 股票主数据、上市状态、行业、地域 | 2000 积分起，每次最多 6000 行，建议拉一次后本地保存 |
| `trade_cal` | `trading_calendar` | 交易日历、增量任务调度 | 2000 积分可调 |
| `daily` | `daily_bar` | A 股未复权日线行情 | 基础积分每分钟 500 次，每次 6000 条 |
| `adj_factor` | `adjustment_factors` | 前复权/后复权价格计算 | 2000 积分起，可按股票或交易日拉取 |
| `daily_basic` | `daily_basic` | PE/PB/换手率/市值/股本等截面指标 | 2000 积分起，单次最大 6000 条，5000 积分无总量限制 |

这些数据已经足够支持多数日频量化研究，例如动量、反转、估值、规模、换手、流动性、市值中性、简单质量因子和全市场横截面回测。

### 10.2 第二优先级数据集

这些数据 2000 积分可以部分使用，但不适合作为第一天就铺满全市场的主线。

| Tushare 接口 | 建议数据集名 | 建议策略 |
| --- | --- | --- |
| `income` | `income_statement` | 2000 积分可按单只股票取历史；先覆盖沪深 300/中证 500/自选池，再夜间慢慢回填全市场 |
| `balancesheet` | `balance_sheet` | 与 `income` 一样按单票回填 |
| `cashflow` | `cashflow_statement` | 与 `income` 一样按单票回填 |
| `fina_indicator` | `financial_indicator` | 每次最多 100 条，适合慢速回填；全市场季度 VIP 接口需要 5000 积分 |
| `index_daily` | `index_daily_bar` | 先采集沪深 300、中证 500、中证 1000、上证综指、深证成指、创业板指、科创 50 |
| `index_weight` | `index_weight` | 月度成分和权重，适合构建指数股票池和基准组合 |
| 宏观低频接口 | `macro_*` | GDP、CPI、PPI、M2、Shibor、LPR 等数据量小，可逐步加入 |

财务数据要特别注意 `asof_date`。财报字段的 `end_date` 是报告期，不代表数据当时已经可见；研究层必须使用公告日或实际公告日作为可见日期，避免未来函数。

### 10.3 暂缓数据集

以下数据不建议在 2000 积分阶段投入工程主线。

| 数据类型 | 暂缓原因 |
| --- | --- |
| A 股历史分钟、实时分钟、实时日线 | 多数需要单独权限或更高权限，数据量也会显著增加存储和调度复杂度 |
| 申万行业日线 `sw_daily` | 文档标注 5000 积分可调；2000 积分阶段可先使用 `index_classify` 行业分类，不依赖行业行情 |
| 新闻、公告、研报、政策库、互动问答 | 多数为单独权限，跟积分无关，不适合作为当前数据湖基础 |
| 专业版技术因子、特色题材、打板专题 | 权限和稳定性成本更高，先由本地因子计算替代 |

### 10.4 分层映射

Tushare 数据进入现有 `raw -> bronze -> silver -> gold -> metadata` 分层时，推荐映射如下。

```text
data/lake/raw/vendor=tushare/dataset=daily/
data/lake/raw/vendor=tushare/dataset=adj_factor/
data/lake/raw/vendor=tushare/dataset=daily_basic/
data/lake/raw/vendor=tushare/dataset=income/

data/lake/bronze/asset_class=equity/market=cn/dataset=daily_bar/
data/lake/bronze/asset_class=equity/market=cn/dataset=daily_basic/
data/lake/bronze/asset_class=equity/market=cn/dataset=income_statement/

data/lake/silver/asset_class=equity/market=cn/dataset=daily_bar_adjusted/adj=forward/
data/lake/silver/asset_class=equity/market=cn/dataset=daily_panel/

data/lake/metadata/symbols.parquet
data/lake/metadata/trading_calendar.parquet
data/lake/metadata/adjustment_factors.parquet
data/lake/metadata/ingestion_log.parquet
```

`raw` 层尽量保留 Tushare 原字段，例如 `ts_code`、`trade_date`、`pct_chg`。从 `bronze` 开始再映射到项目标准字段，例如 `asset`、`date`、`volume`、`amount`。

### 10.5 初始回填顺序

推荐按下面顺序做首轮回填：

```text
1. 拉取 stock_basic，生成 metadata/symbols.parquet
2. 拉取 trade_cal，生成 metadata/trading_calendar.parquet
3. 对每只股票按 ts_code 拉取 daily 全历史
4. 按交易日或股票拉取 adj_factor
5. 按交易日拉取 daily_basic
6. 拉取核心指数 index_daily
7. 拉取核心指数 index_weight
8. 对核心股票池慢速回填 income / balancesheet / cashflow / fina_indicator
```

如果 `daily_basic` 在 2000 积分账号下遇到总量限制，可以先从最近 5 到 10 年开始，或者只覆盖实际回测窗口。日线行情 `daily` 是最高优先级，不应被财务和特色数据阻塞。

### 10.6 每日增量任务

建议每日增量按交易日历驱动。

```text
09:30 前后:
  - 更新 adj_factor

15:30-17:30:
  - 更新 daily
  - 更新 daily_basic

晚上:
  - 更新 index_daily
  - 更新指数权重或成分变动
  - 慢速回填财报和宏观数据
  - 写入 ingestion_log
```

每次请求必须记录：

```text
api_name
params
start_date
end_date
row_count
status
message
fetched_at
raw_path
```

这样可以支持断点续传、失败重试和后续审计。

### 10.7 第一阶段完成标准

第一阶段不追求数据多，而追求可持续运行。完成标准如下：

- 可以一键回填 A 股日线、复权因子、每日指标。
- 可以每日自动增量更新最近一个交易日数据。
- `silver` 层能产出复权后的日线长表。
- `gold` 层能基于 `silver` 生成至少一个动量因子、一个估值因子、一个未来收益标签。
- 所有任务写入 `ingestion_log`，失败后可以重跑。
- 研究代码只通过 DataStore API 读取数据，不直接依赖 Tushare 或具体文件路径。

### 10.8 5000 积分升级方案

如果 Tushare 积分提升到 5000，数据湖的定位可以从“日频行情湖”升级为：

```text
A 股日频行情 + 全市场财报 + 增强型截面/事件数据湖
```

5000 积分最重要的变化不是多几个零散接口，而是多个财务类接口可以使用 VIP 版本按报告期拉取全市场数据，避免 2000 积分阶段只能按单只股票慢速回填的问题。这会显著降低基本面数据入湖的复杂度，也更适合做全市场多因子研究。

#### 10.8.1 第一优先级：全市场财报 VIP

以下接口是 5000 积分阶段最值得优先加入的数据集。

| Tushare 接口 | 建议数据集名 | 用途 | 入湖建议 |
| --- | --- | --- | --- |
| `income_vip` | `income_statement` | 利润表，全市场按报告期拉取 | 替代按单票回填的 `income` 主流程 |
| `balancesheet_vip` | `balance_sheet` | 资产负债表，全市场按报告期拉取 | 用于杠杆、资产结构、资本开支相关因子 |
| `cashflow_vip` | `cashflow_statement` | 现金流量表，全市场按报告期拉取 | 用于经营现金流质量、自由现金流、现金含量因子 |
| `fina_indicator_vip` | `financial_indicator` | 财务指标，全市场按报告期拉取 | 用于 ROE、毛利率、净利率、成长、周转等基础因子 |
| `forecast_vip` | `earnings_forecast` | 业绩预告，全市场按报告期拉取 | 用于业绩预告事件和盈利修正因子 |
| `express_vip` | `earnings_express` | 业绩快报，全市场按报告期拉取 | 用于正式财报前的基本面更新 |
| `fina_mainbz_vip` | `main_business` | 主营业务构成，全市场按报告期拉取 | 用于收入结构、业务集中度、行业暴露分析 |

这些数据应进入 `raw` 和 `bronze`，再在 `silver` 层统一成按 `asset + period + report_type + ann_date` 去重后的财务事实表。

推荐路径：

```text
data/lake/raw/vendor=tushare/dataset=income_vip/market=cn/year=YYYY/
data/lake/raw/vendor=tushare/dataset=balancesheet_vip/market=cn/year=YYYY/
data/lake/raw/vendor=tushare/dataset=cashflow_vip/market=cn/year=YYYY/
data/lake/raw/vendor=tushare/dataset=fina_indicator_vip/market=cn/year=YYYY/

data/lake/bronze/asset_class=equity/market=cn/dataset=income_statement/year=YYYY/
data/lake/bronze/asset_class=equity/market=cn/dataset=balance_sheet/year=YYYY/
data/lake/bronze/asset_class=equity/market=cn/dataset=cashflow_statement/year=YYYY/
data/lake/bronze/asset_class=equity/market=cn/dataset=financial_indicator/year=YYYY/

data/lake/silver/asset_class=equity/market=cn/dataset=financial_statement/year=YYYY/
data/lake/silver/asset_class=equity/market=cn/dataset=financial_indicator/year=YYYY/
```

财务数据必须保留以下日期字段：

| 字段 | 说明 |
| --- | --- |
| `period` / `end_date` | 报告期，不代表可见日期 |
| `ann_date` | 公告日期，优先作为 `asof_date` |
| `f_ann_date` | 实际公告日期，如果存在，应优先于 `ann_date` |
| `asof_date` | 研究层可见日期，用于防未来函数 |

研究和回测只能使用 `asof_date <= decision_date` 的财务数据。

#### 10.8.2 第二优先级：技术面和事件增强

完成财报 VIP 后，再考虑加入以下增强数据。

| Tushare 接口 | 建议数据集名 | 用途 | 备注 |
| --- | --- | --- | --- |
| `stk_factor` | `vendor_technical_factor` | Tushare 预计算技术面因子 | 5000 积分每分钟可请求 100 次 |
| `stk_factor_pro` | `vendor_technical_factor_pro` | 专业版技术面因子 | 5000 积分每分钟可请求 30 次 |
| `stk_surv` | `institution_survey` | 机构调研数据 | 可做机构关注度、调研热度事件因子 |
| `moneyflow_dc` | `moneyflow_dc` | 东方财富资金流向 | 5000 积分可用，适合短中期资金行为因子 |
| `hm_list` | `hot_money_list` | 市场游资名录 | 5000 积分可调取，主要服务短线研究 |
| `kpl_list` | `kpl_rank` | 榜单数据 | 5000 积分每日总量有限，更偏题材和短线 |

技术面因子建议作为供应商因子单独入湖，不要覆盖本地计算因子：

```text
data/lake/bronze/asset_class=equity/market=cn/dataset=vendor_technical_factor/
data/lake/gold/factors/asset_class=equity/market=cn/freq=1d/factor=tushare_<factor_name>/
```

本地计算的动量、波动率、换手、量价背离等基础因子仍应保留，因为它们更容易审计和复现。

#### 10.8.3 第三优先级：交易结构和跨资产

如果研究方向从纯 A 股股票扩展到交易结构、转债、期货、期权，可以逐步加入：

| 数据类型 | 接口示例 | 建议 |
| --- | --- | --- |
| 融资融券增强 | `margin`, `margin_detail`, `margin_secs` | 2000 已可用，5000 后频次/总量更宽松 |
| AH 比价 | `ah_basic` | 5000 积分起，适合 AH 溢价研究 |
| 期货/期权 | `fut_daily`, `fut_settle`, `fut_holding`, `opt_basic` | 只有明确跨资产研究需求时再加 |
| 可转债增强 | `cb_call`, `cb_rate`, `cb_holder`, `cb_daily` | 做转债策略时有用，股票多因子阶段非必须 |
| PMI | `cn_pmi` | 5000 积分可用，适合宏观状态变量 |

这些数据不应阻塞 A 股股票主线。建议在数据湖结构上预留 `asset_class=future`、`asset_class=option`、`asset_class=convertible_bond`，但采集优先级低于全市场财报。

#### 10.8.4 5000 积分后的实施顺序

升级到 5000 积分后，推荐按下面顺序施工：

```text
1. 新增财报 VIP 采集任务
   - income_vip
   - balancesheet_vip
   - cashflow_vip
   - fina_indicator_vip

2. 新增财报事件任务
   - forecast_vip
   - express_vip
   - fina_mainbz_vip

3. 生成 silver 财务宽表/长表
   - 统一 asset
   - 统一 period
   - 统一 ann_date / f_ann_date / asof_date
   - 去重保留最新 report_type / update_flag

4. 生成 gold 基本面因子
   - roe_ttm
   - revenue_growth_yoy
   - netprofit_growth_yoy
   - gross_margin
   - operating_cashflow_quality
   - debt_to_assets
   - asset_turnover

5. 再接入技术面和机构调研增强数据
   - stk_factor
   - stk_factor_pro
   - stk_surv
   - moneyflow_dc
```

完成 5000 积分升级后，数据湖应能稳定支持：

- 全市场日频行情回测。
- 全市场估值、质量、成长、盈利能力因子。
- 基于公告日可见性的基本面回测。
- 财报预告/快报事件研究。
- 技术面供应商因子和本地因子的对照验证。

#### 10.8.5 是否值得升到 5000

对于当前项目，5000 积分非常值得。原因是它解决的是数据湖主线问题：

- 财报从“按单票慢慢补”变成“按报告期全市场拉”。
- 基本面因子可以系统化生产。
- 日频多因子研究的核心数据闭环更完整。
- 数据采集任务更少、更稳定、更容易重跑。

相比之下，15000 积分更多是提升筹码、题材、热榜、短线数据的总量和频率。如果当前目标仍是 A 股日频多因子，应该先把 5000 积分对应的财报和基本面数据湖打扎实。
