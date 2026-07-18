# Daily Cross-Sectional Research Framework

> The scripts referenced below are preserved research experiments. Their
> historical `tools/...` paths now live under `experiments/legacy_tools/...`.
> They are not part of the maintained `qm` CLI or CI surface.

本文档描述当前阶段的研究闭环。目标是基于已经入湖的 A 股日频数据，做日度截面因子挖掘、评价和后续回测。

## 1. 当前边界

当前阶段不继续扩展数据源，先处理已获取的数据：

- `daily`
- `adj_factor`
- `daily_basic`
- `stock_basic`
- `trade_cal`

研究频率限定为日频，研究形态限定为截面因子。暂不做分钟、盘口、新闻、公告、复杂订单撮合。

## 2. Raw 是否需要整理成 Silver

需要。

`raw` 是供应商原始事实，保留 Tushare 字段，例如 `ts_code`、`trade_date`、`vol`、`amount`。它用于追溯和重建，不建议研究代码直接读。

`silver` 是研究层稳定输入，应满足：

- 字段标准化：`date`、`asset`、`open`、`high`、`low`、`close`
- 日期类型统一
- 股票代码统一
- 复权价格已准备好
- 按月分区，便于时间范围读取

当前已有：

```text
data/lake/silver/asset_class=equity/market=cn/dataset=daily_bar_adjusted/adj=forward/
```

`daily_basic` 当前仍在 bronze 层，读取时由 `DataStore.daily_basic()` 标准化为 `date + asset`。

## 3. Qlib 的位置

Qlib 默认使用自己的数据目录和 bin 格式，不是直接读取当前 Parquet data lake。后续可以做两种集成：

1. 把本地 Parquet 转换成 Qlib 格式，用 Qlib 的模型、回测和报告。
2. 保持本项目 DataStore 为主，只把因子/标签/预测结果导出给 Qlib 或其它库做对照。

当前建议先采用第二种：先把自己的日频截面研究闭环做稳，再接 Qlib adapter。这样不会被 Qlib 的数据格式锁住。

## 4. 代码结构

```text
qm/data_store.py
  统一读取 metadata、silver daily_bar、bronze daily_basic。

qm/research/factors.py
  构建基础日频截面因子。

qm/research/custom_factors.py
  加载研究员自定义因子脚本，并统一转换为 gold 层因子 schema。

qm/research/evaluate.py
  计算 Rank IC、分组收益、多空收益和摘要指标。

qm/research/neutralize.py
  横截面因子中性化，当前支持市值和行业中性。

qm/research/quality.py
  日频研究输入的数据质量检查。

qm/research/preprocess.py
  因子去极值和标准化。

qm/research/universe.py
  构建研究股票池，过滤新股、低流动性、ST、无效价格和涨跌停样本。

qm/research/backtest.py
  日频截面 top-minus-bottom 等权多空回测，并生成年度、月度和回撤数据。

tools/build_basic_factors.py
  命令行生成基础因子。

tools/build_custom_factors.py
  命令行生成研究员自定义因子。

tools/run_factor_experiment.py
  一键构建自定义因子、批量评价并生成排行榜。

tools/evaluate_factor.py
  命令行评价单个因子。

tools/batch_evaluate_factors.py
  命令行批量评价所有因子并生成排行榜。

tools/data_quality_report.py
  命令行生成数据质量报告。

tools/preprocess_factor.py
  命令行预处理单个因子。

tools/neutralize_factor.py
  命令行生成市值/行业中性化因子。

tools/backtest_factor.py
  命令行运行轻量组合回测并输出组合报告。

tools/research_dashboard.py
  本地 Streamlit 可视化界面，查看排行榜、IC、分组收益、多空收益和回测报告。

tools/run_fifty_factor_study.py
  50 因子逐项探索，输出第一轮 ranking 和报告。

tools/run_strict_factor_research.py
  对 Top 候选做严格研究，包括中性化 IC、成本后回测、暴露、流动性和相关性去冗余。

tools/run_composite_strategy.py
  用严格筛选后的 shortlist 生成合成因子策略原型，并输出多空、纯多和 benchmark 超额。

tools/fetch_csi300_benchmark.py
  拉取沪深300日线，用于纯多策略相对基准评价。
```

