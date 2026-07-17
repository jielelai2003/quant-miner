"""PyArrow schema definitions for the Quant Miner data lake."""

from __future__ import annotations

try:
    import pyarrow as pa
except ImportError as exc:  # pragma: no cover
    raise ImportError("qm.data_lake.schema requires pyarrow. Install it with `pip install pyarrow`.") from exc


DAILY_BAR_SCHEMA = pa.schema(
    [
        ("date", pa.date32()),
        ("asset", pa.string()),
        ("open", pa.float64()),
        ("high", pa.float64()),
        ("low", pa.float64()),
        ("close", pa.float64()),
        ("volume", pa.float64()),
        ("amount", pa.float64()),
        ("vwap", pa.float64()),
        ("pre_close", pa.float64()),
        ("adj_factor", pa.float64()),
        ("is_suspended", pa.bool_()),
        ("source", pa.string()),
        ("ingested_at", pa.timestamp("us")),
    ]
)

FACTOR_SCHEMA = pa.schema(
    [
        ("date", pa.date32()),
        ("asset", pa.string()),
        ("factor", pa.string()),
        ("value", pa.float64()),
        ("asof_date", pa.date32()),
        ("version", pa.string()),
        ("created_at", pa.timestamp("us")),
    ]
)

LABEL_SCHEMA = pa.schema(
    [
        ("date", pa.date32()),
        ("asset", pa.string()),
        ("label", pa.string()),
        ("value", pa.float64()),
        ("horizon", pa.int32()),
        ("created_at", pa.timestamp("us")),
    ]
)

UNIVERSE_SCHEMA = pa.schema(
    [
        ("date", pa.date32()),
        ("asset", pa.string()),
        ("universe", pa.string()),
        ("in_universe", pa.bool_()),
        ("reason", pa.string()),
        ("created_at", pa.timestamp("us")),
    ]
)

SYMBOL_SCHEMA = pa.schema(
    [
        ("asset", pa.string()),
        ("exchange", pa.string()),
        ("name", pa.string()),
        ("asset_class", pa.string()),
        ("list_date", pa.date32()),
        ("delist_date", pa.date32()),
        ("status", pa.string()),
        ("updated_at", pa.timestamp("us")),
    ]
)

TRADING_CALENDAR_SCHEMA = pa.schema(
    [
        ("date", pa.date32()),
        ("market", pa.string()),
        ("is_trading_day", pa.bool_()),
        ("previous_trading_day", pa.date32()),
        ("next_trading_day", pa.date32()),
    ]
)

ADJUSTMENT_FACTOR_SCHEMA = pa.schema(
    [
        ("date", pa.date32()),
        ("asset", pa.string()),
        ("adj_factor", pa.float64()),
        ("source", pa.string()),
        ("updated_at", pa.timestamp("us")),
    ]
)

INGESTION_LOG_SCHEMA = pa.schema(
    [
        ("run_id", pa.string()),
        ("vendor", pa.string()),
        ("dataset", pa.string()),
        ("market", pa.string()),
        ("start_date", pa.date32()),
        ("end_date", pa.date32()),
        ("layer", pa.string()),
        ("path", pa.string()),
        ("input_row_count", pa.int64()),
        ("row_count", pa.int64()),
        ("status", pa.string()),
        ("checksum", pa.string()),
        ("message", pa.string()),
        ("duplicate_rows_removed", pa.int64()),
        ("missing_key_rows", pa.int64()),
        ("missing_price_rows", pa.int64()),
        ("invalid_ohlc_rows", pa.int64()),
        ("was_out_of_order", pa.bool_()),
        ("created_at", pa.timestamp("us")),
    ]
)
