"""Vectorised OKLab helpers (numpy) for Stage A profiles and cell sampling."""

from __future__ import annotations

import numpy as np

from .color_space import OKLAB_LAB_FROM_LMS, OKLAB_LMS_FROM_LINEAR


def srgb_to_linear_arr(c: np.ndarray) -> np.ndarray:
    c = c.astype(np.float64)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def linear_to_srgb_arr(c: np.ndarray) -> np.ndarray:
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.0031308, 12.92 * c, 1.055 * np.power(c, 1 / 2.4) - 0.055)


# Exact 8-bit sRGB -> linear LUT (bit-identical to srgb_to_linear_arr(c/255.0)).
_SRGB8_TO_LINEAR = srgb_to_linear_arr(np.arange(256, dtype=np.float64) / 255.0)


_OKLAB_M1 = np.array(OKLAB_LMS_FROM_LINEAR, dtype=np.float64)
_OKLAB_M2 = np.array(OKLAB_LAB_FROM_LMS, dtype=np.float64)


def rgb8_to_oklab_arr(rgb: np.ndarray) -> np.ndarray:
    """rgb: (..., 3) uint8 -> (..., 3) float64 OKLab.

    The matrix products are identical to the scalar expressions (checked bitwise
    on random input; golden_digests --check is the standing gate) and about 2x
    faster on large strips.
    """
    if rgb.dtype == np.uint8:
        lin = _SRGB8_TO_LINEAR[rgb]
    else:
        lin = srgb_to_linear_arr(rgb.astype(np.float64) / 255.0)
    lms = np.cbrt(lin @ _OKLAB_M1.T)
    return lms @ _OKLAB_M2.T


def oklab_to_rgb8_arr(lab: np.ndarray) -> np.ndarray:
    L, A, B = lab[..., 0], lab[..., 1], lab[..., 2]
    l_ = L + 0.3963377774 * A + 0.2158037573 * B
    m_ = L - 0.1055613458 * A - 0.0638541728 * B
    s_ = L - 0.0894841775 * A - 1.2914855480 * B
    l, m, s = l_ ** 3, m_ ** 3, s_ ** 3
    r = 4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s
    g = -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s
    b = -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s
    return np.round(linear_to_srgb_arr(np.stack([r, g, b], axis=-1)) * 255.0).clip(0, 255)
