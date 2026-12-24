"""v0.5.7 tests: Korean/CJK filename handling (cp949 · RFC 5987), the background
removal toggle, the one-click magic-wand background eraser, and the enclosed
background-hole (``enclosed_bg_holes``) A0 suggestion.

* Content-Disposition is RFC 5987 (ASCII ``filename`` fallback + UTF-8
  ``filename*``) on every download; exports carry the source name; ZIP members
  are UTF-8 flagged; CLI/report stdout survives a cp949 console.
* ``bg_remove="off"`` keeps every cell opaque, is stored per frame and changes
  the cache key (so toggling it re-runs A0).
* ``POST /frames/{fid}/a0-wand`` erases the 4-connected region around the
  clicked source pixel (ΔE <= 0.08), one Undo restores it, out-of-range
  coordinates are 400.
* ``enclosed_bg_holes`` is detected on a flat solid background, never applied
  automatically, and supports apply / ignore / undo round-trips.
* i18n: the new keys exist in all four languages with matching placeholders.
"""

from __future__ import annotations

import base64
import io
import json
import re
import sys
import zipfile
from pathlib import Path
from urllib.parse import unquote

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = {"origin": "http://127.0.0.1:8787"}
STATIC = ROOT / "gridlock" / "server" / "static"


def _client(tmp_path, pid="v57"):
    from fastapi.testclient import TestClient
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, STATIC)
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=ORIGIN)
    c.post("/api/projects", json={"id": pid}, headers=ORIGIN)
    return c, app


def _palette_img(seed=0):
    """A small clean pixel-art image: 16x16 cells of pitch 4 -> 64x64 px."""
    rng = np.random.default_rng(seed)
    cells = np.full((16, 16, 3), 255, dtype=np.uint8)
    cells[2:14, 2:14] = (20, 20, 24)
    cells[4:8, 4:8] = (230, 140, 20)
    cells[9:13, 9:13] = (40, 90, 200)
    rgb = np.repeat(np.repeat(cells, 4, axis=0), 4, axis=1)
    arr = np.zeros((64, 64, 4), dtype=np.uint8)
    arr[..., :3] = rgb
    arr[..., 3] = 255
    return arr


def _donut_img():
    """A solid-background frame with a white hole enclosed by a dark ring.

    The white centre (3x3 cells, 12x12 px out of ~2200 fg px) is the
    ``enclosed_bg_holes`` candidate.
    """
    cells = np.full((16, 16, 3), 255, dtype=np.uint8)
    cells[2:14, 2:14] = (20, 20, 24)
    cells[7:10, 7:10] = 255
    rgb = np.repeat(np.repeat(cells, 4, axis=0), 4, axis=1)
    arr = np.zeros((64, 64, 4), dtype=np.uint8)
    arr[..., :3] = rgb
    arr[..., 3] = 255
    return arr


def _png_bytes(arr):
    from PIL import Image

    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


def _upload(c, pid, arr, filename=None):
    if filename is None:
        return c.post(f"/api/projects/{pid}/image", content=_png_bytes(arr),
                      headers={**ORIGIN, "content-type": "image/png"})
    return c.post(f"/api/projects/{pid}/image",
                  files={"file": (filename, _png_bytes(arr), "image/png")}, headers=ORIGIN)


def _idx_of(j):
    return np.frombuffer(base64.b64decode(j["idx_b64"]), dtype=np.uint8).reshape(
        j["size"][1], j["size"][0])


def _cd_name(header):
    m = re.search(r"filename\*\s*=\s*UTF-8''([^;]+)", header)
    assert m, header
    return unquote(m.group(1).strip())


