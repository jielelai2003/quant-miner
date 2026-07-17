"""Example custom daily cross-sectional factors.

Researchers can copy this file, rename the factors, and edit only the formula
part inside `build_factors`.
"""

from __future__ import annotations


VERSION = "my_alpha_v1"


def build_factors(store, start: str, end: str):
    warmup = store.previous_trading_day(start, 80).strftime("%Y-%m-%d")

    close = store.close_matrix(warmup, end, adjusted=True)
    bars = store.daily_bars(warmup, end, fields=["amount"], adjusted=True)
    amount = bars.pivot(index="date", columns="asset", values="amount").sort_index()

    ret_20d = close.pct_change(20, fill_method=None)
    ret_5d = close.pct_change(5, fill_method=None)
    amount_shock = amount / amount.rolling(20, min_periods=10).mean() - 1.0

    return {
        "my_momentum_20d": ret_20d,
        "my_momentum_20d_ex_5d": ret_20d - ret_5d,
        "my_amount_shock_20d": amount_shock,
    }