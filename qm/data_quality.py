"""Deterministic data-quality contracts for market-data ingestion."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal

import pandas as pd

DAILY_BAR_KEY = ("date", "asset")
DAILY_BAR_PRICES = ("open", "high", "low", "close")
DAILY_BAR_REQUIRED = DAILY_BAR_KEY + DAILY_BAR_PRICES


class DataQualityError(ValueError):
    """Raised when a frame violates a strict market-data contract."""

    def __init__(self, message: str, report: DailyBarQualityReport | None = None):
        super().__init__(message)
        self.report = report


@dataclass(frozen=True)
class DailyBarQualityPolicy:
    """Controls deterministic cleanup at the bronze daily-bar boundary."""

    duplicate_keep: Literal["first", "last"] = "last"
    reject_missing_keys: bool = True
    reject_missing_prices: bool = True
    reject_invalid_ohlc: bool = True


@dataclass(frozen=True)
class DailyBarQualityReport:
    input_rows: int
    output_rows: int
    duplicate_rows_removed: int
    missing_key_rows: int
    missing_price_rows: int
    invalid_ohlc_rows: int
    was_out_of_order: bool

    def to_dict(self) -> dict[str, int | bool]:
        return asdict(self)


def _assert_required_columns(frame: pd.DataFrame) -> None:
    missing = [column for column in DAILY_BAR_REQUIRED if column not in frame.columns]
    if missing:
        raise DataQualityError(f"Daily bars are missing required columns: {', '.join(missing)}")


def _invalid_ohlc_mask(frame: pd.DataFrame) -> pd.Series:
    prices = frame[list(DAILY_BAR_PRICES)]
    complete = prices.notna().all(axis=1)
    positive = (prices > 0).all(axis=1)
    envelope = (
        (frame["high"] >= frame[["open", "close", "low"]].max(axis=1))
        & (frame["low"] <= frame[["open", "close", "high"]].min(axis=1))
    )
    return complete & (~positive | ~envelope)


def normalize_daily_bars(
    frame: pd.DataFrame,
    policy: DailyBarQualityPolicy | None = None,
) -> tuple[pd.DataFrame, DailyBarQualityReport]:
    """Normalize daily bars and return an auditable quality report.

    The operation is deterministic: timestamps are normalized, incomplete
    keys are rejected or removed, duplicate keys use an explicit keep rule,
    and output ordering is stable by ``date, asset``.
    """

    policy = policy or DailyBarQualityPolicy()
    _assert_required_columns(frame)
    normalized = frame.copy()
    normalized["date"] = pd.to_datetime(normalized["date"], errors="coerce").dt.normalize()
    normalized["asset"] = normalized["asset"].astype("string").str.strip()
    normalized.loc[normalized["asset"] == "", "asset"] = pd.NA

    comparable_keys = normalized[list(DAILY_BAR_KEY)]
    ordered_keys = comparable_keys.sort_values(list(DAILY_BAR_KEY), kind="mergesort").reset_index(drop=True)
    was_out_of_order = not comparable_keys.reset_index(drop=True).equals(ordered_keys)

    missing_key_mask = normalized[list(DAILY_BAR_KEY)].isna().any(axis=1)
    missing_price_mask = normalized[list(DAILY_BAR_PRICES)].isna().any(axis=1)
    invalid_ohlc_mask = _invalid_ohlc_mask(normalized)

    cleaned = normalized.loc[~missing_key_mask].copy()
    dedupe_order = [*DAILY_BAR_KEY]
    if "ingested_at" in cleaned:
        cleaned["ingested_at"] = pd.to_datetime(cleaned["ingested_at"], errors="coerce")
        dedupe_order.append("ingested_at")
    cleaned = cleaned.sort_values(dedupe_order, kind="mergesort")
    duplicate_mask = cleaned.duplicated(list(DAILY_BAR_KEY), keep=policy.duplicate_keep)
    duplicate_rows_removed = int(duplicate_mask.sum())
    cleaned = cleaned.loc[~duplicate_mask]
    cleaned = cleaned.sort_values(list(DAILY_BAR_KEY), kind="mergesort").reset_index(drop=True)

    report = DailyBarQualityReport(
        input_rows=len(frame),
        output_rows=len(cleaned),
        duplicate_rows_removed=duplicate_rows_removed,
        missing_key_rows=int(missing_key_mask.sum()),
        missing_price_rows=int(missing_price_mask.sum()),
        invalid_ohlc_rows=int(invalid_ohlc_mask.sum()),
        was_out_of_order=was_out_of_order,
    )
    violations = []
    if policy.reject_missing_keys and missing_key_mask.any():
        violations.append(f"missing keys={int(missing_key_mask.sum())}")
    if policy.reject_missing_prices and missing_price_mask.any():
        violations.append(f"missing prices={int(missing_price_mask.sum())}")
    if policy.reject_invalid_ohlc and invalid_ohlc_mask.any():
        violations.append(f"invalid OHLC={int(invalid_ohlc_mask.sum())}")
    if violations:
        raise DataQualityError(
            "Daily-bar quality contract failed: " + ", ".join(violations),
            report=report,
        )
    return cleaned, report
