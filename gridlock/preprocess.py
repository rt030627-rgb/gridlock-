"""Stage A0 — input contract, header pre-check, background compositing (§4).

* Header dimension pre-check (max side 8192, total 16,000,000 px, 32 MB file).
* ``Image.MAX_IMAGE_PIXELS = 16_000_000`` and DecompressionBombWarning promoted.
* Background detection: alpha channel -> checkerboard -> solid chroma key.
* Returns a foreground mask (True = foreground) and a ``bg_mode``.
"""

from __future__ import annotations

import io
import os
import warnings
from dataclasses import dataclass, field

import numpy as np
from PIL import Image, ImageFile, ImageFilter

Image.MAX_IMAGE_PIXELS = 16_000_000
warnings.simplefilter("error", Image.DecompressionBombWarning)

MAX_SIDE = 8192
MAX_PIXELS = 16_000_000
MAX_FILE_BYTES = 32 * 1024 * 1024
ALPHA_TRANSPARENT = 13

E_ALPHA = {
    "E_INPUT_TOO_LARGE": "input exceeds size limits",
    "E_INPUT_ANIMATED": "animated input requires --split-anim",
    "E_INPUT_FORMAT": "unsupported input format",
    "E_INPUT_CMYK": "CMYK input is rejected",
}


class InputError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


@dataclass
class A0Result:
    rgba: np.ndarray                 # HxWx4 uint8
    fg: np.ndarray                   # HxW bool (True = foreground)
    bg_mode: str                     # "alpha" | "checker" | "solid" | "needs_hitl"
    bg_confidence: float = 1.0
    opacity: np.ndarray | None = None   # float32 0..1 per pixel (fg weight)
    warnings: list[str] = field(default_factory=list)
    trim_offset: tuple[int, int] = (0, 0)
    effective_tau: float | None = None   # gradient model: tau actually used
    effective_tau_reason: str | None = None   # gradient model: why tau is what it is
    tau_diag: dict | None = None               # gradient model: diagnostic numbers


def read_image_header(path: str | os.PathLike) -> tuple[int, int, str]:
    with open(path, "rb") as fh:
        size = os.fstat(fh.fileno()).st_size
        if size > MAX_FILE_BYTES:
            raise InputError("E_INPUT_TOO_LARGE", f"file is {size} bytes")
    with Image.open(path) as im:
        w, h = im.size
        fmt = (im.format or "").lower()
        if getattr(im, "is_animated", False):
            raise InputError("E_INPUT_ANIMATED", "animated image")
        if fmt not in ("png", "jpeg", "webp"):
            raise InputError("E_INPUT_FORMAT", fmt)
        if max(w, h) > MAX_SIDE or w * h > MAX_PIXELS:
            raise InputError("E_INPUT_TOO_LARGE", f"{w}x{h}")
        if im.mode == "CMYK":
            raise InputError("E_INPUT_CMYK", "CMYK")
    return w, h, fmt


def load_rgba(path: str | os.PathLike) -> np.ndarray:
    """Load an image as straight-alpha RGBA uint8, applying EXIF orientation."""
    w, h, _ = read_image_header(path)
    with Image.open(path) as im:
        if im.mode == "CMYK":
            raise InputError("E_INPUT_CMYK")
        try:
            from PIL import ImageOps

            im = ImageOps.exif_transpose(im)
        except Exception:
            pass
        if im.mode in ("I;16", "I;16B", "I;16L", "I"):
            arr = np.asarray(im, dtype=np.uint16)
            arr = (arr >> 8).astype(np.uint8)
            im = Image.fromarray(arr, mode="L")
        if im.mode == "P":
            im = im.convert("RGBA")
        elif im.mode not in ("RGBA",):
            im = im.convert("RGBA")
        arr = np.asarray(im, dtype=np.uint8).copy()
    if arr.shape[0] != h or arr.shape[1] != w:
        # EXIF transpose swapped dimensions — that is fine, but enforce limits again
        if max(arr.shape[:2]) > MAX_SIDE or arr.shape[0] * arr.shape[1] > MAX_PIXELS:
            raise InputError("E_INPUT_TOO_LARGE")
    return arr


