"""Binance Spot REST adapter (stdlib only, HMAC-SHA256 signing).

Docs: https://developers.binance.com/docs/binance-spot-api-client
Credentials: ``api_key`` / ``api_secret``; ``base_url`` defaults to
mainnet, use ``https://testnet.binance.vision`` for the testnet.
Symbols accept ``BTC/USDT`` or ``BTCUSDT``.
"""
import hashlib
import hmac
import time
import urllib.parse

from .base import BrokerError, HttpTransport, _ReadOnlyMixin


def binance_sign(query, secret):
    """HMAC-SHA256 hex signature of a query string (Binance scheme)."""
    return hmac.new(str(secret).encode(), query.encode(),
                    hashlib.sha256).hexdigest()


def _symbol(code):
    return str(code).replace("/", "").replace("-", "").replace("_", "").upper()


class BinanceBroker(_ReadOnlyMixin):
    name = "binance"

    def __init__(self, credentials=None, transport=None, timeout=10):
        c = dict(credentials or {})
        self.api_key = str(c.get("api_key") or "")
        self.api_secret = str(c.get("api_secret") or "")
        self.base_url = str(c.get("base_url") or "https://api.binance.com").rstrip("/")
        self.recv_window = int(c.get("recv_window") or 5000)
        self.timeout = timeout
        self._orders = {}  # order_id -> symbol, for order_status lookup
        self._t = transport or HttpTransport
        if not self.api_key or not self.api_secret:
            raise BrokerError("binance: api_key and api_secret are required")

    def _call(self, method, path, params=None, signed=True):
        params = dict(params or {})
        url = self.base_url + path
        headers = {"X-MBX-APIKEY": self.api_key}
        body = None
        if signed:
            params.setdefault("timestamp", int(time.time() * 1000))
            params.setdefault("recvWindow", self.recv_window)
        qs = urllib.parse.urlencode(params)
        if signed:
            qs = f"{qs}&signature={binance_sign(qs, self.api_secret)}"
        if method == "GET":
            url = f"{url}?{qs}" if qs else url
        else:
            body = qs
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        status, data = self._t(method, url, headers, body, self.timeout)
        if status >= 400 or (isinstance(data, dict) and data.get("code") is not None
                             and str(data.get("code", "")).startswith("-")):
            raise BrokerError(f"binance {method} {path} -> HTTP {status}: {data}")
        return data

    # ---------- Broker API ----------
    def cash(self):
        acct = self._call("GET", "/api/v3/account")
        for b in acct.get("balances", []):
            if b.get("asset") == "USDT":
                return float(b.get("free") or 0)
        return 0.0

    def positions(self):
        acct = self._call("GET", "/api/v3/account")
        out = {}
        for b in acct.get("balances", []):
            qty = float(b.get("free") or 0) + float(b.get("locked") or 0)
            if qty > 0 and b.get("asset") not in ("USDT", "USDC", "FDUSD"):
                out[str(b["asset"])] = qty
        return out

    def place_order(self, code, side, shares, price=None):
        params = {"symbol": _symbol(code), "side": str(side).upper()}
        if price:
            params.update({"type": "LIMIT", "quantity": _qty(shares),
                           "price": str(price), "timeInForce": "GTC"})
        else:
            params.update({"type": "MARKET", "quantity": _qty(shares)})
        data = self._call("POST", "/api/v3/order", params)
        oid = str(data.get("orderId"))
        self._orders[oid] = params["symbol"]
        return oid

    def order_status(self, order_id, symbol=None):
        sym = symbol or self._orders.get(str(order_id))
        if not sym:
            raise BrokerError(
                "binance order_status needs the symbol (status by orderId "
                "alone is not supported); use an order placed by this adapter "
                "or pass symbol=")
        data = self._call("GET", "/api/v3/order",
                          {"symbol": _symbol(sym), "orderId": order_id})
        return str(data.get("status") or "UNKNOWN")


def _qty(shares):
    s = f"{float(shares):.8f}".rstrip("0").rstrip(".")
    return s or "0"
