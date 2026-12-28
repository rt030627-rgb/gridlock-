"""v2.5 set consistency — sprite-set helpers for a whole set.

1. Fixed palette matching: ``--palette-file`` on snap / pixelize / sheet / MCP
   uses only the colours of a .gpl / .hex / .pal palette file.
2. One pitch for the whole set (sheet ``--pitch`` / ``--pitch-lock``).
3. Frame baseline alignment (feet on one ground line).
4. Tile seam check / report.
5. Engine metadata export (Godot ``.tres``, …).
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def _sprite(path: Path, cols: int = 8, rows: int = 6, k: int = 4, seed: int = 0,
            pad_bottom: int = 0) -> Path:
    """Opaque two-colour checker inside a 1-cell transparent margin."""
    arr = np.zeros(((rows + pad_bottom) * k, cols * k, 4), dtype=np.uint8)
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


def _gpl(path: Path, colors: list[tuple[int, int, int]]) -> Path:
    lines = ["GIMP Palette", "Name: test", f"Columns: {len(colors)}"]
    lines += [f"{r:3d} {g:3d} {b:3d}\t#{r:02X}{g:02X}{b:02X}" for r, g, b in colors]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _hexfile(path: Path, colors: list[tuple[int, int, int]]) -> Path:
    path.write_text("\n".join(f"{r:02X}{g:02X}{b:02X}" for r, g, b in colors) + "\n",
                    encoding="utf-8")
    return path


def _used_rgb(png_path: Path) -> set[tuple[int, int, int]]:
    img = Image.open(png_path).convert("RGBA")
    arr = np.asarray(img)
    m = arr[:, :, 3] > 0
    return {tuple(int(v) for v in c[:3]) for c in arr[m]}


def _png_palette(png_path: Path) -> list[tuple[int, int, int]]:
    img = Image.open(png_path)
    pal = img.getpalette() or []
    return [tuple(pal[i:i + 3]) for i in range(0, len(pal), 3)]


# --- 1) fixed palette matching ------------------------------------------------

FIXED = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)]


def test_snap_palette_file_uses_only_those_colours(tmp_path, capsys):
    src = _sprite(tmp_path / "a.png")
    pal = _gpl(tmp_path / "p.gpl", FIXED)
    out = tmp_path / "out.png"
    rc, j = _run_json(["snap", str(src), "-o", str(out), "--grid", "8x6",
                       "--palette-file", str(pal), "--json"], capsys)
    assert rc == 0 and j["ok"] is True
    assert j["palette_source"] == "file" and j["palette_file"] == str(pal)
    assert j["palette_count"] == 4
    assert set(j["palette"]) == {"#%02X%02X%02X" % c for c in FIXED}
    assert j["palette"] == ["#FF0000", "#00FF00", "#0000FF", "#FFFF00"]
    used = _used_rgb(out)
    assert used <= set(FIXED) and used


def test_snap_palette_file_hex_lospec(tmp_path, capsys):
    src = _sprite(tmp_path / "a.png")
    pal = _hexfile(tmp_path / "p.hex", [(0, 0, 0), (255, 255, 255)])
    out = tmp_path / "out.png"
    rc, j = _run_json(["snap", str(src), "-o", str(out), "--grid", "8x6",
                       "--palette-file", str(pal), "--json"], capsys)
    assert rc == 0 and j["palette_count"] == 2
    assert _used_rgb(out) <= {(0, 0, 0), (255, 255, 255)}


def test_pixelize_palette_file(tmp_path, capsys):
    src = _sprite(tmp_path / "a.png")
    pal = _gpl(tmp_path / "p.gpl", FIXED)
    out = tmp_path / "out.png"
    rc, j = _run_json(["pixelize", str(src), "--size", "8", "-o", str(out),
                       "--palette-file", str(pal), "--json"], capsys)
    assert rc == 0 and j["palette_source"] == "file" and j["palette_count"] == 4
    assert _used_rgb(out) <= set(FIXED)


def test_sheet_palette_file_locks_every_frame(tmp_path, capsys):
    src = tmp_path / "src"
    _sprite(src / "a.png")
    _sprite(src / "b.png", seed=1)
    pal = _gpl(tmp_path / "p.gpl", FIXED)
    out = tmp_path / "s.zip"
    rc, j = _run_json(["sheet", str(src), "-o", str(out),
                       "--palette-file", str(pal), "--json"], capsys)
    assert rc == 0 and j["palette_source"] == "file" and j["palette_count"] == 4
    zf = zipfile.ZipFile(out)
    js = json.loads(zf.read("sheet.json"))
    assert [h.upper() for h in js["meta"]["palette"]] == [h for h in
                                                          ["#FF0000", "#00FF00", "#0000FF", "#FFFF00"]]
    # every opaque pixel of the sheet is one of the file's colours
    img = Image.open(zf.open("sheet.png")).convert("RGBA")
    arr = np.asarray(img)
    m = arr[:, :, 3] > 0
    assert {tuple(int(v) for v in c[:3]) for c in arr[m]} <= set(FIXED)


def test_palette_file_missing_or_empty_is_exit_2(tmp_path, capsys):
    src = _sprite(tmp_path / "a.png")
    out = tmp_path / "out.png"
    rc, j = _run_json(["snap", str(src), "-o", str(out), "--grid", "8x6",
                       "--palette-file", str(tmp_path / "nope.gpl"), "--json"], capsys)
    assert rc == 2 and j["error"]["code"] == "E_PALETTE_FILE"
    empty = tmp_path / "empty.hex"
    empty.write_text("", encoding="utf-8")
    rc, j = _run_json(["snap", str(src), "-o", str(out), "--grid", "8x6",
                       "--palette-file", str(empty), "--json"], capsys)
    assert rc == 2 and j["error"]["code"] == "E_PALETTE_FILE"


def test_mcp_convert_accepts_palette_file(tmp_path):
    from gridlock import mcp_tools

    src = _sprite(tmp_path / "a.png")
    pal = _gpl(tmp_path / "p.gpl", FIXED)
    j = mcp_tools.convert(str(src), str(tmp_path / "o.png"), "snap",
                          grid="8x6", palette_file=str(pal))
    assert j["ok"] is True and j["palette_source"] == "file"
    assert j["palette_count"] == 4


# --- 2) one pitch for the whole set -----------------------------------------

def _sheet_pitches(zip_path: Path):
    zf = zipfile.ZipFile(zip_path)
    js = json.loads(zf.read("sheet.json"))
    return js["meta"], zf


def test_sheet_pitch_explicit_locks_every_frame(tmp_path, capsys):
    src = tmp_path / "src"
    _sprite(src / "a.png")
    _sprite(src / "b.png", seed=1, pad_bottom=1)
    out = tmp_path / "s.zip"
    rc, j = _run_json(["sheet", str(src), "-o", str(out), "--pitch", "4",
                       "--json"], capsys)
    # v2.5 weekend check 8: pitch_lock / pitch_locked both mean "one pitch for
    # the whole set" and agree with sheet.json meta for an explicit --pitch.
    assert rc == 0 and j["pitch_lock"] is True and j["pitch_locked"] is True
    assert j["pitch"] == [4.0, 4.0] and j["pitch_source"] == "explicit"
    assert all(fd["pitch"] == {"x": 4.0, "y": 4.0} for fd in j["frames_detail"])
    meta, _ = _sheet_pitches(out)
    assert meta["pitch"] == [4.0, 4.0]
    assert meta["pitch_locked"] is True
    assert meta["pitch_source"] == "explicit"


def test_sheet_pitch_lock_uses_first_frame(tmp_path, capsys):
    src = tmp_path / "src"
    _sprite(src / "a.png")
    _sprite(src / "b.png", seed=1)
    out = tmp_path / "s.zip"
    rc, j = _run_json(["sheet", str(src), "-o", str(out), "--pitch-lock",
                       "--json"], capsys)
    assert rc == 0 and j["pitch_lock"] is True and j["pitch_source"] == "first_frame"
    p0 = j["frames_detail"][0]["pitch"]
    assert all(fd["pitch"] == p0 for fd in j["frames_detail"])


def test_sheet_pitch_and_lock_grid_conflict(tmp_path, capsys):
    src = tmp_path / "src"
    _sprite(src / "a.png")
    rc, j = _run_json(["sheet", str(src), "-o", str(tmp_path / "s.zip"),
                       "--lock-grid", "--pitch", "4", "--json"], capsys)
    assert rc == 2 and j["error"]["code"] == "E_BAD_SHEET_OPTION"


# --- 3) frame baseline alignment --------------------------------------------

def test_sheet_align_baseline_puts_feet_on_one_line(tmp_path, capsys):
    src = tmp_path / "src"
    _sprite(src / "a.png")                      # 6 rows tall
    _sprite(src / "b.png", seed=1, rows=4)  # shorter sprite, feet higher
    out = tmp_path / "s.zip"
    rc, j = _run_json(["sheet", str(src), "-o", str(out), "--align-baseline",
                       "--json"], capsys)
    assert rc == 0 and j["baseline_aligned"] is True
    assert len(j["baseline_shifts"]) == 2
    assert j["baseline_shifts"][0] == 0
    assert j["baseline_shifts"][1] > 0
    meta, zf = _sheet_pitches(out)
    assert meta["baseline_aligned"] is True
    assert meta["baseline_shifts"] == j["baseline_shifts"]
    # in the sheet, every frame's lowest opaque row sits on the same ground line
    js = json.loads(zf.read("sheet.json"))
    img = Image.open(zf.open("sheet.png")).convert("RGBA")
    arr = np.asarray(img)
    local = []
    for fr in js["frames"]:
        f = fr["frame"]
        sub = arr[f["y"]:f["y"] + f["h"], f["x"]:f["x"] + f["w"], 3]
        ys = np.nonzero(sub.any(axis=1))[0]
        local.append(int(ys.max() + 1))   # feet row inside the frame
    assert len(set(local)) == 1, local
    assert local[0] == meta["baseline"]


def test_sheet_align_baseline_absent_by_default(tmp_path, capsys):
    src = tmp_path / "src"
    _sprite(src / "a.png")
    out = tmp_path / "s.zip"
    rc, j = _run_json(["sheet", str(src), "-o", str(out), "--json"], capsys)
    assert rc == 0 and "baseline_aligned" not in j
    meta, _ = _sheet_pitches(out)
    assert "baseline_aligned" not in meta


def test_align_frames_baseline_shifts_only_short_frames():
    from gridlock.server.sheet import align_frames_baseline

    tall = np.zeros((10, 4), dtype=np.uint8); tall[2:10] = 1
    short = np.zeros((6, 4), dtype=np.uint8); short[0:4] = 1
    fr = [{"filename": "a", "idx": tall, "palette_hex": ["#FFFFFF"]},
          {"filename": "b", "idx": short, "palette_hex": ["#FFFFFF"]}]
    out, shifts, base = align_frames_baseline(fr)
    assert base == 10 and shifts == [0, 6]
    assert out[0]["idx"].shape[0] == out[1]["idx"].shape[0]
    for f in out:
        ys = np.nonzero(f["idx"].any(axis=1))[0]
        assert int(ys.max() + 1) == 10


# --- 4) tile seam check -------------------------------------------------------

def _tile(path: Path, seamless: bool) -> Path:
    """A 4x4 opaque tile: seamless has the same left/right and top/bottom colour."""
    arr = np.zeros((4, 4, 4), dtype=np.uint8)
    arr[:, :, 3] = 255
    arr[:, :, :3] = (40, 120, 200)
    if not seamless:
        arr[:, 0, :3] = (250, 10, 10)     # left edge differs from right
        arr[0, :, :3] = (250, 10, 10)     # top edge differs from bottom
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(arr, "RGBA").save(path)
    return path


def test_seam_cli_seamless_tile_is_exit_0(tmp_path, capsys):
    p = _tile(tmp_path / "t.png", True)
    rc, j = _run_json(["seam", str(p), "--json"], capsys)
    assert rc == 0 and j["ok"] is True and j["seamless"] is True
    assert j["seam_count"] == 0 and j["seamless_count"] == 1
    t = j["tiles"][0]
    assert t["left_right"]["mismatch"] == 0 and t["top_bottom"]["mismatch"] == 0


def test_seam_cli_seamed_tile_is_exit_4_and_reports_edges(tmp_path, capsys):
    p = _tile(tmp_path / "bad.png", False)
    rc, j = _run_json(["seam", str(p), "--json"], capsys)
    assert rc == 4 and j["ok"] is False and j["seamless"] is False
    assert j["seam_count"] == 1
    t = j["tiles"][0]
    assert t["left_right"]["mismatch"] == 3 and t["left_right"]["mismatch_ratio"] == 0.75
    assert t["top_bottom"]["mismatch"] == 3
    assert t["left_right"]["max_delta_e"] > 0.1
    assert "tile_seam" in j["warnings"]


def test_seam_folder_and_tolerance(tmp_path, capsys):
    d = tmp_path / "tiles"
    _tile(d / "ok.png", True)
    _tile(d / "bad.png", False)
    rc, j = _run_json(["seam", str(d), "--json"], capsys)
    assert rc == 4 and j["total"] == 2 and j["seamless_count"] == 1
    # a tolerance lets a near-matching edge pass (the colour gap is ~0.4 OKLab)
    rc, j = _run_json(["seam", str(d), "--tol", "1.0", "--json"], capsys)
    assert rc == 0 and j["seamless"] is True


def test_seam_report_file_written(tmp_path, capsys):
    p = _tile(tmp_path / "t.png", False)
    rep = tmp_path / "seam.json"
    rc, j = _run_json(["seam", str(p), "--report", str(rep), "--json"], capsys)
    assert rc == 4 and j["tiles"]
    r = json.loads(rep.read_text(encoding="utf-8"))
    assert r["seam_count"] == 1 and r["tiles"][0]["top_bottom"]["mismatch"] == 3


def test_seam_transparent_edges_match():
    from gridlock.seam import check_tile_seam

    arr = np.zeros((5, 5, 4), dtype=np.uint8)   # all transparent
    rep = check_tile_seam(arr)
    assert rep["seamless"] is True


# --- 5) engine metadata export (Godot .tres) ---------------------------------

def test_sheet_engine_godot_writes_tres(tmp_path, capsys):
    src = tmp_path / "src"
    _sprite(src / "a.png")
    _sprite(src / "b.png", seed=1)
    out = tmp_path / "s.zip"
    rc, j = _run_json(["sheet", str(src), "-o", str(out), "--engine", "godot",
                       "--engine-animation", "walk", "--engine-fps", "8",
                       "--json"], capsys)
    assert rc == 0 and j["engine"]["name"] == "godot"
    assert j["engine"]["file"] == "sheet_frames.tres"
    assert j["engine"]["animation"] == "walk" and j["engine"]["fps"] == 8.0
    zf = zipfile.ZipFile(out)
    assert "sheet_frames.tres" in zf.namelist()
    tres = zf.read("sheet_frames.tres").decode("utf-8")
    assert '[gd_resource type="SpriteFrames"' in tres
    assert 'path="res://sheet.png"' in tres
    assert tres.count('[sub_resource type="AtlasTexture"') == 2
    assert '"name": &"walk"' in tres and '"speed": 8.0' in tres
    assert '"loop": true' in tres
    js = json.loads(zf.read("sheet.json"))
    assert js["meta"]["engine"]["name"] == "godot"
    # the regions match sheet.json's frame rectangles
    import re
    regions = re.findall(r"region = Rect2\((\d+), (\d+), (\d+), (\d+)\)", tres)
    assert len(regions) == 2
    for fr, (x, y, w, h) in zip(js["frames"], regions):
        f = fr["frame"]
        assert (int(x), int(y), int(w), int(h)) == (f["x"], f["y"], f["w"], f["h"])


def test_sheet_engine_absent_by_default(tmp_path, capsys):
    src = tmp_path / "src"
    _sprite(src / "a.png")
    out = tmp_path / "s.zip"
    rc, j = _run_json(["sheet", str(src), "-o", str(out), "--json"], capsys)
    assert rc == 0 and "engine" not in j
    zf = zipfile.ZipFile(out)
    assert "sheet_frames.tres" not in zf.namelist()
    assert "engine" not in json.loads(zf.read("sheet.json"))["meta"]


def test_sheet_engine_godot_with_scale_and_no_loop(tmp_path, capsys):
    src = tmp_path / "src"
    _sprite(src / "a.png")
    out = tmp_path / "s.zip"
    rc, j = _run_json(["sheet", str(src), "-o", str(out), "--engine", "godot",
                       "--scale", "4", "--engine-no-loop", "--json"], capsys)
    assert rc == 0 and j["engine"]["loop"] is False
    tres = zipfile.ZipFile(out).read("sheet_frames.tres").decode("utf-8")
    assert '"loop": false' in tres
    js = json.loads(zipfile.ZipFile(out).read("sheet.json"))
    f = js["frames"][0]["frame"]
    assert f"region = Rect2({f['x']}, {f['y']}, {f['w']}, {f['h']})" in tres


def test_godot_tres_builder_unit():
    from gridlock.engine_export import build_engine_meta

    name, data, meta = build_engine_meta(
        "godot", [{"x": 0, "y": 0, "w": 4, "h": 6}, {"x": 4, "y": 0, "w": 4, "h": 6}],
        scale=2, animation="idle", fps=4.0, loop=False)
    text = data.decode("utf-8")
    assert name == "sheet_frames.tres"
    assert meta == {"name": "godot", "file": "sheet_frames.tres", "animation": "idle",
                    "fps": 4.0, "loop": False, "frames": 2}
    assert text.count("AtlasTexture_") >= 2
    assert "Rect2(0, 0, 8, 12)" in text
    with pytest.raises(ValueError):
        build_engine_meta("unity", [], scale=1)


# --- v2.5 missing 2.0 item 3: dense-grid time cap and reason record --------

def test_dense_stage_budget_threshold():
    from gridlock.cancel import (DENSE_CELL_THRESHOLD, DENSE_STAGE_BUDGET_S,
                                 dense_stage_budget)

    assert DENSE_CELL_THRESHOLD == 65_536
    assert dense_stage_budget(256, 256) == DENSE_STAGE_BUDGET_S
    assert dense_stage_budget(255, 256) is None
    assert dense_stage_budget(1024, 1024, budget_s=3.0) == 3.0


def test_dense_budget_exceeded_records_reason():
    from gridlock.cancel import BudgetExceeded
    from gridlock.pipeline import run_stage_a

    rng = np.random.default_rng(0)
    img = np.zeros((32, 32, 4), dtype=np.uint8)
    img[..., :3] = rng.integers(0, 255, (32, 32, 3))
    img[..., 3] = 255
    with pytest.raises(BudgetExceeded) as ei:
        run_stage_a(img, mode="snap", dense_budget_s=-1.0)
    det = ei.value.details()
    assert det["reason"] == "dense_grid_budget_exceeded"
    assert det["budget_s"] == -1.0
    assert det["phase"] in ("a2", "a3", "a3_kmeans", "a4")
    assert "grid" in det and set(det["grid"]) == {"cols", "rows"}


def test_dense_budget_cli_json_error_carries_budget(monkeypatch, capsys):
    import gridlock.pipeline as pipeline_mod
    from gridlock.cancel import BudgetExceeded

    def fake_run(*a, **kw):
        raise BudgetExceeded("dense_grid_budget_exceeded", phase="a3_kmeans",
                             budget_s=20.0, elapsed_s=21.5,
                             grid={"cols": 257, "rows": 257})

    monkeypatch.setattr(pipeline_mod, "run_stage_a", fake_run)
    p = _sprite(Path("/tmp") / "_gl_dense_tmp.png")
    rc = None
    try:
        rc, j = _run_json(["snap", str(p), "--json"], capsys)
    finally:
        p.unlink(missing_ok=True)
    assert rc == 7 and j["error"]["code"] == "E_SNAP_BUDGET"
    assert j["budget"]["reason"] == "dense_grid_budget_exceeded"
    assert j["budget"]["phase"] == "a3_kmeans"
    assert j["budget"]["elapsed_s"] == 21.5


def test_dense_budget_server_job_records_code_and_reason(monkeypatch, tmp_path):
    from gridlock.cancel import BudgetExceeded
    from gridlock.server import compute as compute_mod

    def boom(ev):
        raise BudgetExceeded("dense_grid_budget_exceeded", phase="a3_kmeans",
                             budget_s=20.0, elapsed_s=20.3,
                             grid={"cols": 257, "rows": 257})

    job = compute_mod.run("p1", "upload", boom, job_id="dense-job-test")
    assert job["status"] == "failed"
    assert job["error_code"] == "E_DENSE_GRID_BUDGET"
    assert job["budget"]["reason"] == "dense_grid_budget_exceeded"


def test_dense_budget_error_body_has_message_and_budget():
    from gridlock.server.errors import upload_error_body

    b = upload_error_body("E_DENSE_GRID_BUDGET", "", budget={"reason": "dense_grid_budget_exceeded"})
    assert "빽빽" in b["message"] and b["budget"]["reason"] == "dense_grid_budget_exceeded"


# --- v2.5 missing 2.0 item 1: 3D face-mapping preview ----------------------

def _tiny_sprite():
    rng = np.random.default_rng(2)
    pal = ["#FF0000", "#00FF00", "#0000FF", "#FFFF00"]
    idx = rng.integers(1, 5, size=(12, 12), dtype=np.uint8)
    return idx, pal


def test_view3d_geometry_shapes_and_uvs():
    from gridlock.view3d import SHAPES, build_geometry

    assert SHAPES == ("plane", "cube", "box", "octa")
    for sh in SHAPES:
        g = build_geometry(sh, 16, 16)
        assert g["verts"] and g["uvs"] and g["tris"]
        for t in g["tris"]:
            assert len(t) == 6
    assert len(build_geometry("plane", 16, 16)["tris"]) == 2
    assert len(build_geometry("cube", 16, 16)["tris"]) == 12
    assert len(build_geometry("octa", 16, 16)["tris"]) == 8
    with pytest.raises(ValueError):
        build_geometry("sphere", 16, 16)


def test_view3d_render_nearest_and_transparent_skip():
    from gridlock.view3d import render_view

    idx, pal = _tiny_sprite()
    idx[0, 0] = 0   # transparent texel
    im = render_view(idx, pal, shape="plane", yaw=0, pitch=0, size=64)
    assert im.shape == (64, 64, 4) and im.dtype == np.uint8
    opaque = im[..., 3] > 0
    assert 200 < int(opaque.sum()) < 64 * 64
    # nearest only: every opaque pixel colour is a palette colour scaled by the flat
    # face brightness (one face → one shade)
    cols = {tuple(c) for c in im[opaque][:, :3]}
    assert len(cols) <= len(pal)


def test_view3d_gif_defaults_and_size():
    import io
    from PIL import Image
    from gridlock.view3d import GIF_FPS_DEFAULT, GIF_FRAMES_DEFAULT, render_gif

    assert GIF_FRAMES_DEFAULT == 24 and GIF_FPS_DEFAULT == 12
    idx, pal = _tiny_sprite()
    data = render_gif(idx, pal, frames=3, size=48)
    im = Image.open(io.BytesIO(data))
    assert im.format == "GIF" and im.n_frames == 3
    assert im.size == (48, 48)


def test_view3d_obj_export_members():
    from gridlock.view3d import export_obj

    idx, pal = _tiny_sprite()
    m = export_obj(idx, pal, shape="cube")
    assert set(m) == {"sprite.obj", "sprite.mtl", "texture.png"}
    obj = m["sprite.obj"].decode()
    assert "mtllib sprite.mtl" in obj and "\nvt " in obj and "\nf " in obj
    assert "map_Kd texture.png" in m["sprite.mtl"].decode()
    assert m["texture.png"][:8] == b"\x89PNG\r\n\x1a\n"


def test_view3d_cli_and_api(tmp_path):
    from PIL import Image as _Im

    rng = np.random.default_rng(5)
    img = np.zeros((12, 12, 4), dtype=np.uint8)
    img[..., :3] = rng.integers(0, 255, (12, 12, 3))
    img[..., 3] = 255
    src = tmp_path / "s.png"
    _Im.fromarray(img).save(src)
    out = tmp_path / "o.obj"
    from gridlock.cli import main as cli_main

    rc = cli_main(["view3d", str(src), "--shape", "box", "--format", "obj", "-o", str(out),
                   "--json"])
    assert rc == 0 and out.exists() and out.read_bytes()[:2] == b"PK"

    # Studio API: upload, preview png, export gif
    from fastapi.testclient import TestClient
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    static = ROOT / "gridlock" / "server" / "static"
    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, static)
    h = {"origin": "http://127.0.0.1:8787"}
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=h)
    c.post("/api/projects", json={"id": "v3d"}, headers=h)
    pid = "v3d"
    up = c.post(f"/api/projects/{pid}/image", content=src.read_bytes(),
                headers={**h, "content-type": "image/png"})
    assert up.status_code == 200, up.text
    r = c.get(f"/api/projects/{pid}/frames/0/view3d?shape=plane&yaw=0&pitch=0&size=64",
              headers=h)
    assert r.status_code == 200 and r.content[:8] == b"\x89PNG\r\n\x1a\n"
    rev = c.get(f"/api/projects/{pid}").json().get("revision")
    r = c.post(f"/api/projects/{pid}/frames/0/view3d/export?format=gif&shape=cube&size=32",
               headers={**h, "if-match": f'"{rev}"'})
    assert r.status_code == 200 and r.content[:4] == b"GIF8"
    r = c.get(f"/api/projects/{pid}/frames/0/view3d?shape=sphere", headers=h)
    assert r.status_code == 400


# --- v2.5 missing 2.0 item 2: deterministic quality lint -------------------

def test_lint_passes_clean_grid_and_fails_obviously_broken():
    from gridlock.lint import run_lint

    idx = np.zeros((8, 8), dtype=np.uint8)
    idx[2:6, 2:6] = 1
    ok = run_lint(idx, palette_size=2, palette_limit=16, validation={"status": "pending"})
    assert ok["pass"] is True and ok["failed"] == []
    assert ok["advisory"] is True and ok["validation"]["status"] == "pending"
    assert all(set(c) == {"id", "pass", "value", "threshold", "reason"} for c in ok["checks"])
    assert "score" not in ok

    # scattered single cells → speck_ratio fails
    speck = np.zeros((16, 16), dtype=np.uint8)
    for y in range(0, 16, 2):
        for x in range(0, 16, 2):
            speck[y, x] = 1
    bad = run_lint(speck, validation={"status": "pending"})
    assert "speck_ratio" in bad["failed"] and bad["pass"] is False

    # palette overflow only when a limit is given
    over = run_lint(idx, palette_size=20, palette_limit=16, validation={"status": "pending"})
    assert "palette_overflow" in over["failed"]

    # empty output
    empty = run_lint(np.zeros((4, 4), dtype=np.uint8), validation={"status": "pending"})
    assert "empty_output" in empty["failed"]


def test_lint_validation_gate_math():
    from gridlock.lint import VALIDATION_MIN_N, validate_labels

    assert VALIDATION_MIN_N == 20
    good = [{"lint": {"pass": True}, "human": "good"} for _ in range(12)] + \
           [{"lint": {"pass": False}, "human": "bad"} for _ in range(8)]
    rec = validate_labels(good)
    assert rec["n"] == 20 and rec["status"] == "validated_ok"
    assert rec["accuracy"] == 1.0 and rec["false_pass_rate"] == 0.0

    wrong = [{"lint": {"pass": True}, "human": "good"} for _ in range(10)] + \
            [{"lint": {"pass": True}, "human": "bad"} for _ in range(10)]
    rec2 = validate_labels(wrong)
    assert rec2["status"] == "pending" and rec2["false_pass_rate"] == 1.0

    small = good[:5]
    assert validate_labels(small)["status"] == "pending"


def test_lint_validation_script_writes_pending_record(tmp_path):
    import subprocess
    import sys

    labels = tmp_path / "labels.json"
    labels.write_text(json.dumps([{"lint": {"pass": True}, "human": "good"}]), encoding="utf-8")
    out = tmp_path / "v.json"
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "lint_validate.py"),
                        str(labels), "--out", str(out)], capture_output=True, text=True)
    assert r.returncode == 1
    rec = json.loads(out.read_text(encoding="utf-8"))
    assert rec["status"] == "pending" and rec["n"] == 1
    assert json.loads((ROOT / "reports" / "lint_validation.json").read_text(encoding="utf-8"))["status"] == "pending"


def test_lint_reaches_pipeline_report_and_cli_json(tmp_path, capsys):
    from gridlock.pipeline import run_stage_a

    src = _sprite(tmp_path / "l.png")
    rgba = np.asarray(Image.open(src).convert("RGBA")).copy()
    res = run_stage_a(rgba, palette_size=8)
    ql = res.report.quality_lint
    assert ql is not None and "checks" in ql and ql["advisory"] is True

    rc, j = _run_json(["snap", str(src), "--json"], capsys)
    assert rc in (0, 3) and "quality_lint" in j and j["quality_lint"]["advisory"] is True


# --- view3d camera / winding fix (2026-12-25) -------------------------------

def test_view3d_faces_wind_outward_and_solids_are_visible():
    from gridlock.view3d import SHAPES, build_geometry, render_view

    for sh in SHAPES:
        g = build_geometry(sh, 16, 16)
        V = np.asarray(g["verts"], dtype=float)
        for t in g["tris"]:
            a, b, c = t[:3]
            n = np.cross(V[b] - V[a], V[c] - V[a])
            cen = (V[a] + V[b] + V[c]) / 3.0
            if sh == "plane":          # flat quad at z=0: normal must face +z
                assert n[2] > 0, t[:3]
            else:
                assert float(n @ cen) > 0, (sh, t[:3])   # outward winding
    idx = np.ones((16, 16), dtype=np.uint8)
    for sh in ("plane", "cube", "box", "octa"):
        im = render_view(idx, ["#ffffff"], shape=sh, yaw=30, pitch=20, size=128)
        assert (im[..., 3] > 0).mean() > 0.02, sh


def test_view3d_camera_scales_with_sprite_and_never_crashes():
    from gridlock.view3d import render_view

    frac = None
    for n in (4, 8, 10, 12, 16, 32, 64):
        idx = np.ones((n, n), dtype=np.uint8)
        im = render_view(idx, ["#ffffff"], shape="cube", yaw=0, pitch=0, size=64)
        f = float((im[..., 3] > 0).mean())
        # v2.5 weekend check 8: the camera now fits the projected bounding box
        # to FILL_FRACTION (0.90) of the canvas, so a front-facing cube fills
        # ~0.82 of the frame instead of ~0.3 (it looked tiny in the panel).
        assert 0.7 < f < 0.95, (n, f)
        if frac is None:
            frac = f
        assert abs(f - frac) < 0.02, (n, f, frac)
    # octa must not render empty in any rotation
    idx = np.ones((16, 16), dtype=np.uint8)
    for yaw in (0, 45, 90, 135, 180, 225, 270, 315):
        im = render_view(idx, ["#ffffff"], shape="octa", yaw=yaw, pitch=20, size=96)
        assert (im[..., 3] > 0).sum() > 100, yaw


# --- view3d CLI validation + obj default name (2026-12-25) -------------------

def test_view3d_cli_rejects_bad_size_frames_and_names_obj_zip(tmp_path):
    import io
    from PIL import Image as _Im
    from gridlock.cli import main as cli_main

    img = np.zeros((10, 10, 4), dtype=np.uint8)
    img[..., :3] = (200, 40, 40)
    img[..., 3] = 255
    src = tmp_path / "s.png"
    _Im.fromarray(img).save(src)

    for bad in (["--size", "4"], ["--size", "-5"]):
        rc = cli_main(["view3d", str(src), "-o", str(tmp_path / "x.png"), *bad, "--json"])
        assert rc == 2, bad
    for bad in (["--format", "gif", "--frames", "0"], ["--format", "gif", "--frames", "-3"],
                ["--format", "gif", "--fps", "0"]):
        rc = cli_main(["view3d", str(src), "-o", str(tmp_path / "x.gif"), *bad, "--json"])
        assert rc == 2, bad

    # default output for --format obj is a .zip (the bytes are a ZIP archive)
    rc = cli_main(["view3d", str(src), "--format", "obj", "--json"])
    assert rc == 0
    z = tmp_path / "s_3d_cube.zip"
    assert z.exists() and z.read_bytes()[:2] == b"PK"

    # render_gif itself refuses bad frames/fps
    from gridlock.view3d import render_gif
    idx = np.ones((8, 8), dtype=np.uint8)
    for kw in ({"frames": 0}, {"frames": -3}, {"fps": 0}):
        try:
            render_gif(idx, ["#ffffff"], **kw)
        except ValueError as e:
            assert str(e).startswith(("E_BAD_FRAMES", "E_BAD_FPS"))
        else:
            raise AssertionError(kw)


# --- 2.5 weekend self-check (2026-12-25): engine fps / report write / tres name escaping --

def test_sheet_engine_fps_must_be_positive_finite(tmp_path, capsys):
    src = tmp_path / "src"
    _sprite(src / "a.png")
    out = tmp_path / "s.zip"
    for bad in ("0", "-5", "nan", "inf"):
        rc, j = _run_json(["sheet", str(src), "-o", str(out), "--engine", "godot",
                           "--engine-fps", bad, "--json"], capsys)
        assert rc == 2, (bad, rc)
        assert j["error"]["code"] == "E_BAD_SHEET_OPTION", bad
    assert not out.exists()


def test_godot_tres_escapes_newlines_in_animation_name():
    from gridlock.engine_export import godot_sprite_frames_tres

    t = godot_sprite_frames_tres([{"x": 0, "y": 0, "w": 4, "h": 4}], animation="a\nb")
    assert '"name": &"a\\nb"' in t
    assert "a\nb" not in t


def test_report_write_failure_is_exit_8_not_internal(tmp_path, capsys):
    src = tmp_path / "a.png"
    _sprite(src)
    bad = tmp_path / "nope" / "r.json"
    rc, j = _run_json(["seam", str(src), "--report", str(bad), "--json"], capsys)
    assert rc == 8 and j["error"]["code"] == "E_OUTPUT_WRITE"
    rc, j = _run_json(["snap", str(src), "-o", str(tmp_path / "o.png"),
                       "--report", str(bad), "--json"], capsys)
    assert rc == 8 and j["error"]["code"] == "E_OUTPUT_WRITE"
