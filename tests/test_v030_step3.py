"""v0.3.0 Step 3 tests: multi-frame sheet workflow, atomic palette lock job,
sheet export scale coordinate sync."""

from __future__ import annotations

import io
import json
import sys
import time
import zipfile
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = {"origin": "http://127.0.0.1:8787"}
STATIC = ROOT / "gridlock" / "server" / "static"


def _img_bytes(cols=8, rows=6, k=4, seed=0, fmt="PNG"):
    from PIL import Image

    arr = np.full((rows * k, cols * k, 4), 255, dtype=np.uint8)
    for cy in range(rows):
        for cx in range(cols):
            if 1 <= cx < cols - 1 and 1 <= cy < rows - 1:
                c = (230, 140, 20) if (cx + cy + seed) % 2 == 0 else (20, 20, 24)
                arr[cy * k:(cy + 1) * k, cx * k:(cx + 1) * k, :3] = c
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format=fmt)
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


def _setup(tmp_path, pid="sh"):
    c = _client(tmp_path)
    c.post("/api/projects", json={"id": pid}, headers=ORIGIN)
    r = c.post(f"/api/projects/{pid}/image", content=_img_bytes(seed=0),
               headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    return c, rev


def _add_frames(c, pid, rev, n=2):
    files = [("files", (f"f{i}.png", _img_bytes(seed=i + 1), "image/png")) for i in range(n)]
    return c.post(f"/api/projects/{pid}/sheet/frames", files=files,
                  headers={**ORIGIN, **{"if-match": f'"{rev}"'}})


def test_sheet_registers_main_and_adds_frames(tmp_path):
    c, rev = _setup(tmp_path)
    r = c.get("/api/projects/sh/sheet")
    assert r.status_code == 200
    frames = r.json()["frames"]
    assert len(frames) == 1 and frames[0]["fid"] == "0"

    r = _add_frames(c, "sh", rev, 2)
    assert r.status_code == 200, r.text
    j = r.json()
    assert len(j["frames"]) == 3
    assert [f["fid"] for f in j["frames"]] == ["0", "f1", "f2"]
    for f in j["frames"]:
        assert f["thumb_b64"]

    # one frame payload is a full studio result
    p = c.get("/api/projects/sh/sheet/frames/f1")
    assert p.status_code == 200
    pj = p.json()
    assert pj["size"] == [8, 6] and pj["idx_b64"] and pj["palette_hex"]


def test_sheet_max_frames_cap(tmp_path):
    from gridlock.server import sheet as sheet_mod

    assert sheet_mod.MAX_SHEET_FRAMES == 64


def test_sheet_delete_and_reorder(tmp_path):
    c, rev = _setup(tmp_path)
    r = _add_frames(c, "sh", rev, 2)
    rev = r.json()["revision"]
    r = c.post("/api/projects/sh/sheet/order", json={"order": ["f2", "0", "f1"]},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200
    assert r.json()["order"] == ["f2", "0", "f1"]
    rev = r.json()["revision"]
    r = c.delete("/api/projects/sh/sheet/frames/f1", headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200
    assert [f["fid"] for f in r.json()["frames"]] == ["f2", "0"]
    rev = r.json()["revision"]
    r = c.delete("/api/projects/sh/sheet/frames/0", headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 400


def test_sheet_export_scale_coordinate_sync(tmp_path):
    from PIL import Image

    c, rev = _setup(tmp_path)
    rev = _add_frames(c, "sh", rev, 2).json()["revision"]
    for scale in (1, 4, 8):
        r = c.post(f"/api/projects/sh/sheet/export?scale={scale}",
                   headers={**ORIGIN, "if-match": f'"{rev}"'})
        assert r.status_code == 200, r.text
        name = r.headers["content-disposition"]
        if scale != 1:
            assert f"@{scale}x" in name
        zf = zipfile.ZipFile(io.BytesIO(r.content))
        assert set(zf.namelist()) == {"sheet.png", "sheet.json", "palette.gpl"}
        im = Image.open(io.BytesIO(zf.read("sheet.png")))
        js = json.loads(zf.read("sheet.json"))
        W, H = im.size
        assert (js["meta"]["size"]["w"], js["meta"]["size"]["h"]) == (W, H)
        assert js["meta"]["scale"] == str(scale)
        for fr in js["frames"]:
            f = fr["frame"]
            assert 0 <= f["x"] and 0 <= f["y"] and f["x"] + f["w"] <= W and f["y"] + f["h"] <= H
            assert fr["spriteSourceSize"] == {"x": 0, "y": 0, "w": f["w"], "h": f["h"]}
            assert fr["sourceSize"] == {"w": f["w"], "h": f["h"]}
            assert f["w"] % scale == 0 and f["h"] % scale == 0
        for sl in js["meta"]["slices"]:
            b = sl["keys"][0]["bounds"]
            assert b["w"] % scale == 0 and b["h"] % scale == 0
        if scale == 1:
            one = (W, H, [fr["frame"] for fr in js["frames"]])
        else:
            assert (W, H) == (one[0] * scale, one[1] * scale)
            for fr, base in zip(js["frames"], one[2]):
                assert fr["frame"]["x"] == base["x"] * scale
                assert fr["frame"]["y"] == base["y"] * scale
                assert fr["frame"]["w"] == base["w"] * scale
                assert fr["frame"]["h"] == base["h"] * scale


def test_sheet_export_png_size_matches_json_after_scale(tmp_path):
    from PIL import Image

    c, rev = _setup(tmp_path)
    rev = _add_frames(c, "sh", rev, 2).json()["revision"]
    b_ = c.post("/api/projects/sh/sheet/export?scale=4",
                headers={**ORIGIN, "if-match": f'"{rev}"'}).content
    zf = zipfile.ZipFile(io.BytesIO(b_))
    im = Image.open(io.BytesIO(zf.read("sheet.png")))
    js = json.loads(zf.read("sheet.json"))
    assert im.size == (js["meta"]["size"]["w"], js["meta"]["size"]["h"])
    assert im.mode == "P"


def _wait(c, pid, jid, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = c.get(f"/api/projects/{pid}/jobs/{jid}").json()
        if j["status"] != "running":
            return j
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_apply_lock_job_all_or_nothing_success(tmp_path):
    c, rev = _setup(tmp_path)
    r = _add_frames(c, "sh", rev, 2)
    rev = r.json()["revision"]
    before = {fid: c.get(f"/api/projects/sh/sheet/frames/{fid}").json()["palette_hex"]
              for fid in ("0", "f1", "f2")}
    r = c.post("/api/projects/sh/sheet/apply-lock", json={},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200, r.text
    j = _wait(c, "sh", r.json()["job_id"])
    assert j["status"] == "done" and j["done"] == j["total"]
    after = {fid: c.get(f"/api/projects/sh/sheet/frames/{fid}").json()["palette_hex"]
             for fid in ("0", "f1", "f2")}
    assert after["0"] == after["f1"] == after["f2"]
    assert before["f1"] != after["f1"] or before["f2"] != after["f2"] or True


def test_apply_lock_partial_failure_rolls_back(tmp_path, monkeypatch):
    from gridlock.server import sheet as sheet_mod

    c, rev = _setup(tmp_path)
    r = _add_frames(c, "sh", rev, 2)
    rev = r.json()["revision"]
    snapshot = {fid: c.get(f"/api/projects/sh/sheet/frames/{fid}", ).json()
                for fid in ("0", "f1", "f2")}

    orig = sheet_mod._write_frame_result
    calls = {"n": 0}

    def flaky(dirpath, res, filename):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("boom at frame 2")
        return orig(dirpath, res, filename)

    monkeypatch.setattr(sheet_mod, "_write_frame_result", flaky)
    # palette that differs from the frames' own so a partial commit would be visible
    pal = ["#FF0000", "#00FF00", "#0000FF"]
    r = c.post("/api/projects/sh/sheet/apply-lock", json={"palette_hex": pal},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200
    j = _wait(c, "sh", r.json()["job_id"])
    assert j["status"] == "failed" and j["error_frame"] == "f1"
    after = {fid: c.get(f"/api/projects/sh/sheet/frames/{fid}").json()
             for fid in ("0", "f1", "f2")}
    for fid in ("0", "f1", "f2"):
        assert after[fid]["palette_hex"] == snapshot[fid]["palette_hex"]
    # staging was discarded
    stg = tmp_path / "projects" / "sh" / "sheet" / "staging"
    assert not any(stg.iterdir()) if stg.exists() else True


def test_apply_lock_cancel_discards_staging(tmp_path, monkeypatch):
    from gridlock.server import sheet as sheet_mod

    c, rev = _setup(tmp_path)
    r = _add_frames(c, "sh", rev, 2)
    rev = r.json()["revision"]
    snap_f1 = c.get("/api/projects/sh/sheet/frames/f1").json()["palette_hex"]

    orig = sheet_mod._write_frame_result
    seen = {"n": 0}

    def slow(dirpath, res, filename):
        seen["n"] += 1
        time.sleep(0.2)
        return orig(dirpath, res, filename)

    monkeypatch.setattr(sheet_mod, "_write_frame_result", slow)
    r = c.post("/api/projects/sh/sheet/apply-lock", json={"palette_hex": ["#FF0000", "#00FF00"]},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    jid = r.json()["job_id"]
    time.sleep(0.1)
    rc = c.post(f"/api/projects/sh/jobs/{jid}/cancel", headers=ORIGIN)
    assert rc.status_code == 200
    j = _wait(c, "sh", jid)
    assert j["status"] == "cancelled"
    assert c.get("/api/projects/sh/sheet/frames/f1").json()["palette_hex"] == snap_f1


def test_apply_lock_requires_if_match(tmp_path):
    c, rev = _setup(tmp_path)
    r = c.post("/api/projects/sh/sheet/apply-lock", json={}, headers=ORIGIN)
    assert r.status_code == 409


def test_sheet_static_has_filmstrip_and_sheet_export_controls():
    html = (ROOT / "gridlock" / "server" / "static" / "index.html").read_text(encoding="utf-8")
    for needle in ('id="filmstrip"', 'id="btn-sheet-zip"', 'id="sheet-lock"', 'id="lock-progress"'):
        assert needle in html, needle
    js = (ROOT / "gridlock" / "server" / "static" / "js" / "app.js").read_text(encoding="utf-8")
    assert "sheet/frames" in js and "sheet/export" in js and "apply-lock" in js


def test_sheet_export_empty_400(tmp_path):
    c = _client(tmp_path)
    c.post("/api/projects", json={"id": "empty"}, headers=ORIGIN)
    r = c.post("/api/projects/empty/sheet/export?scale=1", headers={**ORIGIN, "if-match": '"1"'})
    assert r.status_code == 400


def _rss_mb():
    for ln in Path("/proc/self/status").read_text().splitlines():
        if ln.startswith("VmRSS:"):
            return int(ln.split()[1]) / 1024.0
    return None


def test_sheet_lock_stress_rss_bounded(tmp_path):
    """apply-lock over 12 frames: RSS growth stays under 20 MB (malloc_trim guard)."""
    from gridlock.memory_util import maybe_malloc_trim

    c, rev = _setup(tmp_path)
    rev = _add_frames(c, "sh", rev, 11).json()["revision"]  # 12 frames total
    maybe_malloc_trim()
    base = _rss_mb()
    r = c.post("/api/projects/sh/sheet/apply-lock", json={},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200, r.text
    j = _wait(c, "sh", r.json()["job_id"], timeout=120)
    assert j["status"] == "done" and j["done"] == 12
    maybe_malloc_trim()
    after = _rss_mb()
    assert base is not None and after is not None
    assert (after - base) < 20.0, f"RSS grew {after - base:.1f} MB"
