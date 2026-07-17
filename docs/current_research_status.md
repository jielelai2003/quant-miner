# Current Research Status

更新时间：2026-07-01

## 当前结论

当前已经完成四轮因子研究：

1. 第一批 50 个因子发现、Top20 严格筛选、6 因子 shortlist。
2. 第二批 50 个不同因子发现、Top20 严格筛选、10 因子 shortlist。
3. 第三批 50 个不同因子发现、Top20 严格筛选、9 因子 shortlist。
4. 第四批 50 个不同因子发现、Top20 严格筛选、10 因子 shortlist。
5. 四批 shortlist 合并、跨批次去冗余、合成策略测试，并继续和沪深300做超额比较。

目前最值得继续推进的仍是市场中性 alpha 原型：四批合成后的中性多空 Sharpe 约 3.29，最大回撤约 -4.67%。纯多版本相对沪深300有改善，但仍只是策略原型，不应视为成熟沪深300增强策略。

## 当前主线文件

| 内容 | 文件 |
| --- | --- |
| 全局研究索引 | `data/lake/gold/research_registry.csv` |
| 结果目录索引 | `data/lake/gold/research_runs/README.md` |
| 第四批发现报告 | `data/lake/gold/research_runs/2026-07-01_50_factor_discovery_v4/report.md` |
| 第四批严格筛选 | `data/lake/gold/research_runs/2026-07-01_strict_factor_research_v4/report.md` |
| 当前四批合成策略报告 | `data/lake/gold/research_runs/2026-07-01_cross_batch_composite_strategy_v3/report.md` |
| 当前四批策略选择表 | `data/lake/gold/research_runs/2026-07-01_cross_batch_composite_strategy_v3/artifacts/cross_batch_selection.csv` |
| 当前四批策略回测摘要 | `data/lake/gold/research_runs/2026-07-01_cross_batch_composite_strategy_v3/artifacts/backtest_summary.csv` |
| 当前四批策略沪深300超额 | `data/lake/gold/research_runs/2026-07-01_cross_batch_composite_strategy_v3/artifacts/benchmark_excess_summary.csv` |

## 第四批 50 因子

第四批因子模块：`factors/fifty_alpha_v4.py`。

主题覆盖：收益加速度、收益信噪比、波动的波动、换手稳定性、成交量枯竭、VWAP结构、价格/流动性相关性、估值稳定性和股本变化。

发现层结果：

| 项目 | 数量 |
| --- | ---: |
| 总因子数 | 50 |
| promote | 40 |
| review | 8 |
| reject | 2 |

第四批 Top20 严格筛选结果：

| 项目 | 数量 |
| --- | ---: |
| promote | 12 |
| review | 7 |
| reject | 1 |
| 去冗余 shortlist | 10 |

第四批严格筛选后的 shortlist：

| 因子 | 说明 |
| --- | --- |
| `fd_free_turnover_stability_20d` | 自由换手稳定性 |
| `fd_turnover_cv_60d` | 60 日换手率变异系数 |
| `fd_volume_dryup_60d` | 60 日成交量枯竭 |
| `fd_range_cv_20d` | 20 日振幅变异系数 |
| `fd_range_amount_corr_20d` | 20 日振幅成交额相关 |
| `fd_total_size_growth_60d` | 60 日总市值增长 |
| `fd_return_signal_noise_20d` | 20 日收益信噪比 |
| `fd_max_daily_gain_20d` | 20 日最大单日涨幅 |
| `fd_upside_turnover_share_20d` | 20 日上涨日换手占比 |
| `fd_value_composite_change_60d` | 复合价值 60 日改善 |

## 四批合并结果

输入候选：第一批 6 个 + 第二批 10 个 + 第三批 9 个 + 第四批 10 个，共 35 个。按验证期方向统一后，用 rank correlation `0.80` 阈值去冗余，最终保留 24 个、剔除 11 个。

第四批进入最终组合的新增代表：

| 因子 | 说明 |
| --- | --- |
| `fd_volume_dryup_60d` | 成交量枯竭 |
| `fd_turnover_cv_60d` | 中期换手不稳定性 |
| `fd_range_cv_20d` | 振幅不稳定性 |
| `fd_range_amount_corr_20d` | 振幅和成交额相关结构 |
| `fd_max_daily_gain_20d` | 极端上涨日结构 |
| `fd_value_composite_change_60d` | 价值改善 |
| `fd_upside_turnover_share_20d` | 上涨日换手占比 |

第四批被跨批次去冗余剔除的代表：

| 因子 | 原因 |
| --- | --- |
| `fd_free_turnover_stability_20d` | 与 `fb_volume_ratio_std_20d` 高相关，rank_corr 约 0.806 |
| `fd_total_size_growth_60d` | 与 `fa_mom_60d` 高相关，rank_corr 约 0.992 |
| `fd_return_signal_noise_20d` | 与 `fc_volume_price_trend_confirm_20d` 高相关，rank_corr 约 0.875 |

## 策略状态

验证期：2024-01-02 到 2026-06-11。

| 版本 | 口径 | 年化 | Sharpe/IR | 最大回撤 | 结论 |
| --- | --- | ---: | ---: | ---: | --- |
| 三批合成 | raw 多空 | 21.07% | 2.09 | -10.45% | 已被四批版本取代 |
| 三批合成 | neutral 多空 | 18.63% | 3.05 | -4.96% | 已被四批版本取代 |
| 四批合成 | raw 多空 | 21.19% | 2.26 | -8.97% | 收益小幅提升，回撤改善 |
| 四批合成 | neutral 多空 | 19.53% | 3.29 | -4.67% | 当前最干净的市场中性原型 |
| 四批合成 | raw 纯多 vs 沪深300 | 超额 4.88% | IR 0.22 | 超额回撤 -32.09% | 比三批版略好，但仍不成熟 |
| 四批合成 | neutral 纯多 vs 沪深300 | 超额 3.32% | IR 0.16 | 超额回撤 -26.34% | 较三批版改善，但仍需指数增强约束 |

## 下一步建议

1. 因子层不宜继续只堆数量，应对最终保留的 23 个因子做月份、行业、市值、流动性分层归因。
2. 市场中性方向：优先补交易约束、调仓频率、容量和风险模型。
3. 沪深300增强方向：先补沪深300成分和权重，再做成分内选股和权重偏离约束优化。
