"""StockModel-style probability API client (stdlib urllib only).

Contract (public docs at ``<base>/docs``):

    POST <base>/v1/predict   Authorization: Bearer <key>
                             {"codes": ["sh600519", "hk:00700"]}
                             -> {results:[{code, prob_up, market,
                                model, threshold}], cost_yuan, ...}
    GET  <base>/v1/models    no auth, metadata only
    GET  <base>/v1/balance   Authorization: Bearer <key>
    GET  <base>/health       no auth

Billing/rate-limit notes surfaced to callers: per-result pricing,
``402`` insufficient balance, ``429`` rate limited (``Retry-After``),
failures are not charged server-side. This client treats the model as
a black box: it only reads ``prob_up``/``threshold``/metadata fields.
"""
import json
import urllib.error
import urllib.request

DEFAULT_PLATFORM_BASE_URL = "https://quant.tail6a6cc8.ts.net/platform"


class PlatformError(RuntimeError):
    def __init__(self, message, status=None, retry_after=None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


def _urllib_transport(method, url, headers=None, body=None, timeout=15):
    data = body.encode("utf-8") if isinstance(body, str) else body
    req = urllib.request.Request(url, data=data, method=method,
                                 headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8")
            return r.status, (json.loads(raw) if raw else {}), dict(r.headers or {})
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "ignore")
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = {"error": raw}
        return e.code, payload, dict(e.headers or {})


def _error_from(status, data, headers):
    err = data.get("error") if isinstance(data, dict) else None
    if isinstance(err, dict):
        msg = err.get("message") or err.get("type") or str(err)
        retry = err.get("retry_after") or (headers or {}).get("Retry-After")
    else:
        msg = str(err or data)
        retry = (headers or {}).get("Retry-After")
    hints = {
        401: " (check the API key in SYS settings)",
        402: " (insufficient balance — top up in the console)",
        403: " (this market/predictor is not enabled for the account)",
        429: " (rate limited — wait and retry)",
    }
    return PlatformError(f"platform HTTP {status}: {msg}{hints.get(status, '')}",
                         status=status,
                         retry_after=float(retry) if retry else None)


class PlatformPredictor:
    name = "platform"

    def __init__(self, base_url=DEFAULT_PLATFORM_BASE_URL, api_key="",
                 timeout=15, transport=None):
        base = str(base_url or DEFAULT_PLATFORM_BASE_URL).strip().rstrip("/")
        if not base.startswith(("http://", "https://")):
            raise ValueError("platform base_url must start with http:// or https://")
        self.base_url = base
        self.api_key = str(api_key or "")
        self.timeout = float(timeout)
        self._t = transport or _urllib_transport

    # ---------- helpers ----------
    def _call(self, method, path, body_obj=None, auth=True):
        headers = {"Accept": "application/json"}
        body = None
        if body_obj is not None:
            body = json.dumps(body_obj, ensure_ascii=False)
            headers["Content-Type"] = "application/json"
        if auth:
            if not self.api_key:
                raise PlatformError(
                    "no platform API key configured — fill it in SYS settings")
            headers["Authorization"] = f"Bearer {self.api_key}"
        status, data, resp_headers = self._t(
            method, self.base_url + path, headers, body, self.timeout) \
            if _accepts_timeout(self._t) else self._t(method, self.base_url + path,
                                                      headers, body)
        if status >= 400:
            raise _error_from(status, data if isinstance(data, dict) else {}, resp_headers)
        return data

    # ---------- API ----------
    def health(self):
        return self._call("GET", "/health", auth=False)

    def models(self):
        data = self._call("GET", "/v1/models", auth=False)
        return data.get("data") or []

    def balance(self):
        return self._call("GET", "/v1/balance")

    def predict(self, codes):
        """Return ({code: result-dict}, raw-response). Max 50, deduped."""
        seen, uniq = set(), []
        for c in codes or []:
            c = str(c).strip()
            if c and c not in seen:
                seen.add(c)
                uniq.append(c)
        if len(uniq) > 50:
            raise ValueError("predict: at most 50 codes per call")
        data = self._call("POST", "/v1/predict", {"codes": uniq})
        out = {}
        for r in data.get("results") or []:
            if isinstance(r, dict) and r.get("code"):
                out[str(r["code"])] = r
        return out, data


def _accepts_timeout(fn):
    import inspect
    try:
        return "timeout" in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
