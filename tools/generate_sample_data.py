"""Generate deterministic public market data for demos and API smoke tests."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict

from qm.sample_data import generate_sample_lake


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="data/sample_lake")
    parser.add_argument("--start", default="2024-01-02")
    parser.add_argument("--periods", type=int, default=130)
    parser.add_argument("--assets", type=int, default=20)
    parser.add_argument("--seed", type=int, default=7)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    summary = generate_sample_lake(
        args.root,
        start=args.start,
        periods=args.periods,
        assets=args.assets,
        seed=args.seed,
    )
    payload = asdict(summary)
    payload["root"] = str(payload["root"])
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()

