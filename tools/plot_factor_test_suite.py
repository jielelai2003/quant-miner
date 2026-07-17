"""Plot a factor test suite into dependency-free SVG figures."""

from __future__ import annotations

import argparse
import html
from pathlib import Path

import pandas as pd


BLUE = "#4C78A8"
ORANGE = "#F58518"
GRID = "#D8DEE9"
TEXT = "#222222"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite-dir", default="data/lake/gold/factor_test_suites/price_volume_alpha_suite/horizon=5")
    parser.add_argument("--factor", default="pv_reversal_after_amount_shock_5d")
    return parser.parse_args()


def _svg(width: int, height: int, body: list[str]) -> str:
    return "\n".join(
        [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
            '<rect width="100%" height="100%" fill="white"/>',
            *body,
            "</svg>",
            "",
        ]
    )


def _text(x: float, y: float, value: str, size: int = 13, anchor: str = "start", weight: str = "400") -> str:
    safe = html.escape(str(value))
    return f'<text x="{x:.1f}" y="{y:.1f}" font-family="Arial, sans-serif" font-size="{size}" font-weight="{weight}" fill="{TEXT}" text-anchor="{anchor}">{safe}</text>'


def _line(x1: float, y1: float, x2: float, y2: float, color: str = GRID, width: float = 1.0) -> str:
    return f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{color}" stroke-width="{width:g}"/>'


def _polyline(points: list[tuple[float, float]], color: str, width: float = 2.0) -> str:
    encoded = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
    return f'<polyline fill="none" stroke="{color}" stroke-width="{width:g}" points="{encoded}"/>'


def _axis_scale(values: pd.Series, low_pad: float = 0.08, high_pad: float = 0.08) -> tuple[float, float]:
    low = float(values.min())
    high = float(values.max())
    if low == high:
        return low - 1.0, high + 1.0
    span = high - low
    return low - span * low_pad, high + span * high_pad


def _read_backtest(suite_dir: Path, split: str, factor: str) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    base = suite_dir / split / "backtests" / f"factor={factor}" / "quantile=0.2"
    daily = pd.read_parquet(base / "daily_returns.parquet")
    annual = pd.read_parquet(base / "annual_returns.parquet")
    drawdown = pd.read_parquet(base / "drawdown.parquet")
    daily["date"] = pd.to_datetime(daily["date"])
    drawdown["date"] = pd.to_datetime(drawdown["date"])
    return daily, annual, drawdown


def plot_ic_summary(suite_dir: Path, out_dir: Path) -> Path:
    metrics = pd.read_csv(suite_dir / "combined_metrics.csv")
    pivot = metrics.pivot(index="factor", columns="split", values="rank_ic_mean").sort_values("test_2015_2023")
    width, height = 1000, 460
    left, right, top = 260, 60, 70
    row_h = 92
    chart_w = width - left - right
    values = pivot.stack()
    low, high = _axis_scale(values)
    low = min(low, 0.0)
    high = max(high, 0.0)

    def x(value: float) -> float:
        return left + (value - low) / (high - low) * chart_w

    zero_x = x(0.0)
    body = [_text(width / 2, 32, "Rank IC Mean: Test vs Validation", 20, "middle", "700")]
    body.append(_line(zero_x, top - 20, zero_x, height - 55, "#444444", 1.2))
    for tick in [low, 0.0, high]:
        tx = x(tick)
        body.append(_line(tx, top - 12, tx, height - 55, GRID))
        body.append(_text(tx, height - 32, f"{tick:.3f}", 12, "middle"))

    for i, (factor, row) in enumerate(pivot.iterrows()):
        y = top + i * row_h
        body.append(_text(18, y + 30, factor, 13))
        for j, (split, color, label) in enumerate(
            [("test_2015_2023", BLUE, "test"), ("validation_after_2023", ORANGE, "validation")]
        ):
            value = float(row[split])
            bar_y = y + 10 + j * 30
            x0 = min(zero_x, x(value))
            w = abs(x(value) - zero_x)
            body.append(f'<rect x="{x0:.1f}" y="{bar_y:.1f}" width="{w:.1f}" height="22" fill="{color}"/>')
            body.append(_text(x(value) + (6 if value >= 0 else -6), bar_y + 16, f"{value:.4f}", 12, "start" if value >= 0 else "end"))
            body.append(_text(left + chart_w + 8, bar_y + 16, label, 12))
    path = out_dir / "ic_mean_comparison.svg"
    path.write_text(_svg(width, height, body), encoding="utf-8")
    return path


