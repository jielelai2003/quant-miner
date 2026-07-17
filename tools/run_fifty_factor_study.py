"""Run the 50-factor idea study sequentially and write a compact summary."""

from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from qm.data_store import DataStore


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="data/lake")
    parser.add_argument("--module", default="factors.fifty_alpha")
    parser.add_argument("--start", default="2021-01-01")
    parser.add_argument("--test-end", default="2023-12-31")
    parser.add_argument("--validation-start", default="2024-01-01")
    parser.add_argument("--validation-end")
    parser.add_argument("--horizon", type=int, default=5)
    parser.add_argument("--out-dir", default="data/lake/gold/fifty_factor_study")
    parser.add_argument("--name", default="fifty_alpha_v1")
    return parser.parse_args()


def _load_factor_module(module_name: str):
    if module_name.endswith(".py") or "\\" in module_name or "/" in module_name:
        module_path = Path(module_name)
        if not module_path.exists():
            raise FileNotFoundError(module_path)
        module_import = ".".join(module_path.with_suffix("").parts)
    else:
        module_import = module_name
    return importlib.import_module(module_import)


def _available_end(store: DataStore, start: str, requested_end: str | None, horizon: int) -> str:
    end = requested_end or pd.Timestamp.today().strftime("%Y-%m-%d")
    bars = store.daily_bars(start, end, fields=["close"], adjusted=True)
    if bars.empty:
        raise ValueError("No bars found in validation range.")
    last_bar_date = pd.Timestamp(bars["date"].max()).normalize()
    calendar = store.trading_calendar(start=start, end=last_bar_date.strftime("%Y-%m-%d"))
    trading_days = calendar.loc[calendar["is_trading_day"], "date"].sort_values().tolist()
    if len(trading_days) <= horizon:
        raise ValueError("Not enough validation trading days for future labels.")
    return pd.Timestamp(trading_days[-(horizon + 1)]).strftime("%Y-%m-%d")


def _round_numeric(frame: pd.DataFrame, digits: int = 6) -> pd.DataFrame:
    out = frame.copy()
    numeric_cols = out.select_dtypes(include=[np.number]).columns
    out[numeric_cols] = out[numeric_cols].round(digits)
    return out


def _simple_markdown_table(frame: pd.DataFrame) -> str:
    if frame.empty:
        return ""
    text = _round_numeric(frame).fillna("").astype(str)
    cols = list(text.columns)
    lines = ["| " + " | ".join(cols) + " |", "| " + " | ".join("---" for _ in cols) + " |"]
    lines.extend("| " + " | ".join(row[col] for col in cols) + " |" for _, row in text.iterrows())
    return "\n".join(lines)


def _score(row: pd.Series) -> float:
    score = 0.0
    validation_ic = row.get("validation_rank_ic_mean", np.nan)
    validation_ir = row.get("validation_rank_ic_ir", np.nan)
    validation_t = row.get("validation_rank_ic_t", np.nan)
    validation_ls = row.get("validation_directional_long_short_mean", np.nan)
    validation_mono = row.get("validation_quantile_monotonicity", np.nan)
    if pd.notna(validation_ic):
        score += min(abs(validation_ic) * 100.0, 4.0)
    if pd.notna(validation_ir):
        score += min(abs(validation_ir), 3.0)
    if pd.notna(validation_t):
        score += min(abs(validation_t) / 2.0, 2.0)
    if pd.notna(validation_ls):
        score += min(max(validation_ls * 100.0, -2.0), 2.0)
    if pd.notna(validation_mono):
        score += min(abs(validation_mono), 1.0)
    test_ic = row.get("test_rank_ic_mean", np.nan)
    if pd.notna(test_ic) and pd.notna(validation_ic) and np.sign(test_ic) == np.sign(validation_ic):
        score += 1.0
    else:
        score -= 1.0
    return score


def _safe_ratio(numerator: float, denominator: float) -> float:
    if pd.isna(numerator) or pd.isna(denominator) or denominator == 0:
        return np.nan
    return numerator / denominator


def _t_stat(values: pd.Series) -> float:
    clean = values.dropna()
    if len(clean) < 2:
        return np.nan
    return _safe_ratio(clean.mean(), clean.std() / np.sqrt(len(clean)))


def _ic_stats(values: pd.Series, prefix: str) -> dict[str, float]:
    clean = values.dropna()
    mean = clean.mean()
    std = clean.std()
    return {
        f"{prefix}_mean": mean,
        f"{prefix}_abs_mean": clean.abs().mean(),
        f"{prefix}_std": std,
        f"{prefix}_ir": _safe_ratio(mean, std),
        f"{prefix}_t": _t_stat(clean),
        f"{prefix}_positive_rate": (clean > 0).mean() if not clean.empty else np.nan,
    }