def _checker_detect(rgba: np.ndarray) -> tuple[bool, tuple[int, int, int] | None]:
    """Detect a checkerboard background (§4.2).

    A checkerboard is two alternating colours on a square cell grid. Corner blocks
    alone miss it when the subject touches a corner (A-13), so the cell size is
    taken from the run length of the two dominant colours along the image border,
    then the alternation rate over the border band is required to be >= 0.75.
    """
    h, w = rgba.shape[:2]
    if w < 8 or h < 8:
        return False, None
    rgb = rgba[:, :, :3]

    # dominant colours along the 1px border (the checker colours, even if the
    # subject touches part of the border)
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]]).astype(np.int32)
    keys = border[:, 0] * 65536 + border[:, 1] * 256 + border[:, 2]
    vals, counts = np.unique(keys, return_counts=True)
    top = np.argsort(-counts)[:8]
    if len(top) < 2:
        return False, None
    c0k = int(vals[top[0]])
    c0 = np.array([(c0k >> 16) & 255, (c0k >> 8) & 255, c0k & 255], dtype=np.int32)
    c1 = None
    for t in top[1:]:
        vk = int(vals[t])
        v = np.array([(vk >> 16) & 255, (vk >> 8) & 255, vk & 255], dtype=np.int32)
        if np.abs(v - c0).max() >= 8:
            c1 = v
            break
    if c1 is None:
        return False, None

    def classify_row(strip: np.ndarray) -> np.ndarray:
        d0 = np.abs(strip.astype(np.int32) - c0).sum(axis=-1)
        d1 = np.abs(strip.astype(np.int32) - c1).sum(axis=-1)
        out = np.full(strip.shape[0], -1, dtype=np.int8)
        near0 = d0 <= 24
        near1 = (d1 <= 24) & ~near0
        out[near0] = 0
        out[near1] = 1
        return out

    # cell size from the run lengths of the top and left border
    runs: list[int] = []
    for strip in (rgb[0], rgb[:, 0]):
        cls = classify_row(strip)
        cur = 0
        prev = cls[0]
        for v in cls[1:]:
            if v == prev and v >= 0:
                cur += 1
            else:
                if prev >= 0 and cur >= 2:
                    runs.append(cur + 1)
                prev = v
                cur = 0
    if not runs:
        return False, None
    # most common run length is the checker cell
    rv, rc = np.unique(runs, return_counts=True)
    cell = int(rv[int(np.argmax(rc))])
    if cell < 2 or cell * 2 > min(h, w):
        return False, None

    # alternation rate over the full border band (2 cells wide)
    band = min(cell * 2, h, w)
    rates = []
    for region in (rgb[:band, :], rgb[-band:, :], rgb[:, :band], rgb[:, -band:]):
        cls = classify_row(region.reshape(-1, 3)).reshape(region.shape[:2])
        ys, xs = np.nonzero(cls >= 0)
        if ys.size < 8:
            continue
        par = ((ys // cell + xs // cell) % 2).astype(np.int8)
        pred = cls[ys, xs]
        r = max(float((pred == par).mean()), float((pred == (1 - par)).mean()))
        rates.append(r)
    if not rates or max(rates) < 0.75:
        return False, None
    return True, tuple(int(v) for v in c0)


def _bg_passable(rgba: np.ndarray, seed_lab: tuple[float, float, float], tau: float) -> np.ndarray:
    """v0.5.6: bool mask of pixels within OKLab tau of ``seed_lab`` (vectorised).

    Bit-identical to the old per-pixel ``delta_e_ok(seed_lab, srgb8_to_oklab(p)) <= tau``
    loop: the LUT path can differ by ~1e-15 from the scalar conversion, so any
    pixel within 1e-9 of the threshold is re-evaluated with the scalar function.
    Processed in row strips to stay inside the 16MP memory budget.
    """
    from .color_arr import rgb8_to_oklab_arr
    from .color_space import delta_e_ok, srgb8_to_oklab

    h, w = rgba.shape[:2]
    out = np.empty((h, w), dtype=bool)
    strip = max(1, 500_000 // max(1, w))
    l0, a0, b0 = float(seed_lab[0]), float(seed_lab[1]), float(seed_lab[2])
    eps = 1e-9
    for y0 in range(0, h, strip):
        y1 = min(h, y0 + strip)
        lab = rgb8_to_oklab_arr(rgba[y0:y1, :, :3])
        dl = lab[..., 0] - l0
        da = lab[..., 1] - a0
        db = lab[..., 2] - b0
        d = np.sqrt(dl * dl + da * da + db * db)
        m = d <= tau
        near = np.abs(d - tau) <= eps
        if near.any():
            ys, xs = np.nonzero(near)
            pix = rgba[y0:y1, :, :3]
            for yy, xx in zip(ys, xs):
                c = pix[yy, xx]
                m[yy, xx] = delta_e_ok(
                    seed_lab, srgb8_to_oklab((int(c[0]), int(c[1]), int(c[2])))) <= tau
        out[y0:y1] = m
    return out


# v0.5.6: a small fill (a sprite on a tiny palette) is cheaper per-pixel; a large
# one needs the vectorised passable mask.  The scalar fill stops at this many
# pixels and hands over to the vectorised path (same result either way).
_FLOOD_VECTORIZE_THRESHOLD = 4096


def _flood_small(rgba: np.ndarray, seed: tuple[int, int],
                 seed_lab: tuple[float, float, float], tau: float,
                 limit: int = _FLOOD_VECTORIZE_THRESHOLD) -> np.ndarray | None:
    """Per-pixel 4-connected fill; returns None once it exceeds ``limit`` pixels."""
    from .color_space import delta_e_ok, srgb8_to_oklab

    h, w = rgba.shape[:2]
    sy, sx = seed
    mask = np.zeros((h, w), dtype=bool)
    mask[sy, sx] = True
    stack = [(sy, sx)]
    n = 1
    while stack:
        y, x = stack.pop()
        for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
            if 0 <= ny < h and 0 <= nx < w and not mask[ny, nx]:
                c = rgba[ny, nx, :3]
                if delta_e_ok(seed_lab,
                              srgb8_to_oklab((int(c[0]), int(c[1]), int(c[2])))) <= tau:
                    mask[ny, nx] = True
                    stack.append((ny, nx))
                    n += 1
                    if n > limit:
                        return None
    return mask


def _flood_fill_bg(rgba: np.ndarray, seed: tuple[int, int], tau: float,
                   passable: np.ndarray | None = None,
                   passable_cache: dict | None = None) -> np.ndarray:
    """4-connected flood fill from seed over pixels within OKLab tau of the seed colour.

    v0.5.6: small regions stay on the scalar per-pixel fill; once a fill passes
    ``_FLOOD_VECTORIZE_THRESHOLD`` pixels the vectorised passable mask is built
    once per seed colour (cached in ``passable_cache``) and span-filled.
    """
    from .color_space import srgb8_to_oklab

    if passable is not None:
        return _flood_fill_bool(passable, seed)
    sy, sx = seed
    seed_lab = srgb8_to_oklab(tuple(int(v) for v in rgba[sy, sx, :3]))
    small = _flood_small(rgba, seed, seed_lab, tau)
    if small is not None:
        return small
    key = tuple(int(v) for v in rgba[sy, sx, :3])
    if passable_cache is not None and key in passable_cache:
        passable = passable_cache[key]
    else:
        passable = _bg_passable(rgba, seed_lab, tau)
        if passable_cache is not None:
            passable_cache[key] = passable
    return _flood_fill_bool(passable, seed)


def _flood_fill_bool(passable: np.ndarray, seed: tuple[int, int]) -> np.ndarray:
    """4-connected flood fill over a precomputed passable mask (span fill, v0.5.6).

    Same result as the per-pixel stack fill but each pop fills a whole horizontal
    run at once (the prior pixel loop took ~2.4 s on a 1344x756 image).
    """
    h, w = passable.shape
    sy, sx = seed
    out = np.zeros((h, w), dtype=bool)
    if not passable[sy, sx]:
        return out
    stack = [(sy, sx)]
    while stack:
        y, x = stack.pop()
        if out[y, x] or not passable[y, x]:
            continue
        row = passable[y] & ~out[y]
        if x > 0:
            fl = np.flatnonzero(~row[:x])
            l = int(fl[-1]) + 1 if fl.size else 0
        else:
            l = 0
        fr = np.flatnonzero(~row[x:])
        r = x + int(fr[0]) - 1 if fr.size else w - 1
        out[y, l:r + 1] = True
        for ny in (y - 1, y + 1):
            if 0 <= ny < h:
                sub = passable[ny, l:r + 1] & ~out[ny, l:r + 1]
                if sub.any():
                    pad = np.concatenate(([False], sub[:-1]))
                    for st in np.flatnonzero(sub & ~pad):
                        stack.append((ny, l + int(st)))
    return out



def _strip_blend_ring(rgba: np.ndarray, fg: np.ndarray, tau_bg: float = 0.06) -> np.ndarray:
    """Remove the 1px anti-alias / JPEG-ringing ring around a solid background (A-16).

    A ring pixel 4-adjacent to background that is a near-exact OKLab blend between the
    background colour and its interior foreground neighbour (t in [0.08, 0.92],
    residual <= 0.05) is a resampling/JPEG edge artifact, not a subject cell.
    v0.2.5 Step 2: the ring test is evaluated for all ring pixels at once with
    vectorised OKLab math (the per-pixel Python loop was the A0 bottleneck); the
    arithmetic is the same float64 expressions, so the accepted pixels are identical.
    """
    from .color_space import srgb8_to_oklab

    h, w = fg.shape
    if not fg.any() or fg.all():
        return fg
    bg_mask = ~fg
    bg_rgb = rgba[:, :, :3][bg_mask].mean(axis=0)
    c_bg = np.array(srgb8_to_oklab((float(bg_rgb[0]), float(bg_rgb[1]), float(bg_rgb[2]))),
                    dtype=np.float64)
    # interior = fg pixels whose 4 neighbours are all fg
    inner = fg.copy()
    inner[1:, :] &= fg[:-1, :]
    inner[:-1, :] &= fg[1:, :]
    inner[:, 1:] &= fg[:, :-1]
    inner[:, :-1] &= fg[:, 1:]
    out = fg.copy()

    ring = fg & ~inner
    if not ring.any():
        return out
    # ring pixel is adjacent to background? (bounds-checked shifts)
    bg_adj = np.zeros_like(ring)
    bg_adj[1:, :] |= bg_mask[:-1, :]
    bg_adj[:-1, :] |= bg_mask[1:, :]
    bg_adj[:, 1:] |= bg_mask[:, :-1]
    bg_adj[:, :-1] |= bg_mask[:, 1:]
    sel = ring & bg_adj
    ys, xs = np.nonzero(sel)
    if ys.size == 0:
        return out

    # interior 4-neighbours of the selected pixels (valid mask + RGB)
    nb_ok = np.zeros((ys.size, 4), dtype=bool)
    for j, (dy, dx) in enumerate(((-1, 0), (1, 0), (0, -1), (0, 1))):
        ny = ys + dy
        nx = xs + dx
        ok = (ny >= 0) & (ny < h) & (nx >= 0) & (nx < w)
        ok_idx = np.nonzero(ok)[0]
        nb_ok[ok_idx, j] = inner[ny[ok_idx], nx[ok_idx]]
    any_nb = nb_ok.any(axis=1)
    if not any_nb.any():
        return out

    # OKLab for all 4-neighbour pixels of the candidate ring pixels (vectorised)
    from .color_arr import rgb8_to_oklab_arr
    nyi = np.clip(ys[:, None] + np.array([-1, 1, 0, 0])[None, :], 0, h - 1)
    nxi = np.clip(xs[:, None] + np.array([0, 0, -1, 1])[None, :], 0, w - 1)
    nb_rgb = rgba[nyi, nxi, :3].astype(np.float64)  # (M, 4, 3)
    # OKLab of those pixels via the array helper (uint8 path)
    all_lab = rgb8_to_oklab_arr(nb_rgb.astype(np.uint8).reshape(-1, 3)).reshape(-1, 4, 3)

    cnt = nb_ok.sum(axis=1).astype(np.float64)
    c_in = np.where(nb_ok[:, :, None], all_lab, 0.0).sum(axis=1) / np.maximum(cnt, 1.0)[:, None]
    v = c_in - c_bg[None, :]
    nv = (v * v).sum(axis=1)
    valid = any_nb & (nv >= 1e-6)
    if not valid.any():
        return out
    ys, xs = ys[valid], xs[valid]
    v, nv = v[valid], nv[valid]
    p_rgb = rgba[ys, xs, :3]
    p_lab = rgb8_to_oklab_arr(p_rgb)
    dp = p_lab - c_bg[None, :]
    t = (dp * v).sum(axis=1) / nv
    resid = np.sqrt(((p_lab - (c_bg[None, :] + t[:, None] * v)) ** 2).sum(axis=1))
    hit = (t >= 0.08) & (t <= 0.92) & (resid <= 0.05)
    out[ys[hit], xs[hit]] = False
    return out


def noise_level(rgba: np.ndarray, max_rows: int = 64) -> tuple[float, float]:
    """Cheap noise probe on sampled rows (v0.2.5 Step 3).

    Returns (isolated_fraction, impulse_fraction) measured on up to 64 evenly
    spaced rows, 4-neighbour (interior) pixels only:
      * isolated_fraction — share of pixels differing from all four neighbours by
        more than 8 in some channel (gaussian_noise 0.47-0.80; every other
        calibration category <= 0.05; 1px pixel-art stripes 0.0)
      * impulse_fraction — near-black/near-white pixels (>40 from all four
        neighbours) (salt_pepper 0.0028-0.0049; others <= 0.0005)
    Calibrated on split=calibration (k=6, 8 originals) — see SPEC_AMENDMENTS
    v0.2.5 Step 3.
    """
    h = rgba.shape[0]
    if h < 3 or rgba.shape[1] < 3:
        return 0.0, 0.0
    step = max(1, h // max_rows)
    sub = rgba[::step, :, :3].astype(np.int16)
    if sub.shape[0] < 3:
        return 0.0, 0.0
    c = sub[1:-1, 1:-1]
    l = sub[1:-1, :-2]
    r = sub[1:-1, 2:]
    u = sub[:-2, 1:-1]
    d = sub[2:, 1:-1]
    dl = np.abs(c - l).max(axis=-1)
    dr = np.abs(c - r).max(axis=-1)
    du = np.abs(c - u).max(axis=-1)
    dd = np.abs(c - d).max(axis=-1)
    isolated = float(((dl > 8) & (dr > 8) & (du > 8) & (dd > 8)).mean())
    isimp = (c.max(axis=-1) <= 8) | (c.min(axis=-1) >= 247)
    diff = (dl > 40) & (dr > 40) & (du > 40) & (dd > 40)
    impulse = float((isimp & diff).mean())
    return isolated, impulse


# thresholds from the calibration sweep (SPEC_AMENDMENTS v0.2.5 Step 3)
NOISE_ISOLATED_THRESHOLD = 0.15
NOISE_IMPULSE_THRESHOLD = 0.0015


def denoise_if_noisy(rgba: np.ndarray) -> tuple[np.ndarray, bool]:
    """Conditional 3x3 median (v0.2.5 Step 3): only when the probe fires.

    Calibration: gaussian_noise 7/8 -> 8/8 and salt_pepper 6/8 -> 8/8, while the
    other 14 categories stay byte-identical. On the 16MP benchmark the probe
    returns 0 and the input is untouched.
    """
    isolated, impulse = noise_level(rgba)
    if isolated > NOISE_ISOLATED_THRESHOLD or impulse > NOISE_IMPULSE_THRESHOLD:
        out = np.asarray(Image.fromarray(rgba, "RGBA").filter(ImageFilter.MedianFilter(3))).copy()
        return out, True
    return rgba, False


def step_a0(rgba: np.ndarray, tau_bg: float = 0.06, alpha_threshold: int = ALPHA_TRANSPARENT,
            warnings_out: list[str] | None = None) -> A0Result:
    """Compute foreground mask and background mode from an RGBA array."""
    h, w = rgba.shape[:2]
    warns = warnings_out if warnings_out is not None else []
    rgba, _denoised = denoise_if_noisy(rgba)
    a = rgba[:, :, 3].astype(np.int32)
    transparent = a < alpha_threshold
    has_any_transparency = bool(transparent.any())
    non_transparent_frac = 1.0 - transparent.mean()

    if has_any_transparency and non_transparent_frac < 0.999:
        # alpha channel is meaningful
        fg = ~transparent
        return A0Result(rgba, fg, "alpha", 1.0, None, warns)

    # opaque image -> look for a background colour
    is_checker, corner = _checker_detect(rgba)
    if is_checker:
        # Both checker colours are background: cells of the same colour touch only
        # diagonally, so a single-colour 4-connected flood fill cannot cross them.
        # Build a passable mask over both corner colours and flood from the corner.
        from .color_space import srgb8_to_oklab, delta_e_ok

        c0 = tuple(int(v) for v in rgba[0, 0, :3])
        c1 = tuple(int(v) for v in rgba[0, w - 1, :3])
        if c0 == c1:
            c1 = corner or c1
        l0 = srgb8_to_oklab(c0)
        l1 = srgb8_to_oklab(c1)
        pix = rgba[:, :, :3].reshape(-1, 3)
        uniq, inv = np.unique(pix, axis=0, return_inverse=True)
        uniq_lab = np.array([srgb8_to_oklab((int(r), int(g), int(b))) for r, g, b in uniq])
        d0 = np.array([delta_e_ok(l, l0) for l in uniq_lab])
        d1 = np.array([delta_e_ok(l, l1) for l in uniq_lab])
        passable = (((d0 <= max(tau_bg, 0.02)) | (d1 <= max(tau_bg, 0.02)))[inv.reshape(-1)]).reshape(h, w)
        bg = _flood_fill_bool(passable, (0, 0))
        fg = ~bg
        frac = fg.mean()
        if frac < 0.01 or frac > 0.99:
            return A0Result(rgba, fg, "needs_hitl", 0.5, None, warns)
        return A0Result(rgba, fg, "checker", 0.9, None, warns)

    # solid chroma key: try corners  (v0.5.6: the passable mask depends only on the
    # seed colour, so corners that share a colour reuse one vectorised mask)
    best_mask = None
    best_area = -1
    _p_masks: dict[tuple[int, int, int], np.ndarray] = {}
    for seed in ((0, 0), (0, w - 1), (h - 1, 0), (h - 1, w - 1)):
        m = _flood_fill_bg(rgba, seed, tau_bg, passable_cache=_p_masks)
        area = int(m.sum())
        if area > best_area:
            best_area = area
            best_mask = m
    if best_mask is not None:
        fg = ~best_mask
        frac = float(fg.mean())
        # A-16: solid-background confidence is judged by corner consistency and the
        # 1px border band rather than a hard 60% foreground cut (a fat subject on a
        # plain background can legitimately exceed 60%).
        corners_bg = all(not bool(fg[cy, cx]) for cy, cx in ((0, 0), (0, w - 1), (h - 1, 0), (h - 1, w - 1)))
        border = np.zeros((h, w), dtype=bool)
        border[0, :] = border[-1, :] = border[:, 0] = border[:, -1] = True
        border_fg_rate = float(fg[border].mean())
        consistent = corners_bg and border_fg_rate <= 0.5
        if 0.01 <= frac <= 0.95 and best_area > 0.02 * h * w and consistent:
            fg = _strip_blend_ring(rgba, fg, tau_bg)
            return A0Result(rgba, fg, "solid", 0.8, None, warns)
        if frac < 0.01 or frac > 0.95 or not consistent:
            return A0Result(rgba, fg, "needs_hitl", 0.3, None, warns)
    return A0Result(rgba, np.ones((h, w), dtype=bool), "needs_hitl", 0.3, None, warns)



def _bilinear_bg_field(rgba: np.ndarray, patch: int = 6) -> np.ndarray:
    """Bilinear sRGB background field from the four corner patches (uint8 RGB)."""
    h, w = rgba.shape[:2]
    p = max(2, min(patch, h, w))
    c = np.array([
        rgba[:p, :p, :3].reshape(-1, 3).mean(0),
        rgba[:p, -p:, :3].reshape(-1, 3).mean(0),
        rgba[-p:, :p, :3].reshape(-1, 3).mean(0),
        rgba[-p:, -p:, :3].reshape(-1, 3).mean(0)], dtype=np.float64)
    ys = np.linspace(0.0, 1.0, h)[:, None]
    xs = np.linspace(0.0, 1.0, w)[None, :]
    top = c[0][None, None, :] * (1 - xs[..., None]) + c[1][None, None, :] * xs[..., None]
    bot = c[2][None, None, :] * (1 - xs[..., None]) + c[3][None, None, :] * xs[..., None]
    field = top * (1 - ys[..., None]) + bot * ys[..., None]
    return np.clip(field + 0.5, 0, 255).astype(np.uint8)


#: ComfyUI gradient model — adaptive tolerance bounds (see step_a0_gradient).
GRADIENT_ADAPT_PCT = 99.9      # percentile of the passable residual used to size tau
GRADIENT_ADAPT_MULT = 1.8      # safety factor over that percentile
GRADIENT_ADAPT_CAP_ABS = 0.12  # absolute cap (OKLab ΔE)
GRADIENT_ADAPT_CAP_REL = 3.0   # cap relative to the requested tolerance
GRADIENT_ADAPT_MIN_FRAC = 0.05 # need at least this much passable area to measure
GRADIENT_ADAPT_MAX_BORDER_FG = 0.25  # give up if more than this share of the border is fg
GRADIENT_ADAPT_ITERS = 3       # grow tau at most this many times
GRADIENT_ADAPT_MAX_FG_DROP = 0.5  # abort growth if fg shrinks more than this share


def _gradient_bg_mask(d: np.ndarray, tau: float) -> np.ndarray:
    """Corner-seeded 4-connected flood over ``d <= tau``."""
    h, w = d.shape
    passable = d <= tau
    bg_mask = np.zeros((h, w), dtype=bool)
    for seed in ((0, 0), (0, w - 1), (h - 1, 0), (h - 1, w - 1)):
        if passable[seed]:
            bg_mask |= _flood_fill_bool(passable, seed)
    return bg_mask


def gradient_effective_tau(d: np.ndarray, tau: float) -> tuple[float, str, dict]:
    """Adaptive tolerance for the gradient background model (data-backed).

    A fixed OKLab ΔE threshold cannot fit both a clean backdrop and a JPEG-noisy
    or vignetted one: with 0.06 the passable region stops at noise pockets, so
    background chunks survive around the subject (and become extra foreground
    components that drown the watermark detector).

    The first flood at ``tau`` only shows the *surviving* part of the background
    (its p99.9 is biased low by the very chunks it misses), so the tolerance is
    grown iteratively from the passable region's own tail: measure the p99.9
    residual of the current passable region, scale it by
    ``GRADIENT_ADAPT_MULT``, re-flood, and repeat at most
    ``GRADIENT_ADAPT_ITERS`` times.  Each step is clamped to
    ``[tau, min(GRADIENT_ADAPT_CAP_ABS, tau * GRADIENT_ADAPT_CAP_REL)]``.

    Guards (a real sprite can touch the border with a tail or wing):

    * the base flood must cover at least ``GRADIENT_ADAPT_MIN_FRAC`` of the frame;
    * at most ``GRADIENT_ADAPT_MAX_BORDER_FG`` of the image border may be
      foreground — a single touched edge passes, a subject spanning the border
      keeps the caller's explicit ``tau``;
    * growth stops if the foreground would shrink by more than
      ``GRADIENT_ADAPT_MAX_FG_DROP`` of its starting size.

    Returns ``(tau_eff, reason, diag)`` where reason is one of
    ``"clean"``, ``"residual_adaptive"``, ``"clamped"``, ``"too_small"``,
    ``"border_guard"``, ``"fg_guard"``.
    """
    h, w = d.shape
    tau = float(tau)
    diag: dict = {"border_bg_ratio": None, "residual_p99": None, "iterations": 0}
    bg = _gradient_bg_mask(d, tau)
    if bg.sum() < GRADIENT_ADAPT_MIN_FRAC * h * w:
        return tau, "too_small", diag
    border = np.zeros((h, w), dtype=bool)
    border[0, :] = border[-1, :] = border[:, 0] = border[:, -1] = True
    bgr = float(bg[border].mean())
    diag["border_bg_ratio"] = round(bgr, 4)
    if bgr < 1.0 - GRADIENT_ADAPT_MAX_BORDER_FG:
        return tau, "border_guard", diag
    cap = min(max(tau, GRADIENT_ADAPT_CAP_ABS), tau * GRADIENT_ADAPT_CAP_REL)
    fg0 = float((~bg).sum())
    reason = "clean"
    for _ in range(GRADIENT_ADAPT_ITERS):
        p = float(np.percentile(d[bg], GRADIENT_ADAPT_PCT))
        diag["residual_p99"] = round(p, 5)
        nt = float(min(max(tau, p * GRADIENT_ADAPT_MULT), cap))
        if nt <= tau + 1e-9:
            break
        nb = _gradient_bg_mask(d, nt)
        fg1 = float((~nb).sum())
        if fg0 > 0 and fg1 < fg0 * (1.0 - GRADIENT_ADAPT_MAX_FG_DROP):
            reason = "fg_guard"
            break
        tau = nt
        bg = nb
        diag["iterations"] += 1
        reason = "clamped" if tau >= cap - 1e-9 else "residual_adaptive"
    return tau, reason, diag


def step_a0_gradient(rgba: np.ndarray, tau_bg: float = 0.06,
                     alpha_threshold: int = ALPHA_TRANSPARENT,
                     warnings_out: list[str] | None = None,
                     adaptive: bool = True) -> A0Result:
    """v2.0 ComfyUI option: background = bilinear field of the four corners.

    A gradient / uneven studio backdrop is modelled as a bilinear colour field
    through the four corner patches; pixels within OKLab ΔE ``tau_bg`` of that
    field are passable and flood-filled from the corners (4-connected).  The
    default ``step_a0`` path is untouched; this is only used when the ComfyUI
    node is asked for ``bg_model="gradient"``.

    ``adaptive=True`` (default) lets :func:`gradient_effective_tau` widen
    ``tau_bg`` for a noisy backdrop so chunks are not left behind; the
    effective value is recorded on the result as ``A0Result.effective_tau``.
    """
    from .color_arr import rgb8_to_oklab_arr

    h, w = rgba.shape[:2]
    warns = warnings_out if warnings_out is not None else []
    rgba, _denoised = denoise_if_noisy(rgba)
    a = rgba[:, :, 3].astype(np.int32)
    transparent = a < alpha_threshold
    if transparent.any() and (1.0 - transparent.mean()) < 0.999:
        return A0Result(rgba, ~transparent, "alpha", 1.0, None, warns)
    if h < 4 or w < 4:
        return step_a0(rgba, tau_bg=tau_bg, alpha_threshold=alpha_threshold, warnings_out=warns)
    bg = _bilinear_bg_field(rgba)
    lab = rgb8_to_oklab_arr(rgba[:, :, :3])
    blab = rgb8_to_oklab_arr(bg)
    d = np.sqrt(((lab - blab) ** 2).sum(-1))
    if adaptive:
        tau_eff, tau_reason, tau_diag = gradient_effective_tau(d, tau_bg)
    else:
        tau_eff, tau_reason = float(tau_bg), "fixed"
        tau_diag = {"border_bg_ratio": None, "residual_p99": None, "iterations": 0}
    bg_mask = _gradient_bg_mask(d, tau_eff)
    fg = ~bg_mask
    frac = float(fg.mean())
    if frac < 0.01 or frac > 0.99 or bg_mask.sum() <= 0.02 * h * w:
        return A0Result(rgba, fg, "needs_hitl", 0.5, None, warns, effective_tau=tau_eff,
                        effective_tau_reason=tau_reason, tau_diag=tau_diag)
    fg = _strip_blend_ring(rgba, fg, tau_eff)
    return A0Result(rgba, fg, "gradient", 0.8, None, warns, effective_tau=tau_eff,
                    effective_tau_reason=tau_reason, tau_diag=tau_diag)


# --- v0.5.5: A0 HITL suggestions (detect only — never auto-remove) -----------
#
# Three residue patterns the diagnosis (reports/v050_step0_diagnosis.md §2)
# found surviving A0.  Detection only returns a pixel mask + details; nothing
# here touches the foreground mask.  The Studio shows a suggestion banner and
# applies a mask only when the user clicks, recording it on the frame's undo
# stack (server/frames.py).

def _shift_bg_adjacent(mask: np.ndarray) -> np.ndarray:
    """Pixels of ``mask`` 4-adjacent to a False pixel of the same array."""
    out = np.zeros_like(mask)
    out[1:, :] |= mask[1:, :] & ~mask[:-1, :]
    out[:-1, :] |= mask[:-1, :] & ~mask[1:, :]
    out[:, 1:] |= mask[:, 1:] & ~mask[:, :-1]
    out[:, :-1] |= mask[:, :-1] & ~mask[:, 1:]
    return out


def _detect_corner_watermark(fg: np.ndarray, corner_frac: float = 0.2,
                             max_frac: float = 0.03) -> dict | None:
    """Small foreground component detached from the main one, inside a corner zone."""
    from .topology import label_components

    if fg.sum() == 0:
        return None
    lab, n = label_components(fg, conn8=True)
    if n < 2 or n > 64:
        return None
    areas = np.bincount(lab.reshape(-1), minlength=n + 1)
    main = int(np.argmax(areas[1:])) + 1
    total = float(areas[1:].sum())
    h, w = fg.shape
    zx, zy = corner_frac * w, corner_frac * h
    best = None
    for i in range(1, n + 1):
        if i == main:
            continue
        a = int(areas[i])
        if a <= 0 or a >= max_frac * total:
            continue
        ys, xs = np.nonzero(lab == i)
        y0, y1, x0, x1 = int(ys.min()), int(ys.max()), int(xs.min()), int(xs.max())
        in_corner = ((x1 < zx and y1 < zy) or (x0 >= w - zx and y1 < zy)
                     or (x1 < zx and y0 >= h - zy) or (x0 >= w - zx and y0 >= h - zy))
        if not in_corner:
            continue
        if best is None or a > best[0]:
            best = (a, i, (x0, y0, x1 + 1, y1 + 1))
    if best is None:
        return None
    a, i, bbox = best
    mask = lab == i
    return {"kind": "corner_watermark", "pixels": int(a), "bbox": list(bbox),
            "ratio": round(a / max(1.0, total), 4), "mask": mask}


def detect_corner_watermark_scaled(fg: np.ndarray, max_side: int = 256,
                                   corner_frac: float = 0.2,
                                   max_frac: float = 0.03,
                                   min_pixels: int = 16,
                                   max_components: int = 64) -> dict | None:
    """Corner watermark detection for full-resolution foreground masks.

    The Studio detector (``detect_a0_suggestions``) runs ``_detect_corner_watermark``
    on a ≤256 px downsampled foreground and upsamples the mask.  Running the same
    detector on the full-resolution mask fails on a noisy gradient backdrop: JPEG
    speckles turn the foreground into hundreds of tiny components, and
    ``_detect_corner_watermark`` gives up as soon as ``n > 64``.  This mirrors the
    Studio path and then refines the mask back to whole full-resolution
    components that intersect the downsampled hit, so the whole sparkle is removed
    and the subject is never touched (components at/above ``max_frac`` of the
    foreground are rejected).
    """
    from .topology import label_components

    h, w = fg.shape
    if not fg.any():
        return None
    step = max(1, int(np.ceil(max(h, w) / float(max_side))))
    sf = np.ascontiguousarray(fg[::step, ::step]) if step > 1 else fg
    det = _detect_corner_watermark(sf, corner_frac=corner_frac, max_frac=max_frac)
    if det is None:
        # noisy backdrop: too many speckles for the base detector's n<=64 limit.
        # Retry on the same downsampled mask with the count limit lifted, picking
        # the largest detached corner-zone component under max_frac of foreground.
        lab_s, n = label_components(sf, conn8=True)
        if n < 2:
            return None
        areas = np.bincount(lab_s.reshape(-1), minlength=n + 1)
        main = int(np.argmax(areas[1:])) + 1
        total = float(areas[1:].sum())
        sh, sw = sf.shape
        zx, zy = corner_frac * sw, corner_frac * sh
        best = None
        for i in range(1, n + 1):
            if i == main:
                continue
            a = int(areas[i])
            if a <= 0 or a >= max_frac * total:
                continue
            ys, xs = np.nonzero(lab_s == i)
            y0, y1, x0, x1 = int(ys.min()), int(ys.max()), int(xs.min()), int(xs.max())
            in_corner = ((x1 < zx and y1 < zy) or (x0 >= sw - zx and y1 < zy)
                         or (x1 < zx and y0 >= sh - zy) or (x0 >= sw - zx and y0 >= sh - zy))
            if not in_corner:
                continue
            if best is None or a > best[0]:
                best = (a, i)
        if best is None:
            return None
        det = {"kind": "corner_watermark", "pixels": int(best[0]),
               "ratio": round(best[0] / max(1.0, total), 4), "mask": lab_s == best[1]}
    m = det["mask"]
    if step > 1:
        up = np.repeat(np.repeat(m, step, axis=0), step, axis=1)[:h, :w]
        seed = np.zeros_like(fg)
        seed[:up.shape[0], :up.shape[1]] = up
        seed &= fg
    else:
        seed = m & fg
    if not seed.any():
        return None
    # refine: whole full-resolution components that intersect the seed
    lab, n = label_components(fg, conn8=True)
    ids = np.unique(lab[seed])
    ids = ids[ids > 0]
    if ids.size == 0:
        return None
    areas = np.bincount(lab.reshape(-1), minlength=n + 1)
    total_fg = float(fg.sum())
    keep = [int(i) for i in ids if areas[i] < max_frac * total_fg]
    if not keep:
        return None
    full = np.isin(lab, keep)
    # grow: on a noisy backdrop the sparkle breaks into several small full-res
    # components; pull in nearby small components that stay inside a corner
    # zone.  If a large (subject-sized) component is within reach, reject the
    # whole hit — never eat subject pixels.
    zx, zy = corner_frac * w, corner_frac * h
    gap = 12
    for _ in range(6 if step > 1 else 0):
        ys, xs = np.nonzero(full)
        if ys.size == 0:
            return None
        y0, y1, x0, x1 = int(ys.min()), int(ys.max()), int(xs.min()), int(xs.max())
        cand = np.zeros_like(full)
        cand[max(0, y0 - gap):y1 + gap + 1, max(0, x0 - gap):x1 + gap + 1] = True
        ids = np.unique(lab[cand & fg])
        ids = ids[ids > 0]
        grow_ids: list[int] = []
        for i in ids:
            if int(areas[i]) >= max_frac * total_fg:
                return None
            yy, xx = np.nonzero(lab == i)
            in_corner = ((xx.max() < zx and yy.max() < zy)
                         or (xx.min() >= w - zx and yy.max() < zy)
                         or (xx.max() < zx and yy.min() >= h - zy)
                         or (xx.min() >= w - zx and yy.min() >= h - zy))
            if in_corner:
                grow_ids.append(int(i))
        if not grow_ids:
            return None
        nxt = np.isin(lab, grow_ids)
        if nxt.sum() == full.sum():
            break
        full = nxt
    px = int(full.sum())
    if px < min_pixels:
        return None
    ys, xs = np.nonzero(full)
    return {"kind": "corner_watermark", "pixels": px,
            "bbox": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1],
            "ratio": round(px / max(1.0, total_fg), 4), "mask": full}


def dilate_corner_watermark(fg: np.ndarray, det: dict, radius: int,
                            corner_frac: float = 0.2,
                            max_frac: float = 0.03) -> dict:
    """Grow a corner-watermark mask by up to ``radius`` px (anti-aliased halo).

    A sparkle's strict binary core leaves a soft halo of near-threshold pixels;
    at ``manual_pitch=3`` even a few surviving halo pixels inside a 3x3 cell
    recreate a ghost outline in the 1x output.  Grow the mask outward one pixel
    per step (8-connected) inside the corner zone, then take every foreground
    pixel that falls in the grown region — including detached fringe specks a
    few pixels outside the core.  The growth stops before any subject-sized
    component (>= ``max_frac`` of the foreground) so the subject outline is
    never eaten.
    """
    from .topology import label_components

    h, w = fg.shape
    lab, n = label_components(fg, conn8=True)
    areas = np.bincount(lab.reshape(-1), minlength=n + 1)
    total_fg = float(fg.sum())
    big = [int(i) for i in range(1, n + 1) if areas[i] >= max_frac * total_fg]
    big_mask = np.isin(lab, big) if big else None
    zx, zy = corner_frac * w, corner_frac * h
    core = det["mask"]
    ys, xs = np.nonzero(core)
    if ys.size == 0:
        return det
    corner = ("tl" if xs.max() < zx and ys.max() < zy else
              "tr" if xs.min() >= w - zx and ys.max() < zy else
              "bl" if xs.max() < zx and ys.min() >= h - zy else
              "br" if xs.min() >= w - zx and ys.min() >= h - zy else None)
    if corner is None:
        return det
    zone = np.zeros((h, w), dtype=bool)
    if corner == "tl":
        zone[:int(np.ceil(zy)), :int(np.ceil(zx))] = True
    elif corner == "tr":
        zone[:int(np.ceil(zy)), int(np.floor(w - zx)):] = True
    elif corner == "bl":
        zone[int(np.floor(h - zy)):, :int(np.ceil(zx))] = True
    else:
        zone[int(np.floor(h - zy)):, int(np.floor(w - zx)):] = True
    region = core.copy()
    for _ in range(int(max(0, radius))):
        g = region.copy()
        g[1:, :] |= region[:-1, :]; g[:-1, :] |= region[1:, :]
        g[:, 1:] |= region[:, :-1]; g[:, :-1] |= region[:, 1:]
        g[1:, 1:] |= region[:-1, :-1]; g[1:, :-1] |= region[:-1, 1:]
        g[:-1, 1:] |= region[1:, :-1]; g[:-1, :-1] |= region[1:, 1:]
        g &= zone
        if big_mask is not None and (g & fg & big_mask).any():
            break
        if np.array_equal(g, region):
            break
        region = g
    grown = region & fg
    px = int(grown.sum())
    ys, xs = np.nonzero(grown)
    if ys.size == 0:
        return det
    return {"kind": "corner_watermark", "pixels": px,
            "bbox": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1],
            "ratio": round(px / max(1.0, total_fg), 4), "mask": grown,
            "core_pixels": int(det.get("pixels", 0))}


def _detect_double_background(rgba: np.ndarray, a0: "A0Result", tau: float = 0.06,
                              min_area_frac: float = 0.01) -> dict | None:
    """A second flat colour touching the fg/bg boundary (behind an outer border)."""
    if a0.bg_mode not in ("solid", "checker"):
        return None
    from .color_arr import rgb8_to_oklab_arr
    from .topology import label_components

    fg = a0.fg
    if not fg.any() or fg.all():
        return None
    adj = _shift_bg_adjacent(fg)
    if not adj.any():
        return None
    pix = rgba[:, :, :3][adj]
    keys = (pix[:, 0].astype(np.int64) << 16) | (pix[:, 1].astype(np.int64) << 8) | pix[:, 2].astype(np.int64)
    uniq, cnt = np.unique(keys, return_counts=True)
    order = np.argsort(-cnt)
    n_adj = int(keys.size)
    best = None
    for k in order[:4]:
        if cnt[k] < 0.25 * n_adj:
            break
        key = int(uniq[k])
        rgb = ((key >> 16) & 255, (key >> 8) & 255, key & 255)
        c_lab = rgb8_to_oklab_arr(np.array([rgb], dtype=np.uint8))[0]
        # passable = fg pixels close to this colour; take components seeded at
        # the boundary pixels that carry the colour
        lab_img = rgb8_to_oklab_arr(rgba[:, :, :3])
        close = fg & (np.sqrt(((lab_img - c_lab[None, None, :]) ** 2).sum(-1)) <= tau)
        seed = adj & (keys == key).reshape(adj.shape) if False else None
        h, w = fg.shape
        seed_mask = np.zeros((h, w), dtype=bool)
        ys, xs = np.nonzero(adj)
        sel = keys == key
        seed_mask[ys[sel], xs[sel]] = True
        lab_c, nc = label_components(close, conn8=True)
        ids = np.unique(lab_c[seed_mask])
        ids = ids[ids > 0]
        if ids.size == 0:
            continue
        region = np.isin(lab_c, ids)
        area = int(region.sum())
        if area < min_area_frac * fg.size or area > 0.95 * int(fg.sum()):
            continue
        if best is None or area > best[0]:
            ys2, xs2 = np.nonzero(region)
            bbox = [int(xs2.min()), int(ys2.min()), int(xs2.max()) + 1, int(ys2.max()) + 1]
            best = (area, region, rgb, bbox)
    if best is None:
        return None
    area, region, rgb, bbox = best
    return {"kind": "double_background", "pixels": area, "bbox": bbox,
            "color": "#%02X%02X%02X" % rgb,
            "ratio": round(area / max(1.0, float(fg.sum())), 4), "mask": region}


def _alpha_or_contrast(rgba: np.ndarray, a0: "A0Result", region: np.ndarray,
                       bg_lab: np.ndarray | None) -> float:
    if region.sum() == 0:
        return 0.0
    if a0.bg_mode == "alpha":
        return float(rgba[:, :, 3][region].mean()) / 255.0
    if bg_lab is None:
        return 0.0
    from .color_arr import rgb8_to_oklab_arr

    lab = rgb8_to_oklab_arr(rgba[:, :, :3][region])
    return float(np.sqrt(((lab - bg_lab[None, :]) ** 2).sum(1)).mean())


def _detect_floor_reflection(rgba: np.ndarray, a0: "A0Result",
                             max_side: int = 128, min_iou: float = 0.55) -> dict | None:
    """Vertically mirrored copy below the main foreground, lower contrast/alpha."""
    fg = a0.fg
    if fg.sum() == 0:
        return None
    h, w = fg.shape
    if h < 16 or w < 8:
        return None
    step = max(1, int(np.ceil(max(h, w) / float(max_side))))
    small = fg[::step, ::step]
    hs, ws = small.shape
    if hs < 8:
        return None
    ys_any = np.flatnonzero(small.any(axis=1))
    if ys_any.size < 4:
        return None
    y_top, y_bot = int(ys_any[0]), int(ys_any[-1])
    area_fg = int(small.sum())

    def _overlap(c: float):
        """Intersection/union of rows mirrored about axis c (in small rows)."""
        inter = 0
        union = 0
        rows = []
        lo = max(y_top, int(np.ceil(2 * c - y_bot)))
        hi = y_bot
        for y in range(int(np.ceil(c)) + 1, hi + 1):
            ym = int(round(2 * c - y))
            if ym < lo or ym >= y:
                continue
            a = small[y]; b = small[ym]
            inter += int((a & b).sum())
            union += int((a | b).sum())
            if (a & b).any():
                rows.append(y)
        if union <= 0:
            return 0.0, []
        return inter / float(union), rows

    best = None
    span = y_bot - y_top
    for c in np.arange(y_top + 0.3 * span, y_top + 0.85 * span, 0.5):
        iou, rows = _overlap(float(c))
        if iou < min_iou or not rows:
            continue
        if best is None or iou > best[0]:
            best = (iou, float(c), rows)
    if best is None:
        return None
    iou, c, rows = best
    refl_small = np.zeros_like(small)
    for y in rows:
        refl_small[y] = small[y] & small[int(round(2 * c - y))]
    # the reflected part must be a real share of the foreground, and the
    # untouched main part must exist above the axis
    if not small[:int(c)].any():
        return None
    refl = np.zeros_like(fg)
    up = np.repeat(np.repeat(refl_small, step, axis=0), step, axis=1)
    refl[:min(h, up.shape[0]), :min(w, up.shape[1])] = up[:h, :w]
    refl &= fg
    if refl.sum() < 0.02 * fg.sum():
        return None
    main = fg & ~refl
    if main.sum() == 0:
        return None
    bg_lab = None
    if a0.bg_mode != "alpha":
        from .color_space import srgb8_to_oklab
        bg = ~fg
        if bg.any():
            cc = rgba[:, :, :3][bg].mean(axis=0)
            bg_lab = np.array(srgb8_to_oklab((float(cc[0]), float(cc[1]), float(cc[2]))))
    c_refl = _alpha_or_contrast(rgba, a0, refl, bg_lab)
    c_main = _alpha_or_contrast(rgba, a0, main, bg_lab)
    # a reflection is fainter than the object itself
    if c_main <= 0 or c_refl > 0.85 * c_main:
        return None
    ys, xs = np.nonzero(refl)
    bbox = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
    return {"kind": "floor_reflection", "pixels": int(refl.sum()), "bbox": bbox,
            "ratio": round(float(refl.sum()) / max(1.0, float(fg.sum())), 4),
            "symmetry": round(float(iou), 3),
            "contrast_ratio": round(float(c_refl / c_main), 3), "mask": refl}


def _enclosed_holes_analyze(fg: np.ndarray, d: np.ndarray, tau: float, *,
                            min_frac: float = 0.002, max_frac: float = 0.15,
                            ring_mult: float = 1.5, allow_shadow: bool = False,
                            chroma: np.ndarray | None = None,
                            lum_delta: np.ndarray | None = None) -> tuple[np.ndarray | None, list[dict], int]:
    """Evaluate enclosed background pockets; return ``(mask, rejected)``.

    A candidate is a foreground component close to the active background model
    that does not touch the image border or the outer background.  With
    ``allow_shadow`` a *neutral, slightly darker* margin is also accepted
    (shadowed gray trapped between legs or under wings) while a brighter
    neutral region (white eye / teeth) or a coloured subject part is rejected.
    Every rejected candidate that was considered is reported so nothing is
    dropped silently.
    """
    from .topology import label_components

    rejected: list[dict] = []
    if not fg.any() or fg.all():
        return None, rejected, 0
    strict = fg & (d <= tau)
    if allow_shadow:
        loose = max(float(tau), 0.25)
        close = strict | (fg & (d <= loose))
        if chroma is not None:
            close &= ~fg | (chroma <= 0.02) | strict
        if lum_delta is not None:
            close &= ~fg | (lum_delta <= 0.01) | strict
        # neutral darker pockets beyond the loose radius are still *considered*
        # (so a very dark shadow is reported as rejected, not silently skipped)
        if chroma is not None and lum_delta is not None:
            close |= fg & (chroma <= 0.02) & (lum_delta < -0.01)
        close &= fg
    else:
        close = strict
    if not close.any():
        return None, rejected, 0
    lab_cc, n = label_components(close, conn8=False)
    if n == 0:
        return None, rejected, 0
    total = float(fg.sum())
    h, w = fg.shape
    areas = np.bincount(lab_cc.reshape(-1), minlength=n + 1)
    outer_bg = ~fg
    p50_lim = 0.5 * (max(float(tau), 0.25) if allow_shadow else float(tau))
    p90_lim = max(float(tau), 0.25) if allow_shadow else float(tau)
    keep: list[int] = []
    for i in range(1, n + 1):
        a = int(areas[i])
        frac = a / max(1.0, total)
        sel = lab_cc == i
        ys, xs = np.nonzero(sel)
        bbox = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
        dv = d[sel]
        p50 = float(np.percentile(dv, 50))
        p90 = float(np.percentile(dv, 90))
        entry = {"bbox": bbox, "pixels": a, "area_ratio": round(frac, 4),
                 "p50": round(p50, 4), "p90": round(p90, 4)}
        reason = None
        if frac < min_frac:
            reason = "area_too_small"
        elif frac > max_frac:
            reason = "area_too_large"
        elif (ys.min() == 0 or xs.min() == 0
              or ys.max() == h - 1 or xs.max() == w - 1):
            reason = "touches_border"
        else:
            nb = np.zeros_like(sel)
            nb[1:, :] |= sel[:-1, :]; nb[:-1, :] |= sel[1:, :]
            nb[:, 1:] |= sel[:, :-1]; nb[:, :-1] |= sel[:, 1:]
            if (nb & outer_bg).any():
                reason = "touches_outer_bg"
            elif allow_shadow and chroma is not None and float(np.percentile(chroma[sel], 90)) > 0.03:
                reason = "high_contrast_subject"
            elif allow_shadow and lum_delta is not None and float(np.percentile(lum_delta[sel], 50)) > 0.01:
                reason = "brighter_than_background"
            elif p50 > p50_lim:
                reason = "p50_exceeds_guard"
            elif p90 > p90_lim:
                reason = "p90_exceeds_guard"
        if reason is None:
            keep.append(i)
        else:
            entry["reason"] = reason
            rejected.append(entry)
    rejected.sort(key=lambda r: -r["pixels"])
    if not keep:
        return None, rejected, 0
    mask = np.isin(lab_cc, keep)
    if ring_mult > 1.0:
        ring = fg & ~mask & (d <= tau * ring_mult)
        for _ in range(2):
            g = mask.copy()
            g[1:, :] |= mask[:-1, :]; g[:-1, :] |= mask[1:, :]
            g[:, 1:] |= mask[:, :-1]; g[:, :-1] |= mask[:, 1:]
            nxt = mask | (g & ring)
            if np.array_equal(nxt, mask):
                break
            mask = nxt
    return mask, rejected, len(keep)


def _enclosed_holes_from_d(fg: np.ndarray, d: np.ndarray, tau: float,
                           min_frac: float = 0.002, max_frac: float = 0.15,
                           ring_mult: float = 1.5) -> np.ndarray | None:
    """Shared core (Studio suggestion path): see :func:`_enclosed_holes_analyze`."""
    mask, _, _ = _enclosed_holes_analyze(fg, d, tau, min_frac=min_frac,
                                         max_frac=max_frac, ring_mult=ring_mult)
    return mask


def _detect_enclosed_bg_holes(rgba: np.ndarray, a0: "A0Result", tau: float = 0.06,
                              min_frac: float = 0.002, max_frac: float = 0.15) -> dict | None:
    """v0.5.7: flat background-coloured pockets trapped inside the foreground.

    The corner flood fill cannot reach a hole closed by the outline (between a
    bow string and the arm, a donut centre...).  Only suggested when the
    background was detected as a flat ``solid`` colour; the hole must match that
    colour within ``tau`` OKLab, not touch the image border, and be between
    ``min_frac`` and ``max_frac`` of the foreground area (tiny dots such as eye
    highlights are ignored).  Detection only — never changes ``a0.fg``.
    """
    if a0.bg_mode != "solid":
        return None
    fg = a0.fg
    if not fg.any() or fg.all():
        return None
    from .color_arr import rgb8_to_oklab_arr
    from .color_space import srgb8_to_oklab

    bg = ~fg
    bg_rgb = rgba[:, :, :3][bg].mean(axis=0)
    bg_lab = np.array(srgb8_to_oklab((float(bg_rgb[0]), float(bg_rgb[1]), float(bg_rgb[2]))))
    lab_img = rgb8_to_oklab_arr(rgba[:, :, :3])
    d = np.sqrt(((lab_img - bg_lab[None, None, :]) ** 2).sum(-1))
    mask = _enclosed_holes_from_d(fg, d, tau, min_frac=min_frac, max_frac=max_frac)
    if mask is None:
        return None
    ys, xs = np.nonzero(mask)
    area = int(mask.sum())
    return {"kind": "enclosed_bg_holes", "pixels": area,
            "bbox": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1],
            "ratio": round(area / max(1.0, float(fg.sum())), 4),
            "color": "#%02X%02X%02X" % tuple(int(round(float(v))) for v in bg_rgb[:3]),
            "mask": mask}


def enclosed_bg_hole_mask(rgba: np.ndarray, a0: "A0Result", tau: float,
                          bg_model: str = "corner",
                          min_frac: float = 0.002,
                          max_frac: float = 0.15,
                          allow_shadow: bool = True) -> dict | None:
    """Enclosed background holes against the active background model.

    ``bg_model="corner"`` uses the flat background colour (same as
    :func:`_detect_enclosed_bg_holes`); ``bg_model="gradient"`` measures the
    distance to the bilinear corner field so gradient-coloured pockets between
    legs or under wings match.  With ``allow_shadow`` (default) a neutral
    region slightly darker than the backdrop (ground shadow trapped between
    legs) is also accepted; brighter neutral regions (white eye / teeth) and
    coloured subject parts are rejected.  Returns ``{"mask", "holes", "pixels",
    "bbox", "rejected"}`` or ``None`` (``rejected`` lists considered candidates
    that were refused, so nothing is dropped silently).
    """
    from .color_arr import rgb8_to_oklab_arr

    fg = a0.fg
    if not fg.any() or fg.all():
        return None
    lab_img = rgb8_to_oklab_arr(rgba[:, :, :3])
    if bg_model == "gradient":
        blab = rgb8_to_oklab_arr(_bilinear_bg_field(rgba))
    else:
        if a0.bg_mode != "solid":
            return None
        from .color_space import srgb8_to_oklab

        bg = ~fg
        bg_rgb = rgba[:, :, :3][bg].mean(axis=0)
        bg_lab = np.array(srgb8_to_oklab((float(bg_rgb[0]), float(bg_rgb[1]), float(bg_rgb[2]))))
        blab = np.broadcast_to(bg_lab[None, None, :], lab_img.shape)
    d = np.sqrt(((lab_img - blab) ** 2).sum(-1))
    chroma = np.hypot(lab_img[:, :, 1], lab_img[:, :, 2])
    lum_delta = lab_img[:, :, 0] - blab[:, :, 0]
    mask, rejected, n_keep = _enclosed_holes_analyze(
        fg, d, tau, min_frac=min_frac, max_frac=max_frac,
        allow_shadow=allow_shadow, chroma=chroma, lum_delta=lum_delta)
    if mask is None:
        return {"kind": "enclosed_bg_holes", "mask": None, "holes": 0,
                "pixels": 0, "bbox": None, "rejected": rejected}
    ys, xs = np.nonzero(mask)
    return {"kind": "enclosed_bg_holes", "mask": mask, "holes": max(1, n_keep),
            "pixels": int(mask.sum()),
            "bbox": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1],
            "rejected": rejected}


