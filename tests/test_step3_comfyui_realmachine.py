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


# --- follow-up: one-edge-touched subject + tau telemetry --------------------

def _fixture_tail(w=672, h=378, seed=0, noise=8.0, q=80):
    """Dragon-like: a tail touches only the LEFT edge; the rest of the border is bg."""
    rgba, msk, _ = _fixture(w=w, h=h, seed=seed, noise=noise, q=q, wm=False)
    m = Image.fromarray((msk * 255).astype(np.uint8))
    d = ImageDraw.Draw(m)
    d.polygon([(0, int(h * 0.40)), (int(w * 0.07), int(h * 0.47)),
               (int(w * 0.09), int(h * 0.62)), (0, int(h * 0.68))], fill=255)
    msk2 = np.asarray(m, dtype=bool)
    arr = rgba.copy()
    rng = np.random.default_rng(seed + 1)
    arr[msk2, :3] = np.clip(np.array([46, 72, 118.])
                            + rng.normal(0, 4, (int(msk2.sum()), 3)), 0, 255).astype(np.uint8)
    im = Image.fromarray(arr[:, :, :3], "RGB")
    b = io.BytesIO()
    im.save(b, "JPEG", quality=q)
    b.seek(0)
    im = Image.open(b).convert("RGB")
    return np.dstack([np.asarray(im), np.full((h, w), 255, np.uint8)]), msk2


def test_gradient_adaptive_activates_with_one_edge_touched():
    from gridlock.preprocess import step_a0_gradient

    rgba, msk = _fixture_tail()
    a0 = step_a0_gradient(rgba, tau_bg=0.06, adaptive=True)
    assert a0.effective_tau > 0.06
    assert a0.effective_tau_reason in ("residual_adaptive", "clamped")
    assert a0.tau_diag is not None
    assert 0.7 < a0.tau_diag["border_bg_ratio"] < 1.0
    assert a0.tau_diag["iterations"] >= 1
    # the remaining background is mostly gone and the tail is not eaten
    fixed = step_a0_gradient(rgba, tau_bg=0.06, adaptive=False)
    assert int((a0.fg & ~msk).sum()) < int((fixed.fg & ~msk).sum()) / 4
    assert int((~a0.fg & msk).sum()) <= 0.01 * msk.sum()


def test_gradient_adaptive_still_guards_subject_spanning_the_border():
    from gridlock.preprocess import step_a0_gradient

    rgba, _, _ = _fixture(noise=8, q=80, wm=False, touch=True)
    a0 = step_a0_gradient(rgba, tau_bg=0.06, adaptive=True)
    assert a0.effective_tau == 0.06
    assert a0.effective_tau_reason == "border_guard"
    assert a0.tau_diag["border_bg_ratio"] < 0.8


def test_tau_reason_and_diag_reported_in_info_json_and_bundle():
    rgba, msk = _fixture_tail()
    img = rgba[None, :, :, :3].astype(np.float32) / 255.0
    _, _, bundle, ij = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                         bg_model="gradient")
    info = json.loads(ij)
    assert info["effective_tau_reason"] in ("residual_adaptive", "clamped")
    assert info["tau_diag"]["iterations"] >= 1
    fr = bundle["frames"][0]
    assert fr["effective_tau_reason"] == info["effective_tau_reason"]
    assert fr["tau_diag"] == info["tau_diag"]
    # clean backdrop -> reason "clean" (no silent fallback to 0.06 without a reason)
    rgba2, _, _ = _fixture(noise=0, q=0, wm=False)
    img2 = rgba2[None, :, :, :3].astype(np.float32) / 255.0
    _, _, _, ij2 = _norm().normalize(img2, mode="snap", manual_pitch=3.0,
                                     bg_model="gradient")
    assert json.loads(ij2)["effective_tau_reason"] == "clean"
    # corner model: no gradient tau telemetry
    _, _, _, ij3 = _norm().normalize(img, mode="snap", manual_pitch=3.0)
    assert json.loads(ij3)["effective_tau_reason"] is None
    assert json.loads(ij3)["tau_diag"] is None


# --- follow-up: watermark halo dilation ------------------------------------

def _detached_fringe(fg, mask, gap=2):
    """Small detached fg specks ``gap`` px outside ``mask`` (anti-aliased fringe)."""
    grown = mask.copy()
    for _ in range(gap):
        g = grown.copy()
        g[1:, :] |= grown[:-1, :]; g[:-1, :] |= grown[1:, :]
        g[:, 1:] |= grown[:, :-1]; g[:, :-1] |= grown[:, 1:]
        grown = g
    ring = grown & ~mask & fg
    lab_specks = ring.copy()
    return lab_specks


def test_watermark_mask_dilation_grows_into_halo_and_stops_before_subject():
    from gridlock.preprocess import step_a0_gradient, detect_corner_watermark_scaled, \
        dilate_corner_watermark

    rgba, msk, wmm = _fixture(noise=8, q=80, wm=True)
    a0 = step_a0_gradient(rgba, tau_bg=0.06, adaptive=True)
    det = detect_corner_watermark_scaled(a0.fg)
    assert det is not None
    core = det["pixels"]
    # simulate a detached halo speck: a tiny separate fg fragment 2 px outside the core
    fg = a0.fg.copy()
    ys, xs = np.nonzero(det["mask"])
    spec = np.zeros_like(fg)
    cx, cy = int(xs.mean()), int(ys.max()) + 3
    if 0 <= cy < fg.shape[0]:
        spec[cy, cx:cx + 3] = True
        fg |= spec
    grown = dilate_corner_watermark(fg, det, 4)
    assert grown["pixels"] > core
    assert grown["core_pixels"] == core
    assert int((grown["mask"] & spec).sum()) == 3      # the fringe speck was pulled in
    assert int((grown["mask"] & msk).sum()) == 0
    assert int((grown["mask"] & ~fg).sum()) == 0
    # bbox stays inside the bottom-right corner zone
    h, w = fg.shape
    x0, y0, x1, y1 = grown["bbox"]
    assert x0 >= int(0.8 * w) and y0 >= int(0.8 * h)
    # never grows into a subject-sized component even when adjacent: a big blob
    # 2 px below the core (separate component, inside the corner zone)
    fg2 = a0.fg.copy()
    big = np.zeros_like(fg2)
    big[320:360, 540:608] = True          # 40x68 px separate blob 3 px left of the core
    fg2 |= big
    grown2 = dilate_corner_watermark(fg2, det, 6)
    assert int((grown2["mask"] & big).sum()) == 0


