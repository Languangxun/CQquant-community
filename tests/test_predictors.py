"""Platform predictor client, local predect CLI, prob strategy causality."""
import json

import pytest

from aiquant.core.types import Bar
from aiquant.data.synthetic import business_days
from aiquant.predictors import (LocalCliPredictor, PlatformError,
                                PlatformPredictor)
from aiquant.predictors.local_cli import LocalCliError
from aiquant.strategies.example_ma_cross import PlatformProbExample
from aiquant.web.app import DashboardService


class FakePlatformTransport:
    def __init__(self):
        self.calls = []

    def __call__(self, method, url, headers=None, body=None, timeout=15):
        self.calls.append({"method": method, "url": url,
                           "headers": headers or {}, "body": body})
        if url.endswith("/health"):
            return 200, {"status": "ok"}, {}
        if url.endswith("/v1/models"):
            assert "Authorization" not in (headers or {})
            return 200, {"object": "list", "data": [
                {"id": "model-x", "description": "demo model"}]}, {}
        if url.endswith("/v1/balance"):
            return 200, {"balance_yuan": 9.9, "rate_limit_seconds": 2}, {}
        if url.endswith("/v1/predict"):
            assert headers["Authorization"].startswith("Bearer test")
            codes = json.loads(body)["codes"]
            return 200, {"object": "prediction", "cost_yuan": 0.25,
                         "balance_yuan": 9.65,
                         "results": [{"code": c, "prob_up": 0.62,
                                       "market": "us", "model": "model-x",
                                       "threshold": 0.55, "ts": "2026-01-05"}
                                      for c in codes]}, {}
        return 404, {"error": {"message": "not found"}}, {}


def test_platform_client_flow():
    t = FakePlatformTransport()
    c = PlatformPredictor("https://example.test/platform", api_key="testkey1",
                          transport=t)
    assert c.health()["status"] == "ok"
    assert c.models()[0]["id"] == "model-x"
    assert c.balance()["balance_yuan"] == 9.9
    results, raw = c.predict(["us:AAPL", "us:AAPL", "hk:00700"])
    # deduped to 2 codes in one call
    sent = json.loads(t.calls[-1]["body"])["codes"]
    assert sent == ["us:AAPL", "hk:00700"]
    assert results["us:AAPL"]["prob_up"] == 0.62
    assert raw["cost_yuan"] == 0.25


def test_platform_client_errors_and_no_key():
    c = PlatformPredictor("https://example.test/platform", api_key="",
                          transport=FakePlatformTransport())
    with pytest.raises(PlatformError, match="no platform API key"):
        c.predict(["us:AAPL"])

    def rate_limited(method, url, headers=None, body=None, timeout=15):
        return 429, {"error": {"message": "too frequent",
                                "retry_after": 1.5}}, {"Retry-After": "2"}
    c2 = PlatformPredictor("https://example.test/platform", api_key="testkey2",
                           transport=rate_limited)
    with pytest.raises(PlatformError) as ei:
        c2.predict(["us:AAPL"])
    assert ei.value.status == 429 and ei.value.retry_after == 1.5

    with pytest.raises(ValueError):
        PlatformPredictor("ftp://x")


class FakeProc:
    def __init__(self, stdout="", stderr="", returncode=0):
        self.stdout, self.stderr, self.returncode = stdout, stderr, returncode


def test_local_cli_predictor_argv_and_json():
    seen = {}

    def runner(argv, timeout):
        seen["argv"] = argv
        return FakeProc(stdout='{"prob_up": 0.71, "note": "ok"}')

    p = LocalCliPredictor("python3 /local/predect.py {code}", runner=runner)
    r = p.predict("sh600519")
    assert seen["argv"] == ["python3", "/local/predect.py", "sh600519"]
    assert r.prob_up == 0.71 and r.source == "local_cli"


def test_local_cli_predictor_text_and_failures():
    p = LocalCliPredictor("python3 /x.py {code}",
                          runner=lambda argv, timeout: FakeProc(stdout="报告文本"))
    r = p.predict("us:AAPL")
    assert r.prob_up is None and "报告文本" in r.detail["text"]

    bad = LocalCliPredictor("python3 /x.py {code}",
                            runner=lambda argv, timeout: FakeProc(stderr="boom", returncode=2))
    with pytest.raises(LocalCliError, match="boom"):
        bad.predict("us:AAPL")
    with pytest.raises(LocalCliError):
        LocalCliPredictor("python3 /x.py")  # missing {code}
    with pytest.raises(LocalCliError):
        p.predict("../etc/passwd")


def _bars(code="us:AAPL", n=10):
    return [Bar(code=code, date=d, open=10, high=10, low=10, close=10.0 + i * 0.1,
                vol=100) for i, d in enumerate(business_days("2024-01-02", n))]


def test_platform_strategy_causality_and_silence():
    calls = []

    def provider(code, date):
        calls.append((code, date))
        return 0.9 if date <= "2024-01-10" else 0.1

    s = PlatformProbExample(prob_provider=provider)
    bars = _bars()
    sigs = s.generate({"us:AAPL": bars}, {"date": bars[5].date})
    assert [x.action for x in sigs] == ["BUY"]
    # provider only ever asked about the signal date, never the future
    assert all(d <= bars[5].date for _c, d in calls)
    # no provider -> silent (plain backtest safety)
    assert PlatformProbExample().generate({"us:AAPL": bars}, {"date": bars[-1].date}) == []


def test_service_predict_snapshot_and_settings_key_masking(tmp_path):
    t = FakePlatformTransport()
    svc = DashboardService(settings_path=str(tmp_path / "s.json"),
                           platform_transport=t)
    saved = svc.update_settings({"predictor": {"api_key": "testsecret-abcd"}})
    assert saved["predictor"]["api_key"] == "••••abcd"
    assert saved["predictor"]["api_key_configured"] is True
    out = svc.predict_snapshot({"codes": ["us:AAPL"]})
    assert out["ok"] is True and out["results"][0]["prob_up"] == 0.62
    assert out["cost_yuan"] == 0.25
    models = svc.platform_models()
    assert models["models"][0]["id"] == "model-x"


def test_service_local_predict_via_fake_runner():
    svc = DashboardService()
    svc.update_settings({"predictor": {
        "local_cli_enabled": True,
        "local_cli_command": "python3 /local/predect.py {code}"}})
    svc._local_runner = lambda argv, timeout: FakeProc(stdout="本地报告 sh600519")
    out = svc.local_predict({"code": "sh600519"})
    assert out["ok"] is True and "本地报告" in out["text"]


def test_default_codes_are_real_and_source_remote():
    from aiquant.web.app import DEFAULTS, DEFAULT_SETTINGS
    assert "sh600519" in DEFAULTS["codes"]
    assert any(":" in c or c.startswith(("sh", "sz")) for c in DEFAULTS["codes"])
    assert all(c not in ("DEMO", "AAA", "BBB", "CCC") for c in DEFAULTS["codes"])
    assert DEFAULT_SETTINGS["data_source"]["type"] == "remote"
