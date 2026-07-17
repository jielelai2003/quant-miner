"""Second batch of 50 auditable daily A-share factor ideas.

This module intentionally avoids reusing the first batch's direct momentum,
simple reversal, simple volatility, and plain value factors. The focus is on
path shape, distribution asymmetry, rolling ranks, turnover stability,
gap/candle behavior, and simple interactions between liquidity, valuation, and
size.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd

from factors.fifty_alpha import load_inputs


VERSION = "fifty_alpha_v2"


@dataclass(frozen=True)
class FactorSpec:
    name: str
    idea: str
    build: Callable[[dict[str, pd.DataFrame]], pd.DataFrame]


def _safe_div(numerator: pd.DataFrame, denominator: pd.DataFrame) -> pd.DataFrame:
    return numerator / denominator.replace(0.0, np.nan)


def _cs_zscore(frame: pd.DataFrame) -> pd.DataFrame:
    mean = frame.mean(axis=1)
    std = frame.std(axis=1).replace(0.0, np.nan)
    return frame.sub(mean, axis=0).div(std, axis=0)


def _ts_rank(frame: pd.DataFrame, window: int, min_periods: int | None = None) -> pd.DataFrame:
    min_periods = min_periods or max(5, window // 2)
    return frame.rolling(window, min_periods=min_periods).rank(pct=True)


def _ts_zscore(frame: pd.DataFrame, window: int, min_periods: int | None = None) -> pd.DataFrame:
    min_periods = min_periods or max(5, window // 2)
    mean = frame.rolling(window, min_periods=min_periods).mean()
    std = frame.rolling(window, min_periods=min_periods).std().replace(0.0, np.nan)
    return (frame - mean) / std


def _neg(frame: pd.DataFrame) -> pd.DataFrame:
    return -frame


def _ret(d: dict[str, pd.DataFrame], n: int) -> pd.DataFrame:
    return d["close"].pct_change(n, fill_method=None)


def _true_range(d: dict[str, pd.DataFrame]) -> pd.DataFrame:
    close_prev = d["close"].shift(1)
    high_low = d["high"] - d["low"]
    high_prev = (d["high"] - close_prev).abs()
    low_prev = (d["low"] - close_prev).abs()
    return pd.concat([high_low.stack(future_stack=True), high_prev.stack(future_stack=True), low_prev.stack(future_stack=True)], axis=1).max(axis=1).unstack()


def _efficiency(d: dict[str, pd.DataFrame], window: int) -> pd.DataFrame:
    net = (d["close"] - d["close"].shift(window)).abs()
    path = d["close"].diff().abs().rolling(window, min_periods=max(5, window // 2)).sum()
    return _safe_div(net, path)


def _positive_streak(frame: pd.DataFrame, window: int) -> pd.DataFrame:
    return (frame > 0).rolling(window, min_periods=max(3, window // 2)).sum()


def factor_specs() -> list[FactorSpec]:
    return [
        FactorSpec("fb_path_efficiency_10d", "10日价格路径效率", lambda d: _efficiency(d, 10)),
        FactorSpec("fb_path_efficiency_20d", "20日价格路径效率", lambda d: _efficiency(d, 20)),
        FactorSpec("fb_path_choppiness_20d", "20日价格震荡度", lambda d: _neg(_efficiency(d, 20))),
        FactorSpec("fb_abs_return_sum_10d", "10日绝对收益路径长度", lambda d: d["ret_1d"].abs().rolling(10, min_periods=6).sum()),
        FactorSpec("fb_abs_return_sum_20d", "20日绝对收益路径长度", lambda d: d["ret_1d"].abs().rolling(20, min_periods=12).sum()),
        FactorSpec("fb_return_skew_20d", "20日收益偏度", lambda d: d["ret_1d"].rolling(20, min_periods=12).skew()),
        FactorSpec("fb_return_skew_60d", "60日收益偏度", lambda d: d["ret_1d"].rolling(60, min_periods=30).skew()),
        FactorSpec("fb_return_kurt_20d", "20日收益峰度", lambda d: d["ret_1d"].rolling(20, min_periods=12).kurt()),
        FactorSpec("fb_tail_ratio_20d", "20日上尾/下尾收益比", lambda d: _safe_div(d["ret_1d"].where(d["ret_1d"] > 0).rolling(20, min_periods=8).sum(), d["ret_1d"].where(d["ret_1d"] < 0).abs().rolling(20, min_periods=8).sum())),
        FactorSpec("fb_win_rate_20d", "20日上涨天数占比", lambda d: (d["ret_1d"] > 0).rolling(20, min_periods=10).mean()),
        FactorSpec("fb_loss_rate_20d", "20日下跌天数占比", lambda d: (d["ret_1d"] < 0).rolling(20, min_periods=10).mean()),
        FactorSpec("fb_up_down_vol_ratio_20d", "20日上涨波动/下跌波动比", lambda d: _safe_div(d["ret_1d"].where(d["ret_1d"] > 0).rolling(20, min_periods=8).std(), d["ret_1d"].where(d["ret_1d"] < 0).rolling(20, min_periods=8).std())),
        FactorSpec("fb_return_autocorr_10d", "10日收益自相关", lambda d: d["ret_1d"].rolling(10, min_periods=6).corr(d["ret_1d"].shift(1))),
        FactorSpec("fb_return_autocorr_20d", "20日收益自相关", lambda d: d["ret_1d"].rolling(20, min_periods=12).corr(d["ret_1d"].shift(1))),
        FactorSpec("fb_high_low_position_10d", "10日区间收盘位置", lambda d: _safe_div(d["close"] - d["low"].rolling(10, min_periods=6).min(), d["high"].rolling(10, min_periods=6).max() - d["low"].rolling(10, min_periods=6).min())),
        FactorSpec("fb_high_low_position_60d", "60日区间收盘位置", lambda d: _safe_div(d["close"] - d["low"].rolling(60, min_periods=30).min(), d["high"].rolling(60, min_periods=30).max() - d["low"].rolling(60, min_periods=30).min())),
        FactorSpec("fb_close_rank_20d", "收盘价20日时序分位", lambda d: _ts_rank(d["close"], 20, 10)),
        FactorSpec("fb_close_rank_120d", "收盘价120日时序分位", lambda d: _ts_rank(d["close"], 120, 60)),
        FactorSpec("fb_amount_rank_20d", "成交额20日时序分位", lambda d: _ts_rank(d["amount"], 20, 10)),
        FactorSpec("fb_turnover_rank_20d", "换手率20日时序分位", lambda d: _ts_rank(d["turnover_rate"], 20, 10)),
        FactorSpec("fb_amount_rank_change_20d", "成交额20日分位变化", lambda d: _ts_rank(d["amount"], 20, 10) - _ts_rank(d["amount"], 20, 10).shift(5)),
        FactorSpec("fb_close_rank_change_20d", "价格20日分位变化", lambda d: _ts_rank(d["close"], 20, 10) - _ts_rank(d["close"], 20, 10).shift(5)),
        FactorSpec("fb_gap_up_freq_20d", "20日高开频率", lambda d: (d["overnight_gap"] > 0).rolling(20, min_periods=10).mean()),
        FactorSpec("fb_gap_down_freq_20d", "20日低开频率", lambda d: (d["overnight_gap"] < 0).rolling(20, min_periods=10).mean()),
        FactorSpec("fb_gap_volatility_20d", "20日隔夜跳空波动", lambda d: d["overnight_gap"].rolling(20, min_periods=12).std()),
        FactorSpec("fb_gap_reversal_pressure_5d", "5日跳空反转压力", lambda d: d["overnight_gap"].rolling(5, min_periods=3).sum() - d["intraday_ret"].rolling(5, min_periods=3).sum()),
        FactorSpec("fb_body_size_5d", "5日实体幅度", lambda d: (d["close"] - d["open"]).abs().div(d["close"].replace(0.0, np.nan)).rolling(5, min_periods=3).mean()),
        FactorSpec("fb_body_direction_5d", "5日实体方向", lambda d: ((d["close"] - d["open"]) / d["close"].replace(0.0, np.nan)).rolling(5, min_periods=3).sum()),
        FactorSpec("fb_shadow_imbalance_10d", "10日上下影线失衡", lambda d: (d["lower_shadow"] - d["upper_shadow"]).rolling(10, min_periods=6).mean()),
        FactorSpec("fb_close_near_open_20d", "20日收盘贴近开盘", lambda d: _neg((d["close"] / d["open"].replace(0.0, np.nan) - 1.0).abs().rolling(20, min_periods=10).mean())),
        FactorSpec("fb_true_range_z_20d", "真实波幅20日标准分", lambda d: _ts_zscore(_safe_div(_true_range(d), d["close"]), 20, 10)),
        FactorSpec("fb_atr_to_close_20d", "20日ATR占价格比例", lambda d: _safe_div(_true_range(d).rolling(20, min_periods=12).mean(), d["close"])),
        FactorSpec("fb_amount_cv_20d", "20日成交额变异系数", lambda d: _safe_div(d["amount"].rolling(20, min_periods=10).std(), d["amount"].rolling(20, min_periods=10).mean())),
        FactorSpec("fb_turnover_cv_20d", "20日换手率变异系数", lambda d: _safe_div(d["turnover_rate"].rolling(20, min_periods=10).std(), d["turnover_rate"].rolling(20, min_periods=10).mean())),
        FactorSpec("fb_volume_ratio_mean_5d", "5日量比均值", lambda d: d["volume_ratio"].rolling(5, min_periods=3).mean()),
        FactorSpec("fb_volume_ratio_std_20d", "20日量比波动", lambda d: d["volume_ratio"].rolling(20, min_periods=10).std()),
        FactorSpec("fb_turnover_accel_5_20", "换手趋势加速度", lambda d: (d["turnover_rate"].rolling(5, min_periods=3).mean() - d["turnover_rate"].rolling(20, min_periods=10).mean()) - (d["turnover_rate"].rolling(20, min_periods=10).mean() - d["turnover_rate"].rolling(60, min_periods=30).mean())),
        FactorSpec("fb_amount_accel_5_20", "成交额趋势加速度", lambda d: (d["amount"].rolling(5, min_periods=3).mean() - d["amount"].rolling(20, min_periods=10).mean()) - (d["amount"].rolling(20, min_periods=10).mean() - d["amount"].rolling(60, min_periods=30).mean())),
        FactorSpec("fb_price_amount_divergence_20d", "20日价量背离", lambda d: _cs_zscore(_ret(d, 20)) - _cs_zscore(d["amount"].pct_change(20, fill_method=None))),
        FactorSpec("fb_price_turnover_divergence_20d", "20日价换手背离", lambda d: _cs_zscore(_ret(d, 20)) - _cs_zscore(d["turnover_rate"].pct_change(20, fill_method=None))),
        FactorSpec("fb_value_size_ep", "盈利收益率相对市值", lambda d: _cs_zscore(1.0 / d["pe_ttm"].where(d["pe_ttm"] > 0)) - _cs_zscore(np.log1p(d["total_mv"]))),
        FactorSpec("fb_value_size_bp", "账面市值比相对市值", lambda d: _cs_zscore(1.0 / d["pb"].where(d["pb"] > 0)) - _cs_zscore(np.log1p(d["total_mv"]))),
        FactorSpec("fb_value_liquidity_ep", "盈利收益率相对流动性", lambda d: _cs_zscore(1.0 / d["pe_ttm"].where(d["pe_ttm"] > 0)) - _cs_zscore(np.log1p(d["amount"].rolling(20, min_periods=10).mean()))),
        FactorSpec("fb_dividend_size_residual", "股息率相对市值", lambda d: _cs_zscore(d["dv_ttm"]) - _cs_zscore(np.log1p(d["total_mv"]))),
        FactorSpec("fb_free_float_ratio", "自由流通股本占总股本", lambda d: _safe_div(d["free_share"], d["total_share"])),
        FactorSpec("fb_float_ratio", "流通股本占总股本", lambda d: _safe_div(d["float_share"], d["total_share"])),
        FactorSpec("fb_free_float_turnover_pressure", "自由流通换手压力", lambda d: d["turnover_rate_f"] * _safe_div(d["free_share"], d["total_share"])),
        FactorSpec("fb_market_cap_to_amount_20d", "市值成交额覆盖天数", lambda d: _safe_div(d["total_mv"], d["amount"].rolling(20, min_periods=10).mean())),
        FactorSpec("fb_circ_cap_to_amount_20d", "流通市值成交额覆盖天数", lambda d: _safe_div(d["circ_mv"], d["amount"].rolling(20, min_periods=10).mean())),
        FactorSpec("fb_positive_streak_10d", "10日上涨持续天数", lambda d: _positive_streak(d["ret_1d"], 10)),
    ]


def build_named_factor(data: dict[str, pd.DataFrame], name: str) -> pd.DataFrame:
    specs = {spec.name: spec for spec in factor_specs()}
    if name not in specs:
        raise KeyError(f"Unknown factor: {name}")
    return specs[name].build(data)


def build_factors(store, start: str, end: str):
    data = load_inputs(store, start, end)
    return {spec.name: spec.build(data) for spec in factor_specs()}
