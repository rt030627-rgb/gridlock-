"""v2.5 weekend check 8 — owner real-machine failures (2026-12-28).

1. Godot ``.tres`` frames array: frames 2+ were missing their opening ``{``
   (only the first frame got the brace from ``"frames": [{``).
2. Dense-grid Stage A budget was checked only at stage boundaries, so a long
   A4 (clean_topology) ran to completion (36.8 s on a 260x260 pixelize) and
   succeeded silently.  The check now runs inside clean_topology too, and the
   error carries a hint (raise pitch / smaller Pixelize size).
3. Studio 3D preview: the solid was tiny in the frame → the camera fits the
   projected bounding box to FILL_FRACTION; a large preview modal opens from
   the panel (button or double-click) with its own controls.
4. snap/sheet ``warnings`` had "manual_grid" twice; sheet summary
   ``pitch_lock`` disagreed with ``sheet.json`` meta ``pitch_locked``.
"""

from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def _sprite(path: Path, cols: int = 8, rows: int = 6, k: int = 4, seed: int = 0) -> Path:
    arr = np.zeros((rows * k, cols * k, 4), dtype=np.uint8)
    for cy in range(rows):
        for cx in range(cols):
            if 1 <= cx < cols - 1 and 1 <= cy < rows - 1:
                c = (230, 140, 20) if (cx + cy + seed) % 2 == 0 else (20, 20, 24)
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


# --- 1) Godot .tres frames array structure ----------------------------------

def _tres_frames_block(tres: str) -> str:
    m = re.search(r'"frames": \[(.*?)\n\]', tres, re.S)
    assert m, tres
    return m.group(1)


def test_godot_tres_three_frames_each_has_braces_and_duration_texture():
    from gridlock.engine_export import godot_sprite_frames_tres

    placements = [{"x": 0, "y": 0, "w": 4, "h": 4},
                  {"x": 4, "y": 0, "w": 4, "h": 4},
                  {"x": 0, "y": 4, "w": 4, "h": 4}]
    t = godot_sprite_frames_tres(placements, animation="walk", fps=8.0)
    block = _tres_frames_block(t)
    # every frame is a {"duration": ..., "texture": ...} dict: three opening and
    # three closing braces inside the frames array (this failed for frames 2..n)
    assert block.count("{") == 3 and block.count("}") == 3, block
    assert block.count('"duration": 1.0') == 3
    assert block.count('"texture": SubResource("AtlasTexture_') == 3
    # exact expected text for the 3-frame case (structure, not just AtlasTexture)
    expected = (
        "\n{\n\"duration\": 1.0,\n\"texture\": SubResource(\"AtlasTexture_0\")\n},\n"
        "{\n\"duration\": 1.0,\n\"texture\": SubResource(\"AtlasTexture_1\")\n},\n"
        "{\n\"duration\": 1.0,\n\"texture\": SubResource(\"AtlasTexture_2\")\n}"
    )
    assert block == expected


def test_godot_tres_braces_balance_for_many_frames_and_cli_zip(tmp_path, capsys):
    from gridlock.engine_export import godot_sprite_frames_tres

    for n in (1, 2, 5, 12):
        t = godot_sprite_frames_tres([{"x": i * 4, "y": 0, "w": 4, "h": 4} for i in range(n)])
        block = _tres_frames_block(t)
        assert block.count("{") == n and block.count("}") == n, (n, block)
        assert block.count('"duration"') == n and block.count('"texture"') == n

    src = tmp_path / "src"
    for i in range(3):
        _sprite(src / f"walk_{i}.png", seed=i)
    out = tmp_path / "s.zip"
    rc, j = _run_json(["sheet", str(src), "-o", str(out), "--engine", "godot",
                       "--engine-animation", "walk", "--engine-fps", "8", "--json"], capsys)
    assert rc == 0 and j["engine"]["frames"] == 3
    tres = zipfile.ZipFile(out).read("sheet_frames.tres").decode("utf-8")
    block = _tres_frames_block(tres)
    assert block.count("{") == 3 and block.count("}") == 3
    assert block.count('"texture": SubResource(') == 3


def test_godot_tres_newline_escape_and_fps_validation_still_hold(tmp_path, capsys):
    from gridlock.engine_export import godot_sprite_frames_tres

    t = godot_sprite_frames_tres([{"x": 0, "y": 0, "w": 4, "h": 4},
                                  {"x": 4, "y": 0, "w": 4, "h": 4}], animation="a\nb")
    assert '"name": &"a\\nb"' in t and "a\nb" not in t
    assert _tres_frames_block(t).count("{") == 2

    src = tmp_path / "src"
    _sprite(src / "a.png")
    for bad in ("0", "-1", "nan", "inf"):
        rc, j = _run_json(["sheet", str(src), "-o", str(tmp_path / f"x{bad}.zip"),
                           "--engine", "godot", "--engine-fps", bad, "--json"], capsys)
        assert rc == 2 and j["error"]["code"] == "E_BAD_SHEET_OPTION", bad