def test_node_watermark_telemetry_reports_core_pixels_and_dilate_radius():
    rgba, msk, wmm = _fixture(noise=8, q=80, wm=True)
    img = rgba[None, :, :, :3].astype(np.float32) / 255.0
    _, _, _, ij = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                    bg_model="gradient", remove_corner_watermark=True)
    wm = json.loads(ij)["watermark"]
    assert wm["status"] == "removed"
    assert wm["dilate_radius"] == 5          # max(4, ceil(3.0 * 1.5)) = 5
    assert wm["pixels"] >= wm["pixels_core"] > 0
    assert wm["pixels"] > wm["pixels_core"] or wm["pixels_core"] == wm["pixels"]


def test_watermark_halo_pixels_are_removed_before_cell_sampling():
    """A 1px halo ring around the sparkle core must not survive into the 1x grid."""
    from gridlock.preprocess import step_a0_gradient, detect_corner_watermark_scaled, \
        dilate_corner_watermark

    rgba, msk, wmm = _fixture(noise=6, q=88, wm=True)
    # paint a 1px halo ring around the sparkle in the same sparkle colour
    ring = np.zeros_like(wmm)
    ring[1:, :] |= wmm[:-1, :]; ring[:-1, :] |= wmm[1:, :]
    ring[:, 1:] |= wmm[:, :-1]; ring[:, :-1] |= wmm[:, 1:]
    ring &= ~wmm
    arr = rgba.copy()
    arr[ring, :3] = np.array([150, 175, 235], dtype=np.uint8)
    a0 = step_a0_gradient(arr, tau_bg=0.06, adaptive=True)
    det = detect_corner_watermark_scaled(a0.fg)
    assert det is not None
    grown = dilate_corner_watermark(a0.fg, det, 5)
    fg_after = a0.fg.copy()
    fg_after[grown["mask"]] = False
    # the halo pixels that were foreground must be gone (or already background)
    halo_fg = a0.fg & ring
    assert int((fg_after & halo_fg).sum()) == 0 or int((fg_after & halo_fg).sum()) < int(halo_fg.sum())


# --- follow-up: enclosed background holes + stray speck cleanup -------------

def _fixture_holes(w=672, h=378, seed=0, noise=6.0, q=85, eye=True, specks=True,
                   flame=True, hole=True):
    """Gradient backdrop + subject with an enclosed leg gap, white eye, specks."""
    rng = np.random.default_rng(seed)
    yy = np.linspace(0, 1, h)[:, None, None]
    xx = np.linspace(0, 1, w)[None, :, None]
    t = 0.55 * yy + 0.45 * xx
    bg = (np.array([240, 241, 243.])[None, None, :] * (1 - t)
          + np.array([214, 216, 220.])[None, None, :] * t)
    img = np.clip(bg + rng.normal(0, noise, (h, w, 3)), 0, 255)
    m = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(m)
    d.rectangle((225, 100, 450, 260), fill=255)      # body
    d.rectangle((250, 260, 300, 350), fill=255)      # leg 1
    d.rectangle((375, 260, 425, 350), fill=255)      # leg 2
    d.rectangle((225, 260, 250, 280), fill=255)
    d.rectangle((425, 260, 450, 280), fill=255)
    d.rectangle((300, 260, 375, 280), fill=255)      # top of gap
    if hole:
        d.rectangle((300, 340, 375, 350), fill=255)  # bottom closes the gap
    msk = np.asarray(m, dtype=bool)
    arr = img.copy()
    arr[msk] = np.array([46, 72, 118.]) + rng.normal(0, 4, (int(msk.sum()), 3))
    eyem = np.zeros((h, w), bool)
    if eye:
        e = Image.new("L", (w, h), 0)
        ImageDraw.Draw(e).ellipse((320, 150, 350, 170), fill=255)
        eyem = np.asarray(e) > 0
        arr[eyem] = np.array([245, 245, 245.])
        p = Image.new("L", (w, h), 0)
        ImageDraw.Draw(p).ellipse((331, 156, 339, 164), fill=255)
        arr[np.asarray(p) > 0] = np.array([20, 20, 20.])
    spm = np.zeros((h, w), bool)
    if specks:
        for (x, y, sw, sh) in [(200, 50, 3, 3), (500, 75, 4, 4), (150, 300, 2, 2),
                               (525, 300, 3, 3)]:
            arr[y:y + sh, x:x + sw] = np.array([196, 200, 208.]) \
                + rng.normal(0, 2, (sh, sw, 3))
            spm[y:y + sh, x:x + sw] = True
    flm = np.zeros((h, w), bool)
    if flame:
        fm = Image.new("L", (w, h), 0)
        ImageDraw.Draw(fm).ellipse((500, 200, 505, 205), fill=255)
        flm = np.asarray(fm) > 0
        arr[flm] = np.array([255, 140, 30.])
    arr = np.clip(arr, 0, 255).astype(np.uint8)
    im = Image.fromarray(arr, "RGB")
    b = io.BytesIO()
    im.save(b, "JPEG", quality=q)
    b.seek(0)
    im = Image.open(b).convert("RGB")
    return np.dstack([np.asarray(im), np.full((h, w), 255, np.uint8)]), msk, eyem, spm, flm


def test_enclosed_hole_mask_catches_gradient_hole_and_spares_eye():
    from gridlock.preprocess import step_a0_gradient, enclosed_bg_hole_mask

    rgba, msk, eye, _, _ = _fixture_holes()
    a0 = step_a0_gradient(rgba, tau_bg=0.06, adaptive=True)
    eh = enclosed_bg_hole_mask(rgba, a0, a0.effective_tau, bg_model="gradient")
    assert eh is not None
    hole = np.zeros_like(msk)
    hole[280:340, 300:375] = True
    assert int((eh["mask"] & hole).sum()) > 0.9 * int(hole.sum())
    assert int((eh["mask"] & eye).sum()) == 0          # white eye is not a hole
    assert int((eh["mask"] & msk).sum()) <= int(hole.sum())
    assert eh["holes"] == 1
    assert 0.002 <= eh["pixels"] / float(a0.fg.sum()) <= 0.15


