"""Remote market-data provider (read-only REST, stdlib urllib).

Default upstream is the "观潮量化" public read-only API documented at
``<base>/docs``:

    GET /health
    GET /api/kline?code=<code>&period=day&tail=30..800
    GET /api/quote?code=<code>
    GET /api/markets             -> {headlines:[...], markets:{cn:[...],...}}
    GET /api/search?q=<kw>       -> [{code, name, market}]
    GET /api/indicators?...      -> bars with MA/MACD/RSI/... fields

Codes keep the upstream spelling, e.g. ``sh600519``, ``hk:00700``,
``us:AAPL``, ``crypto:BTC/USDT``, ``fut:RB0``. No credentials are ever
sent; treat the endpoint as public market data (rate-limit politely —
the upstream caches /api/markets for 60s).
"""
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from ..core.types import Bar
from .provider import DataProvider

DEFAULT_BASE_URL = "https://quant.tail6a6cc8.ts.net"


def _urllib_fetch(url, timeout=10):
    req = urllib.request.Request(url, headers={"Accept": "application/json",
                                                 "User-Agent": "cqquant-community/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


class RemoteProvider(DataProvider):
    """DataProvider over a read-only ``/api/kline`` style endpoint.

    ``fetcher(url) -> dict`` is injectable for tests/offline use.
    Results are cached per code for ``cache_ttl`` seconds.
    """

    def __init__(self, base_url=DEFAULT_BASE_URL, timeout=10,
                 fetcher=None, cache_ttl=60, period="day"):
        base = str(base_url or "").strip().rstrip("/")
        if not base.startswith(("http://", "https://")):
            raise ValueError("base_url must start with http:// or https://")
        self.base_url = base
        self.timeout = float(timeout)
        self._fetch = fetcher or (lambda u: _urllib_fetch(u, self.timeout))
        self.cache_ttl = float(cache_ttl)
        self.period = period
        self._cache = {}   # code -> (ts, [Bar])
        self._markets_cache = None

    # ---------- transport ----------
    def _get(self, path):
        url = self.base_url + path
        try:
            data = self._fetch(url)
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise RuntimeError(f"remote fetch failed ({url}): {e}") from e
        if isinstance(data, dict) and data.get("error"):
            raise RuntimeError(f"remote error for {path}: {data['error']}")
        return data

    def health(self):
        return self._get("/health")

    def test_connection(self):
        try:
            h = self.health()
            return {"ok": h.get("status") == "ok", "health": h,
                    "base_url": self.base_url}
        except Exception as e:  # surfaced to the UI, not raised
            return {"ok": False, "error": str(e), "base_url": self.base_url}

    # ---------- DataProvider ----------
    def get_bars(self, code, tail=None):
        now = time.monotonic()
        hit = self._cache.get(code)
        if hit and now - hit[0] < self.cache_ttl and (not tail or len(hit[1]) >= tail):
            bars = hit[1]
            return bars[-int(tail):] if tail else list(bars)
        n = min(max(int(tail or 250), 30), 800)
        q = urllib.parse.urlencode({"code": code, "period": self.period, "tail": n})
        data = self._get(f"/api/kline?{q}")
        rows = data.get("bars") or []
        bars = [Bar(code=code, date=str(r["date"]), open=float(r.get("open") or 0),
                    high=float(r.get("high") or 0), low=float(r.get("low") or 0),
                    close=float(r.get("close") or 0), vol=float(r.get("vol") or 0))
                for r in rows if r.get("date")]
        bars.sort(key=lambda b: b.date)
        self._cache[code] = (now, bars)
        return bars[-int(tail):] if tail and tail <= len(bars) else list(bars)

    def markets(self):
        now = time.monotonic()
        if self._markets_cache and now - self._markets_cache[0] < self.cache_ttl:
            return self._markets_cache[1]
        data = self._get("/api/markets")
        self._markets_cache = (now, data)
        return data

    def codes(self):
        data = self.markets()
        seen, out = set(), []
        groups = list((data.get("markets") or {}).values()) \
            + [data.get("headlines") or []]
        for group in groups:
            for item in group:
                c = item.get("code") if isinstance(item, dict) else item
                if c and c not in seen:
                    seen.add(c)
                    out.append(str(c))
        return out

    def search(self, q, limit=20):
        q = str(q or "").strip()
        if not q:
            return []
        data = self._get("/api/search?" + urllib.parse.urlencode({"q": q}))
        rows = data if isinstance(data, list) else (data.get("results") or [])
        return [{"code": str(r.get("code")), "name": str(r.get("name") or ""),
                 "market": str(r.get("market") or "")}
                for r in rows if isinstance(r, dict) and r.get("code")][:int(limit)]
