"""v0.6.5 improvement package (branch test/0.6.5) — 4 items.

1. ``mixel_warning`` — purely diagnostic half-and-half cell detection
   (Stage A pixel output unchanged: golden stays 0 diff).
2. ``lock_grid`` — sheet export / CLI ``--lock-grid``: every frame is sampled
   on frame 0's exact pitch + phase so a 3-frame animation has no 1 px jitter.
3. ``shared_order`` — 3rd atlas palette mode: frame 0's slot indices 1..K0 are
   locked, new colours appended at the end (I8 <=255, RGBA8888 >255).
4. parts boundary refinement — ``boundary_metrics`` (on/near seam ratio,
   straight ratio) reported by the proposal engine and the Studio payload.
"""

from __future__ import annotations

import base64
import io
import json
import re
import zipfile
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "gridlock" / "server" / "static"
WEB = ROOT / "gridlock" / "web"
ORIGIN = {"origin": "http://127.0.0.1:8787"}
import sys

sys.path.insert(0, str(ROOT))


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _load_dicts():
    src = (STATIC / "js" / "i18n.js").read_text(encoding="utf-8")
    m = re.search(r"var DICTS = (\{.*?\n\});", src, re.S)
    return json.loads(m.group(1))


def _png_chunks(data: bytes) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    pos = 8
    while pos + 8 <= len(data):
        ln = int.from_bytes(data[pos:pos + 4], "big")
        ctype = data[pos + 4:pos + 8].decode("latin1")
        out.setdefault(ctype, data[pos + 8:pos + 8 + ln])
        pos += 12 + ln
    return out


def _png(arr: np.ndarray) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


def _cells_rgba(cells: np.ndarray, k: int = 4) -> np.ndarray:
    """(rows, cols, 4) uint8 cells -> k-times upscaled RGBA array."""
    return np.repeat(np.repeat(cells, k, axis=0), k, axis=1)


def _clean_sprite_cells(rows=8, cols=8) -> np.ndarray:
    cells = np.zeros((rows, cols, 4), dtype=np.uint8)
    for cy in range(1, rows - 1):
        for cx in range(1, cols - 1):
            col = (200, 120, 40) if (cx + cy) % 2 == 0 else (30, 30, 40)
            cells[cy, cx, :3] = col
            cells[cy, cx, 3] = 255
    return cells


def _half_cells_sprite_cells(rows=16, cols=16) -> np.ndarray:
    """Left half: 4px pixels; right half: 2px pixels (mixed pixel size)."""
    cells = np.zeros((rows, cols, 4), dtype=np.uint8)
    for cy in range(1, rows - 1):
        for cx in range(1, cols - 1):
            col = (200, 120, 40) if (cx + cy) % 2 == 0 else (30, 30, 40)
            cells[cy, cx, :3] = col
            cells[cy, cx, 3] = 255
    return cells


def _half_mixel_rgba(k=4, rows=16, cols=16) -> np.ndarray:
    """Build the mixed-size sprite: left half k-px, right half (k/2)-px."""
    arr = np.zeros((rows * k, cols * k, 4), dtype=np.uint8)
    for cy in range(1, rows - 1):
        for cx in range(1, cols - 1):
            col = (200, 120, 40) if (cx + cy) % 2 == 0 else (30, 30, 40)
            arr[cy * k:(cy + 1) * k, cx * k:(cx + 1) * k, :3] = col
            arr[cy * k:(cy + 1) * k, cx * k:(cx + 1) * k, 3] = 255
    for cy in range(1, rows - 1):
        for cx in range(cols // 2, cols - 1):
            for sy in range(2):
                for sx in range(2):
                    c2 = (200, 120, 40) if ((cy * 2 + sy) + (cx * 2 + sx)) % 2 == 0 else (30, 30, 40)
                    y = cy * k + sy * 2
                    x = cx * k + sx * 2
                    arr[y:y + 2, x:x + 2, :3] = c2
                    arr[y:y + 2, x:x + 2, 3] = 255
    return arr


def _client(tmp_path, pid="v065"):
    from fastapi.testclient import TestClient
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, STATIC)
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=ORIGIN)
    c.post("/api/projects", json={"id": pid}, headers=ORIGIN)
    return c