# ---------------------------------------------------------------------------
# 1) Korean / Japanese / Chinese filenames — RFC 5987, ZIP UTF-8, cp949 stdout
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["기사_걷기.png", "騎士.png", "骑士.png"])
def test_cjk_filename_upload_export_roundtrip(tmp_path, name):
    c, _ = _client(tmp_path, "cjk")
    r = _upload(c, "cjk", _palette_img(), filename=name)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["image"]["filename"] == name
    rev = j["revision"]
    h = {**ORIGIN, "if-match": f'"{rev}"'}

    # PNG / GPL / ZIP download name follows the source name (RFC 5987)
    stem = Path(name).stem
    for fmt, ext in (("png", ".png"), ("gpl", ".gpl"), ("zip", ".zip")):
        e = c.post(f"/api/projects/cjk/export?format={fmt}", headers=h)
        assert e.status_code == 200, (fmt, e.text[:200])
        cd = e.headers["content-disposition"]
        assert cd.startswith('attachment; filename="'), cd
        assert "; filename*=UTF-8''" in cd
        assert _cd_name(cd) == stem + ext, cd
        # the header is latin-1 safe (what Starlette sends on the wire)
        cd.encode("latin-1")

    # ZIP members carry the CJK base name and the UTF-8 EFS flag (0x800)
    z = c.post("/api/projects/cjk/export?format=zip", headers=h)
    zf = zipfile.ZipFile(io.BytesIO(z.content))
    assert zf.namelist() == [stem + ".png", stem + ".gpl", stem + ".json"]
    for info in zf.infolist():
        assert info.flag_bits & 0x800, info.filename

    # JSON inside the archive is UTF-8 and readable without mojibake
    js = json.loads(zf.read(stem + ".json").decode("utf-8"))
    assert js["meta"]["app"] == "GridLock"

    # Sheet ZIP: header is RFC 5987 too, members present
    s = c.post("/api/projects/cjk/sheet/export?scale=1", headers=h)
    assert s.status_code == 200, s.text[:200]
    cd = s.headers["content-disposition"]
    assert "; filename*=UTF-8''" in cd
    assert _cd_name(cd) == "cjk-sheet.zip"
    szf = zipfile.ZipFile(io.BytesIO(s.content))
    assert set(szf.namelist()) == {"sheet.png", "sheet.json", "palette.gpl"}

    # the added frame keeps its CJK name in the sheet list
    f = c.post("/api/projects/cjk/sheet/frames",
               files=[("files", ("騎士_후속.png", _png_bytes(_palette_img(3)), "image/png"))],
               headers=h)
    assert f.status_code == 200, f.text[:300]
    names = [x["filename"] for x in f.json()["frames"]]
    assert "騎士_후속.png" in names


def test_content_disposition_helper_and_ascii_fallback():
    from gridlock.filename_safety import ascii_fallback, content_disposition

    cd = content_disposition("기사_걷기.png")
    assert cd == ('attachment; filename="_____.png"; '
                  "filename*=UTF-8''%EA%B8%B0%EC%82%AC_%EA%B1%B7%EA%B8%B0.png")
    cd.encode("latin-1")
    # plain ASCII name keeps its exact name in both places
    assert content_disposition("hero.png") == \
        "attachment; filename=\"hero.png\"; filename*=UTF-8''hero.png"
    # quotes/backslashes never leak into the header
    fb = ascii_fallback('a"b\\c.png')
    assert '"' not in fb and "\\" not in fb
    cdq = content_disposition('a"b.png')
    assert cdq.count('"') == 2


def test_cp949_stdout_guard_does_not_crash():
    from gridlock.filename_safety import ensure_utf8_stdio

    class _S:
        def __init__(self):
            self.kw = None

        def reconfigure(self, **kw):
            self.kw = kw

    s = _S()
    ensure_utf8_stdio(s)
    assert s.kw == {"encoding": "utf-8", "errors": "replace"}

    # a cp949 console cannot encode Korean unless reconfigured; the guard must
    # turn that into a normal run (subprocess with PYTHONIOENCODING=cp949)
    import subprocess

    code = ("import sys; sys.path.insert(0, '.');"
            "from gridlock.filename_safety import ensure_utf8_stdio;"
            "ensure_utf8_stdio(); print('기사_걷기 경로')")
    p = subprocess.run([sys.executable, "-c", code], capture_output=True,
                       env={"PYTHONIOENCODING": "cp949", "PATH": "/usr/bin:/bin"},
                       cwd=str(ROOT), text=True)
    assert p.returncode == 0, p.stderr
    assert "기사_걷기" in p.stdout


