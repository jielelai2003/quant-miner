# Research Result Organization

研究输出多起来之后，`data/lake/gold/` 会天然变复杂。成熟框架不是没有很多文件，而是会把“完整流水账”和“当前主线入口”分开。

## 两层结果目录

### 1. Source Outputs

原始工具输出仍保留在各自目录，例如：

```text
data/lake/gold/fifty_factor_study/
data/lake/gold/strict_factor_research/
data/lake/gold/strategies/
data/lake/gold/factor_test_suites/
```

这些目录用于追溯和复现，里面可以有大量明细文件。

### 2. Mainline Research Runs

人优先看的入口统一放在：

```text
data/lake/gold/research_runs/
```

每个主线 run 使用固定结构：

```text
data/lake/gold/research_runs/<run_id>/
  config.yaml
  report.md
  artifacts/
    <core files only>
```

全局索引放在：

```text
data/lake/gold/research_registry.csv
```

## 当前主线

| Run | 说明 | 首先查看 |
| --- | --- | --- |
| `2026-06-29_50_factor_discovery` | 50 个因子的第一轮发现和排序 | `report.md`, `artifacts/ranking.csv` |
| `2026-06-29_strict_factor_research` | Top 20 严格筛选、去冗余、形成 6 因子 shortlist | `report.md`, `artifacts/final_shortlist.csv` |
| `2026-06-29_composite_strategy` | 6 因子合成策略，多空和纯多，含沪深300超额 | `report.md`, `artifacts/*excess*.csv` |

## 命名规则

- `*_smoke`: 短窗口冒烟测试，只用于验证链路，不作为研究结论。
- `*_diagnostics_smoke`: 诊断功能冒烟测试。
- `research_runs/<run_id>`: 当前或历史主线研究入口。
- `report.md`: 给人看的总结。
- `config.yaml`: 可追溯配置。
- `artifacts/`: 核心结果文件，不放全部明细。

## 使用建议

日常查看结果时，先打开：

```text
docs/current_research_status.md
data/lake/gold/research_registry.csv
data/lake/gold/research_runs/
```

只有需要追溯单日 IC、分组收益、单因子明细时，再进入 source output 目录。
