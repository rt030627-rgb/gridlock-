"""v0.5.8 tests: clicking a result dot on the After canvas highlights the
matching swatch in the palette (canvas ↔ palette link).

* A pure click (≤ 4 px move) on the After side of Split / After / Grid samples
  the 1× result pixel in the browser (no server round-trip) and highlights the
  palette swatch (index 0 for a transparent cell, otherwise the exact RGB or the
  nearest palette entry).
* The palette shows "선택: #7 · #8A2B1F" (or "선택: #0 · 투명").
* Esc, a frame switch, a new upload and a palette undo/redo clear the pick.
* Mask / background-eraser modes keep their own click behaviour; drag/pan and
  clicks on the Before side do not pick.
* i18n: new keys exist in all four languages with matching placeholders.
"""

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
STATIC = ROOT / "gridlock" / "server" / "static"
CHROME = Path.home() / ".cache/ms-playwright/chromium-1259/chrome-linux64/chrome"

ORANGE = (230, 140, 20)
BLUE = (40, 90, 200)
DARK = (20, 20, 24)


def _img(cols=16, rows=16, k=4, seed=0):
    """White background, a dark frame, an orange block and a blue block."""
    cells = np.full((rows, cols, 3), 255, dtype=np.uint8)
    cells[2:rows - 2, 2:cols - 2] = DARK
    cells[4:8, 4:8] = ORANGE
    cells[9:13, 9:13] = BLUE
    rgb = np.repeat(np.repeat(cells, k, axis=0), k, axis=1)
    arr = np.zeros((rows * k, cols * k, 4), dtype=np.uint8)
    arr[..., :3] = rgb
    arr[..., 3] = 255
    if seed:
        cells[2:rows - 2, 2] = (250, 250, 250)
    buf = io.BytesIO()
    from PIL import Image

    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


def _open_all_sections(pg):
    """v0.6.5: right panel sections start collapsed; open them for the test."""
    pg.evaluate("""() => {
      document.querySelectorAll('#right-panel .acc').forEach(s => {
        if (!s.classList.contains('open')) {
          const h = s.querySelector('.acc-head'); if (h) h.click();
        }
      });
    }""")
    pg.wait_for_timeout(80)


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
    return srv, port, sec


def _client_point(pg, ix, iy):
    """Client coordinates of the centre of image pixel (ix, iy)."""
    return pg.evaluate(
        """([ix, iy]) => {
          const r = document.getElementById('viewport').getBoundingClientRect();
          return {
            x: r.left + __gl.panX + (ix + 0.5) * __gl.zoom,
            y: r.top + __gl.panY + (iy + 0.5) * __gl.zoom,
          };
        }""",
        [ix, iy],
    )


def _click_img(pg, ix, iy):
    pt = _client_point(pg, ix, iy)
    pg.mouse.move(pt["x"], pt["y"])
    pg.mouse.down()
    pg.mouse.up()
    time.sleep(0.15)


