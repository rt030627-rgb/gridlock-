"""v2.0 Step 4: pure-Python 8-bit Indexed ``.aseprite`` writer and strict parser.

Implements the public Aseprite binary file format (no external dependency, only
``struct`` + ``zlib``):

* File Header (128 bytes, magic ``0xA5E0``, colour depth 8 bpp indexed,
  transparent index 0)
* one Frame (magic ``0xF1FA``) with chunks
* ``0x2019`` Palette chunk (index 0 = transparent black)
* ``0x2004`` Layer chunk per part (layer name = part name, UTF-8)
* ``0x2005`` Compressed Indexed Image Cel per part (zlib-compressed, cropped to
  the part's bounding box, exact ``(x, y)`` offset on the full 1x canvas)

``parse_aseprite`` is a strict reader used by tests to prove that the layers,
names, palette and pixels round-trip back to the original 1x grid pixel-for-pixel.
"""

from __future__ import annotations

import struct
import zlib
from typing import Any, Sequence

import numpy as np

HEADER_MAGIC = 0xA5E0
FRAME_MAGIC = 0xF1FA
CHUNK_LAYER = 0x2004
CHUNK_CEL = 0x2005
CHUNK_PALETTE = 0x2019
CEL_TYPE_COMPRESSED = 2


def _string(s: str) -> bytes:
    b = s.encode("utf-8")[:255]
    return struct.pack("<H", len(b)) + b


def _bbox_of(mask: np.ndarray) -> tuple[int, int, int, int]:
    ys = np.flatnonzero(mask.any(axis=1))
    xs = np.flatnonzero(mask.any(axis=0))
    if ys.size == 0:
        return 0, 0, 0, 0
    return int(xs[0]), int(ys[0]), int(xs[-1] - xs[0] + 1), int(ys[-1] - ys[0] + 1)


def _chunk(ctype: int, data: bytes) -> bytes:
    return struct.pack("<IH", 6 + len(data), ctype) + data


def _palette_chunk(palette_hex: Sequence[str]) -> bytes:
    """0x2019 palette: entry 0 is transparent, entries 1..N are the sprite palette.

    Per the spec an entry is ``WORD flags, BYTE r, g, b, a`` and a name STRING
    only follows when ``flags & 1`` (HAS_NAME).  Writing the name string without
    setting that flag makes Aseprite's decoder advance 6 bytes per entry and
    land in the middle of the next chunk (which then reads as chunk type 0,
    "Unsupported chunk type 0").  We write no entry names at all.
    """
    entries = [(0, 0, 0, 0)]
    for h in palette_hex:
        hh = h.lstrip("#")
        entries.append((int(hh[0:2], 16), int(hh[2:4], 16), int(hh[4:6], 16), 255))
    body = struct.pack("<III", len(entries), 0, len(entries) - 1) + b"\x00" * 8
    for r, g, b, a in entries:
        body += struct.pack("<HBBBB", 0, r, g, b, a)
    return _chunk(CHUNK_PALETTE, body)


def _layer_chunk(name: str, visible: bool = True) -> bytes:
    flags = 0x01 if visible else 0x02        # 1 = visible, 2 = editable
    flags |= 0x02
    body = struct.pack("<HHHHHHB", flags, 0, 0, 0, 0, 0, 255) + b"\x00" * 3 + _string(name)
    return _chunk(CHUNK_LAYER, body)


def _cel_chunk(layer_index: int, x: int, y: int, pixels: np.ndarray) -> bytes:
    """Compressed indexed cel; ``pixels`` is (h, w) uint8 already cropped."""
    h, w = int(pixels.shape[0]), int(pixels.shape[1])
    comp = zlib.compress(pixels.tobytes(), 9)
    body = struct.pack("<HhhB", layer_index, x, y, 255) + struct.pack("<H", CEL_TYPE_COMPRESSED) \
        + b"\x00" * 7 + struct.pack("<HH", w, h) + comp
    return _chunk(CHUNK_CEL, body)


