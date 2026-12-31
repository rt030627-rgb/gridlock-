"""GridLock 3.0 Step 6 — animation exports (spec §6).

* **sheet**   — the Sheet ZIP (``sheet.png`` / ``sheet.json`` / ``palette.gpl``)
  from the 2.0/2.5 writer, with the ``animation`` block added to
  ``sheet.json`` (durations, loop, ref frame, airborne, part tracks) and the
  per-frame ``duration`` filled in;
* **frames**  — ``frames/frame_NN.png`` 1× Indexed PNGs (+ ``frames.json``);
* **aseprite**— one multi-frame ``.aseprite`` (frames = animation, layers = parts,
  unknown cells on an ``unknown`` layer);
* **gif**     — an optional nearest-upscaled preview GIF.

``--export sheet|frames|aseprite|all`` picks the set; the preview GIF is a
separate flag (spec §6, option D).
"""

from __future__ import annotations

import io
import json
import zipfile
from typing import Any, Sequence

import numpy as np

from .aseprite_io import build_aseprite_frames
from .anim_input import AnimError
from .png_io import encode_indexed_png
from .server.sheet import build_sheet_zip_bytes
from .server.studio import build_export_zip

EXPORT_KINDS = ("sheet", "frames", "aseprite", "all")
_ALL = ("sheet", "frames", "aseprite")


def resolve_exports(kind: str | None) -> list[str]:
    k = (kind or "sheet").strip().lower()
    if k not in EXPORT_KINDS:
        raise AnimError("E_ANIM_EXPORT", f"--export must be sheet, frames, aseprite or all (got {kind!r})",
                        {"export": str(kind)})
    return list(_ALL) if k == "all" else [k]


def _pal_rgb(palette_hex: Sequence[str]) -> list[tuple[int, int, int]]:
    out = []
    for h in palette_hex:
        hh = h.lstrip("#")
        out.append((int(hh[0:2], 16), int(hh[2:4], 16), int(hh[4:6], 16)))
    return out


def _upscale(idx: np.ndarray, scale: int) -> np.ndarray:
    if scale <= 1:
        return idx
    return np.repeat(np.repeat(idx, scale, axis=0), scale, axis=1)


def build_frames_zip(
    idx_frames: Sequence[np.ndarray],
    palette_hex: Sequence[str],
    durations_ms: Sequence[int] | None = None,
    *,
    scale: int = 1,
) -> bytes:
    """Per-frame 1× Indexed PNGs + frames.json in one ZIP."""
    if not idx_frames:
        raise AnimError("E_ANIM_NO_FRAMES", "no frames to export", {"frames": 0})
    pal = _pal_rgb(palette_hex)
    members: list[tuple[str, bytes]] = []
    meta_frames = []
    for i, a in enumerate(idx_frames):
        arr = _upscale(np.asarray(a, dtype=np.uint8), scale)
        h, w = arr.shape
        png = encode_indexed_png(w, h, pal, arr.tobytes(), deterministic=True)
        name = f"frames/frame_{i:02d}.png"
        members.append((name, png))
        dur = int(durations_ms[i]) if durations_ms and i < len(durations_ms) else 100
        meta_frames.append({"file": name, "duration": dur})
    meta = {"app": "GridLock", "format": "I8", "scale": scale,
            "frame_size": {"w": int(idx_frames[0].shape[1]) * scale,
                           "h": int(idx_frames[0].shape[0]) * scale},
            "palette": list(palette_hex), "frames": meta_frames}
    members.append(("frames.json", (json.dumps(meta, ensure_ascii=False, indent=1) + "\n").encode("utf-8")))
    return build_export_zip(members)