## 5. 第一版基础因子

当前 `build_basic_daily_factors()` 生成：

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

这些足够做第一轮因子有效性筛选。

## 6. 使用示例

生成一段时间的基础因子：

```powershell
python tools\build_basic_factors.py --start 2024-01-02 --end 2024-03-29 --out data\lake\gold\factors\basic_daily_smoke.parquet
```

运行一个自定义因子实验：

```powershell
python tools\run_factor_experiment.py --module factors\example_alpha.py --start 2024-01-02 --end 2024-03-29 --horizon 5 --name example_alpha
```

输出包括：

```text
data/lake/gold/experiments/example_alpha/horizon=5/factors.parquet
data/lake/gold/experiments/example_alpha/horizon=5/ranking.csv
data/lake/gold/experiments/example_alpha/horizon=5/ranking.parquet
data/lake/gold/experiments/example_alpha/horizon=5/factor=<factor_name>/summary.parquet
```

评价一个因子：

```powershell
python tools\evaluate_factor.py --factors data\lake\gold\factors\basic_daily_smoke.parquet --factor ret_20d --start 2024-01-02 --end 2024-03-29 --horizon 5 --out-dir data\lake\gold\evaluation_smoke
```

评价结果包括：

```text
ic.parquet
quantile_returns.parquet
long_short.parquet
period_summary.parquet
summary.parquet
```

批量评价所有因子并生成排行榜：

```powershell
python tools\batch_evaluate_factors.py --factors data\lake\gold\factors\basic_daily_smoke.parquet --start 2024-01-02 --end 2024-03-29 --horizon 5 --out-dir data\lake\gold\evaluation_batch_smoke
```

批量输出包括：

```text
ranking.csv
ranking.parquet
factor=<factor_name>/ic.parquet
factor=<factor_name>/quantile_returns.parquet
factor=<factor_name>/long_short.parquet
factor=<factor_name>/period_summary.parquet
factor=<factor_name>/summary.parquet
```

`summary.parquet` 和排行榜会附带更适合研究员筛选因子的诊断指标：

- `rank_ic_mean` / `rank_ic_ir` / `rank_ic_t`: 判断 IC 方向、稳定性和显著性。
- `rank_ic_positive_rate`: 日度 Rank IC 为正的比例，辅助判断信号是否稳定出现。
- `long_short_mean` / `long_short_t` / `long_short_win_rate`: 多空分组收益的均值、t 值和胜率。
- `quantile_monotonicity`: 每日分组收益和分位数的 Spearman 相关均值，用于观察分组收益是否单调。
- `label_coverage` / `avg_assets_per_date`: 标签匹配覆盖率和平均截面股票数，用于识别样本不足、停牌或数据对齐问题。

`period_summary.parquet` 会按年度和月份汇总 IC 与多空表现，用来检查因子是否只在某一年、某几个月或某个市场阶段有效。

生成数据质量报告：

```powershell
python tools\data_quality_report.py --start 2024-01-02 --end 2024-03-29 --out-dir data\lake\gold\data_quality_smoke
```

预处理一个因子：

```powershell
python tools\preprocess_factor.py --factors data\lake\gold\factors\basic_daily_smoke.parquet --factor ret_20d --out data\lake\gold\factors\ret_20d_processed_smoke.parquet
```

对一个因子做市值和行业中性化：

```powershell
python tools\neutralize_factor.py --factors data\lake\gold\factors\basic_daily_smoke.parquet --factor ret_20d --start 2024-01-02 --end 2024-03-29 --out data\lake\gold\factors\ret_20d_neutral_smoke.parquet
```

默认输出因子名：

```text
ret_20d__neutral_size_industry
```

运行一个日频截面多空回测：