def bg_distance_map(rgba: np.ndarray, a0: "A0Result", bg_model: str) -> np.ndarray:
    """OKLab distance of every pixel to the active background model.

    ``gradient``: distance to the bilinear corner field (same field A0 used).
    otherwise: distance to the mean background colour (only meaningful when
    ``a0.bg_mode == "solid"``).
    """
    from .color_arr import rgb8_to_oklab_arr

    lab_img = rgb8_to_oklab_arr(rgba[:, :, :3])
    if bg_model == "gradient":
        blab = rgb8_to_oklab_arr(_bilinear_bg_field(rgba))
        return np.sqrt(((lab_img - blab) ** 2).sum(-1))
    from .color_space import srgb8_to_oklab

    bg = ~a0.fg
    if not bg.any():
        return np.full(a0.fg.shape, 9.0, dtype=np.float64)
    bg_rgb = rgba[:, :, :3][bg].mean(axis=0)
    bg_lab = np.array(srgb8_to_oklab((float(bg_rgb[0]), float(bg_rgb[1]), float(bg_rgb[2]))))
    return np.sqrt(((lab_img - bg_lab[None, None, :]) ** 2).sum(-1))


SPECK_MODES = ("bg_like", "isolated", "all_small")


def _dilate_bool(mask: np.ndarray, iters: int) -> np.ndarray:
    out = mask.copy()
    for _ in range(max(0, iters)):
        g = out.copy()
        g[1:, :] |= out[:-1, :]; g[:-1, :] |= out[1:, :]
        g[:, 1:] |= out[:, :-1]; g[:, :-1] |= out[:, 1:]
        g[1:, 1:] |= out[:-1, :-1]; g[1:, :-1] |= out[:-1, 1:]
        g[:-1, 1:] |= out[1:, :-1]; g[:-1, :-1] |= out[1:, 1:]
        out = g
    return out


