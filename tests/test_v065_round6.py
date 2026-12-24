"""v0.6.5 round 6 — line split is a divider (2 parts, accumulates), new-part
button on its own row, keyboard pan / cursor-anchored wheel zoom."""

from __future__ import annotations

import io
import re
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "gridlock" / "server" / "static"
WEB = ROOT / "gridlock" / "web"
ORIGIN = {"origin": "http://127.0.0.1:8787"}
CHROME = Path.home() / ".cache/ms-playwright/chromium-1259/chrome-linux64/chrome"


# --- 1) layout: "새 파츠" gets its own row -----------------------------------

def test_new_part_button_sits_on_its_own_row():
    for path in (STATIC / "index.html", WEB / "index.html"):
        html = path.read_text(encoding="utf-8")
        brush_row = html.split('id="parts-brush"')[0].rsplit('<div class="row">', 1)[1]
        assert 'id="parts-new-part"' not in brush_row.split('</div>')[0]
        after_brush = html.split('id="parts-brush-size"')[1]
        # the brush-size label closes its row before the new-part button
        row_end = after_brush.index("</div>")
        assert 'id="parts-new-part"' not in after_brush[:row_end]
        tail = after_brush[row_end:]
        assert 'id="parts-new-part"' in tail
        # new part + line split share the next row
        seg = tail[tail.index('id="parts-new-part"'):tail.index('id="parts-new-part"') + 400]
        assert 'id="parts-line"' in seg


# --- 2/4) line split: one cut -> 2 parts, cuts accumulate --------------------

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


