from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LakeLayout:
    """Centralized path builder for the local Parquet data lake."""

    root: Path = Path("data/lake")

    def raw(self, vendor: str, dataset: str, market: str, year: int) -> Path:
        return self.root / "raw" / f"vendor={vendor}" / f"dataset={dataset}" / f"market={market}" / f"year={year:04d}"

    def bronze_daily_bar(
        self,
        year: int,
        month: int,
        market: str = "cn",
        asset_class: str = "equity",
    ) -> Path:
        return (
            self.root
            / "bronze"
            / f"asset_class={asset_class}"
            / f"market={market}"
            / "dataset=daily_bar"
            / f"year={year:04d}"
            / f"month={month:02d}"
        )

    def silver_daily_bar(
        self,
        year: int,
        month: int,
        market: str = "cn",
        asset_class: str = "equity",
        adj: str = "forward",
    ) -> Path:
        return (
            self.root
            / "silver"
            / f"asset_class={asset_class}"
            / f"market={market}"
            / "dataset=daily_bar_adjusted"
            / f"adj={adj}"
            / f"year={year:04d}"
            / f"month={month:02d}"
        )

    def factor(
        self,
        factor: str,
        year: int,
        month: int,
        market: str = "cn",
        asset_class: str = "equity",
        freq: str = "1d",
    ) -> Path:
        return (
            self.root
            / "gold"
            / "factors"
            / f"asset_class={asset_class}"
            / f"market={market}"
            / f"freq={freq}"
            / f"factor={factor}"
            / f"year={year:04d}"
            / f"month={month:02d}"
        )

    def label(
        self,
        label: str,
        year: int,
        month: int,
        market: str = "cn",
        asset_class: str = "equity",
        freq: str = "1d",
    ) -> Path:
        return (
            self.root
            / "gold"
            / "labels"
            / f"asset_class={asset_class}"
            / f"market={market}"
            / f"freq={freq}"
            / f"label={label}"
            / f"year={year:04d}"
            / f"month={month:02d}"
        )

    def universe(self, universe: str, year: int, market: str = "cn") -> Path:
        return self.root / "gold" / "universe" / f"market={market}" / f"universe={universe}" / f"year={year:04d}"

    def metadata(self) -> Path:
        return self.root / "metadata"

    def metadata_file(self, name: str) -> Path:
        return self.metadata() / f"{name}.parquet"
