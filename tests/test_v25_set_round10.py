"""v2.5 owner re-check 10 — skipped-candidate thumbnails, browser 3D renderer,
face-photo pitch escalation (2026-12-28).

1. A skipped/failed candidate (no thumbnail) shows a grey 54x54 placeholder
   with a 4-language label instead of a broken <img>.
2. The Studio 3D preview is rendered in the browser (canvas 2D,
   static/js/view3d_render.js) — drag/slider redraw per frame without a server
   request; the JS renderer must match gridlock/view3d.py pixel for pixel
   (4 shapes + per-face texture).  Server rendering stays for CLI/export.
3. A dense face-texture photo is never run into the 20 s budget: the pitch is
   raised by the candidate-plan rule (x1.5, x*k), the used pitch is reported
   (Studio meta + CLI --json).
"""

from __future__ import annotations

import base64
import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def _sprite(path: Path, cols: int = 8, rows: int = 6, k: int = 4, seed: int = 0,
            colour: tuple[int, int, int] | None = None) -> Path:
    arr = np.zeros((rows * k, cols * k, 4), dtype=np.uint8)
    for cy in range(rows):
        for cx in range(cols):
            if 1 <= cx < cols - 1 and 1 <= cy < rows - 1:
                c = colour or ((230, 140, 20) if (cx + cy + seed) % 2 == 0 else (20, 20, 24))
                arr[cy * k:(cy + 1) * k, cx * k:(cx + 1) * k, :3] = c
                arr[cy * k:(cy + 1) * k, cx * k:(cx + 1) * k, 3] = 255
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(arr, "RGBA").save(path)
    return path


def _run_json(argv, capsys):
    from gridlock.cli import main

    rc = main(argv)
    out = capsys.readouterr()
    lines = [ln for ln in out.out.splitlines() if ln.strip()]
    assert len(lines) == 1, out.out
    return rc, json.loads(lines[0])


# --- 1) skipped candidate placeholder ---------------------------------------

def test_skipped_candidate_shows_placeholder_not_broken_img():
    js = (ROOT / "gridlock/server/static/js/app.js").read_text(encoding="utf-8")
    css = (ROOT / "gridlock/server/static/styles.css").read_text(encoding="utf-8")
    i18n = (ROOT / "gridlock/server/static/js/i18n.js").read_text(encoding="utf-8")
    # no <img> is created for a candidate without a thumbnail
    m = re.search(r"function renderCandidates\(\)(.*?)\n  \}\n", js, re.S)
    assert m, "renderCandidates not found"
    body = m.group(1)
    # v2.5 round 12: the placeholder is the "click to compute" / failed state.
    assert "cand-thumb-ph" in body and "cand.clickToCompute" in body
    assert 'img.src = "data:image/png;base64," + c.thumb_b64' in body
    assert 'img.src = c.thumb_b64 ? ("data:image/png;base64," + c.thumb_b64) : ""' not in body
    assert ".cand .cand-thumb-ph" in css and "width: 54px; height: 54px" in css
    assert i18n.count('"cand.clickToCompute"') == 4


# --- 2) browser renderer -----------------------------------------------------

def test_browser_renderer_is_wired_without_server_requests():
    html = (ROOT / "gridlock/server/static/index.html").read_text(encoding="utf-8")
    js = (ROOT / "gridlock/server/static/js/app.js").read_text(encoding="utf-8")
    assert html.index("/js/view3d_render.js") < html.index("/js/app.js")
    # the preview no longer fetches /view3d from the server
    m = re.search(r"function refreshView3d\(\)(.*?)\n  \}\n", js, re.S)
    assert m and "View3DRender" in m.group(1) and "/view3d?" not in m.group(1)
    assert "requestAnimationFrame" in js and "function scheduleView3d" in js
    # exports still go to the server with the same shape/yaw/pitch/size
    assert "/view3d/export?format=" in js


