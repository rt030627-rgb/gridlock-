"""v0.6.5 round 4 — i18n key coverage, static no-store, brush/line preview,
corner-watermark scope with pre-apply pixel count."""

from __future__ import annotations

import io
import json
import re
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "gridlock" / "server" / "static"
ORIGIN = {"origin": "http://127.0.0.1:8787"}


def _dicts():
    src = (STATIC / "js" / "i18n.js").read_text(encoding="utf-8")
    m = re.search(r"var DICTS = (\{.*?\n\});", src, re.S)
    return json.loads(m.group(1))


# --- 1) every key the UI asks for exists in all 4 dictionaries ----------------

def test_every_i18n_key_referenced_by_ui_exists_in_all_languages():
    d = _dicts()
    keys = set(d["en"])
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    used = set(re.findall(r'\bt\(\s*"([^"]+)"', js))
    for rel in ("gridlock/server/static/index.html", "gridlock/web/index.html"):
        html = (ROOT / rel).read_text(encoding="utf-8")
        used |= set(re.findall(r'data-i18n(?:-title|-aria)?="([^"]+)"', html))
    used = {k for k in used if k not in ("err.", "step.")}  # dynamic prefixes
    missing = sorted(k for k in used if k not in keys)
    assert missing == [], missing
    for lang, table in d.items():
        assert set(table) == keys, lang
    for k in ("parts.proposing", "parts.undoN", "parts.redoN", "hitl.scopeOpt", "hitl.scopeTitle"):
        for lang in ("en", "ko", "ja", "zh"):
            assert d[lang][k].strip(), (lang, k)
            assert not d[lang][k].startswith(("parts.", "hitl.")), (lang, k)


def test_round3_keys_are_present_in_all_four_languages():
    d = _dicts()
    for k in ("parts.proposing", "parts.undoN", "parts.redoN", "parts.line"):
        vals = [d[l][k] for l in ("en", "ko", "ja", "zh")]
        assert all(v and v != k for v in vals), (k, vals)


# --- 2) static shell is served no-store (stale dictionary cannot linger) ------

def test_static_assets_served_no_store(tmp_path):
    from fastapi.testclient import TestClient
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, STATIC)
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    for path in ("/", "/js/app.js", "/js/i18n.js", "/styles.css"):
        r = c.get(path)
        assert r.status_code == 200, path
        assert "no-store" in (r.headers.get("cache-control") or ""), (path, r.headers.get("cache-control"))


# --- 3) brush preview is a preview; commit happens on release ----------------

def test_brush_preview_does_not_touch_part_map_until_release():
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    body = js.split("function partsBrushStroke")[1].split("function partsBrushDown")[0]
    assert "pm[k] = st.target" not in body, "brush must not mutate the map while dragging"
    up = js.split("function partsBrushUp")[1].split("function partsToggleBrush")[0]
    assert "pm[k] = st.target" in up
    assert "clearPartsPreviewCanvas" in up
    # preview canvases must be created on pointerdown (they used to be null)
    assert "partsStrokeCanvas();" in js.split("function partsBrushDown")[1][:400]
    assert "partsLineCanvas();" in js.split("function partsLineDown")[1][:300]
    # hover probe: cell under the brush cursor is outlined
    assert "partsHoverCell" in js and "strokeRect" in js


def test_line_preview_stays_until_server_answers_and_failure_keeps_reason():
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    up = js.split("function partsLineUp")[1].split("function partsToggleBrush")[0] if "function partsToggleBrush" in js.split("function partsLineUp")[1] else js.split("function partsLineUp")[1][:1600]
    assert 'partsEdit("line"' in up
    assert "clearPartsPreviewCanvas(state.partsLineCanvas)" in up
    # partsEdit surfaces the server's error_code via toast(errText) -> E_LINE_NO_SPLIT text
    assert "errText(" in js


# --- 4) corner watermark scope: options with exact pixel counts --------------

def _client(tmp_path, pid="wm"):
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


