"""Fifty daily A-share factor ideas built from the current local data lake.

The factors are intentionally simple and auditable. They use adjusted OHLCV
bars plus Tushare daily_basic fields, with only same-day or historical inputs.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd


VERSION = "fifty_alpha_v1"


@dataclass(frozen=True)
class FactorSpec:
    name: str
    idea: str
    build: Callable[[dict[str, pd.DataFrame]], pd.DataFrame]


def _cs_zscore(frame: pd.DataFrame) -> pd.DataFrame:
    mean = frame.mean(axis=1)
    std = frame.std(axis=1).replace(0.0, np.nan)
    return frame.sub(mean, axis=0).div(std, axis=0)


def _ts_zscore(frame: pd.DataFrame, window: int, min_periods: int | None = None) -> pd.DataFrame:
    min_periods = min_periods or max(5, window // 2)
    mean = frame.rolling(window, min_periods=min_periods).mean()
    std = frame.rolling(window, min_periods=min_periods).std().replace(0.0, np.nan)
    return (frame - mean) / std


def _safe_div(numerator: pd.DataFrame, denominator: pd.DataFrame) -> pd.DataFrame:
    return numerator / denominator.replace(0.0, np.nan)


def _rank(frame: pd.DataFrame) -> pd.DataFrame:
    return frame.rank(axis=1, pct=True)


def _neg(frame: pd.DataFrame) -> pd.DataFrame:
    return -frame


def load_inputs(store, start: str, end: str, warmup_days: int = 260) -> dict[str, pd.DataFrame]:
    warmup = store.previous_trading_day(start, warmup_days).strftime("%Y-%m-%d")
    bars = store.daily_bars(warmup, end, fields=["open", "high", "low", "close", "volume", "amount"], adjusted=True)
    basic = store.daily_basic(
        warmup,
        end,
        fields=[
            "turnover_rate",
            "turnover_rate_f",
            "volume_ratio",
            "pe",
            "pe_ttm",
            "pb",
            "ps",
            "ps_ttm",
            "dv_ratio",
            "dv_ttm",
            "total_mv",
            "circ_mv",
            "total_share",
            "float_share",
            "free_share",
        ],
    )

    def pivot(frame: pd.DataFrame, column: str) -> pd.DataFrame:
        if frame.empty or column not in frame:
            return pd.DataFrame()
        return frame.pivot(index="date", columns="asset", values=column).sort_index()

    data = {column: pivot(bars, column) for column in ["open", "high", "low", "close", "volume", "amount"]}
    data.update({column: pivot(basic, column) for column in basic.columns if column not in {"date", "asset"}})
    close = data["close"]
    high = data["high"]
    low = data["low"]
    open_ = data["open"]
    amount = data["amount"]
    volume = data["volume"]
    ret = close.pct_change(fill_method=None)

    data["ret_1d"] = ret
    data["intraday_ret"] = close / open_.replace(0.0, np.nan) - 1.0
    data["overnight_gap"] = open_ / close.shift(1).replace(0.0, np.nan) - 1.0
    data["range_pct"] = (high - low) / close.replace(0.0, np.nan)
    data["upper_shadow"] = (high - np.maximum(open_, close)) / close.replace(0.0, np.nan)
    data["lower_shadow"] = (np.minimum(open_, close) - low) / close.replace(0.0, np.nan)
    data["typical_price"] = (high + low + close) / 3.0
    data["vwap_proxy"] = _safe_div(amount, volume)
    data["amount_log"] = np.log1p(amount)
    data["volume_log"] = np.log1p(volume)
    return data


def factor_specs() -> list[FactorSpec]:
    return [
        FactorSpec("fa_mom_5d", "5日短期动量", lambda d: d["close"].pct_change(5, fill_method=None)),
        FactorSpec("fa_mom_10d", "10日短期动量", lambda d: d["close"].pct_change(10, fill_method=None)),
        FactorSpec("fa_mom_20d", "20日动量", lambda d: d["close"].pct_change(20, fill_method=None)),
        FactorSpec("fa_mom_60d", "60日动量", lambda d: d["close"].pct_change(60, fill_method=None)),
        FactorSpec("fa_mom_120d", "120日动量", lambda d: d["close"].pct_change(120, fill_method=None)),
        FactorSpec("fa_mom_20d_ex_5d", "剔除近5日的20日动量", lambda d: d["close"].pct_change(20, fill_method=None) - d["close"].pct_change(5, fill_method=None)),
        FactorSpec("fa_mom_60d_ex_20d", "剔除近20日的60日动量", lambda d: d["close"].pct_change(60, fill_method=None) - d["close"].pct_change(20, fill_method=None)),
        FactorSpec("fa_reversal_1d", "1日反转", lambda d: _neg(d["ret_1d"])),
        FactorSpec("fa_reversal_5d", "5日反转", lambda d: _neg(d["close"].pct_change(5, fill_method=None))),
        FactorSpec("fa_reversal_10d", "10日反转", lambda d: _neg(d["close"].pct_change(10, fill_method=None))),
        FactorSpec("fa_reversal_after_vol_5d", "放量后的短期反转", lambda d: _neg(_cs_zscore(d["close"].pct_change(5, fill_method=None))) + 0.3 * _cs_zscore(_safe_div(d["amount"], d["amount"].rolling(20, min_periods=10).mean()) - 1.0)),
        FactorSpec("fa_low_vol_10d", "10日低波动", lambda d: _neg(d["ret_1d"].rolling(10, min_periods=6).std())),
        FactorSpec("fa_low_vol_20d", "20日低波动", lambda d: _neg(d["ret_1d"].rolling(20, min_periods=12).std())),
        FactorSpec("fa_low_vol_60d", "60日低波动", lambda d: _neg(d["ret_1d"].rolling(60, min_periods=30).std())),
        FactorSpec("fa_downside_low_vol_20d", "20日下行低波动", lambda d: _neg(d["ret_1d"].where(d["ret_1d"] < 0).rolling(20, min_periods=8).std())),
        FactorSpec("fa_volatility_shock_20d", "20日波动冲击", lambda d: _ts_zscore(d["ret_1d"].rolling(20, min_periods=12).std(), 60, 30)),
        FactorSpec("fa_range_contraction_20d", "20日振幅收缩", lambda d: _neg(d["range_pct"].rolling(20, min_periods=12).mean())),
        FactorSpec("fa_range_expansion_5d", "5日振幅扩张", lambda d: d["range_pct"].rolling(5, min_periods=3).mean()),
        FactorSpec("fa_close_to_high_20d", "收盘接近20日高点", lambda d: d["close"] / d["high"].rolling(20, min_periods=10).max() - 1.0),
        FactorSpec("fa_close_to_low_20d", "收盘远离20日低点", lambda d: d["close"] / d["low"].rolling(20, min_periods=10).min() - 1.0),
        FactorSpec("fa_breakout_60d", "60日突破强度", lambda d: d["close"] / d["high"].rolling(60, min_periods=30).max() - 1.0),
        FactorSpec("fa_drawdown_60d", "60日回撤较小", lambda d: d["close"] / d["close"].rolling(60, min_periods=30).max() - 1.0),
        FactorSpec("fa_ma_gap_5_20", "5日均线相对20日均线", lambda d: d["close"].rolling(5, min_periods=3).mean() / d["close"].rolling(20, min_periods=10).mean() - 1.0),
        FactorSpec("fa_ma_gap_20_60", "20日均线相对60日均线", lambda d: d["close"].rolling(20, min_periods=10).mean() / d["close"].rolling(60, min_periods=30).mean() - 1.0),
        FactorSpec("fa_price_ts_z_20d", "价格20日时序标准分", lambda d: _ts_zscore(d["close"], 20, 10)),
        FactorSpec("fa_amount_shock_5d", "5日成交额冲击", lambda d: _safe_div(d["amount"], d["amount"].rolling(5, min_periods=3).mean()) - 1.0),
        FactorSpec("fa_amount_shock_20d", "20日成交额冲击", lambda d: _safe_div(d["amount"], d["amount"].rolling(20, min_periods=10).mean()) - 1.0),
        FactorSpec("fa_amount_trend_5_20", "成交额5/20日趋势", lambda d: d["amount"].rolling(5, min_periods=3).mean() / d["amount"].rolling(20, min_periods=10).mean() - 1.0),
        FactorSpec("fa_amount_trend_20_60", "成交额20/60日趋势", lambda d: d["amount"].rolling(20, min_periods=10).mean() / d["amount"].rolling(60, min_periods=30).mean() - 1.0),
        FactorSpec("fa_volume_shock_20d", "20日成交量冲击", lambda d: _safe_div(d["volume"], d["volume"].rolling(20, min_periods=10).mean()) - 1.0),
        FactorSpec("fa_turnover_rate", "换手率", lambda d: d["turnover_rate"]),
        FactorSpec("fa_turnover_trend_5_20", "换手率5/20日趋势", lambda d: d["turnover_rate"].rolling(5, min_periods=3).mean() / d["turnover_rate"].rolling(20, min_periods=10).mean() - 1.0),
        FactorSpec("fa_volume_ratio", "Tushare量比", lambda d: d["volume_ratio"]),
        FactorSpec("fa_illiquidity_20d", "20日Amihud非流动性", lambda d: d["ret_1d"].abs().rolling(20, min_periods=10).mean() / d["amount"].rolling(20, min_periods=10).mean().replace(0.0, np.nan)),
        FactorSpec("fa_liquidity_amount_20d", "20日成交额流动性", lambda d: np.log1p(d["amount"].rolling(20, min_periods=10).mean())),
        FactorSpec("fa_ret_amount_corr_20d", "20日收益成交额相关", lambda d: d["ret_1d"].rolling(20, min_periods=12).corr(d["amount_log"])),
        FactorSpec("fa_ret_amount_corr_60d", "60日收益成交额相关", lambda d: d["ret_1d"].rolling(60, min_periods=30).corr(d["amount_log"])),
        FactorSpec("fa_upday_amount_share_20d", "20日上涨日成交额占比", lambda d: d["amount"].where(d["ret_1d"] > 0).rolling(20, min_periods=10).sum() / d["amount"].rolling(20, min_periods=10).sum().replace(0.0, np.nan)),
        FactorSpec("fa_downday_amount_share_20d", "20日下跌日成交额占比", lambda d: d["amount"].where(d["ret_1d"] < 0).rolling(20, min_periods=10).sum() / d["amount"].rolling(20, min_periods=10).sum().replace(0.0, np.nan)),
        FactorSpec("fa_intraday_momentum_5d", "5日盘中收益", lambda d: d["intraday_ret"].rolling(5, min_periods=3).sum()),
        FactorSpec("fa_overnight_momentum_5d", "5日隔夜跳空收益", lambda d: d["overnight_gap"].rolling(5, min_periods=3).sum()),
        FactorSpec("fa_intraday_reversal_1d", "当日盘中反转", lambda d: _neg(d["intraday_ret"])),
        FactorSpec("fa_upper_shadow_5d", "5日上影线压力", lambda d: d["upper_shadow"].rolling(5, min_periods=3).mean()),
        FactorSpec("fa_lower_shadow_5d", "5日下影线支撑", lambda d: d["lower_shadow"].rolling(5, min_periods=3).mean()),
        FactorSpec("fa_vwap_deviation_5d", "价格相对成交均价偏离", lambda d: d["close"] / d["vwap_proxy"].rolling(5, min_periods=3).mean() - 1.0),
        FactorSpec("fa_value_ep_ttm", "TTM盈利收益率", lambda d: 1.0 / d["pe_ttm"].where(d["pe_ttm"] > 0)),
        FactorSpec("fa_value_bp", "账面市值比", lambda d: 1.0 / d["pb"].where(d["pb"] > 0)),
        FactorSpec("fa_value_sp_ttm", "TTM销售市值比", lambda d: 1.0 / d["ps_ttm"].where(d["ps_ttm"] > 0)),
        FactorSpec("fa_dividend_yield_ttm", "TTM股息率", lambda d: d["dv_ttm"]),
        FactorSpec("fa_small_size_total_mv", "小总市值", lambda d: _neg(np.log1p(d["total_mv"]))),
    ]


def build_named_factor(data: dict[str, pd.DataFrame], name: str) -> pd.DataFrame:
    specs = {spec.name: spec for spec in factor_specs()}
    if name not in specs:
        raise KeyError(f"Unknown factor: {name}")
    return specs[name].build(data)


def build_factors(store, start: str, end: str):
    data = load_inputs(store, start, end)
    return {spec.name: spec.build(data) for spec in factor_specs()}
