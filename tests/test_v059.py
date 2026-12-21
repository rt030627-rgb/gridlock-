"""v0.5.9 tests: locale-aware MotW startup dialog + zero-server Pyodide web demo.

* Part 1 — Windows Mark-of-the-Web startup popup is English by default and
  Korean only when the OS UI locale starts with ``ko``.
* Part 2 — ``gridlock.web_bridge.WebBridge`` runs the Studio API in memory
  (no HTTP server, no FastAPI): upload → snap / pixelize → HITL / wand →
  PNG / .gpl / ZIP / Sheet ZIP, palette-lock sync, frames, masks, 4px click.
* Part 3 — ``scripts/build_web.py`` produces a self-contained ``dist-web/``
  with valid JS syntax and all assets.
* Part 4 — web-mode i18n keys exist in all 4 languages with placeholder parity.
"""

from __future__ import annotations

import io
import json
import re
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


# --- fixtures ----------------------------------------------------------------

def _img(cols=16, rows=16, k=4, seed=0):
    cells = np.full((rows, cols, 3), 255, dtype=np.uint8)
    cells[2:rows - 2, 2:cols - 2] = (20, 20, 24)
    cells[4:8, 4:8] = (230, 140, 20)
    cells[9:13, 9:13] = (40, 90, 200)
    rgb = np.repeat(np.repeat(cells, k, axis=0), k, axis=1)
    arr = np.zeros((rows * k, cols * k, 4), dtype=np.uint8)
    arr[..., :3] = rgb
    arr[..., 3] = 255
    buf = io.BytesIO()
    from PIL import Image

    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


def _bridge(tmp_path):
    from gridlock.web_bridge import WebBridge

    return WebBridge(str(tmp_path / "projects"))


def _j(res):
    return json.loads(res["json"]) if res.get("json") else None


# --- Part 1: MotW popup localization ------------------------------------------

def test_motw_locale_selection_en_default_and_ko_only():
    sys.path.insert(0, str(ROOT / "packaging"))
    import entrypoint as ep

    folder, log = r"C:\Apps\GridLock", r"C:\Users\me\.gridlock\logs\app.log"
    en = ep._motw_message(folder, log, "en_US")
    assert "Python.Runtime.dll" in en and "Unblock-File" in en
    assert "차단" not in en
    assert "Right-click" in en and "Properties" in en
    for loc in ("en_US", "en-GB", "ja_JP", "zh_CN", "de_DE", "", None):
        msg = ep._motw_message(folder, log, loc if loc is not None else "en_US")
        assert "Python.Runtime.dll" in msg and "Unblock-File" in msg, loc
        assert "차단 해제" not in msg, loc
    ko = ep._motw_message(folder, log, "ko_KR")
    assert "Python.Runtime.dll" in ko and "Unblock-File" in ko and "차단 해제" in ko
    assert "Right-click" not in ko
    assert ep._is_korean_locale("ko_KR") and ep._is_korean_locale("ko-KR") and ep._is_korean_locale("KO")
    assert not ep._is_korean_locale("en_US") and not ep._is_korean_locale("ja_JP")
    assert not ep._is_korean_locale("") and not ep._is_korean_locale(None)
    # folder and log path are in both texts
    assert folder in en and log in en and folder in ko and log in ko


def test_motw_ui_locale_detection_defaults_to_en(monkeypatch):
    sys.path.insert(0, str(ROOT / "packaging"))
    import entrypoint as ep

    # _ui_locale never raises and returns a string
    loc = ep._ui_locale()
    assert isinstance(loc, str) and loc
    # non-Korean → English message without passing a locale
    monkeypatch.setattr(ep, "_ui_locale", lambda: "en-US")
    assert "Right-click" in ep._motw_message("C:/x", "C:/log")
    monkeypatch.setattr(ep, "_ui_locale", lambda: "ko-KR")
    assert "차단 해제" in ep._motw_message("C:/x", "C:/log")
    monkeypatch.setattr(ep, "_ui_locale", lambda: None)
    assert "Right-click" in ep._motw_message("C:/x", "C:/log")


# --- Part 2: WebBridge in-memory E2E -----------------------------------------