# --- 2) dense budget inside clean_topology (not only at stage boundaries) ---

def test_clean_topology_calls_budget_check_inside_rounds():
    from gridlock.cancel import BudgetExceeded
    from gridlock.topology import clean_topology

    rng = np.random.default_rng(0)
    idx = rng.integers(0, 4, size=(48, 48)).astype(np.uint8)
    lab = np.array([[0.2, 0.0, 0.0], [0.5, 0.0, 0.0], [0.8, 0.0, 0.0]])
    calls = {"n": 0}

    def check():
        calls["n"] += 1
        if calls["n"] >= 2:
            raise BudgetExceeded("dense_grid_budget_exceeded", phase="a4")

    with pytest.raises(BudgetExceeded) as ei:
        clean_topology(idx, lab, max_rounds=3, budget_check=check)
    assert ei.value.details()["phase"] == "a4"
    assert calls["n"] == 2


def test_clean_topology_calls_budget_check_in_long_heap_loop():
    from gridlock.cancel import BudgetExceeded
    from gridlock.topology import clean_topology

    # an isolated-pixel-heavy grid: the raster heap loop runs many pops, so the
    # periodic check inside the loop must fire even when the round check passed
    idx = np.zeros((128, 128), dtype=np.uint8)
    idx[1::2, 1::2] = 1
    lab = np.array([[0.2, 0.0, 0.0], [0.8, 0.0, 0.0]])
    calls = {"n": 0}

    def check():
        calls["n"] += 1
        if calls["n"] > 1:      # let the round check pass, trip inside the loop
            raise BudgetExceeded("dense_grid_budget_exceeded", phase="a4")

    with pytest.raises(BudgetExceeded):
        clean_topology(idx, lab, max_rounds=1, budget_check=check)
    assert calls["n"] == 2


def test_dense_budget_error_has_pitch_hint_in_details_and_cli_message(capsys, monkeypatch):
    from gridlock.cancel import BudgetExceeded
    from gridlock.pipeline import run_stage_a
    import gridlock.pipeline as pipeline_mod

    rng = np.random.default_rng(0)
    img = np.zeros((32, 32, 4), dtype=np.uint8)
    img[..., :3] = rng.integers(0, 255, (32, 32, 3))
    img[..., 3] = 255
    with pytest.raises(BudgetExceeded) as ei:
        run_stage_a(img, mode="snap", dense_budget_s=-1.0)
    det = ei.value.details()
    assert det["reason"] == "dense_grid_budget_exceeded"
    assert "pitch" in det["hint"] and "65,536" in det["hint"]

    def fake_run(*a, **kw):
        raise BudgetExceeded("dense_grid_budget_exceeded", phase="a4",
                             budget_s=20.0, elapsed_s=20.5,
                             grid={"cols": 673, "rows": 379},
                             hint=det["hint"])

    monkeypatch.setattr(pipeline_mod, "run_stage_a", fake_run)
    p = _sprite(Path("/tmp") / "_gl_dense_hint_tmp.png")
    try:
        rc, j = _run_json(["snap", str(p), "--json"], capsys)
    finally:
        p.unlink(missing_ok=True)
    assert rc == 7 and j["error"]["code"] == "E_SNAP_BUDGET"
    assert "pitch" in j["error"]["message"]
    assert j["budget"]["phase"] == "a4" and "hint" in j["budget"]


def test_dense_budget_error_body_uses_hint_when_present():
    from gridlock.server.errors import upload_error_body

    b = upload_error_body("E_DENSE_GRID_BUDGET", "",
                          budget={"reason": "dense_grid_budget_exceeded",
                                  "hint": "pitch를 키워 보세요"})
    assert b["message"] == "pitch를 키워 보세요"
    b2 = upload_error_body("E_DENSE_GRID_BUDGET", "", budget={"reason": "x"})
    assert "pitch" in b2["message"]


# --- 3) view3d bounding-box fill + Studio large preview modal ---------------

def test_view3d_bbox_fills_frame_for_every_shape():
    from gridlock.view3d import FILL_FRACTION, SHAPES, render_view

    idx = np.ones((16, 16), dtype=np.uint8)
    for sh in SHAPES:
        im = render_view(idx, ["#ffffff"], shape=sh, yaw=30, pitch=20, size=128)
        op = im[..., 3] > 0
        ys, xs = np.nonzero(op)
        bw = (xs.max() - xs.min() + 1) / 128.0
        bh = (ys.max() - ys.min() + 1) / 128.0
        assert max(bw, bh) >= FILL_FRACTION - 0.03, (sh, bw, bh)
        assert max(bw, bh) <= 0.98, (sh, bw, bh)
        # the solid is centred: the opaque bbox centre is near the canvas centre
        assert abs((xs.min() + xs.max()) / 2 - 63.5) < 3, sh
        assert abs((ys.min() + ys.max()) / 2 - 63.5) < 3, sh


