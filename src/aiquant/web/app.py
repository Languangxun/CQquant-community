"""Zero-dependency web dashboard (stdlib http.server only).

Serves a static terminal-style panel plus JSON APIs:

    GET  /                     panel
    GET  /api/health           liveness + version
    GET  /api/meta             strategies / defaults / broker presets
    GET|POST /api/backtest     run a backtest (synthetic|csv|remote data)
    GET|POST /api/settings     read (redacted) / save panel settings
    POST /api/source/test      connectivity check for a data source
    GET  /api/source/search    remote instrument search (proxy)
    GET  /api/source/markets   remote market overview (proxy)
    GET  /api/strategies       strategy registry + parameter schemas
    POST /api/strategies/preview  validate + trial-run pasted code
    POST /api/broker/test      read-only broker credential check
    POST /api/broker/order     guarded live order (settings + LIVE confirm)

Data sources: deterministic synthetic bars, a local ``<CODE>.csv``
directory, or the read-only remote REST API (default base URL is the
public 观潮量化 market-data endpoint documented at ``<base>/docs``).
Everything routine — source switching, broker keys, strategy choice —
is done from the settings page; the CLI only starts the server.
Broker secrets are stored only in the local settings file (0600) and
are never returned by the API (masked as ``configured``, last-4).
"""
import argparse
import copy
import inspect
import json
import mimetypes
import os
import re
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .. import __version__
from ..backtest import run_backtest
from ..brokers.base import BrokerError, create_broker
from ..core.config import FrameworkConfig
from ..core.strategy import registry as _strategy_registry
from ..data.provider import CsvProvider, MemoryProvider
from ..data.remote import DEFAULT_BASE_URL, RemoteProvider
from ..data.synthetic import synthetic_provider
from ..predictors import (DEFAULT_PLATFORM_BASE_URL, LocalCliPredictor,
                          PlatformError, PlatformPredictor)
from ..trading.instruments import MarketModel
from .. import strategies as _strategies_pkg  # noqa: F401  (registers examples)
from .custom_strategy import CustomStrategyError, build_custom_strategy

STATIC_DIR = Path(__file__).resolve().parent / "static"
_CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-/:]{0,39}$")

DEFAULTS = {
    "seed": 42, "days": 250,
    "codes": ["sh600519", "hk:00700", "us:AAPL", "crypto:BTC/USDT"],
    "capital": 100000.0, "fast": 5, "slow": 20,
    "order_pct": 20.0, "max_positions": 5, "max_position_pct": 20.0,
}
LIMITS = {"days": (20, 750), "codes_max": 12, "fast": (2, 60),
          "slow": (3, 120), "capital": (1000.0, 1e9),
          "order_pct": (1.0, 50.0), "max_positions": (1, 12),
          "max_position_pct": (1.0, 100.0), "seed": (-2**31, 2**31 - 1)}

BROKER_PRESETS = {
    "none": {"label": "无 (仅回测/模拟盘)", "fields": []},
    "binance": {"label": "Binance 现货", "fields": ["api_key", "api_secret", "base_url"]},
    "okx": {"label": "OKX", "fields": ["api_key", "api_secret", "passphrase", "base_url"]},
    "longbridge": {"label": "长桥 Longbridge (需 SDK)", "fields": ["app_key", "app_secret", "access_token"]},
}
SOURCE_TYPES = ("synthetic", "csv", "remote")

# Default market rules by code prefix (overridable downstream):
# CN-style codes keep lot=100/T+1/price limits via MarketModel defaults.
DEFAULT_MARKET = MarketModel({"prefix_kinds": {
    "crypto:": {"kind": "crypto", "t0": True, "limit_pct": 1.0,
                "stamp_tax": False, "transfer_fee": False, "lot_size": 0},
    "us:": {"kind": "us", "t0": True, "limit_pct": 1.0,
            "stamp_tax": False, "transfer_fee": False, "lot_size": 1},
    "hk:": {"kind": "hk", "t0": True, "limit_pct": 1.0, "lot_size": 1},
    "fut:": {"kind": "fut", "t0": True, "limit_pct": 1.0,
             "stamp_tax": False, "transfer_fee": False, "lot_size": 1},
    "fund:": {"kind": "fund", "t0": False, "limit_pct": 1.0,
              "stamp_tax": False, "transfer_fee": False, "lot_size": 1},
}})

