import json
from pathlib import Path

from qm.cli import main


def test_sample_and_bars_commands(tmp_path: Path, capsys) -> None:
    root = tmp_path / "sample"

    assert main(["sample", "--root", str(root), "--periods", "40", "--assets", "10"]) == 0
    sample = json.loads(capsys.readouterr().out)
    assert sample["bar_rows"] == 400

    assert (
        main(
            [
                "bars",
                "--root",
                str(root),
                "--start",
                sample["start"],
                "--end",
                sample["end"],
                "--fields",
                "close,volume",
                "--limit",
                "3",
            ]
        )
        == 0
    )
    bars = json.loads(capsys.readouterr().out)
    assert bars["rows"] == 3
    assert set(bars["data"][0]) == {"date", "asset", "close", "volume"}


def test_backtest_command(tmp_path: Path, capsys) -> None:
    root = tmp_path / "sample"
    main(["sample", "--root", str(root), "--periods", "70", "--assets", "12"])
    capsys.readouterr()

    assert (
        main(
            [
                "backtest",
                "--root",
                str(root),
                "--start",
                "2024-01-16",
                "--end",
                "2024-03-19",
            ]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["days"] > 30
    assert payload["summary"]["total_cost"] > 0
