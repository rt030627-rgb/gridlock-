"""OKLab/OKLCH colour space, sRGB conversion and CSS Color 4 gamut mapping.

Pinned source: https://www.w3.org/TR/2025/CRD-css-color-4-20250424/ §13.2.1
(local MINDE gamut mapping, JND = 0.02, epsilon = 1e-4).
"""

from __future__ import annotations

import math

# --- sRGB <-> linear -------------------------------------------------------

def srgb_to_linear(c: float) -> float:
    if c <= 0.04045:
        return c / 12.92
    return ((c + 0.055) / 1.055) ** 2.4


def linear_to_srgb(c: float) -> float:
    if c <= 0.0031308:
        return 12.92 * c
    return 1.055 * (c ** (1 / 2.4)) - 0.055


# --- linear sRGB <-> OKLab ------------------------------------------------

def linear_srgb_to_oklab(r: float, g: float, b: float) -> tuple[float, float, float]:
    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l_ = _cbrt(l)
    m_ = _cbrt(m)
    s_ = _cbrt(s)
    return (
        0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
        1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
        0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_,
    )


def oklab_to_linear_srgb(L: float, a: float, b: float) -> tuple[float, float, float]:
    l_ = L + 0.3963377774 * a + 0.2158037573 * b
    m_ = L - 0.1055613458 * a - 0.0638541728 * b
    s_ = L - 0.0894841775 * a - 1.2914855480 * b
    l = l_ * l_ * l_
    m = m_ * m_ * m_
    s = s_ * s_ * s_
    return (
        4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
        -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
        -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s,
    )


def _cbrt(x: float) -> float:
    return math.copysign(abs(x) ** (1.0 / 3.0), x)


def srgb8_to_oklab(rgb: tuple[int, int, int]) -> tuple[float, float, float]:
    return linear_srgb_to_oklab(
        srgb_to_linear(rgb[0] / 255.0),
        srgb_to_linear(rgb[1] / 255.0),
        srgb_to_linear(rgb[2] / 255.0),
    )


def oklab_to_srgb8(L: float, a: float, b: float) -> tuple[int, int, int]:
    r, g, bl = oklab_to_linear_srgb(L, a, b)
    return (
        _to_u8(r),
        _to_u8(g),
        _to_u8(bl),
    )


def _to_u8(linear: float) -> int:
    v = linear_to_srgb(clamp01_local(linear))
    return max(0, min(255, int(round(v * 255.0))))


def clamp01_local(x: float) -> float:
    return 0.0 if x < 0.0 else 1.0 if x > 1.0 else x


def oklab_to_oklch(L: float, a: float, b: float) -> tuple[float, float, float]:
    C = math.hypot(a, b)
    h = math.degrees(math.atan2(b, a)) % 360.0
    return L, C, h


def oklch_to_oklab(L: float, C: float, h: float) -> tuple[float, float, float]:
    rad = math.radians(h)
    return L, C * math.cos(rad), C * math.sin(rad)


# --- deltaE -----------------------------------------------------------------

def delta_e_ok(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return math.sqrt(
        (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2
    )


# --- in-gamut test & CSS Color 4 gamut mapping -----------------------------

def _in_gamut_linear(r: float, g: float, b: float, eps: float = 1e-6) -> bool:
    return (
        -eps <= r <= 1 + eps
        and -eps <= g <= 1 + eps
        and -eps <= b <= 1 + eps
    )


def gamut_map_oklch(
    L: float, C: float, h: float, jnd: float = 0.02, epsilon: float = 1e-4
) -> tuple[float, float, float]:
    """CSS Color 4 §13.2.1 local MINDE gamut mapping, returns OKLCH in sRGB gamut."""
    if L <= 0.0:
        return (0.0, 0.0, 0.0)
    if L >= 1.0:
        return (1.0, 0.0, 0.0)
    if C < 0.0:
        C = 0.0
    a, b = C * math.cos(math.radians(h)), C * math.sin(math.radians(h))
    r, g, bl = oklab_to_linear_srgb(L, a, b)
    if _in_gamut_linear(r, g, bl):
        return (L, C, h)

    lo, hi = 0.0, C
    clipped = (L, a, b)
    while hi - lo > epsilon:
        mid = (lo + hi) / 2.0
        am, bm = mid * math.cos(math.radians(h)), mid * math.sin(math.radians(h))
        rr, gg, bb = oklab_to_linear_srgb(L, am, bm)
        if _in_gamut_linear(rr, gg, bb):
            lo = mid
            clipped = (L, am, bm)
            continue
        # clip to gamut and measure deltaE
        cr, cg, cb = (clamp01_local(rr), clamp01_local(gg), clamp01_local(bb))
        clipped_lab = linear_srgb_to_oklab(cr, cg, cb)
        if delta_e_ok(clipped_lab, (L, am, bm)) < jnd:
            return oklab_to_oklch(*clipped_lab)
        hi = mid
    lam = lo * math.cos(math.radians(h))
    lbm = lo * math.sin(math.radians(h))
    return oklab_to_oklch(L, lam, lbm)


def map_to_srgb8(L: float, C: float, h: float) -> tuple[int, int, int]:
    """Gamut-map an OKLCH colour and return sRGB 8-bit triplet."""
    Lm, Cm, hm = gamut_map_oklch(L, C, h)
    a, b = Cm * math.cos(math.radians(hm)), Cm * math.sin(math.radians(hm))
    return oklab_to_srgb8(Lm, a, b)
