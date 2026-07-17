"""Load and normalize researcher-authored factor modules."""

from __future__ import annotations

import importlib.util
import inspect
from pathlib import Path
from types import ModuleType
from typing import Any

import pandas as pd

from qm.data_store import DataStore

FACTOR_COLUMNS = ["date", "asset", "factor", "value", "asof_date", "version"]


def wide_to_factor_frame(wide: pd.DataFrame, factor: str, version: str = "custom_v1") -> pd.DataFrame:
    """Convert a date-by-asset wide factor matrix to the standard long schema."""

    if wide.empty:
        return pd.DataFrame(columns=FACTOR_COLUMNS)
    frame = (
        wide.sort_index()
        .stack(future_stack=True)
        .rename("value")
        .reset_index()
        .rename(columns={"level_0": "date", "level_1": "asset"})
    )
    frame["factor"] = factor
    frame["date"] = pd.to_datetime(frame["date"])
    frame["asof_date"] = frame["date"]
    frame["version"] = version
    return frame[FACTOR_COLUMNS]


def normalize_factor_frame(frame: pd.DataFrame, default_factor: str, version: str = "custom_v1") -> pd.DataFrame:
    """Normalize long or wide factor output to the project factor schema."""

    if frame.empty:
        return pd.DataFrame(columns=FACTOR_COLUMNS)
    if {"date", "asset", "value"}.issubset(frame.columns):
        out = frame.copy()
        if "factor" not in out:
            out["factor"] = default_factor
        out["date"] = pd.to_datetime(out["date"])
        if "asof_date" not in out:
            out["asof_date"] = out["date"]
        else:
            out["asof_date"] = pd.to_datetime(out["asof_date"])
        if "version" not in out:
            out["version"] = version
        return out[FACTOR_COLUMNS].sort_values(["factor", "date", "asset"]).reset_index(drop=True)
    return wide_to_factor_frame(frame, default_factor, version)


def normalize_factor_output(output: Any, default_factor: str, version: str = "custom_v1") -> pd.DataFrame:
    """Accept DataFrame, Series, or dict outputs from a custom factor module."""

    if isinstance(output, pd.Series):
        if not isinstance(output.index, pd.MultiIndex) or len(output.index.names) != 2:
            raise ValueError("Series output must use a MultiIndex of date and asset.")
        name = output.name or default_factor
        frame = output.rename("value").reset_index()
        frame.columns = ["date", "asset", "value"]
        return normalize_factor_frame(frame, name, version)
    if isinstance(output, pd.DataFrame):
        return normalize_factor_frame(output, default_factor, version)
    if isinstance(output, dict):
        frames = [normalize_factor_output(value, str(name), version) for name, value in output.items()]
        if not frames:
            return pd.DataFrame(columns=FACTOR_COLUMNS)
        return pd.concat(frames, ignore_index=True).sort_values(["factor", "date", "asset"]).reset_index(drop=True)
    raise TypeError("Custom factor output must be a pandas DataFrame, Series, or dict.")


def load_factor_module(path: str | Path) -> ModuleType:
    """Load a Python factor module from a file path."""

    module_path = Path(path)
    if not module_path.exists():
        raise FileNotFoundError(module_path)
    spec = importlib.util.spec_from_file_location(module_path.stem, module_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load factor module: {module_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _call_builder(builder: Any, store: DataStore, start: str, end: str) -> Any:
    signature = inspect.signature(builder)
    kwargs = {}
    if "store" in signature.parameters:
        kwargs["store"] = store
    if "start" in signature.parameters:
        kwargs["start"] = start
    if "end" in signature.parameters:
        kwargs["end"] = end
    if kwargs:
        return builder(**kwargs)
    return builder(store, start, end)


def build_custom_factors(store: DataStore, module_path: str | Path, start: str, end: str) -> pd.DataFrame:
    """Build factors from a researcher-authored module.

    The module should define `build_factors(store, start, end)` or
    `build_factor(store, start, end)`.
    """

    module = load_factor_module(module_path)
    builder = getattr(module, "build_factors", None) or getattr(module, "build_factor", None)
    if builder is None:
        raise AttributeError("Custom factor module must define build_factors() or build_factor().")
    version = getattr(module, "VERSION", "custom_v1")
    default_factor = getattr(module, "FACTOR_NAME", Path(module_path).stem)
    result = normalize_factor_output(_call_builder(builder, store, start, end), default_factor, version)
    start_ts = pd.Timestamp(start)
    end_ts = pd.Timestamp(end)
    result = result[(result["date"] >= start_ts) & (result["date"] <= end_ts)]
    return result.sort_values(["factor", "date", "asset"]).reset_index(drop=True)