def test_one_line_through_one_part_gives_exactly_two_parts():
    from gridlock import parts as P
    from tests.test_step4_parts_split import dragon_grid

    idx, _ = dragon_grid()
    h, w = idx.shape
    pm = (idx > 0).astype(np.int32)
    for pts in ([[w // 2, 0], [w // 2, h - 1]],
                [[0, h // 2], [w - 1, h // 2]],
                [[10, 5], [70, 60]]):
        out = P.split_by_line(pm, idx, pts)
        P.check_partition(idx, out)
        assert int(out.max()) == 2, (pts, int(out.max()))
        sizes = np.bincount(out.ravel())[1:]
        assert sizes.min() >= 8, (pts, sizes.tolist())
        assert np.array_equal(out > 0, idx > 0)


def test_line_cuts_accumulate_across_successive_lines():
    from gridlock import parts as P
    from tests.test_step4_parts_split import dragon_grid

    idx, _ = dragon_grid()
    h, w = idx.shape
    pm = (idx > 0).astype(np.int32)
    counts = []
    for col in (w // 2, w // 4, w * 3 // 4):
        pm = P.split_by_line(pm, idx, [[col, 0], [col, h - 1]])
        P.check_partition(idx, pm)
        counts.append(int(pm.max()))
    assert counts == [2, 3, 4], counts
    # every part is a real chunk of the sprite, none is a crumb
    sizes = np.bincount(pm.ravel())[1:]
    assert sizes.min() >= 8, sizes.tolist()


def test_line_that_only_nicks_a_part_changes_nothing():
    from gridlock import parts as P

    idx = np.zeros((30, 60), dtype=np.uint8)
    idx[5:25, 5:55] = 1
    idx[25:28, 5:7] = 1                    # a 6-px foot
    pm = (idx > 0).astype(np.int32)
    with pytest.raises(ValueError, match="E_EMPTY_LINE"):
        P.split_by_line(pm, idx, [[58, 0], [58, 29]])   # misses the sprite
    # a cut that would only leave a 6-px crumb below the fragment floor
    with pytest.raises(ValueError, match="E_LINE_NO_SPLIT"):
        P.split_by_line(pm, idx, [[0, 25], [59, 25]])
    # a real cut still works
    out = P.split_by_line(pm, idx, [[0, 15], [59, 15]])
    assert int(out.max()) == 2


def test_line_split_api_accumulates_and_keeps_names(tmp_path):
    from fastapi.testclient import TestClient
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    from PIL import Image

    buf = io.BytesIO()
    Image.fromarray(_sprite()).save(buf, format="PNG")
    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, STATIC)
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=ORIGIN)
    c.post("/api/projects", json={"id": "p"}, headers=ORIGIN)
    r = c.post("/api/projects/p/image?x=1", content=buf.getvalue(),
               headers={**ORIGIN, "content-type": "image/png"})
    rev = r.json()["revision"]
    cols, rows = r.json()["size"]

    def line(pts):
        nonlocal rev
        rr = c.post("/api/projects/p/frames/0/parts/edit",
                    json={"op": "line", "points": pts},
                    headers={**ORIGIN, "if-match": f'"{rev}"'})
        assert rr.status_code == 200, rr.text
        j = rr.json()
        rev = j["revision"]
        return j

    j = line([[cols // 2, 0], [cols // 2, rows - 1]])
    assert j["count"] == 2 and j["names"] == ["Part 1", "Part 2"]
    j = line([[cols // 4, 0], [cols // 4, rows - 1]])
    assert j["count"] == 3 and j["names"] == ["Part 1", "Part 2", "Part 3"]
    j = line([[cols * 3 // 4, 0], [cols * 3 // 4, rows - 1]])
    assert j["count"] == 4
    assert j["undo"] == 3
    assert all(p["pixel_count"] >= 8 for p in j["parts"])

    # undo walks the cuts back one at a time
    for want in (3, 2):
        rr = c.post("/api/projects/p/frames/0/parts/edit", json={"op": "undo"},
                    headers={**ORIGIN, "if-match": f'"{rev}"'})
        assert rr.status_code == 200
        j = rr.json(); rev = j["revision"]
        assert j["count"] == want


# --- 3) keyboard pan + cursor-anchored zoom ---------------------------------

def test_pan_and_zoom_handlers_exist():
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    assert "function panKeyDelta" in js and "function panBy" in js
    body = js.split("function panKeyDelta")[1][:900]
    for k in ('"arrowleft"', '"arrowright"', '"arrowup"', '"arrowdown"', '"a"', '"d"', '"w"', '"s"'):
        assert k in body, k
    assert "panKeyDelta(e.key" in js
    # wheel zoom is anchored at the cursor (zoomAt takes clientX/clientY)
    assert "zoomAt(e.deltaY < 0 ? 1.15 : 1 / 1.15, e.clientX, e.clientY)" in js
    zbody = js.split("function zoomAt")[1][:600]
    assert "cx - vp.left" in zbody and "cy - vp.top" in zbody


@pytest.mark.skipif(not CHROME.exists(), reason="no chromium")
def test_e2e_keyboard_pan_wheel_zoom_and_two_line_cuts(tmp_path):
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
            pg.set_input_files("#file-input", [str(src)])
            pg.wait_for_function("window.__gl && window.__gl.result", timeout=120000)
            time.sleep(0.4)

            # keyboard pan: arrows and WASD move the view
            x0, y0 = pg.evaluate("[window.__gl.panX, window.__gl.panY]")
            pg.keyboard.press("ArrowRight")
            pg.keyboard.press("ArrowDown")
            x1, y1 = pg.evaluate("[window.__gl.panX, window.__gl.panY]")
            assert x1 > x0 and y1 > y0, (x0, y0, x1, y1)
            pg.keyboard.press("a")
            pg.keyboard.press("w")
            x2, y2 = pg.evaluate("[window.__gl.panX, window.__gl.panY]")
            assert x2 < x1 and y2 < y1, (x1, y1, x2, y2)

            # wheel zoom keeps the pixel under the cursor fixed
            box = pg.evaluate("(() => { const r = document.getElementById('viewport').getBoundingClientRect(); return {x: r.left + r.width/2, y: r.top + r.height/2}; })()")
            cx, cy = box["x"] + 60, box["y"] - 40
            before = pg.evaluate("""([cx, cy]) => {
              const s = window.__gl; const vp = document.getElementById('viewport').getBoundingClientRect();
              return {ix: (cx - vp.left - s.panX) / s.zoom, iy: (cy - vp.top - s.panY) / s.zoom, z: s.zoom};
            }""", [cx, cy])
            pg.mouse.move(cx, cy)
            pg.mouse.wheel(0, -120)
            pg.wait_for_timeout(120)
            after = pg.evaluate("""([cx, cy]) => {
              const s = window.__gl; const vp = document.getElementById('viewport').getBoundingClientRect();
              return {ix: (cx - vp.left - s.panX) / s.zoom, iy: (cy - vp.top - s.panY) / s.zoom, z: s.zoom};
            }""", [cx, cy])
            assert after["z"] > before["z"], (before, after)
            assert abs(after["ix"] - before["ix"]) < 1.5 and abs(after["iy"] - before["iy"]) < 1.5, (before, after)

            # fit the view so the whole sprite is inside the viewport
            pg.keyboard.press("1")
            pg.wait_for_timeout(150)

            # two line cuts without any proposal: 1 -> 2 -> 3 parts
            pg.click('#right-panel .acc-head[data-acc="parts"]')
            pg.click("#parts-line")
            pg.wait_for_function("window.__gl.partsPartMap !== null", timeout=20000)
            assert pg.evaluate("window.__gl.parts.count") == 1

            def draw_line(frac):
                p = pg.evaluate("""(frac) => {
                  const s = window.__gl; const g = s.result.grid;
                  const vp = document.getElementById('viewport').getBoundingClientRect();
                  const c = Math.floor(s.cols * frac);
                  return {x: vp.left + s.panX + (g.phase_x + (c + 0.5) * g.pitch_x) * s.zoom,
                          y0: vp.top + s.panY + (g.phase_y + 0.5 * g.pitch_y) * s.zoom,
                          y1: vp.top + s.panY + (g.phase_y + (s.rows - 1.5) * g.pitch_y) * s.zoom};
                }""", frac)
                pg.mouse.move(p["x"], p["y0"]); pg.mouse.down()
                pg.mouse.move(p["x"], p["y1"], steps=12); pg.mouse.up()

            draw_line(0.5)
            pg.wait_for_function("window.__gl.parts.count === 2", timeout=20000)
            draw_line(0.25)
            pg.wait_for_function("window.__gl.parts.count === 3", timeout=20000)
            assert pg.evaluate("window.__gl.parts.count") == 3
            assert all(p["pixel_count"] >= 8 for p in pg.evaluate("window.__gl.parts.parts"))
            assert errs == [], errs[:3]
            br.close()
    finally:
        srv.should_exit = True
        shutil.rmtree(tmp_path / "projects", ignore_errors=True)