def build_aseprite(idx: np.ndarray, palette_hex: Sequence[str],
                   part_map: np.ndarray, names: Sequence[str]) -> bytes:
    """Write a multi-layer 8-bit indexed ``.aseprite`` for a part partition."""
    idx = np.asarray(idx, dtype=np.uint8)
    part_map = np.asarray(part_map, dtype=np.int32)
    if idx.shape != part_map.shape:
        raise ValueError("idx and part_map shapes differ")
    h, w = idx.shape
    k = int(part_map.max()) if part_map.size else 0
    if len(names) < k:
        raise ValueError("need a name for every part")
    if len(palette_hex) > 255:
        raise ValueError("palette too large for 8-bit indexed aseprite")

    chunks: list[bytes] = [_palette_chunk(palette_hex)]
    for p in range(1, k + 1):
        chunks.append(_layer_chunk(str(names[p - 1])[:64] or f"Part {p}"))
    for p in range(1, k + 1):
        m = part_map == p
        if not m.any() or not (idx[m] > 0).any():
            # empty layer: a 1x1 transparent cel keeps the layer visible in every viewer
            chunks.append(_cel_chunk(p - 1, 0, 0, np.zeros((1, 1), dtype=np.uint8)))
            continue
        x, y, bw, bh = _bbox_of(m)
        layer = np.zeros((bh, bw), dtype=np.uint8)
        sub = idx[y:y + bh, x:x + bw]
        mm = m[y:y + bh, x:x + bw]
        layer[mm] = sub[mm]
        chunks.append(_cel_chunk(p - 1, x, y, layer))

    payload = b"".join(chunks)
    frame_size = 16 + len(payload)
    frame = struct.pack("<IHHH2sI", frame_size, FRAME_MAGIC, len(chunks), 100, b"\x00\x00", len(chunks)) + payload
    hb = bytearray()
    hb += struct.pack("<I", 128 + len(frame))       # file size
    hb += struct.pack("<H", HEADER_MAGIC)
    hb += struct.pack("<H", 1)                      # frames
    hb += struct.pack("<HH", w, h)
    hb += struct.pack("<H", 8)                      # colour depth: 8 bpp indexed
    hb += struct.pack("<I", 1)                      # flags: layer opacity valid
    hb += struct.pack("<H", 100)                    # speed (ms)
    hb += struct.pack("<I", 0) + struct.pack("<I", 0)
    hb += struct.pack("<B", 0)                      # transparent index
    hb += b"\x00\x00\x00"
    hb += struct.pack("<H", len(palette_hex) + 1)   # number of colours
    hb += struct.pack("<BB", 1, 1)                  # pixel width / height
    hb += struct.pack("<hhHH", 0, 0, 16, 16)        # grid x, y, w, h
    hb += b"\x00" * 84
    assert len(hb) == 128, len(hb)
    return bytes(hb) + frame


def _frame_bytes(chunks: list[bytes], duration_ms: int) -> bytes:
    payload = b"".join(chunks)
    frame_size = 16 + len(payload)
    return struct.pack("<IHHH2sI", frame_size, FRAME_MAGIC, len(chunks), int(duration_ms),
                       b"\x00\x00", len(chunks)) + payload


def _aseprite_header(w: int, h: int, n_frames: int, file_size: int, palette_count: int) -> bytes:
    hb = bytearray()
    hb += struct.pack("<I", file_size)
    hb += struct.pack("<H", HEADER_MAGIC)
    hb += struct.pack("<H", n_frames)
    hb += struct.pack("<HH", w, h)
    hb += struct.pack("<H", 8)                      # colour depth: 8 bpp indexed
    hb += struct.pack("<I", 1)                      # flags: layer opacity valid
    hb += struct.pack("<H", 100)                    # speed (ms)
    hb += struct.pack("<I", 0) + struct.pack("<I", 0)
    hb += struct.pack("<B", 0)                      # transparent index
    hb += b"\x00\x00\x00"
    hb += struct.pack("<H", palette_count)
    hb += struct.pack("<BB", 1, 1)
    hb += struct.pack("<hhHH", 0, 0, 16, 16)
    hb += b"\x00" * 84
    assert len(hb) == 128, len(hb)
    return bytes(hb)


