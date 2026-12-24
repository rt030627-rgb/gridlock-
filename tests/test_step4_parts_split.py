"""v2.0 Step 4 tests: semi-automatic parts split + Aseprite export.

* Proposal engine (``gridlock/parts.py``): connected-component islands, optional
  bottleneck / colour-region split inside large bodies, speck collection,
  ``max_parts`` / ``min_part_px`` bounds, partition integrity invariant
  (union == original 1x grid pixel-for-pixel; transparent == part 0).
* Non-destructive edits: reassign (opaque only), merge, split/create, rename,
  undo / redo; the original 1x result is never modified.
* Pure-Python ``.aseprite`` writer + strict binary parser round-trip.
* Parts ZIP (per-part 1x Indexed PNG on the full canvas, palette.gpl,
  parts.json, UTF-8 flag for CJK names).
* Studio API + web_bridge routes; 4-language i18n parity; build_web smoke;
  CLI smoke script.
"""

from __future__ import annotations

import base64
import io
import json
import re
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "gridlock" / "server" / "static"
WEB = ROOT / "gridlock" / "web"
sys.path.insert(0, str(ROOT))

ORIGIN = {"origin": "http://127.0.0.1:8787"}

PAL = ["#C8321E", "#1E50C8", "#F2C14E", "#3A7D44", "#7A4B8C", "#E8E1D5"]


# --- synthetic inputs --------------------------------------------------------

def dragon_grid() -> tuple[np.ndarray, list[str]]:
    """A 96x128 dragon-ish sprite: body, head, 2 wings, tail, 2 legs, eye, embers.

    Limbs are joined to the body by 2-3 px necks so the bottleneck pass can
    separate them; wings use a different colour so the colour pass can too.
    """
    h, w = 96, 128
    idx = np.zeros((h, w), dtype=np.uint8)
    idx[34:62, 36:80] = 1                  # body
    idx[22:36, 70:92] = 1                  # neck/head block
    idx[30:34, 66:74] = 1                  # neck
    idx[26:30, 80:86] = 3                  # eye (colour family 3)
    idx[34:62, 12:36] = 2                  # left wing (colour family 2)
    idx[34:62, 80:110] = 2                 # right wing
    idx[50:58, 30:36] = 1                  # wing joint left
    idx[50:58, 80:86] = 1                  # wing joint right
    idx[62:70, 42:46] = 1                  # leg neck L
    idx[70:90, 38:52] = 1                  # leg L
    idx[62:70, 66:70] = 1                  # leg neck R
    idx[70:90, 62:78] = 1                  # leg R
    idx[58:64, 96:124] = 4                 # tail
    # 12 tiny embers (2-4 px) scattered around
    for k in range(12):
        y = 6 + k * 3
        x = 4 + (k * 17) % 120
        idx[y:y + 2, x:x + 2] = 3
    return idx, PAL