def test_js_renderer_matches_python_render_view(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("node not available")
    from gridlock.view3d import render_view

    w, h = 8, 6
    idx = np.zeros((h, w), dtype=np.uint8)
    for y in range(h):
        for x in range(w):
            if 1 <= x < w - 1 and 1 <= y < h - 1:
                idx[y, x] = 1 if (x + y) % 2 == 0 else 2
    pal = ["#e68c14", "#141418"]
    fidx = np.full((4, 4), 1, dtype=np.uint8)
    fidx[0, 0] = 2
    fpal = ["#c81e1e", "#1e1ec8"]
    cases = [("plane", 30, 20, False), ("cube", 0, 0, False), ("cube", 45, 25, False),
             ("box", 120, -30, False), ("octa", 10, 15, False), ("cube", 0, 0, True)]
    payload = {
        "idx_b64": base64.b64encode(idx.tobytes()).decode(),
        "pal": pal,
        "fidx_b64": base64.b64encode(fidx.tobytes()).decode(),
        "fpal": fpal,
        "cases": {f"{s}:{y}:{p}" + (":face" if wf else ""): [s, float(y), float(p), wf]
                  for s, y, p, wf in cases},
    }
    (tmp_path / "in.json").write_text(json.dumps(payload))
    script = """
global.window = global;
const fs = require('fs');
require(%s);
const V = global.View3DRender;
const data = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const idx = Uint8Array.from(Buffer.from(data.idx_b64, 'base64'));
const fidx = Uint8Array.from(Buffer.from(data.fidx_b64, 'base64'));
const src = {idx, palette: data.pal, w: 8, h: 6};
const faces = {front: {idx: fidx, palette: data.fpal, w: 4, h: 4}};
const out = {};
for (const [k, c] of Object.entries(data.cases)) {
  const [shape, yaw, pitch, wf] = c;
  const buf = V.renderView(src, shape, yaw, pitch, 64, wf ? faces : null);
  out[k] = Buffer.from(buf.buffer, buf.byteOffset, buf.byteLength).toString('base64');
}
fs.writeFileSync(process.argv[3], JSON.stringify(out));
""" % json.dumps(str(ROOT / "gridlock/server/static/js/view3d_render.js"))
    (tmp_path / "cmp.js").write_text(script)
    subprocess.run(["node", str(tmp_path / "cmp.js"), str(tmp_path / "in.json"),
                    str(tmp_path / "out.json")], check=True)
    got = json.loads((tmp_path / "out.json").read_text())
    for s, y, p, wf in cases:
        k = f"{s}:{y}:{p}" + (":face" if wf else "")
        py = render_view(idx, pal, shape=s, yaw=y, pitch=p, size=64,
                         face_tex={"front": {"idx": fidx, "palette": fpal}} if wf else None)
        jsb = np.frombuffer(base64.b64decode(got[k]), dtype=np.uint8).reshape(64, 64, 4)
        assert py.tobytes() == jsb.tobytes(), k


# --- 3) face photo pitch escalation ------------------------------------------

def test_snap_face_texture_escalates_dense_photo(monkeypatch):
    from gridlock import grid_recover, pipeline, view3d

    dense = {"score": 4.9, "pitch_x": 2.0, "pitch_y": 2.0, "phase_x": 0.0, "phase_y": 0.0,
             "cols": 672, "rows": 378}
    monkeypatch.setattr(grid_recover, "recover_grid",
                        lambda *a, **kw: SimpleNamespace(top_pairs=[dense], score_dp=4.9,
                                                         pitch_x=2.0, pitch_y=2.0,
                                                         phase_x=0.0, phase_y=0.0,
                                                         cols=672, rows=378))
    calls = []

    def fake_run(rgba, **kw):
        g = kw.get("grid_override") or {}
        cells = int(g.get("cols", 0)) * int(g.get("rows", 0))
        calls.append((float(g.get("pitch_x", 0)), cells))
        if cells >= 65536:
            raise AssertionError("dense grid must never be run")
        return SimpleNamespace(idx=np.zeros((g["rows"], g["cols"]), dtype=np.uint8),
                               palette=SimpleNamespace(hexes=["#000000"]))

    monkeypatch.setattr(pipeline, "run_stage_a", fake_run)
    rgba = np.zeros((756, 1344, 4), dtype=np.uint8)
    rgba[..., 3] = 255
    res, pitch, escalated = view3d.snap_face_texture(rgba)
    assert escalated is True and pitch == 4.0
    assert calls and all(c < 65536 for _, c in calls)
    assert calls[0][0] == 4.0          # the first attempted pitch is the escalated one
    assert res.idx.shape == (189, 336)  # 1344x756 at pitch 4


def test_studio_face_upload_records_pitch_and_returns_idx(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from gridlock import grid_recover, pipeline, view3d
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    src = _sprite(tmp_path / "s.png")
    front = _sprite(tmp_path / "front.png", seed=1, colour=(200, 30, 30))
    static = ROOT / "gridlock/server/static"
    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, static)
    h = {"origin": "http://127.0.0.1:8787"}
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=h)
    c.post("/api/projects", json={"id": "f1"}, headers=h)
    assert c.post("/api/projects/f1/image", content=src.read_bytes(),
                  headers={**h, "content-type": "image/png"}).status_code == 200

    # make the face photo look dense to the snap helper
    dense = {"score": 4.9, "pitch_x": 2.0, "pitch_y": 2.0, "phase_x": 0.0, "phase_y": 0.0,
             "cols": 672, "rows": 378}
    monkeypatch.setattr(grid_recover, "recover_grid",
                        lambda *a, **kw: SimpleNamespace(top_pairs=[dense], score_dp=4.9,
                                                         pitch_x=2.0, pitch_y=2.0,
                                                         phase_x=0.0, phase_y=0.0,
                                                         cols=672, rows=378))
    real_run = pipeline.run_stage_a

    def fake_run(rgba, **kw):
        g = kw.get("grid_override") or {}
        cells = int(g.get("cols", 0)) * int(g.get("rows", 0))
        if cells >= 65536:
            raise AssertionError("dense grid must never be run")
        return real_run(rgba, **kw)

    monkeypatch.setattr(pipeline, "run_stage_a", fake_run)
    r = c.post("/api/projects/f1/frames/0/view3d/faces/front?filename=front.png",
               content=front.read_bytes(), headers={**h, "content-type": "image/png"})
    assert r.status_code == 200, r.text
    meta = r.json()
    assert meta["escalated"] is True and meta["pitch"] == 3.0
    assert meta["idx_b64"]
    lst = c.get("/api/projects/f1/frames/0/view3d/faces", headers=h).json()["faces"]
    assert lst["front"]["pitch"] == 3.0 and lst["front"]["escalated"] is True
    assert lst["front"]["palette"] and lst["front"]["idx_b64"]