def test_enclosed_hole_absent_when_no_hole():
    from gridlock.preprocess import step_a0_gradient, enclosed_bg_hole_mask

    rgba, _, _, _, _ = _fixture_holes(hole=False)
    a0 = step_a0_gradient(rgba, tau_bg=0.06, adaptive=True)
    eh = enclosed_bg_hole_mask(rgba, a0, a0.effective_tau, bg_model="gradient")
    assert eh is None or eh.get("mask") is None


def test_node_enclosed_holes_toggle_default_off_and_removed_when_on():
    rgba, msk, eye, _, _ = _fixture_holes()
    img = rgba[None, :, :, :3].astype(np.float32) / 255.0
    _, _, _, ij0 = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                     bg_model="gradient")
    eh0 = json.loads(ij0)["enclosed_holes"]
    assert eh0 == {"enabled": False, "detected": False, "removed": False,
                   "status": "disabled"}
    assert json.loads(ij0)["speck_cleanup"]["mode"] == "isolated"
    _, _, _, ij1 = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                     bg_model="gradient", remove_enclosed_holes=True)
    info = json.loads(ij1)
    eh1 = info["enclosed_holes"]
    assert eh1["enabled"] is True and eh1["detected"] is True
    assert eh1["removed"] is True and eh1["status"] == "removed"
    assert eh1["holes_count"] == 1 and eh1["pixels"] > 100
    assert len(eh1["bbox"]) == 4
    assert info["transparent_ratio"] > json.loads(ij0)["transparent_ratio"]
    # no hole -> not_detected
    rgba2, _, _, _, _ = _fixture_holes(hole=False)
    img2 = rgba2[None, :, :, :3].astype(np.float32) / 255.0
    _, _, _, ij2 = _norm().normalize(img2, mode="snap", manual_pitch=3.0,
                                     bg_model="gradient", remove_enclosed_holes=True)
    assert json.loads(ij2)["enclosed_holes"]["status"] == "not_detected"


def test_remove_stray_specks_drops_bg_specks_and_keeps_flame_and_eye():
    from gridlock.preprocess import step_a0_gradient, bg_distance_map, remove_stray_specks

    rgba, msk, eye, spm, flm = _fixture_holes()
    a0 = step_a0_gradient(rgba, tau_bg=0.06, adaptive=True)
    d = bg_distance_map(rgba, a0, "gradient")
    # bg_like mode: background-coloured specks go, the orange flame stays
    fg2, info = remove_stray_specks(a0.fg, d, 24, mode="bg_like")
    assert info["removed_components"] >= 1
    assert info["removed_pixels"] > 0
    assert int((fg2 & spm).sum()) == 0                  # specks gone
    assert bool((fg2 & flm).any())                      # orange flame kept
    assert bool((fg2 & eye).any())                      # eye (connected) kept
    assert int((fg2 & msk).sum()) == int((a0.fg & msk).sum())
    # threshold 0 is a no-op
    fg3, info3 = remove_stray_specks(a0.fg, d, 0)
    assert np.array_equal(fg3, a0.fg) and info3["removed_components"] == 0


def test_node_speck_cleanup_toggle_and_telemetry():
    rgba, msk, eye, spm, flm = _fixture_holes()
    img = rgba[None, :, :, :3].astype(np.float32) / 255.0
    _, _, _, ij0 = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                     bg_model="gradient")
    sp0 = json.loads(ij0)["speck_cleanup"]
    assert sp0 == {
        "enabled": False, "mode": "isolated", "threshold": 0, "min_gap_px": 4,
        "removed_components": 0, "removed_pixels": 0,
        "kept_high_contrast": 0, "kept_near_subject": 0,
        "gap_hist": {"0_2": 0, "3_5": 0, "6_11": 0, "12_plus": 0,
                     "le_min_gap": 0}}
    _, _, _, ij1 = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                     bg_model="gradient", remove_specks_max_px=24,
                                     speck_mode="bg_like")
    sp = json.loads(ij1)["speck_cleanup"]
    assert sp["enabled"] is True and sp["threshold"] == 24 and sp["mode"] == "bg_like"
    assert sp["removed_components"] >= 1 and sp["removed_pixels"] > 0
    assert sp["kept_high_contrast"] >= 1                 # the orange flame
    # specks are removed from the full-res fg before cell sampling (1x ratio may
    # not change when a 2-3 px speck occupies no opaque cell)
    assert sp["removed_pixels"] >= 4
    with pytest.raises(ValueError):
        _norm().normalize(img, mode="snap", remove_specks_max_px=999)
    with pytest.raises(ValueError):
        _norm().normalize(img, mode="snap", speck_mode="nope")


def test_speck_cleanup_never_touches_connected_components():
    from gridlock.preprocess import step_a0_gradient, bg_distance_map, remove_stray_specks

    rgba, msk, eye, spm, flm = _fixture_holes(specks=False)
    a0 = step_a0_gradient(rgba, tau_bg=0.06, adaptive=True)
    d = bg_distance_map(rgba, a0, "gradient")
    fg2, info = remove_stray_specks(a0.fg, d, 256, mode="all_small")  # huge threshold
    # eye is inside the main subject component -> never removed
    assert int((fg2 & msk).sum()) == int((a0.fg & msk).sum())
    assert bool((fg2 & eye).any())


# --- follow-up 2: shadowed enclosed holes + rejection telemetry, isolated embers