def dragon_672_grid():
    """672x378 single connected multi-limb dragon (~61k px, warm palette).

    Reproduces the owner's real-machine failure shape: one big island whose
    limbs join the torso through 12-16 px necks, so a 1-10 px erosion never
    separated anything.  Region ids: 1 torso, 2 head+neck, 3 left wing,
    4 right wing, 5..8 legs, 9 tail, 10 eye.
    """
    h, w = 378, 672
    reg = np.zeros((h, w), dtype=np.int16)
    yy, xx = np.mgrid[0:h, 0:w]

    def ell(cx, cy, rx, ry, val):
        reg[((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2 <= 1.0] = val

    def rect(x0, x1, y0, y1, val):
        reg[y0:y1, x0:x1] = val

    ell(300, 238, 92, 58, 1)
    rect(380, 424, 226, 240, 2)
    ell(470, 232, 52, 40, 2)
    rect(500, 556, 234, 260, 2)
    rect(250, 264, 150, 196, 3)
    ell(160, 132, 74, 56, 3)
    rect(200, 256, 150, 172, 3)
    rect(330, 344, 140, 186, 4)
    ell(432, 104, 60, 46, 4)
    rect(340, 396, 122, 148, 4)
    rect(238, 250, 270, 310, 5); rect(224, 262, 304, 348, 5)
    rect(294, 306, 270, 310, 6); rect(288, 324, 304, 348, 6)
    rect(342, 354, 270, 310, 7); rect(336, 372, 304, 348, 7)
    rect(374, 386, 268, 308, 8); rect(366, 398, 302, 332, 8)
    for i in range(84):
        t = i / 83.0
        cx = 216 - t * 150
        cy = 262 + 84 * np.sin(t * 1.25)
        rr = 22 - 14 * t
        reg[((xx - cx) ** 2 + (yy - cy) ** 2) <= rr * rr] = 9
    ell(478, 224, 9, 7, 10)

    opaque = reg > 0
    seam = np.zeros_like(opaque)
    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        sh = np.zeros_like(reg)
        ys0, ys1 = max(0, dy), min(h, h + dy); xs0, xs1 = max(0, dx), min(w, w + dx)
        yd0, yd1 = max(0, -dy), min(h, h - dy); xd0, xd1 = max(0, -dx), min(w, w - dx)
        sh[ys0:ys1, xs0:xs1] = reg[yd0:yd1, xd0:xd1]
        seam |= opaque & (sh != reg) & (sh > 0)
    seam2 = seam.copy()
    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        sh = np.zeros_like(seam)
        ys0, ys1 = max(0, dy), min(h, h + dy); xs0, xs1 = max(0, dx), min(w, w + dx)
        yd0, yd1 = max(0, -dy), min(h, h - dy); xd0, xd1 = max(0, -dx), min(w, w - dx)
        sh[ys0:ys1, xs0:xs1] = seam[yd0:yd1, xd0:xd1]
        seam2 |= sh & opaque

    pal = ["#C8641E", "#E8A84E", "#8C3A1E", "#6E3A1C", "#B4501E",
           "#1E120A", "#F2C14E", "#A04A16"]
    idx = np.zeros((h, w), dtype=np.uint8)
    col = {1: 1, 2: 2, 3: 3, 4: 4, 5: 1, 6: 1, 7: 1, 8: 1, 9: 5, 10: 7}
    for k, v in col.items():
        idx[reg == k] = v
    idx[seam2] = 6
    return idx, pal, reg


def temple_grid() -> tuple[np.ndarray, list[str]]:
    """A 120x120 sky-temple-ish scene: platform, pillars, roof, clouds, sun."""
    h, w = 120, 120
    idx = np.zeros((h, w), dtype=np.uint8)
    idx[96:116, 14:106] = 1                # platform
    idx[56:96, 24:32] = 2                  # pillar L
    idx[56:96, 88:96] = 2                  # pillar R
    idx[30:56, 14:106] = 3                 # roof slab
    idx[16:30, 40:80] = 3                  # roof top
    idx[4:18, 6:30] = 4                    # cloud L
    idx[6:16, 90:116] = 4                  # cloud R
    idx[4:14, 52:68] = 5                   # sun
    return idx, PAL[:5]


# --- 1) proposal engine -------------------------------------------------------

def test_proposal_partition_integrity_and_bounds():
    from gridlock import parts as P

    for idx, pal in (dragon_grid(), temple_grid()):
        res = P.propose_parts(idx, pal)
        pm = res["part_map"]
        P.check_partition(idx, pm)
        assert pm.dtype == np.int32 and pm.shape == idx.shape
        # union of layers == original pixel-for-pixel
        layers = P.compose_parts(idx, pm)
        acc = np.zeros_like(idx)
        for layer in layers:
            assert not ((acc > 0) & (layer > 0)).any()   # disjoint
            acc = np.where(layer > 0, layer, acc)
        assert np.array_equal(acc, idx)
        # transparent stays 0; every opaque pixel has a part
        assert (pm[idx == 0] == 0).all()
        assert (pm[idx > 0] > 0).all()
        k = int(pm.max())
        assert 1 <= k <= 24
        assert len(res["parts"]) == k
        for p in res["parts"]:
            assert p["pixel_count"] >= 16 or p["source"] == "specks"
            assert set(p) >= {"id", "name", "pixel_count", "bbox", "dominant_color", "source"}
            assert p["source"] in ("island", "bottleneck", "region", "specks", "watershed")


def test_proposal_splits_dragon_into_several_parts_not_shards():
    from gridlock import parts as P

    idx, pal = dragon_grid()
    res = P.propose_parts(idx, pal, max_parts=24, min_part_px=16)
    k = len(res["parts"])
    assert 3 <= k <= 24, k
    # no 1-2 px shards: everything under min_part_px lives in ONE specks part
    small = [p for p in res["parts"] if p["pixel_count"] < 16]
    assert len(small) <= 1
    if small:
        assert small[0]["source"] == "specks"
    # the tiny embers were collected, not turned into 12 parts
    assert sum(1 for p in res["parts"] if p["source"] == "specks") <= 1
    # largest part is not the whole sprite (the body was really split)
    assert max(p["pixel_count"] for p in res["parts"]) < int((idx > 0).sum()) * 0.75


def test_proposal_respects_max_parts_and_min_part_px():
    from gridlock import parts as P

    idx, pal = temple_grid()
    res = P.propose_parts(idx, pal, max_parts=3, min_part_px=64)
    assert len(res["parts"]) <= 3
    P.check_partition(idx, res["part_map"])
    res2 = P.propose_parts(idx, pal, max_parts=64, min_part_px=2000, split_large=False)
    assert len(res2["parts"]) <= 64
    P.check_partition(idx, res2["part_map"])


def test_proposal_empty_and_single_island():
    from gridlock import parts as P

    empty = np.zeros((8, 8), dtype=np.uint8)
    r = P.propose_parts(empty, PAL)
    assert r["parts"] == [] and r["part_map"].max() == 0
    one = np.zeros((8, 8), dtype=np.uint8)
    one[2:5, 2:5] = 1
    r2 = P.propose_parts(one, PAL)
    assert len(r2["parts"]) == 1 and r2["parts"][0]["pixel_count"] == 9
    P.check_partition(one, r2["part_map"])


def test_check_partition_rejects_violations():
    from gridlock import parts as P

    idx = np.zeros((4, 4), dtype=np.uint8)
    idx[0, 0] = 1
    pm = np.zeros((4, 4), dtype=np.int32)
    with pytest.raises(ValueError):
        P.check_partition(idx, pm)            # opaque pixel left at 0
    pm[0, 0] = 2
    with pytest.raises(ValueError):
        P.check_partition(idx, pm)            # non-contiguous ids
    pm[0, 0] = 1
    pm[1, 1] = 1
    with pytest.raises(ValueError):
        P.check_partition(idx, pm)            # transparent pixel got a part


# --- 2) non-destructive edits -------------------------------------------------

def test_reassign_merge_split_rename_and_undo_redo():
    from gridlock import parts as P

    idx, pal = dragon_grid()
    res = P.propose_parts(idx, pal)
    pm = res["part_map"]
    k = int(pm.max())
    assert k >= 2

    # reassign moves ONLY opaque pixels; transparent stays 0
    ys, xs = np.nonzero(pm == 2)
    coords = [[int(xs[0]), int(ys[0])], [0, 0]]     # (0,0) is transparent in this sprite
    assert idx[0, 0] == 0
    pm2 = P.reassign_pixels(pm, idx, coords, 1)
    assert pm2[ys[0], xs[0]] == 1
    assert pm2[0, 0] == 0
    P.check_partition(idx, pm2)

    # merge: lowest id survives, ids renumbered contiguously
    pm3 = P.merge_parts(pm, [2, 3])
    P.check_partition(idx, pm3)
    assert int(pm3.max()) == k - 1

    # split: carve pixels of part 1 into a new part
    ys1, xs1 = np.nonzero(pm == 1)
    carve = [[int(xs1[i]), int(ys1[i])] for i in range(0, min(len(xs1), 20))]
    pm4 = P.split_part(pm, 1, carve, idx)
    P.check_partition(idx, pm4)
    assert int(pm4.max()) == k + 1

    # create_part: brand new part id
    pm5 = P.create_part(pm, idx, carve)
    assert int(pm5.max()) == k + 1
    P.check_partition(idx, pm5)

    # rename
    names = [p["name"] for p in res["parts"]]
    nm = P.rename_part(names, 1, "Head")
    assert nm[0] == "Head" and names[0] != "Head"

    # the original grid was never mutated by any edit
    assert (idx == 0).sum() == int((pm == 0).sum())


# --- 3) .aseprite writer + strict parser round-trip --------------------------

def test_aseprite_binary_roundtrip():
    from gridlock import parts as P
    from gridlock.aseprite_io import (build_aseprite, parse_aseprite,
                                      compose_from_aseprite, HEADER_MAGIC, FRAME_MAGIC)

    idx, pal = dragon_grid()
    res = P.propose_parts(idx, pal)
    pm = res["part_map"]
    names = [p["name"] for p in res["parts"]]
    data = build_aseprite(idx, pal, pm, names)

    assert data[:4] == struct.pack("<I", len(data))
    assert struct.unpack_from("<H", data, 4)[0] == HEADER_MAGIC
    assert struct.unpack_from("<H", data, 6)[0] == 1            # 1 frame
    assert struct.unpack_from("<HH", data, 8) == (idx.shape[1], idx.shape[0])
    assert data[12] == 8                                        # 8bpp indexed
    assert data[28] == 0                                        # transparent index 0
    assert struct.unpack_from("<H", data, 32)[0] == len(pal) + 1
    assert struct.unpack_from("<H", data, 128 + 4)[0] == FRAME_MAGIC

    parsed = parse_aseprite(data)
    assert parsed["depth"] == 8 and parsed["frames"] == 1
    assert [l["name"] for l in parsed["layers"]] == names
    assert len(parsed["palette"]) == len(pal) + 1
    assert parsed["palette"][0]["a"] == 0                       # index 0 transparent
    assert parsed["palette"][1]["r"] == 0xC8
    assert len(parsed["cels"]) == len(names)
    for cel, p in zip(parsed["cels"], res["parts"]):
        bx, by, bw, bh = p["bbox"]
        assert (cel["x"], cel["y"]) == (bx, by)
        assert (cel["w"], cel["h"]) == (bw, bh)
    assert np.array_equal(compose_from_aseprite(parsed), idx)


def test_aseprite_utf8_layer_names_and_empty_layer():
    from gridlock import parts as P
    from gridlock.aseprite_io import build_aseprite, parse_aseprite

    idx = np.zeros((10, 10), dtype=np.uint8)
    idx[1:4, 1:4] = 1
    pm = np.zeros((10, 10), dtype=np.int32)
    pm[1:4, 1:4] = 1
    pm[6:9, 6:9] = 2        # id 2 has no opaque pixels in idx -> empty layer
    data = build_aseprite(idx, PAL, pm, ["머리", "날개"])
    parsed = parse_aseprite(data)
    assert [l["name"] for l in parsed["layers"]] == ["머리", "날개"]
    assert len(parsed["cels"]) == 2
    assert parsed["cels"][1]["w"] == 1 and parsed["cels"][1]["h"] == 1



def _aseprite_like_scan(data: bytes) -> dict:
    """Independent auditor: walk the file the way aseprite_decoder.cpp does.

    Header is 128 bytes; each frame header is 16 bytes; chunks are read as
    ``DWORD size, WORD type, data[size-6]`` and the reader jumps to
    ``chunk_start + size``.  A palette entry name is read ONLY when the entry
    flags have bit 0 (HAS_NAME).  Returns every chunk type seen plus a
    warning list, so a mis-sized chunk shows up as an unknown type.
    """
    import zlib

    (file_size, magic, frames, w, h, depth, flags, _speed, _n1, _n2,
     tindex) = struct.unpack_from("<IHHHHHIHIIB", data, 0)
    assert file_size == len(data) and magic == 0xA5E0 and depth == 8
    assert data[29:32] == b"\x00\x00\x00"
    ncolors = struct.unpack_from("<H", data, 32)[0]
    assert struct.unpack_from("<BB", data, 34) == (1, 1)
    assert struct.unpack_from("<hhHH", data, 36) == (0, 0, 16, 16)
    assert data[44:128] == b"\x00" * 84

    pos = 128
    types: list[int] = []
    warnings: list[str] = []
    layers: list[tuple[str, int]] = []
    cels: list[tuple[int, int, int, int, int]] = []
    pal_entries = 0
    for _f in range(frames):
        fsize, fmagic, old_chunks, _dur = struct.unpack_from("<IHHH", data, pos)
        assert fmagic == 0xF1FA
        nchunks = struct.unpack_from("<I", data, pos + 12)[0] or old_chunks
        assert struct.unpack_from("<H", data, pos + 6)[0] == nchunks  # old field mirrors count
        cpos = pos + 16
        for _c in range(nchunks):
            csize, ctype = struct.unpack_from("<IH", data, cpos)
            assert csize >= 6
            body = data[cpos + 6:cpos + csize]
            types.append(ctype)
            if ctype == 0x2019:
                n, first, last = struct.unpack_from("<III", body, 0)
                assert (first, last) == (0, n - 1)
                assert body[12:20] == b"\x00" * 8
                q = 20
                for _i in range(n):
                    efl, r, g, b, a = struct.unpack_from("<HBBBB", body, q)
                    q += 6
                    if efl & 0x01:  # HAS_NAME
                        nl = struct.unpack_from("<H", body, q)[0]
                        q += 2 + nl
                    else:
                        assert efl == 0
                    pal_entries += 1
                assert q == len(body), (q, len(body))
            elif ctype == 0x2004:
                lflags, ltype, child, _dw, _dh, blend, opacity = struct.unpack_from(
                    "<HHHHHHB", body, 0)
                assert body[13:16] == b"\x00\x00\x00"
                nl = struct.unpack_from("<H", body, 16)[0]
                name = body[18:18 + nl].decode("utf-8")
                assert 18 + nl == len(body)
                layers.append((name, lflags))
            elif ctype == 0x2005:
                li, x, y, op, ct = struct.unpack_from("<HhhBH", body, 0)
                assert ct == 2 and op == 255
                assert struct.unpack_from("<h", body, 9)[0] == 0      # z-index
                assert body[11:16] == b"\x00" * 5
                cw, ch = struct.unpack_from("<HH", body, 16)
                raw = zlib.decompress(body[20:])
                assert len(raw) == cw * ch
                cels.append((li, x, y, cw, ch))
            else:
                warnings.append(f"Unsupported chunk type {ctype}")
            cpos += csize
        assert cpos == pos + fsize, (cpos, pos + fsize)
        pos += fsize
    assert pos == len(data)
    return {"types": types, "warnings": warnings, "layers": layers, "cels": cels,
            "pal_entries": pal_entries, "ncolors": ncolors}


def test_aseprite_spec_audit_byte_offsets():
    """Byte-offset audit against ase-file-specs.md / aseprite_decoder.cpp."""
    from gridlock.aseprite_io import build_aseprite

    idx = np.zeros((12, 14), dtype=np.uint8)
    idx[1:5, 2:6] = 1
    idx[6:11, 5:12] = 2
    pm = np.zeros((12, 14), dtype=np.int32)
    pm[1:5, 2:6] = 1
    pm[6:11, 5:12] = 2
    pal = ["#C86432", "#3282C8", "#50B478"]
    data = build_aseprite(idx, pal, pm, ["머리", "wing"])

    scan = _aseprite_like_scan(data)
    assert scan["warnings"] == []                                  # zero warnings
    assert set(scan["types"]) == {0x2019, 0x2004, 0x2005}          # never type 0
    assert scan["types"].count(0x2019) == 1
    assert scan["types"].count(0x2004) == 2 and scan["types"].count(0x2005) == 2
    assert [n for n, _ in scan["layers"]] == ["머리", "wing"]
    assert scan["pal_entries"] == len(pal) + 1
    assert scan["ncolors"] == len(pal) + 1
    assert scan["cels"] == [(0, 2, 1, 4, 4), (1, 5, 6, 7, 5)]

    # palette entries carry no un-flagged name strings: 20B header + 6B/entry
    first_chunk = 128 + 16
    csize, ctype = struct.unpack_from("<IH", data, first_chunk)
    assert ctype == 0x2019 and csize == 6 + 20 + 6 * (len(pal) + 1)


def test_aseprite_roundtrip_matches_aseprite_decoder_rules():
    """The parser must reject a palette entry whose name is written without
    the HAS_NAME flag (the exact bug that produced 'Unsupported chunk type 0')."""
    from gridlock import aseprite_io as A

    idx = np.zeros((6, 6), dtype=np.uint8)
    idx[1:3, 1:3] = 1
    pm = np.zeros((6, 6), dtype=np.int32)
    pm[1:3, 1:3] = 1
    good = A.build_aseprite(idx, ["#FF0000"], pm, ["a"])
    A.parse_aseprite(good)

    # splice an un-flagged name STRING after entry 0 in the palette chunk
    pos = 128 + 16
    csize, ctype = struct.unpack_from("<IH", good, pos)
    assert ctype == 0x2019
    body = good[pos + 6:pos + csize]
    bad_body = body[:20 + 6] + struct.pack("<H", 11) + b"transparent" + body[20 + 6:]
    bad_chunk = struct.pack("<IH", 6 + len(bad_body), 0x2019) + bad_body
    rest = good[pos + csize:]
    bad = bytearray(good[:pos] + bad_chunk + rest)
    # keep frame/file sizes consistent so only the palette layout is wrong
    frame_size = len(bad) - 128
    struct.pack_into("<I", bad, 128, frame_size)
    struct.pack_into("<I", bad, 0, len(bad))
    with pytest.raises(ValueError):
        A.parse_aseprite(bytes(bad))

    # and a decoder that follows aseprite_decoder.cpp's rules (read a name only
    # when HAS_NAME is set) lands mid-chunk and reports an unknown chunk type
    pos = 128
    fsize, _fm, _old, _dur = struct.unpack_from("<IHHH", bytes(bad), pos)
    nchunks = struct.unpack_from("<I", bytes(bad), pos + 12)[0]
    cpos = pos + 16
    warnings = []
    for _c in range(nchunks):
        csize, ctype = struct.unpack_from("<IH", bytes(bad), cpos)
        body = bytes(bad)[cpos + 6:cpos + csize]
        if ctype == 0x2019:
            n = struct.unpack_from("<I", body, 0)[0]
            q = 20
            for _i in range(n):
                efl = struct.unpack_from("<H", body, q)[0]
                q += 6
                if efl & 1:
                    q += 2 + struct.unpack_from("<H", body, q)[0]
            if q != len(body):  # decoder would stop here and mis-seek
                warnings.append("palette size mismatch")
        elif ctype not in (0x2004, 0x2005):
            warnings.append(f"Unsupported chunk type {ctype}")
        cpos += csize
    assert warnings


# --- 4) Parts ZIP -------------------------------------------------------------

def _studio_client(tmp_path, pid="parts"):
    from fastapi.testclient import TestClient
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    sec = Security(port=8787)
    app = create_app(tmp_path / "projects", sec, STATIC)
    c = TestClient(app, base_url="http://127.0.0.1:8787")
    c.post("/api/session/exchange", json={"token": sec.boot_token}, headers=ORIGIN)
    c.post("/api/projects", json={"id": pid}, headers=ORIGIN)
    return c


def _indexed_png_bytes(idx: np.ndarray, pal_hex: list[str]) -> bytes:
    from gridlock.png_io import encode_indexed_png

    rgb = [tuple(int(h[i:i + 2], 16) for i in (1, 3, 5)) for h in pal_hex]
    return encode_indexed_png(idx.shape[1], idx.shape[0], rgb, idx.tobytes())


def _setup_frame(c, pid="parts"):
    """Upload the dragon sprite (Snap → 1x indexed result)."""
    from PIL import Image

    idx, pal = dragon_grid()
    rgba = np.zeros((idx.shape[0] * 4, idx.shape[1] * 4, 4), dtype=np.uint8)
    for i, h in enumerate(pal, start=1):
        m = idx == i
        if not m.any():
            continue
        rgb = tuple(int(h[k:k + 2], 16) for k in (1, 3, 5))
        big = np.repeat(np.repeat(m, 4, axis=0), 4, axis=1)
        rgba[big, :3] = rgb
        rgba[big, 3] = 255
    buf = io.BytesIO()
    Image.fromarray(rgba).save(buf, format="PNG")
    r = c.post(f"/api/projects/{pid}/image?mode=pixelize&target_size=128",
               content=buf.getvalue(),
               headers={**ORIGIN, "content-type": "image/png"})
    assert r.status_code == 200, r.text
    j = r.json()
    return j["revision"], j


def test_studio_parts_api_flow(tmp_path):
    c = _studio_client(tmp_path)
    rev, _ = _setup_frame(c)
    pid = "parts"

    r = c.get(f"/api/projects/{pid}/frames/0/parts")
    assert r.status_code == 200 and r.json()["exists"] is False

    r = c.post(f"/api/projects/{pid}/frames/0/parts/propose", json={"min_part_px": 4, "max_parts": 24},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200, r.text
    j = r.json()
    rev = j["revision"]
    assert j["exists"] is True and j["count"] >= 2
    pm = np.frombuffer(base64.b64decode(j["part_map_b64"]), dtype=np.uint8).reshape(
        j["size"][1], j["size"][0])
    assert pm.max() == j["count"]

    # rename
    r = c.post(f"/api/projects/{pid}/frames/0/parts/edit",
               json={"op": "rename", "part_id": 1, "name": "머리"},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200 and r.json()["names"][0] == "머리"
    rev = r.json()["revision"]

    # reassign: move 5 opaque pixels of part 2 into part 1
    ys, xs = np.nonzero(pm == 2)
    coords = [[int(xs[i]), int(ys[i])] for i in range(5)]
    r = c.post(f"/api/projects/{pid}/frames/0/parts/edit",
               json={"op": "reassign", "target_part_id": 1, "coords": coords},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200, r.text
    rev = r.json()["revision"]
    assert r.json()["parts"][0]["pixel_count"] > j["parts"][0]["pixel_count"]

    # merge two parts
    r = c.post(f"/api/projects/{pid}/frames/0/parts/edit",
               json={"op": "merge", "part_ids": [1, 2]},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200 and r.json()["count"] == j["count"] - 1
    rev = r.json()["revision"]
    merged_count = r.json()["count"]

    # undo → back to previous count; redo → merged again
    r = c.post(f"/api/projects/{pid}/frames/0/parts/edit", json={"op": "undo"},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200 and r.json()["count"] == merged_count + 1
    rev = r.json()["revision"]
    r = c.post(f"/api/projects/{pid}/frames/0/parts/edit", json={"op": "redo"},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200 and r.json()["count"] == merged_count
    rev = r.json()["revision"]

    # reset → fresh proposal
    r = c.post(f"/api/projects/{pid}/frames/0/parts/edit", json={"op": "reset"},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200 and r.json()["count"] == j["count"]
    rev = r.json()["revision"]

    # export .aseprite
    r = c.post(f"/api/projects/{pid}/frames/0/parts/export?format=aseprite",
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200, r.text
    assert r.content[:2] == b"\xe0\xa5" or struct.unpack_from("<H", r.content, 4)[0] == 0xA5E0
    from gridlock.aseprite_io import parse_aseprite, compose_from_aseprite
    parsed = parse_aseprite(r.content)
    assert len(parsed["layers"]) == j["count"]
    assert "filename*=UTF-8''" in r.headers.get("content-disposition", "")

    # export Parts ZIP
    r = c.post(f"/api/projects/{pid}/frames/0/parts/export?format=zip",
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200, r.text
    zf = zipfile.ZipFile(io.BytesIO(r.content))
    names = zf.namelist()
    assert "parts.json" in names and "palette.gpl" in names
    layer_names = [n for n in names if n.startswith("layers/")]
    assert len(layer_names) == j["count"]
    meta = json.loads(zf.read("parts.json"))
    assert meta["canvas"] == {"w": j["size"][0], "h": j["size"][1]}
    assert len(meta["parts"]) == j["count"]

    # every layer PNG is a full-canvas 1x Indexed PNG; union == frame 1x grid
    from PIL import Image
    acc = None
    for ln in sorted(layer_names):
        im = Image.open(io.BytesIO(zf.read(ln)))
        assert im.mode == "P" and im.size == (j["size"][0], j["size"][1])
        arr = np.array(im)
        acc = arr if acc is None else np.where(arr > 0, arr, acc)
    frame = c.get(f"/api/projects/{pid}/sheet/frames/0").json()
    orig = np.frombuffer(base64.b64decode(frame["idx_b64"]), dtype=np.uint8).reshape(
        frame["size"][1], frame["size"][0])
    assert np.array_equal(acc, orig)

    # bad format / unknown op / nothing-to-undo
    assert c.post(f"/api/projects/{pid}/frames/0/parts/export?format=bogus",
                  headers={**ORIGIN, "if-match": f'"{rev}"'}).status_code == 400
    assert c.post(f"/api/projects/{pid}/frames/0/parts/edit", json={"op": "nope"},
                  headers={**ORIGIN, "if-match": f'"{rev}"'}).status_code == 400


def test_studio_parts_cjk_names_zip_utf8_flag(tmp_path):
    c = _studio_client(tmp_path, "cjk")
    rev, _ = _setup_frame(c, "cjk")
    pid = "cjk"
    r = c.post(f"/api/projects/{pid}/frames/0/parts/propose", json={"min_part_px": 4},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    rev = r.json()["revision"]
    r = c.post(f"/api/projects/{pid}/frames/0/parts/edit",
               json={"op": "rename", "part_id": 1, "name": "날개"},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    rev = r.json()["revision"]
    r = c.post(f"/api/projects/{pid}/frames/0/parts/export?format=zip",
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 200
    zf = zipfile.ZipFile(io.BytesIO(r.content))
    cjk = [n for n in zf.namelist() if "날개" in n]
    assert cjk, zf.namelist()
    info = zf.getinfo(cjk[0])
    assert info.flag_bits & 0x800


def test_studio_parts_no_proposal_errors(tmp_path):
    c = _studio_client(tmp_path, "nop")
    rev, _ = _setup_frame(c, "nop")
    r = c.post("/api/projects/nop/frames/0/parts/export?format=aseprite",
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 400 and r.json()["error_code"] == "E_NO_PART_PROPOSAL"
    r = c.post("/api/projects/nop/frames/0/parts/edit", json={"op": "undo"},
               headers={**ORIGIN, "if-match": f'"{rev}"'})
    assert r.status_code == 400


# --- 5) web_bridge ------------------------------------------------------------

def test_web_bridge_parts_routes(tmp_path):
    from gridlock.web_bridge import WebBridge

    b = WebBridge(str(tmp_path / "projects"))
    b.handle("POST", "/api/projects", body=json.dumps({"id": "wb"}).encode())
    idx, pal = dragon_grid()
    # build an RGBA upload (bridge upload path is identical to HTTP)
    from PIL import Image

    rgba = np.zeros((idx.shape[0] * 4, idx.shape[1] * 4, 4), dtype=np.uint8)
    for i, h in enumerate(pal, start=1):
        m = idx == i
        if m.any():
            big = np.repeat(np.repeat(m, 4, axis=0), 4, axis=1)
            rgba[big, :3] = tuple(int(h[k:k + 2], 16) for k in (1, 3, 5))
            rgba[big, 3] = 255
    buf = io.BytesIO()
    Image.fromarray(rgba).save(buf, format="PNG")
    r = b.handle("POST", "/api/projects/wb/image?mode=pixelize&target_size=128",
                 headers={"content-type": "image/png"}, body=buf.getvalue())
    rev = json.loads(r["json"])["revision"]

    g = b.handle("GET", "/api/projects/wb/frames/0/parts")
    assert g["status"] == 200 and json.loads(g["json"])["exists"] is False

    p = b.handle("POST", "/api/projects/wb/frames/0/parts/propose",
                 headers={"if-match": f'"{rev}"', "content-type": "application/json"},
                 body=json.dumps({"min_part_px": 4}).encode())
    assert p["status"] == 200, p["json"]
    j = json.loads(p["json"]); rev = j["revision"]
    assert j["count"] >= 2

    e = b.handle("POST", "/api/projects/wb/frames/0/parts/edit",
                 headers={"if-match": f'"{rev}"', "content-type": "application/json"},
                 body=json.dumps({"op": "rename", "part_id": 1, "name": "머리"}).encode())
    assert e["status"] == 200
    rev = json.loads(e["json"])["revision"]

    a = b.handle("POST", "/api/projects/wb/frames/0/parts/export?format=aseprite",
                 headers={"if-match": f'"{rev}"'})
    assert a["status"] == 200 and a["body"][:2] != b""
    from gridlock.aseprite_io import parse_aseprite
    assert parse_aseprite(a["body"])["layers"][0]["name"] == "머리"

    z = b.handle("POST", "/api/projects/wb/frames/0/parts/export?format=zip",
                 headers={"if-match": f'"{rev}"'})
    assert z["status"] == 200
    zf = zipfile.ZipFile(io.BytesIO(z["body"]))
    assert "parts.json" in zf.namelist()

    bad = b.handle("POST", "/api/projects/wb/frames/0/parts/export?format=xyz",
                   headers={"if-match": f'"{rev}"'})
    assert bad["status"] == 400


# --- 6) i18n parity + static UI hooks ----------------------------------------

def _load_dicts():
    src = (STATIC / "js" / "i18n.js").read_text(encoding="utf-8")
    m = re.search(r"var DICTS = (\{.*?\n\});", src, re.S)
    return json.loads(m.group(1))


def test_i18n_parts_keys_parity_all_languages():
    d = _load_dicts()
    assert set(d.keys()) == {"en", "ko", "ja", "zh"}
    keys = set(d["en"].keys())
    for lang, table in d.items():
        assert set(table.keys()) == keys, lang
    ph = re.compile(r"\{(\w+)\}")
    new = [k for k in keys if k.startswith("parts.") or k.startswith("toast.parts") or "PARTS" in k]
    assert len(new) >= 30
    for lang, table in d.items():
        for k in new:
            assert isinstance(table[k], str) and table[k].strip(), (lang, k)
            assert set(ph.findall(table[k])) == set(ph.findall(d["en"][k])), (lang, k)


def test_static_ui_has_parts_panel():
    for html_path in (STATIC / "index.html", WEB / "index.html"):
        html = html_path.read_text(encoding="utf-8")
        for needle in ('id="parts-propose"', 'id="parts-list"', 'id="parts-merge"',
                       'id="parts-brush"', 'id="parts-export-aseprite"', 'id="parts-export-zip"',
                       'data-i18n="parts.title"', 'id="parts-undo"', 'id="parts-redo"',
                       'id="parts-select-all"', 'data-i18n="parts.selectAll"',
                       'id="parts-target-parts"', 'data-i18n="parts.targetParts"'):
            assert needle in html, (html_path, needle)
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    for needle in ("partsPropose", "partsExport", "partsBrushDown", "partsEdit",
                   "partsPartMap", "partsOverlay", "partsSelectAll",
                   "parts.selectNone", "parts-target-parts"):
        assert needle in js, needle
    # v0.6.5: only the selected part(s) are tinted (0.34) with a crisp border;
    # unselected parts are left transparent so the original colours show
    body = js.split("function buildPartsOverlay")[1][:2600]
    assert "partsFocusSet" in js and "partsHover" in js
    assert "0.34" in body and "0.20" not in body
    assert "0.55" not in body
    for needle in ('partsUrl("/propose")', 'partsUrl("/edit")', '"/export?format="'):
        assert needle in js, needle
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    assert ".parts-list" in css


# --- 7) build_web smoke + CLI smoke ------------------------------------------

def test_build_web_smoke_with_parts_ui(tmp_path):
    out = tmp_path / "dist-web"
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_web.py"),
                        "--out", str(out)], capture_output=True, text=True, cwd=str(ROOT))
    assert p.returncode == 0, p.stderr
    info = json.loads(p.stdout)
    assert info["files"] > 10 and info["zip_bytes"] > 1000
    html = (out / "index.html").read_text(encoding="utf-8")
    assert 'id="parts-propose"' in html
    with zipfile.ZipFile(out / "gridlock.zip") as z:
        names = z.namelist()
    assert "gridlock/parts.py" in names
    assert "gridlock/aseprite_io.py" in names
    assert "gridlock/server/parts_state.py" in names
    import shutil
    if shutil.which("node"):
        for js in list((out / "js").glob("*.js")) + [out / "gridlock_worker.js"]:
            r = subprocess.run(["node", "--check", str(js)], capture_output=True, text=True)
            assert r.returncode == 0, (js.name, r.stderr[:300])


def test_cli_smoke_parts_split(tmp_path):
    idx, pal = dragon_grid()
    src = tmp_path / "dragon.png"
    src.write_bytes(_indexed_png_bytes(idx, pal))
    out = tmp_path / "out"
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "smoke_parts_split.py"),
                        str(src), "--out", str(out), "--json"],
                       capture_output=True, text=True, cwd=str(ROOT))
    assert p.returncode == 0, p.stderr
    js = json.loads(p.stdout)
    assert js["part_count"] >= 2
    assert js["aseprite_roundtrip"] is True
    assert (out / "parts.aseprite").exists() and (out / "parts.zip").exists()
    assert js["opaque_px"] == int((idx > 0).sum())


# --- 8) headless Chromium E2E (skipped when chromium/playwright missing) -----

CHROME = Path.home() / ".cache/ms-playwright/chromium-1259/chrome-linux64/chrome"


@pytest.mark.skipif(not CHROME.exists(), reason="no chromium")
def test_e2e_parts_panel_checkbox_merge_rename_brush(tmp_path):
    """The Studio panel end to end: propose → checkbox+merge → rename → brush → undo."""
    pw = pytest.importorskip("playwright.sync_api")
    import shutil
    import socket
    import threading
    import time

    import uvicorn
    from PIL import Image
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    idx, pal = dragon_grid()
    rgba = np.zeros((idx.shape[0] * 4, idx.shape[1] * 4, 4), dtype=np.uint8)
    for i, h in enumerate(pal, start=1):
        m = idx == i
        if not m.any():
            continue
        big = np.repeat(np.repeat(m, 4, axis=0), 4, axis=1)
        rgba[big, :3] = tuple(int(h[k:k + 2], 16) for k in (1, 3, 5))
        rgba[big, 3] = 255
    src = tmp_path / "dragon.png"
    Image.fromarray(rgba).save(src)

    sec = Security(port=0)
    app = create_app(tmp_path / "projects", sec, STATIC)
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    sec.port = port
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                                        log_level="warning", log_config=None))
    threading.Thread(target=srv.run, daemon=True).start()
    for _ in range(200):
        if srv.started:
            break
        time.sleep(0.05)
    try:
        with pw.sync_playwright() as p:
            br = p.chromium.launch(executable_path=str(CHROME),
                                   args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--no-sandbox"])
            pg = br.new_context(locale="ko-KR", viewport={"width": 1500, "height": 950}).new_page()
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{port}/#token={sec.boot_token}")
            pg.wait_for_selector("#btn-open")
            pg.evaluate("""() => { document.querySelectorAll('#right-panel .acc').forEach(s => { if (!s.classList.contains('open')) { const h = s.querySelector('.acc-head'); if (h) h.click(); } }); }""")
            time.sleep(0.1)
            pg.set_input_files("#file-input", [str(src)])
            pg.wait_for_function("window.__gl && window.__gl.result", timeout=120000)
            time.sleep(0.6)
            pg.click("#parts-propose")
            pg.wait_for_function("window.__gl.parts && window.__gl.parts.exists", timeout=60000)
            time.sleep(0.4)
            k0 = pg.evaluate("window.__gl.parts.count")
            assert k0 >= 2
            assert pg.evaluate("document.querySelectorAll('#parts-list .parts-row').length") == k0

            # Select all / Deselect all toggles the whole selection
            assert not pg.is_disabled("#parts-select-all")
            pg.click("#parts-select-all")
            assert pg.evaluate("window.__gl.partsSelected.size") == k0
            assert pg.evaluate("document.querySelectorAll('#parts-list input[type=checkbox]:checked').length") == k0
            assert pg.inner_text("#parts-select-all").strip() == "전체 해제"
            pg.click("#parts-select-all")
            assert pg.evaluate("window.__gl.partsSelected.size") == 0
            assert pg.is_disabled("#parts-merge")
            assert pg.inner_text("#parts-select-all").strip() == "전체 선택"

            # checkbox selection enables Merge; merge reduces the count
            pg.click("#parts-list .parts-row:nth-child(1) input[type=checkbox]")
            pg.click("#parts-list .parts-row:nth-child(2) input[type=checkbox]")
            assert pg.evaluate("window.__gl.partsSelected.size") == 2
            assert not pg.is_disabled("#parts-merge")
            pg.click("#parts-merge")
            pg.wait_for_function(f"window.__gl.parts.count === {k0 - 1}", timeout=20000)
            pg.click("#parts-undo")
            pg.wait_for_function(f"window.__gl.parts.count === {k0}", timeout=20000)

            # rename via double-click
            pg.dblclick("#parts-list .parts-row:nth-child(1) .parts-name")
            time.sleep(0.15)
            pg.keyboard.press("Control+A")
            pg.keyboard.type("머리")
            pg.keyboard.press("Enter")
            pg.wait_for_function("window.__gl.parts.names[0] === '머리'", timeout=20000)

            # boundary brush reassigns opaque pixels; undo restores them
            before = pg.evaluate("Array.from(window.__gl.partsPartMap).join('')")
            pg.click("#parts-brush")
            pos = pg.evaluate("""() => {
              const s = window.__gl; const pm = s.partsPartMap; const g = s.result.grid;
              let best = null;
              for (let r = 0; r < s.rows; r++) for (let c = 0; c < s.cols; c++) {
                if (pm[r * s.cols + c] === 2 && best === null) best = [r, c];
              }
              if (!best) return null;
              const vp = document.getElementById('viewport').getBoundingClientRect();
              return {x: vp.left + s.panX + (g.phase_x + (best[1] + 0.5) * g.pitch_x) * s.zoom,
                      y: vp.top + s.panY + (g.phase_y + (best[0] + 0.5) * g.pitch_y) * s.zoom};
            }""")
            assert pos is not None
            pg.mouse.move(pos["x"], pos["y"]); pg.mouse.down(); pg.mouse.up()
            # can_undo may already be true from the earlier undo, so wait on the map itself
            pg.wait_for_function(
                "b => Array.from(window.__gl.partsPartMap).join('') !== b", arg=before, timeout=20000)
            after = pg.evaluate("Array.from(window.__gl.partsPartMap).join('')")
            assert after != before
            pg.click("#parts-undo")
            pg.wait_for_function(
                "b => Array.from(window.__gl.partsPartMap).join('') === b", arg=before, timeout=20000)
            assert pg.evaluate("Array.from(window.__gl.partsPartMap).join('')") == before
            assert errs == [], errs[:3]
            br.close()
    finally:
        srv.should_exit = True
        shutil.rmtree(tmp_path / "projects", ignore_errors=True)


# --- 9) 672x378 multi-limb dragon (real-machine failure shape) -----------------

def test_dragon_672_is_one_island_and_splits_into_many_parts():
    from gridlock import parts as P
    from gridlock.topology import label_components

    idx, pal, reg = dragon_672_grid()
    isl, n = label_components(idx > 0, conn8=True)
    assert n == 1, "fixture must be one connected island like the owner's dragon"
    assert int((idx > 0).sum()) > 55000

    import time
    t0 = time.perf_counter()
    res = P.propose_parts(idx, pal)
    ms = (time.perf_counter() - t0) * 1000
    pm = res["part_map"]
    P.check_partition(idx, pm)
    parts = res["parts"]
    k = len(parts)
    opaque = int((idx > 0).sum())
    sizes = sorted((p["pixel_count"] for p in parts), reverse=True)
    # >= 5 meaningful parts, no single part swallowing the body
    assert k >= 5, k
    assert sizes[0] <= 0.60 * opaque, sizes[0] / opaque
    # no micro-shard: everything below min_part_px was absorbed
    assert all(p["pixel_count"] >= 16 for p in parts)
    # the split came from the scale-adaptive watershed
    assert any(p["source"] == "watershed" for p in parts)
    # runtime budget: aim < 1-2 s on a desktop CPU; allow slack on shared CI
    assert ms < 8000, ms
    # union of layers reproduces the original grid pixel-for-pixel
    acc = np.zeros_like(idx)
    for layer in P.compose_parts(idx, pm):
        acc = np.where(layer > 0, layer, acc)
    assert np.array_equal(acc, idx)


def test_dragon_672_split_respects_target_parts_control():
    from gridlock import parts as P

    idx, pal, _ = dragon_672_grid()
    r_low = P.propose_parts(idx, pal, target_parts=2)
    r_high = P.propose_parts(idx, pal, target_parts=14)
    P.check_partition(idx, r_low["part_map"])
    P.check_partition(idx, r_high["part_map"])
    assert len(r_high["parts"]) > len(r_low["parts"])


def test_dragon_672_aseprite_roundtrip_keeps_all_pixels():
    from gridlock import parts as P
    from gridlock.aseprite_io import build_aseprite, parse_aseprite, compose_from_aseprite

    idx, pal, _ = dragon_672_grid()
    res = P.propose_parts(idx, pal)
    pm = res["part_map"]
    names = [p["name"] for p in res["parts"]]
    ase = build_aseprite(idx, pal, pm, names)
    parsed = parse_aseprite(ase)
    assert len(parsed["layers"]) == len(names)
    assert np.array_equal(compose_from_aseprite(parsed), idx)


def test_small_sprites_are_not_over_split():
    from gridlock import parts as P

    for idx, pal in (dragon_grid(), temple_grid()):
        res = P.propose_parts(idx, pal)
        P.check_partition(idx, res["part_map"])
        k = len(res["parts"])
        assert 2 <= k <= 14, k
        sizes = sorted((p["pixel_count"] for p in res["parts"]), reverse=True)
        assert sizes[0] <= 0.60 * int((idx > 0).sum()), (k, sizes[:3])