def _long_short_by_date(factor: pd.DataFrame, label: pd.DataFrame, quantile: float = 0.2) -> pd.Series:
    ranks = factor.rank(axis=1, pct=True)
    top = label.where(ranks >= 1.0 - quantile).mean(axis=1)
    bottom = label.where(ranks <= quantile).mean(axis=1)
    return top - bottom


def _quantile_monotonicity(factor: pd.DataFrame, label: pd.DataFrame, buckets: int = 5) -> float:
    ranks = factor.rank(axis=1, pct=True)
    correlations = []
    for date_value in ranks.index:
        rank_row = ranks.loc[date_value]
        label_row = label.loc[date_value]
        valid = rank_row.notna() & label_row.notna()
        if valid.sum() < buckets * 5:
            continue
        bucket = np.ceil(rank_row[valid] * buckets).clip(1, buckets)
        returns = label_row[valid].groupby(bucket).mean()
        if returns.nunique(dropna=True) < 2:
            continue
        correlations.append(pd.Series(returns.index, index=returns.index).corr(returns, method="spearman"))
    return pd.Series(correlations, dtype="float64").mean()


def _evaluate_wide_factor(
    factor: pd.DataFrame,
    forward_return: pd.DataFrame,
    name: str,
    idea: str,
    split: str,
    start: str,
    end: str,
    horizon: int,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    start_ts = pd.Timestamp(start)
    end_ts = pd.Timestamp(end)
    factor = factor.loc[(factor.index >= start_ts) & (factor.index <= end_ts)]
    label = forward_return.reindex(index=factor.index, columns=factor.columns)
    valid = factor.notna() & label.notna()
    factor = factor.where(valid)
    label = label.where(valid)

    rank_ic = factor.rank(axis=1, pct=True).corrwith(label.rank(axis=1, pct=True), axis=1)
    pearson_ic = factor.corrwith(label, axis=1)
    long_short = _long_short_by_date(factor, label)
    observations_by_date = valid.sum(axis=1)
    signal_by_date = factor.notna().sum(axis=1)
    ic = pd.DataFrame(
        {
            "date": factor.index,
            "factor": name,
            "split": split,
            "horizon": horizon,
            "observations": observations_by_date.to_numpy(),
            "rank_ic": rank_ic.to_numpy(),
            "pearson_ic": pearson_ic.to_numpy(),
        }
    )
    long_short_frame = pd.DataFrame(
        {
            "date": factor.index,
            "factor": name,
            "split": split,
            "horizon": horizon,
            "long_short": long_short.to_numpy(),
        }
    )

    row: dict[str, object] = {
        "factor": name,
        "idea": idea,
        "split": split,
        "horizon": horizon,
        "observations": int(valid.sum().sum()),
        "signal_observations": int(signal_by_date.sum()),
        "label_coverage": _safe_ratio(float(valid.sum().sum()), float(signal_by_date.sum())),
        "dates": int((observations_by_date > 0).sum()),
        "avg_assets_per_date": observations_by_date.replace(0, np.nan).mean(),
        "quantile_monotonicity": _quantile_monotonicity(factor, label),
        "long_short_mean": long_short.dropna().mean(),
        "long_short_std": long_short.dropna().std(),
        "long_short_t": _t_stat(long_short),
        "long_short_positive_rate": (long_short.dropna() > 0).mean() if not long_short.dropna().empty else np.nan,
    }
    row.update(_ic_stats(rank_ic, "rank_ic"))
    row.update(_ic_stats(pearson_ic, "pearson_ic"))
    row["recommended_direction"] = "long_high" if pd.notna(row["rank_ic_mean"]) and row["rank_ic_mean"] >= 0 else "long_low"
    row["directional_long_short_mean"] = (
        row["long_short_mean"] if row["recommended_direction"] == "long_high" else -row["long_short_mean"]
    )
    return pd.DataFrame([row]), ic, long_short_frame


def _decision(row: pd.Series) -> str:
    if row["score"] >= 4.0 and row.get("same_direction", False):
        return "promote"
    if row["score"] <= 1.0 or not row.get("same_direction", False):
        return "reject"
    return "review"


def _build_report(args: argparse.Namespace, version: str, validation_end: str, specs, ranking: pd.DataFrame) -> str:
    top = ranking.head(15)
    promoted = ranking[ranking["decision"] == "promote"]
    review = ranking[ranking["decision"] == "review"]
    rejected = ranking[ranking["decision"] == "reject"]
    factor_list = pd.DataFrame({"factor": [s.name for s in specs], "idea": [s.idea for s in specs]})
    display_cols = [
        "factor",
        "idea",
        "decision",
        "score",
        "test_rank_ic_mean",
        "validation_rank_ic_mean",
        "validation_rank_ic_ir",
        "validation_rank_ic_t",
        "validation_directional_long_short_mean",
        "validation_quantile_monotonicity",
    ]
    return "\n".join(
        [
            "# 50因子逐项测试总结",
            "",
            "## 配置",
            "",
            f"- 因子版本: `{version}`",
            f"- 因子模块: `{args.module}`",
            f"- 测试集: `{args.start}` 到 `{args.test_end}`",
            f"- 验证集: `{args.validation_start}` 到 `{validation_end}`",
            f"- forward return horizon: `{args.horizon}` 个交易日",
            f"- 评价方式: 每个因子依次生成、依次评价 Rank IC、分组多空、覆盖率、单调性等指标",
            "",
            "## 结论",
            "",
            f"- 共测试 `{len(ranking)}` 个因子。",
            f"- 可推进: `{len(promoted)}` 个；待复核: `{len(review)}` 个；暂不采用: `{len(rejected)}` 个。",
            "- 排名按验证集 Rank IC 强度、IR、t 值、方向一致性、分组收益和单调性综合打分。",
            "",
            "## Top 15",
            "",
            _simple_markdown_table(top[display_cols]),
            "",
            "## 50个因子想法",
            "",
            _simple_markdown_table(factor_list),
            "",
        ]
    )


def main() -> int:
    args = parse_args()
    store = DataStore(Path(args.root))
    factor_module = _load_factor_module(args.module)
    version = getattr(factor_module, "VERSION", args.module)
    factor_specs = factor_module.factor_specs
    build_named_factor = factor_module.build_named_factor
    load_inputs = factor_module.load_inputs
    out_dir = Path(args.out_dir) / args.name / f"horizon={args.horizon}"
    out_dir.mkdir(parents=True, exist_ok=True)

    validation_end = _available_end(store, args.validation_start, args.validation_end, args.horizon)
    specs = factor_specs()
    if len(specs) != 50:
        raise ValueError(f"Expected exactly 50 factor specs, got {len(specs)}.")

    input_end = args.validation_end or pd.Timestamp.today().strftime("%Y-%m-%d")
    data = load_inputs(store, args.start, input_end)
    close = data["close"]
    forward_return = close.shift(-args.horizon) / close - 1.0
    rows = []
    for index, spec in enumerate(specs, start=1):
        print(f"[{index:02d}/{len(specs)}] building {spec.name}")
        wide = build_named_factor(data, spec.name)

        factor_dir = out_dir / f"factor={spec.name}"
        factor_dir.mkdir(parents=True, exist_ok=True)
        factor_rows = []
        for split, start, end in [
            ("test", args.start, args.test_end),
            ("validation", args.validation_start, validation_end),
        ]:
            summary, ic, long_short = _evaluate_wide_factor(
                wide,
                forward_return,
                spec.name,
                spec.idea,
                split,
                start,
                end,
                args.horizon,
            )
            split_dir = factor_dir / split
            split_dir.mkdir(parents=True, exist_ok=True)
            summary.to_parquet(split_dir / "summary.parquet", index=False)
            ic.to_parquet(split_dir / "ic.parquet", index=False)
            long_short.to_parquet(split_dir / "long_short.parquet", index=False)
            factor_rows.append(summary)
            print(f"[{index:02d}/{len(specs)}] evaluated {spec.name} {split}")
        combined = pd.concat(factor_rows, ignore_index=True)
        combined.to_parquet(factor_dir / "combined_summary.parquet", index=False)
        combined.to_csv(factor_dir / "combined_summary.csv", index=False)

        test = combined[combined["split"] == "test"].iloc[0].add_prefix("test_")
        validation = combined[combined["split"] == "validation"].iloc[0].add_prefix("validation_")
        row = pd.concat([test, validation]).to_dict()
        row["factor"] = spec.name
        row["idea"] = spec.idea
        row["same_direction"] = (
            pd.notna(row.get("test_rank_ic_mean"))
            and pd.notna(row.get("validation_rank_ic_mean"))
            and np.sign(row.get("test_rank_ic_mean")) == np.sign(row.get("validation_rank_ic_mean"))
        )
        row["score"] = _score(pd.Series(row))
        row["decision"] = _decision(pd.Series(row))
        rows.append(row)

    ranking = pd.DataFrame(rows)
    ranking = ranking.sort_values(["score", "validation_rank_ic_abs_mean"], ascending=[False, False]).reset_index(drop=True)
    ranking.to_parquet(out_dir / "ranking.parquet", index=False)
    ranking.to_csv(out_dir / "ranking.csv", index=False)
    report = _build_report(args, version, validation_end, specs, ranking)
    (out_dir / "summary.md").write_text(report, encoding="utf-8")
    print(f"ranking: {out_dir / 'ranking.csv'}")
    print(f"summary: {out_dir / 'summary.md'}")
    print(_round_numeric(ranking[["factor", "idea", "decision", "score", "validation_rank_ic_mean", "validation_rank_ic_ir"]].head(15)).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
