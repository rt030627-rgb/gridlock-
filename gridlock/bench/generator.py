"""P0.1 benchmark: probabilistic-free procedural pixel art + 16 corruption kinds.

Originals are generated from a SplitMix64 seed so the whole dataset is
reproducible bit for bit. Calibration and evaluation sets are strictly split
by index — never mixed (spec §10).
"""

from __future__ import annotations

from functools import lru_cache

from dataclasses import dataclass, field
from typing import Any

import numpy as np
from PIL import Image, ImageFilter

from ..rng import SplitMix64

SIZES = (16, 32, 48, 64, 128)
TYPES = ("character", "item", "tile", "background")

CORRUPTIONS = (
    "clean_nearest",
    "phase_offset",
    "scale_odd",
    "bilinear",
    "bicubic",
    "jpeg_q90",
    "jpeg_q60",
    "gaussian_blur",
    "gaussian_noise",
    "salt_pepper",
    "palette_reduce",
    "contrast_saturation",
    "alpha_blend_checker",
    "alpha_blend_solid",
    "mixed_alpha_edge",
    "pixel_jitter",
)


@dataclass
class Original:
    name: str
    kind: str
    logical_w: int
    logical_h: int
    palette: list[tuple[int, int, int]]
    index_grid: bytes          # idx1 values, 0 = transparent
    split: str = "calibration"


def _pick_palette(rng: SplitMix64, n: int) -> list[tuple[int, int, int]]:
    """Pixel-art palette: outline + n-1 colours spaced >= 0.05 dE apart, L within 0.12."""
    from ..color_space import delta_e_ok, srgb8_to_oklab
    from ..color_space import map_to_srgb8

    base_hue = rng.randrange(360)
    pal = [(18, 14, 22)]  # outline (L ~ 0.17)
    labs = [srgb8_to_oklab(pal[0])]
    attempts = 0
    while len(pal) < n and attempts < 200:
        attempts += 1
        i = len(pal)
        L = 0.40 + 0.12 * (i / max(1, n - 1))
        C = 0.03 + 0.11 * rng.random()
        h = (base_hue + rng.randrange(-40, 41)) % 360
        rgb = map_to_srgb8(L, C * 1.0, h)
        lab = srgb8_to_oklab(rgb)
        # keep every colour distinguishable and inside the orphan rule's |dL|<0.12 band
        ok = all(delta_e_ok(lab, other) >= 0.05 for other in labs)
        ok = ok and all(abs(lab[0] - other[0]) < 0.12 for other in labs[1:])
        if ok:
            pal.append(rgb)
            labs.append(lab)
    return pal


def _blob(rng: SplitMix64, w: int, h: int, cx: float, cy: float, rx: float, ry: float, val: int, grid: bytearray):
    for y in range(h):
        for x in range(w):
            if ((x - cx) / max(rx, 1e-6)) ** 2 + ((y - cy) / max(ry, 1e-6)) ** 2 <= 1.0:
                grid[y * w + x] = val


