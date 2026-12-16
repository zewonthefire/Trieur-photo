"""Synthetic test datasets. Test-only: never imported by the application."""

from tests.datasets.builder import (
    Expected,
    FileSpec,
    build_dataset,
    scale,
    snapshot_tree,
    standard_spec,
)

__all__ = ["Expected", "FileSpec", "build_dataset", "scale", "snapshot_tree", "standard_spec"]
