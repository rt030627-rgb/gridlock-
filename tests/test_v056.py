"""v0.5.6 tests: high-resolution Snap → auto-Pixelize UX, the Snap retry
escape hatch, banner i18n parity, bit-identical output on the optimised
pipeline, and the progress creep.

* ``resolve_upload_mode`` — max(w, h) > 1024 in Snap mode switches to Pixelize
  at once; the target size is the given slider value (default 64); ``force_snap``
  keeps Snap with its 6 s budget; <= 1024 is untouched (boundary 1024 vs 1025).
* ``POST /image`` and ``POST /sheet/frames`` report ``auto_pixelized = {w, h,
  target_size}`` and persist it on the frame (banner after frame switch).
* The optimised Stage A (v0.5.6) keeps the exact v0.5.5 output on a 448x252
  high-detail input (semantic digest + palette).
"""

from __future__ import annotations

import io
import json
import re
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = {"origin": "http://127.0.0.1:8787"}
STATIC = ROOT / "gridlock" / "server" / "static"

# v0.5.5 digest of the deterministic 448x252-cell (1344x756 px) high-detail input
DIGEST_448x252 = "4b107b0961e09f7dcffa818dacd75d6fe4932f64081d34d35388180ead406ef6"


def _client(tmp_path, pid="v56"):
    from fastapi.testclient import TestClient
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, STATIC)
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=ORIGIN)
    c.post("/api/projects", json={"id": pid}, headers=ORIGIN)
    return c


