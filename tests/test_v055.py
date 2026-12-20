"""v0.5.5 tests: A3 weight merge fix, A2 minority-feature preservation, A0 HITL suggestions.

* A3 — complete_linkage_merge receives each cluster's own accumulated weight.
* A2 — minority_ratio / minority_delta_e are implemented (spec §5.2): a small
  high-contrast feature inside a cell is kept as the cell representative; low
  contrast noise is ignored.
* A0 — watermark / double-background / reflection are *suggested* (never
  auto-removed), applied only by an explicit API call, undoable, ignorable per
  frame, isolated per frame and invalidating the frame's A0 cache.
"""

from __future__ import annotations

import base64
import io
import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = {"origin": "http://127.0.0.1:8787"}
STATIC = ROOT / "gridlock" / "server" / "static"


# ---------------------------------------------------------------------------
# A3 — complete_linkage_merge weight matching
# ---------------------------------------------------------------------------

def test_complete_linkage_merge_uses_cluster_accumulated_weights():
    """Two clusters close enough to merge: the heavier one wins the colour."""
    from gridlock.palette import complete_linkage_merge

    heavy = np.array([0.30, 0.02, 0.01])
    light_colour = np.array([0.315, 0.01, 0.005])   # distance ~0.018 < 0.03
    centers = np.array([heavy, light_colour])
    weights = np.array([900.0, 3.0])
    merged, _ = complete_linkage_merge(centers, weights, threshold=0.03)
    assert merged.shape == (1, 3)
    # weighted mean is 99.7% the heavy cluster's colour
    assert np.allclose(merged[0], heavy, atol=1e-4)
    # and if the weights were reversed (heavy = light colour) the other wins
    merged2, _ = complete_linkage_merge(centers, np.array([3.0, 900.0]), threshold=0.03)
    assert np.allclose(merged2[0], light_colour, atol=1e-4)


def test_build_palette_passes_actual_cluster_weights(monkeypatch):
    """build_palette hands complete_linkage_merge weights that sum to u_ws total."""
    import gridlock.palette as P

    seen = {}
    real = P.complete_linkage_merge

    def spy(centers, weights, threshold=0.03):
        seen["weights"] = np.array(weights, dtype=float)
        seen["centers"] = len(centers)
        return real(centers, weights, threshold=threshold)

    monkeypatch.setattr(P, "complete_linkage_merge", spy)
    rng = np.random.default_rng(3)
    pts = rng.random((60, 3))
    ws = rng.random(60) + 0.01
    P.build_palette(pts.reshape(6, 10, 3), ws.reshape(6, 10), palette_size=8,
                    seed=42, use_ramp=False)
    assert "weights" in seen
    # u_ws is the quantised-duplicate compressed weight list; its total equals the input total
    assert abs(float(seen["weights"].sum()) - float(ws.sum())) < 1e-6
    assert len(seen["weights"]) == seen["centers"]


# ---------------------------------------------------------------------------
# A2 — minority-feature preservation
# ---------------------------------------------------------------------------

def _cell_rgba(pupil=True, contrast=1.0, size=8, block=4):
    """One cell: flat blue with a block×block highlight at the top-left corner.

    block=4 in an 8×8 cell is a 25% minority (inside the 15~45% spec window).
    """
    rgba = np.zeros((size, size, 4), dtype=np.uint8)
    rgba[..., :3] = (40, 60, 120)
    rgba[..., 3] = 255
    if pupil:
        hi = (255, 255, 255) if contrast >= 1.0 else (60, 78, 130)
        rgba[0:block, 0:block, :3] = hi
    return rgba


def _white_cell(size=8):
    rgba = np.zeros((size, size, 4), dtype=np.uint8)
    rgba[..., :3] = (255, 255, 255)
    rgba[..., 3] = 255
    return rgba


