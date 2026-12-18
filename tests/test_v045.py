"""v0.4.5 tests: Pixelize aspect ratio, E_HIGH_RES_SNAP toast for both first
upload and '+ Add frame', Studio i18n (EN/KO/JA/ZH) parity and switching."""

from __future__ import annotations

import io
import json
import re
import socket
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = {"origin": "http://127.0.0.1:8787"}
STATIC = ROOT / "gridlock" / "server" / "static"
CHROME = Path.home() / ".cache/ms-playwright/chromium-1259/chrome-linux64/chrome"


def _img_bytes(cols=8, rows=6, k=4, seed=0):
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


def _client(tmp_path, pid="v45"):
    from fastapi.testclient import TestClient
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, STATIC)
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.sec = sec
    c.app_obj = app
    r = c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=ORIGIN)
    assert r.status_code == 200
    c.post("/api/projects", json={"id": pid}, headers=ORIGIN)
    return c


def _serve(tmp_path):
    import uvicorn
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    sec = Security(port=0)
    app = create_app(tmp_path / "projects", sec, STATIC)
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    sec.port = port
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                                        log_level="warning", log_config=None))
    threading.Thread(target=srv.run, daemon=True).start()
    for _ in range(200):
        if srv.started:
            break
        time.sleep(0.05)
    return srv, port, sec, app


# --- 1) Pixelize aspect ratio ------------------------------------------------


def test_pixelize_aspect_ratio_16_9_and_9_16():
    from gridlock.pipeline import pixelize_dims, run_stage_a

    assert pixelize_dims(1600, 900, 64) == (64, 36)
    assert pixelize_dims(900, 1600, 64) == (36, 64)
    assert pixelize_dims(2688, 1512, 60) == (60, 34)

    land = np.full((900, 1600, 4), 255, dtype=np.uint8)
    land[100:800, 200:1400, :3] = (200, 40, 40)
    res = run_stage_a(land, mode="pixelize", target_size=64, palette_size=8)
    assert res.idx.shape == (36, 64)
    assert res.grid.cols == 64 and res.grid.rows == 36
    # square cells: the long edge is exactly 64 cells, the short edge 36
    assert abs(res.grid.pitch_x - res.grid.pitch_y) < 1e-6
    assert res.grid.pitch_x >= 1.0 and res.grid.pitch_y >= 1.0

    tall = np.full((1600, 900, 4), 255, dtype=np.uint8)
    tall[200:1400, 100:800, :3] = (40, 120, 200)
    res2 = run_stage_a(tall, mode="pixelize", target_size=64, palette_size=8)
    assert res2.idx.shape == (64, 36)
    assert abs(res2.grid.pitch_x - res2.grid.pitch_y) < 1e-6


def test_pixelize_square_is_bit_identical():
    """A square input keeps the old square output bit for bit (golden fixed)."""
    from gridlock.pipeline import pixelize_dims, run_stage_a

    assert pixelize_dims(60, 60, 64) == (60, 60)
    assert pixelize_dims(60, 60, 16) == (16, 16)

    arr = np.zeros((60, 60, 4), dtype=np.uint8)
    arr[..., :3] = (255, 255, 255)
    arr[..., 3] = 255
    arr[6:54, 6:54, :3] = (200, 40, 40)
    arr[20:30, 10:50, :3] = (30, 80, 160)
    res = run_stage_a(arr, mode="pixelize", target_size=64, palette_size=8)
    assert res.idx.shape == (60, 60)
    # the v0.4.2 digest for this exact input (d2374b3d…): must not change
    assert res.report.semantic_digest == (
        "d2374b3d1ada0de7b0369a4cfe8c8ea68de8a516a64c9d00fb12a58612f301d7")


