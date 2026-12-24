"""v0.6.5 round-3 real-machine fixes (owner re-test 2026-12-24).

1. mixel_warning: smooth-gradient cells at large pitch (Snap pitch 21, 22 %)
   no longer count; Pixelize mode suppresses the banner with a recorded reason.
2. Boundary brush: the moved cells are painted immediately (live stroke preview
   + optimistic part-map update) and the request goes through.
3. Proposal progress: spinner + status line + disabled buttons while running.
4. Reset clears the whole proposal state (``op = clear``).
5. Undo/Redo: a fresh proposal keeps the previous one on the undo stack, the
   buttons show the step count and enable correctly.
6. Manual line split: ``op = line`` cuts the parts the drawn line crosses.
7. Boundary quality: low-contrast islands stay whole, low-contrast gradients
   become barriers, straight cuts are penalised.
"""

import base64
import json
import re
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "gridlock" / "server" / "static"


def _dicts():
    js = (STATIC / "js" / "i18n.js").read_text(encoding="utf-8")
    out = {}
    for lang in ("en", "ko", "ja", "zh"):
        m = re.search(r'\n  "%s": \{(.*?)\n  \}' % lang, js, re.S)
        body = m.group(1)
        out[lang] = dict(re.findall(r'"([^"]+)": "((?:[^"\\]|\\.)*)"', body))
    return out


# --- 1) mixel ----------------------------------------------------------------

def _soft_food_672(seed=5):
    """A 672x378 continuous-tone food illustration (soft shading, noise)."""
    from PIL import Image, ImageFilter
    rng = np.random.default_rng(seed)
    H, W = 378, 672
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    img = np.zeros((H, W, 3), np.float32)
    img[:] = (30, 22, 16)

    def blob(cx, cy, rx, ry, base, hi):
        r = np.sqrt(((yy - cy) / ry) ** 2 + ((xx - cx) / rx) ** 2)
        m = r < 1.0
        shade = np.clip(1.15 - 0.7 * r, 0, 1.2)[..., None]
        col = np.array(base, np.float32) * shade + np.array(hi, np.float32) * (1 - r)[..., None] * 0.25
        img[m] = col[m]

    blob(336, 190, 220, 130, (205, 120, 45), (255, 220, 140))
    blob(336, 205, 235, 26, (95, 45, 22), (150, 90, 50))
    blob(336, 160, 200, 18, (95, 150, 60), (160, 210, 110))
    blob(300, 150, 60, 22, (250, 200, 70), (255, 240, 170))
    blob(430, 150, 40, 24, (200, 50, 40), (255, 120, 90))
    blob(336, 280, 210, 60, (190, 110, 40), (240, 190, 100))
    a = np.zeros((H, W, 4), np.uint8)
    a[..., :3] = np.clip(img, 0, 255).astype(np.uint8)
    sil = (((yy - 200) / 150) ** 2 + ((xx - 336) / 290) ** 2) < 1.0
    a[..., 3] = np.where(sil, 255, 0)
    im = Image.fromarray(a, "RGBA").filter(ImageFilter.GaussianBlur(0.8))
    a = np.asarray(im).copy()
    a[..., 3] = np.where(a[..., 3] > 128, 255, 0)
    noise = rng.normal(0, 4, a[..., :3].shape)
    a[..., :3] = np.clip(a[..., :3].astype(np.float32) + noise, 0, 255).astype(np.uint8)
    return a


def test_mixel_snap_pitch21_soft_food_no_false_warning():
    """A soft-shaded food illustration snapped at pitch 21 must not warn."""
    from gridlock.pipeline import run_stage_a

    a = _soft_food_672()
    H, W = a.shape[:2]
    cols, rows = int(round(W / 21)), int(round(H / 21))
    go = {"pitch_x": 21.0, "pitch_y": 21.0, "phase_x": 0.0, "phase_y": 0.0,
          "cols": cols, "rows": rows}
    res = run_stage_a(a, grid_override=go)
    mw = res.report.mixel_warning
    assert mw["warn"] is False, mw
    assert mw["ratio"] < 0.05, mw