def test_minority_high_contrast_feature_is_kept():
    """A 2x2 high-contrast pupil in an 8x8 cell becomes the cell representative."""
    from gridlock.color_arr import rgb8_to_oklab_arr
    from gridlock.sampler import sample_cells

    rgba = np.zeros((16, 16, 4), dtype=np.uint8)
    cell = _cell_rgba(pupil=True)      # blue cell with a 4×4 white block (25%)
    plain = _cell_rgba(pupil=False)
    rgba[:8, :8] = cell
    rgba[:8, 8:] = _white_cell()       # 8-neighbour observes the same white
    rgba[8:, :8] = plain
    rgba[8:, 8:] = plain
    fg = np.ones((16, 16), dtype=bool)
    s = sample_cells(rgba, fg, [0, 8, 16], [0, 8, 16], minority_ratio=[0.15, 0.45],
                     minority_delta_e=0.25)
    assert s.minority_adopted == 1
    # the representative of the top-left cell is the white centroid, not the blue mean
    white_lab = rgb8_to_oklab_arr(np.array([[255, 255, 255]], dtype=np.uint8))[0]
    blue_lab = rgb8_to_oklab_arr(np.array([[40, 60, 120]], dtype=np.uint8))[0]
    d_white = float(np.sqrt(((s.ok[0, 0] - white_lab) ** 2).sum()))
    d_blue = float(np.sqrt(((s.ok[0, 0] - blue_lab) ** 2).sum()))
    assert d_white < d_blue
    # without the feature the same cell is the plain mean
    s0 = sample_cells(rgba, fg, [0, 8, 16], [0, 8, 16])
    assert s0.minority_adopted == 0


def test_minority_low_contrast_noise_is_ignored():
    """A deviation whose ΔE is below minority_delta_e is not adopted."""
    from gridlock.sampler import sample_cells

    rgba = np.zeros((16, 16, 4), dtype=np.uint8)
    rgba[:8, :8] = _cell_rgba(pupil=False)
    rgba[:8, 8:] = _cell_rgba(pupil=False)
    rgba[8:, :8] = _cell_rgba(pupil=False)
    rgba[8:, 8:] = _cell_rgba(pupil=False)
    rgba[0:4, 0:4, :3] = (55, 75, 132)       # 25% block, low contrast (ΔE < 0.25)
    rgba[:8, 8:] = _white_cell()             # a neighbour that would satisfy the 0.08 test
    fg = np.ones((16, 16), dtype=bool)
    s = sample_cells(rgba, fg, [0, 8, 16], [0, 8, 16], minority_ratio=[0.15, 0.45],
                     minority_delta_e=0.25)
    assert s.minority_adopted == 0
    # the representative stays the plain area-weighted mean
    plain = sample_cells(rgba, fg, [0, 8, 16], [0, 8, 16])
    assert np.allclose(s.ok, plain.ok)


def test_minority_off_by_default_and_clean_cells_untouched():
    """No minority_ratio → the sampler is the v0.5.0 mean-only path (no change)."""
    from gridlock.bench.generator import build_originals, corrupt
    from gridlock.pipeline import run_stage_a

    o = [x for x in build_originals() if x.name == "character_32_275" and x.split == "calibration"][0]
    im, _ = corrupt(o, "clean_nearest", k=6, seed=7)
    rgba = np.asarray(im.convert("RGBA")).copy()
    r_on = run_stage_a(rgba, palette_size=16)
    r_off = run_stage_a(rgba, palette_size=16, params={"minority_ratio": None})
    # clean nearest has no minority cells, so no cell is adopted and digests match
    assert r_on.sample.minority_adopted == 0
    assert r_on.report.semantic_digest == r_off.report.semantic_digest


def test_minority_strip_path_matches_prefix_path(monkeypatch):
    """The large-input streaming branch computes the same minority adoption."""
    import gridlock.sampler as S
    from gridlock.bench.generator import build_originals, corrupt
    from gridlock.pipeline import run_stage_a

    o = [x for x in build_originals() if x.name == "tile_32_411" and x.split == "calibration"][0]
    im, _ = corrupt(o, "bicubic", k=6, seed=7)
    rgba = np.asarray(im.convert("RGBA")).copy()
    a = run_stage_a(rgba, palette_size=16)

    real = S._PREFIX_MAX_PIXELS
    monkeypatch.setattr(S, "_PREFIX_MAX_PIXELS", 0)
    b = run_stage_a(rgba, palette_size=16)
    monkeypatch.setattr(S, "_PREFIX_MAX_PIXELS", real)
    assert a.sample.minority_adopted == b.sample.minority_adopted
    assert np.allclose(a.sample.ok, b.sample.ok, atol=1e-6)
    assert np.allclose(a.sample.var, b.sample.var, atol=1e-6)
    assert a.report.semantic_digest == b.report.semantic_digest


