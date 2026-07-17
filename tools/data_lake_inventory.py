"""Record reproducible file and byte counts for a local data lake."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="data/lake")
    parser.add_argument("--out", default="benchmarks/results/data_lake_inventory.json")
    return parser.parse_args()


def _size(path: Path) -> tuple[int, int]:
    files = [candidate for candidate in path.rglob("*") if candidate.is_file()] if path.exists() else []
    return len(files), sum(candidate.stat().st_size for candidate in files)


def main() -> None:
    args = parse_args()
    root = Path(args.root)
    layers = {}
    total_files = 0
    total_bytes = 0
    for name in ["raw", "bronze", "silver", "gold", "metadata"]:
        file_count, byte_count = _size(root / name)
        total_files += file_count
        total_bytes += byte_count
        layers[name] = {
            "files": file_count,
            "bytes": byte_count,
            "decimal_gb": round(byte_count / 1_000_000_000, 4),
            "gib": round(byte_count / (1024**3), 4),
        }
    payload = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "root": str(root),
        "total": {
            "files": total_files,
            "bytes": total_bytes,
            "decimal_gb": round(total_bytes / 1_000_000_000, 4),
            "gib": round(total_bytes / (1024**3), 4),
        },
        "layers": layers,
        "scope": "all regular files below raw/bronze/silver/gold/metadata; row counts are benchmark-specific",
    }
    output = Path(args.out)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