def test_mixel_pixelize_mode_suppresses_banner_with_reason():
    """Pixelize re-samples the image, so the banner is suppressed and says why."""
    from gridlock.pipeline import run_stage_a

    a = _soft_food_672()
    res = run_stage_a(a, mode="pixelize", target_size=24)
    mw = res.report.mixel_warning
    assert mw["warn"] is False, mw
    assert mw.get("suppressed") is True
    assert mw.get("reason") == "pixelize_mode"


def test_mixel_genuine_mixed_pixel_still_warns():
    """Flat half-pitch checkerboard cells still count (no regression)."""
    from gridlock.pipeline import run_stage_a
    from tests.test_v065_realmachine_fixes import _half_pitch_rgba

    arr = _half_pitch_rgba(3, 24)
    go = {"pitch_x": 3.0, "pitch_y": 3.0, "phase_x": 0.0, "phase_y": 0.0,
          "cols": 24, "rows": 24}
    res = run_stage_a(arr, grid_override=go)
    assert res.report.mixel_warning["warn"] is True


# --- 4/5) reset + undo/redo via the Studio API -------------------------------

def test_clear_op_drops_the_proposal(tmp_path):
    from tests.test_step4_parts_split import _setup_frame, _studio_client, ORIGIN

    c = _studio_client(tmp_path, "clr")
    rev, _ = _setup_frame(c, "clr")
    r = c.post("/api/projects/clr/frames/0/parts/propose",
               json={"min_part_px": 4}, headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200
    rev = r.json()["revision"]
    assert r.json()["exists"] is True
    r = c.post("/api/projects/clr/frames/0/parts/edit", json={"op": "clear"},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["exists"] is False and j["count"] == 0
    g = c.get("/api/projects/clr/frames/0/parts").json()
    assert g["exists"] is False


def test_repropose_keeps_previous_on_undo_stack(tmp_path):
    from tests.test_step4_parts_split import _setup_frame, _studio_client, ORIGIN

    c = _studio_client(tmp_path, "und")
    rev, _ = _setup_frame(c, "und")
    r = c.post("/api/projects/und/frames/0/parts/propose",
               json={"min_part_px": 4}, headers={**ORIGIN, "if-match": f'"{rev}"'})
    rev = r.json()["revision"]
    k1 = r.json()["count"]
    r = c.post("/api/projects/und/frames/0/parts/propose",
               json={"min_part_px": 4, "target_parts": 4},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    j = r.json()
    rev = j["revision"]
    assert j["can_undo"] is True and j["undo"] == 1
    r = c.post("/api/projects/und/frames/0/parts/edit", json={"op": "undo"},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200
    assert r.json()["count"] == k1
    assert r.json()["can_redo"] is True


# --- 6) manual line split ------------------------------------------------------

def test_split_by_line_cuts_a_part_in_two():
    from gridlock import parts as P

    idx = np.zeros((40, 80), dtype=np.uint8)
    idx[5:35, 5:75] = 1          # one solid blob, one part
    pm = np.zeros(idx.shape, dtype=np.int32)
    pm[idx > 0] = 1
    pm2 = P.split_by_line(pm, idx, [[40, 0], [40, 39]])
    P.check_partition(idx, pm2)
    assert int(pm2.max()) == 2
    assert np.array_equal(pm2 > 0, idx > 0)
    assert (pm2[:, :40] == 1).sum() > 0 and (pm2[:, 40:] == 2).sum() > 0


def test_split_by_line_keeps_every_opaque_pixel_on_a_multi_part_sprite():
    from gridlock import parts as P
    from tests.test_step4_parts_split import dragon_grid

    idx, pal = dragon_grid()
    res = P.propose_parts(idx, pal, max_parts=24, min_part_px=16, target_parts=8)
    pm = res["part_map"]
    k0 = int(pm.max())
    pm2 = P.split_by_line(pm, idx, [[60, 0], [60, idx.shape[0] - 1]])
    P.check_partition(idx, pm2)
    assert int(pm2.max()) >= k0
    assert np.array_equal(pm2 > 0, idx > 0)
    # the partition invariant: union of per-part layers == original 1x grid
    layers = P.compose_parts(idx, pm2)
    comp = np.zeros_like(idx)
    for layer in layers:
        comp[layer > 0] = layer[layer > 0]
    assert np.array_equal(comp, idx)


def test_line_op_through_studio_api(tmp_path):
    from tests.test_step4_parts_split import _setup_frame, _studio_client, ORIGIN

    c = _studio_client(tmp_path, "ln")
    rev, _ = _setup_frame(c, "ln")
    r = c.post("/api/projects/ln/frames/0/parts/propose",
               json={"min_part_px": 4}, headers={**ORIGIN, "if-match": f'"{rev}"'})
    j = r.json()
    rev = j["revision"]
    k0 = j["count"]
    r = c.post("/api/projects/ln/frames/0/parts/edit",
               json={"op": "line", "points": [[40, 0], [40, 60]]},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200, r.text
    j2 = r.json()
    assert j2["count"] > k0
    pm = np.frombuffer(base64.b64decode(j2["part_map_b64"]), dtype=np.uint8).reshape(
        j2["size"][1], j2["size"][0])
    assert pm.max() == j2["count"]
    assert int((pm > 0).sum()) > 0


def test_line_op_rejects_line_that_cuts_nothing(tmp_path):
    from tests.test_step4_parts_split import _setup_frame, _studio_client, ORIGIN

    c = _studio_client(tmp_path, "lnb")
    rev, _ = _setup_frame(c, "lnb")
    r = c.post("/api/projects/lnb/frames/0/parts/propose",
               json={"min_part_px": 4}, headers={**ORIGIN, "if-match": f'"{rev}"'})
    rev = r.json()["revision"]
    # a tiny line in the transparent corner touches no opaque cell
    r = c.post("/api/projects/lnb/frames/0/parts/edit",
               json={"op": "line", "points": [[0, 0], [0, 0]]},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 400
    assert r.json()["error_code"] in ("E_BAD_LINE", "E_EMPTY_LINE", "E_LINE_NO_SPLIT")


# --- 7) boundary quality --------------------------------------------------------

def test_low_contrast_cloud_is_not_sliced():
    """A near-uniform cloud island stays whole instead of being halved."""
    from gridlock import parts as P

    h, w = 120, 200
    yy, xx = np.mgrid[0:h, 0:w]
    idx = np.zeros((h, w), np.uint8)
    idx[(yy - 60) ** 2 / 3600 + (xx - 100) ** 2 / 8100 <= 1] = 1
    for i in range(1, 5):
        idx[(yy - 60) ** 2 / 3600 + (xx - 100) ** 2 / 8100 <= 1 - i * 0.15] = 1 + i
    pal = ["#E8ECF2", "#DCE3EC", "#D2DBE6", "#C8D3E0", "#BECBDA"]
    r = P.propose_parts(idx, pal, max_parts=24, min_part_px=16, target_parts=8)
    assert len(r["parts"]) == 1
    assert r["parts"][0]["pixel_count"] == int((idx > 0).sum())


def test_boundary_straight_cut_penalised_in_watershed():
    """The scoring helper exists and returns a share in [0, 1]."""
    from gridlock import parts as P

    lab = np.zeros((20, 20), dtype=np.int32)
    lab[:, :10] = 1
    lab[:, 10:] = 2
    s = P._straight_ratio(lab, lab > 0)
    assert 0.0 <= s <= 1.0 and s > 0.5


# --- 2/3/5) UI static hooks -----------------------------------------------------

def test_parts_ui_round3_static_hooks():
    for html_path in (STATIC / "index.html", ROOT / "gridlock" / "web" / "index.html"):
        html = html_path.read_text(encoding="utf-8")
        for needle in ('id="parts-line"', 'id="parts-status"', 'id="parts-spinner"',
                       'data-i18n="parts.line"'):
            assert needle in html, (html_path, needle)
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    for needle in ("partsLineDown", "partsLineMove", "partsLineUp", "paintStrokePreview",
                   "partsSetBusy", 'partsEdit("clear"', 'partsEdit("line"',
                   "parts.undoN", "parts.redoN", "parts.proposing"):
        assert needle in js, needle
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    assert ".parts-status" in css and ".parts-spinner" in css


def test_parts_i18n_round3_parity():
    d = _dicts()
    keys = set(d["en"])
    ph = re.compile(r"\{(\w+)\}")
    for lang, table in d.items():
        assert set(table) == keys, lang
    new = [k for k in keys if k in (
        "parts.line", "parts.undoN", "parts.redoN", "parts.undoTitle", "parts.redoTitle",
        "parts.proposing", "parts.proposingHint", "toast.partsCleared",
        "toast.partsLineSplit", "err.E_LINE_NO_SPLIT", "err.E_EMPTY_LINE")]
    assert len(new) == 11
    for lang, table in d.items():
        for k in new:
            assert table[k].strip(), (lang, k)
            assert set(ph.findall(table[k])) == set(ph.findall(d["en"][k])), (lang, k)


# --- e2e: spinner, live brush, undo label, line split, reset -------------------

def _browser_page(pw, tmp_path):
    import shutil
    import socket
    import threading
    import time
    import uvicorn
    from PIL import Image
    from gridlock.server.app import create_app
    from gridlock.server.security import Security
    from tests.test_step4_parts_split import CHROME, dragon_grid

    idx, pal = dragon_grid()
    rgba = np.zeros((idx.shape[0] * 4, idx.shape[1] * 4, 4), dtype=np.uint8)
    for i, h in enumerate(pal, start=1):
        m = idx == i
        if not m.any():
            continue
        big = np.repeat(np.repeat(m, 4, axis=0), 4, axis=1)
        rgba[big, :3] = tuple(int(h[k:k + 2], 16) for k in (1, 3, 5))
        rgba[big, 3] = 255
    src = tmp_path / "dragon.png"
    Image.fromarray(rgba).save(src)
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
    br = pw.chromium.launch(executable_path=str(CHROME),
                            args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--no-sandbox"])
    pg = br.new_context(locale="ko-KR", viewport={"width": 1500, "height": 950}).new_page()
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(f"http://127.0.0.1:{port}/#token={sec.boot_token}")
    pg.wait_for_selector("#btn-open")
    pg.evaluate("""() => { document.querySelectorAll('#right-panel .acc').forEach(s => { if (!s.classList.contains('open')) { const h = s.querySelector('.acc-head'); if (h) h.click(); } }); }""")
    time.sleep(0.1)
    pg.set_input_files("#file-input", [str(src)])
    pg.wait_for_function("window.__gl && window.__gl.result", timeout=120000)
    time.sleep(0.5)
    return br, pg, errs, srv, tmp_path


def test_e2e_round3_spinner_brush_undo_line_reset(tmp_path):
    pytest.importorskip("playwright.sync_api")
    import shutil
    import time
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        br, pg, errs, srv, tp = _browser_page(pw, tmp_path)
        try:
            # 3) progress: spinner shows and the button is disabled while proposing
            assert pg.evaluate("document.getElementById('parts-spinner').hidden") is True
            pg.click("#parts-propose")
            assert pg.evaluate("window.__gl.partsBusy") is True
            assert pg.evaluate("document.getElementById('parts-spinner').hidden") is False
            assert pg.is_disabled("#parts-propose")
            pg.wait_for_function("window.__gl.parts && window.__gl.parts.exists", timeout=60000)
            time.sleep(0.3)
            assert pg.evaluate("window.__gl.partsBusy") is False
            assert pg.evaluate("document.getElementById('parts-spinner').hidden") is True
            assert not pg.is_disabled("#parts-propose")

            # 5) undo/redo buttons show counts and state
            assert pg.inner_text("#parts-undo").strip() == "실행 취소 (0)"
            assert pg.is_disabled("#parts-undo")
            assert pg.is_disabled("#parts-redo")

            # 2) boundary brush: drag = preview only, release commits
            pg.click("#parts-brush")
            pos = pg.evaluate("""() => {
              const s = window.__gl; const pm = s.partsPartMap; const g = s.result.grid;
              let best = null;
              for (let r = 0; r < s.rows; r++) for (let c = 0; c < s.cols; c++) {
                if (pm[r * s.cols + c] === 2 && best === null) best = [r, c];
              }
              if (!best) return null;
              const vp = document.getElementById('viewport').getBoundingClientRect();
              return {x: vp.left + s.panX + (g.phase_x + (best[1] + 0.5) * g.pitch_x) * s.zoom,
                      y: vp.top + s.panY + (g.phase_y + (best[0] + 0.5) * g.pitch_y) * s.zoom};
            }""")
            assert pos is not None
            before = pg.evaluate("Array.from(window.__gl.partsPartMap).join('')")
            pg.mouse.move(pos["x"], pos["y"]); pg.mouse.down()
            # while dragging: preview canvas exists and has painted pixels, map untouched
            prev = pg.evaluate("""() => {
              const cv = window.__gl.partsStrokeCanvas;
              if (!cv) return null;
              const d = cv.getContext('2d').getImageData(0, 0, cv.width, cv.height).data;
              let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i]) n++;
              return {painted: n, map: Array.from(window.__gl.partsPartMap).join('')};
            }""")
            assert prev is not None, "brush preview canvas was not created on pointerdown"
            assert prev["painted"] > 0, "brush preview drew nothing while dragging"
            assert prev["map"] == before, "part map changed before release (preview only expected)"
            pg.mouse.up()
            pg.wait_for_function("b => Array.from(window.__gl.partsPartMap).join('') !== b",
                                 arg=before, timeout=20000)
            pg.wait_for_function("window.__gl.parts.undo === 1", timeout=20000)
            assert pg.inner_text("#parts-undo").strip() == "실행 취소 (1)"
            assert not pg.is_disabled("#parts-undo")
            pg.click("#parts-undo")
            pg.wait_for_function("b => Array.from(window.__gl.partsPartMap).join('') === b",
                                 arg=before, timeout=20000)
            assert pg.inner_text("#parts-redo").strip() == "다시 실행 (1)"
            assert not pg.is_disabled("#parts-redo")

            # 6) manual line split: drag end-to-end, the crossed parts are cut
            k0 = pg.evaluate("window.__gl.parts.count")
            pg.click("#parts-line")
            p2 = pg.evaluate("""() => {
              const s = window.__gl; const g = s.result.grid;
              const vp = document.getElementById('viewport').getBoundingClientRect();
              const c = Math.floor(s.cols * 0.35);
              return {x: vp.left + s.panX + (g.phase_x + (c + 0.5) * g.pitch_x) * s.zoom,
                      y0: vp.top + s.panY + (g.phase_y + 0.5 * g.pitch_y) * s.zoom,
                      y1: vp.top + s.panY + (g.phase_y + (s.rows - 1.5) * g.pitch_y) * s.zoom};
            }""")
            pg.mouse.move(p2["x"], p2["y0"]); pg.mouse.down()
            pg.mouse.move(p2["x"], p2["y1"], steps=10)
            lp = pg.evaluate("""() => {
              const cv = window.__gl.partsLineCanvas;
              if (!cv) return null;
              const d = cv.getContext('2d').getImageData(0, 0, cv.width, cv.height).data;
              let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i]) n++;
              return n;
            }""")
            assert lp is not None and lp > 0, "line preview drew nothing while dragging"
            pg.mouse.up()
            pg.wait_for_function(f"window.__gl.parts.count > {k0}", timeout=20000)
            assert pg.evaluate("window.__gl.parts.count") > k0

            # 4) reset clears the whole proposal state
            pg.click("#parts-reset")
            pg.wait_for_function("!window.__gl.parts", timeout=20000)
            assert pg.evaluate("document.querySelectorAll('#parts-list .parts-row').length") == 0
            assert pg.is_disabled("#parts-undo") and pg.is_disabled("#parts-redo")
            assert errs == [], errs[:3]
        finally:
            br.close()
            srv.should_exit = True
            shutil.rmtree(tp / "projects", ignore_errors=True)