def _line_chart(series: list[tuple[pd.DataFrame, str, str]], title: str, y_col: str, out_path: Path, area: bool = False) -> Path:
    width, height = 1050, 470
    left, right, top, bottom = 70, 30, 66, 60
    chart_w = width - left - right
    chart_h = height - top - bottom
    all_dates = pd.concat([frame["date"] for frame, _, _ in series])
    all_values = pd.concat([frame[y_col] for frame, _, _ in series])
    min_date = all_dates.min().toordinal()
    max_date = all_dates.max().toordinal()
    low, high = _axis_scale(all_values)
    if area:
        high = max(high, 0.0)
    low = min(low, 0.0) if area else low

    def x(date: pd.Timestamp) -> float:
        return left + (date.toordinal() - min_date) / (max_date - min_date) * chart_w

    def y(value: float) -> float:
        return top + (high - value) / (high - low) * chart_h

    body = [_text(width / 2, 32, title, 20, "middle", "700")]
    for t in range(5):
        value = low + (high - low) * t / 4
        yy = y(value)
        body.append(_line(left, yy, width - right, yy))
        body.append(_text(left - 10, yy + 4, f"{value:.2f}", 12, "end"))
    for frame, label, color in series:
        points = [(x(row.date), y(float(getattr(row, y_col)))) for row in frame.itertuples()]
        if area:
            zero = y(0.0)
            polygon = " ".join(f"{px:.1f},{py:.1f}" for px, py in [(points[0][0], zero), *points, (points[-1][0], zero)])
            body.append(f'<polygon points="{polygon}" fill="{color}" opacity="0.24"/>')
        body.append(_polyline(points, color, 2.0))
    body.append(_line(left, top + chart_h, width - right, top + chart_h, "#444444", 1.0))
    body.append(_line(left, top, left, top + chart_h, "#444444", 1.0))
    body.append(_text(left, height - 28, str(all_dates.min().date()), 12))
    body.append(_text(width - right, height - 28, str(all_dates.max().date()), 12, "end"))
    for i, (_, label, color) in enumerate(series):
        lx = left + i * 170
        body.append(f'<rect x="{lx:.1f}" y="{height - 48}" width="18" height="10" fill="{color}"/>')
        body.append(_text(lx + 26, height - 39, label, 12))
    out_path.write_text(_svg(width, height, body), encoding="utf-8")
    return out_path


def plot_equity(suite_dir: Path, factor: str, out_dir: Path) -> Path:
    test_daily, _, _ = _read_backtest(suite_dir, "test_2015_2023", factor)
    val_daily, _, _ = _read_backtest(suite_dir, "validation_after_2023", factor)
    return _line_chart(
        [(test_daily, "2015-2023 test", BLUE), (val_daily, "after-2023 validation", ORANGE)],
        f"Long-Short Equity: {factor}",
        "equity",
        out_dir / f"{factor}_equity.svg",
    )


def plot_drawdown(suite_dir: Path, factor: str, out_dir: Path) -> Path:
    _, _, test_drawdown = _read_backtest(suite_dir, "test_2015_2023", factor)
    _, _, val_drawdown = _read_backtest(suite_dir, "validation_after_2023", factor)
    return _line_chart(
        [(test_drawdown, "2015-2023 test", BLUE), (val_drawdown, "after-2023 validation", ORANGE)],
        f"Drawdown: {factor}",
        "drawdown",
        out_dir / f"{factor}_drawdown.svg",
        area=True,
    )


def plot_annual_returns(suite_dir: Path, factor: str, out_dir: Path) -> Path:
    rows = []
    for split, label in [("test_2015_2023", "test"), ("validation_after_2023", "validation")]:
        _, annual, _ = _read_backtest(suite_dir, split, factor)
        annual = annual.copy()
        annual["split"] = label
        rows.append(annual)
    frame = pd.concat(rows, ignore_index=True)
    width, height = 1050, 470
    left, right, top, bottom = 70, 30, 66, 70
    chart_w = width - left - right
    chart_h = height - top - bottom
    years = sorted(frame["year"].astype(str).unique())
    low, high = _axis_scale(frame["return"])
    low, high = min(low, 0.0), max(high, 0.0)

    def y(value: float) -> float:
        return top + (high - value) / (high - low) * chart_h

    zero = y(0.0)
    group_w = chart_w / len(years)
    body = [_text(width / 2, 32, f"Annual Long-Short Returns: {factor}", 20, "middle", "700")]
    for t in range(5):
        value = low + (high - low) * t / 4
        yy = y(value)
        body.append(_line(left, yy, width - right, yy))
        body.append(_text(left - 10, yy + 4, f"{value:.1%}", 12, "end"))
    for i, year in enumerate(years):
        for j, (split, color) in enumerate([("test", BLUE), ("validation", ORANGE)]):
            match = frame[(frame["year"].astype(str) == year) & (frame["split"] == split)]
            if match.empty:
                continue
            value = float(match["return"].iloc[0])
            bar_w = group_w * 0.34
            bx = left + i * group_w + group_w * (0.14 + j * 0.38)
            by = min(y(value), zero)
            bh = abs(zero - y(value))
            body.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" fill="{color}"/>')
        body.append(_text(left + i * group_w + group_w / 2, height - 42, year, 11, "middle"))
    body.append(_line(left, zero, width - right, zero, "#444444", 1.0))
    body.append(f'<rect x="{left:.1f}" y="{height - 22}" width="18" height="10" fill="{BLUE}"/>')
    body.append(_text(left + 26, height - 13, "test", 12))
    body.append(f'<rect x="{left + 95:.1f}" y="{height - 22}" width="18" height="10" fill="{ORANGE}"/>')
    body.append(_text(left + 121, height - 13, "validation", 12))
    path = out_dir / f"{factor}_annual_returns.svg"
    path.write_text(_svg(width, height, body), encoding="utf-8")
    return path


def main() -> int:
    args = parse_args()
    suite_dir = Path(args.suite_dir)
    out_dir = suite_dir / "figures"
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = [
        plot_ic_summary(suite_dir, out_dir),
        plot_equity(suite_dir, args.factor, out_dir),
        plot_drawdown(suite_dir, args.factor, out_dir),
        plot_annual_returns(suite_dir, args.factor, out_dir),
    ]
    for path in paths:
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