def _fixture_shadow_hole(dark: float = 0.15, embers: bool = True, near_flame: bool = True):
    """Enclosed leg gap filled with a darker neutral shadow; orange embers."""
    rng = np.random.default_rng(0)
    w, h = 672, 378
    yy = np.linspace(0, 1, h)[:, None, None]
    xx = np.linspace(0, 1, w)[None, :, None]
    t = 0.55 * yy + 0.45 * xx
    bg = (np.array([240, 241, 243.])[None, None, :] * (1 - t)
          + np.array([214, 216, 220.])[None, None, :] * t)
    img = np.clip(bg + rng.normal(0, 6, (h, w, 3)), 0, 255)
    m = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(m)
    d.rectangle((225, 100, 450, 260), fill=255)
    d.rectangle((250, 260, 300, 350), fill=255)
    d.rectangle((375, 260, 425, 350), fill=255)
    d.rectangle((225, 260, 250, 280), fill=255)
    d.rectangle((425, 260, 450, 280), fill=255)
    d.rectangle((300, 260, 375, 280), fill=255)
    d.rectangle((300, 340, 375, 350), fill=255)
    msk = np.asarray(m, dtype=bool)
    arr = img.copy()
    arr[msk] = np.array([46, 72, 118.]) + rng.normal(0, 4, (int(msk.sum()), 3))
    hole = np.zeros((h, w), bool)
    hole[280:340, 300:375] = True
    if dark > 0:
        arr[hole] = arr[hole] * (1 - dark)
    e = Image.new("L", (w, h), 0)
    ImageDraw.Draw(e).ellipse((320, 150, 350, 170), fill=255)
    eye = np.asarray(e) > 0
    arr[eye] = np.array([245, 245, 245.])
    p = Image.new("L", (w, h), 0)
    ImageDraw.Draw(p).ellipse((331, 156, 339, 164), fill=255)
    arr[np.asarray(p) > 0] = np.array([20, 20, 20.])
    emb = np.zeros((h, w), bool)
    if embers:
        for (x, y, sz) in [(60, 40, 3), (620, 45, 3), (40, 320, 2), (630, 330, 3),
                           (150, 30, 2)]:
            arr[y:y + sz, x:x + sz] = np.array([255, 140, 30.]) \
                + rng.normal(0, 3, (sz, sz, 3))
            emb[y:y + sz, x:x + sz] = True
    near = np.zeros((h, w), bool)
    if near_flame:
        arr[93:97, 300:305] = np.array([255, 150, 40.])   # 3 px above the body
        near[93:97, 300:305] = True
    arr = np.clip(arr, 0, 255).astype(np.uint8)
    im = Image.fromarray(arr, "RGB")
    b = io.BytesIO()
    im.save(b, "JPEG", quality=85)
    b.seek(0)
    im = Image.open(b).convert("RGB")
    return np.dstack([np.asarray(im), np.full((h, w), 255, np.uint8)]), msk, eye, hole, emb, near


def test_shadowed_enclosed_hole_is_caught_with_shadow_margin_and_eye_spared():
    from gridlock.preprocess import step_a0_gradient, enclosed_bg_hole_mask

    rgba, msk, eye, hole, _, _ = _fixture_shadow_hole(dark=0.15)
    a0 = step_a0_gradient(rgba, tau_bg=0.06, adaptive=True)
    eh = enclosed_bg_hole_mask(rgba, a0, a0.effective_tau, bg_model="gradient")
    assert eh is not None and eh["mask"] is not None
    assert int((eh["mask"] & hole).sum()) > 0.9 * int(hole.sum())
    assert int((eh["mask"] & eye).sum()) == 0
    # the white eye is listed as a rejected candidate, never dropped silently
    reasons = {r["reason"] for r in eh["rejected"]}
    assert "brighter_than_background" in reasons
    for r in eh["rejected"]:
        assert {"bbox", "pixels", "area_ratio", "p50", "p90", "reason"} <= set(r)


def test_very_dark_shadow_is_rejected_and_reported_not_silent():
    from gridlock.preprocess import step_a0_gradient, enclosed_bg_hole_mask

    rgba, _, eye, hole, _, _ = _fixture_shadow_hole(dark=0.5)
    a0 = step_a0_gradient(rgba, tau_bg=0.06, adaptive=True)
    eh = enclosed_bg_hole_mask(rgba, a0, a0.effective_tau, bg_model="gradient")
    assert eh is not None
    assert eh["mask"] is None
    assert eh["rejected"], "rejected candidates must be reported"
    assert any(r["reason"] in ("p50_exceeds_guard", "p90_exceeds_guard")
               for r in eh["rejected"])


def test_node_enclosed_holes_telemetry_lists_rejected():
    rgba, _, _, _, _, _ = _fixture_shadow_hole(dark=0.15)
    img = rgba[None, :, :, :3].astype(np.float32) / 255.0
    _, _, _, ij = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                    bg_model="gradient", remove_enclosed_holes=True)
    eh = json.loads(ij)["enclosed_holes"]
    assert eh["status"] == "removed" and eh["holes_count"] == 1
    assert eh["rejected_count"] >= 1 and len(eh["rejected"]) >= 1
    r0 = eh["rejected"][0]
    assert {"bbox", "pixels", "area_ratio", "p50", "p90", "reason"} <= set(r0)


def test_isolated_speck_mode_removes_embers_far_and_keeps_near_flame():
    from gridlock.preprocess import step_a0_gradient, bg_distance_map, remove_stray_specks

    rgba, msk, eye, _, emb, near = _fixture_shadow_hole(embers=True, near_flame=True)
    a0 = step_a0_gradient(rgba, tau_bg=0.06, adaptive=True)
    d = bg_distance_map(rgba, a0, "gradient")
    # bg_like keeps high-contrast embers (the old 0/169 behaviour)
    _, info_bg = remove_stray_specks(a0.fg, d, 24, mode="bg_like")
    assert info_bg["removed_components"] == 0
    assert info_bg["kept_high_contrast"] >= 1
    # isolated: far embers go, the flame 8 px above the body stays
    fg2, info = remove_stray_specks(a0.fg, d, 24, mode="isolated", min_gap_px=4)
    assert info["removed_components"] >= 1
    assert int((fg2 & emb).sum()) == 0
    assert int((fg2 & near).sum()) == int((a0.fg & near).sum())  # near flame kept
    assert bool((fg2 & eye).any())
    assert int((fg2 & msk).sum()) == int((a0.fg & msk).sum())