def test_bridge_upload_snap_export_png_gpl_zip(tmp_path):
    b = _bridge(tmp_path)
    r = b.handle("POST", "/api/projects", body=json.dumps({"id": "w1"}).encode())
    assert r["status"] == 200
    r = b.handle("POST", "/api/projects/w1/image?mode=snap",
                 headers={"content-type": "image/png"}, body=_img())
    assert r["status"] == 200, r["json"]
    j = _j(r)
    assert j["size"] == [16, 16]
    rev = j["revision"]
    assert "idx_b64" in j and "png_b64" in j
    for fmt, magic in (("png", b"\x89PNG"), ("gpl", b"GIMP"), ("zip", b"PK")):
        e = b.handle("POST", f"/api/projects/w1/export?format={fmt}",
                     headers={"if-match": f'"{rev}"'})
        assert e["status"] == 200, fmt
        assert e["body"].startswith(magic), fmt
        assert "content-disposition" in e["headers"]
    # If-Match conflict → 409
    c = b.handle("POST", "/api/projects/w1/export?format=png", headers={"if-match": '"999"'})
    assert c["status"] == 409


def test_bridge_pixelize_and_auto_highres(tmp_path):
    b = _bridge(tmp_path)
    b.handle("POST", "/api/projects", body=json.dumps({"id": "w2"}).encode())
    r = b.handle("POST", "/api/projects/w2/image?mode=pixelize&target_size=32",
                 headers={"content-type": "image/png"}, body=_img())
    assert r["status"] == 200
    assert _j(r)["size"] == [32, 32]
    # >1024 snap auto-switches to pixelize
    big = _img(cols=16, rows=16, k=80)   # 1280x1280
    r2 = b.handle("POST", "/api/projects/w2/image?mode=snap&target_size=64",
                  headers={"content-type": "image/png"}, body=big)
    assert r2["status"] == 200
    j2 = _j(r2)
    assert j2.get("auto_pixelized") and j2["auto_pixelized"]["w"] == 1280


def test_bridge_hitl_wand_undo_and_palette(tmp_path):
    b = _bridge(tmp_path)
    b.handle("POST", "/api/projects", body=json.dumps({"id": "w3"}).encode())
    j = _j(b.handle("POST", "/api/projects/w3/image?mode=snap",
                    headers={"content-type": "image/png"}, body=_img()))
    rev = j["revision"]
    # palette edit
    p = b.handle("PATCH", "/api/projects/w3/palette",
                 headers={"if-match": f'"{rev}"', "content-type": "application/json"},
                 body=json.dumps({"palette_hex": j["palette_hex"], "frame_id": "0"}).encode())
    assert p["status"] == 200
    rev = _j(p)["revision"]
    # wand on a corner (background)
    w = b.handle("POST", "/api/projects/w3/frames/0/a0-wand",
                 body=json.dumps({"x": 1, "y": 1}).encode())
    assert w["status"] == 200, w["json"]
    wj = _j(w)
    assert wj.get("hitl_undo", 0) >= 1
    # undo wand
    u = b.handle("POST", "/api/projects/w3/frames/0/a0-suggestions/undo", body=b"{}")
    assert u["status"] == 200
    # mask
    m = b.handle("PUT", "/api/projects/w3/frames/0/mask",
                 headers={"if-match": f'"{rev}"'},
                 body=json.dumps({"mask": [0] * (16 * 16), "w": 16, "h": 16}).encode())
    assert m["status"] == 200


def test_bridge_sheet_frames_lock_and_export(tmp_path):
    b = _bridge(tmp_path)
    b.handle("POST", "/api/projects", body=json.dumps({"id": "w4"}).encode())
    j = _j(b.handle("POST", "/api/projects/w4/image?mode=snap",
                    headers={"content-type": "image/png"}, body=_img()))
    rev = j["revision"]
    add = b.handle("POST", "/api/projects/w4/sheet/frames?mode=pixelize&target_size=32",
                   headers={"if-match": f'"{rev}"'},
                   form=[{"name": "files", "filename": "f2.png",
                          "content_type": "image/png", "bytes": _img()}])
    assert add["status"] == 200, add["json"]
    aj = _j(add)
    rev = aj["revision"]
    assert len(aj["frames"]) == 2
    sheet = b.handle("GET", "/api/projects/w4/sheet")
    assert len(_j(sheet)["frames"]) == 2
    # palette lock (synchronous in the bridge)
    lk = b.handle("POST", "/api/projects/w4/sheet/apply-lock",
                  headers={"if-match": f'"{rev}"'},
                  body=json.dumps({"palette_hex": j["palette_hex"]}).encode())
    assert lk["status"] == 200, lk["json"]
    job = _j(b.handle("GET", "/api/projects/w4/jobs/" + _j(lk)["job_id"]))
    assert job["status"] == "done", job
    rev = b.handle("GET", "/api/projects/w4")["json"]
    rev = json.loads(rev)["revision"]
    se = b.handle("POST", "/api/projects/w4/sheet/export", headers={"if-match": f'"{rev}"'})
    assert se["status"] == 200 and se["body"].startswith(b"PK")
    # delete a frame + order
    df = b.handle("DELETE", "/api/projects/w4/sheet/frames/f1", headers={"if-match": f'"{rev}"'})
    assert df["status"] == 200


