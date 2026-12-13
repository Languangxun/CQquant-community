"""Shared broker plumbing: injectable HTTP transport + factory."""
import json
import urllib.error
import urllib.request

from ..broker import Broker


class BrokerError(RuntimeError):
    pass


def HttpTransport(method, url, headers=None, body=None, timeout=10):
    """Default transport: ``(status, parsed_json)`` via urllib."""
    data = body.encode("utf-8") if isinstance(body, str) else body
    req = urllib.request.Request(url, data=data, method=method,
                                 headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8")
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "ignore")
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, {"error": raw}


class _ReadOnlyMixin:
    """test_connection(): read-only proof of credentials (cash/positions)."""

    def test_connection(self):
        try:
            return {"ok": True, "broker": self.name, "cash": self.cash(),
                    "positions": self.positions()}
        except Exception as e:
            return {"ok": False, "broker": self.name, "error": str(e)}


def create_broker(name, credentials=None, transport=None, timeout=10):
    """Build an adapter by name: ``binance`` | ``okx`` | ``longbridge``."""
    creds = dict(credentials or {})
    key = str(name or "").strip().lower()
    if key == "binance":
        from .binance import BinanceBroker
        return BinanceBroker(creds, transport=transport, timeout=timeout)
    if key == "okx":
        from .okx import OKXBroker
        return OKXBroker(creds, transport=transport, timeout=timeout)
    if key == "longbridge":
        from .longbridge import LongbridgeBroker
        return LongbridgeBroker(creds, transport=transport, timeout=timeout)
    raise BrokerError(f"unknown broker: {name!r} (want binance|okx|longbridge)")
