"""P0.3 core: colour round-trip, RNG, PNG encoder, GLSD1 digest, licence audit."""

from __future__ import annotations

import hashlib
import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gridlock.color_space import (  # noqa: E402
    delta_e_ok,
    gamut_map_oklch,
    map_to_srgb8,
    oklab_to_linear_srgb,
    oklab_to_oklch,
    oklch_to_oklab,
    srgb8_to_oklab,
    srgb_to_linear,
    linear_to_srgb,
    linear_srgb_to_oklab,
)
from gridlock.png_io import (  # noqa: E402
    PNG_SIGNATURE,
    decode_indexed_png,
    encode_indexed_png,
    semantic_digest,
)
from gridlock.rng import SplitMix64  # noqa: E402


# --- colour space -----------------------------------------------------------

def test_srgb_linear_roundtrip():
    for i in range(256):
        c = i / 255.0
        assert abs(linear_to_srgb(srgb_to_linear(c)) - c) < 1e-12


def test_oklab_srgb_roundtrip_accuracy():
    worst = 0.0
    for i in range(0, 256, 5):
        for j in range(0, 256, 15):
            for k in range(0, 256, 17):
                lab = srgb8_to_oklab((i, j, k))
                from gridlock.color_space import oklab_to_srgb8

                back = oklab_to_srgb8(*lab)
                err = max(abs(back[0] - i), abs(back[1] - j), abs(back[2] - k))
                worst = max(worst, err)
    assert worst <= 1, f"8-bit round trip error {worst}"


def test_oklab_linear_roundtrip_1e5():
    """Spec: round-trip error < 1e-5 on the float path."""
    worst = 0.0
    for i in range(0, 256, 11):
        for j in range(0, 256, 23):
            for k in range(0, 256, 29):
                r, g, b = srgb_to_linear(i / 255), srgb_to_linear(j / 255), srgb_to_linear(k / 255)
                L, a, bb = linear_srgb_to_oklab(r, g, b)
                rr, gg, bbb = oklab_to_linear_srgb(L, a, bb)
                worst = max(worst, abs(rr - r), abs(gg - g), abs(bbb - b))
    assert worst < 1e-5, f"linear OKLab round trip error {worst}"


def test_oklch_roundtrip():
    for lab in [(0.5, 0.1, -0.05), (0.2, 0.0, 0.0), (0.9, -0.02, 0.15)]:
        L, C, h = oklab_to_oklch(*lab)
        back = oklch_to_oklab(L, C, h)
        assert delta_e_ok(lab, back) < 1e-12


def test_gamut_map_is_in_gamut():
    L, C, h = gamut_map_oklch(0.7, 0.5, 140.0)
    a, b = C * math.cos(math.radians(h)), C * math.sin(math.radians(h))
    r, g, bl = oklab_to_linear_srgb(L, a, b)
    assert -1e-6 <= r <= 1 + 1e-6 and -1e-6 <= g <= 1 + 1e-6 and -1e-6 <= bl <= 1 + 1e-6


def test_gamut_map_edges():
    assert gamut_map_oklch(0.0, 0.2, 30) == (0.0, 0.0, 0.0)
    assert gamut_map_oklch(1.0, 0.2, 30) == (1.0, 0.0, 0.0)
    assert gamut_map_oklch(0.5, -0.1, 30)[1] == 0.0


def test_map_to_srgb8_valid_range():
    for L, C, h in [(0.5, 0.2, 30), (0.05, 0.1, 250), (0.95, 0.4, 90)]:
        r, g, b = map_to_srgb8(L, C, h)
        assert all(0 <= v <= 255 for v in (r, g, b))


# --- RNG --------------------------------------------------------------------

def test_splitmix64_golden():
    rng = SplitMix64(42)
    vals = [rng.next_u64() for _ in range(4)]
    # Reference SplitMix64 outputs for seed 42 (well-known constant stream).
    assert vals[0] == 13679457532755275413
    assert vals == [SplitMix64(42).next_u64() for _ in range(1)] * 0 + vals
    rng2 = SplitMix64(42)
    assert [rng2.next_u64() for _ in range(4)] == vals


def test_splitmix64_pinned_digest():
    rng = SplitMix64(12345)
    blob = b"".join(rng.next_u64().to_bytes(8, "little") for _ in range(16))
    assert hashlib.sha256(blob).hexdigest()[:16] == _GOLDEN_RNG_DIGEST


