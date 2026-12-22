"""Real-machine follow-ups for the ComfyUI node (branch ``test/comfyui-node-fixes``).

Two fixes driven by an owner 1344x756 reproduction (gradient/JPEG-noisy off-white
backdrop + bottom-right sparkle):

* ``bg_model="gradient"``: fixed ``bg_tolerance=0.06`` left background chunks on a
  noisy backdrop.  ``gradient_effective_tau`` now sizes the tolerance from the
  passable region's p99.9 residual (capped), clean backdrops stay at 0.06.
* ``remove_corner_watermark=True``: full-res detection gave up (n>64 speckles) and
  missed what the Studio found.  ``detect_corner_watermark_scaled`` mirrors the
  Studio ≤256 px detection + full-res component refinement; ``watermark``
  telemetry now carries enabled/detected/removed/status.
"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _fixture(w=672, h=378, seed=0, noise=5.0, q=88, vig=0.0, wm=True,
             touch=False, flat=False):
    """Downscaled 1344x756 analogue: gradient backdrop + blocky subject (+ sparkle)."""
    rng = np.random.default_rng(seed)
    yy = np.linspace(0, 1, h)[:, None, None]
    xx = np.linspace(0, 1, w)[None, :, None]
    t = 0.55 * yy + 0.45 * xx
    if flat:
        bg = np.full((h, w, 3), 238.0)
    else:
        bg = (np.array([240, 241, 243.])[None, None, :] * (1 - t)
              + np.array([214, 216, 220.])[None, None, :] * t)
    if vig:
        r = np.sqrt((xx - 0.5) ** 2 + (yy - 0.5) ** 2)
        bg = bg * (1 - vig * r ** 2)
    img = np.clip(bg + rng.normal(0, noise, (h, w, 3)), 0, 255)
    m = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(m)
    d.ellipse((190, 90, 450, 300), fill=255)
    d.rectangle((260, 250, 430, 330), fill=255)
    if touch:
        d.rectangle((0, 300, 250, h), fill=255)
    msk = np.asarray(m, dtype=bool)
    img[msk] = np.array([46, 72, 118.]) + rng.normal(0, 4, (int(msk.sum()), 3))
    img = np.clip(img, 0, 255)
    wmm = np.zeros((h, w), bool)
    if wm:
        wmi = Image.new("L", (w, h), 0)
        dw = ImageDraw.Draw(wmi)
        cx, cy, r = int(w * 0.94), int(h * 0.92), max(10, int(h * 0.055))
        dw.polygon([(cx, cy - r), (cx + r * 0.28, cy - r * 0.28), (cx + r, cy),
                    (cx + r * 0.28, cy + r * 0.28), (cx, cy + r),
                    (cx - r * 0.28, cy + r * 0.28), (cx - r, cy),
                    (cx - r * 0.28, cy - r * 0.28)], fill=255)
        dw.ellipse((cx - r * 0.38, cy - r * 0.38, cx + r * 0.38, cy + r * 0.38), fill=0)
        wmm = np.asarray(wmi, dtype=bool)
        img[wmm] = np.array([92, 128, 222.]) + rng.normal(0, 6, (int(wmm.sum()), 3))
        img = np.clip(img, 0, 255)
    im = Image.fromarray(img.astype(np.uint8), "RGB")
    if q:
        b = io.BytesIO()
        im.save(b, "JPEG", quality=q)
        b.seek(0)
        im = Image.open(b).convert("RGB")
    rgba = np.dstack([np.asarray(im), np.full((h, w), 255, np.uint8)])
    return rgba, msk, wmm


def _edge(msk):
    return msk & ~(np.roll(msk, 1, 0) & np.roll(msk, -1, 0)
                   & np.roll(msk, 1, 1) & np.roll(msk, -1, 1))


def _norm():
    from gridlock.comfyui.nodes import GridLockNormalize

    return GridLockNormalize()


# --- Issue 1: gradient tolerance --------------------------------------------

def test_gradient_adaptive_widens_on_noisy_backdrop_and_leaves_less_bg():
    from gridlock.preprocess import step_a0_gradient

    rgba, msk, _ = _fixture(noise=8, q=80, wm=False)
    fixed = step_a0_gradient(rgba, tau_bg=0.06, adaptive=False)
    adap = step_a0_gradient(rgba, tau_bg=0.06, adaptive=True)
    assert fixed.effective_tau == 0.06
    assert adap.effective_tau > 0.06
    left_fixed = int((fixed.fg & ~msk).sum())
    left_adap = int((adap.fg & ~msk).sum())
    assert left_fixed > 50
    assert left_adap < left_fixed / 2
    # boundary erosion stays within the fixed 0.10 tolerance's behaviour
    edge = _edge(msk)
    fixed10 = step_a0_gradient(rgba, tau_bg=0.10, adaptive=False)
    assert int((~adap.fg & edge).sum()) <= int((~fixed10.fg & edge).sum())


def test_gradient_adaptive_keeps_clean_backdrop_at_requested_tau():
    from gridlock.preprocess import step_a0_gradient

    for kw in (dict(noise=0, q=0, wm=False), dict(noise=0, q=0, wm=False, flat=True)):
        rgba, _, _ = _fixture(**kw)
        a0 = step_a0_gradient(rgba, tau_bg=0.06, adaptive=True)
        assert a0.effective_tau == 0.06


def test_gradient_adaptive_caps_and_guards_subject_touching_border():
    from gridlock.preprocess import step_a0_gradient

    rgba, _, _ = _fixture(noise=8, q=80, wm=False, touch=True)
    a0 = step_a0_gradient(rgba, tau_bg=0.06, adaptive=True)
    # border is foreground -> guard keeps the caller's tau (no over-erosion)
    assert a0.effective_tau == 0.06
    # an explicit tight tau is never widened past 3x (relative cap) or 0.12
    rgba2, _, _ = _fixture(noise=8, q=80, wm=False)
    a2 = step_a0_gradient(rgba2, tau_bg=0.02, adaptive=True)
    assert 0.02 <= a2.effective_tau <= 0.06


def test_gradient_effective_tau_reported_in_info_json_and_bundle():
    rgba, _, _ = _fixture(noise=8, q=80, wm=False)
    img = rgba[None, :, :, :3].astype(np.float32) / 255.0
    _, _, bundle, ij = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                         bg_model="gradient")
    info = json.loads(ij)
    assert info["bg_tolerance"] == 0.06
    assert info["bg_tolerance_effective"] > 0.06
    assert bundle["frames"][0]["effective_tau"] == info["bg_tolerance_effective"]
    # corner model leaves effective tau unset
    _, _, _, ij2 = _norm().normalize(img, mode="snap", manual_pitch=3.0)
    assert json.loads(ij2)["bg_tolerance_effective"] is None


def test_gradient_adaptive_does_not_eat_low_contrast_subject():
    from gridlock.preprocess import step_a0_gradient

    rgba, msk, _ = _fixture(noise=6, q=88, wm=False)
    rng = np.random.default_rng(0)
    arr = rgba.copy()
    arr[msk, :3] = np.clip(np.array([190, 195, 200])
                           + rng.normal(0, 3, (int(msk.sum()), 3)), 0, 255).astype(np.uint8)
    a0 = step_a0_gradient(arr, tau_bg=0.06, adaptive=True)
    eaten = int((~a0.fg & msk).sum())
    assert eaten < 0.01 * msk.sum()


# --- Issue 2: corner watermark detection ------------------------------------

def test_watermark_detected_on_noisy_gradient_backdrop_with_many_speckles():
    from gridlock.preprocess import step_a0_gradient, detect_corner_watermark_scaled

    rgba, msk, wmm = _fixture(noise=8, q=80, wm=True)
    a0 = step_a0_gradient(rgba, tau_bg=0.06, adaptive=True)
    det = detect_corner_watermark_scaled(a0.fg)
    assert det is not None
    assert int((det["mask"] & msk).sum()) == 0          # subject untouched
    assert int((det["mask"] & wmm).sum()) > 0.25 * int(wmm.sum())
    assert 0.0 < det["ratio"] < 0.03


def test_watermark_scaled_detector_returns_none_without_mark():
    from gridlock.preprocess import step_a0_gradient, detect_corner_watermark_scaled

    rgba, _, _ = _fixture(noise=8, q=80, wm=False)
    a0 = step_a0_gradient(rgba, tau_bg=0.06, adaptive=True)
    assert detect_corner_watermark_scaled(a0.fg) is None


def test_watermark_scaled_detector_no_false_positive_on_subject_touching_corner():
    from gridlock.preprocess import step_a0_gradient, detect_corner_watermark_scaled

    rgba, msk, _ = _fixture(noise=4, q=88, wm=False, touch=True)
    a0 = step_a0_gradient(rgba, tau_bg=0.06, adaptive=True)
    det = detect_corner_watermark_scaled(a0.fg)
    assert det is None or int((det["mask"] & msk).sum()) == 0


def test_node_removes_noisy_gradient_watermark_and_reports_telemetry():
    rgba, msk, wmm = _fixture(noise=8, q=80, wm=True)
    img = rgba[None, :, :, :3].astype(np.float32) / 255.0
    _, _, _, ij = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                    bg_model="gradient", remove_corner_watermark=True)
    wm = json.loads(ij)["watermark"]
    assert wm["enabled"] is True and wm["detected"] is True
    assert wm["removed"] is True and wm["status"] == "removed"
    assert wm["pixels"] > 0 and len(wm["bbox"]) == 4
    # toggle off -> disabled, no detection
    _, _, _, ij0 = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                     bg_model="gradient", remove_corner_watermark=False)
    w0 = json.loads(ij0)["watermark"]
    assert w0 == {"enabled": False, "detected": False, "removed": False,
                  "status": "disabled"}


def test_node_telemetry_distinguishes_not_detected_from_disabled():
    rgba, _, _ = _fixture(noise=8, q=80, wm=False)
    img = rgba[None, :, :, :3].astype(np.float32) / 255.0
    _, _, _, ij = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                    bg_model="gradient", remove_corner_watermark=True)
    assert json.loads(ij)["watermark"] == {
        "enabled": True, "detected": False, "removed": False, "status": "not_detected"}


# --- fragmented sparkle on a noisy backdrop (grow step) ----------------------

def _fixture_wm_color(wm_color, wm_r=30, noise=6.0, q=85, w=672, h=378):
    rgba, msk, wmm = _fixture(noise=noise, q=q, wm=True, w=w, h=h)
    # repaint the sparkle with a given colour (white sparkle on off-white bg)
    arr = rgba.copy()
    arr[wmm, :3] = np.array(wm_color, dtype=np.uint8)
    return arr, msk, wmm


def test_watermark_fragmented_sparkle_is_mostly_covered_on_noisy_backdrop():
    from gridlock.preprocess import step_a0_gradient, detect_corner_watermark_scaled

    rgba, msk, wmm = _fixture_wm_color((255, 255, 255), wm_r=30, noise=6.0, q=85)
    a0 = step_a0_gradient(rgba, tau_bg=0.06, adaptive=True)
    det = detect_corner_watermark_scaled(a0.fg)
    assert det is not None
    sparkle_fg = a0.fg & wmm
    assert int((det["mask"] & sparkle_fg).sum()) >= 0.9 * int(sparkle_fg.sum())
    assert int((det["mask"] & msk).sum()) == 0


def test_watermark_scaled_detector_rejects_when_subject_is_within_reach():
    from gridlock.preprocess import step_a0_gradient, detect_corner_watermark_scaled

    rgba, msk, _ = _fixture(noise=4, q=88, wm=False, touch=True)
    a0 = step_a0_gradient(rgba, tau_bg=0.06, adaptive=True)
    det = detect_corner_watermark_scaled(a0.fg)
    assert det is None or int((det["mask"] & msk).sum()) == 0
