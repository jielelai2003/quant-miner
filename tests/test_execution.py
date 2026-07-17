import numpy as np
import pytest

from qm.execution import (
    FILLED,
    PARTIAL,
    UNFILLED,
    cpp_available,
    execute_events_cpp,
    execute_events_python,
)


def _events() -> tuple[np.ndarray, ...]:
    return (
        np.array([1, 1, 2], dtype=np.int32),
        np.array([1, -1, 1], dtype=np.int8),
        np.array([10.0, 8.0, 4.0]),
        np.array([0.0, 101.0, 99.0]),
        np.array([100.0, 102.0, 100.0]),
        np.array([10.0, 3.0, 4.0]),
    )


def test_python_execution_market_partial_and_non_crossing_limit() -> None:
    result = execute_events_python(*_events(), initial_cash=10_000.0, fee_bps=5.0)

    assert result["status"].tolist() == [FILLED, PARTIAL, UNFILLED]
    assert result["filled_quantity"].tolist() == [10.0, 3.0, 0.0]
    assert result["final_positions"] == {1: 7.0, 2: 0.0}
    assert result["final_cash"] == pytest.approx(9_305.347)


@pytest.mark.parametrize(
    "event_index",
    [0, 1, 2, 3, 4, 5],
)
def test_python_execution_requires_equal_array_lengths(event_index: int) -> None:
    events = list(_events())
    events[event_index] = events[event_index][:-1]

    with pytest.raises(ValueError, match="equal length"):
        execute_events_python(*events)


def test_python_execution_rejects_invalid_side() -> None:
    events = list(_events())
    events[1] = np.array([0, -1, 1], dtype=np.int8)

    with pytest.raises(ValueError, match="side"):
        execute_events_python(*events)


@pytest.mark.skipif(not cpp_available(), reason="optional C++ module is not built")
def test_cpp_matches_python_golden_result() -> None:
    python_result = execute_events_python(*_events(), initial_cash=10_000.0, fee_bps=5.0)
    cpp_result = execute_events_cpp(*_events(), initial_cash=10_000.0, fee_bps=5.0)

    for key in ["filled_quantity", "fill_price", "fee", "cash_after", "position_after"]:
        np.testing.assert_allclose(cpp_result[key], python_result[key], rtol=0.0, atol=1e-12)
    np.testing.assert_array_equal(cpp_result["status"], python_result["status"])
    assert cpp_result["final_cash"] == pytest.approx(python_result["final_cash"])
    assert cpp_result["final_positions"] == python_result["final_positions"]

