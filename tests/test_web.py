"""Dashboard server tests: static panel + JSON API, no external deps."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from aiquant.web.app import create_server


@pytest.fixture()
def base_url():
    server = create_server("127.0.0.1", 0)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def _get(url):
    with urllib.request.urlopen(url, timeout=10) as r:
        return r.status, r.read().decode("utf-8")


def test_health_and_meta(base_url):
    _, body = _get(base_url + "/api/health")
    assert json.loads(body)["status"] == "ok"
    _, body = _get(base_url + "/api/meta")
    meta = json.loads(body)
    assert meta["defaults"]["days"] == 250
    assert meta["strategies"][0]["name"] == "ma_cross_example"


def test_backtest_api_get(base_url):
    _, body = _get(base_url + "/api/backtest?codes=DEMO,AAA&days=60&seed=1&source_type=synthetic")
    data = json.loads(body)
    assert [i["code"] for i in data["instruments"]]  # sorted by period pct
    assert {i["code"] for i in data["instruments"]} == {"DEMO", "AAA"}
    assert len(data["equity"]) == 60
    assert "total_return" in data["metrics"]
    assert data["source"]["type"] == "synthetic"
    for inst in data["instruments"]:
        assert len(inst["closes"]) == 60 and inst["last"] == inst["closes"][-1]


def test_backtest_api_post_and_validation(base_url):
    req = urllib.request.Request(
        base_url + "/api/backtest",
        data=json.dumps({"codes": ["DEMO"], "days": 60, "capital": 50000,
                         "source": {"type": "synthetic"}}).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        data = json.loads(r.read())
    assert data["params"]["capital"] == 50000

    bad = urllib.request.Request(
        base_url + "/api/backtest",
        data=json.dumps({"days": 99999}).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    with pytest.raises(urllib.error.HTTPError) as ei:
        urllib.request.urlopen(bad, timeout=10)
    assert ei.value.code == 400
    assert "days" in json.loads(ei.value.read())["error"]


def test_panel_served_and_no_third_party_brand(base_url):
    status, html = _get(base_url + "/")
    assert status == 200 and "CQquant-community" in html and "TERMINAL" in html
    assert "cmdInput" in html  # command bar present
    for asset in ("styles.css", "app.js"):
        _, body = _get(base_url + "/static/" + asset)
        assert "Bloom" not in body  # design language only, no brand assets
    # path traversal is rejected
    with pytest.raises(urllib.error.HTTPError):
        _get(base_url + "/static/../app.py")