def test_bridge_source_frame_source_and_404s(tmp_path):
    b = _bridge(tmp_path)
    b.handle("POST", "/api/projects", body=json.dumps({"id": "w5"}).encode())
    b.handle("POST", "/api/projects/w5/image", headers={"content-type": "image/png"}, body=_img())
    s = b.handle("GET", "/api/projects/w5/source")
    assert s["status"] == 200 and s["body"].startswith(b"\x89PNG")
    assert s["headers"]["content-type"] == "image/png"
    assert b.handle("GET", "/api/projects/nope/source")["status"] == 404
    assert b.handle("GET", "/api/projects/w5/nope")["status"] == 404


def test_bridge_pyodide_entry_handle_roundtrip(tmp_path):
    """The worker calls wb.handle(req_json, raw) → (json_str, bytes)."""
    import gridlock.web_bridge as wb

    old = wb._BRIDGE
    try:
        wb._BRIDGE = _bridge(tmp_path)
        req = json.dumps({"method": "POST", "path": "/api/projects",
                          "headers": {"content-type": "application/json"},
                          "body_type": "json", "form": None})
        js, raw = wb.handle(req, json.dumps({"id": "w6"}).encode())
        assert json.loads(js)["status"] == 200 and raw == b""
        req = json.dumps({"method": "POST", "path": "/api/projects/w6/image?mode=pixelize&target_size=16",
                          "headers": {"content-type": "image/png"}, "body_type": "form",
                          "form": [{"name": "file", "filename": "a.png", "content_type": "image/png",
                                    "start": 0, "end": len(_img())}]})
        js, raw = wb.handle(req, _img())
        assert json.loads(js)["status"] == 200
        assert json.loads(json.loads(js)["json"])["size"] == [16, 16]
    finally:
        wb._BRIDGE = old


# --- Part 3: build_web.py smoke ----------------------------------------------

def test_build_web_outputs_self_contained_site(tmp_path):
    out = tmp_path / "dist-web"
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_web.py"), "--out", str(out)],
                       capture_output=True, text=True, cwd=str(ROOT))
    assert p.returncode == 0, p.stderr
    info = json.loads(p.stdout)
    assert info["files"] > 10 and info["zip_bytes"] > 1000
    for rel in ("index.html", "styles.css", "js/i18n.js", "js/app.js", "js/web_config.js",
                "js/web_client.js", "js/web_boot.js", "gridlock_worker.js", "gridlock.zip",
                "web_config.js", "web_config.json"):
        assert (out / rel).exists(), rel
    html = (out / "index.html").read_text(encoding="utf-8")
    # relative paths only — GitHub Pages project sites live under /repo/
    assert 'href="styles.css"' in html and 'src="js/app.js"' in html
    assert 'href="/styles.css"' not in html
    assert 'id="web-boot"' in html and 'id="web-banner"' in html
    assert html.index("js/web_client.js") < html.index("js/app.js")
    cfg = json.loads((out / "js" / "web_config.js").read_text(encoding="utf-8")
                     .split("=", 1)[1].strip().rstrip(";"))
    assert cfg["cdnBase"].startswith("https://cdn.jsdelivr.net/pyodide/v")
    assert cfg["cdnBase"].endswith("/full/")
    with zipfile.ZipFile(out / "gridlock.zip") as z:
        names = z.namelist()
    assert "gridlock/web_bridge.py" in names and "gridlock/server/studio.py" in names
    # valid JS syntax (node --check) when node exists
    import shutil
    if shutil.which("node"):
        for js in list((out / "js").glob("*.js")) + [out / "gridlock_worker.js", out / "web_config.js"]:
            r = subprocess.run(["node", "--check", str(js)], capture_output=True, text=True)
            assert r.returncode == 0, (js.name, r.stderr[:300])


# --- Part 4: i18n parity + static hooks --------------------------------------

