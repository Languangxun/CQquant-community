"""aiquant — open-source community skeleton for quant research.

Framework only: types, strategy registry, data-provider interface,
market rules, pre-trade risk, paper account/executor, and a causal
backtest engine. No strategies worth trading, no brokers, no keys,
no live data. See README.md / docs/ARCHITECTURE.md.
"""
from .core.config import FrameworkConfig, load_config
from .core.strategy import BaseStrategy, registry, register
from .core.types import Bar, OrderIntent, Position, Signal, Trade

__all__ = ["Bar", "Signal", "OrderIntent", "Position", "Trade",
           "BaseStrategy", "registry", "register",
           "FrameworkConfig", "load_config"]
__version__ = "0.1.0"
