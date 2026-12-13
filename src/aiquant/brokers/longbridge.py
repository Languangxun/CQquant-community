"""Longbridge (长桥) adapter via its official Python SDK (optional).

Longbridge OpenAPI is SDK-based (no simple stdlib REST signing path),
so this adapter lazily imports ``longbridge.openapi`` (falling back to
the legacy ``longport.openapi``). If the SDK is not installed the
adapter still constructs, but every call raises a clear BrokerError
telling the user what to install — the web UI surfaces that message.
Credentials: ``app_key`` / ``app_secret`` / ``access_token``.
"""
from .base import BrokerError, _ReadOnlyMixin


def load_longbridge_sdk():
    """Import the Longbridge SDK modules; raises ImportError if absent."""
    try:
        from longbridge.openapi import Config, TradeContext  # type: ignore
        return Config, TradeContext
    except ImportError:
        from longport.openapi import Config, TradeContext  # type: ignore
        return Config, TradeContext


class LongbridgeBroker(_ReadOnlyMixin):
    name = "longbridge"

    def __init__(self, credentials=None, transport=None, timeout=10):
        c = dict(credentials or {})
        self.app_key = str(c.get("app_key") or "")
        self.app_secret = str(c.get("app_secret") or "")
        self.access_token = str(c.get("access_token") or "")
        self._ctx = None
        if not self.app_key or not self.app_secret or not self.access_token:
            raise BrokerError(
                "longbridge: app_key, app_secret and access_token are required")

    def _context(self):
        if self._ctx is None:
            try:
                Config, TradeContext = load_longbridge_sdk()
            except ImportError as e:
                raise BrokerError(
                    "longbridge SDK not installed: pip install longbridge "
                    "(or longport) in your environment, then retry") from e
            cfg = Config(self.app_key, self.app_secret, self.access_token)
            self._ctx = TradeContext(cfg)
        return self._ctx

    @staticmethod
    def _num(v, *names):
        for n in names:
            x = getattr(v, n, None)
            if x is not None:
                try:
                    return float(x)
                except (TypeError, ValueError):
                    return 0.0
        return 0.0

    # ---------- Broker API ----------
    def cash(self):
        bal = self._context().account_balance()
        rows = bal if isinstance(bal, (list, tuple)) else [bal]
        for r in rows or []:
            if self._num(r, "net_cash_amount", "net_assets", "cash") \
                    or rows == []:
                return self._num(r, "net_cash_amount", "cash_amount", "cash")
        return 0.0

    def positions(self):
        out = {}
        for p in self._context().stock_positions() or []:
            qty = self._num(p, "quantity", "available_quantity", "hold_quantity")
            if qty:
                out[str(getattr(p, "symbol", "?"))] = qty
        return out

    def place_order(self, code, side, shares, price=None):
        from longbridge.openapi import (  # noqa: F401  (re-exported by SDK)
            OrderSide, OrderType, SubmitOrderOptions, TimeInForceType,
        )
        opts = SubmitOrderOptions(
            symbol=str(code),
            order_type=OrderType.Limit if price else OrderType.Market,
            side=OrderSide.Buy if str(side).upper() == "BUY" else OrderSide.Sell,
            submitted_quantity=float(shares),
            time_in_force=TimeInForceType.Day,
        )
        if price:
            opts.price = float(price)
        order = self._context().submit_order(opts)
        return str(getattr(order, "order_id", "") or "")

    def order_status(self, order_id):
        order = self._context().order_detail(str(order_id))
        return str(getattr(order, "status", "UNKNOWN"))
