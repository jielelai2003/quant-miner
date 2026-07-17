"""Third batch of 50 auditable daily A-share factor ideas.

This batch avoids direct repeats of the first two batches by focusing on
technical oscillators, market-relative behavior, money-flow proxies, valuation
change, and conditional liquidity/return interactions.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd

from factors.fifty_alpha import load_inputs


VERSION = "fifty_alpha_v3"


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


def _ts_zscore(frame: pd.DataFrame, window: int, min_periods: int | None = None) -> pd.DataFrame:
    min_periods = min_periods or max(5, window // 2)
    mean = frame.rolling(window, min_periods=min_periods).mean()
    std = frame.rolling(window, min_periods=min_periods).std().replace(0.0, np.nan)
    return (frame - mean) / std


def _neg(frame: pd.DataFrame) -> pd.DataFrame:
    return -frame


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


def _market_return(d: dict[str, pd.DataFrame]) -> pd.Series:
    return d["ret_1d"].mean(axis=1)


def _market_beta(d: dict[str, pd.DataFrame], window: int) -> pd.DataFrame:
    market = _market_return(d)
    cov = d["ret_1d"].rolling(window, min_periods=max(20, window // 2)).cov(market)
    var = market.rolling(window, min_periods=max(20, window // 2)).var()
    return cov.div(var.replace(0.0, np.nan), axis=0)


def _market_corr(d: dict[str, pd.DataFrame], window: int) -> pd.DataFrame:
    return d["ret_1d"].rolling(window, min_periods=max(20, window // 2)).corr(_market_return(d))


def _residual_return(d: dict[str, pd.DataFrame], window: int) -> pd.DataFrame:
    beta = _market_beta(d, window)
    return d["ret_1d"] - beta.mul(_market_return(d), axis=0)


def _rsi(frame: pd.DataFrame, window: int) -> pd.DataFrame:
    diff = frame.diff()
    gains = diff.clip(lower=0.0).rolling(window, min_periods=max(5, window // 2)).mean()
    losses = (-diff.clip(upper=0.0)).rolling(window, min_periods=max(5, window // 2)).mean()
    return 100.0 - 100.0 / (1.0 + _safe_div(gains, losses))


def _stochastic_k(d: dict[str, pd.DataFrame], window: int) -> pd.DataFrame:
    low_min = d["low"].rolling(window, min_periods=max(5, window // 2)).min()
    high_max = d["high"].rolling(window, min_periods=max(5, window // 2)).max()
    return _safe_div(d["close"] - low_min, high_max - low_min)


def _cci(d: dict[str, pd.DataFrame], window: int) -> pd.DataFrame:
    tp = d["typical_price"]
    mean = tp.rolling(window, min_periods=max(5, window // 2)).mean()
    mad = (tp - mean).abs().rolling(window, min_periods=max(5, window // 2)).mean()
    return _safe_div(tp - mean, 0.015 * mad)


def _mfi(d: dict[str, pd.DataFrame], window: int) -> pd.DataFrame:
    tp = d["typical_price"]
    raw_flow = tp * d["volume"]
    up_flow = raw_flow.where(tp.diff() > 0).rolling(window, min_periods=max(5, window // 2)).sum()
    down_flow = raw_flow.where(tp.diff() < 0).rolling(window, min_periods=max(5, window // 2)).sum()
    return 100.0 - 100.0 / (1.0 + _safe_div(up_flow, down_flow))


def _obv(d: dict[str, pd.DataFrame]) -> pd.DataFrame:
    signed_volume = d["volume"].where(d["ret_1d"] >= 0, -d["volume"])
    return signed_volume.cumsum()


def _adl(d: dict[str, pd.DataFrame]) -> pd.DataFrame:
    multiplier = _safe_div((d["close"] - d["low"]) - (d["high"] - d["close"]), d["high"] - d["low"])
    return (multiplier * d["volume"]).cumsum()


def _positive_flow_share(d: dict[str, pd.DataFrame], window: int) -> pd.DataFrame:
    flow = d["typical_price"] * d["volume"]
    positive = flow.where(d["typical_price"].diff() > 0).rolling(window, min_periods=max(5, window // 2)).sum()
    total = flow.rolling(window, min_periods=max(5, window // 2)).sum()
    return _safe_div(positive, total)


def _money_flow_slope(d: dict[str, pd.DataFrame], window: int) -> pd.DataFrame:
    flow = (d["typical_price"] * d["volume"]).rolling(window, min_periods=max(5, window // 2)).mean()
    return flow.pct_change(5, fill_method=None)


def _bollinger_percent_b(d: dict[str, pd.DataFrame], window: int) -> pd.DataFrame:
    mean = d["close"].rolling(window, min_periods=max(5, window // 2)).mean()
    std = d["close"].rolling(window, min_periods=max(5, window // 2)).std()
    upper = mean + 2.0 * std
    lower = mean - 2.0 * std
    return _safe_div(d["close"] - lower, upper - lower)


def _bollinger_bandwidth(d: dict[str, pd.DataFrame], window: int) -> pd.DataFrame:
    mean = d["close"].rolling(window, min_periods=max(5, window // 2)).mean()
    std = d["close"].rolling(window, min_periods=max(5, window // 2)).std()
    return _safe_div(4.0 * std, mean)


def _signed_volume_pressure(d: dict[str, pd.DataFrame], window: int) -> pd.DataFrame:
    signed = d["volume"].where(d["ret_1d"] >= 0, -d["volume"])
    return _safe_div(signed.rolling(window, min_periods=max(5, window // 2)).sum(), d["volume"].rolling(window, min_periods=max(5, window // 2)).sum())


def _valuation_change(d: dict[str, pd.DataFrame], field: str, window: int) -> pd.DataFrame:
    value = d[field].where(d[field] > 0)
    return _neg(value.pct_change(window, fill_method=None))


def factor_specs() -> list[FactorSpec]:
    return [
        FactorSpec("fc_market_beta_60d", "60日市场Beta暴露", lambda d: _market_beta(d, 60)),
        FactorSpec("fc_low_market_beta_60d", "60日低市场Beta", lambda d: _neg(_market_beta(d, 60))),
        FactorSpec("fc_market_corr_60d", "60日市场相关性", lambda d: _market_corr(d, 60)),
        FactorSpec("fc_low_market_corr_60d", "60日低市场相关性", lambda d: _neg(_market_corr(d, 60))),
        FactorSpec("fc_idio_vol_60d", "60日残差波动", lambda d: _residual_return(d, 60).rolling(60, min_periods=30).std()),
        FactorSpec("fc_low_idio_vol_60d", "60日低残差波动", lambda d: _neg(_residual_return(d, 60).rolling(60, min_periods=30).std())),
        FactorSpec("fc_idio_mom_20d", "20日残差收益", lambda d: _residual_return(d, 60).rolling(20, min_periods=10).sum()),
        FactorSpec("fc_idio_reversal_5d", "5日残差反转", lambda d: _neg(_residual_return(d, 60).rolling(5, min_periods=3).sum())),
        FactorSpec("fc_down_market_beta_60d", "下跌市场日Beta", lambda d: d["ret_1d"].where(_market_return(d) < 0).rolling(60, min_periods=20).cov(_market_return(d).where(_market_return(d) < 0)).div(_market_return(d).where(_market_return(d) < 0).rolling(60, min_periods=20).var().replace(0.0, np.nan), axis=0)),
        FactorSpec("fc_up_market_beta_60d", "上涨市场日Beta", lambda d: d["ret_1d"].where(_market_return(d) > 0).rolling(60, min_periods=20).cov(_market_return(d).where(_market_return(d) > 0)).div(_market_return(d).where(_market_return(d) > 0).rolling(60, min_periods=20).var().replace(0.0, np.nan), axis=0)),
        FactorSpec("fc_rsi_6d", "6日RSI", lambda d: _rsi(d["close"], 6)),
        FactorSpec("fc_rsi_14d", "14日RSI", lambda d: _rsi(d["close"], 14)),
        FactorSpec("fc_rsi_reversal_14d", "14日RSI反转", lambda d: _neg(_rsi(d["close"], 14))),
        FactorSpec("fc_stochastic_k_14d", "14日随机指标K值", lambda d: _stochastic_k(d, 14)),
        FactorSpec("fc_stochastic_d_14d", "14日随机指标D值", lambda d: _stochastic_k(d, 14).rolling(3, min_periods=2).mean()),
        FactorSpec("fc_williams_r_14d", "14日Williams R", lambda d: _neg(_stochastic_k(d, 14))),
        FactorSpec("fc_cci_20d", "20日CCI", lambda d: _cci(d, 20)),
        FactorSpec("fc_cci_reversal_20d", "20日CCI反转", lambda d: _neg(_cci(d, 20))),
        FactorSpec("fc_bollinger_percent_b_20d", "20日布林百分比B", lambda d: _bollinger_percent_b(d, 20)),
        FactorSpec("fc_bollinger_bandwidth_20d", "20日布林带宽", lambda d: _bollinger_bandwidth(d, 20)),
        FactorSpec("fc_bollinger_squeeze_20d", "20日布林收缩", lambda d: _neg(_bollinger_bandwidth(d, 20))),
        FactorSpec("fc_atr_z_60d", "ATR占比60日标准分", lambda d: _ts_zscore(_safe_div(_true_range(d).rolling(14, min_periods=7).mean(), d["close"]), 60, 30)),
        FactorSpec("fc_intraday_range_efficiency_10d", "10日实体/振幅效率", lambda d: _safe_div((d["close"] - d["open"]).abs().rolling(10, min_periods=5).sum(), (d["high"] - d["low"]).rolling(10, min_periods=5).sum())),
        FactorSpec("fc_close_location_value_20d", "20日收盘位置值", lambda d: _safe_div((2.0 * d["close"] - d["high"] - d["low"]).rolling(20, min_periods=10).sum(), (d["high"] - d["low"]).rolling(20, min_periods=10).sum())),
        FactorSpec("fc_gap_fill_ratio_20d", "20日跳空回补比例", lambda d: ((d["overnight_gap"] > 0) & (d["intraday_ret"] < 0) | ((d["overnight_gap"] < 0) & (d["intraday_ret"] > 0))).rolling(20, min_periods=10).mean()),
        FactorSpec("fc_money_flow_index_14d", "14日资金流指标MFI", lambda d: _mfi(d, 14)),
        FactorSpec("fc_money_flow_reversal_14d", "14日MFI反转", lambda d: _neg(_mfi(d, 14))),
        FactorSpec("fc_positive_flow_share_20d", "20日正向资金流占比", lambda d: _positive_flow_share(d, 20)),
        FactorSpec("fc_money_flow_slope_20d", "20日资金流斜率", lambda d: _money_flow_slope(d, 20)),
        FactorSpec("fc_obv_slope_20d", "20日OBV斜率", lambda d: _obv(d).pct_change(20, fill_method=None)),
        FactorSpec("fc_obv_z_60d", "OBV 60日标准分", lambda d: _ts_zscore(_obv(d), 60, 30)),
        FactorSpec("fc_adl_slope_20d", "20日ADL斜率", lambda d: _adl(d).pct_change(20, fill_method=None)),
        FactorSpec("fc_signed_volume_pressure_20d", "20日方向成交量压力", lambda d: _signed_volume_pressure(d, 20)),
        FactorSpec("fc_up_volume_intensity_20d", "上涨日成交量强度", lambda d: _safe_div(d["volume"].where(d["ret_1d"] > 0).rolling(20, min_periods=8).mean(), d["volume"].rolling(20, min_periods=10).mean())),
        FactorSpec("fc_down_volume_intensity_20d", "下跌日成交量强度", lambda d: _safe_div(d["volume"].where(d["ret_1d"] < 0).rolling(20, min_periods=8).mean(), d["volume"].rolling(20, min_periods=10).mean())),
        FactorSpec("fc_return_volume_beta_20d", "20日收益对成交量弹性", lambda d: d["ret_1d"].rolling(20, min_periods=12).cov(d["volume_log"]).div(d["volume_log"].rolling(20, min_periods=12).var().replace(0.0, np.nan))),
        FactorSpec("fc_return_turnover_beta_20d", "20日收益对换手弹性", lambda d: d["ret_1d"].rolling(20, min_periods=12).cov(d["turnover_rate"]).div(d["turnover_rate"].rolling(20, min_periods=12).var().replace(0.0, np.nan))),
        FactorSpec("fc_turnover_return_lead_corr_20d", "换手领先收益相关", lambda d: d["turnover_rate"].shift(1).rolling(20, min_periods=12).corr(d["ret_1d"])),
        FactorSpec("fc_amount_return_lead_corr_20d", "成交额领先收益相关", lambda d: d["amount_log"].shift(1).rolling(20, min_periods=12).corr(d["ret_1d"])),
        FactorSpec("fc_volume_price_trend_confirm_20d", "量价趋势确认", lambda d: _cs_zscore(d["close"].pct_change(20, fill_method=None)) + _cs_zscore(d["volume"].pct_change(20, fill_method=None))),
        FactorSpec("fc_volume_price_trend_disagree_20d", "量价趋势背离强度", lambda d: (_cs_zscore(d["close"].pct_change(20, fill_method=None)) - _cs_zscore(d["volume"].pct_change(20, fill_method=None))).abs()),
        FactorSpec("fc_pe_compression_20d", "20日PE压缩", lambda d: _valuation_change(d, "pe_ttm", 20)),
        FactorSpec("fc_pb_compression_20d", "20日PB压缩", lambda d: _valuation_change(d, "pb", 20)),
        FactorSpec("fc_ps_compression_20d", "20日PS压缩", lambda d: _valuation_change(d, "ps_ttm", 20)),
        FactorSpec("fc_dividend_yield_change_60d", "60日股息率变化", lambda d: d["dv_ttm"].diff(60)),
        FactorSpec("fc_value_momentum_ep_60d", "盈利收益率60日改善", lambda d: (1.0 / d["pe_ttm"].where(d["pe_ttm"] > 0)).diff(60)),
        FactorSpec("fc_value_momentum_bp_60d", "账面市值比60日改善", lambda d: (1.0 / d["pb"].where(d["pb"] > 0)).diff(60)),
        FactorSpec("fc_size_adjusted_turnover_20d", "市值调整后换手", lambda d: _cs_zscore(d["turnover_rate"].rolling(20, min_periods=10).mean()) - _cs_zscore(np.log1p(d["total_mv"]))),
        FactorSpec("fc_value_quality_proxy_60d", "价值稳定代理", lambda d: _cs_zscore(1.0 / d["pe_ttm"].where(d["pe_ttm"] > 0)) - _cs_zscore(d["ret_1d"].rolling(60, min_periods=30).std())),
        FactorSpec("fc_liquidity_quality_proxy_60d", "流动性稳定代理", lambda d: _cs_zscore(np.log1p(d["amount"].rolling(60, min_periods=30).mean())) - _cs_zscore(d["amount"].pct_change(fill_method=None).rolling(60, min_periods=30).std())),
    ]


def build_named_factor(data: dict[str, pd.DataFrame], name: str) -> pd.DataFrame:
    specs = {spec.name: spec for spec in factor_specs()}
    if name not in specs:
        raise KeyError(f"Unknown factor: {name}")
    return specs[name].build(data)


def build_factors(store, start: str, end: str):
    data = load_inputs(store, start, end)
    return {spec.name: spec.build(data) for spec in factor_specs()}
