"""v2.0 Step 2 tests: Sheet ZIP atlas palette mode (shared | per_frame).

* ``shared`` (default) keeps the historical export: every frame remapped to
  frame 0's / edited palette, Indexed PNG (mode=P, tRNS=0), meta.format I8,
  root palette.gpl, members {sheet.png, sheet.json, palette.gpl}.
* ``per_frame`` keeps each frame's own colours: union of used opaque colours
  in frame order; Indexed PNG when <= 255 colours (meta.format I8), otherwise
  lossless RGBA (meta.format RGBA8888); palettes/NNN_<stem>.gpl per frame plus
  a root union palette.gpl; meta gains atlas_palette_mode / sheet_color_mode /
  unique_colors / palettes.
* Invalid atlas_palette_mode -> HTTP 400 / CLI error.
* API, web_bridge, CLI --atlas-palette-mode, 4-language i18n parity (including
  the Palette-Lock non-revert notice) and build_web.py smoke.
"""

from __future__ import annotations

import io
import json
import re
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "gridlock" / "server" / "static"
WEB = ROOT / "gridlock" / "web"
sys.path.insert(0, str(ROOT))

ORIGIN = {"origin": "http://127.0.0.1:8787"}


# --- helpers -----------------------------------------------------------------

def _png_chunks(data: bytes) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    pos = 8
    while pos + 8 <= len(data):
        ln = int.from_bytes(data[pos:pos + 4], "big")
        ctype = data[pos + 4:pos + 8].decode("latin1")
        out.setdefault(ctype, data[pos + 8:pos + 8 + ln])
        pos += 12 + ln
    return out


def _img_bytes(cells: np.ndarray, k: int = 4) -> bytes:
    """cells: (rows, cols, 3) uint8 -> RGB PNG (opaque)."""
    from PIL import Image

    rgb = np.repeat(np.repeat(cells, k, axis=0), k, axis=1)
    arr = np.zeros((rgb.shape[0], rgb.shape[1], 4), dtype=np.uint8)
    arr[..., :3] = rgb
    arr[..., 3] = 255
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


def _two_color_cells(a: tuple[int, int, int], b: tuple[int, int, int],
                     rows: int = 8, cols: int = 8) -> np.ndarray:
    cells = np.full((rows, cols, 3), 255, dtype=np.uint8)
    cells[1:rows - 1, 1:cols - 1] = a
    cells[3:rows - 3, 3:cols - 3] = b
    return cells


def _client(tmp_path, pid="atlas"):
    from fastapi.testclient import TestClient
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, STATIC)
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=ORIGIN)
    c.post("/api/projects", json={"id": pid}, headers=ORIGIN)
    return c