def test_pixelize_aspect_ratio_via_studio_api(tmp_path):
    c = _client(tmp_path)
    arr = np.full((450, 800, 4), 255, dtype=np.uint8)   # 16:9 source
    arr[50:400, 100:700, :3] = (200, 40, 40)
    buf = io.BytesIO()
    from PIL import Image

    Image.fromarray(arr).save(buf, format="PNG")
    r = c.post("/api/projects/v45/image?mode=pixelize&target_size=64", content=buf.getvalue(),
               headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["size"] == [64, 36], j["size"]
    assert abs(j["grid"]["pitch_x"] - j["grid"]["pitch_y"]) < 1e-6


# --- 2) i18n dictionary parity (EN/KO/JA/ZH) ---------------------------------


def _load_dicts():
    src = (STATIC / "js" / "i18n.js").read_text(encoding="utf-8")
    start = src.index("var DICTS = ") + len("var DICTS = ")
    end = src.index(";\n  function detectLang")
    return json.loads(src[start:end])


def test_i18n_dictionaries_have_parity():
    d = _load_dicts()
    assert set(d.keys()) == {"en", "ko", "ja", "zh"}
    keys = set(d["en"].keys())
    assert len(keys) >= 100
    ph = re.compile(r"\{(\w+)\}")
    for lang, table in d.items():
        assert set(table.keys()) == keys, (lang, keys ^ set(table.keys()))
        for k, v in table.items():
            assert isinstance(v, str) and v.strip(), (lang, k)
            assert set(ph.findall(v)) == set(ph.findall(d["en"][k])), (lang, k, v)
    # placeholder-parameterised strings really use them
    for k in ("toast.frameAddedOne", "pixelize.value", "badge.statusFmt", "palette.lockProgress"):
        assert "{" in d["en"][k] and "{" in d["ko"][k], k


def test_i18n_static_hooks_in_shell():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    assert 'id="lang-select"' in html
    assert "/js/i18n.js" in html
    assert html.index("/js/i18n.js") < html.index("/js/app.js")
    for lang in ("en", "ko", "ja", "zh"):
        assert f'<option value="{lang}"' in html
    for needle in ("data-i18n=", 'data-i18n="app.open"', 'data-i18n="cand.title"',
                   'data-i18n="film.add"', 'data-i18n="load.cancel"'):
        assert needle in html, needle
    for needle in ("function setLang", "GL_I18N", "localStorage", "gl_lang",
                   "function t(key, params)", "applyStaticI18n", "errText("):
        assert needle in js, needle
    # no Korean UI literal is left in app.js outside comments
    for ln in js.splitlines():
        st = ln.strip()
        if st.startswith("//") or st.startswith("*"):
            continue
        assert not re.search(r"[\uac00-\ud7a3]", ln), ln[:120]


def test_i18n_served_by_server(tmp_path):
    c = _client(tmp_path)
    r = c.get("/js/i18n.js")
    assert r.status_code == 200
    assert "GL_I18N" in r.text


# --- 3) server: frame add in pixelize mode -----------------------------------


def test_add_frames_pixelize_mode(tmp_path):
    c = _client(tmp_path)
    r = c.post("/api/projects/v45/image", content=_img_bytes(seed=0),
               headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200
    rev = r.json()["revision"]
    # a 16:9 frame added in pixelize mode → aspect kept, target long edge 32
    arr = np.full((90, 160, 4), 255, dtype=np.uint8)
    arr[10:80, 20:140, :3] = (30, 120, 200)
    buf = io.BytesIO()
    from PIL import Image

    Image.fromarray(arr).save(buf, format="PNG")
    r = c.post("/api/projects/v45/sheet/frames?mode=pixelize&target_size=32",
               files=[("files", ("wide.png", buf.getvalue(), "image/png"))],
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200, r.text
    fid = r.json()["added"][0]["fid"]
    j = c.get(f"/api/projects/v45/sheet/frames/{fid}").json()
    assert j["size"] == [32, 18], j["size"]
    assert j["params"]["mode"] == "pixelize" and j["params"]["target_size"] == 32
    assert len(j.get("candidates") or []) == 1


# --- 4) E2E: language switch (no reload) + persistence ----------------------


@pytest.mark.skipif(not CHROME.exists(), reason="no chromium")
def test_e2e_language_switch_and_persist(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    srv, port, sec, _app = _serve(tmp_path)
    try:
        with pw.sync_playwright() as p:
            br = p.chromium.launch(executable_path=str(CHROME),
                                   args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader",
                                         "--no-sandbox"])
            ctx = br.new_context(viewport={"width": 1400, "height": 900}, locale="en-US")
            pg = ctx.new_page()
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{port}/#token={sec.boot_token}")
            pg.wait_for_selector("#btn-open")
            # navigator.language = en-US → English by default
            assert pg.input_value("#lang-select") == "en"
            assert pg.inner_text("#btn-open").strip() == "Open file"
            assert pg.evaluate("document.querySelector(\"h2[data-i18n='cand.title']\").textContent") == "Grid candidates"

            pg.select_option("#lang-select", "ko")
            assert pg.inner_text("#btn-open").strip() == "파일 열기"
            assert pg.inner_text("#manual-apply").strip() == "적용"
            assert pg.get_attribute("#btn-add-frame", "title") == "현재 프로젝트 뒤에 프레임을 추가합니다"
            assert pg.evaluate("window.__gl.lang") == "ko"

            pg.select_option("#lang-select", "ja")
            assert pg.inner_text("#btn-open").strip() == "ファイルを開く"
            assert pg.inner_text("#load-cancel").strip() == "キャンセル"

            pg.select_option("#lang-select", "zh")
            assert pg.inner_text("#btn-open").strip() == "打开文件"
            assert pg.evaluate("document.querySelector(\"h2[data-i18n='manual.title']\").textContent") == "手动输入网格"

            # reload → the chosen language persists (localStorage)
            pg.reload()
            pg.wait_for_selector("#btn-open")
            assert pg.input_value("#lang-select") == "zh"
            assert pg.inner_text("#btn-open").strip() == "打开文件"

            # a dynamic (placeholder) label follows the language at once
            pg.set_input_files("#file-input", _write_png(tmp_path / "a.png"))
            pg.wait_for_selector("#workspace:not([hidden])", timeout=60000)
            time.sleep(0.5)
            pg.select_option("#lang-select", "ko")
            info = pg.inner_text("#info")
            assert "해상도" in info and "시간" in info, info
            pg.select_option("#lang-select", "en")
            info = pg.inner_text("#info")
            assert "Resolution" in info and "Time" in info, info
            assert not errs, errs[:3]
            br.close()
    finally:
        srv.should_exit = True


def _write_png(path, name=None):
    path.write_bytes(_img_bytes(8, 6, 4, 0))
    return str(path)


# --- 5) E2E: E_HIGH_RES_SNAP toast for first upload AND frame add -----------


@pytest.mark.skipif(not CHROME.exists(), reason="no chromium")
def test_e2e_high_res_snap_toast_first_upload_and_frame_add(monkeypatch, tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    from gridlock.cancel import BudgetExceeded
    from gridlock.server import sheet as sheet_mod

    real_add = sheet_mod.add_frames
    calls = {"snap_big": 0, "pixelize_add": 0}
    gate = threading.Event()
    entered = threading.Event()

    def fake_add(store, pid, files, cancel_event=None, mode="snap", target_size=None):
        fn = files[0][1] if files else ""
        if mode == "snap" and "big" in str(fn):
            calls["snap_big"] += 1
            raise BudgetExceeded("snap_a1_budget_exceeded")
        if mode == "pixelize" and "big" in str(fn):
            calls["pixelize_add"] += 1
            entered.set()
            gate.wait(30)
        return real_add(store, pid, files, cancel_event=cancel_event,
                        mode=mode, target_size=target_size)

    monkeypatch.setattr(sheet_mod, "add_frames", fake_add)
    srv, port, sec, _app = _serve(tmp_path)
    p0 = tmp_path / "a.png"; p0.write_bytes(_img_bytes(8, 6, 4, 0))
    pbig = tmp_path / "big.png"; pbig.write_bytes(_img_bytes(6, 4, 6, 1))
    try:
        with pw.sync_playwright() as p:
            br = p.chromium.launch(executable_path=str(CHROME),
                                   args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader",
                                         "--no-sandbox"])
            ctx = br.new_context(viewport={"width": 1400, "height": 900}, locale="ko-KR")
            pg = ctx.new_page()
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{port}/#token={sec.boot_token}")
            pg.wait_for_selector("#btn-open")
            # 1) open a project frame with a normal upload
            pg.set_input_files("#file-input", str(p0))
            pg.wait_for_selector("#workspace:not([hidden])", timeout=60000)
            time.sleep(0.6)
            # 2) "+ 프레임 추가" with big.png → dedicated toast + Pixelize button
            pg.set_input_files("#frame-input", str(pbig))
            pg.wait_for_selector("#toast-action", timeout=60000)
            assert calls["snap_big"] == 1
            top = pg.evaluate("__gl.pendingAddFiles !== null && __gl.pendingFile === null")
            assert top is True
            label = pg.inner_text("#toast-action")
            assert label == "Pixelize로 바로 추가", label
            ttxt = pg.inner_text("#toast")
            assert "6초" in ttxt and "Pixelize" in ttxt, ttxt
            # the toast sits above everything (even on the first-screen path)
            z = pg.evaluate("getComputedStyle(document.getElementById('toast')).zIndex")
            assert int(z) >= 100
            # one click → retries POST /frames in pixelize mode with the held file
            pg.click("#toast-action")
            assert entered.wait(30), "pixelize add retry never reached the server"
            pg.wait_for_timeout(200)
            assert pg.evaluate("__gl.pendingAddFiles === null") is True
            gate.set()
            pg.wait_for_function("document.querySelectorAll('#filmstrip .fchip').length === 2",
                                 timeout=120000)
            time.sleep(0.8)
            assert calls["pixelize_add"] == 1
            assert pg.evaluate("__gl.pendingAddFiles === null") is True
            # the added frame restores its pixelize mode in the UI
            assert pg.evaluate("document.querySelector('#mode-group .seg.active').dataset.mode") == "pixelize"

            # 3) first upload on the dropzone (no workspace yet) — fresh page
            pg2 = ctx.new_page()
            pg2.on("pageerror", lambda e: errs.append(str(e)))
            pg2.goto(f"http://127.0.0.1:{port}/#token={sec.boot_token}")
            pg2.wait_for_selector("#btn-open")
            pg2.evaluate("sessionStorage.clear()")
            pg2.reload()
            pg2.wait_for_selector("#btn-open")
            monkeypatch.setattr("gridlock.server.studio.handle_upload",
                                _raise_budget_for_big(monkeypatch))
            pg2.set_input_files("#file-input", str(pbig))
            pg2.wait_for_selector("#toast-action", timeout=60000)
            assert pg2.inner_text("#toast-action") == "Pixelize로 바로 열기"
            assert pg2.evaluate("__gl.pendingFile !== null") is True
            assert pg2.evaluate("document.getElementById('workspace').hidden") is True
            # the toast is visible above the dropzone overlay
            vis = pg2.evaluate("""() => {
              const el = document.getElementById('toast');
              const r = el.getBoundingClientRect();
              const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
              return !!(r.width > 0 && r.height > 0 && (top === el || el.contains(top)));
            }""")
            assert vis is True
            assert not errs, errs[:3]
            br.close()
    finally:
        gate.set()
        srv.should_exit = True


def _raise_budget_for_big(monkeypatch):
    from gridlock.cancel import BudgetExceeded
    from gridlock.server import studio as studio_mod

    real = studio_mod.handle_upload

    def fake(*a, **kw):
        fn = a[3] if len(a) > 3 else kw.get("filename", "")
        if kw.get("mode", "snap") == "snap" and "big" in str(fn):
            raise BudgetExceeded("snap_a1_budget_exceeded")
        return real(*a, **kw)

    monkeypatch.setattr(studio_mod, "handle_upload", fake)
    return fake