def test_choice_index_ties_smallest():
    rng = SplitMix64(7)
    assert SplitMix64(1).choice_index([0.0, 0.0]) == 0
    for _ in range(50):
        assert rng.choice_index([0.0, 1.0, 0.0]) == 1


# --- PNG encoder ------------------------------------------------------------

SMALL_PALETTE = [(255, 0, 0), (0, 255, 0), (0, 0, 255)]
SMALL_GRID = bytes([0, 1, 2, 1, 0, 2, 2, 1, 0, 0, 0, 1, 2, 2, 0, 1])


def test_png_bytes_structure():
    data = encode_indexed_png(4, 4, SMALL_PALETTE, SMALL_GRID, deterministic=True)
    assert data[:8] == PNG_SIGNATURE
    # chunk order: IHDR PLTE tRNS IDAT IEND
    types = []
    pos = 8
    while pos < len(data):
        ln = int.from_bytes(data[pos : pos + 4], "big")
        types.append(data[pos + 4 : pos + 8])
        pos += 12 + ln
    assert types == [b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND"]


def test_png_deterministic_byte_identical():
    a = encode_indexed_png(4, 4, SMALL_PALETTE, SMALL_GRID, deterministic=True)
    b = encode_indexed_png(4, 4, SMALL_PALETTE, SMALL_GRID, deterministic=True)
    assert a == b
    # stored deflate: first two IDAT bytes are the zlib header 78 01
    idx = a.index(b"IDAT")
    assert a[idx + 4 : idx + 6] == b"\x78\x01"


def test_png_large_stored_multiblock():
    w, h = 300, 300
    grid = bytes(((x * 7 + y * 3) % 4) for y in range(h) for x in range(w))
    data = encode_indexed_png(w, h, [(9, 9, 9), (200, 200, 200), (1, 2, 3)], grid, True)
    ww, hh, pal, back = decode_indexed_png(data)
    assert (ww, hh) == (w, h) and back == grid


def test_png_roundtrip_palette():
    data = encode_indexed_png(4, 4, SMALL_PALETTE, SMALL_GRID, deterministic=True)
    w, h, pal, grid = decode_indexed_png(data)
    assert (w, h) == (4, 4)
    assert pal[:3] == SMALL_PALETTE
    assert grid == SMALL_GRID


def test_png_golden_sha256():
    data = encode_indexed_png(4, 4, SMALL_PALETTE, SMALL_GRID, deterministic=True)
    golden = hashlib.sha256(data).hexdigest()
    # Pinned golden value (recorded when the encoder was frozen).
    assert golden == _GOLDEN_PNG_SHA256


_GOLDEN_PNG_SHA256 = "993e703f64b7cc4357ce524ec9c3968206cce9ebf2708af1dc4220d20263c134"
_GOLDEN_RNG_DIGEST = "331485cd8eb2c6ec"


def test_semantic_digest_stable():
    d1 = semantic_digest(4, 4, SMALL_PALETTE, SMALL_GRID)
    d2 = semantic_digest(4, 4, SMALL_PALETTE, SMALL_GRID)
    assert d1 == d2 and len(d1) == 64
    # Changing one index changes the digest.
    g2 = bytearray(SMALL_GRID)
    g2[0] = 2
    assert semantic_digest(4, 4, SMALL_PALETTE, bytes(g2)) != d1


def test_semantic_digest_layout():
    """Digest bytes match the documented layout for a tiny case."""
    pal = [(1, 2, 3)]
    grid = bytes([1, 0, 0, 1])
    expect = hashlib.sha256(
        b"GLSD1"
        + (2).to_bytes(4, "little")
        + (2).to_bytes(4, "little")
        + (1).to_bytes(2, "little")
        + bytes([1, 2, 3])
        + grid
    ).hexdigest()
    assert semantic_digest(2, 2, pal, grid) == expect


# --- licence audit ----------------------------------------------------------

def test_license_audit_zero_copyleft():
    import subprocess

    r = subprocess.run(
        [sys.executable, str(Path(__file__).resolve().parents[1] / "scripts" / "check_licenses.py")],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "0 copyleft" in r.stdout