def _png(w, h):
    from PIL import Image

    arr = np.zeros((h, w, 4), dtype=np.uint8)
    arr[..., :3] = 250
    arr[..., 3] = 255
    arr[h // 4:3 * h // 4, w // 4:3 * w // 4, :3] = (40, 90, 200)
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


def _high_detail_cells(w=448, h=252, seed=7, pitch=3):
    """Deterministic illustration-like RGBA: w x h cells upscaled by ``pitch``."""
    rng = np.random.default_rng(seed)
    g = np.zeros((h, w, 3), np.float64)
    yy, xx = np.mgrid[0:h, 0:w]
    r = np.sqrt(((xx - w / 2) / (w * 0.42)) ** 2 + ((yy - h / 2) / (h * 0.48)) ** 2)
    fg = r <= np.quantile(r.ravel(), 0.28)
    g[..., 0] = xx / w * 255
    g[..., 1] = yy / h * 255
    g[..., 2] = (xx + yy) / (w + h) * 255
    for _ in range(400):
        x0 = int(rng.integers(0, w - 8)); y0 = int(rng.integers(0, h - 8))
        pw = int(rng.integers(2, 10)); ph = int(rng.integers(2, 10))
        g[y0:y0 + ph, x0:x0 + pw] = rng.integers(0, 256, 3)
    g += rng.normal(0, 6, g.shape)
    cells = np.clip(g, 0, 255).astype(np.uint8)
    cells[~fg] = 245
    rgb = np.repeat(np.repeat(cells, pitch, axis=0), pitch, axis=1)
    out = np.zeros((h * pitch, w * pitch, 4), dtype=np.uint8)
    out[..., :3] = rgb
    out[..., 3] = 255
    return out


# --- 1) resolve_upload_mode boundary -----------------------------------------

def test_resolve_upload_mode_boundary_1024_vs_1025():
    from gridlock.cancel import resolve_upload_mode

    # <= 1024: Snap untouched, explicit target kept as given
    assert resolve_upload_mode("snap", 1024, 1024, 16) == ("snap", 16, False)
    assert resolve_upload_mode("snap", 1024, 512, None) == ("snap", None, False)
    assert resolve_upload_mode("snap", 512, 1024, 48) == ("snap", 48, False)
    # > 1024: auto Pixelize, slider value kept, default 64 when none
    assert resolve_upload_mode("snap", 1025, 512, 32) == ("pixelize", 32, True)
    assert resolve_upload_mode("snap", 512, 1025, None) == ("pixelize", 64, True)
    assert resolve_upload_mode("snap", 1500, 900, None) == ("pixelize", 64, True)
    # target clamps to 2..1024
    assert resolve_upload_mode("snap", 2000, 2000, 4096) == ("pixelize", 1024, True)
    assert resolve_upload_mode("snap", 2000, 2000, 1) == ("pixelize", 2, True)
    # explicit pixelize is never "auto"
    assert resolve_upload_mode("pixelize", 2000, 2000, 64) == ("pixelize", 64, False)
    # force_snap (the Studio "Retry with Snap" button) keeps Snap + its budget
    m, ts, auto = resolve_upload_mode("snap", 1500, 900, 64, force_snap=True)
    assert (m, ts, auto) == ("snap", 64, False)


# --- 2) upload API: auto Pixelize + metadata ---------------------------------

def test_upload_high_res_snap_auto_pixelize_with_slider_target(tmp_path):
    c = _client(tmp_path, "auto1")
    r = c.post("/api/projects/auto1/image?mode=snap&target_size=32",
               content=_png(1500, 900), headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["auto_pixelized"] == {"w": 1500, "h": 900, "target_size": 32}
    assert j["params"]["mode"] == "pixelize"
    assert j["params"]["target_size"] == 32
    assert j["size"] == [32, 19]          # 1500x900 aspect, long edge = 32
    st = c.get("/api/projects/auto1/stage-a").json()
    assert st["auto_pixelized"] == {"w": 1500, "h": 900, "target_size": 32}


def test_upload_high_res_snap_defaults_to_64(tmp_path):
    c = _client(tmp_path, "auto2")
    r = c.post("/api/projects/auto2/image?mode=snap",
               content=_png(1300, 800), headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["auto_pixelized"]["target_size"] == 64
    assert j["size"] == [64, 39]
    assert j["params"]["mode"] == "pixelize"


def test_upload_at_1024_stays_snap_and_has_no_auto_meta(tmp_path):
    c = _client(tmp_path, "b1024")
    r = c.post("/api/projects/b1024/image?mode=snap&target_size=16",
               content=_png(1024, 512), headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j.get("auto_pixelized") is None
    assert j["params"].get("mode") != "pixelize"
    st = c.get("/api/projects/b1024/stage-a").json()
    assert st.get("auto_pixelized") is None


def test_upload_just_over_1024_auto_pixelizes(tmp_path):
    c = _client(tmp_path, "b1025")
    r = c.post("/api/projects/b1025/image?mode=snap&target_size=16",
               content=_png(1025, 512), headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["auto_pixelized"] == {"w": 1025, "h": 512, "target_size": 16}
    assert j["params"]["mode"] == "pixelize"
    assert j["size"] == [16, 8]


def test_upload_force_snap_keeps_snap_budget_path(monkeypatch, tmp_path):
    """force_snap=1 (Snap retry button) runs Snap and its 6 s budget guard."""
    from gridlock.cancel import BudgetExceeded
    from gridlock.server import studio as studio_mod

    seen = {}

    def fake_recover(rgba, fg, **kw):
        seen["budget"] = kw.get("time_budget_s")
        raise BudgetExceeded("snap_a1_budget_exceeded")

    monkeypatch.setattr(studio_mod, "recover_grid", fake_recover)
    c = _client(tmp_path, "fsnap")
    r = c.post("/api/projects/fsnap/image?mode=snap&target_size=32&force_snap=1",
               content=_png(1500, 900), headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 400
    assert r.json()["error_code"] == "E_HIGH_RES_SNAP"
    assert seen["budget"] == 6.0


# --- 3) frame add: auto Pixelize + persisted meta ----------------------------

def test_add_frames_high_res_auto_pixelize_and_frame_payload(tmp_path):
    c = _client(tmp_path, "add1")
    r = c.post("/api/projects/add1/image", content=_png(64, 64),
               headers={**ORIGIN, "content-type": "image/png"})
    rev = r.json()["revision"]
    r = c.post("/api/projects/add1/sheet/frames?mode=snap",
               files=[("files", ("big.png", _png(1200, 600), "image/png"))],
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200, r.text
    added = r.json()["added"][0]
    assert added["auto_pixelized"] == {"w": 1200, "h": 600, "target_size": 64}
    assert (added["cols"], added["rows"]) == (64, 32)
    fid = added["fid"]
    fr = c.get(f"/api/projects/add1/sheet/frames/{fid}").json()
    assert fr["auto_pixelized"] == {"w": 1200, "h": 600, "target_size": 64}
    assert fr["params"]["mode"] == "pixelize" and fr["params"]["target_size"] == 64
    # meta.json remembers it too (state rebuilt from meta keeps the banner)
    meta = json.loads((tmp_path / "projects" / "add1" / "sheet" / "frames" / fid
                       / "meta.json").read_text(encoding="utf-8"))
    assert meta["auto_pixelized"]["w"] == 1200
    assert meta["mode"] == "pixelize"


def test_add_frames_small_stays_snap_without_auto_meta(tmp_path):
    c = _client(tmp_path, "add2")
    r = c.post("/api/projects/add2/image", content=_png(64, 64),
               headers={**ORIGIN, "content-type": "image/png"})
    rev = r.json()["revision"]
    r = c.post("/api/projects/add2/sheet/frames",
               files=[("files", ("small.png", _png(120, 80), "image/png"))],
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200, r.text
    added = r.json()["added"][0]
    assert added.get("auto_pixelized") is None
    fr = c.get(f"/api/projects/add2/sheet/frames/{added['fid']}").json()
    assert fr.get("auto_pixelized") is None
    assert fr["params"].get("mode") != "pixelize"


def test_add_frames_force_snap_keeps_snap_budget_path(monkeypatch, tmp_path):
    from gridlock.cancel import BudgetExceeded
    from gridlock.server import sheet as sheet_mod

    seen = {}

    def fake_compute(rgba, *, palette_lock=None, cancel_event=None,
                     mode="snap", target_size=None):
        seen["mode"] = mode
        raise BudgetExceeded("snap_a1_budget_exceeded")

    c = _client(tmp_path, "add3")
    r = c.post("/api/projects/add3/image", content=_png(64, 64),
               headers={**ORIGIN, "content-type": "image/png"})
    rev = r.json()["revision"]
    monkeypatch.setattr(sheet_mod, "compute_frame_result", fake_compute)
    r = c.post("/api/projects/add3/sheet/frames?mode=snap&force_snap=1",
               files=[("files", ("big.png", _png(1200, 600), "image/png"))],
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 400
    assert r.json()["error_code"] == "E_HIGH_RES_SNAP"
    assert seen["mode"] == "snap"


# --- 4) i18n parity (4 languages) + static UI hooks --------------------------

def _load_dicts():
    src = (STATIC / "js" / "i18n.js").read_text(encoding="utf-8")
    start = src.index("var DICTS = ") + len("var DICTS = ")
    end = src.index(";\n  function detectLang")
    return json.loads(src[start:end])


def test_i18n_new_banner_keys_parity_and_placeholders():
    d = _load_dicts()
    keys = set(d["en"].keys())
    ph = re.compile(r"\{(\w+)\}")
    for lang, table in d.items():
        assert set(table.keys()) == keys, lang
        for k in ("autoPz.text", "autoPz.retrySnap", "autoPz.dismiss"):
            assert isinstance(table[k], str) and table[k].strip(), (lang, k)
            assert set(ph.findall(table[k])) == set(ph.findall(d["en"][k])), (lang, k)
    assert set(ph.findall(d["en"]["autoPz.text"])) == {"w", "h"}
    assert "{w}" in d["ko"]["autoPz.text"] and "{h}" in d["ko"]["autoPz.text"]
    assert "고해상도" in d["ko"]["autoPz.text"] and "Pixelize" in d["ko"]["autoPz.text"]
    assert d["ko"]["autoPz.retrySnap"] == "Snap으로 재시도"


def test_static_ui_auto_pixelize_banner_hooks():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    for needle in ('id="auto-pixelize-banner"', 'id="auto-pixelize-text"',
                   'id="auto-pixelize-retry"', 'id="auto-pixelize-dismiss"'):
        assert needle in html, needle
    for needle in ("showAutoPzBanner", "renderAutoPzBanner", "hideAutoPzBanner",
                   "retryAutoPzWithSnap", 'data-i18n="autoPz.retrySnap"'):
        assert needle in (js if needle != 'data-i18n="autoPz.retrySnap"' else html), needle
    assert "force_snap=1" in js
    assert ".banner.autopz" in css
    # no Korean literal in app.js
    for ln in js.splitlines():
        st = ln.strip()
        if st.startswith("//") or st.startswith("*"):
            continue
        assert not re.search(r"[\uac00-\ud7a3]", ln), ln[:120]


# --- 5) optimised pipeline keeps the exact v0.5.5 output ---------------------

def test_high_detail_448x252_output_is_bit_identical_to_v055():
    from gridlock.pipeline import run_stage_a

    rgba = _high_detail_cells()
    res = run_stage_a(rgba, palette_size=16)
    assert res.idx.shape == (252, 448)
    assert res.report.semantic_digest == DIGEST_448x252
    assert res.report.palette_hex == [
        "#A0B2A4", "#984679", "#B06695", "#BDEA69", "#6E415D", "#5AA573", "#ED50CE",
        "#73C48E", "#3734EE", "#B827C6", "#556058", "#B18CA4", "#826E7A", "#518260",
        "#81938B", "#253B73"]


def test_pixelize_stage_a_skips_grid_recovery(monkeypatch):
    """Pixelize mode builds the grid from pixelize_dims (no recover_grid call)."""
    import gridlock.pipeline as pl

    calls = {"n": 0}
    real = pl.recover_grid

    def spy(*a, **kw):
        calls["n"] += 1
        return real(*a, **kw)

    monkeypatch.setattr(pl, "recover_grid", spy)
    arr = np.full((300, 500, 4), 255, dtype=np.uint8)
    arr[50:250, 100:400, :3] = (200, 40, 40)
    res = pl.run_stage_a(arr, mode="pixelize", target_size=32, palette_size=8)
    assert calls["n"] == 0
    assert res.grid.cols == 32 and res.grid.rows == 19
    assert res.grid.phase_x == 0.0 and res.grid.score_dp == 0.0


# --- 6) progress creep stays inside the step --------------------------------

def test_progress_creep_stays_below_next_step(monkeypatch):
    from gridlock.server import progress as pg

    pg.reset_progress_for_tests()
    pg.set_progress("pc", "a1")
    j = pg.get_progress("pc")
    assert j["pct"] == 45 and j["active"] is True
    # pretend a1 started 100 s ago: the creep stops one % below the next step (60)
    import time as _t

    real_time = _t.time
    monkeypatch.setattr(pg.time, "time", lambda: real_time() + 100.0)
    j2 = pg.get_progress("pc")
    assert 45 < j2["pct"] <= 59, j2
    # done is never crept
    pg.set_progress("pc", "done")
    j3 = pg.get_progress("pc")
    assert j3["pct"] == 100 and j3["active"] is False
    pg.reset_progress_for_tests()