def make_original(kind: str, size: int, seed: int, split: str) -> Original:
    rng = SplitMix64(seed)
    ncol = 4 + rng.randrange(6)  # 3..8 palette colours + outline
    pal = _pick_palette(rng, ncol)
    w = h = size
    grid = bytearray(w * h)
    nc = len(pal)  # idx1 range 1..nc-1

    if kind == "character":
        # head, body, legs + eyes
        _blob(rng, w, h, w * 0.5, h * 0.30, w * 0.22, h * 0.20, 1 + rng.randrange(max(1, nc - 1)), grid)
        _blob(rng, w, h, w * 0.5, h * 0.62, w * 0.28, h * 0.24, 1 + rng.randrange(max(1, nc - 1)), grid)
        for yy in range(int(h * 0.78), int(h * 0.96)):
            for xx in range(int(w * 0.34), int(w * 0.66)):
                grid[yy * w + xx] = 1 + rng.randrange(max(1, nc - 1))
        ex = int(w * 0.42)
        if ex < w and int(h * 0.28) < h:
            grid[int(h * 0.28) * w + ex] = 1
            grid[int(h * 0.28) * w + min(w - 1, ex + max(1, w // 8))] = 1
    elif kind == "item":
        # diagonal blade + hilt
        for i in range(min(w, h) - 2):
            x = 1 + i
            y = min(h, w) - 2 - i
            if 0 <= x < w and 0 <= y < h:
                grid[y * w + x] = 2
                if y + 1 < h:
                    grid[(y + 1) * w + x] = 2
        _blob(rng, w, h, w * 0.5, h * 0.78, w * 0.20, h * 0.10, 1 + rng.randrange(max(1, nc - 1)), grid)
    elif kind == "tile":
        # patchwork of 4x4 logical blocks plus single-pixel grout dots (logical detail)
        bs = 4
        for by in range(0, h, bs):
            for bx in range(0, w, bs):
                col = 1 + rng.randrange(max(1, nc - 1))
                for y in range(by, min(h, by + bs)):
                    for x in range(bx, min(w, bx + bs)):
                        grid[y * w + x] = col
        for _ in range(max(2, (w * h) // 40)):
            yy, xx = rng.randrange(1, h - 1), rng.randrange(1, w - 1)
            grid[yy * w + xx] = 1 + rng.randrange(max(1, nc - 1))
    else:  # background
        # sky bands, a hill silhouette and single-pixel stars
        bs = 4
        band_col = 0
        for y in range(h):
            if y % bs == 0:
                band_col = 1 + rng.randrange(max(1, nc - 1))
                prev = band_col
                # ensure adjacent bands differ so the 4-row boundary carries energy
                while band_col == prev and nc - 1 > 1:
                    band_col = 1 + rng.randrange(max(1, nc - 1))
            for x in range(w):
                grid[y * w + x] = band_col
        hill_col = 1 + rng.randrange(max(1, nc - 1))
        for x in range(w):
            hy = int(h * 0.62 + 0.12 * h * ((x * 37 % 11) / 11.0))
            for y in range(hy, h):
                grid[y * w + x] = hill_col
        for _ in range(max(2, (w * h) // 50)):
            yy, xx = rng.randrange(1, int(h * 0.55) - 1), rng.randrange(1, w - 1)
            grid[yy * w + xx] = 1

    # always at least one transparent pixel on chars/items
    if kind in ("character", "item"):
        for i in range(0, max(1, (w * h) // 12)):
            grid[rng.randrange(w * h)] = 0
    else:
        # tile/background: a transparent border ring so the alpha contract applies
        for x in range(w):
            grid[x] = 0
            grid[(h - 1) * w + x] = 0
        for y in range(h):
            grid[y * w] = 0
            grid[y * w + w - 1] = 0

    return Original(f"{kind}_{size}_{seed % 1000:03d}", kind, w, h, pal, bytes(grid), split)


def _canonical(o: Original) -> Original:
    """Apply the §5.4 topology rules once so a "clean" truth grid is a fixed point.

    The truth grid must stay identical to the one the benchmark was authored against,
    so the A-16 high-contrast orphan protection is disabled here (distance threshold
    above any OKLab distance).
    """
    import numpy as np
    from ..color_arr import rgb8_to_oklab_arr
    from ..topology import clean_topology

    arr = np.frombuffer(o.index_grid, dtype=np.uint8).reshape(o.logical_h, o.logical_w).copy()
    pal_lab = rgb8_to_oklab_arr(np.array(o.palette, dtype=np.uint8))
    out = clean_topology(arr, pal_lab, orphan_max_delta_e=99.0)
    return Original(o.name, o.kind, o.logical_w, o.logical_h, o.palette, out.tobytes(), o.split)


@lru_cache(maxsize=1)
def _build_originals_cached() -> tuple[Original, ...]:
    out: list[Original] = []
    for si, size in enumerate(SIZES):
        for ti, kind in enumerate(TYPES):
            for rep in range(2):
                idx = si * 16 + ti * 4 + rep
                split = "calibration" if (rep == 0) else "evaluation"
                seed = 1000 + idx * 17 + 3
                out.append(_canonical(make_original(kind, size, seed, split)))
    return tuple(out)


def build_originals() -> list[Original]:
    """40 originals: 8 per size (2 kinds each), 4 calibration / 4 eval per size.

    Cached (A-19): the canonicalisation pass is deterministic and pure, and the
    test suite calls this dozens of times. A fresh list is returned each call.
    """
    return list(_build_originals_cached())


def original_to_array(o: Original) -> np.ndarray:
    """Return an RGBA uint8 array at logical size."""
    pal = np.zeros((len(o.palette) + 1, 4), dtype=np.uint8)
    for i, (r, g, b) in enumerate(o.palette, start=1):
        pal[i] = (r, g, b, 255)
    grid = np.frombuffer(o.index_grid, dtype=np.uint8).reshape(o.logical_h, o.logical_w)
    return pal[grid]


def to_pil(arr: np.ndarray) -> Image.Image:
    return Image.fromarray(arr, mode="RGBA")


def _upscale_nearest(arr: np.ndarray, k: float, phase_x: float, phase_y: float) -> np.ndarray:
    """Nearest upscale with fractional phase in source pixels (0.25 px granularity)."""
    h, w = arr.shape[:2]
    out_w = int(round(w * k))
    out_h = int(round(h * k))
    ys = np.floor((np.arange(out_h) + 0.5) / k + phase_y).astype(int).clip(0, h - 1)
    xs = np.floor((np.arange(out_w) + 0.5) / k + phase_x).astype(int).clip(0, w - 1)
    return arr[ys][:, xs]


def corrupt(o: Original, category: str, k: int = 6, seed: int = 7) -> tuple[Image.Image, dict[str, Any]]:
    """Apply one corruption to an original; return (image, truth metadata)."""
    rng = SplitMix64(seed)
    arr = original_to_array(o)
    meta: dict[str, Any] = {"category": category, "scale": float(k), "phase_x": 0.0, "phase_y": 0.0,
                            "logical_w": o.logical_w, "logical_h": o.logical_h}

    if category == "clean_nearest":
        img = _upscale_nearest(arr, k, 0.0, 0.0)
        return to_pil(img), meta

    if category == "phase_offset":
        px = rng.random() * 0.75
        py = rng.random() * 0.75
        meta["phase_x"], meta["phase_y"] = px, py
        img = _upscale_nearest(arr, k, px, py)
        return to_pil(img), meta

    if category == "scale_odd":
        kk = k + 0.3
        meta["scale"] = kk
        im = to_pil(arr).resize((int(round(o.logical_w * kk)), int(round(o.logical_h * kk))), Image.BILINEAR)
        return im, meta

    if category in ("bilinear", "bicubic"):
        method = Image.BILINEAR if category == "bilinear" else Image.BICUBIC
        im = to_pil(arr).resize((o.logical_w * k, o.logical_h * k), method)
        return im, meta

    if category.startswith("jpeg_"):
        q = 90 if category.endswith("90") else 60
        im = to_pil(_upscale_nearest(arr, k, 0, 0)).convert("RGB")
        import io

        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=q)
        return Image.open(io.BytesIO(buf.getvalue())).convert("RGBA"), meta

    if category == "gaussian_blur":
        im = to_pil(_upscale_nearest(arr, k, 0, 0)).filter(ImageFilter.GaussianBlur(radius=1.2))
        return im, meta

    if category == "gaussian_noise":
        img = _upscale_nearest(arr, k, 0, 0).astype(np.int16)
        noise = np.array([int((rng.random() - 0.5) * 44) for _ in range(img.shape[0] * img.shape[1] * 3)],
                         dtype=np.int16).reshape(img.shape[0], img.shape[1], 3)
        img[:, :, :3] = np.clip(img[:, :, :3] + noise, 0, 255)
        return to_pil(img.astype(np.uint8)), meta

    if category == "salt_pepper":
        img = _upscale_nearest(arr, k, 0, 0).astype(np.uint8).copy()
        h2, w2 = img.shape[:2]
        for _ in range(max(1, (h2 * w2) // 200)):
            y, x = rng.randrange(h2), rng.randrange(w2)
            img[y, x, :3] = 0 if rng.randrange(2) else 255
        return to_pil(img), meta

    if category == "palette_reduce":
        im = to_pil(_upscale_nearest(arr, k, 0, 0)).convert("RGB").quantize(colors=8).convert("RGBA")
        return im, meta

    if category == "contrast_saturation":
        im = _upscale_nearest(arr, k, 0, 0).astype(np.float32)
        im[:, :, :3] = np.clip((im[:, :, :3] - 128) * 1.15 + 128, 0, 255)
        return to_pil(im.astype(np.uint8)), meta

    if category == "alpha_blend_checker":
        img = _upscale_nearest(arr, k, 0, 0).astype(np.float32)
        h2, w2 = img.shape[:2]
        yy, xx = np.mgrid[0:h2, 0:w2]
        checker = (((yy // 8) + (xx // 8)) % 2 == 0).astype(np.float32)[..., None]
        bg = np.where(checker > 0, 235.0, 180.0)
        a = img[:, :, 3:4] / 255.0
        img[:, :, :3] = img[:, :, :3] * a + bg * (1 - a)
        img[:, :, 3] = 255
        return to_pil(img.astype(np.uint8)), meta

    if category == "alpha_blend_solid":
        img = _upscale_nearest(arr, k, 0, 0).astype(np.float32)
        a = img[:, :, 3:4] / 255.0
        bg = np.array([250.0, 250.0, 250.0])[None, None, :]
        img[:, :, :3] = img[:, :, :3] * a + bg * (1 - a)
        img[:, :, 3] = 255
        return to_pil(img.astype(np.uint8)), meta

    if category == "mixed_alpha_edge":
        img = _upscale_nearest(arr, k, 0, 0).astype(np.float32)
        # soften edges: where a neighbour is transparent, alpha becomes half
        al = img[:, :, 3]
        inner = al > 0
        nb = np.zeros_like(al)
        nb[:, :-1] = np.maximum(nb[:, :-1], (al[:, 1:] == 0))
        nb[1:, :] = np.maximum(nb[1:, :], (al[:-1, :] == 0))
        edge = inner & (nb > 0)
        img[:, :, 3] = np.where(edge, 128, img[:, :, 3])
        return to_pil(img.astype(np.uint8)), meta

    if category == "pixel_jitter":
        img = _upscale_nearest(arr, k, 0, 0).copy()
        h2, w2 = img.shape[:2]
        for _ in range(max(1, (h2 * w2) // 5000)):
            y, x = rng.randrange(h2), rng.randrange(w2)
            img[y, x] = img[min(h2 - 1, y + 1), min(w2 - 1, x + 1)]
        return to_pil(img), meta

    raise ValueError(f"unknown corruption {category}")
