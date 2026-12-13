"""Broker adapters (Binance / OKX / Longbridge).

Stdlib-only REST for Binance & OKX (HMAC signing included). Longbridge
wraps its official Python SDK when installed. All adapters implement
``aiquant.broker.Broker``; ``create_broker`` is the factory the web
settings page uses. Adapters are constructed disabled-by-default —
enabling live trading is an explicit settings choice (see web UI).
"""
from .base import BrokerError, HttpTransport, create_broker
from .binance import BinanceBroker, binance_sign
from .longbridge import LongbridgeBroker, load_longbridge_sdk
from .okx import OKXBroker, okx_sign

__all__ = ["create_broker", "BrokerError", "HttpTransport",
           "BinanceBroker", "binance_sign",
           "OKXBroker", "okx_sign",
           "LongbridgeBroker", "load_longbridge_sdk"]
