"""Indexed PNG I/O and the GLSD1 semantic digest (spec §3.1-§3.2).

Two encoders:
* ``encode_indexed_png(..., deterministic=True)`` — hand-built stored DEFLATE
  (no zlib), byte-identical on every platform.
* ``deterministic=False`` — zlib level 9 (byte-identical only within one zlib impl).

Chunk order is fixed: IHDR -> PLTE -> tRNS -> IDAT (single chunk) -> IEND.
"""

from __future__ import annotations

import hashlib
import struct
import zlib
from typing import Sequence

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _crc32(data: bytes) -> int:
    return zlib.crc32(data) & 0xFFFFFFFF


def _chunk(ctype: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + ctype
        + data
        + struct.pack(">I", _crc32(ctype + data))
    )


def semantic_digest(
    width: int,
    height: int,
    palette_rgb: Sequence[tuple[int, int, int]],
    index_grid: bytes,
) -> str:
    """GLSD1 digest: SHA-256 over header bytes, palette (idx1 order), grid."""
    n = len(palette_rgb)
    if len(index_grid) != width * height:
        raise ValueError("index_grid length must equal width*height")
    h = hashlib.sha256()
    h.update(b"GLSD1")
    h.update(struct.pack("<II", width, height))
    h.update(struct.pack("<H", n))
    for r, g, b in palette_rgb:
        h.update(bytes((r & 255, g & 255, b & 255)))
    h.update(bytes(index_grid))
    return h.hexdigest()


def _stored_deflate(scanlines: bytes) -> bytes:
    """zlib stream with DEFLATE stored blocks only (deterministic)."""
    out = bytearray()
    out += bytes((0x78, 0x01))
    pos = 0
    total = len(scanlines)
    if total == 0:
        out += bytes((0x01, 0x00, 0x00, 0xFF, 0xFF))
    while pos < total:
        block = scanlines[pos : pos + 65535]
        pos += len(block)
        final = 1 if pos >= total else 0
        out.append(final)  # BTYPE=00 stored
        ln = len(block)
        out += struct.pack("<HH", ln, (~ln) & 0xFFFF)
        out += block
    out += struct.pack(">I", zlib.adler32(scanlines) & 0xFFFFFFFF)
    return bytes(out)


def encode_indexed_png(
    width: int,
    height: int,
    palette_rgb: Sequence[tuple[int, int, int]],
    index_grid: bytes,
    deterministic: bool = True,
) -> bytes:
    """Build an indexed-colour PNG with transparency at index 0.

    ``palette_rgb`` holds the colours for idx1..N; index 0 is (0,0,0) transparent.
    """
    if len(index_grid) != width * height:
        raise ValueError("index_grid length must equal width*height")
    if len(palette_rgb) > 255:
        raise ValueError("palette too large for 8-bit indexed PNG")
    plte = bytearray()
    plte += bytes((0, 0, 0))
    for r, g, b in palette_rgb:
        plte += bytes((r & 255, g & 255, b & 255))

    raw = bytearray()
    for y in range(height):
        raw.append(0)  # filter type None
        raw += index_grid[y * width : (y + 1) * width]

    if deterministic:
        idat = _stored_deflate(bytes(raw))
    else:
        idat = zlib.compress(bytes(raw), 9)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 3, 0, 0, 0)
    trns = b"\x00"  # index 0 transparent
    return b"".join(
        (
            PNG_SIGNATURE,
            _chunk(b"IHDR", ihdr),
            _chunk(b"PLTE", bytes(plte)),
            _chunk(b"tRNS", trns),
            _chunk(b"IDAT", idat),
            _chunk(b"IEND", b""),
        )
    )


def encode_rgba_png(
    width: int,
    height: int,
    rgba: bytes,
    deterministic: bool = True,
) -> bytes:
    """Truecolour + alpha PNG (color type 6, 8-bit, filter 0).

    Used when a per-frame atlas palette union exceeds the 255 opaque colours an
    8-bit indexed PNG can carry.  ``rgba`` is row-major R,G,B,A bytes
    (width*height*4).  Chunk order: IHDR -> IDAT -> IEND (no PLTE/tRNS).
    """
    if len(rgba) != width * height * 4:
        raise ValueError("rgba length must equal width*height*4")
    stride = width * 4
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # filter type None
        raw += rgba[y * stride : (y + 1) * stride]
    if deterministic:
        idat = _stored_deflate(bytes(raw))
    else:
        idat = zlib.compress(bytes(raw), 9)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"".join(
        (
            PNG_SIGNATURE,
            _chunk(b"IHDR", ihdr),
            _chunk(b"IDAT", idat),
            _chunk(b"IEND", b""),
        )
    )


def decode_indexed_png(data: bytes) -> tuple[int, int, list[tuple[int, int, int]], bytes]:
    """Decode an indexed PNG written by this module back to (w,h,palette_rgb,grid).

    Parses PLTE directly so index 0 (transparent) is dropped and the palette keeps
    exactly the colours idx1..N in order.
    """
    from PIL import Image
    import io

    plte = b""
    pos = 8
    while pos + 8 <= len(data):
        ln = int.from_bytes(data[pos : pos + 4], "big")
        ctype = data[pos + 4 : pos + 8]
        if ctype == b"PLTE":
            plte = data[pos + 8 : pos + 8 + ln]
            break
        pos += 12 + ln
    img = Image.open(io.BytesIO(data))
    w, h = img.size
    grid = img.convert("P").tobytes() if img.mode != "P" else img.tobytes()
    pal_rgb = []
    for i in range(3, len(plte) - 2, 3):
        pal_rgb.append((plte[i], plte[i + 1], plte[i + 2]))
    return w, h, pal_rgb, grid