# ---------------------------------------------------------------------------
# A0 HITL — detection (never auto-applied)
# ---------------------------------------------------------------------------

def _character_rgba(name="character_16_020"):
    from gridlock.bench.generator import build_originals, corrupt

    o = [x for x in build_originals() if x.name == name][0]
    im, _ = corrupt(o, "clean_nearest", k=6, seed=7)
    return np.asarray(im.convert("RGBA")).copy()


def _watermark_arr():
    arr = _character_rgba()
    h, w = arr.shape[:2]
    # 8x8 px detached mark in the bottom-right corner (well under 3% of fg)
    arr[h - 10:h - 2, w - 10:w - 2, :3] = 250
    arr[h - 10:h - 2, w - 10:w - 2, 3] = 255
    return arr


def _double_bg_arr():
    from gridlock.bench.generator import build_originals, original_to_array

    o = [x for x in build_originals() if x.name == "character_32_275"][0]
    base = original_to_array(o)
    k = 6
    big = np.kron(base, np.ones((k, k, 1), dtype=np.uint8))
    H, W = big.shape[:2]
    canvas = np.zeros((H + 64, W + 64, 4), dtype=np.uint8)
    canvas[..., :3] = 200
    canvas[..., 3] = 255
    canvas[:16, :] = 255
    canvas[-16:, :] = 255
    canvas[:, :16] = 255
    canvas[:, -16:] = 255
    inner = canvas[32:32 + H, 32:32 + W]
    al = big[..., 3:4] / 255.0
    inner[..., :3] = (big[..., :3] * al + inner[..., :3] * (1 - al)).astype(np.uint8)
    inner[..., 3] = 255
    return canvas


def _reflection_arr():
    rgba = _character_rgba("character_32_275")
    hh, ww = rgba.shape[:2]
    refl = np.zeros_like(rgba)
    refl[:, :, :3] = rgba[::-1, :, :3]
    refl[:, :, 3] = (rgba[::-1, :, 3] * 0.35).astype(np.uint8)
    comp = np.full((hh * 2 + 12, ww, 4), 255, dtype=np.uint8)
    al = rgba[..., 3:4] / 255.0
    comp[0:hh, :, :3] = (rgba[..., :3] * al + comp[0:hh, :, :3] * (1 - al)).astype(np.uint8)
    rstart = hh + 4
    r_al = refl[..., 3:4] / 255.0
    seg = comp[rstart:rstart + hh]
    seg[..., :3] = (refl[..., :3] * r_al + seg[..., :3] * (1 - r_al)).astype(np.uint8)
    comp[rstart:rstart + hh] = seg
    return comp


def test_detect_three_suggestion_kinds():
    from gridlock.preprocess import detect_a0_suggestions, step_a0

    wm_arr = _watermark_arr()
    a0 = step_a0(wm_arr)
    su = detect_a0_suggestions(wm_arr, a0)
    kinds = [s["kind"] for s in su]
    assert "corner_watermark" in kinds
    wm = [s for s in su if s["kind"] == "corner_watermark"][0]
    assert wm["pixels"] > 0 and wm["mask"].shape == a0.fg.shape
    # detection never changes the foreground mask itself
    from gridlock.preprocess import step_a0 as real_step

    a0_again = real_step(wm_arr)
    assert np.array_equal(a0.fg, a0_again.fg)

    db_arr = _double_bg_arr()
    a0b = step_a0(db_arr)
    sub = [s for s in detect_a0_suggestions(db_arr, a0b) if s["kind"] == "double_background"]
    assert sub, "double background not detected"
    assert sub[0]["pixels"] > 1000

    rf_arr = _reflection_arr()
    a0c = step_a0(rf_arr)
    subr = [s for s in detect_a0_suggestions(rf_arr, a0c) if s["kind"] == "floor_reflection"]
    assert subr, "floor reflection not detected"
    assert subr[0]["symmetry"] >= 0.55 and subr[0]["contrast_ratio"] < 0.85


