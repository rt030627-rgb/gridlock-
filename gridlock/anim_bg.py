"""GridLock 3.0 — animation background handling (owner real-machine re-check 2026-12-31).

``--background keep|remove|auto`` (MCP ``animate(background=...)``):

* ``keep``   — leave the background alone; nothing is made transparent.
* ``remove`` — one background model is estimated from the **whole set** (the
  temporal median of every pixel, fitted on the border band of the pixels that do
  not move) and the same model is applied to **every** frame, so the background
  cannot flicker frame by frame.  Motion across the set tells backdrop from subject:
  a pixel that changes is the effect, not the backdrop.
* ``auto``   — the existing behaviour: Stage A's own A0 decides per frame.

Nothing is decided silently.  The chosen mode, the model, the reason and the
per-frame numbers (removed background, enclosed holes, leftover background
blobs, edge residue) are reported in the JSON ``background`` object and in
``warnings``.

When the model is not confident — it does not explain the static backdrop, it
matches the moving subject, the cut runs through a gradient, background is left
behind — the run does not half-remove anything: it falls back to ``keep`` and
says so (``background.fallback`` + warning).  Per frame the JSON reports how much
of the moving subject survived (``subject_kept_ratio``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .color_arr import oklab_to_rgb8_arr, rgb8_to_oklab_arr
from .preprocess import ALPHA_TRANSPARENT, A0Result, step_a0
from .topology import label_components

BG_MODES = ("auto", "keep", "remove")

# --- model estimation (reference frame) --------------------------------------
BORDER_BAND = 2                 # px of the reference frame border sampled
SOLID_MIN_SUPPORT = 0.20        # share of the border band that must agree
GRADIENT_MIN_SUPPORT = 0.60     # share of the border band the smooth field fits
GRADIENT_MAX_RANGE = 0.25       # OKLab ΔE: a background gradient is a subtle field,
                                # not a bright glow that reaches the border
TAU_MIN = 0.03                  # OKLab ΔE: tightest background tolerance
TAU_MAX = 0.10                  # OKLab ΔE: loosest background tolerance
TAU_NOISE_MARGIN = 0.008
TAU_SOFT_MULT = 2.0             # glow band upper bound = tau * this

# --- per-frame removal --------------------------------------------------------
BLEND_RESIDUAL_SRGB = 14.0      # 0..255: a glow pixel must sit on the bg→core line
BLEND_MIN_T = 0.02
BLEND_MAX_T = 0.98
BLEND_RADIUS = 2                # px window used to find the solid core colour
MIN_HOLE_PX = 6                 # enclosed background pocket must be at least this big
HOLE_P50_TAU_FRAC = 0.8         # a hole must match the background (median)
HOLE_P90_TAU_FRAC = 0.98        # ... and almost every one of its pixels

# --- confidence gate (set level) ---------------------------------------------
MIN_REMOVED_RATIO = 0.02        # median share of the frame the model must remove
MIN_FG_RATIO = 0.02             # the best frame must keep at least this much
LEFTOVER_BG_MAX_RATIO = 0.05    # leftover bg-coloured fg px / fg px -> warning
LEFTOVER_BG_HARD_RATIO = 0.5     # half the foreground is bg-coloured -> reject
SUBJECT_FRAGMENT_SHARE_MAX = 0.05  # frames allowed below the moving-survive gate
# Owner re-check 9 (2026-12-31 19:43): real moving_ratio was 0.7225 / 0.7872 / 0.7450 for
# Magic_circle / Shadow_slash / Pixel_art (all correct) and 0.9365 for Necromancy, where
# the motion map had swallowed the floor texture.  Above this share the motion map can
# no longer tell the subject from the backdrop, so it cannot excuse a gradient cut.
MOTION_RATIO_MAX = 0.85
EDGE_RESIDUE_MAX_RATIO = 0.5    # opaque edge px still within tau_soft / edge px
EDGE_SOFT_MAX_RATIO = 0.5       # opaque edge px within 2*tau (cut through a gradient)
EDGE_SOFT_MULT = 2.0

# --- motion (whole set) -------------------------------------------------------
# The backdrop does not move, the effect does.  A pixel that changes across the set
# is subject, not background — the reference frame alone can be all effect.
MOTION_MAX_FRAMES = 24          # frames sampled to build the motion map
MOTION_TAU = 0.06               # OKLab ΔE: a pixel counts as changed at this distance
MOTION_FRAME_FRAC = 0.10        # changed in at least this share of sampled frames
MOTION_PEAK_TAU = 0.20          # ... or changed this much at least once
STATIC_BORDER_MIN_FRAC = 0.15   # share of the border band that must be static
SUBJECT_KEEP_MIN = 0.5          # share of the moving subject that must survive remove
STATIC_EXPLAIN_MIN = 0.5        # share of the static backdrop the model must explain
MIN_SUBJECT_FRAC = 0.002        # below this share of the frame the motion gate is skipped

# --- soft edge (--background-edge soft) --------------------------------------
# Hard cut: a pixel at d <= tau is background, anything further is opaque.  When the
# subject is a soft glow fading into the background, that cut leaves a halo of
# near-background pixels at full opacity.  Soft edge fades the rim band instead:
# alpha ramps 0 -> 1 across tau .. tau_soft.  The un-multiply is capped so a tiny
# alpha cannot blow the colour up to white.
BG_EDGE_MODES = ("hard", "soft")
FADE_MIN_ALPHA = 0.25           # floor for the un-multiply (colour = B + (C-B)/a)
FADE_KEEP_ALPHA = 0.5           # a faded rim px counts as kept above this alpha
FADE_MAX_FG_RATIO = 0.5         # more of the foreground faded than this -> not a rim
SUBJECT_OPAQUE_MIN = 0.5        # share of the moving area still opaque after a soft fade
BAD_FRAME_SHARE_MAX = 0.05      # up to this share of frames may fall below the soft gate


# ----------------------------------------------------------------------------
# small helpers
# ----------------------------------------------------------------------------

def _border_band(h: int, w: int, width: int = 1) -> np.ndarray:
    m = np.zeros((h, w), dtype=bool)
    width = max(1, min(int(width), h, w))
    m[:width, :] = True
    m[-width:, :] = True
    m[:, :width] = True
    m[:, -width:] = True
    return m


def _dilate(mask: np.ndarray, iters: int = 1) -> np.ndarray:
    out = mask.copy()
    for _ in range(max(0, int(iters))):
        g = out.copy()
        g[1:, :] |= out[:-1, :]
        g[:-1, :] |= out[1:, :]
        g[:, 1:] |= out[:, :-1]
        g[:, :-1] |= out[:, 1:]
        out = g
    return out


def _box_mean(mask: np.ndarray, radius: int = 1) -> np.ndarray:
    """Mean of a boolean mask over a (2r+1)x(2r+1) window (edge pixels count as False)."""
    a = mask.astype(np.float32)
    acc = np.zeros_like(a)
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            acc += _shift2(a, dy, dx, 0.0)
    return acc / float((2 * radius + 1) ** 2)


def _shift2(a: np.ndarray, dy: int, dx: int, fill: float = 0.0) -> np.ndarray:
    """Shift a 2-D (or HxWxC) array by (dy, dx); uncovered pixels take ``fill``."""
    h, w = a.shape[:2]
    out = np.full_like(a, fill)
    ys0, ys1 = max(0, dy), min(h, h + dy)
    xs0, xs1 = max(0, dx), min(w, w + dx)
    if ys1 > ys0 and xs1 > xs0:
        out[ys0:ys1, xs0:xs1] = a[ys0 - dy:ys1 - dy, xs0 - dx:xs1 - dx]
    return out


def _flood_multi(passable: np.ndarray, seeds: np.ndarray) -> np.ndarray:
    """4-connected fill from many seeds at once (same set as ``_flood_fill_bool``).

    Speed / worst case (2027-01-01): the Python span fill took 4 ms on a clean frame
    but 230-310 ms on a noisy mask (a busy border band).  The vectorised row-run
    labeler in topology.py gives the identical component set — a pixel is filled iff
    its 4-connected component of ``passable`` contains a seed — in 3-14 ms on both.
    """
    from .topology import label_components

    m = passable & np.asarray(seeds, dtype=bool)
    if not m.any():
        return np.zeros(passable.shape, dtype=bool)
    lab, n = label_components(passable, conn8=False)
    if n == 0:
        return np.zeros(passable.shape, dtype=bool)
    hit = np.unique(lab[m])
    hit = hit[hit > 0]
    if hit.size == 0:
        return np.zeros(passable.shape, dtype=bool)
    return np.isin(lab, hit)


def _hex(rgb: tuple[int, int, int]) -> str:
    return "#%02X%02X%02X" % (int(rgb[0]), int(rgb[1]), int(rgb[2]))


# ----------------------------------------------------------------------------
# model
# ----------------------------------------------------------------------------

@dataclass
class BgModel:
    kind: str = "uncertain"          # alpha | solid | gradient | uncertain
    color_lab: tuple[float, float, float] | None = None
    color_rgb: tuple[int, int, int] | None = None
    field_lab: np.ndarray | None = None      # (h, w, 3) smooth background field
    field_rgb: np.ndarray | None = None      # (h, w, 3) float sRGB 0..255
    tau: float = TAU_MIN
    tau_soft: float = TAU_MIN * TAU_SOFT_MULT
    noise: float = 0.0
    border_support: float = 0.0
    confidence: float = 0.0
    reason: str = ""

    def bg_srgb(self, h: int, w: int) -> np.ndarray:
        """Background colour (float sRGB 0..255) as a full-frame array."""
        if self.kind == "gradient" and self.field_rgb is not None:
            return self.field_rgb
        c = self.color_rgb or (0, 0, 0)
        return np.broadcast_to(np.asarray(c, dtype=np.float64)[None, None, :], (h, w, 3)).copy()

    def bg_srgb_window(self, h: int, w: int, y0: int, y1: int, x0: int, x1: int) -> np.ndarray:
        """Same values as ``bg_srgb(h, w)[y0:y1, x0:x1]`` without building the whole frame."""
        if self.kind == "gradient" and self.field_rgb is not None:
            return self.field_rgb[y0:y1, x0:x1]
        c = self.color_rgb or (0, 0, 0)
        return np.broadcast_to(np.asarray(c, dtype=np.float64)[None, None, :],
                               (y1 - y0, x1 - x0, 3)).copy()

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "model": self.kind,
            "tau": round(float(self.tau), 4),
            "tau_soft": round(float(self.tau_soft), 4),
            "noise": round(float(self.noise), 4),
            "border_support": round(float(self.border_support), 3),
            "confidence": round(float(self.confidence), 3),
            "reason": self.reason,
        }
        if self.kind == "gradient" and self.field_rgb is not None:
            h, w = self.field_rgb.shape[:2]
            c = self.field_rgb[h // 2, w // 2]
            out["color"] = _hex((int(round(c[0])), int(round(c[1])), int(round(c[2]))))
            out["field"] = "smooth"
        elif self.color_rgb is not None:
            out["color"] = _hex(self.color_rgb)
        return out


def _distance(lab: np.ndarray, model: BgModel) -> np.ndarray:
    if model.kind == "gradient" and model.field_lab is not None:
        ref = model.field_lab
    else:
        c = model.color_lab or (0.0, 0.0, 0.0)
        ref = np.asarray(c, dtype=np.float64)[None, None, :]
    diff = lab - ref
    return np.sqrt((diff * diff).sum(-1))


def _quad_design(xs: np.ndarray, ys: np.ndarray, w: int, h: int) -> np.ndarray:
    """Quadratic design matrix over normalised coordinates (1, x, y, x^2, y^2, xy)."""
    xn = (xs.astype(np.float64) / max(1.0, w - 1.0)) * 2.0 - 1.0
    yn = (ys.astype(np.float64) / max(1.0, h - 1.0)) * 2.0 - 1.0
    return np.stack([np.ones_like(xn), xn, yn, xn * xn, yn * yn, xn * yn], axis=1)


def _solid_model(lab: np.ndarray, bl: np.ndarray, band: np.ndarray, h: int, w: int) -> BgModel | None:
    """Flat background colour: densest 0.05 OKLab bin on the border band, median refined."""
    q = np.round(bl / 0.05).astype(np.int64)
    _uniq, inv, counts = np.unique(q, axis=0, return_inverse=True, return_counts=True)
    top = int(np.argmax(counts))
    med = np.median(bl[inv == top], axis=0)
    for _ in range(3):
        d = np.linalg.norm(bl - med, axis=1)
        inl = d <= 0.10
        if int(inl.sum()) < 8:
            break
        new = np.median(bl[inl], axis=0)
        if np.allclose(new, med, atol=1e-6):
            break
        med = new
    d = np.linalg.norm(bl - med, axis=1)
    inl = d <= 0.06
    support = float(inl.mean())
    if support < SOLID_MIN_SUPPORT:
        return None
    p90 = float(np.percentile(d[inl], 90)) if inl.any() else 0.0
    noise = float(np.percentile(d[inl], 99)) if inl.any() else 0.0
    tau = float(np.clip(max(TAU_MIN, p90 + TAU_NOISE_MARGIN), TAU_MIN, TAU_MAX))
    rgb = oklab_to_rgb8_arr(np.asarray(med, dtype=np.float64)[None, None, :])[0, 0]
    return BgModel(
        kind="solid",
        color_lab=(float(med[0]), float(med[1]), float(med[2])),
        color_rgb=(int(rgb[0]), int(rgb[1]), int(rgb[2])),
        tau=tau, tau_soft=tau * TAU_SOFT_MULT, noise=noise,
        border_support=support,
        confidence=round(min(1.0, support / 0.6), 3),
        reason=f"border colour matches on {support * 100:.0f}% of the border band",
    )


def _gradient_model(bl: np.ndarray, band: np.ndarray, h: int, w: int) -> BgModel | None:
    """Smooth background field: robust quadratic OKLab fit over the border band."""
    ys_b, xs_b = np.nonzero(band)
    X = _quad_design(xs_b, ys_b, w, h)
    inl_mask = np.ones(bl.shape[0], dtype=bool)
    coef = None
    for _ in range(3):
        if int(inl_mask.sum()) < 12:
            break
        coef, *_ = np.linalg.lstsq(X[inl_mask], bl[inl_mask], rcond=None)
        resid = np.sqrt(((bl - X @ coef) ** 2).sum(-1))
        new_mask = resid <= 0.05
        if np.array_equal(new_mask, inl_mask):
            break
        inl_mask = new_mask
    if coef is None or int(inl_mask.sum()) < 12:
        return None
    resid = np.sqrt(((bl - X @ coef) ** 2).sum(-1))
    support = float((resid <= 0.06).mean())
    if support < GRADIENT_MIN_SUPPORT:
        return None
    p90 = float(np.percentile(resid[inl_mask], 90))
    noise = float(np.percentile(resid[inl_mask], 99))
    tau = float(np.clip(max(TAU_MIN, p90 + TAU_NOISE_MARGIN), TAU_MIN, TAU_MAX))
    yy, xx = np.mgrid[0:h, 0:w]
    Xf = _quad_design(xx.ravel(), yy.ravel(), w, h)
    field = (Xf @ coef).reshape(h, w, 3)
    # A background gradient is a subtle field.  A bright glow that reaches the border is
    # also smooth, but its range is large: do not mistake the effect for a backdrop.
    fmed = np.median(field.reshape(-1, 3), axis=0)
    frange = float(np.percentile(np.sqrt(((field - fmed) ** 2).sum(-1)), 95))
    if frange > GRADIENT_MAX_RANGE:
        return None
    field_rgb = oklab_to_rgb8_arr(field).astype(np.float64)
    return BgModel(
        kind="gradient", field_lab=field, field_rgb=field_rgb,
        tau=tau, tau_soft=tau * TAU_SOFT_MULT, noise=noise,
        border_support=support,
        confidence=round(min(1.0, support / 0.85), 3),
        reason=(f"smooth background field fits {support * 100:.0f}% of the border band "
                f"(range {frange:.2f})"),
    )


@dataclass
class MotionInfo:
    """Which pixels move across the whole set (the subject) and which stay put (backdrop)."""

    moving: np.ndarray
    sampled: int = 0
    moving_px: int = 0
    moving_ratio: float = 0.0
    median_lab: np.ndarray | None = None
    median_rgb: np.ndarray | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "sampled_frames": int(self.sampled),
            "moving_px": int(self.moving_px),
            "moving_ratio": round(float(self.moving_ratio), 4),
        }


def motion_map(frames, max_frames: int = MOTION_MAX_FRAMES) -> MotionInfo:
    """Pixels that change across the set.

    Per pixel: the OKLab distance from that pixel's temporal median is taken on up to
    ``max_frames`` evenly spaced frames.  A pixel is *moving* when it differs in at
    least :data:`MOTION_FRAME_FRAC` of them, or by more than :data:`MOTION_PEAK_TAU`
    at least once.  A single frame (or a still set) has no motion at all.
    """
    n = len(frames)
    h, w = frames[0].rgba.shape[:2]
    if n < 2:
        return MotionInfo(moving=np.zeros((h, w), dtype=bool), sampled=n)
    idx = np.unique(np.linspace(0, n - 1, min(n, max_frames)).round().astype(int))
    labs = np.stack([rgb8_to_oklab_arr(frames[int(i)].rgba[:, :, :3]).astype(np.float32)
                     for i in idx])
    # Lower order statistic, not the mean of the two middle values: a pixel the
    # effect covers in exactly half the frames must still resolve to one real
    # colour (a blend of backdrop and effect would look like motion everywhere).
    k = (labs.shape[0] - 1) // 2
    med = np.partition(labs, k, axis=0)[k]
    d = np.sqrt(((labs - med) ** 2).sum(-1))
    active = (d > MOTION_TAU).mean(0)
    peak = d.max(0)
    moving = (active >= MOTION_FRAME_FRAC) | (peak > MOTION_PEAK_TAU)
    med64 = med.astype(np.float64)
    return MotionInfo(moving=moving, sampled=int(len(idx)), moving_px=int(moving.sum()),
                      moving_ratio=float(moving.mean()), median_lab=med64,
                      median_rgb=oklab_to_rgb8_arr(med64))


def build_bg_models(rgba: np.ndarray, *, alpha_threshold: int = ALPHA_TRANSPARENT,
                    static_mask: np.ndarray | None = None) -> list[BgModel]:
    """All background models that fit the reference frame, best first.

    ``solid``    — the border band is dominated by one colour (an effect may cover part
                   of the border; a share of :data:`SOLID_MIN_SUPPORT` is enough).
    ``gradient`` — the border band is a smooth colour field (quadratic in OKLab, fitted
                   robustly so an effect on part of the border is ignored).
    ``alpha``    — the frame already carries a transparent background.
    Empty list   — nothing fits (the caller falls back to keep).
    """
    h, w = rgba.shape[:2]
    a = rgba[:, :, 3].astype(np.int32)
    transparent = a < alpha_threshold
    if transparent.any() and (1.0 - float(transparent.mean())) < 0.999:
        return [BgModel(kind="alpha", confidence=1.0, border_support=1.0,
                        reason="the frame already has a transparent background")]
    lab = rgb8_to_oklab_arr(rgba[:, :, :3])
    band_all = _border_band(h, w, BORDER_BAND)
    band = band_all if static_mask is None else (band_all & static_mask)
    # The border must be mostly static: if the effect sweeps over the border the
    # reference frame's border colour is the effect, not the backdrop.
    if int(band.sum()) < max(24, int(STATIC_BORDER_MIN_FRAC * int(band_all.sum()))):
        return []
    bl = lab[band]
    if bl.shape[0] == 0:
        return []
    out: list[BgModel] = []
    solid = _solid_model(lab, bl, band, h, w)
    if solid is not None:
        out.append(solid)
    grad = _gradient_model(bl, band, h, w)
    if grad is not None:
        out.append(grad)
    return out


def build_bg_model(rgba: np.ndarray, *, alpha_threshold: int = ALPHA_TRANSPARENT,
                   static_mask: np.ndarray | None = None) -> BgModel:
    """The single best background model for a reference frame (or ``uncertain``)."""
    models = build_bg_models(rgba, alpha_threshold=alpha_threshold, static_mask=static_mask)
    if models:
        return models[0]
    return BgModel(kind="uncertain", border_support=0.0, confidence=0.0,
                   reason="no background model fits the border band")


# ----------------------------------------------------------------------------
# per-frame application
# ----------------------------------------------------------------------------

@dataclass
class BgFrameOutcome:
    index: int
    rgba: np.ndarray | None = None       # prepared frame (alpha applied), None = unchanged
    fg: np.ndarray | None = None
    stats: dict[str, Any] = field(default_factory=dict)
    uncertain: str | None = None
    active: np.ndarray | None = None      # moving px that show the effect in this frame


def _accept_holes(cand: np.ndarray, d: np.ndarray, tau: float) -> tuple[np.ndarray | None, dict[str, Any]]:
    """Enclosed background-coloured pockets inside the effect (ring centres ...)."""
    info: dict[str, Any] = {"accepted": 0, "rejected": 0, "rejected_detail": []}
    if not cand.any():
        return None, info
    lab_cc, n = label_components(cand, conn8=False)
    if n == 0:
        return None, info
    areas = np.bincount(lab_cc.reshape(-1), minlength=n + 1)
    keep: list[int] = []
    for i in range(1, n + 1):
        a = int(areas[i])
        if a < MIN_HOLE_PX:
            info["rejected"] += 1
            continue
        sel = lab_cc == i
        dv = d[sel]
        p50 = float(np.percentile(dv, 50))
        p90 = float(np.percentile(dv, 90))
        if p50 <= tau * HOLE_P50_TAU_FRAC and p90 <= tau * HOLE_P90_TAU_FRAC:
            keep.append(i)
        else:
            info["rejected"] += 1
            if len(info["rejected_detail"]) < 8:
                ys, xs = np.nonzero(sel)
                info["rejected_detail"].append({
                    "pixels": a,
                    "bbox": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1],
                    "p50": round(p50, 4), "p90": round(p90, 4),
                })
    info["accepted"] = len(keep)
    if not keep:
        return None, info
    return np.isin(lab_cc, keep), info


def _max_neighbour(rgb: np.ndarray, d: np.ndarray, radius: int = BLEND_RADIUS):
    """For every pixel: the neighbour (within radius) with the largest background distance."""
    best_d = d.copy()
    best_rgb = rgb.copy()
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            if dx == 0 and dy == 0:
                continue
            sd = _shift2(d, dy, dx, -1.0)
            better = sd > best_d
            if not better.any():
                continue
            srgb = _shift2(rgb, dy, dx, 0.0)
            best_d = np.where(better, sd, best_d)
            best_rgb[better] = srgb[better]
    return best_d, best_rgb


def apply_bg_model(rgba: np.ndarray, model: BgModel, *, index: int = 0,
                   motion: MotionInfo | None = None,
                   edge_mode: str = "hard") -> BgFrameOutcome:
    """Remove ``model``'s background from one frame (same model → same cut every frame)."""
    h, w = rgba.shape[:2]
    lab = rgb8_to_oklab_arr(rgba[:, :, :3])
    d = _distance(lab, model)
    tau = float(model.tau)
    tau_soft = float(model.tau_soft)

    passable = d <= tau
    border = _border_band(h, w, 1)
    bg = _flood_multi(passable, border & passable)
    hole_mask, hole_info = _accept_holes(passable & ~bg, d, tau)
    hole_px = 0
    if hole_mask is not None:
        hole_px = int(hole_mask.sum())
        bg = bg | hole_mask

    fg = ~bg
    rgb_in = rgba[:, :, :3].astype(np.float64)
    rgb_out = rgb_in.copy()
    alpha = np.ones((h, w), dtype=np.float64)

    # --- glow / translucent fringe: blend between the background and a solid core
    # Speed (2027-01-01): the rim band is usually a thin ring (2% of the frame), so the
    # 5x5 neighbour search and the blend are evaluated on the band's bounding box
    # expanded by BLEND_RADIUS.  Every band pixel is at least BLEND_RADIUS inside that
    # box, so its neighbourhood is identical to the full-frame one → same numbers.
    glow_px = 0
    if fg.any() and bg.any():
        band = fg & (d <= tau_soft)
        if band.any():
            ys, xs = np.nonzero(band)
            r = BLEND_RADIUS
            y0 = max(0, int(ys.min()) - r); y1 = min(h, int(ys.max()) + r + 1)
            x0 = max(0, int(xs.min()) - r); x1 = min(w, int(xs.max()) + r + 1)
            core_d, core_rgb = _max_neighbour(rgb_in[y0:y1, x0:x1], d[y0:y1, x0:x1])
            cand = band[y0:y1, x0:x1] & (core_d > tau_soft)
            if cand.any():
                B = model.bg_srgb_window(h, w, y0, y1, x0, x1)
                v = core_rgb - B
                wv = rgb_in[y0:y1, x0:x1] - B
                vv = (v * v).sum(-1)
                t = np.where(vv > 1e-6, (wv * v).sum(-1) / np.maximum(vv, 1e-6), 0.0)
                resid = np.sqrt(((wv - t[..., None] * v) ** 2).sum(-1))
                ok = cand & (vv > 1e-6) & (t > BLEND_MIN_T) & (t < BLEND_MAX_T) & \
                    (resid <= BLEND_RESIDUAL_SRGB)
                if ok.any():
                    alpha[y0:y1, x0:x1][ok] = t[ok]
                    rgb_out[y0:y1, x0:x1][ok] = np.clip(B[ok] + wv[ok] / t[ok][:, None], 0.0, 255.0)
                    glow_px = int(ok.sum())

    # --- soft edge: fade the rim band instead of a hard cut --------------------
    fade_px = 0
    if edge_mode == "soft" and fg.any() and bg.any():
        band = fg & (d <= tau_soft) & (alpha >= 1.0)
        if band.any():
            ys, xs = np.nonzero(band)
            y0, y1 = int(ys.min()), int(ys.max()) + 1
            x0, x1 = int(xs.min()), int(xs.max()) + 1
            span = max(1e-6, tau_soft - tau)
            ramp = np.clip((d[y0:y1, x0:x1] - tau) / span, 0.0, 1.0)
            a = np.maximum(ramp, FADE_MIN_ALPHA)
            B = model.bg_srgb_window(h, w, y0, y1, x0, x1)
            wv = rgb_in[y0:y1, x0:x1] - B
            sub = band[y0:y1, x0:x1]
            alpha[y0:y1, x0:x1][sub] = ramp[sub]
            rgb_out[y0:y1, x0:x1][sub] = np.clip(B[sub] + wv[sub] / a[sub][:, None], 0.0, 255.0)
            fade_px = int(band.sum())

    a8 = np.clip(np.round(alpha * 255.0), 0, 255).astype(np.uint8)
    a8[bg] = 0

    # --- per-frame numbers ----------------------------------------------------
    edge = fg & _dilate(bg, 1)
    edge_px = int(edge.sum())
    # Edge residue = a thin opaque fringe right at the cut that is still close to the
    # background colour.  A solid subject that merely happens to be dark (its edge
    # neighbourhood is mostly foreground) is not residue.
    # Speed (2027-01-01): the 5x5 box mean is only read at edge pixels, so it is
    # computed on the edge bounding box expanded by the 2 px window.
    if edge_px:
        ys, xs = np.nonzero(edge)
        y0 = max(0, int(ys.min()) - 2); y1 = min(h, int(ys.max()) + 3)
        x0 = max(0, int(xs.min()) - 2); x1 = min(w, int(xs.max()) + 3)
        bg_near = np.zeros(bg.shape, dtype=np.float32)
        bg_near[y0:y1, x0:x1] = _box_mean(bg[y0:y1, x0:x1], 2)
    else:
        bg_near = np.zeros(bg.shape, dtype=np.float32)
    edge_residue = edge & (alpha >= 1.0) & (d <= tau_soft) & (bg_near >= 0.5)
    edge_residue_px = int(edge_residue.sum())
    # Soft boundary: the cut sits on a gradient (the colour only just left tau), so
    # the "edge" is not an object outline but a threshold inside a fade.
    edge_soft = edge & (alpha >= 1.0) & (d <= tau * EDGE_SOFT_MULT)
    edge_soft_px = int(edge_soft.sum())
    leftover = fg & (d <= tau)
    leftover_px = int(leftover.sum())
    leftover_blobs = 0
    if leftover_px:
        lab_cc, n = label_components(leftover, conn8=False)
        areas = np.bincount(lab_cc.reshape(-1), minlength=n + 1)
        leftover_blobs = int((areas[1:] >= 4).sum())

    fg_px = int(fg.sum())
    total = int(h * w)

    # --- did the cut eat the moving subject? ---------------------------------
    subject_px = 0
    subject_kept_px = 0
    subject_kept_ratio = 1.0
    static_px = 0
    static_matched_px = 0
    active_mask = None
    if motion is not None and motion.median_lab is not None:
        dev = np.sqrt(((lab - motion.median_lab) ** 2).sum(-1))
        active_mask = motion.moving & (dev > MOTION_TAU)
    if motion is not None:
        # Subject = the moving pixels that do not look like the backdrop in this frame.
        subject = motion.moving & (d > tau)
        subject_px = int(subject.sum())
        subject_kept_px = int((subject & fg).sum())
        if subject_px:
            subject_kept_ratio = round(subject_kept_px / subject_px, 4)
        # The backdrop does not move: the model must explain the static pixels.
        static = ~motion.moving
        static_px = int(static.sum())
        static_matched_px = int((static & (d <= tau)).sum())

    stats: dict[str, Any] = {
        "frame": int(index),
        "removed_px": int(bg.sum()),
        "removed_ratio": round(float(bg.mean()), 4),
        "fg_px": fg_px,
        "fg_ratio": round(fg_px / max(1, total), 4),
        "holes_removed": int(hole_info["accepted"]),
        "hole_px": hole_px,
        "holes_rejected": int(hole_info["rejected"]),
        "leftover_bg_px": leftover_px,
        "leftover_bg_blobs": leftover_blobs,
        "leftover_bg_ratio": round(leftover_px / fg_px, 4) if fg_px else 0.0,
        "edge_px": edge_px,
        "edge_residue_px": edge_residue_px,
        "edge_residue_ratio": round(edge_residue_px / edge_px, 4) if edge_px else 0.0,
        "edge_soft_px": edge_soft_px,
        "edge_soft_ratio": round(edge_soft_px / edge_px, 4) if edge_px else 0.0,
        # The cut sits inside a soft gradient (not an object outline).  Whether that
        # is fatal is decided at plan level: only when the moving subject does not
        # survive the cut (owner re-check 7, 2026-12-31 19:05).
        "edge_gradient": bool(edge_px and edge_soft_px / edge_px > EDGE_SOFT_MAX_RATIO),
        "glow_px": glow_px,
        "fade_px": fade_px,
        "fade_fg_ratio": round(fade_px / fg_px, 4) if fg_px else 0.0,
        "subject_px": subject_px,
        "subject_kept_px": subject_kept_px,
        "subject_kept_ratio": subject_kept_ratio,
        "moving_px": int(motion.moving.sum()) if motion is not None else 0,
        # Of the moving pixels that are foreground in THIS frame (the subject as it
        # is drawn now), how many are still fully opaque after the cut/fade?
        "moving_opaque_px": (int((motion.moving & fg & (a8 == 255)).sum())
                             if motion is not None else 0),
        "moving_opaque_ratio": (
            round(float((motion.moving & fg & (a8 == 255)).sum())
                  / int((motion.moving & fg).sum()), 4)
            if motion is not None and int((motion.moving & fg).sum()) else 1.0),
        # Owner re-check 8 (2026-12-31 19:21): "how much of what moved in the SOURCE
        # is still opaque after the cut, per frame".  The union-over-frames ratio
        # (moving_kept_ratio) let Necromancy through: a skill that is opaque in a
        # single frame counted as kept while its body was gone in the rest.
        "moving_active_px": (int(active_mask.sum()) if active_mask is not None else 0),
        "moving_survive_ratio": (
            round(float((active_mask & (a8 == 255)).sum()) / int(active_mask.sum()), 4)
            if active_mask is not None and int(active_mask.sum()) else 1.0),
        "static_px": static_px,
        "static_matched_px": static_matched_px,
    }
    if hole_info["rejected_detail"]:
        stats["holes_rejected_detail"] = hole_info["rejected_detail"]

    uncertain = None
    if edge_px and edge_residue_px / edge_px > EDGE_RESIDUE_MAX_RATIO:
        uncertain = (f"edge residue {edge_residue_px}/{edge_px} opaque edge px still "
                     f"within tau_soft of the background")
    elif subject_px >= MIN_SUBJECT_FRAC * total and subject_kept_ratio < SUBJECT_KEEP_MIN:
        uncertain = (f"the cut removed the moving subject: only {subject_kept_px} of "
                     f"{subject_px} moving px remain ({subject_kept_ratio:.0%})")

    out_rgba = rgba.copy()
    out_rgba[:, :, 3] = a8
    out_rgba[:, :, :3] = np.clip(np.round(rgb_out), 0, 255).astype(np.uint8)
    return BgFrameOutcome(index=int(index), rgba=out_rgba, fg=fg, stats=stats,
                          uncertain=uncertain, active=active_mask)


