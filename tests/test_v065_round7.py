"""v0.6.5 round 7 — the drawn stroke is the cut.

Owner report: at 3.5x zoom + panned, a line drawn across the dragon's face
split a flame piece instead.  Cause: the cut was decided by the straight chord
between the stroke's endpoints (the side test was a single line), so a curved
stroke cut somewhere else.  Now the stroke's own cells are the divider and each
side is decided by the whole stroke (even-odd test against the closed stroke).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "gridlock" / "server" / "static"
CHROME = Path.home() / ".cache/ms-playwright/chromium-1259/chrome-linux64/chrome"


def _dragon():
    from tests.test_step4_parts_split import dragon_grid

    idx, _ = dragon_grid()
    return idx


def _boundary_cells(pm: np.ndarray) -> np.ndarray:
    """Opaque cells with a 4-neighbour in another part."""
    out = np.zeros(pm.shape, dtype=bool)
    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        sh = np.roll(pm, (dy, dx), axis=(0, 1))
        diff = (pm > 0) & (sh > 0) & (sh != pm)
        out |= diff
    return out


def _cut_mask(pts, idx):
    """The stroke as the splitter uses it: drawn cells run out to the edge."""
    from gridlock import parts as P

    return P._extend_stroke([(float(x), float(y)) for x, y in pts], idx > 0, idx.shape)


def _near(mask: np.ndarray, radius: int = 2) -> np.ndarray:
    out = mask.copy()
    for _ in range(radius):
        out = out | np.roll(out, 1, 0) | np.roll(out, -1, 0) | np.roll(out, 1, 1) | np.roll(out, -1, 1)
    return out


# --- 1) a curved stroke cuts along the curve, not the chord ------------------

def test_curved_stroke_cuts_where_it_was_drawn():
    from gridlock import parts as P

    idx = _dragon()
    h, w = idx.shape
    pm = (idx > 0).astype(np.int32)
    # an arc: starts left, bows up through the middle, ends right
    pts = [[20, 62], [40, 50], [60, 44], [80, 50], [100, 62]]
    out = P.split_by_line(pm, idx, pts)
    P.check_partition(idx, out)
    assert int(out.max()) == 2
    stroke = _cut_mask(pts, idx)
    b = _boundary_cells(out)
    assert b.any()
    assert (_near(stroke, 3) | ~b).all(), "boundary wandered away from the drawn stroke"
    # the chord between the endpoints runs straight through row ~62 across the
    # whole width; the drawn arc is far above it in the middle.  Pixels that
    # only the chord would have separated must stay on one side.
    chord = P.raster_line([pts[0], pts[-1]], (h, w)) & (idx > 0)
    stray = b & ~_near(stroke, 3) & _near(chord, 1)
    assert not stray.any(), int(stray.sum())


def test_zigzag_stroke_cuts_along_the_zigzag():
    from gridlock import parts as P

    idx = _dragon()
    pm = (idx > 0).astype(np.int32)
    pts = [[30, 30], [45, 70], [60, 35], [75, 70], [90, 40]]
    out = P.split_by_line(pm, idx, pts)
    P.check_partition(idx, out)
    assert int(out.max()) == 2
    stroke = _cut_mask(pts, idx)
    b = _boundary_cells(out)
    assert (~b | _near(stroke, 3)).all()


def test_short_interior_stroke_is_run_out_to_the_edge():
    """A drag that starts and ends inside the shape still cuts it in two."""
    from gridlock import parts as P

    idx = _dragon()
    pm = (idx > 0).astype(np.int32)
    pts = [[30, 55], [45, 55]]          # both ends inside the body
    out = P.split_by_line(pm, idx, pts)
    P.check_partition(idx, out)
    assert int(out.max()) == 2
    stroke = _cut_mask(pts, idx)
    b = _boundary_cells(out)
    assert (~b | _near(stroke, 3)).all()


# --- 2) the same stroke drawn through the API (server side) ------------------

def test_api_line_cuts_along_a_curved_stroke(tmp_path):
    from fastapi.testclient import TestClient
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    import base64

    from tests.test_v065_round6 import _sprite

    from PIL import Image
    import io

    buf = io.BytesIO()
    Image.fromarray(_sprite()).save(buf, format="PNG")
    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, STATIC)
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    ORIGIN = {"origin": "http://127.0.0.1:8787"}
    c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=ORIGIN)
    c.post("/api/projects", json={"id": "p"}, headers=ORIGIN)
    r = c.post("/api/projects/p/image?x=1", content=buf.getvalue(),
               headers={**ORIGIN, "content-type": "image/png"})
    rev = r.json()["revision"]
    pts = [[20, 62], [40, 50], [60, 44], [80, 50], [100, 62]]
    rr = c.post("/api/projects/p/frames/0/parts/edit",
                json={"op": "line", "points": pts},
                headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert rr.status_code == 200, rr.text
    j = rr.json()
    assert j["count"] == 2
    g = c.get("/api/projects/p/frames/0/parts").json()
    pm = np.frombuffer(base64.b64decode(g["part_map_b64"]), dtype=np.uint8).reshape(96, 128)
    from gridlock import parts as P

    st = c.get("/api/projects/p/stage-a").json()
    idx = np.frombuffer(base64.b64decode(st["idx_b64"]), dtype=np.uint8).reshape(96, 128)
    P.check_partition(idx, pm)
    stroke = _cut_mask(pts, idx)
    b = _boundary_cells(pm.astype(np.int32))
    assert (~b | _near(stroke, 3)).all()


# --- 3) headless: pan + zoom, the stroke lands on the cells under the cursor -

@pytest.mark.skipif(not CHROME.exists(), reason="no chromium")
def test_e2e_panned_zoomed_stroke_splits_the_cells_it_crossed(tmp_path):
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
    from gridlock import parts as P
    from tests.test_v065_round6 import _sprite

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
            pg = br.new_context(locale="ko-KR", viewport={"width": 1400, "height": 900}).new_page()
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{port}/#token={sec.boot_token}")
            pg.wait_for_selector("#btn-open")
            pg.set_input_files("#file-input", [str(src)])
            pg.wait_for_function("window.__gl && window.__gl.result", timeout=120000)
            time.sleep(0.4)

            # zoom to 3.5x and pan (the sprite centre stays on screen), like
            # the owner's real session
            pg.evaluate("""() => {
              const s = window.__gl;
              const vp = document.getElementById('viewport').getBoundingClientRect();
              s.zoom = 3.5;
              s.panX = Math.round(vp.width / 2 - s.imgW * 3.5 / 2) + 40;
              s.panY = Math.round(vp.height / 2 - s.imgH * 3.5 / 2) - 30;
              const c = document.getElementById('canvas');
              c.style.transform = 'translate(' + s.panX + 'px,' + s.panY + 'px) scale(' + s.zoom + ')';
              document.getElementById('zoom-label').textContent = '3.5×';
            }""")
            pg.wait_for_timeout(150)
            assert pg.evaluate("window.__gl.zoom") == 3.5

            pg.click('#right-panel .acc-head[data-acc="parts"]')
            pg.click("#parts-line")
            pg.wait_for_function("window.__gl.partsPartMap !== null", timeout=20000)

            # screen position from the canvas' real on-screen rect — independent
            # of the panX/zoom variables the app uses for hit-testing
            def screen_of(c, r):
                return pg.evaluate("""([c, r]) => {
                  const s = window.__gl; const g = s.result.grid;
                  const cv = document.getElementById('canvas');
                  const rect = cv.getBoundingClientRect();
                  const ix = g.phase_x + (c + 0.5) * g.pitch_x;
                  const iy = g.phase_y + (r + 0.5) * g.pitch_y;
                  return [rect.left + ix * (rect.width / s.imgW),
                          rect.top + iy * (rect.height / s.imgH)];
                }""", [c, r])

            cells = [(30, 58), (40, 50), (50, 45), (60, 44), (70, 45), (80, 50), (90, 58)]
            pts = [screen_of(c, r) for c, r in cells]
            # the whole stroke must be inside the viewport for the drag to work
            vp = pg.evaluate("(() => { const r = document.getElementById('viewport').getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; })()")
            assert all(vp[0] < x < vp[2] and vp[1] < y < vp[3] for x, y in pts), (pts, vp)

            sent = {}
            def _grab(req):
                if "parts/edit" in req.url and (req.post_data or "").find('"line"') >= 0:
                    import json as _json
                    sent["pts"] = _json.loads(req.post_data)["points"]
            pg.on("request", _grab)
            pg.mouse.move(*pts[0]); pg.mouse.down()
            for p in pts[1:]:
                pg.mouse.move(*p, steps=6)
            pg.mouse.up()
            pg.wait_for_function("window.__gl.parts.count === 2", timeout=20000)
            assert sent.get("pts"), "no line request was sent"

            pm = np.array(pg.evaluate("Array.from(window.__gl.partsPartMap)"),
                          dtype=np.uint8).reshape(96, 128)
            opaque = (pm > 0).astype(np.uint8)
            P.check_partition(opaque, pm.astype(np.int32))
            idx = opaque
            # boundary sits on the stroke that was actually drawn on screen
            stroke = P._extend_stroke([(float(x), float(y)) for x, y in sent["pts"]], idx > 0, idx.shape)
            b = _boundary_cells(pm.astype(np.int32))
            assert b.any()
            assert (~b | _near(stroke, 4)).all(), int((b & ~_near(stroke, 4)).sum())
            # the boundary is a cut across the body at the drawn place, so both
            # sides exist above and below the stroke's middle
            assert pm[60, 50] != 0 and pm[35, 50] != 0
            assert errs == [], errs[:3]
            br.close()
    finally:
        srv.should_exit = True
        shutil.rmtree(tmp_path / "projects", ignore_errors=True)