SHADOW_MAX_CHROMA = 0.02
SHADOW_MAX_DROP = 0.15
SHADOW_MAX_P90 = 0.15
SHADOW_MIN_FRAC = 0.002
SHADOW_MAX_FRAC = 0.25


def _alpha_bg_field(rgba: np.ndarray, max_iters: int = 24):
    """Background colour field for ``bg_mode == "alpha"`` images.

    When the background is transparency there is no solid/gradient backdrop to
    sample from the corners — the corner patches are transparent pixels (often
    RGB 0, which made every foreground pixel "brighter than background").
    The cutout usually leaves the original backdrop colour in the fully
    transparent (alpha == 0) pixels; propagate that colour outwards (nearest
    neighbour) so a shadow next to the transparent gap is compared with the
    real backdrop.  Returns ``(rgb_float_field | None, meta)``.
    """
    alpha = rgba[:, :, 3]
    src = alpha == 0
    if not src.any():
        return None, {"source": "invalid", "valid": False,
                      "reason": "no_transparent_pixels"}
    rgb = rgba[:, :, :3].astype(np.float32)
    med = np.median(rgb[src], axis=0)
    if float(med.max()) < 8.0:
        return None, {"source": "invalid", "valid": False,
                      "reason": "transparent_rgb_zero",
                      "transparent_median_rgb": [int(round(float(v))) for v in med]}
    ref = rgb.copy()
    known = src.copy()
    h, w = known.shape
    iters = 0
    for it in range(max_iters):
        if known.all():
            break
        acc = np.zeros_like(ref)
        cnt = np.zeros((h, w), dtype=np.float32)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ys = slice(max(0, dy), h + min(0, dy))
            xs = slice(max(0, dx), w + min(0, dx))
            ys2 = slice(max(0, -dy), h + min(0, -dy))
            xs2 = slice(max(0, -dx), w + min(0, -dx))
            k = known[ys2, xs2]
            acc[ys, xs] += ref[ys2, xs2] * k[..., None]
            cnt[ys, xs] += k
        new = (~known) & (cnt > 0)
        if not new.any():
            break
        ref[new] = acc[new] / cnt[new][..., None]
        known |= new
        iters = it + 1
    if not known.all():
        ref[~known] = med[None, :]
    return ref, {"source": "transparent_rgb_fill", "valid": True,
                 "transparent_median_rgb": [int(round(float(v))) for v in med],
                 "filled_iters": iters}