# ----------------------------------------------------------------------------
# plan (model + gate over the whole set)
# ----------------------------------------------------------------------------

@dataclass
class BgPlan:
    requested: str = "auto"
    chosen: str = "auto"             # remove | keep | alpha | auto
    model: BgModel | None = None
    source: str = "a0"               # a0 | ref_frame
    frames: list[dict[str, Any]] = field(default_factory=list)
    prepared: list[BgFrameOutcome | None] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    fallback_reason: str | None = None
    auto_modes: dict[str, int] = field(default_factory=dict)
    auto_ref_mode: str | None = None
    motion: dict[str, Any] | None = None
    moving_kept: dict[str, Any] | None = None
    edge_mode: str = "hard"
    edge_requested: str | None = None
    edge_downgraded: bool = False
    edge_downgrade_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "requested": self.requested,
            "chosen": self.chosen,
            "source": self.source,
            "edge_mode": self.edge_mode,
            "edge_requested": self.edge_requested or self.edge_mode,
            "edge_downgraded": bool(self.edge_downgraded),
            "fallback": self.fallback_reason is not None,
        }
        if self.edge_downgraded and self.edge_downgrade_reason:
            out["edge_downgrade_reason"] = self.edge_downgrade_reason
        if self.fallback_reason:
            out["fallback_reason"] = self.fallback_reason
        if self.model is not None:
            out.update(self.model.to_dict())
        if self.auto_ref_mode is not None:
            out["ref_bg_mode"] = self.auto_ref_mode
            out["frame_bg_modes"] = dict(self.auto_modes)
        if self.motion is not None:
            out["motion"] = self.motion
        if self.moving_kept is not None:
            out.update(self.moving_kept)
        if self.frames:
            out["frames"] = self.frames
            out["summary"] = {
                "frames": len(self.frames),
                "removed_ratio_min": min(f["removed_ratio"] for f in self.frames),
                "removed_ratio_median": round(float(np.median(
                    [f["removed_ratio"] for f in self.frames])), 4),
                "holes_removed": int(sum(f["holes_removed"] for f in self.frames)),
                "leftover_bg_px": int(sum(f["leftover_bg_px"] for f in self.frames)),
                "leftover_bg_blobs": int(sum(f["leftover_bg_blobs"] for f in self.frames)),
                "edge_residue_px": int(sum(f["edge_residue_px"] for f in self.frames)),
                "edge_soft_px": int(sum(f.get("edge_soft_px", 0) for f in self.frames)),
                "edge_px": int(sum(f["edge_px"] for f in self.frames)),
                "glow_px": int(sum(f["glow_px"] for f in self.frames)),
                "fade_fg_ratio_median": round(float(np.median(
                    [f.get("fade_fg_ratio", 0.0) for f in self.frames])), 4),
                "moving_opaque_ratio_median": round(float(np.median(
                    [f.get("moving_opaque_ratio", 1.0) for f in self.frames])), 4),
                "moving_opaque_ratio_min": round(float(min(
                    (f.get("moving_opaque_ratio", 1.0) for f in self.frames
                     if int(f.get("moving_px", 0)) > 0), default=1.0)), 4),
                "moving_opaque_ratio_p10": round(float(np.percentile(
                    [f.get("moving_opaque_ratio", 1.0) for f in self.frames
                     if int(f.get("moving_px", 0)) > 0] or [1.0], 10)), 4),
                "moving_opaque_bad_frame_share": round(float(np.mean(
                    [f.get("moving_opaque_ratio", 1.0) < SUBJECT_OPAQUE_MIN
                     for f in self.frames if int(f.get("moving_px", 0)) > 0] or [False])), 4),
                "fade_fg_ratio_max": round(float(max(
                    (f.get("fade_fg_ratio", 0.0) for f in self.frames), default=0.0)), 4),
                "fade_fg_bad_frame_share": round(float(np.mean(
                    [f.get("fade_fg_ratio", 0.0) > FADE_MAX_FG_RATIO
                     for f in self.frames] or [False])), 4),
                "subject_px": int(sum(f.get("subject_px", 0) for f in self.frames)),
                "subject_kept_ratio_min": round(float(min(
                    (f.get("subject_kept_ratio", 1.0) for f in self.frames), default=1.0)), 4),
                "static_matched_ratio": round(float(
                    sum(f.get("static_matched_px", 0) for f in self.frames)
                    / max(1, sum(f.get("static_px", 0) for f in self.frames))), 4),
            }
        return out


