"""Importing this package registers the shipped example strategies."""
from .example_ma_cross import (  # noqa: F401
    MaCrossExample, MomentumBreakoutExample, PlatformProbExample,
    RsiMeanReversionExample)

__all__ = ["MaCrossExample", "MomentumBreakoutExample", "PlatformProbExample",
           "RsiMeanReversionExample"]