def _shadow_bg_model(rgba: np.ndarray, a0: "A0Result", bg_model: str):
    """OKLab background reference field for shadow/hole comparisons + meta."""
    from .color_arr import rgb8_to_oklab_arr

    if a0.bg_mode == "alpha":
        field, meta = _alpha_bg_field(rgba)
        if field is None:
            return None, meta
        return rgb8_to_oklab_arr(np.clip(field + 0.5, 0, 255).astype(np.uint8)), meta
    if bg_model == "gradient":
        return rgb8_to_oklab_arr(_bilinear_bg_field(rgba)), {"source": "bilinear_corner",
                                                             "valid": True}
    from .color_space import srgb8_to_oklab

    bg = ~a0.fg
    if not bg.any():
        return None, {"source": "invalid", "valid": False, "reason": "no_background_pixels"}
    bg_rgb = rgba[:, :, :3][bg].mean(axis=0)
    lab = np.array(srgb8_to_oklab((float(bg_rgb[0]), float(bg_rgb[1]),
                                   float(bg_rgb[2]))))
    return np.broadcast_to(lab[None, None, :], rgba.shape[:2] + (3,)), \
        {"source": "flat_bg_mean", "valid": True}


def _shadow_fields(rgba: np.ndarray, a0: "A0Result", bg_model: str):
    from .color_arr import rgb8_to_oklab_arr

    lab = rgb8_to_oklab_arr(rgba[:, :, :3])
    blab, _meta = _shadow_bg_model(rgba, a0, bg_model)
    if blab is None:
        blab = np.zeros_like(lab)
    d = np.sqrt(((lab - blab) ** 2).sum(-1))
    chroma = np.hypot(lab[:, :, 1], lab[:, :, 2])
    lum_delta = lab[:, :, 0] - blab[:, :, 0]
    return d, chroma, lum_delta


