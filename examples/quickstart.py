"""Quickstart: synthetic data -> example strategy -> backtest report.

Run from the community/ directory without installing:
    python3 examples/quickstart.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from aiquant.backtest import run_backtest
from aiquant.core.config import FrameworkConfig
from aiquant.data.synthetic import synthetic_provider
from aiquant.strategies.example_ma_cross import MaCrossExample


def main():
    provider = synthetic_provider(codes=("sh600519",), seed=42, days=250)
    result = run_backtest(provider, MaCrossExample(),
                          cfg=FrameworkConfig(capital=100_000))
    print(result)
    print(result.metrics)
    print("account:", result.account.snapshot(
        {"sh600519": provider.get_bars("sh600519")[-1].close}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