def _open_studio(pw, port, sec, files):
    br = pw.chromium.launch(executable_path=str(CHROME),
                            args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--no-sandbox"])
    pg = br.new_context(locale="ko-KR", viewport={"width": 1400, "height": 900}).new_page()
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(f"http://127.0.0.1:{port}/#token={sec.boot_token}")
    pg.wait_for_selector("#btn-open")
    _open_all_sections(pg)
    pg.set_input_files("#file-input", files)
    pg.wait_for_function("!!(__gl.result && __gl.cols === 16)", timeout=120000)
    time.sleep(0.5)
    return br, pg, errs


def _apply_grid(pg, cols=16, rows=16):
    pg.select_option("#manual-kind", "grid")
    pg.fill("#manual-a", str(cols))
    pg.fill("#manual-b", str(rows))
    pg.click("#manual-apply")
    pg.wait_for_function(
        "document.getElementById('manual-status').textContent.indexOf('16') >= 0", timeout=60000)
    pg.wait_for_function("__gl.cols === 16 && __gl.rows === 16 && !!__gl.pickCanvas", timeout=60000)
    time.sleep(0.5)
    # the default view is Split — pick on the After side in these tests
    pg.click("#view-modes button[data-view='after']")
    time.sleep(0.25)


@pytest.mark.skipif(not CHROME.exists(), reason="no chromium")
def test_e2e_click_dot_highlights_swatch_and_esc_clears(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    srv, port, sec = _serve(tmp_path)
    f = tmp_path / "dots.png"
    f.write_bytes(_img())
    try:
        with pw.sync_playwright() as p:
            br, pg, errs = _open_studio(p, port, sec, [str(f)])
            _apply_grid(pg)
            # palette knows the orange, blue and dark cells
            pal = pg.evaluate("__gl.palette.map(h => h.toUpperCase())")
            oi = pal.index("#E68C14") if "#E68C14" in pal else None
            if oi is None:
                # find the palette entry closest to ORANGE via the page's own helper
                oi = pg.evaluate("""() => {
                  const c = [230, 140, 20];
                  let best = -1, bd = 1e9;
                  __gl.palette.forEach((h, i) => {
                    const v = [parseInt(h.slice(1,3),16), parseInt(h.slice(3,5),16), parseInt(h.slice(5,7),16)];
                    const d = (v[0]-c[0])**2 + (v[1]-c[1])**2 + (v[2]-c[2])**2;
                    if (d < bd) { bd = d; best = i; }
                  });
                  return best;
                }""")
            assert oi is not None and oi >= 0
            orange_hex = pg.evaluate("i => __gl.palette[i]", oi)
            # click the centre of the orange block: cells [4:8, 4:8] at pitch 4 → pixel (18, 18)
            _click_img(pg, 18, 18)
            picked = pg.evaluate("__gl.pickedIdx")
            assert picked == oi + 1, (picked, oi)
            sel = pg.evaluate("({cls: (document.querySelector('#palette .swatch.picked')||{}).dataset ? document.querySelector('#palette .swatch.picked').dataset.idx : null, txt: document.getElementById('palette-selected').textContent, hidden: document.getElementById('palette-selected').hidden})")
            assert sel["cls"] == str(oi + 1), sel
            assert sel["hidden"] is False
            assert f"#{oi + 1}" in sel["txt"] and orange_hex.upper() in sel["txt"].upper(), sel
            # clicking the same swatch still opens the colour picker path (no crash) — skip native dialog
            # Esc clears the highlight
            pg.keyboard.press("Escape")
            time.sleep(0.2)
            assert pg.evaluate("__gl.pickedIdx") is None
            assert pg.evaluate("document.querySelectorAll('#palette .swatch.picked').length") == 0
            assert pg.evaluate("document.getElementById('palette-selected').hidden") is True
            assert not errs, errs[:3]
            br.close()
    finally:
        srv.should_exit = True


@pytest.mark.skipif(not CHROME.exists(), reason="no chromium")
def test_e2e_transparent_dot_frame_switch_and_modes(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    srv, port, sec = _serve(tmp_path)
    f1 = tmp_path / "a.png"; f1.write_bytes(_img())
    f2 = tmp_path / "b.png"; f2.write_bytes(_img(seed=1))
    try:
        with pw.sync_playwright() as p:
            br, pg, errs = _open_studio(p, port, sec, [str(f1)])
            _apply_grid(pg)
            # corner pixel (2, 2) is the removed white background → alpha 0 → transparent #0
            _click_img(pg, 2, 2)
            assert pg.evaluate("__gl.pickedIdx") == 0
            txt = pg.inner_text("#palette-selected")
            assert "#0" in txt and "투명" in txt, txt
            assert pg.evaluate("document.querySelector('#palette .swatch.picked').dataset.idx") == "0"

            # Before view click is ignored (view switch to "before" then click an opaque dot)
            pg.evaluate("__gl.pickedIdx = null; __gl.view = 'before';")
            # draw() on view change is bound to buttons; just click the Before button
            pg.click("#view-modes button[data-view='before']")
            time.sleep(0.2)
            _click_img(pg, 18, 18)
            assert pg.evaluate("__gl.pickedIdx") is None
            pg.click("#view-modes button[data-view='after']")
            time.sleep(0.2)

            # a drag (> 4 px) must not pick
            pg.evaluate("__gl.pickedIdx = null;")
            pt = _client_point(pg, 18, 18)
            pg.mouse.move(pt["x"], pt["y"]); pg.mouse.down()
            pg.mouse.move(pt["x"] + 30, pt["y"] + 20, steps=3)
            pg.mouse.up()
            time.sleep(0.2)
            assert pg.evaluate("__gl.pickedIdx") is None

            # mask mode keeps its own behaviour: click toggles a mask cell, no pick
            pg.click("#mask-toggle")
            time.sleep(0.2)
            pg.evaluate("__gl.pickedIdx = null;")
            _click_img(pg, 18, 18)
            assert pg.evaluate("__gl.pickedIdx") is None
            assert pg.evaluate("__gl.mask.size") >= 1
            pg.click("#mask-toggle")
            time.sleep(0.2)

            # wand mode also does not pick (it erases, after a server call)
            pg.click("#wand-toggle")
            time.sleep(0.2)
            pg.evaluate("__gl.pickedIdx = null;")
            _click_img(pg, 18, 18)
            time.sleep(0.6)
            assert pg.evaluate("__gl.pickedIdx") is None
            pg.click("#wand-toggle")
            time.sleep(0.2)

            # pick on frame 1, then switch to a second frame → selection cleared
            _click_img(pg, 18, 18)
            assert pg.evaluate("__gl.pickedIdx") is not None
            pg.set_input_files("#frame-input", [str(f2)])
            pg.wait_for_function(
                "document.querySelectorAll('#filmstrip .fchip').length === 2", timeout=120000)
            time.sleep(1.2)
            pg.click("#filmstrip .fchip:nth-child(1)")
            time.sleep(1.5)
            assert pg.evaluate("__gl.pickedIdx") is None
            assert pg.evaluate("document.getElementById('palette-selected').hidden") is True
            assert not errs, errs[:3]
            br.close()
    finally:
        srv.should_exit = True


def _load_dicts():
    src = (STATIC / "js" / "i18n.js").read_text(encoding="utf-8")
    m = re.search(r"var DICTS = (\{.*?\n\});", src, re.S)
    assert m, "DICTS not found"
    return json.loads(m.group(1))


def test_i18n_v058_keys_parity_and_placeholders():
    d = _load_dicts()
    keys = set(d["en"].keys())
    ph = re.compile(r"\{(\w+)\}")
    for lang, table in d.items():
        assert set(table.keys()) == keys, lang
        for k in ("palette.selectedHex", "palette.selectedTransparent"):
            assert isinstance(table[k], str) and table[k].strip(), (lang, k)
            assert set(ph.findall(table[k])) == set(ph.findall(d["en"][k])), (lang, k)
    assert set(ph.findall(d["en"]["palette.selectedHex"])) == {"idx", "hex"}
    assert set(ph.findall(d["en"]["palette.selectedTransparent"])) == {"idx"}
    assert "선택" in d["ko"]["palette.selectedHex"] and "투명" in d["ko"]["palette.selectedTransparent"]
    assert "#{idx}" in d["ja"]["palette.selectedHex"] and "#{idx}" in d["zh"]["palette.selectedHex"]


def test_static_ui_v058_hooks():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    assert 'id="palette-selected"' in html
    for needle in ("applyPickAt", "pickClick", "clearPick", "renderPaletteSelected",
                   "nearestPaletteIndex", "pickCanvas", "pickedIdx",
                   "palette.selectedHex", "palette.selectedTransparent", '" picked"'):
        assert needle in js, needle
    assert ".swatch.picked" in css
    # no Korean literal in app.js outside comments
    for ln in js.splitlines():
        st = ln.strip()
        if st.startswith("//") or st.startswith("*") or st.startswith("/*"):
            continue
        assert not re.search(r"[\uac00-\ud7a3]", ln), ln[:120]


@pytest.mark.skipif(not CHROME.exists(), reason="no chromium")
def test_e2e_split_right_side_picks_left_side_ignored(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    srv, port, sec = _serve(tmp_path)
    f = tmp_path / "split.png"; f.write_bytes(_img())
    try:
        with pw.sync_playwright() as p:
            br, pg, errs = _open_studio(p, port, sec, [str(f)])
            _apply_grid(pg)
            pg.click("#view-modes button[data-view='split']")
            time.sleep(0.25)
            w = pg.evaluate("__gl.imgW")
            # click the orange dot centre (18,18): left of split (0.5*w) → ignored
            assert 18 < w * 0.5
            _click_img(pg, 18, 18)
            assert pg.evaluate("__gl.pickedIdx") is None
            # click on the right half: move the split to 0.1 so x=18 is on the After side
            pg.evaluate("__gl.splitRatio = 0.1")
            pg.click("#view-modes button[data-view='split']")
            time.sleep(0.1)
            pg.evaluate("__gl.splitRatio = 0.1; __gl.pickedIdx = null;")
            # force redraw by calling the view toggle twice
            pg.click("#view-modes button[data-view='after']")
            pg.click("#view-modes button[data-view='split']")
            time.sleep(0.2)
            _click_img(pg, 18, 18)
            assert pg.evaluate("__gl.pickedIdx") is not None
            assert not errs, errs[:3]
            br.close()
    finally:
        srv.should_exit = True
