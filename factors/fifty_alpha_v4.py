"""Fourth batch of 50 auditable daily A-share factor ideas.

This batch emphasizes second-order structure: acceleration, stability,
volatility-of-volatility, price/liquidity correlations, VWAP deviations,
valuation stability, and share-base changes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd

from factors.fifty_alpha import load_inputs


VERSION = "fifty_alpha_v4"


@dataclass(frozen=True)
class FactorSpec:
    name: str
    idea: str
    build: Callable[[dict[str, pd.DataFrame]], pd.DataFrame]


def _safe_div(numerator: pd.DataFrame, denominator: pd.DataFrame) -> pd.DataFrame:
    return numerator / denominator.replace(0.0, np.nan)


def _neg(frame: pd.DataFrame) -> pd.DataFrame:
    return -frame


def _cs_zscore(frame: pd.DataFrame) -> pd.DataFrame:
    mean = frame.mean(axis=1)
    std = frame.std(axis=1).replace(0.0, np.nan)
    return frame.sub(mean, axis=0).div(std, axis=0)


def _ts_zscore(frame: pd.DataFrame, window: int, min_periods: int | None = None) -> pd.DataFrame:
    min_periods = min_periods or max(5, window // 2)
    mean = frame.rolling(window, min_periods=min_periods).mean()
    std = frame.rolling(window, min_periods=min_periods).std().replace(0.0, np.nan)
    return (frame - mean) / std


def _ret(d: dict[str, pd.DataFrame], window: int) -> pd.DataFrame:
    return d["close"].pct_change(window, fill_method=None)


def _rolling_cv(frame: pd.DataFrame, window: int) -> pd.DataFrame:
    mean = frame.rolling(window, min_periods=max(5, window // 2)).mean()
    std = frame.rolling(window, min_periods=max(5, window // 2)).std()
    return _safe_div(std, mean.abs())


def _signal_noise(d: dict[str, pd.DataFrame], window: int) -> pd.DataFrame:
    cumulative = d["ret_1d"].rolling(window, min_periods=max(5, window // 2)).sum()
    path = d["ret_1d"].abs().rolling(window, min_periods=max(5, window // 2)).sum()
    return _safe_div(cumulative, path)


def _true_range(d: dict[str, pd.DataFrame]) -> pd.DataFrame:
    close_prev = d["close"].shift(1)
    high_low = d["high"] - d["low"]
    high_prev = (d["high"] - close_prev).abs()
    low_prev = (d["low"] - close_prev).abs()
    return pd.DataFrame(
        np.maximum(np.maximum(high_low.to_numpy(), high_prev.to_numpy()), low_prev.to_numpy()),
        index=d["close"].index,
        columns=d["close"].columns,
    )


def _vwap_deviation(d: dict[str, pd.DataFrame], window: int) -> pd.DataFrame:
    vwap = d["vwap_proxy"].rolling(window, min_periods=max(5, window // 2)).mean()
    return d["close"] / vwap.replace(0.0, np.nan) - 1.0


def _illiquidity(d: dict[str, pd.DataFrame], window: int) -> pd.DataFrame:
    return _safe_div(
        d["ret_1d"].abs().rolling(window, min_periods=max(5, window // 2)).mean(),
        d["amount"].rolling(window, min_periods=max(5, window // 2)).mean(),
    )


def _ep(d: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return 1.0 / d["pe_ttm"].where(d["pe_ttm"] > 0)


def _bp(d: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return 1.0 / d["pb"].where(d["pb"] > 0)


def _sp(d: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return 1.0 / d["ps_ttm"].where(d["ps_ttm"] > 0)


def _value_composite(d: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return _cs_zscore(_ep(d)) + _cs_zscore(_bp(d)) + _cs_zscore(_sp(d))


def _high_turnover_days(d: dict[str, pd.DataFrame], window: int) -> pd.DataFrame:
    threshold = d["turnover_rate"].rolling(window, min_periods=max(5, window // 2)).median()
    return (d["turnover_rate"] > threshold).rolling(window, min_periods=max(5, window // 2)).mean()


def _low_turnover_days(d: dict[str, pd.DataFrame], window: int) -> pd.DataFrame:
    threshold = d["turnover_rate"].rolling(window, min_periods=max(5, window // 2)).median()
    return (d["turnover_rate"] < threshold).rolling(window, min_periods=max(5, window // 2)).mean()


def factor_specs() -> list[FactorSpec]:
    return [
        FactorSpec("fd_ret_accel_5_20", "5日相对20日收益加速度", lambda d: _ret(d, 5) - _ret(d, 20) / 4.0),
        FactorSpec("fd_ret_accel_20_60", "20日相对60日收益加速度", lambda d: _ret(d, 20) - _ret(d, 60) / 3.0),
        FactorSpec("fd_return_signal_noise_20d", "20日收益信噪比", lambda d: _signal_noise(d, 20)),
        FactorSpec("fd_return_signal_noise_60d", "60日收益信噪比", lambda d: _signal_noise(d, 60)),
        FactorSpec("fd_recent_up_decay_20d", "近5日上涨频率相对20日衰减", lambda d: (d["ret_1d"] > 0).rolling(5, min_periods=3).mean() - (d["ret_1d"] > 0).rolling(20, min_periods=10).mean()),
        FactorSpec("fd_recent_down_decay_20d", "近5日下跌频率相对20日衰减", lambda d: (d["ret_1d"] < 0).rolling(5, min_periods=3).mean() - (d["ret_1d"] < 0).rolling(20, min_periods=10).mean()),
        FactorSpec("fd_pullback_from_60d_high", "相对60日高点回撤距离", lambda d: _safe_div(d["high"].rolling(60, min_periods=30).max() - d["close"], d["high"].rolling(60, min_periods=30).max())),
        FactorSpec("fd_recovery_from_60d_low", "相对60日低点修复距离", lambda d: d["close"] / d["low"].rolling(60, min_periods=30).min().replace(0.0, np.nan) - 1.0),
        FactorSpec("fd_max_daily_gain_20d", "20日最大单日涨幅", lambda d: d["ret_1d"].rolling(20, min_periods=10).max()),
        FactorSpec("fd_max_daily_loss_20d", "20日最大单日跌幅", lambda d: _neg(d["ret_1d"].rolling(20, min_periods=10).min())),
        FactorSpec("fd_vol_of_vol_20d", "20日波动的波动", lambda d: d["ret_1d"].rolling(5, min_periods=3).std().rolling(20, min_periods=10).std()),
        FactorSpec("fd_vol_of_vol_60d", "60日波动的波动", lambda d: d["ret_1d"].rolling(10, min_periods=5).std().rolling(60, min_periods=30).std()),
        FactorSpec("fd_range_cv_20d", "20日振幅变异系数", lambda d: _rolling_cv(d["range_pct"], 20)),
        FactorSpec("fd_turnover_cv_60d", "60日换手率变异系数", lambda d: _rolling_cv(d["turnover_rate"], 60)),
        FactorSpec("fd_amount_dryup_20d", "20日成交额枯竭", lambda d: _neg(_safe_div(d["amount"], d["amount"].rolling(20, min_periods=10).max()))),
        FactorSpec("fd_volume_dryup_60d", "60日成交量枯竭", lambda d: _neg(_safe_div(d["volume"], d["volume"].rolling(60, min_periods=30).max()))),
        FactorSpec("fd_low_turnover_persistence_20d", "20日低换手持续性", lambda d: _low_turnover_days(d, 20)),
        FactorSpec("fd_high_turnover_persistence_20d", "20日高换手持续性", lambda d: _high_turnover_days(d, 20)),
        FactorSpec("fd_free_turnover_spread_20d", "自由换手与普通换手差", lambda d: (d["turnover_rate_f"] - d["turnover_rate"]).rolling(20, min_periods=10).mean()),
        FactorSpec("fd_free_turnover_stability_20d", "自由换手稳定性", lambda d: _neg(_rolling_cv(d["turnover_rate_f"], 20))),
        FactorSpec("fd_vwap_premium_20d", "20日价格相对VWAP溢价", lambda d: _vwap_deviation(d, 20)),
        FactorSpec("fd_vwap_discount_20d", "20日价格相对VWAP折价", lambda d: _neg(_vwap_deviation(d, 20))),
        FactorSpec("fd_vwap_trend_20d", "20日VWAP趋势", lambda d: d["vwap_proxy"].rolling(5, min_periods=3).mean().pct_change(20, fill_method=None)),
        FactorSpec("fd_price_vwap_corr_20d", "20日价格与VWAP相关", lambda d: d["close"].pct_change(fill_method=None).rolling(20, min_periods=12).corr(d["vwap_proxy"].pct_change(fill_method=None))),
        FactorSpec("fd_range_amount_corr_20d", "20日振幅成交额相关", lambda d: d["range_pct"].rolling(20, min_periods=12).corr(d["amount_log"])),
        FactorSpec("fd_upper_shadow_amount_corr_20d", "20日上影线成交额相关", lambda d: d["upper_shadow"].rolling(20, min_periods=12).corr(d["amount_log"])),
        FactorSpec("fd_lower_shadow_amount_corr_20d", "20日下影线成交额相关", lambda d: d["lower_shadow"].rolling(20, min_periods=12).corr(d["amount_log"])),
        FactorSpec("fd_gap_amount_corr_20d", "20日跳空成交额相关", lambda d: d["overnight_gap"].rolling(20, min_periods=12).corr(d["amount_log"])),
        FactorSpec("fd_absret_turnover_corr_20d", "20日绝对收益换手相关", lambda d: d["ret_1d"].abs().rolling(20, min_periods=12).corr(d["turnover_rate"])),
        FactorSpec("fd_downside_turnover_share_20d", "20日下跌日换手占比", lambda d: _safe_div(d["turnover_rate"].where(d["ret_1d"] < 0).rolling(20, min_periods=8).sum(), d["turnover_rate"].rolling(20, min_periods=10).sum())),
        FactorSpec("fd_upside_turnover_share_20d", "20日上涨日换手占比", lambda d: _safe_div(d["turnover_rate"].where(d["ret_1d"] > 0).rolling(20, min_periods=8).sum(), d["turnover_rate"].rolling(20, min_periods=10).sum())),
        FactorSpec("fd_amihud_change_20d", "20日非流动性变化", lambda d: _illiquidity(d, 20).pct_change(20, fill_method=None)),
        FactorSpec("fd_liquidity_to_size_20d", "成交额相对总市值", lambda d: _safe_div(d["amount"].rolling(20, min_periods=10).mean(), d["total_mv"])),
        FactorSpec("fd_float_liquidity_to_size_20d", "成交额相对流通市值", lambda d: _safe_div(d["amount"].rolling(20, min_periods=10).mean(), d["circ_mv"])),
        FactorSpec("fd_total_size_growth_60d", "60日总市值增长", lambda d: d["total_mv"].pct_change(60, fill_method=None)),
        FactorSpec("fd_circ_size_growth_60d", "60日流通市值增长", lambda d: d["circ_mv"].pct_change(60, fill_method=None)),
        FactorSpec("fd_pe_stability_60d", "60日PE稳定性", lambda d: _neg(_rolling_cv(d["pe_ttm"].where(d["pe_ttm"] > 0), 60))),
        FactorSpec("fd_pb_stability_60d", "60日PB稳定性", lambda d: _neg(_rolling_cv(d["pb"].where(d["pb"] > 0), 60))),
        FactorSpec("fd_ps_stability_60d", "60日PS稳定性", lambda d: _neg(_rolling_cv(d["ps_ttm"].where(d["ps_ttm"] > 0), 60))),
        FactorSpec("fd_dividend_stability_120d", "120日股息率稳定性", lambda d: _neg(_rolling_cv(d["dv_ttm"], 120))),
        FactorSpec("fd_value_composite_ep_bp_sp", "EP/BP/SP复合价值", lambda d: _value_composite(d)),
        FactorSpec("fd_value_composite_change_60d", "复合价值60日改善", lambda d: _value_composite(d).diff(60)),
        FactorSpec("fd_value_vs_vol_60d", "价值相对波动", lambda d: _value_composite(d) - _cs_zscore(d["ret_1d"].rolling(60, min_periods=30).std())),
        FactorSpec("fd_value_vs_turnover_60d", "价值相对换手", lambda d: _value_composite(d) - _cs_zscore(d["turnover_rate"].rolling(60, min_periods=30).mean())),
        FactorSpec("fd_total_share_dilution_120d", "120日总股本稀释反向", lambda d: _neg(d["total_share"].pct_change(120, fill_method=None))),
        FactorSpec("fd_free_share_growth_120d", "120日自由流通股增长", lambda d: d["free_share"].pct_change(120, fill_method=None)),
        FactorSpec("fd_float_share_growth_120d", "120日流通股增长", lambda d: d["float_share"].pct_change(120, fill_method=None)),
        FactorSpec("fd_free_to_float_share", "自由流通股占流通股比例", lambda d: _safe_div(d["free_share"], d["float_share"])),
        FactorSpec("fd_turnover_per_free_float", "单位自由流通比例换手", lambda d: _safe_div(d["turnover_rate_f"], _safe_div(d["free_share"], d["total_share"]))),
        FactorSpec("fd_quality_liquidity_value_mix", "价值流动性稳定混合", lambda d: _cs_zscore(_value_composite(d)) + _cs_zscore(np.log1p(d["amount"].rolling(60, min_periods=30).mean())) - _cs_zscore(d["ret_1d"].rolling(60, min_periods=30).std())),
    ]


def build_named_factor(data: dict[str, pd.DataFrame], name: str) -> pd.DataFrame:
    specs = {spec.name: spec for spec in factor_specs()}
    if name not in specs:
        raise KeyError(f"Unknown factor: {name}")
    return specs[name].build(data)


def build_factors(store, start: str, end: str):
    data = load_inputs(store, start, end)
    return {spec.name: spec.build(data) for spec in factor_specs()}
