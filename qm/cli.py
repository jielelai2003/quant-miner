"""Unified command-line interface for Quant Miner's public workflows."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from qm.backtest_service import run_price_factor_backtest
from qm.duckdb_store import DuckDBDataStore
from qm.execution import cpp_available
from qm.research.quality import daily_quality_report
from qm.sample_data import generate_sample_lake


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="qm", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    sample = commands.add_parser("sample", help="Generate the deterministic public data lake.")
    sample.add_argument("--root", default="data/sample_lake")
    sample.add_argument("--periods", type=int, default=130)
    sample.add_argument("--assets", type=int, default=20)
    sample.add_argument("--seed", type=int, default=7)

    bars = commands.add_parser("bars", help="Query adjusted daily bars through DuckDB.")
    bars.add_argument("--root", default="data/sample_lake")
    bars.add_argument("--start", required=True)
    bars.add_argument("--end", required=True)
    bars.add_argument("--fields", default="open,high,low,close,volume,amount")
    bars.add_argument("--limit", type=int, default=100)
    bars.add_argument("--unadjusted", action="store_true")

    backtest = commands.add_parser("backtest", help="Run a synchronous price-factor backtest.")
    backtest.add_argument("--root", default="data/sample_lake")
    backtest.add_argument("--start", required=True)
    backtest.add_argument("--end", required=True)
    backtest.add_argument("--factor", choices=["momentum_5d", "reversal_5d"], default="momentum_5d")
    backtest.add_argument("--quantile", type=float, default=0.2)
    backtest.add_argument("--cost-bps", type=float, default=5.0)

    quality = commands.add_parser("quality", help="Write daily data-quality report tables.")
    quality.add_argument("--root", default="data/lake")
    quality.add_argument("--start", required=True)
    quality.add_argument("--end", required=True)
    quality.add_argument("--out-dir", default="data/lake/gold/data_quality")

    serve = commands.add_parser("serve", help="Run the FastAPI service.")
    serve.add_argument("--host", default="0.0.0.0")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--data-root", default="data/sample_lake")

    commands.add_parser("cpp-status", help="Report whether the compiled execution kernel is available.")
    return parser


def _print(payload: object) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False))


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "sample":
        summary = generate_sample_lake(
            args.root,
            periods=args.periods,
            assets=args.assets,
            seed=args.seed,
        )
        _print(
            {
                "root": str(summary.root),
                "start": summary.start,
                "end": summary.end,
                "assets": summary.assets,
                "trading_days": summary.trading_days,
                "bar_rows": summary.bar_rows,
            }
        )
        return 0

    if args.command == "bars":
        fields = [field.strip() for field in args.fields.split(",") if field.strip()]
        frame = DuckDBDataStore(Path(args.root)).query_daily_bars(
            args.start,
            args.end,
            fields=fields,
            adjusted=not args.unadjusted,
            limit=args.limit,
        )
        _print(
            {
                "rows": len(frame),
                "data": json.loads(frame.to_json(orient="records", date_format="iso")),
            }
        )
        return 0

    if args.command == "backtest":
        result = run_price_factor_backtest(
            DuckDBDataStore(Path(args.root)),
            start=args.start,
            end=args.end,
            factor=args.factor,
            quantile=args.quantile,
            cost_bps=args.cost_bps,
        )
        _print(result)
        return 0

    if args.command == "quality":
        report = daily_quality_report(DuckDBDataStore(Path(args.root)), args.start, args.end)
        out_dir = Path(args.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        for name, frame in report.items():
            frame.to_parquet(out_dir / f"{name}.parquet", index=False)
        _print(
            {
                "out_dir": str(out_dir),
                "tables": {name: len(frame) for name, frame in report.items()},
            }
        )
        return 0

    if args.command == "serve":
        import uvicorn

        from qm.service import create_app

        uvicorn.run(create_app(args.data_root), host=args.host, port=args.port)
        return 0

    if args.command == "cpp-status":
        available = cpp_available()
        _print({"cpp_available": available})
        return 0 if available else 1

    raise AssertionError(f"Unhandled command: {args.command}")


if __name__ == "__main__":
    raise SystemExit(main())
