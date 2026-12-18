"""v0.4.0 tests: real-use bugs fixed (frame switch, % overlay, pixelize fast path,
pixelize clamp, manual input UX, clipboard copy)."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = {"origin": "http://127.0.0.1:8787"}
STATIC = ROOT / "gridlock" / "server" / "static"


def _png_bytes(cols=8, rows=6, k=4, seed=0):
    from PIL import Image

    arr = np.full((rows * k, cols * k, 4), 255, dtype=np.uint8)
    for cy in range(rows):
        for cx in range(cols):
            if 1 <= cx < cols - 1 and 1 <= cy < rows - 1:
                c = (230, 140, 20) if (cx + cy + seed) % 2 == 0 else (20, 20, 24)
                arr[cy * k:(cy + 1) * k, cx * k:(cx + 1) * k, :3] = c
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


def _client(tmp_path):
    from fastapi.testclient import TestClient
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, STATIC)
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.sec = sec
    r = c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=ORIGIN)
    assert r.status_code == 200
    return c


def _setup(tmp_path, pid="v4"):
    from gridlock.server import sheet as sheet_mod
    from gridlock.server import progress as progress_mod

    sheet_mod.reset_jobs_for_tests()
    progress_mod.reset_progress_for_tests()
    c = _client(tmp_path)
    c.post("/api/projects", json={"id": pid}, headers=ORIGIN)
    r = c.post(f"/api/projects/{pid}/image", content=_png_bytes(seed=0),
               headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200, r.text
    return c, r.json()["revision"]


# --- 3) pixelize upload fast path (skips snap A1) ---------------------------


def test_upload_mode_pixelize_runs_pixelize_only(tmp_path):
    from gridlock.server import studio

    c = _client(tmp_path)
    c.post("/api/projects", json={"id": "pzu"}, headers=ORIGIN)
    calls = {"recover": 0}
    orig = studio.recover_grid

    def spy(*a, **kw):
        calls["recover"] += 1
        return orig(*a, **kw)

    studio.recover_grid = spy
    try:
        r = c.post("/api/projects/pzu/image?mode=pixelize&target_size=8",
                   content=_png_bytes(seed=0), headers={**ORIGIN, "content-type": "image/png"})
    finally:
        studio.recover_grid = orig
    assert r.status_code == 200, r.text
    j = r.json()
    assert calls["recover"] == 0, "pixelize upload must skip the snap A1 recovery"
    assert j["params"]["mode"] == "pixelize"
    # v0.4.5: aspect kept (32x24 source, target 8 → 8x6)
    assert j["size"] == [8, 6]
    st = c.get("/api/projects/pzu/stage-a").json()
    assert st["params"]["mode"] == "pixelize"


def test_upload_mode_invalid_falls_back_to_snap(tmp_path):
    c = _client(tmp_path)
    c.post("/api/projects", json={"id": "badmode"}, headers=ORIGIN)
    r = c.post("/api/projects/badmode/image?mode=bogus", content=_png_bytes(),
               headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200
    st = c.get("/api/projects/badmode/stage-a").json()
    assert st["params"].get("mode") != "pixelize"


def test_upload_pixelize_target_size_greater_than_source_clamps(tmp_path):
    """60x60 source with Pixelize 64: no pitch < 1.0, no transparent cross-lines."""
    from PIL import Image

    c = _client(tmp_path)
    c.post("/api/projects", json={"id": "clamp"}, headers=ORIGIN)
    arr = np.zeros((60, 60, 4), dtype=np.uint8)
    arr[..., :3] = (255, 255, 255)   # white background so A0 separates a fg blob
    arr[..., 3] = 255
    arr[6:54, 6:54, :3] = (200, 40, 40)
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    r = c.post("/api/projects/clamp/image?mode=pixelize&target_size=64",
               content=buf.getvalue(), headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["size"] == [60, 60]
    assert j["grid"]["pitch_x"] >= 1.0 and j["grid"]["pitch_y"] >= 1.0
    idx = np.frombuffer(__import__("base64").b64decode(j["idx_b64"]), dtype=np.uint8).reshape(60, 60)
    # no fully-transparent column or row through the body (the cross-lines bug)
    assert int((idx[20:40, 15:45] == 0).all(axis=0).sum()) == 0
    assert int((idx[15:45, 20:40] == 0).all(axis=1).sum()) == 0


def test_pipeline_pixelize_clamp_keeps_pitch_ge_one():
    from gridlock.pipeline import run_stage_a

    arr = np.full((24, 24, 4), 255, dtype=np.uint8)
    arr[4:20, 4:20, :3] = (30, 120, 200)
    res = run_stage_a(arr, mode="pixelize", target_size=64, palette_size=4)
    assert res.grid.pitch_x >= 1.0 and res.grid.pitch_y >= 1.0
    assert res.idx.shape == (24, 24)


# --- 2) progress endpoint ---------------------------------------------------


def test_progress_endpoint_reports_step(tmp_path):
    from gridlock.server import progress as progress_mod

    c = _client(tmp_path)
    c.post("/api/projects", json={"id": "pg"})
    progress_mod.set_progress("pg", "a1")
    j = c.get("/api/projects/pg/progress").json()
    assert j["step"] == "a1" and j["active"] is True and 0 < j["pct"] < 100
    progress_mod.set_progress("pg", "done")
    j2 = c.get("/api/projects/pg/progress").json()
    assert j2["pct"] == 100 and j2["active"] is False
    progress_mod.clear_progress("pg")
    assert c.get("/api/projects/pg/progress").json()["step"] == "idle"


def test_upload_sets_done_progress(tmp_path):
    c, _ = _setup(tmp_path, "pg2")
    j = c.get("/api/projects/pg2/progress").json()
    assert j["step"] == "done" and j["pct"] == 100


# --- 1) frame source + frame payload --------------------------------


def test_frame_source_endpoint_and_payload_url(tmp_path):
    c, rev = _setup(tmp_path, "fs")
    r = c.post("/api/projects/fs/sheet/frames", files=[("files", ("b.png", _png_bytes(seed=1), "image/png"))],
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200, r.text
    fid = r.json()["added"][0]["fid"]
    fr = c.get(f"/api/projects/fs/sheet/frames/{fid}").json()
    assert fr["image"]["url"] == f"/api/projects/fs/frames/{fid}/source"
    src = c.get(f"/api/projects/fs/frames/{fid}/source")
    assert src.status_code == 200
    assert src.headers["content-type"].startswith("image/")
    assert c.get("/api/projects/fs/frames/0/source").status_code == 200
    assert c.get("/api/projects/fs/frames/..%2F..%2Fmeta/source").status_code == 404
    assert c.get("/api/projects/fs/frames/nope/source").status_code == 404


# --- 5/6) static UI checks --------------------------------------------------


def test_static_ui_v040_hooks():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    # overlay is a direct child of #stage (not inside #workspace)
    assert 'id="load-overlay"' in html
    stage_part = html.split('<main class="stage" id="stage">')[1].split("</main>")[0]
    assert 'id="load-overlay"' in stage_part
    assert html.index('id="load-overlay"') > html.index('id="workspace"')
    assert 'id="load-step"' in html and 'id="load-pct"' in html and 'id="load-cancel"' in html
    assert 'id="btn-copy-png"' in html
    for needle in ("showLoadOverlay", "updateLoadOverlay", "hideLoadOverlay", "cancelLoadJob",
                   "frameSeq", "copyResultPng", "load-overlay", "load-cancel"):
        assert needle in js, needle
    assert 'mode=pixelize&target_size=' in js
    assert 'manual-a").step' in js
    # v0.4.5: UI strings live in js/i18n.js (EN/KO/JA/ZH dictionaries)
    i18n = (STATIC / "js" / "i18n.js").read_text(encoding="utf-8")
    assert "고해상도 일러스트는 Pixelize 모드가 훨씬 빠릅니다" in i18n
    assert "결과 PNG를 클립보드에 복사했어요" in i18n
    assert "toast.highResHint" in js and "toast.copied" in js
    assert '"0x"' not in js


def test_manual_kind_pitch_fills_current_grid_values_in_js():
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    # v0.4.1: kind switch delegates to syncManualInputs (frame-aware manual restore)
    block = js.split("function syncManualInputs()")[1].split("\n  }")[0]
    assert "pitch_x" in block and "toFixed(2)" in block and "Math.max(1" in block