DEFAULT_SETTINGS = {
    "data_source": {"type": "remote", "base_url": DEFAULT_BASE_URL, "csv_dir": ""},
    "broker": {"name": "none", "enabled": False, "live": False, "credentials": {}},
    "strategy": {"name": "ma_cross_example",
                 "params": {"fast": 5, "slow": 20},
                 "custom_code": "", "custom_name": ""},
    "predictor": {"platform_base_url": DEFAULT_PLATFORM_BASE_URL,
                  "api_key": "", "local_cli_enabled": False,
                  "local_cli_command": "", "local_cli_timeout": 60},
}


def _clamp_int(params, key, lo, hi):
    v = int(params[key])
    if not lo <= v <= hi:
        raise ValueError(f"{key} must be in [{lo}, {hi}]")
    return v


def _clamp_float(params, key, lo, hi):
    v = float(params[key])
    if not lo <= v <= hi:
        raise ValueError(f"{key} must be in [{lo}, {hi}]")
    return v


def validate_params(raw):
    """Merge ``raw`` over DEFAULTS with type/range/code validation."""
    p = dict(DEFAULTS)
    if raw:
        for k in DEFAULTS:
            if k in raw and raw[k] not in (None, ""):
                p[k] = raw[k]
        for k in ("strategy", "source"):
            if raw.get(k) not in (None, ""):
                p[k] = raw[k]
    codes = p["codes"]
    if isinstance(codes, str):
        codes = [c.strip() for c in codes.split(",") if c.strip()]
    codes = [str(c).strip() for c in codes]
    if not codes or len(codes) > LIMITS["codes_max"]:
        raise ValueError(f"codes: 1..{LIMITS['codes_max']} entries required")
    for c in codes:
        if not _CODE_RE.match(c) or ".." in c:
            raise ValueError(f"invalid code: {c!r}")
    p["codes"] = codes
    p["seed"] = _clamp_int(p, "seed", *LIMITS["seed"])
    p["days"] = _clamp_int(p, "days", *LIMITS["days"])
    p["fast"] = _clamp_int(p, "fast", *LIMITS["fast"])
    p["slow"] = _clamp_int(p, "slow", *LIMITS["slow"])
    if p.get("strategy") in (None, "", "ma_cross_example") and p["slow"] <= p["fast"]:
        raise ValueError("slow must be greater than fast")
    p["capital"] = _clamp_float(p, "capital", *LIMITS["capital"])
    p["order_pct"] = _clamp_float(p, "order_pct", *LIMITS["order_pct"])
    p["max_positions"] = _clamp_int(p, "max_positions", *LIMITS["max_positions"])
    p["max_position_pct"] = _clamp_float(
        p, "max_position_pct", *LIMITS["max_position_pct"])
    return p


def _drawdown_series(equity):
    peak, out = 0.0, []
    for _d, v in equity:
        peak = max(peak, v)
        out.append(round(v / peak - 1.0, 6) if peak else 0.0)
    return out


def strategy_schemas():
    out = []
    for s in _strategy_registry.list():
        params = []
        try:
            sig = inspect.signature(type(s).__init__)
        except (TypeError, ValueError):
            sig = None
        if sig:
            for pname, prm in sig.parameters.items():
                if pname == "self" or prm.default is inspect.Parameter.empty:
                    continue
                if not isinstance(prm.default, (int, float)):
                    continue  # e.g. injected callables are not web params
                params.append({"name": pname, "default": prm.default})
        out.append({"name": s.name, "description": s.description, "params": params})
    return out