def _load_dicts():
    src = (STATIC / "js" / "i18n.js").read_text(encoding="utf-8")
    m = re.search(r"var DICTS = (\{.*?\n\});", src, re.S)
    return json.loads(m.group(1))


def test_i18n_v059_web_keys_parity_and_placeholders():
    d = _load_dicts()
    keys = set(d["en"].keys())
    ph = re.compile(r"\{(\w+)\}")
    new = ("web.bannerText", "web.bannerDismiss", "web.desktopLink", "web.loadTitle",
           "web.loadSize", "web.loadHint", "web.modeBadge", "toast.webSlow")
    for lang, table in d.items():
        assert set(table.keys()) == keys, lang
        for k in new:
            assert isinstance(table[k], str) and table[k].strip(), (lang, k)
            assert set(ph.findall(table[k])) == set(ph.findall(d["en"][k])), (lang, k)
    assert set(ph.findall(d["en"]["toast.webSlow"])) == {"pitch"}
    assert "25" in d["en"]["web.loadSize"] and "25" in d["ko"]["web.loadSize"]
    assert "Releases" in d["en"]["web.desktopLink"]


def test_static_ui_v059_web_hooks():
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    wc = (WEB / "web_client.js").read_text(encoding="utf-8")
    wb = (WEB / "web_boot.js").read_text(encoding="utf-8")
    wk = (WEB / "gridlock_worker.js").read_text(encoding="utf-8")
    wh = (WEB / "index.html").read_text(encoding="utf-8")
    for needle in ("apiFetch", "__GRIDLOCK_WEB_MODE__", "__GL_WEB__", "warnSlowWebPitch",
                   "uploadFileToWorker", "toast.webSlow"):
        assert needle in js, needle
    assert "window.__GL_WEB__ = {" in wc and "gridlock_worker.js" in wc
    assert 'type: "module"' in wc
    assert "importScripts" not in wk and "pyodide.mjs" in wk and "web_config.json" in wk
    assert "loadPyodide" in wk and "gridlock.zip" in wk and "numpy" in wk and "pillow" in wk
    assert "web.loadSize" in wb and "web.bannerText" in wb
    assert 'id="web-boot"' in wh and 'id="web-banner"' in wh
    # no Korean UI literal in app.js outside comments
    for ln in js.splitlines():
        st = ln.strip()
        if st.startswith("//") or st.startswith("*") or st.startswith("/*"):
            continue
        assert not re.search(r"[\uac00-\ud7a3]", ln), ln[:120]


def test_studio_render_after_hitl_shared_helper():
    from gridlock.server import studio

    assert hasattr(studio, "render_after_hitl")
    src = (ROOT / "gridlock" / "server" / "app.py").read_text(encoding="utf-8")
    assert "studio.render_after_hitl" in src
    # errors module shared by app + bridge
    from gridlock.server.errors import upload_error_body

    assert upload_error_body("E_HIGH_RES_SNAP", "x")["error_code"] == "E_HIGH_RES_SNAP"


def test_sheet_apply_lock_sync(tmp_path):
    from gridlock.server import sheet as sheet_mod
    from gridlock.server.store import ProjectStore
    from gridlock.server import studio

    st = ProjectStore(tmp_path / "p")
    st.create("s1")
    studio.handle_upload(st, "s1", _img(), "a.png", "image/png", mode="snap")
    job = sheet_mod.apply_lock_sync(st, "s1", None)
    assert job["status"] == "done" and job["total"] == 1


# --- Part 5: v0.5.9 hotfix — JPEG/WebP + CJK upload in the web demo ------------

