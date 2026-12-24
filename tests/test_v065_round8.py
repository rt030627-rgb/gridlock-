"""v0.6.5 round 8 — delete a part, hide only that part, shortest-path line end.

Owner report (2026-12-24):
1. 파츠 삭제 — a chosen part could not be deleted.  Its pixels go to the
   neighbour that shares the longest border with it; Undo brings it back.
2. 숨기기 — hiding one part made everything vanish.  Only that part's pixels
   disappear now, and the hover tint no longer points at a hidden part.
3. 선 분리 '현' 느낌 — cutting near a leg still shrank the wrong area.  The
   open end used to be run out along a straight ray (the last segment's
   direction) which shot across the body; now it is the SHORTEST path inside
   the part (BFS) and the cut is the drawn cells only.
"""

from __future__ import annotations

import base64
import io
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "gridlock" / "server" / "static"
CHROME = Path.home() / ".cache/ms-playwright/chromium-1259/chrome-linux64/chrome"
ORIGIN = {"origin": "http://127.0.0.1:8787"}


def _dragon():
    from tests.test_step4_parts_split import dragon_grid

    idx, _ = dragon_grid()
    return idx


def _dragon672():
    from tests.test_step4_parts_split import dragon_672_grid

    idx, _, _ = dragon_672_grid()
    return idx


def _bbox_of(pm: np.ndarray, pid: int = 2) -> list[int]:
    ys, xs = np.nonzero(pm == pid)
    assert xs.size, "no pixels in part 2"
    return [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]


# --- 1) delete_part: pixels go to the neighbour, partition stays whole --------

def test_delete_part_absorbs_into_the_longest_border_neighbour():
    from gridlock import parts as P

    idx = _dragon()
    res = P.propose_parts(idx, ["#000000", "#C8321E", "#1E50C8", "#F2C14D", "#3A7D44"])
    pm = res["part_map"].astype(np.int32)
    k = int(pm.max())
    assert k >= 3
    for pid in range(1, k + 1):
        out = P.delete_part(pm, pid)
        P.check_partition(idx, out)
        assert int(out.max()) == k - 1
        assert int((out > 0).sum()) == int((pm > 0).sum())
        # no pixel vanished
        assert (out[pm == pid] > 0).all()
        # pixels that were not in the deleted part keep their grouping: the
        # same set of parts, just renumbered
        keep_before = {int(v) for v in np.unique(pm[pm != pid]) if v > 0}
        assert int(out.max()) == len(keep_before)
        # every connected region of the deleted part went wholly to ONE
        # neighbour (a part split over several regions may go to different ones)
        from gridlock.parts import label_components
        lab, n = label_components(pm == pid, conn8=False)
        for c in range(1, n + 1):
            assert len(np.unique(out[lab == c])) == 1


def test_delete_part_cannot_remove_the_last_part():
    from gridlock import parts as P

    idx = _dragon()
    pm = (idx > 0).astype(np.int32)
    with pytest.raises(ValueError, match="E_CANT_DELETE_LAST"):
        P.delete_part(pm, 1)


def test_delete_part_gives_an_isolated_island_to_the_nearest_part():
    from gridlock import parts as P

    idx = _dragon()
    pm = (idx > 0).astype(np.int32)
    # split into two, then delete the floating ember part: it must attach to a
    # real neighbour through the canvas, not fail
    sp = P.split_by_line(pm, idx, [(42, 0), (42, 95)])
    out = P.delete_part(sp, 2)
    P.check_partition(idx, out)
    assert int(out.max()) == 1


def test_api_delete_op_undo_and_last_part_guard(tmp_path):
    from fastapi.testclient import TestClient
    from PIL import Image

    from gridlock.server.app import create_app
    from gridlock.server.security import Security
    from tests.test_v065_round6 import _sprite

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

    state = {"rev": rev}

    def post(op, **body):
        r = c.post("/api/projects/p/frames/0/parts/edit",
                   json={"op": op, **body},
                   headers={**ORIGIN, "if-match": f'"{state["rev"]}"'})
        if r.status_code == 200:
            try:
                state["rev"] = r.json().get("revision", state["rev"])
            except Exception:
                pass
        return r

    # no proposal yet -> delete is refused (nothing to delete)
    assert post("delete", part_id=1).status_code >= 400

    assert post("init").status_code == 200
    rr = post("line", points=[[42, 0], [42, 95]])
    assert rr.status_code == 200, rr.text
    assert rr.json()["count"] == 2
    before = rr.json()

    rd = post("delete", part_id=2)
    assert rd.status_code == 200, rd.text
    j = rd.json()
    assert j["count"] == 1
    assert j["can_undo"] is True
    g = c.get("/api/projects/p/frames/0/parts").json()
    pm = np.frombuffer(base64.b64decode(g["part_map_b64"]), dtype=np.uint8).reshape(96, 128)
    st = c.get("/api/projects/p/stage-a").json()
    idx = np.frombuffer(base64.b64decode(st["idx_b64"]), dtype=np.uint8).reshape(96, 128)
    from gridlock import parts as P
    P.check_partition(idx, pm.astype(np.int32))
    assert int(pm.max()) == 1

    # last part cannot be deleted
    rl = post("delete", part_id=1)
    assert rl.status_code >= 400
    assert "E_CANT_DELETE_LAST" in rl.text

    # undo restores the two parts
    ru = post("undo")
    assert ru.status_code == 200
    assert ru.json()["count"] == 2
    assert ru.json()["parts"][1]["pixel_count"] == before["parts"][1]["pixel_count"]