class SettingsStore:
    """Local JSON settings (0600). Secrets live ONLY in this file."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.data = copy.deepcopy(DEFAULT_SETTINGS)
        if self.path and self.path.exists():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    for section in self.data:
                        if isinstance(loaded.get(section), dict):
                            self.data[section].update(loaded[section])
            except (ValueError, OSError):
                pass  # corrupt settings -> fall back to defaults

    def save(self):
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.path)

    def redacted(self):
        out = copy.deepcopy(self.data)
        creds = out.get("broker", {}).get("credentials", {})
        out["broker"]["credentials"] = {
            k: ("••••" + str(v)[-4:] if v else "") for k, v in creds.items()}
        out["broker"]["credentials_configured"] = sorted(
            k for k, v in creds.items() if v)
        pred = out.get("predictor") or {}
        key = str(pred.get("api_key") or "")
        pred["api_key"] = ("••••" + key[-4:]) if key else ""
        pred["api_key_configured"] = bool(key)
        out["predictor"] = pred
        return out


class DashboardService:
    """Runs backtests and broker/source actions behind the panel."""

    def __init__(self, csv_dir=None, settings_path=None,
                 remote_fetcher=None, broker_transport=None,
                 platform_transport=None, local_runner=None):
        self.csv_dir = str(csv_dir) if csv_dir else None
        self.settings = SettingsStore(settings_path)
        self._lock = threading.Lock()
        self._csv_cache = {}
        self._remote_fetcher = remote_fetcher
        self._broker_transport = broker_transport
        self._platform_transport = platform_transport
        self._local_runner = local_runner
        self._remote_providers = {}

    # ---------- settings ----------
    def get_settings(self):
        return self.settings.redacted()

    def update_settings(self, incoming):
        if not isinstance(incoming, dict):
            raise ValueError("settings body must be a JSON object")
        with self._lock:
            cur = self.settings.data
            ds = incoming.get("data_source") or {}
            if ds.get("type") is not None:
                if str(ds["type"]).lower() not in SOURCE_TYPES:
                    raise ValueError(f"data_source.type must be one of {SOURCE_TYPES}")
                cur["data_source"]["type"] = str(ds["type"]).lower()
            for k in ("base_url", "csv_dir"):
                if ds.get(k) not in (None,):
                    cur["data_source"][k] = str(ds[k]).strip()
            br = incoming.get("broker") or {}
            if br.get("name") is not None:
                if str(br["name"]).lower() not in BROKER_PRESETS:
                    raise ValueError(f"broker.name must be one of {sorted(BROKER_PRESETS)}")
                cur["broker"]["name"] = str(br["name"]).lower()
            for k in ("enabled", "live"):
                if k in br:
                    cur["broker"][k] = bool(br[k])
            creds = br.get("credentials") or {}
            if creds:
                stored = cur["broker"].setdefault("credentials", {})
                for k, v in creds.items():
                    if v and not str(v).startswith("••••"):
                        stored[str(k)] = str(v)
            if br.get("_clear_credentials"):
                cur["broker"]["credentials"] = {}
            st = incoming.get("strategy") or {}
            if st.get("name") is not None:
                cur["strategy"]["name"] = str(st["name"]).strip()
            if isinstance(st.get("params"), dict):
                cur["strategy"].setdefault("params", {}).update(st["params"])
            if "custom_code" in st:
                code = str(st["custom_code"] or "")
                if code.strip():
                    build_custom_strategy(code, str(st.get("custom_name") or "") or None)
                cur["strategy"]["custom_code"] = code
            if st.get("custom_name") is not None:
                cur["strategy"]["custom_name"] = str(st["custom_name"]).strip()
            pr = incoming.get("predictor") or {}
            if pr:
                cur.setdefault("predictor", dict(DEFAULT_SETTINGS["predictor"]))
                if pr.get("platform_base_url") not in (None,):
                    cur["predictor"]["platform_base_url"] = \
                        str(pr["platform_base_url"]).strip()
                if pr.get("api_key") and not str(pr["api_key"]).startswith("••••"):
                    cur["predictor"]["api_key"] = str(pr["api_key"]).strip()
                if pr.get("_clear_api_key"):
                    cur["predictor"]["api_key"] = ""
                if "local_cli_enabled" in pr:
                    cur["predictor"]["local_cli_enabled"] = bool(pr["local_cli_enabled"])
                if pr.get("local_cli_command") is not None:
                    cur["predictor"]["local_cli_command"] = \
                        str(pr["local_cli_command"]).strip()
                if pr.get("local_cli_timeout") not in (None, ""):
                    cur["predictor"]["local_cli_timeout"] = max(
                        5, min(300, int(pr["local_cli_timeout"])))
            self.settings.save()
            return self.settings.redacted()

    # ---------- predictors ----------
    def _platform_client(self, override=None):
        cfg = self.settings.data.get("predictor") or {}
        override = override or {}
        key = str(override.get("api_key") or cfg.get("api_key") or "")
        if key.startswith("••••"):
            key = str(cfg.get("api_key") or "")
        base = str(override.get("base_url") or cfg.get("platform_base_url")
                   or DEFAULT_PLATFORM_BASE_URL)
        return PlatformPredictor(base, api_key=key,
                                 transport=self._platform_transport)

    def platform_models(self):
        return {"ok": True, "models": self._platform_client().models()}

    def platform_balance(self, body=None):
        data = self._platform_client(body).balance()
        return {"ok": True, "balance": data}

    def predict_snapshot(self, body):
        body = body or {}
        codes = body.get("codes") or []
        if isinstance(codes, str):
            codes = [c.strip() for c in codes.split(",") if c.strip()]
        for c in codes:
            if not _CODE_RE.match(str(c)):
                raise ValueError(f"invalid code: {c!r}")
        client = self._platform_client(body)
        results, raw = client.predict(codes)
        return {"ok": True, "source": "platform",
                "data_ts": raw.get("data_ts"), "cost_yuan": raw.get("cost_yuan"),
                "balance_yuan": raw.get("balance_yuan"),
                "warning": "平台预测按条计费(美股免费),已实际调用产生费用",
                "results": [
                    {"code": r.get("code"), "prob_up": r.get("prob_up"),
                     "market": r.get("market"), "model": r.get("model"),
                     "threshold": r.get("threshold"), "ts": r.get("ts")}
                    for r in results.values()]}

    def local_predict(self, body):
        body = body or {}
        cfg = self.settings.data.get("predictor") or {}
        tmpl = str(body.get("command") or cfg.get("local_cli_command") or "")
        if not tmpl:
            raise ValueError(
                "local predect command not configured — fill it in SYS settings")
        if not (cfg.get("local_cli_enabled") or body.get("command")):
            raise ValueError("local predect is disabled in settings")
        timeout = body.get("timeout") or cfg.get("local_cli_timeout") or 60
        pred = LocalCliPredictor(tmpl, timeout=float(timeout),
                                 runner=self._local_runner)
        code = str(body.get("code") or "").strip()
        result = pred.predict(code)
        return {"ok": True, "source": "local_cli", "code": result.code,
                "prob_up": result.prob_up,
                "text": (result.detail.get("text") or "")[:4000],
                "json": result.detail.get("json")}

    # ---------- source resolution ----------
    def _resolve_source(self, params):
        src = dict(self.settings.data["data_source"])
        over = params.get("source") if isinstance(params, dict) else None
        if isinstance(over, dict):
            for k in ("type", "base_url", "csv_dir"):
                if over.get(k) not in (None, ""):
                    src[k] = over[k]
        if self.csv_dir and not src.get("csv_dir"):
            src["csv_dir"] = self.csv_dir
        stype = str(src.get("type") or "synthetic").lower()
        if stype not in SOURCE_TYPES:
            raise ValueError(f"source type must be one of {SOURCE_TYPES}")
        src["type"] = stype
        return src

    def _remote(self, base_url):
        base = str(base_url or DEFAULT_BASE_URL).rstrip("/")
        if base not in self._remote_providers:
            self._remote_providers[base] = RemoteProvider(
                base, fetcher=self._remote_fetcher)
        return self._remote_providers[base]

    def _provider(self, params, src):
        stype = src["type"]
        if stype == "csv":
            csv_dir = str(src.get("csv_dir") or self.csv_dir or "")
            if not csv_dir:
                raise ValueError("csv source: set a csv_dir in settings (SYS page)")
            key = (csv_dir, params["days"])
            if key not in self._csv_cache:
                srcp = CsvProvider(csv_dir)
                mem = MemoryProvider()
                for code in srcp.codes():
                    bars = srcp.get_bars(code)[-params["days"]:]
                    if bars:
                        mem.add(code, bars)
                self._csv_cache[key] = mem
            mem = self._csv_cache[key]
            available = mem.codes()
            wanted = [c for c in params["codes"] if c in available] \
                or available[:LIMITS["codes_max"]]
            if not wanted:
                raise ValueError(f"csv source: no bars found in {csv_dir}")
            return mem, wanted, {"type": "csv", "csv_dir": csv_dir}
        if stype == "remote":
            base = str(src.get("base_url") or DEFAULT_BASE_URL)
            prov = self._remote(base)
            # warm the per-code cache concurrently (engine fetches serially)
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=min(6, len(params["codes"]))) as ex:
                list(ex.map(lambda c: prov.get_bars(c, tail=params["days"]),
                            params["codes"]))
            return prov, list(params["codes"]), \
                {"type": "remote", "base_url": base}
        prov = synthetic_provider(codes=params["codes"], seed=params["seed"],
                                  days=params["days"])
        return prov, list(params["codes"]), \
            {"type": "synthetic", "seed": params["seed"]}

    def test_source(self, incoming=None):
        src = self._resolve_source(incoming or {})
        if incoming and isinstance(incoming.get("data_source"), dict):
            src = self._resolve_source({"source": incoming["data_source"]})
        if src["type"] == "remote":
            return self._remote(src.get("base_url")).test_connection()
        if src["type"] == "csv":
            csv_dir = str(src.get("csv_dir") or self.csv_dir or "")
            if not csv_dir:
                return {"ok": False, "error": "csv_dir not set"}
            codes = CsvProvider(csv_dir).codes()
            return {"ok": bool(codes), "type": "csv", "csv_dir": csv_dir,
                    "codes": codes[:50], "n_codes": len(codes),
                    **({} if codes else {"error": "no <CODE>.csv files found"})}
        return {"ok": True, "type": "synthetic", "note": "deterministic local data"}

    def search_source(self, q, incoming_source=None):
        src = self._resolve_source({"source": incoming_source or {}})
        if src["type"] != "remote":
            raise ValueError("instrument search needs the remote data source")
        return self._remote(src.get("base_url")).search(q)

    def markets_source(self, incoming_source=None):
        src = self._resolve_source({"source": incoming_source or {}})
        if src["type"] != "remote":
            raise ValueError("market overview needs the remote data source")
        data = self._remote(src.get("base_url")).markets()
        trim = lambda rows: [{k: r.get(k) for k in
                              ("code", "name", "close", "change_pct", "date")}
                             if isinstance(r, dict) else r for r in (rows or [])]
        return {"headlines": trim(data.get("headlines")),
                "markets": {k: trim(v) for k, v in
                            (data.get("markets") or {}).items()}}

    # ---------- strategy resolution ----------
    def _resolve_strategy(self, params):
        st = self.settings.data["strategy"]
        raw_name = params.get("strategy") or st.get("name") or "ma_cross_example"
        extra_params = {}
        if isinstance(raw_name, dict):  # {"name": ..., "params": {...}}
            extra_params = dict(raw_name.get("params") or {})
            raw_name = raw_name.get("name") or raw_name.get("custom_name") or ""
        name = str(raw_name).strip()
        if st.get("custom_code") and name in (st.get("custom_name"),
                                              "custom", "web_custom"):
            inst = build_custom_strategy(st["custom_code"],
                                         st.get("custom_name") or None)
            return inst, str(getattr(inst, "name", name) or name)
        base = _strategy_registry.get(name)
        if base is None:
            raise ValueError(
                f"unknown strategy {name!r}; available: "
                + ", ".join(_strategy_registry.names()))
        merged = dict(st.get("params") or {})
        merged.update(extra_params)
        for k in ("fast", "slow"):
            if k in params and k not in extra_params:
                merged[k] = params[k]
        merged["target_pct"] = params.get("order_pct", merged.get("target_pct", 20.0))
        try:
            sig = inspect.signature(type(base).__init__)
            kwargs = {k: v for k, v in merged.items() if k in sig.parameters}
        except (TypeError, ValueError):
            kwargs = {}
        try:
            inst = type(base)(**kwargs)
        except Exception:
            inst = base
        return inst, name

    def preview_strategy(self, body):
        code = str((body or {}).get("code") or "")
        name = str((body or {}).get("name") or "") or None
        inst = build_custom_strategy(code, name)
        codes = (body or {}).get("codes") or ["DEMO"]
        if isinstance(codes, str):
            codes = [c.strip() for c in codes.split(",") if c.strip()]
        prov = synthetic_provider(codes=list(codes)[:3], seed=42, days=120)
        by_code = {c: prov.get_bars(c) for c in prov.codes()}
        ctx = {"date": by_code[prov.codes()[0]][-1].date, "universe": prov.codes()}
        sigs = inst.generate(by_code, ctx) or []
        return {"ok": True, "strategy": getattr(inst, "name", "custom"),
                "description": getattr(inst, "description", ""),
                "n_signals": len(sigs),
                "signals": [{"code": s.code, "action": s.action,
                             "score": s.score, "reason": s.reason,
                             "signal_date": s.signal_date} for s in sigs[:50]]}

    # ---------- broker ----------
    def _adapter(self, name=None, credentials=None):
        cfg = self.settings.data["broker"]
        bname = str(name or cfg.get("name") or "none").lower()
        if bname == "none":
            raise BrokerError("no broker selected in settings")
        creds = dict(cfg.get("credentials") or {})
        for k, v in (credentials or {}).items():
            if v and not str(v).startswith("••••"):
                creds[str(k)] = v
        return create_broker(bname, creds, transport=self._broker_transport)

    def test_broker(self, body=None):
        body = body or {}
        try:
            adapter = self._adapter(body.get("name"), body.get("credentials"))
        except BrokerError as e:
            return {"ok": False, "error": str(e)}
        return adapter.test_connection()

    def place_broker_order(self, body):
        body = body or {}
        cfg = self.settings.data["broker"]
        if not cfg.get("enabled"):
            raise PermissionError("broker is not enabled in settings (SYS page)")
        if not cfg.get("live"):
            raise PermissionError(
                "broker live mode is off in settings; enable LIVE deliberately")
        if str(body.get("confirm") or "") != "LIVE":
            raise PermissionError("type LIVE to confirm a real order")
        code = str(body.get("code") or "").strip()
        if not _CODE_RE.match(code):
            raise ValueError(f"invalid code: {code!r}")
        side = str(body.get("side") or "").upper()
        if side not in ("BUY", "SELL"):
            raise ValueError("side must be BUY or SELL")
        shares = float(body.get("shares") or 0)
        if shares <= 0:
            raise ValueError("shares must be > 0")
        price = body.get("price")
        adapter = self._adapter()
        oid = adapter.place_order(code, side, shares,
                                  float(price) if price else None)
        return {"ok": True, "broker": adapter.name, "order_id": oid,
                "code": code, "side": side, "shares": shares,
                "warning": "REAL order submitted — verify in your broker app"}

    # ---------- main payload ----------
    def run_backtest(self, raw_params=None):
        params = validate_params(raw_params or {})
        src = self._resolve_source(params)
        provider, codes, source_info = self._provider(params, src)
        strategy, strat_name = self._resolve_strategy(params)
        cfg = FrameworkConfig(
            capital=params["capital"], order_pct=params["order_pct"],
            max_positions=params["max_positions"],
            max_position_pct=params["max_position_pct"])
        result = run_backtest(provider, strategy, cfg=cfg, codes=codes,
                              market=DEFAULT_MARKET)

        instruments = []
        for code in codes:
            bars = provider.get_bars(code)
            if not bars:
                continue
            last, prev = bars[-1], (bars[-2] if len(bars) > 1 else bars[-1])
            instruments.append({
                "code": code,
                "last": round(last.close, 4),
                "prev_close": round(prev.close, 4),
                "change_pct": round((last.close / prev.close - 1) * 100, 3)
                if prev.close else 0.0,
                "period_pct": round((last.close / bars[0].close - 1) * 100, 3)
                if bars[0].close else 0.0,
                "high": round(max(b.high for b in bars), 4),
                "low": round(min(b.low for b in bars), 4),
                "vol": round(sum(b.vol for b in bars), 2),
                "bars": len(bars),
                "first_date": bars[0].date, "last_date": last.date,
                "spark": [round(b.close, 4) for b in bars[-60:]],
                "closes": [round(b.close, 4) for b in bars],
            })
        instruments.sort(key=lambda x: -x["period_pct"])
        last_prices = {i["code"]: i["last"] for i in instruments}
        snap = result.account.snapshot(last_prices)

        return {
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "source": source_info,
            "params": params,
            "generate": {
                "strategy": strat_name,
                "description": getattr(strategy, "description", ""),
                "execution": "signal T close -> execute T+1 open",
            },
            "metrics": result.metrics,
            "equity": [{"date": d, "asset": round(v, 2)}
                       for d, v in result.equity_curve],
            "drawdown": _drawdown_series(result.equity_curve),
            "instruments": instruments,
            "trades": [{
                "code": t.code, "date": t.date, "side": t.side,
                "price": t.price, "shares": t.shares, "amount": t.amount,
                "fee": t.fee, "reason": t.reason,
                "realized_pnl": t.realized_pnl} for t in result.trades],
            "fees_total": round(sum(t.fee for t in result.trades), 2),
            "positions": [
                {"code": c, **v,
                 "cost": round(
                     (sum(sh * px for _d, sh, px in
                          result.account.lots.get(c, []))
                      / v["shares"]) if v["shares"] else 0.0, 4)}
                for c, v in sorted(snap["positions"].items())],
            "account": {"cash": snap["cash"], "asset": snap["asset"],
                        "realized_pnl": snap["realized_pnl"]},
            "journal": result.journal.recent(200),
            "latest_date": instruments[0]["last_date"] if instruments else None,
        }

    def meta(self):
        return {
            "version": __version__,
            "defaults": DEFAULTS, "limits": LIMITS,
            "source_types": list(SOURCE_TYPES),
            "default_base_url": DEFAULT_BASE_URL,
            "settings": self.settings.redacted(),
            "strategies": strategy_schemas(),
            "brokers": BROKER_PRESETS,
            "predictor": {
                "platform_base_url": DEFAULT_PLATFORM_BASE_URL,
                "api_key_configured": bool(
                    (self.settings.data.get("predictor") or {}).get("api_key")),
                "local_cli_enabled": bool(
                    (self.settings.data.get("predictor") or {}).get("local_cli_enabled")),
                "note": "predictions are charged per result by the platform "
                        "(US free); local predect CLI runs only the "
                        "operator-configured local command",
            },
            "note": "CQquant-community panel. Backtest on synthetic/CSV/remote "
                    "data; live orders only via explicitly enabled broker settings.",
        }


def _serve_static(handler, rel):
    fp = (STATIC_DIR / rel).resolve()
    if STATIC_DIR.resolve() not in fp.parents and fp != (STATIC_DIR / "index.html").resolve():
        handler.send_error(403)
        return
    if not fp.is_file():
        handler.send_error(404)
        return
    data = fp.read_bytes()
    ctype = mimetypes.guess_type(fp.name)[0] or "application/octet-stream"
    handler.send_response(200)
    handler.send_header("Content-Type", ctype)
    handler.send_header("Content-Length", str(len(data)))
    handler.send_header("Cache-Control", "no-cache")
    handler.end_headers()
    handler.wfile.write(data)


def make_handler(service):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # quiet
            pass

        def _json(self, obj, status=200):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            if not n:
                return {}
            return json.loads(self.rfile.read(n).decode("utf-8"))

        def _backtest(self):
            try:
                if self.command == "POST":
                    raw = self._body()
                else:
                    qs = parse_qs(urlparse(self.path).query)
                    raw = {k: v[0] for k, v in qs.items()}
                    if "codes" in raw:
                        raw["codes"] = raw["codes"].split(",")
                    src = {k: raw.pop(k) for k in
                           ("source_type", "base_url", "csv_dir") if k in raw}
                    if src:
                        raw["source"] = {
                            **({"type": src["source_type"]} if "source_type" in src else {}),
                            **({k: src[k] for k in ("base_url", "csv_dir") if k in src})}
                self._json(service.run_backtest(raw))
            except (ValueError, TypeError, json.JSONDecodeError) as e:
                self._json({"error": str(e)}, 400)
            except RuntimeError as e:  # upstream fetch failure etc.
                self._json({"error": str(e)}, 502)

        def _guarded(self, fn, status_map=None):
            try:
                self._json(fn())
            except PermissionError as e:
                self._json({"ok": False, "error": str(e)}, 403)
            except (ValueError, TypeError, json.JSONDecodeError,
                    CustomStrategyError) as e:
                self._json({"ok": False, "error": str(e)}, 400)
            except BrokerError as e:
                self._json({"ok": False, "error": str(e)}, 502)
            except PlatformError as e:
                self._json({"ok": False, "error": str(e),
                            "retry_after": e.retry_after},
                           400 if (e.status or 500) < 500 else 502)
            except RuntimeError as e:  # incl. LocalCliError
                self._json({"ok": False, "error": str(e)}, 502)

        def do_GET(self):
            parsed = urlparse(self.path)
            path = parsed.path
            if path in ("/", "/index.html"):
                _serve_static(self, "index.html")
            elif path.startswith("/static/"):
                _serve_static(self, path[len("/static/"):])
            elif path == "/api/health":
                self._json({"status": "ok", "version": __version__,
                            "app": "CQquant-community"})
            elif path == "/api/meta":
                self._json(service.meta())
            elif path == "/api/settings":
                self._json(service.get_settings())
            elif path == "/api/strategies":
                self._json({"strategies": strategy_schemas()})
            elif path == "/api/source/search":
                qs = parse_qs(parsed.query)
                q = qs.get("q", [""])[0]
                src = {k: qs[k][0] for k in ("type", "base_url", "csv_dir") if k in qs}
                self._guarded(lambda: {"results": service.search_source(q, src)})
            elif path == "/api/source/markets":
                qs = parse_qs(parsed.query)
                src = {k: qs[k][0] for k in ("type", "base_url", "csv_dir") if k in qs}
                self._guarded(lambda: service.markets_source(src))
            elif path == "/api/backtest":
                self._backtest()
            elif path == "/api/predict/models":
                self._guarded(lambda: service.platform_models())
            else:
                self.send_error(404)

        def do_POST(self):
            path = urlparse(self.path).path
            if path == "/api/backtest":
                self._backtest()
            elif path == "/api/settings":
                self._guarded(lambda: service.update_settings(self._body()))
            elif path == "/api/source/test":
                self._guarded(lambda: service.test_source(self._body()))
            elif path == "/api/strategies/preview":
                self._guarded(lambda: service.preview_strategy(self._body()))
            elif path == "/api/broker/test":
                self._guarded(lambda: service.test_broker(self._body()))
            elif path == "/api/broker/order":
                self._guarded(lambda: service.place_broker_order(self._body()))
            elif path == "/api/predict":
                self._guarded(lambda: service.predict_snapshot(self._body()))
            elif path == "/api/predict/balance":
                self._guarded(lambda: service.platform_balance(self._body()))
            elif path == "/api/predict/local":
                self._guarded(lambda: service.local_predict(self._body()))
            else:
                self.send_error(404)

    return Handler


def create_server(host="127.0.0.1", port=8765, csv_dir=None, service=None,
                  settings_path=None, remote_fetcher=None, broker_transport=None,
                  platform_transport=None, local_runner=None):
    svc = service or DashboardService(csv_dir=csv_dir,
                                      settings_path=settings_path,
                                      remote_fetcher=remote_fetcher,
                                      broker_transport=broker_transport,
                                      platform_transport=platform_transport,
                                      local_runner=local_runner)
    return ThreadingHTTPServer((host, int(port)), make_handler(svc))


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="cqquant-web",
        description="CQquant-community dashboard (start server; settings in the web UI)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--csv-dir", help="default CSV bars directory (overridable in SYS settings)")
    ap.add_argument("--settings-file", default="cqquant-settings.local.json",
                    help="local settings file (0600; broker keys stay here)")
    ap.add_argument("--in-memory-settings", action="store_true",
                    help="do not persist settings to disk")
    args = ap.parse_args(argv)
    server = create_server(
        args.host, args.port, csv_dir=args.csv_dir,
        settings_path=None if args.in_memory_settings else args.settings_file)
    print(f"CQquant-community dashboard http://{args.host}:{server.server_address[1]}/ "
          "(configure data source / broker / strategy in the SYS page)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
