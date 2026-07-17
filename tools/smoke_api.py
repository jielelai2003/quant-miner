"""Run an end-to-end API backtest against the generated public sample lake."""

from __future__ import annotations

import argparse
import json

from fastapi.testclient import TestClient

from qm.service import create_app


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="data/sample_lake")
    parser.add_argument("--start", default="2024-02-01")
    parser.add_argument("--end", default="2024-06-21")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    client = TestClient(create_app(args.root))
    submission = client.post(
        "/v1/backtests",
        json={
            "start": args.start,
            "end": args.end,
            "factor": "momentum_5d",
            "quantile": 0.2,
            "cost_bps": 5.0,
        },
    )
    submission.raise_for_status()
    job = client.get(submission.json()["status_url"])
    job.raise_for_status()
    payload = job.json()
    if payload["status"] != "completed":
        raise RuntimeError(f"Backtest smoke test failed: {payload}")
    print(
        json.dumps(
            {
                "submit_status": submission.status_code,
                "job_status": payload["status"],
                "days": payload["result"]["summary"]["days"],
                "total_cost": payload["result"]["summary"]["total_cost"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

