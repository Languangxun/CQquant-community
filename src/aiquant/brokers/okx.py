"""OKX v5 REST adapter (stdlib only, HMAC-SHA256/Base64 signing).

Docs: https://www.okx.com/docs-v5/en/
Credentials: ``api_key`` / ``api_secret`` / ``passphrase``;
``base_url`` defaults to ``https://www.okx.com``; set
``simulated=true`` to send the simulated-trading header.
Symbols accept ``BTC-USDT``, ``BTC/USDT`` or ``BTCUSDT``.
"""
import base64
import hashlib
import hmac
import json
from datetime import datetime, timezone

from .base import BrokerError, HttpTransport, _ReadOnlyMixin


def okx_sign(timestamp, method, request_path, body, secret):
    """OKX signature: Base64(HMAC-SHA256(timestamp+method+path+body))."""
    msg = f"{timestamp}{method.upper()}{request_path}{body or ''}"
    digest = hmac.new(str(secret).encode(), msg.encode(), hashlib.sha256).digest()
    return base64.b64encode(digest).decode()


def _inst(code):
    s = str(code).strip().upper()
    if "-" in s:
        return s
    if "/" in s:
        return s.replace("/", "-")
    for q in ("USDT", "USDC", "USD"):
        if s.endswith(q) and len(s) > len(q):
            return f"{s[:-len(q)]}-{q}"
    return s


class OKXBroker(_ReadOnlyMixin):
    name = "okx"

    def __init__(self, credentials=None, transport=None, timeout=10):
        c = dict(credentials or {})
        self.api_key = str(c.get("api_key") or "")
        self.api_secret = str(c.get("api_secret") or "")
        self.passphrase = str(c.get("passphrase") or "")
        self.base_url = str(c.get("base_url") or "https://www.okx.com").rstrip("/")
        self.simulated = bool(c.get("simulated"))
        self.timeout = timeout
        self._orders = {}  # ordId -> instId
        self._t = transport or HttpTransport
        if not self.api_key or not self.api_secret or not self.passphrase:
            raise BrokerError("okx: api_key, api_secret and passphrase are required")

    def _call(self, method, path, params=None, body_obj=None):
        method = method.upper()
        query = ""
        if params:
            import urllib.parse
            query = "?" + urllib.parse.urlencode(params)
        body = json.dumps(body_obj) if body_obj is not None else ""
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
        headers = {
            "OK-ACCESS-KEY": self.api_key,
            "OK-ACCESS-SIGN": okx_sign(ts, method, path + query, body, self.api_secret),
            "OK-ACCESS-TIMESTAMP": ts,
            "OK-ACCESS-PASSPHRASE": self.passphrase,
            "Content-Type": "application/json",
        }
        if self.simulated:
            headers["x-simulated-trading"] = "1"
        status, data = self._t(method, self.base_url + path + query,
                               headers, body or None, self.timeout)
        if status >= 400 or (isinstance(data, dict) and data.get("code") not in (None, "0")):
            raise BrokerError(f"okx {method} {path} -> HTTP {status}: {data}")
        return data.get("data") if isinstance(data, dict) else data

    # ---------- Broker API ----------
    def cash(self):
        rows = self._call("GET", "/api/v5/account/balance", {"ccy": "USDT"}) or []
        if rows:
            for d in rows[0].get("details", []):
                if d.get("ccy") == "USDT":
                    return float(d.get("availBal") or d.get("cashBal") or 0)
        return 0.0

    def positions(self):
        rows = self._call("GET", "/api/v5/account/positions") or []
        out = {}
        for r in rows:
            pos = float(r.get("pos") or 0)
            if pos:
                out[str(r.get("instId"))] = pos
        return out

    def place_order(self, code, side, shares, price=None):
        body = {"instId": _inst(code), "tdMode": "cash",
                "side": str(side).lower(),
                "ordType": "limit" if price else "market",
                "sz": _sz(shares)}
        if price:
            body["px"] = str(price)
        rows = self._call("POST", "/api/v5/trade/order", body_obj=body) or []
        if rows and rows[0].get("sCode") not in (None, "0"):
            raise BrokerError(f"okx order rejected: {rows[0]}")
        oid = str((rows or [{}])[0].get("ordId") or "")
        if oid:
            self._orders[oid] = body["instId"]
        return oid

    def order_status(self, order_id, inst_id=None):
        inst = inst_id or self._orders.get(str(order_id))
        if not inst:
            raise BrokerError(
                "okx order_status needs instId (use an order placed by "
                "this adapter or pass inst_id=)")
        rows = self._call("GET", "/api/v5/trade/order",
                          {"instId": _inst(inst), "ordId": str(order_id)}) or []
        return str((rows or [{}])[0].get("state") or "UNKNOWN")


def _sz(shares):
    return f"{float(shares):.8f}".rstrip("0").rstrip(".") or "0"
