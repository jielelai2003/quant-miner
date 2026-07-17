from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from qm.research.custom_factors import (
    FACTOR_COLUMNS,
    build_custom_factors,
    normalize_factor_frame,
    normalize_factor_output,
    wide_to_factor_frame,
)


def _wide() -> pd.DataFrame:
    return pd.DataFrame(
        [[1.0, 2.0], [3.0, 4.0]],
        index=pd.to_datetime(["2024-01-02", "2024-01-03"]),
        columns=["000001.SZ", "000002.SZ"],
    )


def test_wide_factor_output_uses_standard_schema_and_asof_date() -> None:
    result = wide_to_factor_frame(_wide(), "alpha", "v2")

    assert list(result.columns) == FACTOR_COLUMNS
    assert len(result) == 4
    assert set(result["factor"]) == {"alpha"}
    assert set(result["version"]) == {"v2"}
    assert (result["asof_date"] == result["date"]).all()


def test_long_factor_output_preserves_explicit_provenance() -> None:
    frame = pd.DataFrame(
        {
            "date": ["2024-01-03", "2024-01-02"],
            "asset": ["B", "A"],
            "factor": ["named", "named"],
            "value": [2.0, 1.0],
            "asof_date": ["2024-01-04", "2024-01-03"],
            "version": ["source_v1", "source_v1"],
        }
    )

    result = normalize_factor_frame(frame, "ignored")

    assert result["asset"].tolist() == ["A", "B"]
    assert set(result["factor"]) == {"named"}
    assert set(result["version"]) == {"source_v1"}
    assert pd.api.types.is_datetime64_any_dtype(result["asof_date"])


def test_series_and_dict_outputs_are_supported() -> None:
    index = pd.MultiIndex.from_product(
        [pd.to_datetime(["2024-01-02"]), ["A", "B"]],
        names=["date", "asset"],
    )
    series = pd.Series([1.0, 2.0], index=index, name="series_alpha")

    result = normalize_factor_output({"left": series, "right": _wide()}, "fallback", "v3")

    assert set(result["factor"]) == {"series_alpha", "right"}
    assert set(result["version"]) == {"v3"}


def test_invalid_custom_outputs_have_actionable_errors() -> None:
    with pytest.raises(ValueError, match="MultiIndex"):
        normalize_factor_output(pd.Series([1.0, 2.0]), "alpha")
    with pytest.raises(TypeError, match="DataFrame, Series, or dict"):
        normalize_factor_output([1.0, 2.0], "alpha")


def test_empty_outputs_return_stable_schema() -> None:
    assert list(normalize_factor_output({}, "alpha").columns) == FACTOR_COLUMNS
    assert list(normalize_factor_frame(pd.DataFrame(), "alpha").columns) == FACTOR_COLUMNS


def test_build_custom_factors_loads_module_and_clips_date_range(tmp_path: Path) -> None:
    module = tmp_path / "custom_alpha.py"
    module.write_text(
        "\n".join(
            [
                "import pandas as pd",
                "VERSION = 'module_v2'",
                "FACTOR_NAME = 'module_alpha'",
                "def build_factor(store, start, end):",
                "    return pd.DataFrame({",
                "        'date': ['2024-01-01', '2024-01-02', '2024-01-04'],",
                "        'asset': ['A', 'A', 'A'],",
                "        'value': [0.0, 1.0, 2.0],",
                "    })",
            ]
        ),
        encoding="utf-8",
    )

    result = build_custom_factors(object(), module, "2024-01-02", "2024-01-03")

    assert len(result) == 1
    assert result.loc[0, "value"] == 1.0
    assert result.loc[0, "factor"] == "module_alpha"
    assert result.loc[0, "version"] == "module_v2"


def test_positional_builder_and_missing_builder_paths(tmp_path: Path) -> None:
    positional = tmp_path / "positional.py"
    positional.write_text(
        "\n".join(
            [
                "import pandas as pd",
                "def build_factor(*args):",
                "    return pd.DataFrame([[1.0]],",
                "        index=pd.to_datetime(['2024-01-02']), columns=['A'])",
            ]
        ),
        encoding="utf-8",
    )
    missing = tmp_path / "missing.py"
    missing.write_text("VALUE = 1\n", encoding="utf-8")

    result = build_custom_factors(object(), positional, "2024-01-02", "2024-01-02")
    assert result.loc[0, "factor"] == "positional"
    with pytest.raises(AttributeError, match="build_factors"):
        build_custom_factors(object(), missing, "2024-01-02", "2024-01-02")


def test_missing_module_path_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        build_custom_factors(object(), tmp_path / "not_there.py", "2024-01-01", "2024-01-02")

