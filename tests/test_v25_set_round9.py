"""v2.5 owner re-check 9 — Studio upload candidates, 3D modal/sliders/drag and
per-face textures (2026-12-28).

1. A dense auto candidate (>= 65,536 cells) is recorded as skipped with its
   reason and pitch-escalated candidates (x1.5, then the smallest integer
   scale below the threshold) are tried; one candidate's budget timeout does
   not fail the whole upload.  Pixelize candidates are marked ``fallback``.
2. Studio 3D modal is ~1.5x bigger (CSS), the preview image fills it, the
   sliders refresh live (throttle + abort) and drag-to-turn works (pointer
   events; a drag never opens the modal on double-click).
3. Per-face textures for cube/box: render, GIF, OBJ ZIP (per-face texture
   files + materials), CLI options, plane/octa rejection, Studio API.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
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


# --- 1) candidate plan: dense skipped + pitch escalated ---------------------

def test_candidate_plan_attempts_dense_and_escalates_pitch():
    """v2.5 speed pass: a dense pair is attempted (no skipped flag) and the
    escalated variants stay in the plan right after it as fallbacks."""
    from gridlock.server.studio import _candidate_plan

    pairs = [{"score": 4.99, "pitch_x": 2.0, "pitch_y": 2.0,
              "phase_x": 0.0, "phase_y": 0.0, "cols": 672, "rows": 378}]
    plan = _candidate_plan(pairs, 1344, 756)
    assert not plan[0].get("skipped") and plan[0]["pair"]["pitch_x"] == 2.0
    assert plan[0]["escalated"] is False
    # escalated: pitch 3 (x1.5) and pitch 4 (x2, below 65,536 cells)
    pitches = [e["pair"]["pitch_x"] for e in plan[1:]]
    assert pitches == [3.0, 4.0]
    assert all(e["escalated"] for e in plan[1:])
    esc4 = plan[2]["pair"]
    assert esc4["cols"] * esc4["rows"] < 65536
    assert esc4["cols"] == 336 and esc4["rows"] == 189


def test_candidate_plan_keeps_normal_pair_untouched():
    from gridlock.server.studio import _candidate_plan

    pairs = [{"score": 1.0, "pitch_x": 4.0, "pitch_y": 4.0,
              "phase_x": 0.0, "phase_y": 0.0, "cols": 16, "rows": 12}]
    plan = _candidate_plan(pairs, 64, 48)
    assert len(plan) == 1 and not plan[0].get("skipped") and not plan[0]["escalated"]


def test_upload_candidate_budget_failure_does_not_fail_upload(tmp_path, monkeypatch):
    """A dense candidate that times out is recorded as failed; the escalated
    candidate below the threshold still opens the upload (selected index = the
    first successful one, never the failed one)."""
    from fastapi.testclient import TestClient

    from gridlock.cancel import BudgetExceeded
    from gridlock.server import studio
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    # 64x48 sprite; fake A1 reports one dense pair (300x300 cells) and one normal.
    src = _sprite(tmp_path / "s.png", cols=8, rows=6, k=4)
    real_recover = studio.recover_grid
    dense = {"score": 9.0, "pitch_x": 2.0, "pitch_y": 2.0, "phase_x": 0.0,
             "phase_y": 0.0, "cols": 300, "rows": 300}
    normal = {"score": 1.0, "pitch_x": 4.0, "pitch_y": 4.0, "phase_x": 0.0,
              "phase_y": 0.0, "cols": 16, "rows": 12}

    def fake_recover(rgba, fg, **kw):
        return SimpleNamespace(top_pairs=[dense, normal], ambiguous=False,
                               score_dp=1.0, pitch_x=4.0, pitch_y=4.0,
                               phase_x=0.0, phase_y=0.0, cols=16, rows=12,
                               warnings=[], candidates=[])

    real_run = studio.run_stage_a
    calls = []

    def fake_run(rgba, **kw):
        g = kw.get("grid_override") or {}
        cells = int(g.get("cols", 0)) * int(g.get("rows", 0))
        calls.append(cells)
        if cells >= 65536:
            raise BudgetExceeded("dense_grid_budget_exceeded", phase="a4",
                                 budget_s=20.0, elapsed_s=20.5,
                                 grid={"cols": g["cols"], "rows": g["rows"]},
                                 hint="pitch를 키워 보세요")
        return real_run(rgba, **kw)

    monkeypatch.setattr(studio, "recover_grid", fake_recover)
    monkeypatch.setattr(studio, "run_stage_a", fake_run)

    static = ROOT / "gridlock" / "server" / "static"
    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, static)
    h = {"origin": "http://127.0.0.1:8787"}
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=h)
    c.post("/api/projects", json={"id": "p1"}, headers=h)
    r = c.post("/api/projects/p1/image?force_snap=1", content=src.read_bytes(),
               headers={**h, "content-type": "image/png"})
    assert r.status_code == 200, r.text
    j = r.json()
    cands = j["candidates"]
    # the dense pair is attempted now; its budget failure is recorded (not a
    # silent skip) and the escalated candidate below the threshold opens
    assert cands[0]["failed"] is True and not cands[0].get("skipped")
    assert cands[0]["reason"] == "dense_grid_budget" and cands[0].get("budget")
    assert 90000 in calls   # 300x300 dense pair was actually attempted
    # an escalated variant succeeded and is the selected candidate
    ok = [i for i, x in enumerate(cands) if not x.get("failed")]
    assert ok, cands
    assert j["params"]["candidate_index"] == ok[0]
    assert j["size"] == [cands[ok[0]]["cols"], cands[ok[0]]["rows"]]
    # v2.5 round 12: preview on the selected (successful) candidate works;
    # clicking the failed dense candidate retries it and reports the budget again.
    pv = c.post("/api/projects/p1/stage-a/preview",
                json={"candidate_index": ok[0]}, headers=h)
    assert pv.status_code == 200, pv.text
    # (the fake dense pair is 300x300 while the sprite is 64x48, so the retry
    # passes the candidate's own grid size — the UI recomputes the same numbers)
    retry = c.post("/api/projects/p1/stage-a/preview",
                   json={"candidate_index": 0, "cols": 300, "rows": 300}, headers=h)
    assert retry.status_code == 400 and retry.json()["error_code"] == "E_DENSE_GRID_BUDGET"


def test_pixelize_candidate_is_marked_fallback(tmp_path):
    from fastapi.testclient import TestClient

    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    src = _sprite(tmp_path / "s.png", cols=8, rows=6, k=4)
    static = ROOT / "gridlock" / "server" / "static"
    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, static)
    h = {"origin": "http://127.0.0.1:8787"}
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=h)
    c.post("/api/projects", json={"id": "p2"}, headers=h)
    r = c.post("/api/projects/p2/image?mode=pixelize&target_size=16",
               content=src.read_bytes(), headers={**h, "content-type": "image/png"})
    assert r.status_code == 200, r.text
    cand = r.json()["candidates"][0]
    assert cand.get("fallback") is True
    assert "failed" not in cand or not cand["failed"]


# --- 2) per-face textures: render / export / CLI / Studio API ---------------

def _idx_of(colour_index: int, rows: int = 4, cols: int = 4) -> np.ndarray:
    arr = np.full((rows, cols), colour_index, dtype=np.uint8)
    return arr


def test_render_view_face_texture_changes_front_only():
    from gridlock.view3d import render_view

    idx = _idx_of(1, 4, 4)
    pal = ["#ff0000", "#00ff00"]          # 1 = red? palette[1] is index 1 -> "#00ff00"
    face = {"idx": _idx_of(1, 4, 4), "palette": ["#ffffff", "#0000ff"]}
    base = render_view(idx, pal, shape="cube", yaw=0, pitch=0, size=64)
    withface = render_view(idx, pal, shape="cube", yaw=0, pitch=0, size=64,
                           face_tex={"front": face})
    assert not np.array_equal(base, withface)
    # plane/octa ignore face textures (no per-face mapping there)
    pl = render_view(idx, pal, shape="plane", yaw=0, pitch=0, size=64)
    pl2 = render_view(idx, pal, shape="plane", yaw=0, pitch=0, size=64,
                      face_tex={"front": face})
    assert np.array_equal(pl, pl2)
    oc = render_view(idx, pal, shape="octa", yaw=10, pitch=10, size=64)
    oc2 = render_view(idx, pal, shape="octa", yaw=10, pitch=10, size=64,
                      face_tex={"front": face})
    assert np.array_equal(oc, oc2)


def test_export_obj_face_textures_members_and_materials():
    from gridlock.view3d import export_obj

    idx = _idx_of(1, 4, 4)
    pal = ["#ffffff", "#c8503c"]
    plain = export_obj(idx, pal, shape="cube")
    assert set(plain) == {"sprite.obj", "sprite.mtl", "texture.png"}

    ft = {"front": {"idx": _idx_of(1, 4, 4), "palette": ["#ffffff", "#0000ff"]},
          "back": {"idx": _idx_of(1, 4, 4), "palette": ["#ffffff", "#00ff00"]}}
    out = export_obj(idx, pal, shape="cube", face_tex=ft)
    assert set(out) == {"sprite.obj", "sprite.mtl", "texture.png",
                        "texture_front.png", "texture_back.png"}
    mtl = out["sprite.mtl"].decode()
    assert "newmtl gridlock_sprite_front" in mtl
    assert "newmtl gridlock_sprite_back" in mtl
    assert "map_Kd texture_front.png" in mtl and "map_Kd texture_back.png" in mtl
    obj = out["sprite.obj"].decode()
    assert "usemtl gridlock_sprite_front" in obj
    assert "usemtl gridlock_sprite_back" in obj
    assert "usemtl gridlock_sprite\n" in obj
    # determinism: same inputs → same bytes
    out2 = export_obj(idx, pal, shape="cube", face_tex=ft)
    assert out == out2


def test_cli_view3d_face_textures_obj_and_json(tmp_path, capsys):
    src = _sprite(tmp_path / "s.png", seed=0)
    front = _sprite(tmp_path / "front.png", seed=1, colour=(200, 30, 30))
    back = _sprite(tmp_path / "back.png", seed=2, colour=(30, 30, 200))
    out = tmp_path / "o.zip"
    rc, payload = _run_json(["view3d", str(src), "--shape", "cube", "--format", "obj",
                             "--face-front", str(front), "--face-back", str(back),
                             "-o", str(out), "--json"], capsys)
    assert rc == 0 and payload["ok"] is True
    assert payload["faces"]["front"]["input"] == str(front)
    assert payload["faces"]["back"]["input"] == str(back)
    assert "width" in payload["faces"]["front"]
    with zipfile.ZipFile(out) as z:
        names = set(z.namelist())
        assert {"sprite.obj", "sprite.mtl", "texture.png",
                "texture_front.png", "texture_back.png"} <= names
        mtl = z.read("sprite.mtl").decode()
        assert "newmtl gridlock_sprite_front" in mtl
    # no face options → old 3-file zip
    out2 = tmp_path / "plain.zip"
    rc2, p2 = _run_json(["view3d", str(src), "--shape", "cube", "--format", "obj",
                         "-o", str(out2), "--json"], capsys)
    assert rc2 == 0 and "faces" not in p2
    with zipfile.ZipFile(out2) as z:
        assert set(z.namelist()) == {"sprite.obj", "sprite.mtl", "texture.png"}


def test_cli_view3d_face_options_rejected_for_plane_octa(tmp_path, capsys):
    src = _sprite(tmp_path / "s.png")
    front = _sprite(tmp_path / "front.png", seed=1)
    for shape in ("plane", "octa"):
        rc, payload = _run_json(["view3d", str(src), "--shape", shape,
                                 "--face-front", str(front), "--json"], capsys)
        assert rc == 2
        assert payload["error"]["code"] == "E_FACE_NOT_SUPPORTED"


def test_cli_view3d_face_missing_and_non_image(tmp_path, capsys):
    src = _sprite(tmp_path / "s.png")
    rc, payload = _run_json(["view3d", str(src), "--shape", "cube",
                             "--face-front", str(tmp_path / "nope.png"), "--json"], capsys)
    assert rc == 6 and payload["error"]["code"] == "E_INPUT_NOT_FOUND"
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not an image at all")
    rc, payload = _run_json(["view3d", str(src), "--shape", "cube",
                             "--face-front", str(bad), "--json"], capsys)
    assert rc == 2 and payload["error"]["code"] == "E_INPUT_FORMAT"


def test_studio_face_texture_api_roundtrip(tmp_path):
    from fastapi.testclient import TestClient

    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    src = _sprite(tmp_path / "s.png")
    front = _sprite(tmp_path / "front.png", seed=1, colour=(200, 30, 30))
    static = ROOT / "gridlock" / "server" / "static"
    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, static)
    h = {"origin": "http://127.0.0.1:8787"}
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=h)
    c.post("/api/projects", json={"id": "f1"}, headers=h)
    up = c.post("/api/projects/f1/image", content=src.read_bytes(),
                headers={**h, "content-type": "image/png"})
    assert up.status_code == 200, up.text
    before = c.get("/api/projects/f1/frames/0/view3d?shape=cube&yaw=0&pitch=0&size=64",
                   headers=h).content
    r = c.post("/api/projects/f1/frames/0/view3d/faces/front?filename=front.png",
               content=front.read_bytes(),
               headers={**h, "content-type": "image/png"})
    assert r.status_code == 200, r.text
    meta = r.json()
    assert meta["face"] == "front" and meta["filename"] == "front.png"
    assert meta["cols"] > 0 and meta["rows"] > 0
    lst = c.get("/api/projects/f1/frames/0/view3d/faces", headers=h).json()["faces"]
    assert set(lst) == {"front"} and lst["front"]["filename"] == "front.png"
    after = c.get("/api/projects/f1/frames/0/view3d?shape=cube&yaw=0&pitch=0&size=64",
                  headers=h).content
    assert before != after
    # octa ignores faces
    oct_a = c.get("/api/projects/f1/frames/0/view3d?shape=octa&yaw=10&pitch=10&size=64",
                  headers=h).content
    d = c.delete("/api/projects/f1/frames/0/view3d/faces/front", headers=h)
    assert d.status_code == 200 and d.json()["removed"] is True
    assert c.get("/api/projects/f1/frames/0/view3d/faces", headers=h).json()["faces"] == {}
    oct_b = c.get("/api/projects/f1/frames/0/view3d?shape=octa&yaw=10&pitch=10&size=64",
                  headers=h).content
    assert oct_a == oct_b
    # unknown face → 400
    bad = c.post("/api/projects/f1/frames/0/view3d/faces/up?x=1",
                 content=front.read_bytes(), headers={**h, "content-type": "image/png"})
    assert bad.status_code == 400


# --- 3) UI / i18n markers ---------------------------------------------------

def test_ui_markers_for_modal_slider_drag_and_face_slots():
    html = (ROOT / "gridlock/server/static/index.html").read_text(encoding="utf-8")
    css = (ROOT / "gridlock/server/static/styles.css").read_text(encoding="utf-8")
    js = (ROOT / "gridlock/server/static/js/app.js").read_text(encoding="utf-8")
    # face slots in both panel and modal
    for cid in ("view3d-faces", "view3d-m-faces", "view3d-faces-disabled",
                "view3d-m-faces-disabled"):
        assert f'id="{cid}"' in html
    # modal ~1.5x the old 560px card / 512px image
    assert "min(840px, 94vw)" in css
    assert "min(768px, 100%, calc(94vh - 220px))" in css
    assert "touch-action: none" in css
    # live slider refresh: throttle + abort + drag + double-click guard
    for token in ("function scheduleView3d", "AbortController", "function bindView3dDrag",
                  "pointerdown", "pointermove", "view3dDragEndedAt",
                  "function uploadView3dFace", "function renderFaceSlots",
                  "function loadView3dFaces", "setView3dAngles"):
        assert token in js, token


def test_i18n_parity_and_face_keys():
    js = (ROOT / "gridlock/server/static/js/i18n.js").read_text(encoding="utf-8")
    keys = re.findall(r'"([a-zA-Z0-9_]+\.[a-zA-Z0-9_]+)"\s*:', js)
    from collections import Counter

    counts = Counter(keys)
    assert all(v == 4 for v in counts.values()), [k for k, v in counts.items() if v != 4]
    assert len(counts) == 284  # v2.5 round 12: 283 + clickToCompute + retryHint - thumbSkipped
    for k in ("view3d.facesTitle", "view3d.facesHint", "view3d.facesDisabled",
              "view3d.faceFront", "view3d.faceBack", "view3d.faceLeft",
              "view3d.faceRight", "view3d.faceTop", "view3d.faceBottom",
              "view3d.faceClear", "view3d.faceLoading", "view3d.faceFailed",
              "cand.failed", "cand.fallback", "cand.escalated", "cand.budgetSkipped",
              "info.calculating", "info.failed"):
        assert counts.get(k) == 4, k