# ---------------------------------------------------------------------------
# 2) background removal toggle (bg_remove: auto | off)
# ---------------------------------------------------------------------------

def test_bg_remove_off_keeps_image_opaque_and_cache_key_changes(tmp_path):
    from gridlock.server import cache as cache_mod

    c, app_obj = _client(tmp_path, "bg")
    r = _upload(c, "bg", _palette_img())
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["params"]["bg_remove"] == "auto"
    assert j["idx0_ratio"] > 0  # the white border was removed as background

    # default: transparent border exists
    auto_idx = _idx_of(j)
    assert (auto_idx == 0).any()

    p = c.post("/api/projects/bg/stage-a/preview", json={"bg_remove": "off"}, headers=ORIGIN)
    assert p.status_code == 200, p.text
    off = p.json()
    assert off["params"]["bg_remove"] == "off"
    assert off["bg_mode"] == "off"
    assert off["idx0_ratio"] == 0.0
    assert not (_idx_of(off) == 0).any()

    # toggling back returns the original result exactly
    p2 = c.post("/api/projects/bg/stage-a/preview", json={"bg_remove": "auto"}, headers=ORIGIN)
    assert p2.status_code == 200
    assert np.array_equal(_idx_of(p2.json()), auto_idx)
    assert p2.json()["params"]["bg_remove"] == "auto"

    # the toggle is part of the frame cache key
    store = app_obj.state.store
    k_auto = cache_mod.frame_key(store, "bg", "0", bg_remove="auto")
    k_off = cache_mod.frame_key(store, "bg", "0", bg_remove="off")
    assert k_auto["bg_remove"] == "auto" and k_off["bg_remove"] == "off"
    assert k_auto != k_off
    # old cache entries without bg_remove still match "auto" but not "off"
    assert cache_mod.key_matches({"source_hash": k_auto["source_hash"],
                                  "mask_version": k_auto["mask_version"]}, k_auto)
    assert not cache_mod.key_matches({"source_hash": k_off["source_hash"],
                                      "mask_version": k_off["mask_version"]}, k_off)

    # the state remembers the toggle across a reload of the state summary
    st = c.get("/api/projects/bg/stage-a").json()
    assert st["params"]["bg_remove"] == "auto"