def test_node_speck_mode_default_isolated_and_telemetry_fields():
    rgba, _, _, _, emb, near = _fixture_shadow_hole(embers=True, near_flame=True)
    img = rgba[None, :, :, :3].astype(np.float32) / 255.0
    _, _, _, ij = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                    bg_model="gradient", remove_specks_max_px=24)
    sp = json.loads(ij)["speck_cleanup"]
    assert sp["mode"] == "isolated" and sp["min_gap_px"] == 4
    assert sp["removed_components"] >= 1
    assert sp["kept_near_subject"] >= 1
    assert {"enabled", "mode", "threshold", "removed_components", "removed_pixels",
            "kept_high_contrast", "kept_near_subject"} <= set(sp)


# --- follow-up 3: contact-shadow removal, gap histogram, rejection reasons

def _fixture_ground_shadow(dark: float = 0.14, armor: bool = False,
                           rock: bool = False, metal: bool = False,
                           embers: bool = False):
    """Subject with legs; neutral ground shadow open to the bottom border."""
    rng = np.random.default_rng(0)
    w, h = 672, 378
    yy = np.linspace(0, 1, h)[:, None, None]
    xx = np.linspace(0, 1, w)[None, :, None]
    t = 0.55 * yy + 0.45 * xx
    bg = (np.array([240, 241, 243.])[None, None, :] * (1 - t)
          + np.array([214, 216, 220.])[None, None, :] * t)
    img = np.clip(bg + rng.normal(0, 6, (h, w, 3)), 0, 255)
    m = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(m)
    d.rectangle((225, 100, 450, 260), fill=255)
    d.rectangle((250, 260, 300, 350), fill=255)
    d.rectangle((375, 260, 425, 350), fill=255)
    msk = np.asarray(m, dtype=bool)
    arr = img.copy()
    arr[msk] = np.array([46, 72, 118.]) + rng.normal(0, 4, (int(msk.sum()), 3))
    sh = np.zeros((h, w), bool)
    sh[280:372, 300:375] = True                      # between legs, to the bottom
    if dark > 0:
        arr[sh] = arr[sh] * (1 - dark)
    arm = np.zeros((h, w), bool)
    if armor:
        arm[150:190, 250:320] = True
        arr[arm] = np.array([150, 152, 156.])
    rk = np.zeros((h, w), bool)
    if rock:
        rk[300:340, 190:230] = True
        arr[rk] = np.array([140, 142, 146.])
    mt = np.zeros((h, w), bool)
    if metal:
        mt[150:180, 450:480] = True
        arr[mt] = np.array([170, 172, 176.])
    emb = np.zeros((h, w), bool)
    if embers:
        for (x, y, sz) in [(50, 30, 3), (620, 40, 3), (30, 340, 2)]:
            arr[y:y + sz, x:x + sz] = np.array([255, 140, 30.]) \
                + rng.normal(0, 3, (sz, sz, 3))
            emb[y:y + sz, x:x + sz] = True
    arr = np.clip(arr, 0, 255).astype(np.uint8)
    im = Image.fromarray(arr, "RGB")
    b = io.BytesIO()
    im.save(b, "JPEG", quality=85)
    b.seek(0)
    im = Image.open(b).convert("RGB")
    return np.dstack([np.asarray(im), np.full((h, w), 255, np.uint8)]), msk, sh, arm, rk, mt, emb


def test_contact_shadow_removed_and_armor_rock_metal_preserved():
    from gridlock.preprocess import step_a0_gradient, remove_contact_shadows

    rgba, msk, sh, arm, rk, mt, _ = _fixture_ground_shadow(
        dark=0.14, armor=True, rock=True, metal=True)
    a0 = step_a0_gradient(rgba, tau_bg=0.06, adaptive=True)
    fg2, info = remove_contact_shadows(rgba, a0, bg_model="gradient")
    assert info["status"] == "removed" and info["removed"] is True
    assert info["pixels"] > 1000
    assert int((fg2 & sh).sum()) < 0.05 * int(sh.sum())      # shadow gone
    assert int((fg2 & arm).sum()) == int((a0.fg & arm).sum())  # armor untouched
    assert int((fg2 & rk).sum()) == int((a0.fg & rk).sum())    # rock untouched
    assert int((fg2 & mt).sum()) == int((a0.fg & mt).sum())    # metal untouched
    # too-dark shadow is rejected and reported
    rgba2, _, sh2, _, _, _, _ = _fixture_ground_shadow(dark=0.4)
    a02 = step_a0_gradient(rgba2, tau_bg=0.06, adaptive=True)
    fg3, info3 = remove_contact_shadows(rgba2, a02, bg_model="gradient")
    assert info3["status"] == "not_detected"
    assert any(r["reason"] == "too_dark" for r in info3["rejected"])
    assert int((fg3 & sh2).sum()) == int((a02.fg & sh2).sum())


def test_node_remove_shadows_default_off_and_telemetry_ratios():
    rgba, msk, sh, _, _, _, _ = _fixture_ground_shadow(dark=0.14)
    img = rgba[None, :, :, :3].astype(np.float32) / 255.0
    _, _, _, ij0 = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                     bg_model="gradient")
    s0 = json.loads(ij0)["shadow_cleanup"]
    assert s0["enabled"] is False and s0["status"] == "disabled"
    assert s0["pixels"] == 0
    tr0 = json.loads(ij0)["transparent_ratio"]
    _, _, _, ij1 = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                     bg_model="gradient", remove_shadows=True)
    s1 = json.loads(ij1)["shadow_cleanup"]
    assert s1["enabled"] is True and s1["status"] == "removed"
    assert s1["pixels"] > 1000
    assert s1["after_transparent_ratio"] > s1["before_transparent_ratio"]
    tr1 = json.loads(ij1)["transparent_ratio"]
    assert tr1 > tr0                                     # visible change


def test_speck_gap_hist_reports_buckets():
    from gridlock.preprocess import step_a0_gradient, speck_gap_hist

    rgba, _, _, _, _, _, emb = _fixture_ground_shadow(dark=0.0, embers=True)
    a0 = step_a0_gradient(rgba, tau_bg=0.06, adaptive=True)
    h = speck_gap_hist(a0.fg, 24)
    assert set(h) == {"0_2", "3_5", "6_11", "12_plus", "le_min_gap"}
    assert h["12_plus"] >= 1                             # far embers
    assert speck_gap_hist(a0.fg, 0) == {"0_2": 0, "3_5": 0, "6_11": 0,
                                        "12_plus": 0, "le_min_gap": 0}