def _setup_two_frames(c: TestClient, pid: str = "atlas"):
    """Frame 0: orange/dark. Frame f1: green/purple (disjoint palette)."""
    r = c.post(f"/api/projects/{pid}/image",
               content=_img_bytes(_two_color_cells((230, 140, 20), (20, 20, 24))),
               headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    r2 = c.post(f"/api/projects/{pid}/sheet/frames",
                files=[("files", ("b.png",
                                  _img_bytes(_two_color_cells((20, 200, 90), (120, 40, 180))),
                                  "image/png"))],
                headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r2.status_code == 200, r2.text
    return r2.json()["revision"]


def _bridge(tmp_path):
    from gridlock.web_bridge import WebBridge

    return WebBridge(str(tmp_path / "projects"))


def _j(res):
    return json.loads(res["json"]) if res.get("json") else None


def _load_dicts():
    src = (STATIC / "js" / "i18n.js").read_text(encoding="utf-8")
    m = re.search(r"var DICTS = (\{.*?\n\});", src, re.S)
    return json.loads(m.group(1))


# --- 1) shared (default) unchanged ------------------------------------------

def test_shared_default_export_unchanged(tmp_path):
    from PIL import Image

    c = _client(tmp_path)
    rev = _setup_two_frames(c)
    r = c.post("/api/projects/atlas/sheet/export?scale=1",
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200, r.text
    zf = zipfile.ZipFile(io.BytesIO(r.content))
    assert set(zf.namelist()) == {"sheet.png", "sheet.json", "palette.gpl"}
    png = zf.read("sheet.png")
    chunks = _png_chunks(png)
    assert chunks["tRNS"] == b"\x00"
    im = Image.open(io.BytesIO(png))
    assert im.mode == "P"
    js = json.loads(zf.read("sheet.json"))
    assert js["meta"]["format"] == "I8"
    # non-breaking metadata present in shared mode too; no per-frame palette list
    assert js["meta"]["atlas_palette_mode"] == "shared"
    assert js["meta"]["sheet_color_mode"] == "P"
    assert isinstance(js["meta"]["unique_colors"], int)
    assert "palettes" not in js["meta"]
    # no per-frame palettes dir in shared mode
    assert not any(n.startswith("palettes/") for n in zf.namelist())


def test_shared_explicit_matches_omitted_bytes(tmp_path):
    c = _client(tmp_path)
    rev = _setup_two_frames(c)
    a = c.post("/api/projects/atlas/sheet/export?scale=1",
               headers={**ORIGIN, "if-match": f'"{rev}"'}).content
    b = c.post("/api/projects/atlas/sheet/export?scale=1&atlas_palette_mode=shared",
               headers={**ORIGIN, "if-match": f'"{rev}"'}).content
    assert a == b


# --- 2) per_frame, <= 255 colours -------------------------------------------

def test_per_frame_indexed_keeps_each_frame_colours(tmp_path):
    from PIL import Image

    c = _client(tmp_path)
    rev = _setup_two_frames(c)
    r = c.post("/api/projects/atlas/sheet/export?scale=1&atlas_palette_mode=per_frame",
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200, r.text
    zf = zipfile.ZipFile(io.BytesIO(r.content))
    names = zf.namelist()
    assert "sheet.png" in names and "sheet.json" in names and "palette.gpl" in names
    pal_names = sorted(n for n in names if n.startswith("palettes/"))
    assert len(pal_names) == 2
    assert pal_names[0].startswith("palettes/000_") and pal_names[0].endswith(".gpl")
    assert pal_names[1].startswith("palettes/001_") and pal_names[1].endswith(".gpl")

    png = zf.read("sheet.png")
    chunks = _png_chunks(png)
    assert chunks["tRNS"] == b"\x00"           # index 0 transparent
    im = Image.open(io.BytesIO(png))
    assert im.mode == "P"
    js = json.loads(zf.read("sheet.json"))
    meta = js["meta"]
    assert meta["format"] == "I8"
    assert meta["atlas_palette_mode"] == "per_frame"
    assert meta["sheet_color_mode"] == "P"
    assert meta["palettes"] == pal_names
    assert meta["unique_colors"] <= 255

    # every frame's own palette is in the union: frame0 colours first
    union_gpl = zf.read("palette.gpl").decode("utf-8")
    assert "per_frame union palette" in union_gpl
    assert meta["unique_colors"] == len(meta["palette"])

    # zero remapping: frame pixels in the sheet keep exact Stage A RGB
    idx = np.array(im)
    rgba = np.array(im.convert("RGBA"))
    frame_rects = [fr["frame"] for fr in js["frames"]]
    seen_cols = []
    for fr in js["frames"]:
        f = fr["frame"]
        sub = rgba[f["y"]:f["y"] + f["h"], f["x"]:f["x"] + f["w"]]
        opaque = sub[sub[..., 3] == 255][:, :3]
        for col in np.unique(opaque.reshape(-1, 3), axis=0):
            seen_cols.append(tuple(int(v) for v in col))
    # every frame's own palette colours are present in the sheet (no remap)
    f0 = c.get("/api/projects/atlas/sheet/frames/0").json()["palette_hex"]
    f1 = c.get("/api/projects/atlas/sheet/frames/f1").json()["palette_hex"]
    want_cols = {tuple(int(h[k:k + 2], 16) for k in (1, 3, 5)) for h in f0 + f1}
    assert want_cols <= set(seen_cols), (want_cols, seen_cols)
    # frame 1 colours really differ from frame 0's (disjoint Stage A palettes)
    assert not ({tuple(int(h[k:k + 2], 16) for k in (1, 3, 5)) for h in f0}
                & {tuple(int(h[k:k + 2], 16) for k in (1, 3, 5)) for h in f1})
    # transparent cells in the sheet are index 0
    assert idx.shape == (im.size[1], im.size[0])
    assert (idx == 0).any()


def test_per_frame_gpl_files_hold_frame_palettes(tmp_path):
    c = _client(tmp_path)
    rev = _setup_two_frames(c)
    r = c.post("/api/projects/atlas/sheet/export?atlas_palette_mode=per_frame",
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    zf = zipfile.ZipFile(io.BytesIO(r.content))
    js = json.loads(zf.read("sheet.json"))
    p0 = zf.read(js["meta"]["palettes"][0]).decode("utf-8")
    p1 = zf.read(js["meta"]["palettes"][1]).decode("utf-8")
    assert "GIMP Palette" in p0 and "GIMP Palette" in p1

    def _rgb_lines(txt):
        out = []
        for ln in txt.splitlines():
            parts = ln.split()
            if len(parts) >= 3 and all(q.isdigit() for q in parts[:3]):
                out.append((int(parts[0]), int(parts[1]), int(parts[2])))
        return out

    r0 = _rgb_lines(p0)[1:]   # skip transparent index 0
    r1 = _rgb_lines(p1)[1:]
    assert r0 and r1 and not (set(r0) & set(r1))      # disjoint frame palettes
    # root union = frame0 colours first, then frame1 colours
    union_rgb = _rgb_lines(zf.read("palette.gpl").decode("utf-8"))[1:]
    assert union_rgb == r0 + r1


# --- 3) per_frame, > 255 unique colours -> RGBA promotion -------------------

def test_per_frame_over_255_colours_promotes_to_rgba(tmp_path):
    from gridlock.server.sheet import build_sheet_zip_bytes
    from PIL import Image

    # 3 frames x 100 distinct opaque colours each = 300 unique (>255)
    frames = []
    expected = []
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
        expected.append(pal)

    data = build_sheet_zip_bytes(frames, scale=1, atlas_palette_mode="per_frame",
                                 pid="big")
    zf = zipfile.ZipFile(io.BytesIO(data))
    js = json.loads(zf.read("sheet.json"))
    meta = js["meta"]
    assert meta["unique_colors"] == 300
    assert meta["format"] == "RGBA8888"
    assert meta["sheet_color_mode"] == "RGBA"
    assert meta["atlas_palette_mode"] == "per_frame"

    png = zf.read("sheet.png")
    chunks = _png_chunks(png)
    ihdr = chunks["IHDR"]
    color_type = ihdr[9]
    assert color_type == 6                      # truecolour + alpha
    assert "PLTE" not in chunks and "tRNS" not in chunks
    im = Image.open(io.BytesIO(png))
    assert im.mode == "RGBA"
    arr = np.array(im)

    # exact per-frame pixel colours preserved (check inside each frame rect)
    for fr, pal in zip(js["frames"], expected):
        f = fr["frame"]
        sub = arr[f["y"]:f["y"] + f["h"], f["x"]:f["x"] + f["w"]]
        # pick a few grid cells and compare exact RGB
        for j in (0, 1, 50, 99):
            gy = (j // 10) % 10 + 1
            gx = j % 10 + 1
            px = tuple(int(v) for v in sub[gy, gx])
            want = tuple(int(pal[j][k:k + 2], 16) for k in (1, 3, 5))
            assert px == want + (255,), (fr["filename"], j, px, want)
        # transparent corners stay (0,0,0,0)
        assert tuple(int(v) for v in sub[0, 0]) == (0, 0, 0, 0)


def test_per_frame_boundary_255_stays_indexed():
    from gridlock.server.sheet import build_sheet_zip_bytes

    pal = ["#%02X%02X%02X" % ((j * 3) % 256, (j * 5) % 256, (j * 7) % 256)
           for j in range(255)]
    grid = np.zeros((18, 16), dtype=np.uint8)
    for j in range(255):
        grid[(j // 16) + 1, j % 16] = j + 1
    data = build_sheet_zip_bytes([{"filename": "a.png", "idx": grid, "palette_hex": pal}],
                                 atlas_palette_mode="per_frame", pid="b255")
    zf = zipfile.ZipFile(io.BytesIO(data))
    js = json.loads(zf.read("sheet.json"))
    assert js["meta"]["unique_colors"] == 255
    assert js["meta"]["format"] == "I8"
    assert js["meta"]["sheet_color_mode"] == "P"


def test_invalid_atlas_mode_core_raises():
    from gridlock.server.sheet import build_sheet_zip_bytes

    grid = np.zeros((4, 4), dtype=np.uint8)
    with pytest.raises(ValueError) as ei:
        build_sheet_zip_bytes([{"filename": "a.png", "idx": grid,
                                "palette_hex": ["#112233"]}],
                              atlas_palette_mode="bogus")
    assert "E_BAD_ATLAS_PALETTE_MODE" in str(ei.value)


# --- 4) CJK frame filenames inside palettes/ with UTF-8 ZIP flag ------------

@pytest.mark.parametrize("name", ["기사_걷기.png", "騎士.png", "骑士.png"])
def test_per_frame_cjk_palette_names_utf8_flag(tmp_path, name):
    c = _client(tmp_path, "cjk2")
    r = c.post("/api/projects/cjk2/image",
               content=_img_bytes(_two_color_cells((230, 140, 20), (20, 20, 24))),
               headers={**ORIGIN, "content-type": "image/png"})
    rev = r.json()["revision"]
    r2 = c.post("/api/projects/cjk2/sheet/frames",
                files=[("files", (name,
                                  _img_bytes(_two_color_cells((20, 200, 90), (120, 40, 180))),
                                  "image/png"))],
                headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r2.status_code == 200, r2.text
    rev = r2.json()["revision"]
    e = c.post("/api/projects/cjk2/sheet/export?atlas_palette_mode=per_frame",
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert e.status_code == 200, e.text
    zf = zipfile.ZipFile(io.BytesIO(e.content))
    js = json.loads(zf.read("sheet.json"))
    pal_name = js["meta"]["palettes"][1]
    assert pal_name.endswith(".gpl") and name.rsplit(".", 1)[0] in pal_name
    info = zf.getinfo(pal_name)
    assert info.flag_bits & 0x800
    assert zf.read(pal_name).startswith(b"GIMP Palette")


# --- 5) invalid mode -> HTTP 400 / bridge 400 / CLI error -------------------

def test_api_invalid_atlas_mode_400(tmp_path):
    c = _client(tmp_path)
    rev = _setup_two_frames(c)
    r = c.post("/api/projects/atlas/sheet/export?atlas_palette_mode=bogus",
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 400
    assert r.json()["error_code"] == "E_BAD_ATLAS_PALETTE_MODE"


def test_bridge_per_frame_and_invalid_mode(tmp_path):
    b = _bridge(tmp_path)
    b.handle("POST", "/api/projects", body=json.dumps({"id": "wb"}).encode())
    r = b.handle("POST", "/api/projects/wb/image",
                 headers={"content-type": "image/png"},
                 body=_img_bytes(_two_color_cells((230, 140, 20), (20, 20, 24))))
    rev = _j(r)["revision"]
    a = b.handle("POST", "/api/projects/wb/sheet/frames",
                 headers={"if-match": f'"{rev}"'},
                 form=[{"name": "files", "filename": "b.png",
                        "content_type": "image/png",
                        "bytes": _img_bytes(_two_color_cells((20, 200, 90), (120, 40, 180)))}])
    rev = _j(a)["revision"]
    ok = b.handle("POST", "/api/projects/wb/sheet/export?atlas_palette_mode=per_frame",
                  headers={"if-match": f'"{rev}"'})
    assert ok["status"] == 200, ok["json"]
    zf = zipfile.ZipFile(io.BytesIO(ok["body"]))
    js = json.loads(zf.read("sheet.json"))
    assert js["meta"]["atlas_palette_mode"] == "per_frame"
    assert js["meta"]["format"] == "I8"
    assert any(n.startswith("palettes/") for n in zf.namelist())
    bad = b.handle("POST", "/api/projects/wb/sheet/export?atlas_palette_mode=nope",
                   headers={"if-match": f'"{rev}"'})
    assert bad["status"] == 400
    assert _j(bad)["error_code"] == "E_BAD_ATLAS_PALETTE_MODE"
    # shared default through the bridge still works
    sh = b.handle("POST", "/api/projects/wb/sheet/export",
                  headers={"if-match": f'"{rev}"'})
    assert sh["status"] == 200
    assert set(zipfile.ZipFile(io.BytesIO(sh["body"])).namelist()) == {
        "sheet.png", "sheet.json", "palette.gpl"}


def test_cli_sheet_atlas_palette_mode(tmp_path):
    from gridlock.cli import main as cli_main

    src = tmp_path / "src"
    src.mkdir()
    (src / "a.png").write_bytes(_img_bytes(_two_color_cells((230, 140, 20), (20, 20, 24))))
    (src / "b.png").write_bytes(_img_bytes(_two_color_cells((20, 200, 90), (120, 40, 180))))

    out_sh = tmp_path / "sh.zip"
    rc = cli_main(["sheet", str(src), "-o", str(out_sh)])
    assert rc == 0
    zf = zipfile.ZipFile(out_sh)
    assert set(zf.namelist()) == {"sheet.png", "sheet.json", "palette.gpl"}
    m = json.loads(zf.read("sheet.json"))["meta"]
    assert m["format"] == "I8" and m["atlas_palette_mode"] == "shared"

    out_pf = tmp_path / "pf.zip"
    rc = cli_main(["sheet", str(src), "-o", str(out_pf), "--atlas-palette-mode", "per_frame"])
    assert rc == 0
    zf2 = zipfile.ZipFile(out_pf)
    js = json.loads(zf2.read("sheet.json"))
    assert js["meta"]["atlas_palette_mode"] == "per_frame"
    assert len([n for n in zf2.namelist() if n.startswith("palettes/")]) == 2

    # invalid choice -> argparse error, EXIT_INPUT
    rc_bad = cli_main(["sheet", str(src), "-o", str(tmp_path / "x.zip"),
                       "--atlas-palette-mode", "bogus"])
    assert rc_bad == 2


# --- 6) palette lock honesty: flag on sheet summary -------------------------

def test_palette_lock_applied_flag_on_sheet_summary(tmp_path):
    b = _bridge(tmp_path)
    b.handle("POST", "/api/projects", body=json.dumps({"id": "lk"}).encode())
    r = b.handle("POST", "/api/projects/lk/image",
                 headers={"content-type": "image/png"},
                 body=_img_bytes(_two_color_cells((230, 140, 20), (20, 20, 24))))
    j = _j(r)
    rev = j["revision"]
    a = b.handle("POST", "/api/projects/lk/sheet/frames",
                 headers={"if-match": f'"{rev}"'},
                 form=[{"name": "files", "filename": "b.png",
                        "content_type": "image/png",
                        "bytes": _img_bytes(_two_color_cells((20, 200, 90), (120, 40, 180)))}])
    rev = _j(a)["revision"]
    before = _j(b.handle("GET", "/api/projects/lk/sheet"))
    assert before["palette_lock_applied"] is False
    lk = b.handle("POST", "/api/projects/lk/sheet/apply-lock",
                  headers={"if-match": f'"{rev}"'},
                  body=json.dumps({"palette_hex": j["palette_hex"]}).encode())
    assert lk["status"] == 200, lk["json"]
    job = _j(b.handle("GET", "/api/projects/lk/jobs/" + _j(lk)["job_id"]))
    assert job["status"] == "done", job
    after = _j(b.handle("GET", "/api/projects/lk/sheet"))
    assert after["palette_lock_applied"] is True


# --- 7) i18n 4-language parity + static UI hooks ----------------------------

def test_i18n_atlas_keys_parity_all_languages():
    d = _load_dicts()
    assert set(d.keys()) == {"en", "ko", "ja", "zh"}
    keys = set(d["en"].keys())
    for lang, table in d.items():
        assert set(table.keys()) == keys, lang
    ph = re.compile(r"\{(\w+)\}")
    new = ("atlas.title", "atlas.label", "atlas.shared", "atlas.perFrame",
           "atlas.hint", "atlas.lockNotice", "err.E_BAD_ATLAS_PALETTE_MODE")
    for lang, table in d.items():
        for k in new:
            assert isinstance(table[k], str) and table[k].strip(), (lang, k)
            assert set(ph.findall(table[k])) == set(ph.findall(d["en"][k])), (lang, k)
    # the lock notice exists in every language and says it cannot auto-revert
    assert "cannot automatically revert" in d["en"]["atlas.lockNotice"]
    assert "자동 복원되지 않" in d["ko"]["atlas.lockNotice"]
    assert "自動で戻りません" in d["ja"]["atlas.lockNotice"]
    assert "无法自动恢复" in d["zh"]["atlas.lockNotice"]


def test_static_ui_has_atlas_selector_and_hint():
    for html_path in (STATIC / "index.html", WEB / "index.html"):
        html = html_path.read_text(encoding="utf-8")
        assert 'id="atlas-palette-mode"' in html
        assert 'value="shared"' in html and 'value="per_frame"' in html
        assert 'id="atlas-hint"' in html
        assert 'data-i18n="atlas.shared"' in html
        assert 'data-i18n="atlas.perFrame"' in html
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    for needle in ("renderAtlasHint", "atlas.lockNotice", "atlas_palette_mode=",
                   "palette_lock_applied", "atlasPaletteMode", "atlas-palette-mode"):
        assert needle in js, needle
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    assert ".atlas-hint" in css


# --- 8) build_web.py smoke ---------------------------------------------------

def test_build_web_smoke_with_atlas_ui(tmp_path):
    out = tmp_path / "dist-web"
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_web.py"),
                        "--out", str(out)], capture_output=True, text=True, cwd=str(ROOT))
    assert p.returncode == 0, p.stderr
    info = json.loads(p.stdout)
    assert info["files"] > 10 and info["zip_bytes"] > 1000
    html = (out / "index.html").read_text(encoding="utf-8")
    assert 'id="atlas-palette-mode"' in html
    with zipfile.ZipFile(out / "gridlock.zip") as z:
        names = z.namelist()
    assert "gridlock/server/sheet.py" in names
    import shutil
    if shutil.which("node"):
        for js in list((out / "js").glob("*.js")) + [out / "gridlock_worker.js"]:
            r = subprocess.run(["node", "--check", str(js)], capture_output=True, text=True)
            assert r.returncode == 0, (js.name, r.stderr[:300])
