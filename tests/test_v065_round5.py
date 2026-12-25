"""v0.6.5 round 5 — brush/line without a proposal (one-part start) and the
right panel as remembered accordion sections."""

from __future__ import annotations

import io
import json
import re
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "gridlock" / "server" / "static"
WEB = ROOT / "gridlock" / "web"
ORIGIN = {"origin": "http://127.0.0.1:8787"}


def _client(tmp_path, pid="acc"):
    from fastapi.testclient import TestClient
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, STATIC)
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=ORIGIN)
    c.post("/api/projects", json={"id": pid}, headers=ORIGIN)
    return c


def _png(arr):
    from PIL import Image

    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


def _sprite():
    from tests.test_step4_parts_split import dragon_grid

    idx, pal = dragon_grid()
    k = 4
    rgba = np.zeros((idx.shape[0] * k, idx.shape[1] * k, 4), dtype=np.uint8)
    for i, h in enumerate(pal, start=1):
        m = idx == i
        if not m.any():
            continue
        big = np.repeat(np.repeat(m, k, 0), k, 1)
        rgba[big, :3] = tuple(int(h[j:j + 2], 16) for j in (1, 3, 5))
        rgba[big, 3] = 255
    return rgba


def _upload(c, pid="acc"):
    r = c.post(f"/api/projects/{pid}/image?x=1", content=_png(_sprite()),
               headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200, r.text
    return r.json()["revision"]


# --- 1) init without a proposal ----------------------------------------------

def test_init_creates_one_part_covering_every_opaque_pixel(tmp_path):
    c = _client(tmp_path)
    rev = _upload(c)
    g = c.get("/api/projects/acc/frames/0/parts").json()
    assert g["exists"] is False

    r = c.post("/api/projects/acc/frames/0/parts/edit", json={"op": "init"},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["exists"] is True and j["count"] == 1
    assert j["parts"][0]["name"] == "Part 1"
    assert j["undo"] == 0 and j["can_undo"] is False

    # the one part covers exactly the opaque pixels: layer union == 1x original
    import base64

    res = c.get("/api/projects/acc/stage-a").json()
    idx = np.frombuffer(base64.b64decode(res["idx_b64"]), dtype=np.uint8).reshape(
        res["size"][1], res["size"][0])
    pm = np.frombuffer(base64.b64decode(j["part_map_b64"]), dtype=np.uint8).reshape(
        j["size"][1], j["size"][0])
    assert np.array_equal(pm == 0, idx == 0)
    assert int((pm > 0).sum()) == int((idx > 0).sum())
    assert int(j["parts"][0]["pixel_count"]) == int((idx > 0).sum())


def test_line_split_starts_from_one_part_when_no_proposal(tmp_path):
    c = _client(tmp_path)
    rev = _upload(c)
    # no init call: the line op itself seeds the one-part base
    # a column that crosses the dragon: find it from the 1x grid
    import base64

    res = c.get("/api/projects/acc/stage-a").json()
    gidx = np.frombuffer(base64.b64decode(res["idx_b64"]), dtype=np.uint8).reshape(
        res["size"][1], res["size"][0])
    col = gidx.shape[1] // 2
    pts = [[col, 0], [col, gidx.shape[0] - 1]]
    r = c.post("/api/projects/acc/frames/0/parts/edit", json={"op": "line", "points": pts},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["exists"] is True and j["count"] >= 2, j["count"]
    assert j["undo"] == 1

    import base64

    res = c.get("/api/projects/acc/stage-a").json()
    idx = np.frombuffer(base64.b64decode(res["idx_b64"]), dtype=np.uint8).reshape(
        res["size"][1], res["size"][0])
    pm = np.frombuffer(base64.b64decode(j["part_map_b64"]), dtype=np.uint8).reshape(
        j["size"][1], j["size"][0])
    # partition integrity: every opaque pixel in exactly one part
    assert np.array_equal(pm == 0, idx == 0)
    assert sorted(set(pm[pm > 0].tolist())) == list(range(1, j["count"] + 1))


def test_brush_reassign_starts_from_one_part_when_no_proposal(tmp_path):
    c = _client(tmp_path)
    rev = _upload(c)
    import base64

    res = c.get("/api/projects/acc/stage-a").json()
    gidx = np.frombuffer(base64.b64decode(res["idx_b64"]), dtype=np.uint8).reshape(
        res["size"][1], res["size"][0])
    ys, xs = np.where(gidx > 0)
    coords = [[int(xs[0]), int(ys[0])], [int(xs[1]), int(ys[1])]]
    r = c.post("/api/projects/acc/frames/0/parts/edit",
               json={"op": "reassign", "coords": coords, "create_new": True},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["exists"] is True and j["count"] == 2
    assert j["parts"][1]["source"] == "region"


def test_undo_without_proposal_still_errors(tmp_path):
    c = _client(tmp_path)
    rev = _upload(c)
    r = c.post("/api/projects/acc/frames/0/parts/edit", json={"op": "undo"},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 400 and r.json()["error_code"] == "E_NO_PART_PROPOSAL"


# --- 2) right panel accordion ------------------------------------------------

def _html(path):
    return path.read_text(encoding="utf-8")


def test_right_panel_has_four_accordion_sections_collapsed_by_default():
    for path in (STATIC / "index.html", WEB / "index.html"):
        html = _html(path)
        # v2.5 added a 5th accordion section (3D preview); the original four stay.
        for key, title in (("convert", "acc.convert"), ("bg", "acc.bg"),
                           ("parts", "parts.title"), ("view3d", "view3d.title"),
                           ("export", "acc.export")):
            assert f'data-acc="{key}"' in html, (path, key)
        assert html.count('class="acc-head"') == 5
        assert html.count('aria-expanded="false"') == 5
        # every accordion body starts hidden
        assert html.count('class="acc-body" hidden') == 5
        # the old always-open section headers are gone
        assert 'data-i18n="tools.title"' not in html

    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    assert "bindAccordion" in js
    assert 'localStorage.getItem(KEY)' in js and 'localStorage.setItem(KEY' in js
    assert 'const KEY = "gl_panel_acc"' in js
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    for needle in (".panel .acc", ".acc-head", ".acc-body", ".acc-caret"):
        assert needle in css, needle


def test_every_feature_control_still_exists_in_the_new_layout():
    """Requirement 3: nothing is lost, only moved."""
    html = _html(STATIC / "index.html")
    for needle in (
        # convert
        'id="mode-group"', 'data-mode="snap"', 'data-mode="pixelize"',
        'id="palette-size"', 'id="outline"', 'id="palette"', 'id="pal-count"',
        'id="palette-selected"', 'id="undo-btn"', 'id="redo-btn"',
        'id="sheet-lock"', 'id="lock-progress"', 'id="lock-cancel"',
        # background
        'id="mask-toggle"', 'id="bg-remove-toggle"', 'id="wand-toggle"',
        # parts split
        'id="parts-propose"', 'id="parts-reset"', 'id="parts-undo"', 'id="parts-redo"',
        'id="parts-brush"', 'id="parts-brush-size"', 'id="parts-new-part"',
        'id="parts-line"', 'id="parts-list"', 'id="parts-select-all"',
        'id="parts-merge"', 'id="parts-target-parts"', 'id="parts-max"',
        'id="parts-min-px"', 'id="parts-spinner"', 'id="parts-status"',
        # export
        'id="export-scale"', 'id="btn-export-png"', 'id="btn-export-gpl"',
        'id="btn-export-zip"', 'id="btn-copy-png"', 'id="btn-sheet-zip"',
        'id="atlas-palette-mode"', 'id="atlas-hint"',
        'id="parts-export-aseprite"', 'id="parts-export-zip"',
        # toolbar keeps file open + language; info stays at the bottom
        'id="btn-open"', 'id="file-input"', 'id="lang-select"', 'id="info"',
    ):
        assert needle in html, needle


def test_accordion_js_toggles_body_and_remembers_state():
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    body = js.split("function bindAccordion")[1].split("// v0.4.5: language selector")[0]
    assert 'sec.classList.toggle("open"' in body
    assert "body.hidden = !now" in body
    assert "aria-expanded" in body
    assert "JSON.stringify(cur)" in body
    # the parts/brush tools wait for the one-part base instead of refusing
    assert "partsEnsureInit" in js
    assert 'partsEdit("init"' in js


def test_i18n_accordion_keys_present_in_four_languages():
    src = (STATIC / "js" / "i18n.js").read_text(encoding="utf-8")
    m = re.search(r"var DICTS = (\{.*?\n\});", src, re.S)
    d = json.loads(m.group(1))
    keys = set(d["en"])
    for lang, table in d.items():
        assert set(table) == keys, lang
    for k in ("acc.convert", "acc.bg", "acc.export", "parts.initHint"):
        vals = [d[l][k] for l in ("en", "ko", "ja", "zh")]
        assert all(v and v != k for v in vals), (k, vals)
        assert d["en"][k] != d["ko"][k] or k == "acc.bg", (k, vals)
    assert d["ko"]["acc.convert"] == "변환" and d["ko"]["acc.bg"] == "배경"
    assert d["ko"]["acc.export"] == "내보내기"


# --- 3) headless browser: accordion + brush without proposal ------------------

@pytest.mark.skipif(not (Path.home() / ".cache/ms-playwright/chromium-1259/chrome-linux64/chrome").exists(),
                    reason="no chromium")
def test_e2e_accordion_remembered_and_brush_without_proposal(tmp_path):
    pytest.importorskip("playwright.sync_api")
    import shutil
    import socket
    import threading
    import time

    import uvicorn
    from PIL import Image
    from playwright.sync_api import sync_playwright
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    CHROME = Path.home() / ".cache/ms-playwright/chromium-1259/chrome-linux64/chrome"
    src = tmp_path / "dragon.png"
    Image.fromarray(_sprite()).save(src)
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
    try:
        with sync_playwright() as pw:
            br = pw.chromium.launch(executable_path=str(CHROME),
                                    args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--no-sandbox"])
            pg = br.new_context(locale="ko-KR", viewport={"width": 1500, "height": 950}).new_page()
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{port}/#token={sec.boot_token}")
            pg.wait_for_selector("#btn-open")

            # all four sections start collapsed
            assert pg.evaluate("Array.from(document.querySelectorAll('#right-panel .acc')).every(s => !s.classList.contains('open'))")
            assert pg.evaluate("Array.from(document.querySelectorAll('#right-panel .acc-body')).every(b => b.hidden)")

            pg.set_input_files("#file-input", [str(src)])
            pg.wait_for_function("window.__gl && window.__gl.result", timeout=120000)
            time.sleep(0.4)
            assert pg.evaluate("!window.__gl.partsPartMap")

            # open parts → brush and line become usable without a proposal
            pg.click('#right-panel .acc-head[data-acc="parts"]')
            assert pg.evaluate("document.getElementById('parts-section').classList.contains('open')")
            assert pg.is_visible("#parts-brush") and pg.is_visible("#parts-line")

            # brush without proposal: creates one part, then drag+release commits
            pg.click("#parts-brush")
            pg.wait_for_function("window.__gl.partsPartMap !== null", timeout=20000)
            assert pg.evaluate("window.__gl.parts.count") == 1
            assert pg.evaluate("window.__gl.partsNewTarget") is True
            pos = pg.evaluate("""() => {
              const s = window.__gl; const pm = s.partsPartMap; const g = s.result.grid;
              let best = null;
              for (let r = 0; r < s.rows; r++) for (let c = 0; c < s.cols; c++) {
                if (pm[r * s.cols + c] === 1 && best === null) best = [r, c];
              }
              if (!best) return null;
              const vp = document.getElementById('viewport').getBoundingClientRect();
              return {x: vp.left + s.panX + (g.phase_x + (best[1] + 0.5) * g.pitch_x) * s.zoom,
                      y: vp.top + s.panY + (g.phase_y + (best[0] + 0.5) * g.pitch_y) * s.zoom};
            }""")
            assert pos is not None
            pg.mouse.move(pos["x"], pos["y"]); pg.mouse.down(); pg.mouse.up()
            pg.wait_for_function("window.__gl.parts.count >= 2", timeout=20000)
            assert pg.evaluate("window.__gl.parts.count") >= 2
            assert pg.evaluate("window.__gl.parts.exists") is True

            # the open state survives a reload
            pg.reload()
            pg.wait_for_selector("#btn-open")
            assert pg.evaluate("document.getElementById('parts-section').classList.contains('open')")
            assert pg.evaluate("document.getElementById('acc-convert').classList.contains('open')") is False

            # collapse again → remembered as closed
            pg.click('#right-panel .acc-head[data-acc="parts"]')
            pg.reload()
            pg.wait_for_selector("#btn-open")
            assert pg.evaluate("document.getElementById('parts-section').classList.contains('open')") is False
            assert errs == [], errs[:3]
            br.close()
    finally:
        srv.should_exit = True
        shutil.rmtree(tmp_path / "projects", ignore_errors=True)