def _halo_watermark_arr():
    """Sprite on a margin with a corner mark + 2px halo ring (the real failure)."""
    from tests.test_step4_parts_split import dragon_grid

    idx, pal = dragon_grid()
    k = 6
    rgba = np.zeros((idx.shape[0] * k, idx.shape[1] * k, 4), dtype=np.uint8)
    for i, h in enumerate(pal, start=1):
        m = idx == i
        if not m.any():
            continue
        big = np.repeat(np.repeat(m, k, 0), k, 1)
        rgba[big, :3] = tuple(int(h[j:j + 2], 16) for j in (1, 3, 5))
        rgba[big, 3] = 255
    H, W = rgba.shape[:2]
    canvas = np.zeros((H + 80, W + 80, 4), np.uint8)
    canvas[40:40 + H, 40:40 + W] = rgba
    ch, cw = canvas.shape[:2]
    canvas[ch - 23:ch - 5, cw - 23:cw - 5, 3] = 255
    canvas[ch - 23:ch - 5, cw - 23:cw - 5, :3] = 225
    canvas[ch - 20:ch - 8, cw - 20:cw - 8, :3] = 250
    return canvas


def test_wm_suggestion_exposes_scope_options_with_pixel_counts(tmp_path):
    c = _client(tmp_path)
    r = c.post("/api/projects/wm/image?x=1", content=_png(_halo_watermark_arr()),
               headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200, r.text
    sug = [s for s in r.json().get("a0_suggestions", []) if s["kind"] == "corner_watermark"]
    assert sug, "corner watermark not detected"
    opts = sug[0].get("scope_options")
    assert opts and [o["scope"] for o in opts] == [0, 2, 4, 6]
    core = sug[0]["pixels"]
    assert opts[0]["pixels"] == core and opts[0]["added"] == 0
    pxs = [o["pixels"] for o in opts]
    assert pxs == sorted(pxs), pxs
    assert pxs[-1] > core, "growth steps added nothing"
    assert all(o["ratio"] >= 0 for o in opts)


def test_wm_apply_scope_removes_exactly_the_announced_pixels(tmp_path):
    c = _client(tmp_path)
    r = c.post("/api/projects/wm/image?x=1", content=_png(_halo_watermark_arr()),
               headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200
    sug = [s for s in r.json()["a0_suggestions"] if s["kind"] == "corner_watermark"][0]
    opt = [o for o in sug["scope_options"] if o["scope"] == 4][0]
    assert opt["pixels"] > sug["pixels"]

    r = c.post("/api/projects/wm/frames/0/a0-suggestions/apply",
               json={"kind": "corner_watermark", "scope": 4}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["hitl_undo"] == 1
    assert "corner_watermark" in j.get("hitl_applied", [])

    from gridlock.server import hitl as hitl_mod
    from gridlock.server.store import ProjectStore

    store = ProjectStore(tmp_path / "projects")
    entry = hitl_mod.load(store, "wm", "0")["undo"][-1]
    assert entry["pixels"] == opt["pixels"]
    assert entry.get("scope") == 4

    # undo restores the suggestion with the same option list
    u = c.post("/api/projects/wm/frames/0/a0-suggestions/undo", json={}, headers=ORIGIN)
    assert u.status_code == 200
    su = [s for s in u.json()["a0_suggestions"] if s["kind"] == "corner_watermark"][0]
    assert [o["scope"] for o in su["scope_options"]] == [0, 2, 4, 6]


def test_wm_apply_scope_zero_keeps_core_and_bad_scope_rejected(tmp_path):
    c = _client(tmp_path)
    c.post("/api/projects/wm/image?x=1", content=_png(_halo_watermark_arr()),
           headers={**ORIGIN, "content-type": "image/png"})
    bad = c.post("/api/projects/wm/frames/0/a0-suggestions/apply",
                 json={"kind": "corner_watermark", "scope": 99}, headers=ORIGIN)
    assert bad.status_code == 400
    ok = c.post("/api/projects/wm/frames/0/a0-suggestions/apply",
                json={"kind": "corner_watermark"}, headers=ORIGIN)
    assert ok.status_code == 200


def test_hitl_banner_has_scope_select_and_sends_scope():
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    assert 'className = "mini hitl-scope"' in js
    assert "scope_options" in js and "hitl.scopeOpt" in js
    assert "payload.scope = scope" in js
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    assert ".hitl-scope" in css