def remove_contact_shadows(rgba: np.ndarray, a0: "A0Result", bg_model: str = "corner",
                           max_chroma: float = SHADOW_MAX_CHROMA,
                           max_drop: float = SHADOW_MAX_DROP,
                           max_p90: float = SHADOW_MAX_P90,
                           min_frac: float = SHADOW_MIN_FRAC,
                           max_frac: float = SHADOW_MAX_FRAC) -> tuple[np.ndarray, dict]:
    """Opt-in removal of neutral contact/ground shadow trapped against the background.

    A shadow component is foreground that is (a) neutral (chroma <= max_chroma),
    (b) darker than the local background model by 0.01 .. max_drop OKLab L,
    (c) close to the background model (p90 distance <= max_p90), (d) 4-adjacent
    to the outer background (so interior armour/stone is never touched), and
    (e) of a sane area share (min_frac .. max_frac of fg).  Components that are
    neutral and darker but fail a guard are reported in ``rejected`` so a shadow
    that is too dark is visible in telemetry instead of silently kept.
    """
    from .topology import label_components

    out = a0.fg.copy()
    info: dict = {"enabled": True, "detected": False, "removed": False,
                  "status": "not_detected", "pixels": 0, "components": 0,
                  "rejected_count": 0, "rejected": [],
                  "funnel": {"fg_pixels": int(a0.fg.sum()), "neutral_pixels": 0,
                             "darker_pixels": 0, "bg_adjacent_pixels": 0,
                             "candidate_components": 0,
                             "area_passed_components": 0}}
    fg = a0.fg
    _blab, _bgmeta = _shadow_bg_model(rgba, a0, bg_model)
    info["bg_ref"] = _bgmeta
    if not fg.any() or fg.all():
        return out, info
    d, chroma, lum_delta = _shadow_fields(rgba, a0, bg_model)
    neutral = fg & (chroma <= max_chroma)
    darker = neutral & (lum_delta < -0.01)
    info["funnel"]["neutral_pixels"] = int(neutral.sum())
    info["funnel"]["darker_pixels"] = int(darker.sum())
    if not darker.any():
        return out, info
    lab_cc, n = label_components(darker, conn8=True)
    if n == 0:
        return out, info
    areas = np.bincount(lab_cc.reshape(-1), minlength=n + 1)
    total = float(fg.sum())
    h, w = fg.shape
    outer_bg = ~fg
    info["funnel"]["candidate_components"] = int(n)
    # pixels of the darker-neutral mask that are 4-adjacent to the outer bg
    bg_adj = np.zeros_like(darker)
    bg_adj[1:, :] |= outer_bg[:-1, :]; bg_adj[:-1, :] |= outer_bg[1:, :]
    bg_adj[:, 1:] |= outer_bg[:, :-1]; bg_adj[:, :-1] |= outer_bg[:, 1:]
    info["funnel"]["bg_adjacent_pixels"] = int((darker & bg_adj).sum())
    info["funnel"]["area_passed_components"] = int(
        sum(1 for i in range(1, n + 1)
            if min_frac <= int(areas[i]) / max(1.0, total) <= max_frac))
    keep: list[int] = []
    rejected: list[dict] = []
    for i in range(1, n + 1):
        a = int(areas[i])
        frac = a / max(1.0, total)
        sel = lab_cc == i
        ys, xs = np.nonzero(sel)
        dv = d[sel]
        p50 = float(np.percentile(dv, 50))
        p90 = float(np.percentile(dv, 90))
        drop = float(np.percentile(-lum_delta[sel], 50))
        ch90 = float(np.percentile(chroma[sel], 90))
        entry = {"bbox": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1],
                 "pixels": a, "area_ratio": round(frac, 4),
                 "p50": round(p50, 4), "p90": round(p90, 4),
                 "lum_drop_p50": round(drop, 4), "chroma_p90": round(ch90, 4)}
        nb = np.zeros_like(sel)
        nb[1:, :] |= sel[:-1, :]; nb[:-1, :] |= sel[1:, :]
        nb[:, 1:] |= sel[:, :-1]; nb[:, :-1] |= sel[:, 1:]
        touches_border = (ys.min() == 0 or xs.min() == 0
                          or ys.max() == h - 1 or xs.max() == w - 1)
        reason = None
        if frac < min_frac:
            reason = "area_too_small"
        elif frac > max_frac:
            reason = "area_too_large"
        elif not (nb & outer_bg).any() and not touches_border:
            reason = "not_adjacent_to_background"
        elif drop > max_drop:
            reason = "too_dark"
        elif p90 > max_p90:
            reason = "too_far_from_background"
        if reason is None:
            keep.append(i)
        elif reason not in ("area_too_small", "not_adjacent_to_background"):
            entry["reason"] = reason
            rejected.append(entry)
    rejected.sort(key=lambda r: -r["pixels"])
    info["rejected_count"] = len(rejected)
    info["rejected"] = rejected[:5]
    if not keep:
        return out, info
    mask = np.isin(lab_cc, keep)
    out[mask] = False
    ys, xs = np.nonzero(mask)
    info.update({"detected": True, "removed": True, "status": "removed",
                 "pixels": int(mask.sum()), "components": len(keep),
                 "bbox": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1],
                 "ratio": round(float(mask.sum()) / max(1.0, total), 4)})
    return out, info