def test_cli_face_options_report_pitch_and_escalate(tmp_path, capsys, monkeypatch):
    src = _sprite(tmp_path / "s.png")
    front = _sprite(tmp_path / "front.png", seed=1, colour=(200, 30, 30))
    out = tmp_path / "o.png"
    rc, payload = _run_json(["view3d", str(src), "--shape", "cube", "--face-front", str(front),
                             "-o", str(out), "--json"], capsys)
    assert rc == 0
    fs = payload["faces"]["front"]
    assert "pitch" in fs and "escalated" in fs and fs["escalated"] is False
    # dense face photo → escalated pitch recorded, dense grid never run
    from gridlock import grid_recover, pipeline
    dense = {"score": 4.9, "pitch_x": 2.0, "pitch_y": 2.0, "phase_x": 0.0, "phase_y": 0.0,
             "cols": 672, "rows": 378}
    monkeypatch.setattr(grid_recover, "recover_grid",
                        lambda *a, **kw: SimpleNamespace(top_pairs=[dense], score_dp=4.9,
                                                         pitch_x=2.0, pitch_y=2.0,
                                                         phase_x=0.0, phase_y=0.0,
                                                         cols=672, rows=378))
    real_run = pipeline.run_stage_a

    def fake_run(rgba, **kw):
        g = kw.get("grid_override") or {}
        if int(g.get("cols", 0)) * int(g.get("rows", 0)) >= 65536:
            raise AssertionError("dense grid must never be run")
        return real_run(rgba, **kw)

    monkeypatch.setattr(pipeline, "run_stage_a", fake_run)
    rc2, payload2 = _run_json(["view3d", str(src), "--shape", "cube", "--face-front", str(front),
                               "-o", str(out), "--json"], capsys)
    assert rc2 == 0
    assert payload2["faces"]["front"]["pitch"] == 3.0
    assert payload2["faces"]["front"]["escalated"] is True


def test_i18n_has_284_keys_with_pitch_label():
    js = (ROOT / "gridlock/server/static/js/i18n.js").read_text(encoding="utf-8")
    keys = re.findall(r'"([a-zA-Z0-9_]+\.[a-zA-Z0-9_]+)"\s*:', js)
    from collections import Counter

    counts = Counter(keys)
    assert all(v == 4 for v in counts.values()), [k for k, v in counts.items() if v != 4]
    assert len(counts) == 284  # v2.5 round 12: +clickToCompute +retryHint -thumbSkipped
    assert counts.get("view3d.facePitch") == 4