def test_bg_remove_is_isolated_per_frame(tmp_path):
    c, _ = _client(tmp_path, "bgi")
    r = _upload(c, "bgi", _palette_img())
    rev = r.json()["revision"]
    f = c.post("/api/projects/bgi/sheet/frames",
               files=[("files", ("f1.png", _png_bytes(_palette_img(3)), "image/png"))],
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert f.status_code == 200, f.text[:300]
    fid = f.json()["added"][0]["fid"]
    rev = f.json()["revision"]

    # turn bg removal OFF on frame f1 only
    p = c.post("/api/projects/bgi/stage-a/preview",
               json={"frame_id": fid, "bg_remove": "off"},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert p.status_code == 200, p.text
    assert p.json()["params"]["bg_remove"] == "off"
    assert p.json()["idx0_ratio"] == 0.0

    # frame 0 stays on auto (transparent border)
    j0 = c.get("/api/projects/bgi/sheet/frames/0").json()
    assert j0["params"].get("bg_remove") == "auto"
    assert j0["idx0_ratio"] > 0
    jf = c.get(f"/api/projects/bgi/sheet/frames/{fid}").json()
    assert jf["params"]["bg_remove"] == "off"


# ---------------------------------------------------------------------------
# 3) one-click background eraser (magic wand)
# ---------------------------------------------------------------------------

def test_magic_wand_erases_region_and_undo_restores(tmp_path):
    c, _ = _client(tmp_path, "wand")
    r = _upload(c, "wand", _palette_img())
    assert r.status_code == 200, r.text
    j = r.json()
    before = _idx_of(j)
    rev = j["revision"]

    # click the dark inner block (source coords: cell (5,5) centre = (22, 22))
    # image is 64x64 px, 16 cells of 4 px
    w = c.post("/api/projects/wand/frames/0/a0-wand",
               json={"x": 22, "y": 22}, headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert w.status_code == 200, w.text
    wj = w.json()
    assert wj["hitl_undo"] == 1
    assert "magic_wand" in wj.get("hitl_applied", [])
    after = _idx_of(wj)
    # the erased region became transparent (index 0) → more transparent cells
    assert (after == 0).mean() > (before == 0).mean()

    # one Undo restores the exact previous grid
    u = c.post("/api/projects/wand/frames/0/a0-suggestions/undo", json={}, headers=ORIGIN)
    assert u.status_code == 200, u.text
    assert u.json()["hitl_undo"] == 0
    assert np.array_equal(_idx_of(u.json()), before)


def test_magic_wand_out_of_range_and_bad_coords_are_400(tmp_path):
    c, _ = _client(tmp_path, "wand2")
    r = _upload(c, "wand2", _palette_img())
    assert r.status_code == 200
    for body in ({"x": 999, "y": 1}, {"x": -1, "y": 0}, {"x": 0, "y": 999},
                 {"x": "a", "y": 0}, {}):
        w = c.post("/api/projects/wand2/frames/0/a0-wand", json=body, headers=ORIGIN)
        assert w.status_code == 400, (body, w.status_code, w.text[:200])


def test_magic_wand_is_isolated_per_frame(tmp_path):
    c, _ = _client(tmp_path, "wand3")
    r = _upload(c, "wand3", _palette_img())
    rev = r.json()["revision"]
    f = c.post("/api/projects/wand3/sheet/frames",
               files=[("files", ("f1.png", _png_bytes(_palette_img(3)), "image/png"))],
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    fid = f.json()["added"][0]["fid"]
    rev = f.json()["revision"]
    w = c.post(f"/api/projects/wand3/frames/{fid}/a0-wand",
               json={"x": 30, "y": 30}, headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert w.status_code == 200, w.text
    assert w.json()["hitl_undo"] == 1
    j0 = c.get("/api/projects/wand3/sheet/frames/0").json()
    assert j0.get("hitl_undo") == 0


# ---------------------------------------------------------------------------
# 4) enclosed_bg_holes detector (4th A0 suggestion)
# ---------------------------------------------------------------------------

def test_enclosed_bg_holes_detected_and_not_auto_applied():
    from gridlock.preprocess import detect_a0_suggestions, step_a0

    arr = _donut_img()
    a0 = step_a0(arr)
    assert a0.bg_mode == "solid"
    su = detect_a0_suggestions(arr, a0)
    holes = [s for s in su if s["kind"] == "enclosed_bg_holes"]
    assert holes, [s["kind"] for s in su]
    h = holes[0]
    assert h["pixels"] > 0 and h["mask"].shape == a0.fg.shape
    # the hole is inside the ring: the mask sits in the middle, not on the border
    ys, xs = np.nonzero(h["mask"])
    assert ys.min() > 0 and xs.min() > 0 and ys.max() < arr.shape[0] - 1

    # detection never changes the foreground mask itself
    assert np.array_equal(a0.fg, step_a0(arr).fg)

    # tiny dot (eye highlight) is NOT suggested, and a clean image has none
    from tests.test_v055 import _character_rgba

    clean = _character_rgba("character_16_020")
    a0c = step_a0(clean)
    assert all(s["kind"] != "enclosed_bg_holes" for s in detect_a0_suggestions(clean, a0c))


def test_enclosed_bg_holes_apply_ignore_undo_roundtrip(tmp_path):
    c, _ = _client(tmp_path, "hole")
    r = _upload(c, "hole", _donut_img())
    assert r.status_code == 200, r.text
    j = r.json()
    kinds = [s["kind"] for s in j.get("a0_suggestions", [])]
    assert "enclosed_bg_holes" in kinds
    assert j.get("hitl_undo") == 0
    assert all("mask" not in s for s in j["a0_suggestions"])
    before = _idx_of(j)
    rev = j["revision"]

    # apply → one undo depth, hole removed (more transparent cells)
    a = c.post("/api/projects/hole/frames/0/a0-suggestions/apply",
               json={"kind": "enclosed_bg_holes"}, headers=ORIGIN)
    assert a.status_code == 200, a.text
    aj = a.json()
    assert aj["hitl_undo"] == 1
    assert "enclosed_bg_holes" in aj.get("hitl_applied", [])
    assert all(s["kind"] != "enclosed_bg_holes" for s in aj.get("a0_suggestions", []))
    assert (aj["idx0_ratio"]) > (before == 0).mean() - 1e-9
    assert aj["idx0_ratio"] > round(float((before == 0).mean()), 4)

    # undo restores the exact grid and the suggestion comes back
    u = c.post("/api/projects/hole/frames/0/a0-suggestions/undo", json={}, headers=ORIGIN)
    assert u.status_code == 200, u.text
    uj = u.json()
    assert uj["hitl_undo"] == 0
    assert np.array_equal(_idx_of(uj), before)
    assert "enclosed_bg_holes" in [s["kind"] for s in uj.get("a0_suggestions", [])]

    # ignore is remembered across previews
    i = c.post("/api/projects/hole/frames/0/a0-suggestions/ignore",
               json={"kind": "enclosed_bg_holes"}, headers=ORIGIN)
    assert i.status_code == 200 and "enclosed_bg_holes" in i.json()["ignored"]
    p = c.post("/api/projects/hole/stage-a/preview", json={"frame_id": "0"}, headers=ORIGIN)
    assert "enclosed_bg_holes" not in [s["kind"] for s in p.json().get("a0_suggestions", [])]


# ---------------------------------------------------------------------------
# 5) i18n parity (4 languages) + UI hooks
# ---------------------------------------------------------------------------

def _load_dicts():
    src = (STATIC / "js" / "i18n.js").read_text(encoding="utf-8")
    start = src.index("var DICTS = ") + len("var DICTS = ")
    end = src.index(";\n  function detectLang")
    return json.loads(src[start:end])


NEW_KEYS = ("tools.bgRemoveOn", "tools.bgRemoveOff", "tools.wand",
            "hitl.enclosedBgHoles", "toast.bgRemoveOn", "toast.bgRemoveOff",
            "toast.wandOn", "toast.wandOff", "toast.wandDone", "toast.wandFail")


def test_i18n_v057_keys_parity_and_placeholders():
    d = _load_dicts()
    keys = set(d["en"].keys())
    ph = re.compile(r"\{(\w+)\}")
    for lang, table in d.items():
        assert set(table.keys()) == keys, lang
        for k in NEW_KEYS:
            assert isinstance(table[k], str) and table[k].strip(), (lang, k)
            assert set(ph.findall(table[k])) == set(ph.findall(d["en"][k])), (lang, k)
    assert set(ph.findall(d["en"]["toast.wandFail"])) == {"msg"}
    assert "지우개" in d["ko"]["tools.wand"]
    assert "구멍" in d["ko"]["hitl.enclosedBgHoles"]


def test_static_ui_v057_hooks():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    for needle in ('id="bg-remove-toggle"', 'id="wand-toggle"'):
        assert needle in html, needle
    for needle in ("toggleBgRemove", "toggleWand", "wandAt", "a0-wand",
                   "renderBgRemoveToggle", "downloadName", "bg_remove"):
        assert needle in js, needle
    assert "enclosed_bg_holes" in js
    # no Korean literal in app.js outside comments
    for ln in js.splitlines():
        st = ln.strip()
        if st.startswith("//") or st.startswith("*"):
            continue
        assert not re.search(r"[\uac00-\ud7a3]", ln), ln[:120]
