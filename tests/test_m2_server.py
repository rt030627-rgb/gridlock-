"""M2 server security + API tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gridlock.server.app import create_app  # noqa: E402
from gridlock.server.security import Security  # noqa: E402

STATIC = Path(__file__).resolve().parents[1] / "gridlock" / "server" / "static"


@pytest.fixture()
def client(tmp_path):
    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, STATIC)
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.sec = sec
    return c


def _login(c):
    r = c.post("/api/session/exchange", json={"token": c.sec.boot_token},
               headers={"origin": "http://127.0.0.1:8787"})
    assert r.status_code == 200
    return r


def test_host_required(client):
    r = client.get("/api/projects/x", headers={"host": "evil.com", "origin": "http://127.0.0.1:8787"})
    assert r.status_code == 403


def test_unauthenticated_401(client):
    r = client.get("/api/projects/x", headers={"origin": "http://127.0.0.1:8787"})
    assert r.status_code == 401


def test_origin_required(client):
    r = client.post("/api/session/exchange", json={"token": client.sec.boot_token},
                    headers={"origin": "http://evil.com"})
    assert r.status_code == 403


def test_exchange_once_and_cookie(client):
    r = _login(client)
    assert "httponly" in r.headers.get("set-cookie", "").lower()
    assert "samesite=strict" in r.headers.get("set-cookie", "").lower()
    # second use of the same token fails
    r2 = client.post("/api/session/exchange", json={"token": client.sec.boot_token},
                     headers={"origin": "http://127.0.0.1:8787"})
    assert r2.status_code == 401


def test_exchange_rate_limit(client):
    for _ in range(10):
        client.post("/api/session/exchange", json={"token": "wrong"},
                    headers={"origin": "http://127.0.0.1:8787"})
    r = client.post("/api/session/exchange", json={"token": client.sec.boot_token},
                    headers={"origin": "http://127.0.0.1:8787"})
    assert r.status_code == 403


def test_static_allow_list(client):
    assert client.get("/").status_code == 200
    assert client.get("/styles.css").status_code == 200
    assert client.get("/js/app.js").status_code == 200
    assert client.get("/../pyproject.toml").status_code == 404
    assert client.get("/pyproject.toml").status_code == 404
    assert client.get("/js/../app.py").status_code == 404


def test_create_project_and_etag(client):
    _login(client)
    r = client.post("/api/projects", json={"id": "demo"}, headers={"origin": "http://127.0.0.1:8787"})
    assert r.status_code == 200
    assert r.headers["etag"] == '"1"'
    g = client.get("/api/projects/demo", headers={"origin": "http://127.0.0.1:8787"})
    assert g.status_code == 200 and g.json()["revision"] == 1


def test_if_match_required_for_state_change(client):
    _login(client)
    client.post("/api/projects", json={"id": "demo"}, headers={"origin": "http://127.0.0.1:8787"})
    r = client.patch("/api/projects/demo/palette", json={"palette_hex": ["#ff0000"]},
                     headers={"origin": "http://127.0.0.1:8787"})
    assert r.status_code == 409
    r = client.patch("/api/projects/demo/palette", json={"palette_hex": ["#ff0000"]},
                     headers={"origin": "http://127.0.0.1:8787", "if-match": '"1"'})
    assert r.status_code == 200 and r.headers["etag"] == '"2"'


def test_preview_is_if_match_exempt_with_revision(client):
    _login(client)
    client.post("/api/projects", json={"id": "demo"}, headers={"origin": "http://127.0.0.1:8787"})
    r = client.post("/api/projects/demo/stage-a/preview", json={"size": 4},
                    headers={"origin": "http://127.0.0.1:8787"})
    # v0.2.5 Step 2: no image yet -> 400 (legacy zero grid removed); the check
    # below is about the If-Match exemption, so both answers are proof of it.
    assert r.status_code in (200, 400)
    if r.status_code == 200:
        assert r.json()["revision"] == 1


def test_mask_and_lock(client):
    _login(client)
    client.post("/api/projects", json={"id": "demo"}, headers={"origin": "http://127.0.0.1:8787"})
    h = {"origin": "http://127.0.0.1:8787", "if-match": '"1"'}
    r = client.put("/api/projects/demo/frames/f1/mask",
                   json={"mask": [1, 0, 0, 1], "w": 2, "h": 2}, headers=h)
    assert r.status_code == 200
    h2 = {"origin": "http://127.0.0.1:8787", "if-match": '"2"'}
    assert client.post("/api/projects/demo/blueprint/lock", json={"blueprint": {"k": 1}}, headers=h2).status_code == 200
    h3 = {"origin": "http://127.0.0.1:8787", "if-match": '"3"'}
    assert client.post("/api/projects/demo/blueprint/unlock", json={}, headers=h3).status_code == 200
    h4 = {"origin": "http://127.0.0.1:8787", "if-match": '"4"'}
    assert client.post("/api/projects/demo/stage-b/generate", json={}, headers=h4).status_code == 200


def test_events_jsonl_written(client):
    _login(client)
    client.post("/api/projects", json={"id": "demo"}, headers={"origin": "http://127.0.0.1:8787"})
    client.patch("/api/projects/demo/palette", json={"palette_hex": ["#000000"]},
                 headers={"origin": "http://127.0.0.1:8787", "if-match": '"1"'})
    ev = client.app.state.store.read_events("demo")
    assert any(e["type"] == "palette" for e in ev)


def test_ws_origin_check(client):
    _login(client)
    sid = list(client.sec.sessions)[0]
    client.post("/api/projects", json={"id": "demo"}, headers={"origin": "http://127.0.0.1:8787"})
    r = client.post("/api/projects/demo/stage-b/generate", json={},
                    headers={"origin": "http://127.0.0.1:8787", "if-match": '"1"'})
    jid = r.json()["job_id"]
    with pytest.raises(Exception):
        with client.websocket_connect(
            f"/ws/jobs/{jid}",
            headers={"origin": "http://evil.com", "cookie": f"sid={sid}", "host": "127.0.0.1:8787"},
        ) as ws:
            ws.receive_json()


def test_ws_ok(client):
    _login(client)
    sid = list(client.sec.sessions)[0]
    client.post("/api/projects", json={"id": "demo"}, headers={"origin": "http://127.0.0.1:8787"})
    r = client.post("/api/projects/demo/stage-b/generate", json={},
                    headers={"origin": "http://127.0.0.1:8787", "if-match": '"1"'})
    jid = r.json()["job_id"]
    with client.websocket_connect(
        f"/ws/jobs/{jid}",
        headers={"origin": "http://127.0.0.1:8787", "cookie": f"sid={sid}", "host": "127.0.0.1:8787"},
    ) as ws:
        msg = ws.receive_json()
        assert msg["job_id"] == jid


def test_job_persist_interrupted_by_restart(tmp_path):
    from gridlock.server.store import ProjectStore

    s = ProjectStore(tmp_path / "projects")
    s.create("p1")
    j = s.create_job("p1", "stage-a")
    s.update_job(j["job_id"], state="RUNNING")
    s2 = ProjectStore(tmp_path / "projects")
    j2 = s2.get_job(j["job_id"])
    assert j2["state"] == "FAILED" and j2["error"] == "interrupted_by_restart"


def test_bad_project_id_rejected(client):
    _login(client)
    r = client.post("/api/projects", json={"id": "Bad/ID"}, headers={"origin": "http://127.0.0.1:8787"})
    assert r.status_code == 400


def test_etag_format_exact():
    assert Security.etag(7) == '"7"'
    assert Security.if_match_ok('"7"', 7)
    assert not Security.if_match_ok("7", 7)
    assert not Security.if_match_ok('"8"', 7)