```powershell
python tools\backtest_factor.py --factors data\lake\gold\factors\basic_daily_smoke.parquet --factor ret_20d --start 2024-01-02 --end 2024-03-29 --quantile 0.2 --cost-bps 5 --use-universe --out-dir data\lake\gold\backtests_smoke
```

回测输出包括：

```text
daily_returns.parquet
positions.parquet
summary.parquet
annual_returns.parquet
monthly_returns.parquet
drawdown.parquet
```

`summary.parquet` 除了收益、波动、夏普和回撤，也会输出交易可行性指标：

- `total_return` / `gross_total_return`: 成本后和成本前累计收益。
- `annual_return` / `gross_annual_return`: 成本后和成本前年化收益。
- `calmar` / `max_drawdown`: 收益回撤比和最大回撤。
- `avg_turnover` / `annualized_turnover`: 日均换手和年化换手。
- `total_cost` / `avg_daily_cost` / `cost_drag_annual`: 成本消耗及年化成本拖累。
- `daily_return_t` / `win_rate`: 日收益显著性和胜率。

启动结果可视化界面：

```powershell
python -m streamlit run tools\research_dashboard.py
```

默认访问：

```text
http://localhost:8501
```

界面支持：

- 实验排行榜
- 单因子 Rank IC 曲线
- 分组收益和多空净值
- 回测摘要、年度收益、月度收益、净值曲线和回撤曲线

股票池默认过滤：

- 上市不足 120 日的新股
- 20 日平均成交额低于 3000 万人民币的股票
- ST 股票
- close 无效的样本
- 当日接近涨跌停的样本

当前 2024Q1 冒烟结果：

```text
data quality:
  daily_bar rows=309950, duplicates=0, bad_price_rows=0
  daily_basic rows=309950, duplicates=0

ret_20d factor evaluation:
  rank_ic_mean=-0.037372
  rank_ic_ir=-0.122604

ret_20d long-short backtest:
  days=58
  annual_return=-0.066434
  annual_vol=0.216512
  sharpe=-0.306839
  max_drawdown=-0.157343

batch ranking top examples:
  pb rank_ic_ir_abs=0.608241
  ret_60d rank_ic_ir_abs=0.445295
  pe_ttm rank_ic_ir_abs=0.423242

ret_20d neutralized long-short backtest:
  days=58
  annual_return=-0.316676
  annual_vol=0.109905
  sharpe=-2.881361
  max_drawdown=-0.104217

custom factor experiment examples:
  alpha_momentum_20d_ex_5d rank_ic_ir_abs=0.080607
  alpha_amount_shock_20d rank_ic_ir_abs=0.038970
  alpha_reversal_5d rank_ic_ir_abs=0.012837
```

## 7. 自定义因子约定

研究员应优先在 `factors/` 目录下新建因子脚本。推荐从 `factors/example_alpha.py` 复制。

一个脚本只需要定义：

```python
VERSION = "my_alpha_v1"


def build_factors(store, start: str, end: str):
    warmup = store.previous_trading_day(start, 80).strftime("%Y-%m-%d")
    close = store.close_matrix(warmup, end, adjusted=True)
    ret_20d = close.pct_change(20, fill_method=None)
    return {"my_momentum_20d": ret_20d}
```

返回值支持三种形态：

- `dict[str, DataFrame]`: 最推荐。每个 DataFrame 是 `date x asset` 宽表。
- `DataFrame`: 可以是宽表，也可以是包含 `date, asset, value` 的长表。
- `Series`: 必须使用 `(date, asset)` MultiIndex。

框架会统一转换为：

```text
date, asset, factor, value, asof_date, version
```

这样自定义因子可以直接接入预处理、中性化、评价、排行榜和回测。

## 8. 推荐样本划分和实验流程

当前数据最新到 `2026-06-18`。默认研究切分：

```text
测试集 test:       2016-06-20 到 2024-06-18
验证集 validation: 2024-06-19 到 2026-06-18
```