def _component_gaps(lab: np.ndarray, n: int, areas: np.ndarray, max_px: int,
                    cap: int = 256) -> tuple[int, dict[int, int]]:
    """8-connected gap (dilation steps over the whole image, background included)
    from the main component to every other component of area <= ``max_px``.

    The same distance is used by :func:`remove_stray_specks` (``isolated``
    mode) and :func:`speck_gap_hist`, so telemetry and the removal rule can
    never disagree.
    """
    main = int(np.argmax(areas[1:])) + 1
    small = [i for i in range(1, n + 1) if i != main and int(areas[i]) <= max_px]
    gaps: dict[int, int] = {}
    if not small:
        return main, gaps
    remaining = set(small)
    frontier = lab == main
    seen = frontier.copy()
    for step in range(1, cap + 1):
        g = _dilate_bool(frontier, 1) & ~seen
        if not g.any():
            break
        seen |= g
        frontier = g
        hit = np.unique(lab[g & (lab > 0)])
        for i in hit:
            ii = int(i)
            if ii in remaining:
                gaps[ii] = step
                remaining.discard(ii)
        if not remaining:
            break
    for i in remaining:
        gaps[i] = cap + 1
    return main, gaps


def speck_gap_hist(fg: np.ndarray, max_px: int, min_gap_px: int = 4) -> dict:
    """Gap histogram of detached small components to the main component.

    Buckets (8-connected gap px, whole-image dilation so a speck across a
    background gap is measured correctly): ``0_2``, ``3_5``, ``6_11``,
    ``12_plus``, plus ``le_min_gap`` = components the ``isolated`` rule keeps
    as near-subject (gap <= ``min_gap_px``).  ``sum(buckets)`` equals
    ``removed_components + kept_near_subject + kept_high_contrast`` and
    ``le_min_gap == kept_near_subject`` in ``isolated`` mode.
    """
    from .topology import label_components

    hist = {"0_2": 0, "3_5": 0, "6_11": 0, "12_plus": 0, "le_min_gap": 0}
    if max_px <= 0 or not fg.any():
        return hist
    lab, n = label_components(fg, conn8=True)
    if n <= 1:
        return hist
    areas = np.bincount(lab.reshape(-1), minlength=n + 1)
    _, gaps = _component_gaps(lab, n, areas, max_px)
    for g in gaps.values():
        if g <= 2:
            hist["0_2"] += 1
        elif g <= 5:
            hist["3_5"] += 1
        elif g <= 11:
            hist["6_11"] += 1
        else:
            hist["12_plus"] += 1
        if g <= min_gap_px:
            hist["le_min_gap"] += 1
    return hist


