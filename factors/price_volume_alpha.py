"""Price-volume custom factors for a full out-of-sample test suite.

Research idea:

1. Medium-term winners can keep trending, but the most recent short-term move
   is often noisy or crowded, so subtract the 5-day return from longer momentum.
2. A trend supported by improving traded amount is more credible than a thin
   price move.
3. High realized volatility is penalized because noisy trends tend to have
   weaker cross-sectional persistence and larger implementation risk.

All formulas use only information available at the signal date.
"""

from __future__ import annotations

import numpy as np


VERSION = "price_volume_alpha_v1"


def _cs_zscore(frame):
    mean = frame.mean(axis=1)
    std = frame.std(axis=1).replace(0.0, np.nan)
    return frame.sub(mean, axis=0).div(std, axis=0)


def build_factors(store, start: str, end: str):
    warmup = store.previous_trading_day(start, 140).strftime("%Y-%m-%d")
    close = store.close_matrix(warmup, end, adjusted=True)
    bars = store.daily_bars(warmup, end, fields=["amount"], adjusted=True)
    amount = bars.pivot(index="date", columns="asset", values="amount").sort_index()

    daily_return = close.pct_change(fill_method=None)
    ret_5d = close.pct_change(5, fill_method=None)
    ret_20d = close.pct_change(20, fill_method=None)
    ret_60d = close.pct_change(60, fill_method=None)
    volatility_20d = daily_return.rolling(20, min_periods=12).std()

    amount_mean_20d = amount.rolling(20, min_periods=10).mean()
    amount_mean_60d = amount.rolling(60, min_periods=30).mean()
    amount_trend_20_60 = amount_mean_20d / amount_mean_60d - 1.0
    amount_shock_20d = amount / amount_mean_20d - 1.0

    rolling_high_60d = close.rolling(60, min_periods=30).max()
    breakout_60d = close / rolling_high_60d - 1.0

    medium_momentum_ex_recent = ret_60d - ret_5d

    return {
        "pv_momentum_quality_60d": (
            _cs_zscore(medium_momentum_ex_recent)
            + 0.50 * _cs_zscore(amount_trend_20_60)
            - 0.50 * _cs_zscore(volatility_20d)
        ),
        "pv_reversal_after_amount_shock_5d": (
            -_cs_zscore(ret_5d)
            + 0.30 * _cs_zscore(amount_shock_20d)
            - 0.30 * _cs_zscore(volatility_20d)
        ),
        "pv_breakout_efficiency_60d": (
            _cs_zscore(breakout_60d)
            + 0.50 * _cs_zscore(ret_20d)
            - 0.70 * _cs_zscore(volatility_20d)
        ),
    }