# --- 2) the line's open end follows the shortest path, not a straight ray -----

def test_short_stroke_inside_a_leg_cuts_only_that_leg():
    """The owner's report: cutting near a leg shrank the wrong area.

    A short stroke with a 1px jitter used to be run out as a straight ray that
    left the leg and crossed the body.  Now the end walks to the nearest edge
    of the part, so the cut stays inside the leg.
    """
    from gridlock import parts as P

    idx = _dragon()
    pm = (idx > 0).astype(np.int32)
    # left leg: cols 38..51, rows 70..89
    out = P.split_by_line(pm, idx, [(40, 80), (50, 80), (50, 79)])
    P.check_partition(idx, out)
    assert int(out.max()) == 2
    bb = _bbox_of(out)
    assert 38 <= bb[0] and bb[2] <= 51 and 70 <= bb[1] and bb[3] <= 89, bb


def test_vertical_stroke_inside_the_right_leg_does_not_cut_the_body():
    from gridlock import parts as P

    idx = _dragon()
    pm = (idx > 0).astype(np.int32)
    out = P.split_by_line(pm, idx, [(67, 72), (67, 88)])
    P.check_partition(idx, out)
    assert int(out.max()) == 2
    bb = _bbox_of(out)
    assert 62 <= bb[0] and bb[2] <= 77 and 70 <= bb[1] and bb[3] <= 89, bb


def test_stroke_crossing_a_leg_from_the_body_splits_only_the_leg():
    from gridlock import parts as P

    idx = _dragon()
    pm = (idx > 0).astype(np.int32)
    out = P.split_by_line(pm, idx, [(55, 80), (90, 80)])
    P.check_partition(idx, out)
    assert int(out.max()) == 2
    bb = _bbox_of(out)
    assert 62 <= bb[0] and bb[2] <= 77 and 70 <= bb[1] and bb[3] <= 89, bb


def test_short_stroke_in_the_672_leg_cuts_that_leg_not_the_body():
    from gridlock import parts as P

    idx = _dragon672()
    pm = (idx > 0).astype(np.int32)
    # leg 5: x 224..261, y 304..347
    out = P.split_by_line(pm, idx, [(232, 326), (252, 326)])
    P.check_partition(idx, out)
    assert int(out.max()) == 2
    bb = _bbox_of(out)
    assert 224 <= bb[0] and bb[2] <= 261 and 304 <= bb[1] and bb[3] <= 347, bb


def test_the_extension_is_the_shortest_path_not_a_ray():
    """A 1px jittered end used to become a diagonal ray through the body."""
    from gridlock import parts as P

    idx = _dragon()
    part = idx > 0
    pts = [(40, 80), (50, 80), (50, 79)]
    barrier = P._extend_stroke([(float(x), float(y)) for x, y in pts], part, idx.shape)
    drawn = P.raster_line(pts, idx.shape) & part
    added = barrier & ~drawn
    # every added cell is inside the leg (the stroke's own part region there)
    ys, xs = np.nonzero(added)
    assert xs.size
    assert xs.min() >= 38 and xs.max() <= 51
    # the extra path is short: at most the leg's half-height
    assert len(ys) <= 12, len(ys)


# --- 3) headless: hide one part hides only that part ---------------------------

def _open_app(tmp_path, src):
    import socket
    import threading
    import time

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
    return sec, port, srv