def remove_stray_specks(fg: np.ndarray, d: np.ndarray, max_px: int,
                        mode: str = "bg_like", min_gap_px: int = 4,
                        max_delta_e: float = 0.15) -> tuple[np.ndarray, dict]:
    """Drop tiny disconnected foreground islands (stray dots / embers).

    A speck is a foreground component that is not the main subject and has at
    most ``max_px`` full-resolution pixels.  ``mode`` decides which ones go:

    * ``bg_like`` (conservative): only components whose median OKLab distance
      to the background model ``d`` is <= ``max_delta_e`` (background noise).
      Coloured embers are kept.
    * ``isolated``: components whose 8-connected gap to the main subject
      (measured over the whole image, background included) is greater than
      ``min_gap_px`` full-resolution pixels — stray embers detached from the
      silhouette.  Flame tongues near or attached to the body stay.
    * ``all_small``: every detached component up to ``max_px`` pixels.

    Subject parts connected to the main component (eyes, teeth) are never
    touched in any mode.  Returns ``(fg_new, info)`` with ``removed_components``,
    ``removed_pixels``, ``kept_high_contrast``, ``kept_near_subject`` and
    ``gap_hist`` computed from the very same gap values.
    """
    from .topology import label_components

    out = fg.copy()
    info = {"removed_components": 0, "removed_pixels": 0,
            "kept_high_contrast": 0, "kept_near_subject": 0,
            "gap_hist": {"0_2": 0, "3_5": 0, "6_11": 0, "12_plus": 0,
                         "le_min_gap": 0}}
    if max_px <= 0 or not fg.any() or mode not in SPECK_MODES:
        return out, info
    lab, n = label_components(fg, conn8=True)
    if n <= 1:
        return out, info
    areas = np.bincount(lab.reshape(-1), minlength=n + 1)
    main, gaps = _component_gaps(lab, n, areas, max_px)
    hist = info["gap_hist"]
    for i, g in gaps.items():
        if g <= 2:
            hist["0_2"] += 1
        elif g <= 5:
            hist["3_5"] += 1
        elif g <= 11:
            hist["6_11"] += 1
        else:
            hist["12_plus"] += 1
        if g <= min_gap_px:
            hist["le_min_gap"] += 1
        sel = lab == i
        if mode == "bg_like":
            if float(np.median(d[sel])) > max_delta_e:
                info["kept_high_contrast"] += 1
                continue
        elif mode == "isolated":
            if g <= min_gap_px:
                info["kept_near_subject"] += 1
                continue
        out[sel] = False
        info["removed_components"] += 1
        info["removed_pixels"] += int(areas[i])
    return out, info


def wand_region(rgba: np.ndarray, x: int, y: int, delta_e: float = 0.08) -> np.ndarray:
    """v0.5.7: 4-connected flood fill from pixel (x, y) within OKLab ``delta_e``.

    Used by the studio's one-click background eraser: the returned bool mask is
    the region the click selects (pixels close to the clicked colour).
    """
    from .color_space import srgb8_to_oklab

    h, w = rgba.shape[:2]
    seed_lab = srgb8_to_oklab(tuple(int(v) for v in rgba[y, x, :3]))
    passable = _bg_passable(rgba, seed_lab, float(delta_e))
    return _flood_fill_bool(passable, (y, x))


_SUGGEST_MAX_SIDE = 256


def detect_a0_suggestions(rgba: np.ndarray, a0: "A0Result",
                          max_side: int = _SUGGEST_MAX_SIDE) -> list[dict]:
    """All A0 HITL suggestion candidates for this frame (full-size masks).

    Detection runs on a step-downsampled copy (max side ``max_side``) so a
    16MP input costs the same as a 256px one; the returned masks are upsampled
    back (nearest), intersected with the frame's foreground and returned at
    full resolution.  Nothing here modifies ``a0.fg``.
    """
    h, w = a0.fg.shape
    step = max(1, int(np.ceil(max(h, w) / float(max_side))))
    if step > 1:
        small_rgba = np.ascontiguousarray(rgba[::step, ::step])
        small_fg = np.ascontiguousarray(a0.fg[::step, ::step])
        small_a0 = A0Result(small_rgba, small_fg, a0.bg_mode, a0.bg_confidence)
    else:
        small_a0 = a0
    out: list[dict] = []
    wm = _detect_corner_watermark(small_a0.fg)
    if wm is not None:
        out.append(wm)
    db = _detect_double_background(small_rgba if step > 1 else rgba, small_a0)
    if db is not None:
        out.append(db)
    rf = _detect_floor_reflection(small_rgba if step > 1 else rgba, small_a0)
    if rf is not None:
        out.append(rf)
    eh = _detect_enclosed_bg_holes(small_rgba if step > 1 else rgba, small_a0)
    if eh is not None:
        out.append(eh)
    if step > 1:
        for s_ in out:
            m = s_["mask"]
            up = np.repeat(np.repeat(m, step, axis=0), step, axis=1)[:h, :w]
            full = np.zeros_like(a0.fg)
            full[:up.shape[0], :up.shape[1]] = up
            full &= a0.fg
            if full.sum() == 0:
                s_["mask"] = None
            else:
                s_["mask"] = full
                ys, xs = np.nonzero(full)
                s_["bbox"] = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
                s_["pixels"] = int(full.sum())
                s_["ratio"] = round(float(full.sum()) / max(1.0, float(a0.fg.sum())), 4)
        out = [s_ for s_ in out if s_.get("mask") is not None]
    return out