def _jpg_bytes(w=715, h=1024, seed=3, fmt="JPEG", **kw):
    from PIL import Image

    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:h, 0:w]
    base = np.stack([(x * 255 // max(1, w)), (y * 255 // max(1, h)), ((x + y) % 256)], -1)
    arr = (base // 2 + rng.integers(0, 256, size=(h, w, 3), dtype=np.uint8) // 2).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format=fmt, **kw)
    return buf.getvalue()


def test_sampler_reduceat_index_is_intp_for_wasm32():
    """v0.5.9 hotfix: np.add.reduceat index must be intp (32-bit numpy in Pyodide)."""
    src = (ROOT / "gridlock" / "sampler.py").read_text(encoding="utf-8")
    assert "starts = np.where(valid, x0c, 0).astype(np.intp)" in src
    # the streaming path still works on a >1MP image
    from gridlock.preprocess import step_a0
    from gridlock.pipeline import run_stage_a

    rng = np.random.default_rng(1)
    side = 1100  # > _PREFIX_MAX_PIXELS (1,000,000)
    cells = rng.integers(0, 4, size=(side // 10, side // 10, 3)).astype(np.uint8) * 60
    img = np.repeat(np.repeat(cells, 10, 0), 10, 1)
    rgba = np.dstack([img, np.full(img.shape[:2], 255, np.uint8)])
    a0 = step_a0(rgba)
    pair = {"pitch_x": 10.0, "pitch_y": 10.0, "phase_x": 0.0, "phase_y": 0.0,
            "cols": side // 10, "rows": side // 10}
    res = run_stage_a(a0.rgba, a0_result=a0, grid_override=pair)
    assert res.idx.shape == (side // 10, side // 10)


def test_resolve_upload_mode_web_snap_max_pixels():
    from gridlock.cancel import WEB_SNAP_MAX_PIXELS, resolve_upload_mode

    # desktop/CLI (snap_max_pixels=None): unchanged — <= 1024 px stays Snap
    assert resolve_upload_mode("snap", 715, 1024, 64) == ("snap", 64, False)
    # web demo: 715x1024 = 732,160 px > limit → auto Pixelize at the slider size
    assert WEB_SNAP_MAX_PIXELS == 400_000
    assert resolve_upload_mode("snap", 715, 1024, 64, snap_max_pixels=WEB_SNAP_MAX_PIXELS) \
        == ("pixelize", 64, True)
    # small image stays Snap in the web demo too
    assert resolve_upload_mode("snap", 256, 256, 32, snap_max_pixels=WEB_SNAP_MAX_PIXELS) \
        == ("snap", 32, False)
    # Retry with Snap (force_snap) is honoured even in the web demo
    assert resolve_upload_mode("snap", 715, 1024, 64, force_snap=True,
                               snap_max_pixels=WEB_SNAP_MAX_PIXELS) == ("snap", 64, False)
    # explicit pixelize is never "auto"
    assert resolve_upload_mode("pixelize", 715, 1024, 64,
                               snap_max_pixels=WEB_SNAP_MAX_PIXELS) == ("pixelize", 64, False)


def test_bridge_upload_jpeg_cjk_filename_and_webp_auto_pixelize(tmp_path):
    from gridlock.web_bridge import WebBridge

    b = _bridge(tmp_path)
    assert b.handle("POST", "/api/projects", {}, json.dumps({"id": "j1"}).encode(), [])["status"] == 200
    data = _jpg_bytes()
    res = b.handle("POST", "/api/projects/j1/image?x=1&job_id=c1&target_size=64", {}, b"", [
        {"name": "file", "filename": "이미지_c4d02464.jpg", "content_type": "image/jpeg",
         "bytes": data}])
    assert res["status"] == 200
    j = _j(res)
    assert j["image"]["filename"] == "이미지_c4d02464.jpg"
    assert j["image"]["w"] == 715 and j["image"]["h"] == 1024
    assert j["auto_pixelized"] == {"w": 715, "h": 1024, "target_size": 64}
    assert j["params"]["mode"] == "pixelize"
    # WebP with a Korean name also goes through (auto Pixelize, same guard)
    webp = _jpg_bytes(w=640, h=800, seed=4, fmt="WEBP")   # 512,000 px > web limit
    res2 = b.handle("POST", "/api/projects/j1/image?x=1&job_id=c2&target_size=32", {}, b"", [
        {"name": "file", "filename": "테스트_이미지.webp", "content_type": "image/webp",
         "bytes": webp}])
    assert res2["status"] == 200
    j2 = _j(res2)
    assert j2["image"]["filename"] == "테스트_이미지.webp"
    assert j2["auto_pixelized"] == {"w": 640, "h": 800, "target_size": 32}
    # the exported PNG download still carries the Korean filename (RFC 5987)
    rev = (j2.get("revision") or j.get("revision") or 1) + (0 if j2.get("revision") else 1)
    ex = b.handle("POST", "/api/projects/j1/export?format=png", {"if-match": f'"{rev}"'}, b"", [])
    assert ex["status"] == 200
    cd = ex["headers"].get("content-disposition") or ""
    assert "filename*=" in cd and "%" in cd
    assert ex["body"][:8] == b"\x89PNG\r\n\x1a\n"


def test_static_ui_v059_web_png_normalization():
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    assert "toPngBlobIfNeeded" in js
    assert "createImageBitmap" in js and 'type: "image/png"' in js
    assert "toPngBlobIfNeeded(files[i])" in js
    wb = (ROOT / "gridlock" / "web_bridge.py").read_text(encoding="utf-8")
    assert "WEB_SNAP_MAX_PIXELS" in wb and wb.count("snap_max_pixels") >= 2


# --- Part 6: real-browser E2E (web demo, local Pyodide copy) -------------------
# Runs only where a local Pyodide package dir is available (offline sandbox or
# a developer machine); skipped in CI where jsDelivr is reachable but no local
# copy exists.  Set GL_WEB_PYODIDE_DIR to the directory that contains
# pyodide.mjs to run it explicitly.

_CHROME = Path.home() / ".cache/ms-playwright/chromium-1259/chrome-linux64/chrome"


def _pyodide_dir():
    import os

    cands = []
    if os.environ.get("GL_WEB_PYODIDE_DIR"):
        cands.append(Path(os.environ["GL_WEB_PYODIDE_DIR"]))
    cands += [Path("/tmp/pyo/pkg/package"), Path("/tmp/pyodide/package")]
    for c in cands:
        if (c / "pyodide.mjs").exists() and (c / "pyodide.asm.wasm").exists():
            return c
    return None


@pytest.mark.skipif(not _CHROME.exists(), reason="no chromium")
def test_web_demo_e2e_jpeg_cjk_filename_and_webp(tmp_path):
    """v0.5.9 hotfix E2E: JPEG 715x1024 with a Korean filename and a WebP upload
    both succeed in the Pyodide web demo (auto Pixelize for large images)."""
    pyo = _pyodide_dir()
    if pyo is None:
        pytest.skip("no local Pyodide copy (set GL_WEB_PYODIDE_DIR)")
    pw = pytest.importorskip("playwright.sync_api")
    import http.server
    import shutil
    import socketserver
    import threading as _th

    dist = tmp_path / "dist-web"
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_web.py"),
                        "--out", str(dist)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-800:]
    shutil.copytree(pyo, dist / "pyodide")
    for name in ("web_config.js", "gridlock_worker.js"):
        p = dist / name
        p.write_text(p.read_text(encoding="utf-8").replace(
            "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/", "./pyodide/"), encoding="utf-8")
    cfg = json.loads((dist / "web_config.json").read_text(encoding="utf-8"))
    cfg["cdnBase"] = "./pyodide/"
    (dist / "web_config.json").write_text(json.dumps(cfg), encoding="utf-8")

    class _H(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(dist), **kw)

        def log_message(self, *a):
            pass

    srv = socketserver.TCPServer(("127.0.0.1", 0), _H)
    port = srv.server_address[1]
    _th.Thread(target=srv.serve_forever, daemon=True).start()
    jpg = tmp_path / "이미지_테스트.jpg"
    jpg.write_bytes(_jpg_bytes())
    webp = tmp_path / "테스트_이미지.webp"
    webp.write_bytes(_jpg_bytes(w=640, h=800, seed=4, fmt="WEBP"))
    try:
        with pw.sync_playwright() as p:
            br = p.chromium.launch(executable_path=str(_CHROME),
                                   args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader",
                                         "--no-sandbox"])
            pg = br.new_page(viewport={"width": 1280, "height": 800})
            errs: list[str] = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{port}/index.html")
            pg.wait_for_function(
                "window.__GL_WEB__ && window.__GL_WEB__.status().phase === 'ready'",
                timeout=120000)
            for f, want in ((jpg, "이미지_테스트.jpg"), (webp, "테스트_이미지.webp")):
                pg.set_input_files("#file-input", str(f))
                pg.wait_for_function(
                    "window.__gl && window.__gl.result && window.__gl.result.size"
                    " && !document.getElementById('workspace').hidden", timeout=90000)
                info = pg.evaluate("({fn: window.__gl.result.image && window.__gl.result.image.filename,"
                                   " size: window.__gl.result.size,"
                                   " auto: window.__gl.result.auto_pixelized || null})")
                assert info["fn"] == want, info
                # first upload: Snap -> auto Pixelize (banner switches the UI to
                # pixelize, so the second upload goes mode=pixelize explicitly)
                if want.endswith(".jpg"):
                    assert info["auto"] and info["auto"]["target_size"] == 64, info
                assert info["size"][1] <= 64, info
            assert not errs, errs[:3]
            br.close()
    finally:
        srv.shutdown()
        srv.server_close()