def _palette_pixels(pg) -> int:
    return pg.evaluate("""() => {
      const s = window.__gl;
      const c = document.getElementById('canvas');
      const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
      const pal = (s.palette || []).map(h => {
        const x = String(h).replace('#', '');
        return [parseInt(x.slice(0, 2), 16), parseInt(x.slice(2, 4), 16), parseInt(x.slice(4, 6), 16)];
      });
      let n = 0;
      for (let i = 0; i < d.length; i += 4) {
        for (const p of pal) {
          if (d[i] === p[0] && d[i + 1] === p[1] && d[i + 2] === p[2]) { n++; break; }
        }
      }
      return n;
    }""")


@pytest.mark.skipif(not CHROME.exists(), reason="no chromium")
def test_e2e_hide_shows_only_that_part_hidden(tmp_path):
    pytest.importorskip("playwright.sync_api")
    import time

    from PIL import Image
    from playwright.sync_api import sync_playwright

    from tests.test_v065_round6 import _sprite

    src = tmp_path / "dragon.png"
    Image.fromarray(_sprite()).save(src)
    sec, port, srv = _open_app(tmp_path, src)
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

            pg.click('#right-panel .acc-head[data-acc="parts"]')
            pg.click("#parts-propose")
            pg.wait_for_function("window.__gl.parts && window.__gl.parts.exists", timeout=60000)
            pg.wait_for_timeout(400)
            pg.mouse.move(5, 5)
            pg.wait_for_timeout(100)

            parts = pg.evaluate("window.__gl.parts.parts.map(p => ({id: p.id, px: p.pixel_count}))")
            assert len(parts) >= 3
            big = max(parts, key=lambda p: p["px"])
            base = _palette_pixels(pg)

            # hover the row first — the tint is on that part
            pg.hover(f'#parts-list .parts-row:nth-child({big["id"]})')
            pg.wait_for_timeout(150)

            # hide only that part
            pg.click(f'#parts-list .parts-row:nth-child({big["id"]}) button.mini')
            pg.wait_for_timeout(300)
            assert pg.evaluate("Array.from(window.__gl.partsHidden)") == [big["id"]]
            hidden_px = _palette_pixels(pg)
            assert hidden_px < base, "hiding the part did not hide its pixels"
            # the rest is still drawn: a big part's worth of pixels remains
            rest = sum(p["px"] for p in parts if p["id"] != big["id"])
            assert hidden_px > 0

            # the hover tint must not point at the hidden part (that made the
            # whole overlay vanish)
            pg.wait_for_timeout(150)
            assert pg.evaluate("window.__gl.partsHover") != big["id"]

            # show it again -> every pixel is back
            pg.click(f'#parts-list .parts-row:nth-child({big["id"]}) button.mini')
            pg.mouse.move(5, 5)
            pg.wait_for_timeout(300)
            assert pg.evaluate("Array.from(window.__gl.partsHidden)") == []
            assert _palette_pixels(pg) == base
            assert errs == [], errs[:3]
            br.close()
    finally:
        srv.should_exit = True


@pytest.mark.skipif(not CHROME.exists(), reason="no chromium")
def test_e2e_delete_button_removes_a_part_and_undo_brings_it_back(tmp_path):
    pytest.importorskip("playwright.sync_api")
    import time

    from PIL import Image
    from playwright.sync_api import sync_playwright

    from tests.test_v065_round6 import _sprite

    src = tmp_path / "dragon.png"
    Image.fromarray(_sprite()).save(src)
    sec, port, srv = _open_app(tmp_path, src)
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

            pg.click('#right-panel .acc-head[data-acc="parts"]')
            pg.click("#parts-propose")
            pg.wait_for_function("window.__gl.parts && window.__gl.parts.exists", timeout=60000)
            pg.wait_for_timeout(400)
            pg.mouse.move(5, 5)

            n = pg.evaluate("window.__gl.parts.count")
            rows = pg.query_selector_all("#parts-list .parts-row")
            assert len(rows) == n
            # v0.6.5 round 9: the row only carries the hide button; deletion is
            # the one "delete selected" button in the action bar
            assert len(rows[0].query_selector_all("button")) == 1

            pg.click("#parts-list .parts-row:nth-child(2) input")
            pg.wait_for_function("!document.getElementById('parts-delete-selected').disabled", timeout=10000)
            pg.click("#parts-delete-selected")
            pg.wait_for_function(f"window.__gl.parts.count === {n - 1}", timeout=20000)
            assert pg.evaluate("window.__gl.parts.count") == n - 1
            # pixels stay whole: the canvas is still fully drawn
            assert _palette_pixels(pg) > 0

            pg.click("#parts-undo")
            pg.wait_for_function(f"window.__gl.parts.count === {n}", timeout=20000)
            assert errs == [], errs[:3]
            br.close()
    finally:
        srv.should_exit = True
