from pathlib import Path

from qm.backtest_service import build_price_factor, run_price_factor_backtest
from qm.duckdb_store import DuckDBDataStore
from qm.sample_data import generate_sample_lake


def test_sample_lake_is_deterministic(tmp_path: Path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    first_summary = generate_sample_lake(first, periods=40, assets=10, seed=11)
    second_summary = generate_sample_lake(second, periods=40, assets=10, seed=11)
    first_bars = DuckDBDataStore(first).daily_bars(first_summary.start, first_summary.end, fields=["close"])
    second_bars = DuckDBDataStore(second).daily_bars(second_summary.start, second_summary.end, fields=["close"])
    unadjusted = DuckDBDataStore(first).daily_bars(
        first_summary.start,
        first_summary.end,
        fields=["close"],
        adjusted=False,
    )

    assert first_summary.bar_rows == 400
    assert first_bars.equals(second_bars)
    assert first_bars.equals(unadjusted)


def test_price_factor_uses_five_day_warmup(tmp_path: Path) -> None:
    summary = generate_sample_lake(tmp_path, periods=50, assets=10)
    store = DuckDBDataStore(tmp_path)
    calendar = store.trading_calendar()
    start = calendar.loc[10, "date"].date().isoformat()
    end = calendar.loc[20, "date"].date().isoformat()

    factors = build_price_factor(store, start, end, "momentum_5d")

    assert factors["date"].min().date().isoformat() == start
    assert factors["date"].max().date().isoformat() == end
    assert factors.groupby("date")["asset"].nunique().min() == summary.assets
    assert (factors["asof_date"] == factors["date"]).all()


def test_price_factor_backtest_returns_cost_and_drawdown(tmp_path: Path) -> None:
    generate_sample_lake(tmp_path, periods=70, assets=12)
    store = DuckDBDataStore(tmp_path)
    calendar = store.trading_calendar()
    start = calendar.loc[10, "date"].date().isoformat()
    end = calendar.loc[55, "date"].date().isoformat()

    payload = run_price_factor_backtest(
        store,
        start=start,
        end=end,
        factor="momentum_5d",
        quantile=0.2,
        cost_bps=5.0,
    )

    assert payload["summary"]["days"] > 30
    assert payload["summary"]["total_cost"] > 0
    assert len(payload["daily_returns"]) == payload["summary"]["days"]
    assert len(payload["drawdown"]) == payload["summary"]["days"]