def test_clean_images_get_no_suggestions():
    from gridlock.preprocess import detect_a0_suggestions, step_a0

    for name in ("character_16_020", "tile_16_156"):
        arr = _character_rgba(name)
        a0 = step_a0(arr)
        assert detect_a0_suggestions(arr, a0) == []


# ---------------------------------------------------------------------------
# A0 HITL — Studio API (apply / ignore / undo / frame isolation / cache key)
# ---------------------------------------------------------------------------

def _client(tmp_path, pid="v55"):
    from fastapi.testclient import TestClient
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, STATIC)
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=ORIGIN)
    c.post("/api/projects", json={"id": pid}, headers=ORIGIN)
    return c, app


def _png_bytes(arr):
    from PIL import Image

    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


def _idx_of(j):
    return np.frombuffer(base64.b64decode(j["idx_b64"]), dtype=np.uint8).reshape(
        j["size"][1], j["size"][0])


def test_hitl_suggestion_is_not_auto_applied_and_apply_undo_roundtrip(tmp_path):
    c, _app = _client(tmp_path)
    r = c.post("/api/projects/v55/image?x=1", content=_png_bytes(_watermark_arr()),
               headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200, r.text
    j = r.json()
    kinds = [s["kind"] for s in j.get("a0_suggestions", [])]
    assert "corner_watermark" in kinds
    assert j.get("hitl_undo") == 0
    # nothing was removed by the upload itself: the suggestion carries a mask,
    # the payload does not include raw masks
    assert all("mask" not in s for s in j["a0_suggestions"])
    before = _idx_of(j)

    r = c.post("/api/projects/v55/frames/0/a0-suggestions/apply",
               json={"kind": "corner_watermark"}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    j2 = r.json()
    assert j2["hitl_undo"] == 1
    assert "corner_watermark" in j2.get("hitl_applied", [])
    assert all(s["kind"] != "corner_watermark" for s in j2.get("a0_suggestions", []))

    r = c.post("/api/projects/v55/frames/0/a0-suggestions/undo", json={}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    j3 = r.json()
    assert j3["hitl_undo"] == 0
    assert "corner_watermark" in [s["kind"] for s in j3.get("a0_suggestions", [])]
    assert np.array_equal(_idx_of(j3), before)


def test_hitl_apply_changes_result_on_reflection_case(tmp_path):
    """Applying the reflection removes the mirrored lower half from the result."""
    c, _app = _client(tmp_path)
    r = c.post("/api/projects/v55/image?x=1", content=_png_bytes(_reflection_arr()),
               headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200, r.text
    j = r.json()
    kinds = [s["kind"] for s in j["a0_suggestions"]]
    assert "floor_reflection" in kinds
    idx0_before = _idx_of(j)
    r = c.post("/api/projects/v55/frames/0/a0-suggestions/apply",
               json={"kind": "floor_reflection"}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    j2 = r.json()
    idx_after = _idx_of(j2)
    # the reflection mask removed foreground → more transparent cells than before
    assert (idx_after == 0).mean() > (idx0_before == 0).mean()
    r = c.post("/api/projects/v55/frames/0/a0-suggestions/undo", json={}, headers=ORIGIN)
    assert np.array_equal(_idx_of(r.json()), idx0_before)


def test_hitl_ignore_is_remembered_across_parameter_changes(tmp_path):
    c, _app = _client(tmp_path)
    r = c.post("/api/projects/v55/image?x=1", content=_png_bytes(_watermark_arr()),
               headers={**ORIGIN, "content-type": "image/png"})
    j = r.json()
    assert any(s["kind"] == "corner_watermark" for s in j["a0_suggestions"])

    r = c.post("/api/projects/v55/frames/0/a0-suggestions/ignore",
               json={"kind": "corner_watermark"}, headers=ORIGIN)
    assert r.status_code == 200 and "corner_watermark" in r.json()["ignored"]

    # a later preview with other parameters does not show the ignored suggestion again
    for body in ({"frame_id": "0"},
                 {"frame_id": "0", "phase_dx": 0.2},
                 {"frame_id": "0", "palette_size": 8, "orphan_max_delta_e": 0.3}):
        r = c.post("/api/projects/v55/stage-a/preview", json=body, headers=ORIGIN)
        assert r.status_code == 200, r.text
        kinds = [s["kind"] for s in r.json().get("a0_suggestions", [])]
        assert "corner_watermark" not in kinds, body

    # the frame payload after switching back also hides it
    fp = c.get("/api/projects/v55/sheet/frames/0").json()
    assert "corner_watermark" not in [s["kind"] for s in fp.get("a0_suggestions", [])]


def test_hitl_state_is_isolated_per_frame_and_key_bumps(tmp_path):
    from gridlock.server import cache as cache_mod

    c, app_obj = _client(tmp_path)
    store = app_obj.state.store
    r = c.post("/api/projects/v55/image?x=1", content=_png_bytes(_watermark_arr()),
               headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200
    rev = r.json()["revision"]

    # add a second frame (same watermark image)
    r = c.post("/api/projects/v55/sheet/frames",
               files=[("files", ("w.png", _png_bytes(_watermark_arr()), "image/png"))],
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200, r.text
    fid = r.json()["added"][0]["fid"]

    key_before = cache_mod.frame_key(store, "v55", fid)
    r = c.post(f"/api/projects/v55/frames/{fid}/a0-suggestions/apply",
               json={"kind": "corner_watermark"}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    key_after = cache_mod.frame_key(store, "v55", fid)
    assert key_after["hitl_version"] != key_before["hitl_version"]
    # frame 0 is untouched
    key0 = cache_mod.frame_key(store, "v55", "0")
    assert key0["hitl_version"] == "none"

    j0 = c.get("/api/projects/v55/sheet/frames/0").json()
    jf = c.get(f"/api/projects/v55/sheet/frames/{fid}").json()
    assert j0.get("hitl_undo") == 0
    assert jf.get("hitl_undo") == 1
    assert any(s["kind"] == "corner_watermark" for s in j0.get("a0_suggestions", []))
    assert all(s["kind"] != "corner_watermark" for s in jf.get("a0_suggestions", []))


def test_hitl_undo_with_nothing_applied_conflicts(tmp_path):
    c, _app = _client(tmp_path)
    c.post("/api/projects/v55/image?x=1", content=_png_bytes(_character_rgba()),
           headers={**ORIGIN, "content-type": "image/png"})
    r = c.post("/api/projects/v55/frames/0/a0-suggestions/undo", json={}, headers=ORIGIN)
    assert r.status_code == 409


def test_hitl_apply_unknown_kind_rejected(tmp_path):
    c, _app = _client(tmp_path)
    c.post("/api/projects/v55/image?x=1", content=_png_bytes(_character_rgba()),
           headers={**ORIGIN, "content-type": "image/png"})
    r = c.post("/api/projects/v55/frames/0/a0-suggestions/apply",
               json={"kind": "not_a_kind"}, headers=ORIGIN)
    assert r.status_code == 400
    r = c.post("/api/projects/v55/frames/0/a0-suggestions/ignore",
               json={"kind": "not_a_kind"}, headers=ORIGIN)
    assert r.status_code == 400


def test_hitl_detection_cache_does_not_depend_on_preview_params(tmp_path):
    """a0_suggestions is based on the source-level A0, so parameter changes keep it."""
    c, _app = _client(tmp_path)
    r = c.post("/api/projects/v55/image?x=1", content=_png_bytes(_watermark_arr()),
               headers={**ORIGIN, "content-type": "image/png"})
    base = [s["kind"] for s in r.json().get("a0_suggestions", [])]
    assert "corner_watermark" in base
    for body in ({"frame_id": "0", "phase_dx": 0.15},
                 {"frame_id": "0", "palette_size": 8},
                 {"frame_id": "0", "mode": "pixelize", "target_size": 32}):
        r = c.post("/api/projects/v55/stage-a/preview", json=body, headers=ORIGIN)
        assert r.status_code == 200, r.text
        assert any(s["kind"] == "corner_watermark" for s in r.json().get("a0_suggestions", [])), body