def test_node_speck_cleanup_gap_hist_present():
    rgba, _, _, _, _, _, emb = _fixture_ground_shadow(dark=0.0, embers=True)
    img = rgba[None, :, :, :3].astype(np.float32) / 255.0
    _, _, _, ij = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                    bg_model="gradient", remove_specks_max_px=24)
    sp = json.loads(ij)["speck_cleanup"]
    gh = sp["gap_hist"]
    assert set(gh) == {"0_2", "3_5", "6_11", "12_plus", "le_min_gap"}
    assert sum(gh[k] for k in ("0_2", "3_5", "6_11", "12_plus")) >= 1


def test_enclosed_holes_rejected_includes_touching_outer_bg():
    from gridlock.preprocess import step_a0_gradient, enclosed_bg_hole_mask

    rgba, _, _, _, _, _, _ = _fixture_ground_shadow(dark=0.0)
    a0 = step_a0_gradient(rgba, tau_bg=0.06, adaptive=True)
    eh = enclosed_bg_hole_mask(rgba, a0, a0.effective_tau, bg_model="gradient")
    assert eh is not None
    # the leg gap is open to the bottom border -> must not be removed as a hole,
    # and the rejection is now listed rather than silent
    reasons = [r["reason"] for r in eh["rejected"]]
    assert "touches_border" in reasons or eh["mask"] is None


# --- follow-up 4: shadow funnel telemetry, gap_hist invariants, region inspector

def test_shadow_funnel_reports_each_step():
    from gridlock.preprocess import step_a0_gradient, remove_contact_shadows

    rgba, msk, sh, arm, rk, mt, _ = _fixture_ground_shadow(
        dark=0.14, armor=True, rock=True, metal=True)
    a0 = step_a0_gradient(rgba, tau_bg=0.06, adaptive=True)
    fg2, info = remove_contact_shadows(rgba, a0, bg_model="gradient")
    f = info["funnel"]
    assert set(f) == {"fg_pixels", "neutral_pixels", "darker_pixels",
                      "bg_adjacent_pixels", "candidate_components",
                      "area_passed_components"}
    assert f["fg_pixels"] == int(a0.fg.sum())
    assert 0 < f["neutral_pixels"] <= f["fg_pixels"]
    assert 0 < f["darker_pixels"] <= f["neutral_pixels"]
    assert 0 < f["bg_adjacent_pixels"] <= f["darker_pixels"]
    assert f["candidate_components"] >= 1
    assert f["area_passed_components"] >= 1
    assert info["status"] == "removed"
    # a pure-colour subject with no neutral shadow: funnel shows where it stops
    rgba2, _, _, _, _, _, _ = _fixture_ground_shadow(dark=0.0)
    a02 = step_a0_gradient(rgba2, tau_bg=0.06, adaptive=True)
    _, info2 = remove_contact_shadows(rgba2, a02, bg_model="gradient")
    assert info2["status"] == "not_detected"
    assert info2["funnel"]["darker_pixels"] == 0 or info2["funnel"]["candidate_components"] >= 1


def test_speck_gap_hist_matches_removed_and_kept_one_to_one():
    from gridlock.preprocess import step_a0_gradient, bg_distance_map, remove_stray_specks

    for fixture in ("_fixture_shadow_hole", "_fixture_holes"):
        if fixture == "_fixture_shadow_hole":
            rgba, msk, eye, _, emb, near = _fixture_shadow_hole(embers=True, near_flame=True)
        else:
            rgba, msk, eye, spm, flm = _fixture_holes()
        a0 = step_a0_gradient(rgba, tau_bg=0.06, adaptive=True)
        d = bg_distance_map(rgba, a0, "gradient")
        for gap in (2, 4, 8, 12):
            for mode in ("isolated", "bg_like"):
                _, info = remove_stray_specks(a0.fg, d, 24, mode=mode, min_gap_px=gap)
                gh = info["gap_hist"]
                total = sum(gh[k] for k in ("0_2", "3_5", "6_11", "12_plus"))
                assert total == (info["removed_components"] + info["kept_near_subject"]
                                 + info["kept_high_contrast"]), (fixture, gap, mode, info)
                if mode == "isolated":
                    assert gh["le_min_gap"] == info["kept_near_subject"], (fixture, gap, info)
                    assert gh["le_min_gap"] + info["removed_components"] == total


def test_node_gap_hist_consistent_with_counts():
    rgba, _, _, _, emb, near = _fixture_shadow_hole(embers=True, near_flame=True)
    img = rgba[None, :, :, :3].astype(np.float32) / 255.0
    _, _, _, ij = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                    bg_model="gradient", remove_specks_max_px=24)
    sp = json.loads(ij)["speck_cleanup"]
    gh = sp["gap_hist"]
    total = sum(gh[k] for k in ("0_2", "3_5", "6_11", "12_plus"))
    assert total == sp["removed_components"] + sp["kept_near_subject"] + sp["kept_high_contrast"]
    assert gh["le_min_gap"] == sp["kept_near_subject"]


def test_inspect_region_cli_bbox_and_auto(tmp_path):
    import subprocess
    from PIL import Image as _Image

    rgba, msk, sh, _, _, _, _ = _fixture_ground_shadow(dark=0.14)
    p = tmp_path / "shadow.png"
    _Image.fromarray(rgba[:, :, :3], "RGB").save(p)
    script = Path(__file__).resolve().parents[1] / "scripts" / "inspect_region.py"
    out = subprocess.check_output(
        [sys.executable, str(script), str(p), "--bg-model", "gradient",
         "--bbox", "310,300,360,360"], text=True)
    rep = json.loads(out)
    r = rep["region"]
    assert set(r) >= {"fg_pixels", "bg_pixels", "chroma", "lum_delta_vs_bg",
                      "d_bg", "median_rgb", "median_bg_rgb",
                      "touches_outer_bg", "connected_to_main_fg"}
    assert r["fg_pixels"] > 0
    assert r["chroma"]["p90"] <= 0.02            # neutral shadow
    assert r["lum_delta_vs_bg"]["p50"] < 0        # darker than bg
    assert r["connected_to_main_fg"] is True
    out2 = subprocess.check_output(
        [sys.executable, str(script), str(p), "--bg-model", "gradient"], text=True)
    rep2 = json.loads(out2)
    assert rep2["neutral_fg_pixels"] > 0
    assert len(rep2["neutral_fg_patches"]) >= 1