第一步，创建自定义因子文件，例如 `factors/my_alpha.py`：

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

第二步，跑近八年测试集 IC、分组收益和排行榜：

```powershell
python tools\run_factor_experiment.py --module factors\my_alpha.py --start 2016-06-20 --end 2024-06-18 --horizon 5 --name my_alpha_test_8y
```

第三步，跑近两年验证集：

```powershell
python tools\run_factor_experiment.py --module factors\my_alpha.py --start 2024-06-19 --end 2026-06-18 --horizon 5 --name my_alpha_validation_2y
```

重点比较：

```text
data/lake/gold/experiments/my_alpha_test_8y/horizon=5/ranking.csv
data/lake/gold/experiments/my_alpha_validation_2y/horizon=5/ranking.csv
```

如果某个因子进入候选，例如 `my_momentum_20d_ex_5d`，再跑回测：

```powershell
python tools\backtest_factor.py --factors data\lake\gold\experiments\my_alpha_test_8y\horizon=5\factors.parquet --factor my_momentum_20d_ex_5d --start 2016-06-20 --end 2024-06-18 --quantile 0.2 --cost-bps 5 --use-universe --out-dir data\lake\gold\backtests\my_alpha_test_8y

python tools\backtest_factor.py --factors data\lake\gold\experiments\my_alpha_validation_2y\horizon=5\factors.parquet --factor my_momentum_20d_ex_5d --start 2024-06-19 --end 2026-06-18 --quantile 0.2 --cost-bps 5 --use-universe --out-dir data\lake\gold\backtests\my_alpha_validation_2y
```

回测输出包括：

```text
summary.parquet
annual_returns.parquet
monthly_returns.parquet
drawdown.parquet
daily_returns.parquet
positions.parquet
```

研究判断顺序：

1. 先看测试套件生成的 `candidate_decisions.csv`，用已经纳入风格暴露和流动性风险的 `decision`、`decision_score`、`recommended_direction` 和 `reasons` 快速分流 promote/review/reject。
2. 测试集 `rank_ic_mean`、`rank_ic_ir`、`rank_ic_t` 先要确认方向、稳定性和显著性。
3. `rank_ic_positive_rate`、`quantile_monotonicity` 和分组收益要支持同一个研究假设，避免只靠少数极端日期。
4. `period_summary.parquet` 的年度和月度表现不能只依赖单一阶段。
5. 验证集方向应与测试集一致，IC 不应严重衰减，`label_coverage` 不应异常偏低。
6. 检查测试套件生成的 `factor_exposure_summary.csv`，确认因子收益不是单纯来自市值或行业暴露；必要时先跑市值/行业中性化再复评。
7. 检查测试套件生成的 `factor_liquidity_summary.csv`，确认因子有效性不是主要来自低流动性桶。
8. 检查测试套件生成的 `factor_redundancy.csv`，高度相关的候选因子优先保留验证期更稳、成本更低、解释更清楚的一个。
9. 多空回测需要检查成本后收益、回撤、换手和年度/月度稳定性。
10. 测试集漂亮但验证集塌掉的因子，不进入组合。

## 9. Python 示例

```python
from pathlib import Path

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
neutral = neutralize_factor(store, factors, "ret_20d", start, end)

evaluation = evaluate_factor(
    store,
    neutral,
    "ret_20d__neutral_size_industry",
    start,
    end,
    horizon=5,
)

universe = build_daily_universe(store, start, end)
result = backtest_long_short_factor(
    store,
    neutral,
    "ret_20d__neutral_size_industry",
    start,
    end,
    quantile=0.2,
    universe=universe,
    cost_bps=5,
)

print(evaluation.summary)
print(result.summary)
print(result.annual_returns)
print(result.monthly_returns)
print(result.drawdown.tail())
```

## 10. 研究结果组织

`data/lake/gold/` 分为两类结果：

