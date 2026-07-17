"""Lightweight daily cross-sectional backtesting."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from qm.data_store import DataStore


@dataclass(frozen=True)
class BacktestResult:
    factor: str
    daily_returns: pd.DataFrame
    positions: pd.DataFrame
    summary: pd.DataFrame
    annual_returns: pd.DataFrame
    monthly_returns: pd.DataFrame
    drawdown: pd.DataFrame


def _max_drawdown(equity: pd.Series) -> float:
    peak = equity.cummax()
    drawdown = equity / peak - 1.0
    return drawdown.min()


def _annualized_return(daily_returns: pd.Series) -> float:
    if daily_returns.empty:
        return np.nan
    equity = (1.0 + daily_returns.fillna(0.0)).prod()
    years = len(daily_returns) / 252.0
    return equity ** (1.0 / years) - 1.0 if years > 0 else np.nan


def _safe_ratio(numerator: float, denominator: float) -> float:
    if pd.isna(numerator) or pd.isna(denominator) or denominator == 0:
        return np.nan
    return numerator / denominator


def _t_stat(values: pd.Series) -> float:
    clean = values.dropna()
    if len(clean) < 2:
        return np.nan
    return _safe_ratio(clean.mean(), clean.std() / np.sqrt(len(clean)))


def _summary(daily_returns: pd.DataFrame, factor: str) -> pd.DataFrame:
    if daily_returns.empty:
        return pd.DataFrame(
            [
                {
                    "factor": factor,
                    "start": pd.NaT,
                    "end": pd.NaT,
                    "days": 0,
                    "total_return": np.nan,
                    "gross_total_return": np.nan,
                    "annual_return": np.nan,
                    "gross_annual_return": np.nan,
                    "annual_vol": np.nan,
                    "sharpe": np.nan,
                    "calmar": np.nan,
                    "max_drawdown": np.nan,
                    "mean_daily_return": np.nan,
                    "daily_return_t": np.nan,
                    "win_rate": np.nan,
                    "avg_turnover": np.nan,
                    "annualized_turnover": np.nan,
                    "total_cost": np.nan,
                    "avg_daily_cost": np.nan,
                    "cost_drag_annual": np.nan,
                    "avg_long_count": np.nan,
                    "avg_short_count": np.nan,
                }
            ]
        )

    returns = daily_returns["portfolio_return"].dropna()
    gross_returns = (
        daily_returns["gross_return"].dropna()
        if "gross_return" in daily_returns
        else pd.Series(dtype="float64")
    )
    equity = (1.0 + returns).cumprod()
    ann_ret = _annualized_return(returns)
    gross_ann_ret = _annualized_return(gross_returns)
    ann_vol = returns.std() * np.sqrt(252)
    sharpe = _safe_ratio(ann_ret, ann_vol)
    max_dd = _max_drawdown(equity) if not equity.empty else np.nan
    total_return = equity.iloc[-1] - 1.0 if not equity.empty else np.nan
    gross_total_return = (1.0 + gross_returns.fillna(0.0)).prod() - 1.0 if not gross_returns.empty else np.nan
    total_cost = daily_returns["cost"].sum() if "cost" in daily_returns else np.nan
    avg_daily_cost = daily_returns["cost"].mean() if "cost" in daily_returns else np.nan
    avg_turnover = daily_returns["turnover"].mean() if "turnover" in daily_returns else np.nan
    return pd.DataFrame(
        [
            {
                "factor": factor,
                "start": daily_returns["date"].min(),
                "end": daily_returns["date"].max(),
                "days": len(returns),
                "total_return": total_return,
                "gross_total_return": gross_total_return,
                "annual_return": ann_ret,
                "gross_annual_return": gross_ann_ret,
                "annual_vol": ann_vol,
                "sharpe": sharpe,
                "calmar": _safe_ratio(ann_ret, abs(max_dd)),
                "max_drawdown": max_dd,
                "mean_daily_return": returns.mean(),
                "daily_return_t": _t_stat(returns),
                "win_rate": (returns > 0).mean(),
                "avg_turnover": avg_turnover,
                "annualized_turnover": avg_turnover * 252 if pd.notna(avg_turnover) else np.nan,
                "total_cost": total_cost,
                "avg_daily_cost": avg_daily_cost,
                "cost_drag_annual": avg_daily_cost * 252 if pd.notna(avg_daily_cost) else np.nan,
                "avg_long_count": daily_returns["long_count"].mean(),
                "avg_short_count": daily_returns["short_count"].mean(),
            }
        ]
    )


def _period_returns(daily_returns: pd.DataFrame, freq: str, name: str) -> pd.DataFrame:
    if daily_returns.empty:
        return pd.DataFrame(columns=[name, "return"])
    frame = daily_returns[["date", "portfolio_return"]].copy()
    frame["date"] = pd.to_datetime(frame["date"])
    frame[name] = frame["date"].dt.to_period(freq).astype(str)
    out = (
        frame.groupby(name)["portfolio_return"]
        .apply(lambda s: (1.0 + s.fillna(0.0)).prod() - 1.0)
        .rename("return")
        .reset_index()
    )
    return out


def _drawdown_table(daily_returns: pd.DataFrame) -> pd.DataFrame:
    if daily_returns.empty:
        return pd.DataFrame(columns=["date", "equity", "drawdown"])
    equity = daily_returns["equity"]
    drawdown = equity / equity.cummax() - 1.0
    return pd.DataFrame({"date": daily_returns["date"], "equity": equity, "drawdown": drawdown})


def backtest_long_short_factor(
    store: DataStore,
    factors: pd.DataFrame,
    factor: str,
    start: str,
    end: str,
    quantile: float = 0.2,
    universe: pd.DataFrame | None = None,
    cost_bps: float = 0.0,
) -> BacktestResult:
    """Backtest a daily equal-weight top-minus-bottom factor portfolio.

    Positions are formed at date `t` using factor values available on `t` and
    earn close-to-close returns from `t` to the next trading day.
    """

    calendar = store.trading_calendar(start=end)
    future_days = calendar.loc[calendar["is_trading_day"], "date"].sort_values().tolist()
    if len(future_days) < 2:
        raise ValueError("Need at least one future trading day after end.")
    label_end = pd.Timestamp(future_days[1]).strftime("%Y-%m-%d")

    close = store.close_matrix(start, label_end, adjusted=True)
    next_returns = (close.shift(-1) / close - 1.0).stack(future_stack=True).rename("next_return").reset_index()
    next_returns = next_returns.rename(columns={"level_0": "date", "level_1": "asset"})

    signals = factors[factors["factor"] == factor][["date", "asset", "value"]].copy()
    signals["date"] = pd.to_datetime(signals["date"])
    signals = signals[(signals["date"] >= pd.Timestamp(start)) & (signals["date"] <= pd.Timestamp(end))]
    if universe is not None and not universe.empty:
        uni = universe[universe["in_universe"]][["date", "asset"]].copy()
        uni["date"] = pd.to_datetime(uni["date"])
        signals = signals.merge(uni, on=["date", "asset"], how="inner")

    frame = signals.merge(next_returns, on=["date", "asset"], how="inner").dropna(subset=["value", "next_return"])
    positions = []
    returns = []
    prev_weights: pd.Series | None = None
    for date_value, group in frame.groupby("date", sort=True):
        if group["value"].nunique() < 5:
            continue
        low_cut = group["value"].quantile(quantile)
        high_cut = group["value"].quantile(1.0 - quantile)
        longs = group[group["value"] >= high_cut].copy()
        shorts = group[group["value"] <= low_cut].copy()
        if longs.empty or shorts.empty:
            continue
        longs["weight"] = 0.5 / len(longs)
        longs["side"] = "long"
        shorts["weight"] = -0.5 / len(shorts)
        shorts["side"] = "short"
        pos = pd.concat([longs, shorts], ignore_index=True)
        gross_return = (pos["weight"] * pos["next_return"]).sum()

        weights = pos.set_index("asset")["weight"]
        turnover = 1.0
        if prev_weights is not None:
            aligned = pd.concat([prev_weights.rename("prev"), weights.rename("current")], axis=1).fillna(0.0)
            turnover = (aligned["current"] - aligned["prev"]).abs().sum()
        prev_weights = weights
        cost = turnover * cost_bps / 10000.0
        returns.append(
            {
                "date": date_value,
                "portfolio_return": gross_return - cost,
                "gross_return": gross_return,
                "cost": cost,
                "turnover": turnover,
                "long_count": len(longs),
                "short_count": len(shorts),
            }
        )
        positions.append(pos[["date", "asset", "side", "weight", "value", "next_return"]])

    daily_return_columns = [
        "date",
        "portfolio_return",
        "gross_return",
        "cost",
        "turnover",
        "long_count",
        "short_count",
    ]
    daily_returns = (
        pd.DataFrame(returns, columns=daily_return_columns).sort_values("date").reset_index(drop=True)
        if returns
        else pd.DataFrame(columns=daily_return_columns + ["equity"])
    )
    if not daily_returns.empty:
        daily_returns["equity"] = (1.0 + daily_returns["portfolio_return"].fillna(0.0)).cumprod()
    positions_frame = (
        pd.concat(positions, ignore_index=True)
        if positions
        else pd.DataFrame(columns=["date", "asset", "side", "weight", "value", "next_return"])
    )
    return BacktestResult(
        factor,
        daily_returns,
        positions_frame,
        _summary(daily_returns, factor),
        _period_returns(daily_returns, "Y", "year"),
        _period_returns(daily_returns, "M", "month"),
        _drawdown_table(daily_returns),
    )
