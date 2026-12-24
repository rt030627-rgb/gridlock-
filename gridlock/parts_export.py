"""Standalone parts export: Parts ZIP and multi-layer ``.aseprite`` bytes.

Shared by the Studio (``server/parts_state.py``) and the MCP server
(``mcp_server.py``) so both produce byte-identical archives from the same
1x index grid + part partition.  No Studio store or HTTP dependency.
"""

from __future__ import annotations

import io
import json
import zipfile
from typing import Any, Sequence

import numpy as np

from . import parts as parts_mod
from .aseprite_io import build_aseprite
from .filename_safety import sanitize_filename
from .png_io import encode_indexed_png


def gpl_text(name: str, pal_hex: Sequence[str]) -> str:
    """GIMP palette text for a parts export (index 0 is transparent)."""
    lines = ["GIMP Palette", f"Name: GridLock {name}",
             f"Columns: {min(8, max(1, len(pal_hex)))}", "# index 0 is transparent"]
    for i, h in enumerate(pal_hex):
        hh = h.lstrip("#")
        r, g, b = int(hh[0:2], 16), int(hh[2:4], 16), int(hh[4:6], 16)
        lines.append(f"{r:3d} {g:3d} {b:3d}\t{'transparent' if i == 0 else h}")
    return "\n".join(lines) + "\n"


def build_parts_zip(idx: np.ndarray, pal_hex: Sequence[str], part_map: np.ndarray,
                    names: Sequence[str], sources: Sequence[str] | None = None,
                    name: str = "gridlock") -> bytes:
    """Parts ZIP: one 1x Indexed PNG per part (full canvas) + palette.gpl + parts.json."""
    idx = np.asarray(idx, dtype=np.uint8)
    part_map = np.asarray(part_map, dtype=np.int32)
    parts_mod.check_partition(idx, part_map)
    rows, cols = int(idx.shape[0]), int(idx.shape[1])
    pal_rgb = []
    for h in pal_hex:
        hh = h.lstrip("#")
        pal_rgb.append((int(hh[0:2], 16), int(hh[2:4], 16), int(hh[4:6], 16)))
    meta = parts_mod.part_metadata(idx, part_map, pal_hex, names, sources)

    members: list[tuple[str, bytes]] = []
    used: set[str] = set()
    for p in meta["parts"]:
        layer = np.zeros_like(idx)
        m = part_map == p["id"]
        layer[m] = idx[m]
        png = encode_indexed_png(cols, rows, pal_rgb, layer.tobytes(), deterministic=True)
        nm = sanitize_filename(f"{p['id']:02d}_{p['name']}.png", f"part_{p['id']:02d}.png")
        if nm in used:
            nm = f"{p['id']:02d}_{nm}"
        used.add(nm)
        members.append((f"layers/{nm}", png))
    gpl_hex = ["#000000"] + list(pal_hex)
    members.append(("palette.gpl", gpl_text(name, gpl_hex).encode("utf-8")))
    js: dict[str, Any] = {
        "format": "gridlock-parts",
        "version": 1,
        "canvas": {"w": cols, "h": rows},
        "palette_size": len(pal_hex),
        "layer_order": [p["name"] for p in meta["parts"]],
        "parts": [
            {"id": p["id"], "name": p["name"], "file": f"layers/{i + 1:02d}_{p['name']}.png",
             "bbox": p["bbox"], "pixel_count": p["pixel_count"],
             "dominant_color": p["dominant_color"], "source": p["source"]}
            for i, p in enumerate(meta["parts"])
        ],
    }
    members.append(("parts.json", (json.dumps(js, ensure_ascii=False, indent=1) + "\n").encode("utf-8")))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for mname, content in members:
            zi = zipfile.ZipInfo(mname, date_time=(1980, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            if any(ord(c) > 127 for c in mname):
                zi.flag_bits |= 0x800
            zf.writestr(zi, content)
    return buf.getvalue()


def build_aseprite_bytes(idx: np.ndarray, pal_hex: Sequence[str], part_map: np.ndarray,
                         names: Sequence[str]) -> bytes:
    """Multi-layer 8-bit Indexed ``.aseprite`` for a part partition."""
    parts_mod.check_partition(np.asarray(idx, dtype=np.uint8), np.asarray(part_map, dtype=np.int32))
    return build_aseprite(np.asarray(idx, dtype=np.uint8), list(pal_hex),
                          np.asarray(part_map, dtype=np.int32), list(names))
