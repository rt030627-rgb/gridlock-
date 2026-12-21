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
    # v0.5.9: Korean text only for a Korean OS locale; English is the default
    msg = ep._motw_message(r"C:\Apps\GridLock", r"C:\Users\me\.gridlock\logs\app.log", "ko_KR")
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


def test_entrypoint_has_no_toplevel_webview_import():
    """Addendum §7: a top-level `import webview` would run before the MotW
    error handler is installed; the import must stay lazy."""
    import ast

    src = (ROOT / "packaging" / "entrypoint.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in tree.body:
        if isinstance(node, ast.Import):
            for a in node.names:
                assert a.name.split(".")[0] != "webview", "top-level import webview"
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split(".")[0] != "webview", "top-level from webview"
    # no webview import anywhere in entrypoint at all
    assert "import webview" not in src


def test_golden_bench_snapshot_exists():
    snap = ROOT / "reports" / "golden_digests.json"
    assert snap.exists(), "reports/golden_digests.json missing"
    data = json.loads(snap.read_text(encoding="utf-8"))
    assert data["n_cases"] >= 160
    assert any(k.startswith("orig/") for k in data["cases"])
    assert any(k.startswith("corrupt/") for k in data["cases"])


def test_profile_report_exists():
    p = ROOT / "reports" / "m4_profile.json"
    assert p.exists()
    rep = json.loads(p.read_text(encoding="utf-8"))
    assert [c["side"] for c in rep["cases"]] == [1024, 4000]
    for c in rep["cases"]:
        assert c["recover_grid_ms"] > 0
        for key in ("profiles", "candidates", "phase_scan", "score_terms_rest"):
            assert key in c["a1_breakdown_ms"]


def test_mem_budget_verdict_uses_os_peak_primary():
    sys.path.insert(0, str(ROOT / "scripts"))
    import mem_budget

    assert mem_budget.verdict({"vmhwm_delta_stage_a_mb": 77.0,
                               "tracemalloc_peak_mb": 137.5}) == "PASS"
    assert mem_budget.verdict({"vmhwm_delta_stage_a_mb": 85.0,
                               "tracemalloc_peak_mb": 100.0}) == "FAIL"
    assert mem_budget.verdict({"vmhwm_delta_stage_a_mb": 50.0,
                               "tracemalloc_peak_mb": 160.0}) == "FAIL"


def test_slider_debounce_is_150ms():
    js = (ROOT / "gridlock" / "server" / "static" / "js" / "app.js").read_text(encoding="utf-8")
    assert "state.previewTimer = setTimeout(requestPreview, 150)" in js


def test_rgba_cache_keeps_one_project(tmp_path):
    """v0.2.5 Step 2: LRU(1) source RGBA cache in studio."""
    from PIL import Image

    from gridlock.server.studio import clear_rgba_cache, load_rgba_cached

    class _Store:
        pass

    st = _Store()
    p1 = tmp_path / "a.png"
    p2 = tmp_path / "b.png"
    Image.new("RGB", (8, 8), (255, 0, 0)).save(p1)
    Image.new("RGB", (4, 4), (0, 255, 0)).save(p2)
    clear_rgba_cache()
    a = load_rgba_cached(st, "p1", p1)
    assert load_rgba_cached(st, "p1", p1) is a  # same object on cache hit
    b = load_rgba_cached(st, "p2", p2)
    assert b.shape == (4, 4, 4)
    c = load_rgba_cached(st, "p1", p1)
    assert c is not a  # cache holds only the most recent project
    clear_rgba_cache()


def test_oklab_arr_matches_scalar_bitwise():
    import numpy as np

    from gridlock.color_arr import rgb8_to_oklab_arr
    from gridlock.color_space import srgb8_to_oklab

    a = np.random.default_rng(5).integers(0, 256, (40, 3), dtype=np.uint8)
    arr = rgb8_to_oklab_arr(a)
    scal = np.array([srgb8_to_oklab(tuple(int(v) for v in row)) for row in a])
    assert np.max(np.abs(arr - scal)) < 1e-12


def test_legacy_paths_removed():
    """v0.2.5 Step 2 legacy cleanup: studio zero-grid branch and stage_b None path."""
    import numpy as np
    import pytest as _pt

    from gridlock.stage_b import correct_height

    src = (ROOT / "gridlock" / "server" / "studio.py").read_text(encoding="utf-8")
    assert "legacy behaviour" not in src
    with _pt.raises(ValueError):
        correct_height(np.zeros((4, 4), dtype=np.uint8), 8, ["#000000"])
