"""Remote data source, broker adapters, settings redaction, custom strategies."""
import base64
import hashlib
import hmac
import json
import threading
import urllib.parse
import urllib.request

import pytest

from aiquant.brokers import binance_sign, create_broker, okx_sign
from aiquant.brokers.base import BrokerError
from aiquant.data.remote import RemoteProvider
from aiquant.data.synthetic import business_days
from aiquant.web.app import DashboardService, create_server
from aiquant.web.custom_strategy import CustomStrategyError, build_custom_strategy


# ---------- fake transports ----------
class FakeTransport:
    """Records calls; replies by URL path fragment."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def __call__(self, method, url, headers=None, body=None, timeout=10):
        self.calls.append({"method": method, "url": url,
                           "headers": headers or {}, "body": body})
        for frag, (status, payload) in self.routes.items():
            if frag in url:
                return status, payload(method, url, headers, body) \
                    if callable(payload) else payload
        return 404, {"error": "no route"}


def _remote_fetcher(url):
    u = urllib.parse.urlparse(url)
    q = urllib.parse.parse_qs(u.query)
    if u.path == "/health":
        return {"status": "ok"}
    if u.path == "/api/kline":
        code = q["code"][0]
        n = int(q.get("tail", ["60"])[0])
        dates = business_days("2024-01-02", n)
        bars = [{"date": d, "open": 10.0, "high": 11.0, "low": 9.0,
                 "close": 10.0 + i * 0.01, "vol": 1000.0}
                for i, d in enumerate(dates)]
        return {"code": code, "period": "day", "count": len(bars), "bars": bars}
    if u.path == "/api/markets":
        return {"headlines": [{"code": "us:AAPL", "name": "Apple"}],
                "markets": {"us": [{"code": "us:AAPL", "name": "Apple"}],
                            "crypto": [{"code": "crypto:BTC/USDT"}]}}
    if u.path == "/api/search":
        return [{"code": "us:AAPL", "name": "Apple", "market": "us"}]
    raise AssertionError(f"unexpected url {url}")


# ---------- remote provider ----------
def test_remote_provider_bars_markets_search():
    p = RemoteProvider("https://example.test", fetcher=_remote_fetcher)
    assert p.test_connection()["ok"] is True
    bars = p.get_bars("us:AAPL", tail=60)
    assert len(bars) == 60 and bars[0].code == "us:AAPL"
    assert p.codes() == ["us:AAPL", "crypto:BTC/USDT"]
    assert p.search("app")[0]["code"] == "us:AAPL"


def test_remote_provider_bad_base_and_error_payload():
    with pytest.raises(ValueError):
        RemoteProvider("ftp://x")
    p = RemoteProvider("https://example.test",
                       fetcher=lambda url: {"code": "x", "error": "no data"})
    with pytest.raises(RuntimeError, match="no data"):
        p.get_bars("us:AAPL")


def test_service_remote_backtest():
    svc = DashboardService(remote_fetcher=_remote_fetcher)
    data = svc.run_backtest({"codes": ["us:AAPL", "crypto:BTC/USDT"],
                             "days": 60,
                             "source": {"type": "remote",
                                        "base_url": "https://example.test"}})
    assert data["source"]["type"] == "remote"
    assert {i["code"] for i in data["instruments"]} == {"us:AAPL", "crypto:BTC/USDT"}


# ---------- binance ----------
def test_binance_sign_and_adapter():
    expect = hmac.new(b"s3cret", b"a=1&b=2", hashlib.sha256).hexdigest()
    assert binance_sign("a=1&b=2", "s3cret") == expect

    def account(method, url, headers, body):
        return {"balances": [{"asset": "USDT", "free": "5000", "locked": "0"},
                             {"asset": "BTC", "free": "0.5", "locked": "0"}]}

    def order(method, url, headers, body):
        assert "signature=" in (body or "")
        assert headers["X-MBX-APIKEY"] == "KEY"
        return {"orderId": 12345, "status": "FILLED"}

    def get_order(method, url, headers, body):
        assert "symbol=BTCUSDT" in url
        return {"status": "FILLED"}

    t = FakeTransport({"/api/v3/account": (200, account),
                       "/api/v3/order;POST": (200, order),
                       "/api/v3/order;GET": (200, get_order)})
    # route keys are fragments of URL only; distinguish by returning order for POST via wrapper below
    t2 = FakeTransport({"/api/v3/account": (200, account)})
    orig = t.__call__
    def dispatch(method, url, headers=None, body=None, timeout=10):
        if "/api/v3/order" in url:
            return (200, order(method, url, headers, body)) if method == "POST" \
                else (200, get_order(method, url, headers, body))
        return orig(method, url, headers, body, timeout)
    b = create_broker("binance", {"api_key": "KEY", "api_secret": "s3cret"},
                      transport=dispatch)
    assert b.cash() == 5000.0
    assert b.positions() == {"BTC": 0.5}
    oid = b.place_order("BTC/USDT", "BUY", 0.25)
    assert oid == "12345"
    assert b.order_status(oid) == "FILLED"
    conn = b.test_connection()
    assert conn["ok"] is True and conn["cash"] == 5000.0


# ---------- okx ----------
def test_okx_sign_and_adapter():
    ts, msg = "2024-01-01T00:00:00.000Z", "GET/api/v5/account/balance?ccy=USDT"
    expect = base64.b64encode(
        hmac.new(b"sec", (ts + msg).encode(), hashlib.sha256).digest()).decode()
    assert okx_sign(ts, "GET", "/api/v5/account/balance?ccy=USDT", "", "sec") == expect

    def balance(method, url, headers, body):
        assert headers["OK-ACCESS-PASSPHRASE"] == "pw"
        return {"code": "0", "data": [{"details": [
            {"ccy": "USDT", "availBal": "777"}]}]}

    def place(method, url, headers, body):
        payload = json.loads(body)
        assert payload["instId"] == "BTC-USDT" and payload["tdMode"] == "cash"
        assert payload["sz"] == "0.5"
        return {"code": "0", "data": [{"ordId": "99", "sCode": "0"}]}

    t = FakeTransport({"/api/v5/account/balance": (200, balance),
                       "/api/v5/trade/order": (200, place)})
    o = create_broker("okx", {"api_key": "K", "api_secret": "sec",
                              "passphrase": "pw"}, transport=t)
    assert o.cash() == 777.0
    assert o.place_order("BTC/USDT", "buy", 0.5) == "99"


def test_okx_rejected_order_raises():
    t = FakeTransport({"/api/v5/trade/order": (200, {
        "code": "0", "data": [{"ordId": "", "sCode": "51000", "sMsg": "bad"}]})})
    o = create_broker("okx", {"api_key": "K", "api_secret": "s",
                              "passphrase": "p"}, transport=t)
    with pytest.raises(BrokerError):
        o.place_order("BTC-USDT", "BUY", 1)


# ---------- longbridge ----------
def test_longbridge_without_sdk_is_clear_error(monkeypatch):
    import aiquant.brokers.longbridge as lb

    def boom():
        raise ImportError("no sdk")
    monkeypatch.setattr(lb, "load_longbridge_sdk", boom)
    b = create_broker("longbridge", {"app_key": "a", "app_secret": "s",
                                     "access_token": "t"})
    result = b.test_connection()
    assert result["ok"] is False and "SDK" in result["error"]
    with pytest.raises(BrokerError):
        create_broker("longbridge", {})


# ---------- settings redaction / persistence ----------
def test_settings_redaction_and_reload(tmp_path):
    path = tmp_path / "cqquant-settings.local.json"
    svc = DashboardService(settings_path=str(path))
    out = svc.update_settings({"broker": {
        "name": "binance", "enabled": True,
        "credentials": {"api_key": "KEY", "api_secret": "supersecret99"}}})
    assert out["broker"]["credentials"]["api_secret"] == "••••et99"
    assert "api_secret" in out["broker"]["credentials_configured"]
    assert "supersecret99" not in json.dumps(out)
    raw = path.read_text(encoding="utf-8")
    assert "supersecret99" in raw  # only in the local 0600 file
    svc2 = DashboardService(settings_path=str(path))
    assert svc2.get_settings()["broker"]["name"] == "binance"
    # masked values are ignored on re-save (UI round-trip safety)
    svc2.update_settings({"broker": {"credentials": {"api_secret": "••••et99"}}})
    assert svc2.settings.data["broker"]["credentials"]["api_secret"] == "supersecret99"


# ---------- broker order guard ----------
def test_broker_order_requires_live_and_confirm():
    t = FakeTransport({"/api/v3/order": (200, {"orderId": 7, "status": "NEW"})})
    svc = DashboardService(broker_transport=t)
    with pytest.raises(PermissionError):
        svc.place_broker_order({"code": "BTC/USDT", "side": "BUY", "shares": 0.1,
                                "confirm": "LIVE"})
    svc.update_settings({"broker": {"name": "binance", "enabled": True,
                                    "live": True,
                                    "credentials": {"api_key": "K",
                                                    "api_secret": "S"}}})
    with pytest.raises(PermissionError):
        svc.place_broker_order({"code": "BTC/USDT", "side": "BUY", "shares": 0.1})
    ok = svc.place_broker_order({"code": "BTC/USDT", "side": "BUY",
                                 "shares": 0.1, "confirm": "LIVE"})
    assert ok["ok"] is True and ok["order_id"] == "7"


# ---------- custom strategies ----------
VALID_CODE = '''
class MyStrat(BaseStrategy):
    name = "my_strategy"
    def generate(self, bars_by_code, ctx=None):
        date = (ctx or {}).get("date", "")
        out = []
        for code, bars in bars_by_code.items():
            if len(bars) < 6:
                continue
            ma5 = sma([b.close for b in bars], 5)[-1]
            if ma5 and bars[-1].close > ma5:
                out.append(Signal(code=code, action="BUY", score=10,
                                  reason="above MA5", signal_date=date,
                                  target_pct=20.0))
        return out
'''


def test_custom_strategy_build_and_preview():
    inst = build_custom_strategy(VALID_CODE, "MyStrat")
    assert inst.name == "my_strategy"
    svc = DashboardService()
    r = svc.preview_strategy({"code": VALID_CODE, "name": "MyStrat",
                              "codes": ["DEMO"]})
    assert r["ok"] is True and "signals" in r


@pytest.mark.parametrize("code", [
    "import os\nclass S(BaseStrategy):\n    name='s'\n",
    "class S(BaseStrategy):\n    name='s'\n    def generate(self,b,c=None):\n        return eval('1')\n",
    "class S(BaseStrategy):\n    name='s'\n    def generate(self,b,c=None):\n        x = b.__class__\n        return []\n",
    "def broken(:\n",
])
def test_custom_strategy_rejects_unsafe(code):
    with pytest.raises(CustomStrategyError):
        build_custom_strategy(code)


def test_strategy_registry_has_builtins():
    from aiquant.core.strategy import registry
    import aiquant.strategies  # noqa: F401
    names = registry.names()
    assert "ma_cross_example" in names
    assert "momentum_breakout_example" in names
    assert "rsi_mean_reversion_example" in names


# ---------- HTTP: settings redaction over the wire ----------
@pytest.fixture()
def svc_url(tmp_path):
    svc = DashboardService(settings_path=str(tmp_path / "s.json"))
    server = create_server("127.0.0.1", 0, service=svc)
    th = threading.Thread(target=server.serve_forever, daemon=True)
    th.start()
    yield f"http://127.0.0.1:{server.server_address[1]}", svc
    server.shutdown()
    server.server_close()


def test_http_settings_and_preview(svc_url):
    base, _svc = svc_url
    req = urllib.request.Request(
        base + "/api/settings",
        data=json.dumps({"broker": {"name": "okx", "credentials": {
            "api_secret": "topsecret42"}}}).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        data = json.loads(r.read())
    assert data["broker"]["credentials"]["api_secret"] == "••••et42"
    assert "topsecret42" not in json.dumps(data)

    req = urllib.request.Request(
        base + "/api/strategies/preview",
        data=json.dumps({"code": VALID_CODE, "name": "MyStrat"}).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        assert json.loads(r.read())["ok"] is True

    bad = urllib.request.Request(
        base + "/api/strategies/preview",
        data=json.dumps({"code": "import os"}).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    with pytest.raises(urllib.error.HTTPError) as ei:
        urllib.request.urlopen(bad, timeout=10)
    assert ei.value.code == 400