def build_aseprite_frames(
    idx_frames: Sequence[np.ndarray],
    palette_hex: Sequence[str],
    part_maps: Sequence[np.ndarray] | None = None,
    names: Sequence[str] | None = None,
    durations_ms: Sequence[int] | None = None,
) -> bytes:
    """v3.0: multi-frame 8-bit indexed ``.aseprite`` — frames = animation, layers = parts.

    ``part_maps`` is one int32 map per frame (0 = transparent, 1..k = part id,
    -1 = unknown → exported as an extra ``unknown`` layer).  Without maps the
    whole frame is one ``Layer 1``.  Layer chunks go in the first frame only.
    """
    frames = [np.asarray(a, dtype=np.uint8) for a in idx_frames]
    if not frames:
        raise ValueError("no frames")
    h, w = frames[0].shape
    for a in frames:
        if a.shape != (h, w):
            raise ValueError("frame shapes differ")
    if len(palette_hex) > 255:
        raise ValueError("palette too large for 8-bit indexed aseprite")
    n = len(frames)

    if part_maps is None:
        layer_names = ["Layer 1"]
        maps = [np.where(a > 0, 1, 0).astype(np.int32) for a in frames]
    else:
        maps = [np.asarray(m, dtype=np.int32) for m in part_maps]
        if len(maps) != n:
            raise ValueError("need one part map per frame")
        layer_names = [str(x)[:64] or f"Part {i + 1}" for i, x in enumerate(names or [])]
        k0 = int(max(int(m.max()) for m in maps)) if maps else 0
        if len(layer_names) < k0:
            raise ValueError("need a name for every part")
        if any((m < 0).any() for m in maps):
            layer_names = layer_names[:k0] + ["unknown"]
            k0 += 1
            maps = [np.where(m < 0, k0, m).astype(np.int32) for m in maps]
    k = len(layer_names)

    durs = list(durations_ms) if durations_ms is not None else [100] * n
    if len(durs) != n:
        raise ValueError("need one duration per frame")

    first_chunks = [_palette_chunk(palette_hex)]
    for p in range(1, k + 1):
        first_chunks.append(_layer_chunk(layer_names[p - 1]))
    body_frames: list[bytes] = []
    for fi in range(n):
        chunks = list(first_chunks) if fi == 0 else []
        for p in range(1, k + 1):
            m = maps[fi] == p
            if not m.any() or not (frames[fi][m] > 0).any():
                chunks.append(_cel_chunk(p - 1, 0, 0, np.zeros((1, 1), dtype=np.uint8)))
                continue
            x, y, bw, bh = _bbox_of(m)
            layer = np.zeros((bh, bw), dtype=np.uint8)
            sub = frames[fi][y:y + bh, x:x + bw]
            mm = m[y:y + bh, x:x + bw]
            layer[mm] = sub[mm]
            chunks.append(_cel_chunk(p - 1, x, y, layer))
        body_frames.append(_frame_bytes(chunks, int(durs[fi])))

    file_size = 128 + sum(len(b) for b in body_frames)
    head = _aseprite_header(w, h, n, file_size, len(palette_hex) + 1)
    return head + b"".join(body_frames)


