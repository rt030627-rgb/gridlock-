"""Step 3 ComfyUI node fixes (branch ``test/comfyui-node-fixes``).

Covers the three owner-approved additions to ``GridLockNormalize``:

* ``bg_model="corner" | "gradient"`` + ``bg_tolerance`` (default corner 0.06
  is the unchanged ``step_a0`` path; gradient is a bilinear corner-field
  background model + OKLab ΔE flood fill).
* ``remove_corner_watermark`` (default False — no detection at all; True
  removes only the detected corner blob from the foreground and records
  ``watermark`` in ``info_json``; never removes anything automatically).
* optional ``mask`` (MASK) input — 3-channel image: ``alpha = 255*(1-mask)``;
  4-channel image keeps its own alpha; alpha wins over ``bg_remove="off"``;
  ``alpha_source`` recorded in ``info_json``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _sprite(cols=16, rows=16, k=4, bg=(30, 120, 220)):
    """3-channel RGB float sprite (ComfyUI IMAGE without alpha)."""
    cells = np.zeros((rows, cols, 3), dtype=np.uint8)
    cells[...] = bg
    cells[2:rows - 2, 2:cols - 2] = (245, 245, 245)
    cells[4:8, 4:8] = (230, 140, 20)
    cells[9:13, 9:13] = (40, 90, 200)
    rgb = np.repeat(np.repeat(cells, k, axis=0), k, axis=1)
    return rgb.astype(np.float32) / 255.0


def _sprite_rgba(cols=16, rows=16, k=4, bg=(30, 120, 220)):
    cells = np.zeros((rows, cols, 4), dtype=np.uint8)
    cells[..., :3] = bg
    cells[..., 3] = 255
    cells[2:rows - 2, 2:cols - 2, :3] = (245, 245, 245)
    cells[4:8, 4:8, :3] = (230, 140, 20)
    cells[9:13, 9:13, :3] = (40, 90, 200)
    rgba = np.repeat(np.repeat(cells, k, axis=0), k, axis=1)
    return rgba.astype(np.float32) / 255.0


def _norm():
    from gridlock.comfyui.nodes import GridLockNormalize

    return GridLockNormalize()


def _gradient_sprite(grad=30, w=96, h=72):
    cells = np.full((h // 3, w // 3, 3), (245, 245, 245), dtype=np.int16)
    cells[4:20, 5:27] = (40, 60, 120)
    cells[10:16, 10:22] = (220, 120, 40)
    g = np.linspace(0, grad, cells.shape[1], dtype=np.float64)[None, :, None]
    cells = (cells.astype(np.float64) - g).clip(0, 255).astype(np.uint8)
    rgb = np.repeat(np.repeat(cells, 3, axis=0), 3, axis=1)
    return rgb.astype(np.float32) / 255.0


# --- defaults unchanged ------------------------------------------------------

def test_defaults_identical_to_explicit_corner_defaults():
    img = _sprite()[None, ...]
    a = _norm().normalize(img, mode="snap")
    b = _norm().normalize(img, mode="snap", bg_model="corner", bg_tolerance=0.06,
                          remove_corner_watermark=False, mask=None)
    ia, ib = json.loads(a[3]), json.loads(b[3])
    assert np.array_equal(a[0], b[0]) and np.array_equal(a[1], b[1])
    assert a[2]["frames"][0]["idx"].tobytes() == b[2]["frames"][0]["idx"].tobytes()
    assert ia["transparent_ratio"] == ib["transparent_ratio"]
    assert ia["palette_count"] == ib["palette_count"]
    assert ia["bg_model"] == "corner" and ia["bg_tolerance"] == 0.06
    assert ia["alpha_source"] == "none"
    assert ia["watermark"] == {"enabled": False, "detected": False, "removed": False, "status": "disabled"}
    assert b[2]["frames"][0]["alpha_source"] == "none"


def test_default_path_matches_core_step_a0_result():
    """The default node output equals a direct core run_stage_a with step_a0."""
    from gridlock.pipeline import run_stage_a
    from gridlock.preprocess import step_a0

    img = _sprite()[None, ...]
    _, _, bundle, _ = _norm().normalize(img, mode="snap")
    rgb = (img[0] * 255.0 + 0.5).astype(np.uint8)
    rgba = np.dstack([rgb, np.full(rgb.shape[:2], 255, np.uint8)])
    a0 = step_a0(rgba, tau_bg=0.06, alpha_threshold=13)
    res = run_stage_a(rgba, a0_result=a0, mode="snap")
    assert bundle["frames"][0]["idx"].tobytes() == res.idx.tobytes()
    assert bundle["frames"][0]["palette_hex"] == list(res.palette.hexes)


def test_input_types_has_new_widgets_and_optional_mask():
    it = _norm().INPUT_TYPES()
    assert it["required"]["bg_model"][0] == ["corner", "gradient"]
    assert it["required"]["bg_model"][1]["default"] == "corner"
    assert it["required"]["bg_tolerance"][1]["default"] == 0.06
    assert it["required"]["remove_corner_watermark"][1]["default"] is False
    assert list(it["optional"]) == ["mask"]
    assert it["optional"]["mask"][0] == "MASK"


def test_bad_new_args_rejected():
    img = _sprite()[None, ...]
    with pytest.raises(ValueError):
        _norm().normalize(img, bg_model="bogus")
    with pytest.raises(ValueError):
        _norm().normalize(img, bg_tolerance=0.0)
    with pytest.raises(ValueError):
        _norm().normalize(img, bg_tolerance=2.0)


# --- gradient background model ----------------------------------------------

def test_gradient_bg_model_removes_gradient_backdrop():
    img = _gradient_sprite(grad=30)[None, ...]
    _, _, b_corner, i_corner = _norm().normalize(img, mode="snap", manual_pitch=3.0)
    _, _, b_grad, i_grad = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                             bg_model="gradient")
    ic, ig = json.loads(i_corner), json.loads(i_grad)
    # corner model leaves a gradient backdrop (needs_hitl / high foreground);
    # gradient model recovers the sprite foreground only
    assert ic["transparent_ratio"] < ig["transparent_ratio"]
    assert b_grad["frames"][0]["bg_mode"] == "gradient"
    assert ig["bg_model"] == "gradient"
    # the sprite's inner block survives (it is not background)
    idx = b_grad["frames"][0]["idx"]
    assert (idx > 0).any()
    fg = idx > 0
    assert 0.05 < fg.mean() < 0.95


def test_gradient_bg_tolerance_controls_passable_band():
    img = _gradient_sprite(grad=30)[None, ...]
    _, _, b_tight, i_tight = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                               bg_model="gradient", bg_tolerance=0.005)
    _, _, b_wide, i_wide = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                             bg_model="gradient", bg_tolerance=0.06)
    assert json.loads(i_wide)["transparent_ratio"] >= json.loads(i_tight)["transparent_ratio"]


# --- alpha preservation (mask input) ----------------------------------------

def test_mask_input_alpha_is_255_times_one_minus_mask_and_wins_over_bg_off():
    img = _sprite()[None, ...]                        # (1, 64, 64, 3) opaque
    h = w = 64
    mask = np.zeros((1, h, w), dtype=np.float32)
    mask[:, :, :4] = 1.0                              # left 4px transparent (1 cell)
    _, _, bundle, ij = _norm().normalize(img, mode="snap", mask=mask, bg_remove="off")
    info = json.loads(ij)
    assert info["alpha_source"] == "mask"
    assert bundle["frames"][0]["alpha_source"] == "mask"
    # 1 of 16 cell columns is transparent -> 1/16 = 0.0625
    assert info["transparent_ratio"] == pytest.approx(0.0625, abs=1e-4)
    assert bundle["frames"][0]["bg_mode"] == "alpha"


def test_transparent_png_with_mask_keeps_exact_transparent_ratio():
    """A 4-channel frame with its own alpha + a MASK connected keeps the frame alpha.

    The mask is all ones (it would erase everything if applied), so the test
    proves the image alpha wins and the transparent ratio is unchanged.
    """
    rgba = _sprite_rgba()[None, ...]
    # transparent border: 1 cell on every side of the 16x16 cell grid
    rgba[:, :4, :, 3] = 0.0
    rgba[:, -4:, :, 3] = 0.0
    rgba[:, :, :4, 3] = 0.0
    rgba[:, :, -4:, 3] = 0.0
    _, _, bundle, ij = _norm().normalize(rgba, mode="snap")
    _, _, bundle_m, ij_m = _norm().normalize(
        rgba, mode="snap", mask=np.ones(rgba.shape[:3], dtype=np.float32))
    info, info_m = json.loads(ij), json.loads(ij_m)
    assert info["alpha_source"] == "image" and info_m["alpha_source"] == "image"
    assert info_m["transparent_ratio"] == pytest.approx(info["transparent_ratio"], abs=1e-6)
    assert info_m["transparent_ratio"] > 0.15           # the alpha border really became transparent
    assert np.array_equal(bundle["frames"][0]["idx"], bundle_m["frames"][0]["idx"])
    # the same frame with the alpha removed (opaque RGB) and that mask becomes fully transparent
    rgb = rgba[..., :3]
    _, _, _, ij_rgb = _norm().normalize(rgb, mode="snap", bg_remove="off",
                                        mask=np.ones(rgb.shape[:3], dtype=np.float32))
    assert json.loads(ij_rgb)["transparent_ratio"] == pytest.approx(1.0, abs=1e-6)
    assert json.loads(ij_rgb)["alpha_source"] == "mask"


def test_mask_batch_mismatch_rejected():
    img = _sprite()[None, ...]
    mask = np.zeros((1, 64, 64), dtype=np.float32)
    with pytest.raises(ValueError):
        _norm().normalize(img, mode="snap", mask=np.zeros((1, 32, 32), dtype=np.float32))
    two = np.concatenate([img, img], axis=0)
    with pytest.raises(ValueError):
        _norm().normalize(two, mode="snap", mask=np.zeros((3, 64, 64), dtype=np.float32))
    # a single mask broadcasts to the batch
    _, _, b, ij = _norm().normalize(two, mode="snap", mask=mask)
    assert json.loads(ij)["frame_count"] == 2


# --- corner watermark toggle -------------------------------------------------

def _watermarked_sprite(with_blob=True):
    cells = np.zeros((16, 16, 4), dtype=np.uint8)
    cells[..., :3] = (30, 120, 220)
    cells[..., 3] = 255
    cells[3:12, 3:12, :3] = (245, 245, 245)
    cells[6:9, 6:9, :3] = (40, 90, 200)
    if with_blob:
        cells[0, 1, :3] = (10, 200, 10)     # one detached cell in the top-left corner
    rgba = np.repeat(np.repeat(cells, 4, axis=0), 4, axis=1)
    return rgba.astype(np.float32) / 255.0


def test_watermark_true_and_detected_removes_only_fg_blob_and_records_info():
    img = _watermarked_sprite(True)[None, ...]
    _, _, b0, i0 = _norm().normalize(img, mode="snap", remove_corner_watermark=False)
    _, _, b1, i1 = _norm().normalize(img, mode="snap", remove_corner_watermark=True)
    w0, w1 = json.loads(i0)["watermark"], json.loads(i1)["watermark"]
    assert w0 == {"enabled": False, "detected": False, "removed": False, "status": "disabled"}
    assert w1["enabled"] is True and w1["detected"] is True
    assert w1["removed"] is True and w1["status"] == "removed"
    assert w1["pixels"] == 16                       # the 4x4-px blob
    assert w1["bbox"] == [4, 0, 8, 4]
    assert 0.0 < w1["ratio"] < 0.03
    assert json.loads(i0)["transparent_ratio"] < json.loads(i1)["transparent_ratio"]
    assert b1["frames"][0]["watermark"]["removed"] is True
    # toggle False leaves the blob in the foreground mask (so the transparent
    # ratio is strictly smaller); toggle True dropped it before A1..A4
    r0, r1 = json.loads(i0)["transparent_ratio"], json.loads(i1)["transparent_ratio"]
    assert r1 - r0 > 0.03


def test_watermark_true_not_detected_is_noop():
    img = _watermarked_sprite(False)[None, ...]
    _, _, b0, i0 = _norm().normalize(img, mode="snap", remove_corner_watermark=False)
    _, _, b1, i1 = _norm().normalize(img, mode="snap", remove_corner_watermark=True)
    assert json.loads(i1)["watermark"] == {
        "enabled": True, "detected": False, "removed": False, "status": "not_detected"}
    assert json.loads(i0)["transparent_ratio"] == json.loads(i1)["transparent_ratio"]
    assert np.array_equal(b0["frames"][0]["idx"], b1["frames"][0]["idx"])


def test_watermark_false_skips_detection_entirely(monkeypatch):
    import gridlock.comfyui.nodes as nodes

    calls = []
    orig = nodes._detect_corner_watermark

    def spy(fg, *a, **k):
        calls.append(1)
        return orig(fg, *a, **k)

    monkeypatch.setattr(nodes, "_detect_corner_watermark", spy)
    img = _watermarked_sprite(True)[None, ...]
    _norm().normalize(img, mode="snap", remove_corner_watermark=False)
    assert calls == []
    _norm().normalize(img, mode="snap", remove_corner_watermark=True)
    assert len(calls) == 1


def test_watermark_true_not_detected_without_blob_keeps_original_fg(monkeypatch):
    """True + no blob: the detector ran but fg is unchanged."""
    import gridlock.comfyui.nodes as nodes

    seen = {}
    orig = nodes._detect_corner_watermark

    def spy(fg, *a, **k):
        r = orig(fg, *a, **k)
        seen["det"] = r
        return r

    monkeypatch.setattr(nodes, "_detect_corner_watermark", spy)
    img = _watermarked_sprite(False)[None, ...]
    _norm().normalize(img, mode="snap", remove_corner_watermark=True)
    assert seen["det"] is None