def _keep_plan(requested: str, n: int, reason: str) -> BgPlan:
    return BgPlan(requested=requested, chosen="keep", source="request",
                  prepared=[None] * n, warnings=[f"background: {reason}"])


def keep_a0(rgba: np.ndarray) -> A0Result:
    """A0 for ``--background keep``: no background removal, alpha still respected."""
    a0 = step_a0(rgba)
    a = rgba[:, :, 3].astype(np.int32)
    if not ((a < ALPHA_TRANSPARENT).any() and (a >= ALPHA_TRANSPARENT).mean() < 0.999):
        a0.fg = np.ones(a0.fg.shape, dtype=bool)
    a0.bg_mode = "keep"
    a0.bg_confidence = 1.0
    a0.warnings = []
    return a0


def plan_background(anim, ref_index: int, requested: str,
                    edge_mode: str = "hard") -> BgPlan:
    """Decide (once, for the whole set) what to do with the background."""
    n = anim.count
    if requested == "auto":
        return BgPlan(requested="auto", chosen="auto", source="a0",
                      prepared=[None] * n, edge_mode=edge_mode)
    if requested == "keep":
        return BgPlan(requested="keep", chosen="keep", source="request",
                      prepared=[None] * n, edge_mode=edge_mode)

    # requested == "remove"
    mot = motion_map(anim.frames)
    if mot.median_rgb is not None:
        # The backdrop is what a pixel shows most of the time: fit on the temporal
        # median image, not on one frame that may be all effect.
        fit_rgba = np.dstack([mot.median_rgb,
                              np.full(mot.median_rgb.shape[:2], 255, dtype=np.uint8)])
    else:
        fit_rgba = anim.frames[ref_index].rgba
    static = ~mot.moving
    models = build_bg_models(fit_rgba, static_mask=static)
    if not models and mot.moving_px:
        # Every border pixel moved at some point (a full-frame flash): the median
        # image is still the backdrop, so fit on its whole border band.
        models = build_bg_models(fit_rgba, static_mask=None)
    if not models:
        reason = ("no background model fits the static border band"
                  if mot.moving_px else "no background model fits the border band")
        plan = _keep_plan("remove", n, reason)
        plan.edge_mode = edge_mode
        plan.model = BgModel(kind="uncertain", reason=reason)
        plan.source = "ref_frame"
        plan.motion = mot.to_dict()
        plan.fallback_reason = reason
        plan.warnings = [f"background_remove_uncertain: {reason} (fell back to keep)"]
        return plan
    if models[0].kind == "alpha":
        return BgPlan(requested="remove", chosen="alpha", model=models[0], source="ref_frame",
                      prepared=[None] * n, edge_mode=edge_mode,
                      warnings=["background: frames already carry transparency; "
                                "nothing to remove"])

    def _attempt(edge: str) -> BgPlan:
        first_reason: str | None = None
        first_stats: list[dict[str, Any]] = []
        first_model: BgModel | None = None
        first_mv: dict[str, Any] | None = None
        for model in models:
            outcomes: list[BgFrameOutcome | None] = []
            stats: list[dict[str, Any]] = []
            for i in range(n):
                oc = apply_bg_model(anim.frames[i].rgba, model, index=i, motion=mot,
                                    edge_mode=edge)
                outcomes.append(oc)
                stats.append(oc.stats)

            # Owner re-check 8 (2026-12-31 19:21): "the share of the area that moved in
            # the SOURCE that is still opaque in the output".  The old denominator
            # (active = moving & dev>MOTION_TAU) let Necromancy through: a skill that
            # was opaque somewhere counted as kept while its body was gone.  Use the
            # whole moving mask as the denominator.
            on_cnt = np.zeros(mot.moving.shape, dtype=np.int32)
            op_cnt = np.zeros(mot.moving.shape, dtype=np.int32)
            for oc in outcomes:
                if oc is None or oc.rgba is None or oc.active is None:
                    continue
                on_cnt += oc.active.astype(np.int32)
                op_cnt += (oc.active & (oc.rgba[:, :, 3] == 255)).astype(np.int32)
            # A pixel that moved in the source counts as kept only when it is opaque in
            # at least half of the frames where the effect shows there.  A glow that is
            # opaque in a single bright frame and cut in the rest does not count.
            kept_mask = (on_cnt > 0) & (op_cnt * 2 >= on_cnt)
            mv_px = int(mot.moving.sum())
            mv_kept = int((kept_mask & mot.moving).sum())
            mv_ratio = (mv_kept / mv_px) if mv_px else 1.0
            mot_ratio = float(mot.moving_ratio)
            motion_trusted = mot_ratio <= MOTION_RATIO_MAX
            mv_dict = {"moving_px": mv_px, "moving_on_px": int((on_cnt > 0).sum()),
                       "moving_kept_px": mv_kept,
                       "moving_kept_ratio": round(float(mv_ratio), 4),
                       "moving_ratio": round(mot_ratio, 4),
                       "motion_trusted": bool(motion_trusted)}
            has_mv = mv_px >= MIN_SUBJECT_FRAC * int(
                stats[0].get("fg_px", 0) + stats[0].get("removed_px", 0))
            subject_ok = has_mv and mv_ratio >= SUBJECT_KEEP_MIN

            reasons: list[str] = []
            removed = [s["removed_ratio"] for s in stats]
            fg = [s["fg_ratio"] for s in stats]
            med_removed = float(np.median(removed)) if removed else 0.0
            if med_removed < MIN_REMOVED_RATIO:
                reasons.append(f"the model removed almost nothing (median {med_removed:.3f} of the frame)")
            if max(fg) < MIN_FG_RATIO:
                reasons.append(f"the model removed everything (largest fg ratio {max(fg):.3f})")
            if has_mv and mv_ratio < SUBJECT_KEEP_MIN:
                reasons.append(
                    f"the cut removed the moving subject: only {mv_kept} of {mv_px} effect px "
                    f"survive in any frame ({mv_ratio:.0%})")
            grad_frames = [int(s.get("frame", k)) for k, s in enumerate(stats)
                           if s.get("edge_gradient")]
            grad_note: str | None = None
            if grad_frames:
                # Owner re-check 7 (2026-12-31 19:05): Magic_circle and Shadow_slash were
                # removed cleanly before, but the gradient gate now blocks them while
                # Necromancy must stay kept.  edge_soft_ratio alone cannot tell them
                # apart (77% / 84% / 79%).  Ask instead whether the MOVING subject
                # survives the cut: if it does, a cut through a glow fringe is fine.
                if not motion_trusted:
                    reasons.append(
                        f"frame {grad_frames[0]}: the cut runs through a gradient and the "
                        f"motion map covers {mot_ratio:.0%} of the frame — too much to tell "
                        f"the moving subject from the backdrop")
                elif subject_ok:
                    grad_note = (
                        f"the cut runs through a gradient on {len(grad_frames)} frame(s) "
                        f"(first: frame {grad_frames[0]}) but the moving subject survives "
                        f"({mv_kept}/{mv_px} moving px stay opaque, {mv_ratio:.0%})")
                elif not has_mv:
                    reasons.append(
                        f"frame {grad_frames[0]}: the cut runs through a gradient and there "
                        f"is no moving subject to check ({mv_px} moving px)")
                # when has_mv and not subject_ok the fragment reason above already fires
            lo_px = sum(int(s.get("leftover_bg_px", 0)) for s in stats)
            lo_fg = sum(int(s.get("fg_px", 0)) for s in stats)
            lo_ratio = (lo_px / lo_fg) if lo_fg else 0.0
            lo_note: str | None = None
            if lo_ratio > LEFTOVER_BG_HARD_RATIO:
                reasons.append(
                    f"leftover background is {lo_ratio:.0%} of the foreground "
                    f"({lo_px} px) — the cut is not a clean boundary")
            elif lo_ratio > LEFTOVER_BG_MAX_RATIO:
                lo_note = (
                    f"leftover background {lo_px} px ({lo_ratio:.0%} of the foreground) "
                    f"remained inside the foreground; kept as a warning")
            trust_note: str | None = None
            if not motion_trusted:
                # Owner re-check 10 (2026-12-31 19:57): the c823397 gate only sat on the
                # gradient path, so Necromancy slipped through the soft path with
                # motion_trusted=false and 'smooth background field fits 100% of the
                # border band'.  When the motion map covers the frame no motion-based
                # check can say the subject survived, on either edge.  The only basis
                # left is a flat backdrop colour (a smooth field can absorb a glow --
                # that is the cut that ate the skill).  Without it: keep.
                if model.kind == "solid":
                    trust_note = (
                        f"the motion map covers {mot_ratio:.0%} of the frame, so the cut "
                        f"rests on the flat backdrop colour alone (border band fit "
                        f"{model.border_support:.0%}, leftover {lo_ratio:.0%})")
                else:
                    reasons.append(
                        f"the motion map covers {mot_ratio:.0%} of the frame — too much to "
                        f"tell the moving subject from the backdrop, and the backdrop model "
                        f"is a {model.kind} field, not a flat colour — no basis to cut")
            st_total = sum(s.get("static_px", 0) for s in stats)
            st_match = sum(s.get("static_matched_px", 0) for s in stats)
            if st_total and st_match / st_total < STATIC_EXPLAIN_MIN:
                reasons.append(
                    f"the model does not explain the static backdrop: only "
                    f"{st_match / st_total:.0%} of static px are within tau of it")
            if edge == "soft" and stats:
                # Owner re-check 5 (2026-12-31 18:13): a median hides a destroyed opening.
                # On the real Necromancy the median was 0.67 while frame 0 was 0.06.
                # Judge the DISTRIBUTION: a soft fade may dip on a few frames (a thin
                # rim), but it may not wipe a whole run of frames.
                ff = [float(s.get("fade_fg_ratio", 0.0)) for s in stats]
                ff_bad = sum(1 for v in ff if v > FADE_MAX_FG_RATIO) / len(ff)
                if ff_bad > BAD_FRAME_SHARE_MAX or float(np.median(ff)) > FADE_MAX_FG_RATIO:
                    reasons.append(
                        f"the soft edge faded most of the foreground in {ff_bad:.0%} of "
                        f"frames (worst {max(ff):.0%}, median {np.median(ff):.0%})")
                mo_px = sum(int(s.get("moving_px", 0)) for s in stats)
                fg_total = sum(int(s.get("fg_px", 0)) + int(s.get("removed_px", 0))
                               for s in stats)
                if mo_px >= MIN_SUBJECT_FRAC * max(1, fg_total):
                    mo = [float(s.get("moving_opaque_ratio", 1.0)) for s in stats
                          if int(s.get("moving_px", 0)) > 0]
                    if mo:
                        mo_bad = sum(1 for v in mo if v < SUBJECT_OPAQUE_MIN) / len(mo)
                        mo_p10 = float(np.percentile(mo, 10))
                        mo_med = float(np.median(mo))
                        if (mo_bad > BAD_FRAME_SHARE_MAX or mo_p10 < SUBJECT_OPAQUE_MIN
                                or mo_med < SUBJECT_OPAQUE_MIN):
                            reasons.append(
                                f"the soft fade wiped the moving subject in {mo_bad:.0%} of "
                                f"frames (lowest {min(mo):.0%}, p10 {mo_p10:.0%}, median "
                                f"{mo_med:.0%} of the moving px stay opaque)")
            for oc in outcomes:
                if oc is not None and oc.uncertain:
                    reasons.append(f"frame {oc.index}: {oc.uncertain}")
                    break

            if not reasons:
                notes = [f"background: {x}" for x in (grad_note, lo_note, trust_note) if x]
                return BgPlan(requested="remove", chosen="remove", model=model, source="ref_frame",
                              frames=stats, prepared=outcomes, warnings=notes,
                              motion=mot.to_dict(), moving_kept=mv_dict, edge_mode=edge)
            if first_mv is None:
                first_mv = mv_dict
            if first_reason is None:
                first_reason = "; ".join(reasons)
                first_stats = stats
                first_model = model

        reason = first_reason or "background model was not confident"
        plan = _keep_plan("remove", n, reason)
        plan.edge_mode = edge_mode
        plan.model = first_model
        plan.source = "ref_frame"
        plan.frames = first_stats
        plan.motion = mot.to_dict()
        plan.moving_kept = first_mv
        plan.fallback_reason = reason
        plan.warnings = [f"background_remove_uncertain: {reason} (fell back to keep)"]
        return plan
    plan = _attempt(edge_mode)
    if edge_mode == "soft" and plan.chosen != "remove":
        # Owner re-check 6 (2026-12-31 18:29): a soft request must never be worse
        # than the hard cut.  If the soft edge is rejected, try the hard cut first;
        # only keep the background when the hard cut fails too.
        hard = _attempt("hard")
        if hard.chosen == "remove":
            hard.edge_mode = "hard"
            hard.edge_requested = "soft"
            hard.edge_downgraded = True
            hard.edge_downgrade_reason = plan.fallback_reason
            hard.warnings = [
                f"background_edge_downgraded: the soft edge failed "
                f"({plan.fallback_reason}); used the hard cut instead"]
            return hard
    return plan


def fill_auto_plan(plan: BgPlan, ref_mode: str, modes: dict[str, int]) -> BgPlan:
    """After an ``auto`` run: record what A0 actually chose."""
    plan.auto_ref_mode = ref_mode
    plan.auto_modes = dict(modes)
    if ref_mode == "needs_hitl":
        plan.chosen = "keep"
        plan.warnings = [f"background: auto kept the background (A0 needs_hitl on the "
                         f"reference frame); pass --background remove to remove it"]
    elif ref_mode == "alpha":
        plan.chosen = "alpha"
        plan.warnings = ["background: auto — the frames already carry transparency"]
    else:
        plan.chosen = "remove"
        plan.warnings = [f"background: auto removed the background (A0 bg_mode={ref_mode})"]
    return plan