def parse_aseprite(data: bytes) -> dict[str, Any]:
    """Strict parser: returns header, palette, layers, cels (decoded to a grid)."""
    if len(data) < 128:
        raise ValueError("too short for an aseprite header")
    (file_size, magic, frames, w, h, depth, flags, speed) = struct.unpack_from("<IHHHHHIH", data, 0)
    if magic != HEADER_MAGIC:
        raise ValueError(f"bad header magic 0x{magic:04X}")
    if file_size != len(data):
        raise ValueError(f"header file size {file_size} != actual {len(data)}")
    if depth != 8:
        raise ValueError(f"expected 8 bpp indexed, got {depth}")
    transparent_index = data[28]
    num_colors = struct.unpack_from("<H", data, 32)[0]

    out: dict[str, Any] = {
        "file_size": file_size, "frames": frames, "width": w, "height": h, "depth": depth,
        "flags": flags, "speed": speed, "transparent_index": transparent_index,
        "num_colors": num_colors, "palette": [], "layers": [], "cels": [],
    }
    out["durations"] = []
    pos = 128
    for _fi in range(frames):
        fsize, fmagic, old_chunks, duration = struct.unpack_from("<IHHH", data, pos)
        out["durations"].append(int(duration))
        if fmagic != FRAME_MAGIC:
            raise ValueError(f"bad frame magic 0x{fmagic:04X}")
        new_chunks = struct.unpack_from("<I", data, pos + 12)[0]
        n_chunks = new_chunks or old_chunks
        cpos = pos + 16
        fend = pos + fsize
        for _c in range(n_chunks):
            csize, ctype = struct.unpack_from("<IH", data, cpos)
            if csize < 6 or cpos + csize > fend:
                raise ValueError("bad chunk size")
            if ctype not in (CHUNK_PALETTE, CHUNK_LAYER, CHUNK_CEL):
                raise ValueError(f"unsupported chunk type 0x{ctype:04X}")
            body = data[cpos + 6:cpos + csize]
            if ctype == CHUNK_PALETTE:
                n, first, last = struct.unpack_from("<III", body, 0)
                p = 20
                pal = []
                for i in range(n):
                    fl, r, g, b, a = struct.unpack_from("<HBBBB", body, p)
                    p += 6
                    nm = ""
                    if fl & 0x01:  # HAS_NAME
                        nl = struct.unpack_from("<H", body, p)[0]
                        p += 2 + nl
                        nm = body[p - nl:p].decode("utf-8", "replace")
                    pal.append({"r": r, "g": g, "b": b, "a": a, "index": first + i, "name": nm})
                if p != len(body):
                    raise ValueError(f"palette chunk has {len(body) - p} trailing bytes")
                out["palette"] = pal
            elif ctype == CHUNK_LAYER:
                (lflags, ltype, child, dw, dh, blend, opacity) = struct.unpack_from("<HHHHHHB", body, 0)
                nl = struct.unpack_from("<H", body, 16)[0]
                name = body[18:18 + nl].decode("utf-8")
                out["layers"].append({"name": name, "flags": lflags, "type": ltype,
                                      "opacity": opacity, "blend": blend})
            elif ctype == CHUNK_CEL:
                (layer, x, y, opacity, ctype_cel) = struct.unpack_from("<HhhBH", body, 0)
                ww, hh = struct.unpack_from("<HH", body, 16)
                raw = body[20:]
                if ctype_cel == CEL_TYPE_COMPRESSED:
                    pix = np.frombuffer(zlib.decompress(raw), dtype=np.uint8).reshape(hh, ww)
                else:
                    pix = np.frombuffer(raw[: ww * hh], dtype=np.uint8).reshape(hh, ww)
                out["cels"].append({"layer": layer, "frame": int(_fi), "x": x, "y": y,
                                    "w": ww, "h": hh, "pixels": pix.copy()})
            cpos += csize
        if cpos != fend:
            raise ValueError(f"frame has {fend - cpos} trailing bytes after chunks")
        pos = fend
    if pos != len(data):
        raise ValueError(f"file has {len(data) - pos} trailing bytes")
    return out


def compose_from_aseprite(parsed: dict[str, Any], frame: int | None = None) -> np.ndarray:
    """Reconstruct the flat index grid from parsed layers (top-most non-zero wins).

    ``frame`` picks one animation frame (v3.0 multi-frame files); None keeps the
    historical behaviour of composing every cel.
    """
    w, h = parsed["width"], parsed["height"]
    grid = np.zeros((h, w), dtype=np.uint8)
    cels = parsed["cels"]
    if frame is not None:
        cels = [c for c in cels if int(c.get("frame", 0)) == int(frame)]
    for cel in sorted(cels, key=lambda c: c["layer"]):
        x, y = cel["x"], cel["y"]
        pix = cel["pixels"]
        sub = grid[y:y + pix.shape[0], x:x + pix.shape[1]]
        m = pix > 0
        sub[m] = pix[m]
    return grid