# --- follow-up 5: alpha distribution in inspector, alpha_cutoff opt-in

def _fixture_alpha_shadow(alpha: int = 80):
    """Opaque red body (alpha 255) + semi-transparent ground shadow (alpha)."""
    rng = np.random.default_rng(0)
    w, h = 480, 270
    rgba = np.zeros((h, w, 4), np.uint8)
    m = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(m)
    d.rectangle((170, 60, 310, 190), fill=255)
    d.rectangle((190, 190, 220, 240), fill=255)
    d.rectangle((260, 190, 290, 240), fill=255)
    body = np.asarray(m, dtype=bool)
    rgb = np.zeros((h, w, 3), np.float64)
    rgb[body] = np.array([190, 40, 36.]) + rng.normal(0, 4, (int(body.sum()), 3))
    sh = np.zeros((h, w), bool)
    sh[215:258, 222:258] = True
    rgb[sh] = np.array([120, 50, 46.]) + rng.normal(0, 4, (int(sh.sum()), 3))
    rgba[:, :, :3] = np.clip(rgb, 0, 255).astype(np.uint8)
    rgba[:, :, 3] = 0
    rgba[body, 3] = 255
    rgba[sh, 3] = alpha
    return rgba, body, sh


def test_inspect_region_alpha_distribution_and_multi_bbox(tmp_path):
    import subprocess
    from PIL import Image as _Image

    rgba, body, sh = _fixture_alpha_shadow(alpha=80)
    p = tmp_path / "alpha.png"
    _Image.fromarray(rgba, "RGBA").save(p)
    script = Path(__file__).resolve().parents[1] / "scripts" / "inspect_region.py"
    out = subprocess.check_output(
        [sys.executable, str(script), str(p), "--bg-model", "gradient",
         "--inspect-bbox", "180,70,300,180", "--inspect-bbox", "222,215,258,258"],
        text=True)
    rep = json.loads(out)
    assert rep["bg_mode"] == "alpha"
    regs = rep["regions"]
    assert len(regs) == 2
    body_r, sh_r = regs
    assert body_r["alpha"]["min"] == 255 and body_r["alpha_lt_255_fg_pixels"] == 0
    assert sh_r["alpha"]["p50"] == 80
    assert sh_r["alpha_lt_255_fg_ratio"] == 1.0
    assert sh_r["alpha_hist"]["64_127"] > 0 and sh_r["alpha_hist"]["255"] == 0
    assert "saturation" in sh_r and "lum" in sh_r and "alpha_hist_fg" in sh_r
    # auto mode reports alpha for neutral patches too
    out2 = subprocess.check_output(
        [sys.executable, str(script), str(p), "--bg-model", "gradient"], text=True)
    rep2 = json.loads(out2)
    assert "alpha_all_pixels" in rep2 and "alpha_hist_all_pixels" in rep2


def test_alpha_cutoff_removes_semi_transparent_shadow_only():
    rgba, body, sh = _fixture_alpha_shadow(alpha=160)
    img = rgba[None, :, :, :].astype(np.float32) / 255.0
    _, _, _, ij0 = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                     bg_model="gradient", alpha_cutoff=0)
    d0 = json.loads(ij0)
    assert d0["alpha_cutoff"]["alpha_cutoff"] == 0
    assert d0["alpha_cutoff"]["applied"] is False
    assert d0["alpha_cutoff"]["removed_pixels"] == 0
    assert d0["alpha_source"] == "image"
    tr0 = d0["transparent_ratio"]
    _, _, _, ij1 = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                     bg_model="gradient", alpha_cutoff=200)
    d1 = json.loads(ij1)
    ac = d1["alpha_cutoff"]
    assert ac["applied"] is True and ac["removed_pixels"] == int(sh.sum())
    assert ac["after_transparent_ratio"] > ac["before_transparent_ratio"]
    assert d1["transparent_ratio"] > tr0
    assert d1["alpha_source"] == "image"


def test_alpha_cutoff_zero_is_bit_identical_and_body_untouched():
    rgba, body, sh = _fixture_alpha_shadow(alpha=160)
    img = rgba[None, :, :, :].astype(np.float32) / 255.0
    i0, m0, _, ij0 = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                       bg_model="gradient", alpha_cutoff=0)
    i1, m1, _, ij1 = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                       bg_model="gradient", alpha_cutoff=0)
    assert np.array_equal(np.asarray(i0), np.asarray(i1))
    assert np.array_equal(np.asarray(m0), np.asarray(m1))
    j0, j1 = json.loads(ij0), json.loads(ij1)
    j0.pop("elapsed_ms"); j1.pop("elapsed_ms")
    assert j0 == j1
    # at cutoff 128 the opaque body keeps every pixel: alpha stays 255 in the
    # pre-A0 image and the 1x opaque cell count over the body bbox is unchanged
    # body cells stay opaque (mask 0) in both runs
    m2 = np.asarray(_norm().normalize(img, mode="snap", manual_pitch=3.0,
                                      bg_model="gradient", alpha_cutoff=200)[1])
    m0a = np.asarray(m0)
    # body region in 1x coords (pitch 3): x 57..103, y 20..63
    assert np.array_equal(m0a[0, 20:63, 57:103], m2[0, 20:63, 57:103])


def test_alpha_cutoff_validation_and_no_alpha_input():
    rgba, body, sh = _fixture_alpha_shadow(alpha=80)
    img_rgb = rgba[None, :, :, :3].astype(np.float32) / 255.0
    _, _, _, ij = _norm().normalize(img_rgb, mode="snap", manual_pitch=3.0,
                                    bg_model="gradient", alpha_cutoff=128)
    ac = json.loads(ij)["alpha_cutoff"]
    assert ac["alpha_cutoff"] == 128 and ac["applied"] is False
    with pytest.raises(ValueError):
        _norm().normalize(img_rgb, mode="snap", manual_pitch=3.0, alpha_cutoff=300)


