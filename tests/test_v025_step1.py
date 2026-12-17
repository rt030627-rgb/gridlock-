"""v0.2.5 Step 1 tests: golden digest snapshot, export scale, MotW helpers."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = {"origin": "http://127.0.0.1:8787"}


def test_golden_digest_snapshot_exists_and_matches():
    """The v0.2.5 digest-change==0 gate: snapshot present and recomputes equal."""
    import subprocess

    snap = ROOT / "reports" / "golden_digests_v020.json"
    assert snap.exists(), "golden digest snapshot missing"
    data = json.loads(snap.read_text(encoding="utf-8"))
    assert data["cases"] and len(data["cases"]) >= 8
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "golden_digests.py"), "--check"],
                       capture_output=True, text=True, cwd=str(ROOT))
    assert p.returncode == 0, p.stdout + p.stderr


def test_export_scale_4x_and_8x_nearest(tmp_path):
    import numpy as np
    from PIL import Image
    from fastapi.testclient import TestClient

    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    STATIC = ROOT / "gridlock" / "server" / "static"
    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, STATIC)
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    r = c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=ORIGIN)
    assert r.status_code == 200
    r = c.post("/api/projects", json={"id": "sc"}, headers=ORIGIN)
    assert r.status_code == 200, r.text

    # upload a small clean 8x8-cell image (pitch 4 -> 32px)
    arr = np.full((32, 32, 3), 255, dtype=np.uint8)
    arr[4:16, 4:16] = (20, 20, 24)
    arr[16:28, 16:28] = (230, 140, 20)
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    r = c.post("/api/projects/sc/image", content=buf.getvalue(),
               headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]

    r = c.post("/api/projects/sc/stage-a/preview",
               json={"palette_size": 4}, headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]

    r1 = c.post("/api/projects/sc/export?format=png", headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r1.status_code == 200
    im1 = Image.open(io.BytesIO(r1.content))
    w1, h1 = im1.size
    assert im1.mode == "P"
    assert "@" not in r1.headers["content-disposition"]

    r4 = c.post("/api/projects/sc/export?format=png&scale=4",
                headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r4.status_code == 200, r4.text
    assert "@4x" in r4.headers["content-disposition"]
    im4 = Image.open(io.BytesIO(r4.content))
    assert im4.size == (w1 * 4, h1 * 4) and im4.mode == "P"
    a1 = np.array(im1)
    a4 = np.array(im4)
    assert np.array_equal(a4, np.repeat(np.repeat(a1, 4, axis=0), 4, axis=1))

    r8 = c.post("/api/projects/sc/export?format=png&scale=8",
                headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r8.status_code == 200
    assert Image.open(io.BytesIO(r8.content)).size == (w1 * 8, h1 * 8)

    rz = c.post("/api/projects/sc/export?format=zip&scale=4",
                headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert rz.status_code == 200 and "@4x" in rz.headers["content-disposition"]

    bad = c.post("/api/projects/sc/export?format=png&scale=3",
                 headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert bad.status_code == 400


def test_motw_helpers_and_popup_path(monkeypatch):
    sys.path.insert(0, str(ROOT / "packaging"))
    import entrypoint as ep

    assert "Unblock-File" in ep._unblock_command(r"C:\Users\me\GridLock")
    assert "Get-ChildItem" in ep._unblock_command(r"C:\Users\me\GridLock")
    assert ep._is_motw_error(RuntimeError("Failed to resolve Python.Runtime.Loader.Initialize"))
    assert not ep._is_motw_error(RuntimeError("something else"))
    msg = ep._motw_message(r"C:\Apps\GridLock", r"C:\Users\me\.gridlock\logs\app.log")
    assert "Unblock-File" in msg and "차단 해제" in msg and r"C:\Apps\GridLock" in msg

    # entrypoint: frozen + MotW RuntimeError -> message box shown, returns 1, no crash path
    called = {}

    def fake_box(title, text):
        called["title"], called["text"] = title, text

    monkeypatch.setattr(ep, "_message_box", fake_box)
    monkeypatch.setattr(ep, "_ensure_import_path", lambda: None)
    monkeypatch.setattr(ep, "InstanceLock", lambda *a, **k: type("L", (), {
        "acquire": lambda self: True, "release": lambda self: None})())
    monkeypatch.setattr(sys, "frozen", True, raising=False)

    import gridlock.server.app as appmod

    def boom(*a, **k):
        raise RuntimeError("Failed to resolve Python.Runtime.Loader.Initialize")

    monkeypatch.setattr(appmod, "serve", boom)
    rc = ep.main([])
    assert rc == 1
    assert "Unblock-File" in called.get("text", "")