def test_view3d_gif_frames_share_one_scale():
    import io
    from PIL import Image as _Im
    from gridlock.view3d import render_gif

    idx = np.ones((16, 16), dtype=np.uint8)
    data = render_gif(idx, ["#ffffff"], shape="cube", frames=8, size=64, pitch=20)
    im = _Im.open(io.BytesIO(data))
    widths = []
    for i in range(im.n_frames):
        im.seek(i)
        a = np.asarray(im.convert("RGBA"))
        ys, xs = np.nonzero(a[..., 3] > 0)
        widths.append((xs.max() - xs.min() + 1, ys.max() - ys.min() + 1))
    # a shared fit scale keeps the largest dimension near 0.90*size on every frame
    assert max(max(w, h) for w, h in widths) <= int(0.96 * 64)
    assert min(max(w, h) for w, h in widths) >= int(0.75 * 64)


def test_studio_view3d_modal_markup_and_wiring():
    html = (ROOT / "gridlock/server/static/index.html").read_text(encoding="utf-8")
    js = (ROOT / "gridlock/server/static/js/app.js").read_text(encoding="utf-8")
    css = (ROOT / "gridlock/server/static/styles.css").read_text(encoding="utf-8")
    assert 'id="view3d-modal"' in html and 'id="view3d-big"' in html
    for cid in ("view3d-m-shape", "view3d-m-size", "view3d-m-yaw", "view3d-m-pitch",
                "view3d-m-img", "view3d-modal-close", "view3d-m-png", "view3d-m-gif", "view3d-m-obj"):
        assert f'id="{cid}"' in html, cid
    assert "openView3dModal" in js and "dblclick" in js
    assert 'document.addEventListener("keydown"' in js and "Escape" in js
    assert ".view3d-modal" in css and ".view3d-modal[hidden]" in css
    # panel preview still fits the panel (no horizontal scroll)
    assert ".view3d-canvas { display: block; max-width: 100%" in css


def test_view3d_modal_i18n_keys_parity():
    text = (ROOT / "gridlock/server/static/js/i18n.js").read_text(encoding="utf-8")
    for key in ("view3d.openBig", "view3d.bigTitle", "view3d.close"):
        assert text.count(f'"{key}"') == 4, key
    html = (ROOT / "gridlock/server/static/index.html").read_text(encoding="utf-8")
    for key in ("view3d.openBig", "view3d.bigTitle", "view3d.close"):
        assert f'data-i18n="{key}"' in html or f'data-i18n-title="{key}"' in html


# --- 4) warnings duplicate + pitch_lock naming --------------------------------

def test_manual_grid_warning_appears_once(tmp_path, capsys):
    src = tmp_path / "a.png"
    _sprite(src)
    rc, j = _run_json(["snap", str(src), "--grid", "4x3", "--json"], capsys)
    assert rc in (0, 3)
    assert j["warnings"].count("manual_grid") == 1, j["warnings"]

    src2 = tmp_path / "src"
    _sprite(src2 / "a.png")
    _sprite(src2 / "b.png", seed=1)
    rc, j2 = _run_json(["sheet", str(src2), "-o", str(tmp_path / "s.zip"),
                        "--pitch", "4", "--json"], capsys)
    assert rc == 0
    # top-level warnings is a deduplicated union; each frame's own list has it once
    assert list(j2.get("warnings", [])).count("manual_grid") == 1
    for fd in j2.get("frames_detail", []):
        assert list(fd.get("warnings", [])).count("manual_grid") == 1


def test_sheet_pitch_lock_and_pitch_locked_agree_with_meta(tmp_path, capsys):
    src = tmp_path / "src"
    _sprite(src / "a.png")
    _sprite(src / "b.png", seed=1)
    out = tmp_path / "s.zip"
    rc, j = _run_json(["sheet", str(src), "-o", str(out), "--pitch", "4", "--json"], capsys)
    assert rc == 0
    meta = json.loads(zipfile.ZipFile(out).read("sheet.json"))["meta"]
    assert j["pitch_locked"] is True and j["pitch_lock"] is True
    assert meta["pitch_locked"] is True

    rc, j2 = _run_json(["sheet", str(src), "-o", str(tmp_path / "s2.zip"),
                        "--pitch-lock", "--json"], capsys)
    assert rc == 0 and j2["pitch_locked"] is True and j2["pitch_lock"] is True
    assert j2["pitch_source"] == "first_frame"