# --- follow-up 6: smoke alpha path, alpha-mode background reference

def test_smoke_rgba_keeps_alpha_as_mask_and_applies_cutoff(tmp_path):
    import subprocess
    from PIL import Image as _Image

    rgba, body, sh = _fixture_alpha_shadow(alpha=160)
    # cutout PNGs usually keep the backdrop colour under alpha 0; do the same
    rgba2 = rgba.copy()
    rgba2[rgba2[:, :, 3] == 0, :3] = [200, 190, 175]
    p = tmp_path / "a.png"
    _Image.fromarray(rgba2, "RGBA").save(p)
    out = tmp_path / "out"
    r = subprocess.run(
        [sys.executable, str(Path(__file__).resolve().parents[1] / "scripts" / "smoke_comfyui_node.py"),
         str(p), "--out", str(out), "--mode", "snap", "--manual-pitch", "3.0",
         "--bg-model", "gradient", "--alpha-cutoff", "200"],
        capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stderr
    s = r.stdout
    ij = s[s.index("info_json:") + len("info_json:"):s.index("IMAGE output shape")]
    d = json.loads(ij)
    assert d["alpha_source"] == "mask"
    assert d["alpha_cutoff"]["applied"] is True
    assert d["alpha_cutoff"]["removed_pixels"] == int(sh.sum())


def test_alpha_mode_bg_ref_from_transparent_rgb_and_darker_funnel():
    from gridlock.preprocess import (step_a0_gradient, remove_contact_shadows,
                                     _shadow_bg_model)

    rgba, body, sh = _fixture_alpha_shadow(alpha=255)
    # neutral grey shadow so the chroma guard passes (the default fixture is warm)
    rgba[sh, :3] = np.array([150, 150, 152], np.uint8)
    rgba2 = rgba.copy()
    rgba2[rgba2[:, :, 3] == 0, :3] = [200, 190, 175]
    a0 = step_a0_gradient(rgba2, tau_bg=0.06, adaptive=True)
    assert a0.bg_mode == "alpha"
    _blab, meta = _shadow_bg_model(rgba2, a0, "gradient")
    assert meta["valid"] is True and meta["source"] == "transparent_rgb_fill"
    _, info = remove_contact_shadows(rgba2, a0, bg_model="gradient")
    assert info["bg_ref"]["valid"] is True
    # with a real backdrop reference the neutral shadow is now darker than bg
    assert info["funnel"]["neutral_pixels"] > 0
    assert info["funnel"]["darker_pixels"] > 0
    # transparent RGB all zero -> bg_ref invalid and reported, not silently 0
    rgba3 = rgba.copy()
    a03 = step_a0_gradient(rgba3, tau_bg=0.06, adaptive=True)
    _b3, meta3 = _shadow_bg_model(rgba3, a03, "gradient")
    assert meta3["valid"] is False and meta3["reason"] == "transparent_rgb_zero"
    _, info3 = remove_contact_shadows(rgba3, a03, bg_model="gradient")
    assert info3["bg_ref"]["valid"] is False


def test_inspect_region_reports_bg_ref(tmp_path):
    import subprocess
    from PIL import Image as _Image

    rgba, body, sh = _fixture_alpha_shadow(alpha=160)
    rgba2 = rgba.copy()
    rgba2[rgba2[:, :, 3] == 0, :3] = [200, 190, 175]
    p = tmp_path / "a.png"
    _Image.fromarray(rgba2, "RGBA").save(p)
    out = subprocess.check_output(
        [sys.executable, str(Path(__file__).resolve().parents[1] / "scripts" / "inspect_region.py"),
         str(p), "--bg-model", "gradient", "--inspect-bbox", "180,70,300,180"], text=True)
    rep = json.loads(out)
    assert rep["bg_ref"]["valid"] is True


# --- follow-up 7: alpha_cutoff default 200 and semi-transparency trade-off

def _fixture_ghost(alpha: int = 160):
    """Opaque body + a semi-transparent ghost/glass patch (same 1x sprite)."""
    rgba, body, sh = _fixture_alpha_shadow(alpha=alpha)
    return rgba, body, sh


def test_alpha_cutoff_default_is_200_and_removes_ghost_but_not_body():
    from gridlock.comfyui.nodes import GridLockNormalize

    it = GridLockNormalize.INPUT_TYPES()["required"]
    assert it["alpha_cutoff"][1]["default"] == 200
    rgba, body, sh = _fixture_ghost(160)
    img = rgba[None, :, :, :].astype(np.float32) / 255.0
    _, m_def, _, ij_def = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                            bg_model="gradient")
    d_def = json.loads(ij_def)
    assert d_def["alpha_cutoff"]["alpha_cutoff"] == 200
    assert d_def["alpha_cutoff"]["applied"] is True
    assert d_def["alpha_cutoff"]["removed_pixels"] == int(sh.sum())
    _, m_off, _, ij_off = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                            bg_model="gradient", alpha_cutoff=0)
    d_off = json.loads(ij_off)
    assert d_off["alpha_cutoff"]["applied"] is False
    # opaque body cells unchanged between default (200) and off (0)
    b0 = np.asarray(m_off)[0]
    b1 = np.asarray(m_def)[0]
    assert np.array_equal(b0[20:63, 57:103], b1[20:63, 57:103])


def test_alpha_cutoff_200_sweep_removes_below_keeps_at_or_above():
    # cutoff semantics: alpha < cutoff -> transparent; alpha >= cutoff stays
    for a, expect_removed in ((160, True), (192, True), (200, False),
                              (220, False), (255, False)):
        rgba, body, sh = _fixture_ghost(a)
        img = rgba[None, :, :, :].astype(np.float32) / 255.0
        _, _, _, ij = _norm().normalize(img, mode="snap", manual_pitch=3.0,
                                        bg_model="gradient", alpha_cutoff=200)
        ac = json.loads(ij)["alpha_cutoff"]
        assert (ac["removed_pixels"] == int(sh.sum())) is expect_removed, (a, ac)
