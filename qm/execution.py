"""Reference execution kernel and optional C++ acceleration boundary."""

from __future__ import annotations

import importlib
import os
from typing import TypedDict

import numpy as np
import numpy.typing as npt

UNFILLED = 0
PARTIAL = 1
FILLED = 2
_DLL_DIRECTORY_HANDLES: list[object] = []


class ExecutionResult(TypedDict):
    filled_quantity: npt.NDArray[np.float64]
    fill_price: npt.NDArray[np.float64]
    fee: npt.NDArray[np.float64]
    cash_after: npt.NDArray[np.float64]
    position_after: npt.NDArray[np.float64]
    status: npt.NDArray[np.int8]
    final_cash: float
    final_positions: dict[int, float]


def _inputs(
    asset_id: npt.ArrayLike,
    side: npt.ArrayLike,
    quantity: npt.ArrayLike,
    limit_price: npt.ArrayLike,
    market_price: npt.ArrayLike,
    available_quantity: npt.ArrayLike,
) -> tuple[
    npt.NDArray[np.int32],
    npt.NDArray[np.int8],
    npt.NDArray[np.float64],
    npt.NDArray[np.float64],
    npt.NDArray[np.float64],
    npt.NDArray[np.float64],
]:
    arrays = (
        np.ascontiguousarray(asset_id, dtype=np.int32),
        np.ascontiguousarray(side, dtype=np.int8),
        np.ascontiguousarray(quantity, dtype=np.float64),
        np.ascontiguousarray(limit_price, dtype=np.float64),
        np.ascontiguousarray(market_price, dtype=np.float64),
        np.ascontiguousarray(available_quantity, dtype=np.float64),
    )
    sizes = {len(array) for array in arrays}
    if len(sizes) != 1:
        raise ValueError("All event arrays must have equal length")
    return arrays


def execute_events_python(
    asset_id: npt.ArrayLike,
    side: npt.ArrayLike,
    quantity: npt.ArrayLike,
    limit_price: npt.ArrayLike,
    market_price: npt.ArrayLike,
    available_quantity: npt.ArrayLike,
    *,
    initial_cash: float = 1_000_000.0,
    fee_bps: float = 0.0,
) -> ExecutionResult:
    """Execute deterministic market/limit events with partial-fill support."""

    assets, sides, quantities, limits, markets, available = _inputs(
        asset_id,
        side,
        quantity,
        limit_price,
        market_price,
        available_quantity,
    )
    if fee_bps < 0:
        raise ValueError("fee_bps must be non-negative")

    size = len(assets)
    filled_quantity = np.zeros(size, dtype=np.float64)
    fill_price = np.zeros(size, dtype=np.float64)
    fee = np.zeros(size, dtype=np.float64)
    cash_after = np.zeros(size, dtype=np.float64)
    position_after = np.zeros(size, dtype=np.float64)
    statuses = np.zeros(size, dtype=np.int8)
    cash = float(initial_cash)
    positions: dict[int, float] = {}

    for index in range(size):
        event_side = int(sides[index])
        event_quantity = float(quantities[index])
        event_market = float(markets[index])
        event_available = float(available[index])
        event_limit = float(limits[index])
        if event_side not in (-1, 1):
            raise ValueError(f"side must be +1 or -1 at event {index}")
        if event_quantity <= 0 or event_market <= 0 or event_available < 0 or event_limit < 0:
            raise ValueError(f"invalid quantity or price at event {index}")

        crosses = event_limit == 0 or (event_side == 1 and event_market <= event_limit)
        crosses = crosses or (event_side == -1 and event_market >= event_limit)
        fill = min(event_quantity, event_available) if crosses else 0.0
        event_fee = fill * event_market * fee_bps / 10_000.0
        asset = int(assets[index])
        position = positions.get(asset, 0.0) + event_side * fill
        positions[asset] = position
        cash -= event_side * fill * event_market + event_fee

        filled_quantity[index] = fill
        fill_price[index] = event_market if fill else 0.0
        fee[index] = event_fee
        cash_after[index] = cash
        position_after[index] = position
        statuses[index] = FILLED if fill == event_quantity else PARTIAL if fill > 0 else UNFILLED

    return {
        "filled_quantity": filled_quantity,
        "fill_price": fill_price,
        "fee": fee,
        "cash_after": cash_after,
        "position_after": position_after,
        "status": statuses,
        "final_cash": cash,
        "final_positions": positions,
    }


def cpp_available() -> bool:
    try:
        _load_cpp_module()
    except ImportError:
        return False
    return True


def _load_cpp_module():
    dll_directory = os.getenv("QM_CPP_DLL_DIR")
    if dll_directory and hasattr(os, "add_dll_directory") and not _DLL_DIRECTORY_HANDLES:
        _DLL_DIRECTORY_HANDLES.append(os.add_dll_directory(dll_directory))
    try:
        return importlib.import_module("qm._execution_cpp")
    except ImportError:
        return importlib.import_module("_execution_cpp")


def execute_events_cpp(
    asset_id: npt.ArrayLike,
    side: npt.ArrayLike,
    quantity: npt.ArrayLike,
    limit_price: npt.ArrayLike,
    market_price: npt.ArrayLike,
    available_quantity: npt.ArrayLike,
    *,
    initial_cash: float = 1_000_000.0,
    fee_bps: float = 0.0,
) -> ExecutionResult:
    """Execute events through the optional C++ module."""

    try:
        module = _load_cpp_module()
    except ImportError as exc:
        raise RuntimeError(
            "The optional C++ execution module is not built. Follow docs/cpp_execution.md."
        ) from exc
    arrays = _inputs(asset_id, side, quantity, limit_price, market_price, available_quantity)
    return module.execute_events(*arrays, initial_cash, fee_bps)