def build_anim_aseprite(
    idx_frames: Sequence[np.ndarray],
    palette_hex: Sequence[str],
    *,
    part_maps: Sequence[np.ndarray] | None = None,
    names: Sequence[str] | None = None,
    durations_ms: Sequence[int] | None = None,
) -> bytes:
    """Multi-frame .aseprite (frames = animation, layers = parts)."""
    try:
        return build_aseprite_frames(idx_frames, palette_hex, part_maps=part_maps,
                                     names=names, durations_ms=durations_ms)
    except ValueError as e:
        raise AnimError("E_ANIM_EXPORT", str(e), {"export": "aseprite"})


def build_preview_gif(
    idx_frames: Sequence[np.ndarray],
    palette_hex: Sequence[str],
    durations_ms: Sequence[int] | None = None,
    *,
    scale: int = 4,
) -> bytes:
    """Nearest-upscaled preview GIF from the 1× frames (index 0 transparent)."""
    from PIL import Image

    if not idx_frames:
        raise AnimError("E_ANIM_NO_FRAMES", "no frames to export", {"frames": 0})
    pal: list[int] = [0, 0, 0]
    for r, g, b in _pal_rgb(palette_hex):
        pal += [r, g, b]
    pal = pal + [0] * (768 - len(pal))
    ims = []
    for a in idx_frames:
        arr = _upscale(np.asarray(a, dtype=np.uint8), scale)
        im = Image.fromarray(arr, mode="P")
        im.putpalette(pal)
        ims.append(im)
    durs = [int(d) for d in durations_ms] if durations_ms else [100] * len(ims)
    buf = io.BytesIO()
    # optimize=False: Pillow's GIF optimiser drops the transparent index of a frame
    # that follows a fully opaque one (the frame then shows the previous frame
    # instead of transparency) — a flash frame 0 would hide every later cut.
    ims[0].save(buf, format="GIF", save_all=True, append_images=ims[1:],
                duration=durs, loop=0, transparency=0, disposal=2, optimize=False)
    return buf.getvalue()


def patch_sheet_animation(
    zip_bytes: bytes,
    animation: dict[str, Any],
    durations_ms: Sequence[int] | None = None,
) -> bytes:
    """Add the ``animation`` block to sheet.json inside an existing Sheet ZIP."""
    zin = zipfile.ZipFile(io.BytesIO(zip_bytes))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "sheet.json":
                js = json.loads(data.decode("utf-8"))
                meta = js.setdefault("meta", {})
                meta["animation"] = animation
                if durations_ms:
                    for fr, d in zip(js.get("frames", []), durations_ms):
                        fr["duration"] = int(d)
                data = (json.dumps(js, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
            zout.writestr(item, data)
    return out.getvalue()


def build_anim_sheet_zip(
    idx_frames: Sequence[np.ndarray],
    palette_hex: Sequence[str],
    *,
    durations_ms: Sequence[int] | None = None,
    scale: int = 1,
    pid: str = "gridlock",
    pitch_locked: bool = True,
    pitch: tuple[float, float] | None = None,
    pitch_source: str | None = None,
    baseline: int | None = None,
    baseline_shifts: list[int] | None = None,
    animation: dict[str, Any] | None = None,
) -> bytes:
    """Sheet ZIP (2.5 writer) + animation block (v3.0)."""
    frames = [{"filename": f"frame_{i:02d}", "idx": np.asarray(a, dtype=np.uint8),
               "palette_hex": list(palette_hex)} for i, a in enumerate(idx_frames)]
    try:
        z = build_sheet_zip_bytes(
            frames, scale=scale, atlas_palette_mode="shared",
            target_hex=list(palette_hex), pid=pid,
            pitch_locked=pitch_locked, locked_set_pitch=pitch, pitch_source=pitch_source,
            baseline=baseline, baseline_shifts=baseline_shifts,
        )
    except ValueError as e:
        raise AnimError("E_ANIM_EXPORT", str(e), {"export": "sheet"})
    if animation is not None or durations_ms:
        z = patch_sheet_animation(z, animation or {}, durations_ms=durations_ms)
    return z
