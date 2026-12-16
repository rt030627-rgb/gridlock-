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
from PIL import Image, ImageFile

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
    """Detect a checkerboard background: corner block label alternation >= 0.75."""
    h, w = rgba.shape[:2]
    # take border pixels; quantise to see alternation
    for block in (16, 32, 64):
        if w < block * 2 or h < block * 2:
            continue
        corners = [
            rgba[0:block, 0:block],
            rgba[0:block, w - block : w],
            rgba[h - block : h, 0:block],
            rgba[h - block : h, w - block : w],
        ]
        labels = []
        for c in corners:
            m = c[:, :, :3].reshape(-1, 3).mean(axis=0)
            labels.append(tuple(int(round(v)) for v in m))
        # checker: corners alternate (TL==BR != TR==BL)
        if labels[0] == labels[3] and labels[1] == labels[2] and labels[0] != labels[1]:
            return True, labels[0]
    return False, None


def _flood_fill_bg(rgba: np.ndarray, seed: tuple[int, int], tau: float) -> np.ndarray:
    """4-connected flood fill from seed over pixels within OKLab tau of the seed colour."""
    from .color_space import delta_e_ok, srgb8_to_oklab

    h, w = rgba.shape[:2]
    sy, sx = seed
    seed_lab = srgb8_to_oklab(tuple(int(v) for v in rgba[sy, sx, :3]))
    mask = np.zeros((h, w), dtype=bool)
    stack = [(sy, sx)]
    mask[sy, sx] = True
    while stack:
        y, x = stack.pop()
        for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
            if 0 <= ny < h and 0 <= nx < w and not mask[ny, nx]:
                c = rgba[ny, nx, :3]
                if delta_e_ok(seed_lab, srgb8_to_oklab((int(c[0]), int(c[1]), int(c[2])))) <= tau:
                    mask[ny, nx] = True
                    stack.append((ny, nx))
    return mask


def step_a0(rgba: np.ndarray, tau_bg: float = 0.06, alpha_threshold: int = ALPHA_TRANSPARENT,
            warnings_out: list[str] | None = None) -> A0Result:
    """Compute foreground mask and background mode from an RGBA array."""
    h, w = rgba.shape[:2]
    warns = warnings_out if warnings_out is not None else []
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
        # union of both checker colours found by flood fill from two corners
        m1 = _flood_fill_bg(rgba, (0, 0), max(tau_bg, 0.02))
        m2 = _flood_fill_bg(rgba, (0, w - 1), max(tau_bg, 0.02))
        bg = m1 | m2
        fg = ~bg
        frac = fg.mean()
        if frac < 0.01 or frac > 0.99:
            return A0Result(rgba, fg, "needs_hitl", 0.5, None, warns)
        return A0Result(rgba, fg, "checker", 0.9, None, warns)

    # solid chroma key: try corners
    best_mask = None
    best_area = -1
    for seed in ((0, 0), (0, w - 1), (h - 1, 0), (h - 1, w - 1)):
        m = _flood_fill_bg(rgba, seed, tau_bg)
        area = int(m.sum())
        if area > best_area:
            best_area = area
            best_mask = m
    if best_mask is not None:
        fg = ~best_mask
        frac = fg.mean()
        if 0.01 <= frac <= 0.99 and best_area > 0.02 * h * w:
            return A0Result(rgba, fg, "solid", 0.8, None, warns)
    return A0Result(rgba, np.ones((h, w), dtype=bool), "needs_hitl", 0.3, None, warns)