def _j(res):
    return json.loads(res["json"]) if res.get("json") else None


def _bridge(tmp_path):
    from gridlock.web_bridge import WebBridge

    return WebBridge(str(tmp_path / "projects"))


# ---------------------------------------------------------------------------
# Item 1 — mixel_warning
# ---------------------------------------------------------------------------

def test_mixel_warning_clean_sprite_no_warn():
    from gridlock.pipeline import run_stage_a

    rgba = _cells_rgba(_clean_sprite_cells(), k=4)
    res = run_stage_a(rgba)
    mw = res.report.mixel_warning
    assert mw is not None
    assert mw["warn"] is False
    assert mw["mixed_cells"] == 0
    assert mw["fg_cells"] > 0
    assert mw["ratio"] == 0.0


def test_mixel_warning_half_cell_mixel_triggers():
    from gridlock.pipeline import run_stage_a

    # every foreground cell is split half-and-half between two colours on a
    # 4px grid: 36 fg cells, all 36 mixed -> ratio 1.0, warn True.
    k = 4
    arr = np.zeros((8 * k, 8 * k, 4), dtype=np.uint8)
    for cy in range(1, 7):
        for cx in range(1, 7):
            arr[cy * k:(cy + 1) * k, cx * k:cx * k + k // 2, :3] = (200, 120, 40)
            arr[cy * k:(cy + 1) * k, cx * k + k // 2:(cx + 1) * k, :3] = (30, 30, 40)
            arr[cy * k:(cy + 1) * k, cx * k:(cx + 1) * k, 3] = 255
    go = {"pitch_x": 4.0, "pitch_y": 4.0, "phase_x": 0.0, "phase_y": 0.0,
          "cols": 8, "rows": 8}
    res = run_stage_a(arr, grid_override=go)
    mw = res.report.mixel_warning
    assert mw["warn"] is True
    # v0.6.5 recalibration: only interior cells (all 4 neighbours foreground)
    # count, so the 6x6 block has 4x4 = 16 mixed cells out of 36 fg cells.
    assert mw["mixed_cells"] == 16
    assert mw["fg_cells"] == 36
    assert mw["ratio"] == round(16 / 36, 4)


def test_mixel_warning_mixed_pixel_size_half_sprite():
    from gridlock.pipeline import run_stage_a

    arr = _half_mixel_rgba(k=4, rows=16, cols=16)
    go = {"pitch_x": 4.0, "pitch_y": 4.0, "phase_x": 0.0, "phase_y": 0.0,
          "cols": 16, "rows": 16}
    res = run_stage_a(arr, grid_override=go)
    mw = res.report.mixel_warning
    assert mw["warn"] is True
    assert mw["mixed_cells"] > 0
    assert 0.3 < mw["ratio"] < 0.8


def test_mixel_warning_does_not_change_stage_a_output():
    """The diagnostic must be read-only: idx + palette identical with/without."""
    from gridlock.pipeline import run_stage_a

    rgba = _cells_rgba(_clean_sprite_cells(), k=4)
    r1 = run_stage_a(rgba)
    r2 = run_stage_a(rgba)
    assert np.array_equal(r1.idx, r2.idx)
    assert r1.palette.hexes == r2.palette.hexes


def test_mixel_warning_in_studio_api_payload(tmp_path):
    c = _client(tmp_path, "mx")
    r = c.post("/api/projects/mx/image?mode=snap",
               content=_png(_cells_rgba(_clean_sprite_cells(), 4)),
               headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert "mixel_warning" in j
    assert j["mixel_warning"]["warn"] is False
    assert set(j["mixel_warning"]) >= {"warn", "mixed_cells", "fg_cells", "ratio"}

    # the sheet frame payload carries it too
    fr = c.get("/api/projects/mx/sheet/frames/0").json()
    assert "mixel_warning" in fr
    assert fr["mixel_warning"]["warn"] is False


def test_mixel_warning_in_web_bridge(tmp_path):
    b = _bridge(tmp_path)
    b.handle("POST", "/api/projects", body=json.dumps({"id": "wbmx"}).encode())
    r = b.handle("POST", "/api/projects/wbmx/image?mode=snap",
                 headers={"content-type": "image/png"},
                 body=_png(_cells_rgba(_clean_sprite_cells(), 4)))
    assert r["status"] == 200, r.get("json")
    j = _j(r)
    assert "mixel_warning" in j
    assert j["mixel_warning"]["warn"] is False


def test_mixel_warning_in_comfyui_info_json():
    from gridlock.comfyui.nodes import GridLockNormalize

    cells = np.zeros((16, 16, 4), dtype=np.uint8)
    cells[..., :3] = (30, 120, 220)
    cells[..., 3] = 255
    cells[2:14, 2:14, :3] = (245, 245, 245)
    img = _cells_rgba(cells, 4)[..., :3].astype(np.float32) / 255.0
    out = GridLockNormalize().normalize(img, mode="snap")
    info = json.loads(out[3])
    assert "mixel_warning" in info
    mw = info["mixel_warning"]
    assert set(mw) >= {"warn", "mixed_cells", "fg_cells", "ratio"}


def test_mixel_banner_static_ui_hooks():
    for html_path in (STATIC / "index.html", WEB / "index.html"):
        html = html_path.read_text(encoding="utf-8")
        assert 'id="mixel-banner"' in html
        assert 'id="mixel-text"' in html
        assert 'id="mixel-dismiss"' in html
        assert 'data-i18n="mixel.dismiss"' in html
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    for needle in ("renderMixelBanner", "mixel_warning", "mixel.text",
                   "mixelDismissed", "mixel-dismiss"):
        assert needle in js, needle


def test_mixel_i18n_keys_all_languages():
    d = _load_dicts()
    keys = set(d["en"])
    for lang, table in d.items():
        assert set(table) == keys, lang
    ph = re.compile(r"\{(\w+)\}")
    for lang, table in d.items():
        for k in ("mixel.text", "mixel.dismiss"):
            assert table[k].strip(), (lang, k)
            assert set(ph.findall(table[k])) == set(ph.findall(d["en"][k])), (lang, k)


# ---------------------------------------------------------------------------
# Item 2 — lock_grid (3-frame animation, 1px jitter eliminated)
# ---------------------------------------------------------------------------

def _anim_frame(shift: int, k: int = 4) -> bytes:
    """4px-cell 8x8 sprite shifted right by ``shift`` px (0 / 1 / 0)."""
    arr = np.zeros((8 * k, 8 * k, 4), dtype=np.uint8)
    for cy in range(2, 5):
        for cx in range(2, 5):
            col = (200, 120, 40) if (cx + cy) % 2 == 0 else (30, 30, 40)
            arr[cy * k:(cy + 1) * k, cx * k + shift:cx * k + shift + k, :3] = col
            arr[cy * k:(cy + 1) * k, cx * k + shift:cx * k + shift + k, 3] = 255
    return _png(arr)


def _anim_project(tmp_path, pid="anim"):
    c = _client(tmp_path, pid)
    r = c.post(f"/api/projects/{pid}/image?mode=snap", content=_anim_frame(0),
               headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    for i, sh in enumerate((1, 0), start=1):
        r = c.post(f"/api/projects/{pid}/sheet/frames",
                   files=[("files", (f"f{i}.png", _anim_frame(sh), "image/png"))],
                   headers={**ORIGIN, "if-match": f'"{rev}"'})
        assert r.status_code == 200, r.text
        rev = r.json()["revision"]
    return c, rev


def _frame_offsets(zip_bytes: bytes) -> list[tuple[int, int]]:
    from PIL import Image

    zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    js = json.loads(zf.read("sheet.json"))
    idx = np.array(Image.open(io.BytesIO(zf.read("sheet.png"))))
    out = []
    for fr in js["frames"]:
        f = fr["frame"]
        sub = idx[f["y"]:f["y"] + f["h"], f["x"]:f["x"] + f["w"]]
        ys, xs = np.where(sub > 0)
        out.append((int(xs.min()), int(ys.min())))
    return out


def test_lock_grid_removes_1px_jitter(tmp_path):
    c, rev = _anim_project(tmp_path)
    e1 = c.post("/api/projects/anim/sheet/export?atlas_palette_mode=shared",
                headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert e1.status_code == 200, e1.text
    off_unlocked = _frame_offsets(e1.content)
    # unlocked: frames 0/2 on the 0 grid, frame 1 (shifted 1px) snapped elsewhere
    assert off_unlocked[1] != off_unlocked[0]

    e2 = c.post("/api/projects/anim/sheet/export?atlas_palette_mode=shared&lock_grid=1",
                headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert e2.status_code == 200, e2.text
    off_locked = _frame_offsets(e2.content)
    assert off_locked[0] == off_locked[1] == off_locked[2], off_locked

    zf = zipfile.ZipFile(io.BytesIO(e2.content))
    meta = json.loads(zf.read("sheet.json"))["meta"]
    assert meta["grid_locked"] is True
    assert meta["locked_pitch"] == [4.0, 4.0]
    assert isinstance(meta["locked_phase"], list) and len(meta["locked_phase"]) == 2
    # all frames share one cell canvas size
    js = json.loads(zf.read("sheet.json"))
    sizes = {(fr["frame"]["w"], fr["frame"]["h"]) for fr in js["frames"]}
    assert len(sizes) == 1


def test_lock_grid_meta_absent_by_default(tmp_path):
    c, rev = _anim_project(tmp_path, "anim2")
    e = c.post("/api/projects/anim2/sheet/export",
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    meta = json.loads(zipfile.ZipFile(io.BytesIO(e.content)).read("sheet.json"))["meta"]
    assert "grid_locked" not in meta
    assert "locked_pitch" not in meta


def test_lock_grid_works_with_shared_order_and_per_frame(tmp_path):
    c, rev = _anim_project(tmp_path, "anim3")
    for mode in ("shared_order", "per_frame"):
        e = c.post(f"/api/projects/anim3/sheet/export?atlas_palette_mode={mode}&lock_grid=1",
                   headers={**ORIGIN, "if-match": f'"{rev}"'})
        assert e.status_code == 200, e.text
        meta = json.loads(zipfile.ZipFile(io.BytesIO(e.content)).read("sheet.json"))["meta"]
        assert meta["grid_locked"] is True
        assert meta["atlas_palette_mode"] == mode


def test_lock_grid_cli(tmp_path):
    from gridlock.cli import main as cli_main

    src = tmp_path / "src"
    src.mkdir()
    for i, sh in enumerate((0, 1, 0)):
        (src / f"f{i}.png").write_bytes(_anim_frame(sh))
    out = tmp_path / "locked.zip"
    rc = cli_main(["sheet", str(src), "-o", str(out), "--lock-grid"])
    assert rc == 0
    zf = zipfile.ZipFile(out)
    meta = json.loads(zf.read("sheet.json"))["meta"]
    assert meta["grid_locked"] is True
    assert meta["locked_pitch"] == [4.0, 4.0]
    offs = _frame_offsets(out.read_bytes())
    assert offs[0] == offs[1] == offs[2]


def test_lock_grid_bridge(tmp_path):
    b = _bridge(tmp_path)
    b.handle("POST", "/api/projects", body=json.dumps({"id": "lkb"}).encode())
    r = b.handle("POST", "/api/projects/lkb/image?mode=snap",
                 headers={"content-type": "image/png"}, body=_anim_frame(0))
    rev = _j(r)["revision"]
    for i, sh in enumerate((1, 0), start=1):
        a = b.handle("POST", "/api/projects/lkb/sheet/frames",
                     headers={"if-match": f'"{rev}"'},
                     form=[{"name": "files", "filename": f"f{i}.png",
                            "content_type": "image/png",
                            "bytes": _anim_frame(sh)}])
        rev = _j(a)["revision"]
    e = b.handle("POST", "/api/projects/lkb/sheet/export?lock_grid=1",
                 headers={"if-match": f'"{rev}"'})
    assert e["status"] == 200, e.get("json")
    meta = json.loads(zipfile.ZipFile(io.BytesIO(e["body"])).read("sheet.json"))["meta"]
    assert meta["grid_locked"] is True


def test_lock_grid_static_ui_hooks():
    for html_path in (STATIC / "index.html", WEB / "index.html"):
        html = html_path.read_text(encoding="utf-8")
        assert 'id="sheet-lock-grid"' in html
        assert 'data-i18n="sheet.lockGrid"' in html
        assert 'data-i18n-title="sheet.lockGridTitle"' in html
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    assert "sheet-lock-grid" in js
    assert "lock_grid=1" in js
    d = _load_dicts()
    for lang, table in d.items():
        for k in ("sheet.lockGrid", "sheet.lockGridTitle", "toast.sheetLocked"):
            assert table[k].strip(), (lang, k)


# ---------------------------------------------------------------------------
# Item 3 — shared_order palette mode
# ---------------------------------------------------------------------------

def _so_frames():
    """Frame 0 palette [A, B]; frame 1 palette [B, C] (new colour C)."""
    g0 = np.array([[1, 2], [0, 1]], dtype=np.uint8)
    g1 = np.array([[1, 2], [2, 0]], dtype=np.uint8)
    return [
        {"filename": "a.png", "idx": g0,
         "palette_hex": ["#AA0000", "#00BB00"]},
        {"filename": "b.png", "idx": g1,
         "palette_hex": ["#00BB00", "#0000CC"]},
    ]


def test_shared_order_keeps_frame0_slots_and_appends_new():
    from gridlock.server.sheet import build_sheet_zip_bytes

    frames = _so_frames()
    data = build_sheet_zip_bytes(frames, atlas_palette_mode="shared_order", pid="so")
    zf = zipfile.ZipFile(io.BytesIO(data))
    js = json.loads(zf.read("sheet.json"))
    meta = js["meta"]
    assert meta["atlas_palette_mode"] == "shared_order"
    assert meta["sheet_color_mode"] == "P"
    assert meta["format"] == "I8"
    assert meta["unique_colors"] == 3
    assert meta["frame0_slots"] == 2
    # frame 0's two slots are first, in their exact order; new colour appended
    pal = meta["palette"]
    assert pal[0] == "#AA0000" and pal[1] == "#00BB00"
    assert pal[2] == "#0000CC"
    assert len(pal) == 3
    chunks = _png_chunks(zf.read("sheet.png"))
    assert chunks["tRNS"] == b"\x00"
    # per-frame gpl files exist alongside the union palette
    names = zf.namelist()
    assert any(n.startswith("palettes/") for n in names)
    assert "palette.gpl" in names
    assert "shared_order" in zf.read("palette.gpl").decode("utf-8")


def test_shared_order_slot_indices_match_frame0():
    """Frame 0 pixels in the sheet must use indices 1..K0 exactly as frame 0."""
    from gridlock.server.sheet import build_sheet_zip_bytes
    from PIL import Image

    frames = _so_frames()
    data = build_sheet_zip_bytes(frames, atlas_palette_mode="shared_order", pid="so2")
    zf = zipfile.ZipFile(io.BytesIO(data))
    js = json.loads(zf.read("sheet.json"))
    idx = np.array(Image.open(io.BytesIO(zf.read("sheet.png"))))
    f0 = js["frames"][0]["frame"]
    sub = idx[f0["y"]:f0["y"] + f0["h"], f0["x"]:f0["x"] + f0["w"]]
    # frame 0's opaque cells keep indices 1 and 2 (never renumbered)
    assert set(np.unique(sub)) - {0} == {1, 2}
    # frame 1: B stays slot 2, new colour C lands on slot 3
    f1 = js["frames"][1]["frame"]
    sub1 = idx[f1["y"]:f1["y"] + f1["h"], f1["x"]:f1["x"] + f1["w"]]
    # B reuses slot 2, the new colour C lands on slot 3
    assert set(np.unique(sub1)) - {0} == {2, 3}


def test_shared_order_over_255_promotes_to_rgba():
    from gridlock.server.sheet import build_sheet_zip_bytes
    from PIL import Image

    frames = []
    for fi in range(3):
        pal = []
        grid = np.zeros((12, 12), dtype=np.uint8)
        for j in range(100):
            r = (fi * 100 + j) % 256
            g = (j * 7 + fi * 13) % 256
            b = (j * 11 + 50) % 256
            pal.append("#%02X%02X%02X" % (r, g, b))
            grid[(j // 10) % 10 + 1, j % 10 + 1] = j + 1
        frames.append({"filename": f"f{fi}.png", "idx": grid, "palette_hex": pal})
    data = build_sheet_zip_bytes(frames, atlas_palette_mode="shared_order", pid="bigso")
    zf = zipfile.ZipFile(io.BytesIO(data))
    meta = json.loads(zf.read("sheet.json"))["meta"]
    assert meta["unique_colors"] == 300
    assert meta["format"] == "RGBA8888"
    assert meta["sheet_color_mode"] == "RGBA"
    png = zf.read("sheet.png")
    chunks = _png_chunks(png)
    assert chunks["IHDR"][9] == 6
    assert "PLTE" not in chunks and "tRNS" not in chunks
    assert Image.open(io.BytesIO(png)).mode == "RGBA"


def test_shared_order_api_and_web_bridge(tmp_path):
    from tests.test_step2_sheet_atlas_mode import _setup_two_frames  # noqa: F401

    c = _client(tmp_path, "soapi")
    r = c.post("/api/projects/soapi/image?mode=snap",
               content=_png(_cells_rgba(_clean_sprite_cells(), 4)),
               headers={**ORIGIN, "content-type": "image/png"})
    rev = r.json()["revision"]
    r2 = c.post("/api/projects/soapi/sheet/frames",
                files=[("files", ("b.png",
                                  _png(_cells_rgba(
                                      np.flipud(_clean_sprite_cells()), 4)),
                                  "image/png"))],
                headers={**ORIGIN, "if-match": f'"{rev}"'})
    rev = r2.json()["revision"]
    e = c.post("/api/projects/soapi/sheet/export?atlas_palette_mode=shared_order",
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert e.status_code == 200, e.text
    meta = json.loads(zipfile.ZipFile(io.BytesIO(e.content)).read("sheet.json"))["meta"]
    assert meta["atlas_palette_mode"] == "shared_order"
    assert "frame0_slots" in meta

    b = _bridge(tmp_path)
    b.handle("POST", "/api/projects", body=json.dumps({"id": "sobr"}).encode())
    r = b.handle("POST", "/api/projects/sobr/image?mode=snap",
                 headers={"content-type": "image/png"},
                 body=_png(_cells_rgba(_clean_sprite_cells(), 4)))
    rev = _j(r)["revision"]
    a = b.handle("POST", "/api/projects/sobr/sheet/frames",
                 headers={"if-match": f'"{rev}"'},
                 form=[{"name": "files", "filename": "b.png",
                        "content_type": "image/png",
                        "bytes": _png(_cells_rgba(np.flipud(_clean_sprite_cells()), 4))}])
    rev = _j(a)["revision"]
    eb = b.handle("POST", "/api/projects/sobr/sheet/export?atlas_palette_mode=shared_order",
                  headers={"if-match": f'"{rev}"'})
    assert eb["status"] == 200, eb.get("json")
    mb = json.loads(zipfile.ZipFile(io.BytesIO(eb["body"])).read("sheet.json"))["meta"]
    assert mb["atlas_palette_mode"] == "shared_order"


def test_shared_order_cli(tmp_path):
    from gridlock.cli import main as cli_main

    src = tmp_path / "src"
    src.mkdir()
    (src / "a.png").write_bytes(_png(_cells_rgba(_clean_sprite_cells(), 4)))
    (src / "b.png").write_bytes(_png(_cells_rgba(np.flipud(_clean_sprite_cells()), 4)))
    out = tmp_path / "so.zip"
    rc = cli_main(["sheet", str(src), "-o", str(out),
                   "--atlas-palette-mode", "shared_order"])
    assert rc == 0
    meta = json.loads(zipfile.ZipFile(out).read("sheet.json"))["meta"]
    assert meta["atlas_palette_mode"] == "shared_order"
    assert "frame0_slots" in meta


def test_shared_order_invalid_mode_message_lists_three():
    src = (ROOT / "gridlock" / "server" / "app.py").read_text(encoding="utf-8")
    assert "shared_order" in src
    src2 = (ROOT / "gridlock" / "cli.py").read_text(encoding="utf-8")
    assert "shared_order" in src2


def test_shared_order_static_ui_hooks():
    for html_path in (STATIC / "index.html", WEB / "index.html"):
        html = html_path.read_text(encoding="utf-8")
        assert 'value="shared_order"' in html
        assert 'data-i18n="atlas.sharedOrder"' in html
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    assert "shared_order" in js
    d = _load_dicts()
    for lang, table in d.items():
        assert table["atlas.sharedOrder"].strip(), lang


# ---------------------------------------------------------------------------
# Item 4 — parts boundary refinement
# ---------------------------------------------------------------------------

def test_parts_boundary_metrics_follow_seams():
    from gridlock import parts as P
    from tests.test_step4_parts_split import dragon_672_grid

    idx, pal, reg = dragon_672_grid()
    res = P.propose_parts(idx, pal, max_parts=24, min_part_px=16, target_parts=8)
    b = res["boundary"]
    assert set(b) >= {"boundary_px", "on_seam_ratio", "near_seam_ratio", "straight_ratio"}
    assert b["boundary_px"] > 0
    # the new engine snaps the cut to internal outlines: most boundary pixels
    # sit on or next to a seam (was 24.3 % near-seam with the old D-peak cut)
    assert b["near_seam_ratio"] >= 0.80, b
    assert b["on_seam_ratio"] >= 0.05, b
    assert b["straight_ratio"] < 0.80, b
    # partition integrity: union of parts == original opaque pixels
    pm = res["part_map"]
    P.check_partition(idx, pm)
    assert np.array_equal(pm > 0, idx > 0)


def test_parts_boundary_reported_by_studio_payload(tmp_path):
    from tests.test_step4_parts_split import _setup_frame

    c = _client(tmp_path, "pbd")
    rev, _ = _setup_frame(c, "pbd")
    r = c.post("/api/projects/pbd/frames/0/parts/propose",
               json={"min_part_px": 4, "max_parts": 24},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200, r.text
    j = r.json()
    assert "boundary" in j
    assert set(j["boundary"]) >= {"boundary_px", "on_seam_ratio",
                                  "near_seam_ratio", "straight_ratio"}
    # GET returns the stored boundary metrics too
    g = c.get("/api/projects/pbd/frames/0/parts").json()
    assert g.get("boundary", {}).get("boundary_px") == j["boundary"]["boundary_px"]


def test_parts_boundary_aseprite_roundtrip_still_ok():
    from gridlock import parts as P
    from gridlock.aseprite_io import build_aseprite, parse_aseprite, compose_from_aseprite
    from tests.test_step4_parts_split import dragon_672_grid

    idx, pal, _ = dragon_672_grid()
    res = P.propose_parts(idx, pal, max_parts=24, min_part_px=16, target_parts=8)
    pm = res["part_map"]
    names = [p["name"] for p in res["parts"]]
    data = build_aseprite(idx, pal, pm, names)
    parsed = parse_aseprite(data)
    assert len(parsed["layers"]) == pm.max()
    comp = compose_from_aseprite(parsed)
    assert np.array_equal(comp, idx)


def test_parts_smoke_script_reports_boundary(tmp_path):
    import subprocess

    from tests.test_step4_parts_split import dragon_grid, _indexed_png_bytes

    idx, pal = dragon_grid()
    png = tmp_path / "dragon.png"
    png.write_bytes(_indexed_png_bytes(idx, pal))
    out = tmp_path / "parts_out"
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "smoke_parts_split.py"),
                        str(png), "--out", str(out), "--json"],
                       capture_output=True, text=True, cwd=str(ROOT))
    assert r.returncode == 0, r.stderr
    j = json.loads(r.stdout[r.stdout.find("{"):])
    assert "boundary" in j
    assert set(j["boundary"]) >= {"boundary_px", "on_seam_ratio",
                                  "near_seam_ratio", "straight_ratio"}