1. **Source output**：工具的完整输出目录，例如 `fifty_factor_study/`、`strict_factor_research/`、`strategies/`、`factor_test_suites/`。这些目录保留明细，用于追溯和复现。
2. **Mainline research runs**：人优先查看的主线入口，统一放在 `data/lake/gold/research_runs/`。

主线 run 固定结构：

```text
data/lake/gold/research_runs/<run_id>/
  config.yaml
  report.md
  artifacts/
    <核心结果文件>
```

全局索引：

```text
data/lake/gold/research_registry.csv
docs/current_research_status.md
```

当前主线：

```text
2026-06-29_50_factor_discovery
2026-06-29_strict_factor_research
2026-06-29_composite_strategy
```

约定：

- `*_smoke` 目录只用于链路验证，不作为研究结论。
- 新研究进入主线时必须写 `config.yaml` 和 `report.md`。
- 只把关键 CSV/报告复制到 `research_runs/<run_id>/artifacts/`；完整明细留在 source output。
- 更新 `data/lake/gold/research_registry.csv` 和 `docs/current_research_status.md`。

## 11. 已验证的研究正确性边界

研究模块不能只依靠策略结果看起来“合理”。当前 pytest 已明确覆盖：

- winsorize 和 z-score 按交易日横截面执行，不跨日期泄漏；
- 少于 5 个样本的截面不做 winsorize；
- 常数截面标准化为缺失值，不生成虚假的零方差信号；
- 同时关闭 winsorize/standardize 时保留原值和原因子名；
- 规模/行业中性化残差与 `log(total_mv)` 正交，行业残差均值接近 0；
- 暴露维度相对样本过高时返回缺失残差，不输出过拟合结果；
- 同时关闭 size/industry 时保留原值并使用 `__neutral_none` provenance；
- 股票池原因按 `new_listing -> delisted -> illiquid -> bad_price -> ST -> limit`
  的业务优先级输出；
- 关闭 ST/涨跌停过滤时，相应股票可以重新进入股票池。
- 评价器使用 `close[t+h] / close[t] - 1`：人为构造的完美 forward signal
  在 `h=1` 时 Rank IC 与 Pearson IC 均为 1，反向信号均为 -1；
- 完美正向信号的最高分位减最低分位收益为正，反向信号的推荐方向为
  `long_low`，方向调整后的多空收益仍为正；
- 信号和标签完整时 `label_coverage=1`，请求范围后没有足够交易日时明确
  抛出异常，不用同日收益或缺失标签代替；
- 单调规模因子的 `size_rank_corr=1`，纯行业因子的 `industry_r2=1`；
- 在固定流动性两分桶内，完美信号的分桶 Rank IC 仍为 1，证明分桶合并
  没有打乱日期/资产标签。
- 自定义因子插件接受标准 long frame、wide frame、MultiIndex Series 和
  factor-name 到结果的 dict，并统一转换成包含 `asof_date/version` 的 schema；
- 插件 builder 支持具名 `store/start/end` 参数及传统 positional 签名，
  对缺失 builder、非法返回类型和非法 Series index 给出明确错误；
- 自定义因子输出严格裁剪到请求日期范围；
- 基础 `ret_5d` 已逐值验证为 `close[t] / close[t-5] - 1`，没有读取
  `t+1` 价格；所有基础因子的 `asof_date` 等于计算日。

这些边界位于：

```text
tests/test_research_preprocess.py
tests/test_research_neutralize.py
tests/test_research_universe.py
tests/test_research_evaluate.py
tests/test_research_exposure.py
tests/test_research_liquidity.py
tests/test_research_custom_factors.py
tests/test_research_factors.py
```

当前完整测试为 63 项，`qm` 语句覆盖率为 93%。CI 设置
`--cov-fail-under=90`，后续功能不能通过牺牲既有测试覆盖来合入。

## 12. 下一步

接下来优先做：

1. 多因子组合打分。
2. 把自定义因子实验扩展为可选自动预处理和中性化。
3. 增加 HTML/Markdown 研究报告渲染。
4. Qlib/vectorbt adapter。
