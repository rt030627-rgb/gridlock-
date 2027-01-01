"""GridLock 3.0 — animation input (spec §1, §8).

Accepted inputs (no video files — mp4/webm are out of scope for 3.0):

* **GIF** — decoded by a self-contained GIF89a reader (LZW + a compositor that
  applies disposal 0/1/2/3, the transparent index, frame rectangles and the
  local/global colour tables).  Pillow's ``ImageSequence`` is *not* used for
  GIF: its per-frame result depends on the previous frame's disposal and on
  Pillow's internal pasting, which is not something we want to rely on.
* **APNG / animated WebP** — decoded through Pillow's per-frame seek (Pillow
  implements the APNG dispose/blend ops and WebP full-frame composition).
* **Frame folder** — PNG/JPG/WebP files, natural-sorted (``frame_2`` before
  ``frame_10``), all the same size.
* **Sheet image + meta** — an Aseprite-style ``sheet.json`` (the one our own
  Sheet ZIP writes), or ``--grid RxC`` + ``--cell WxH``.

Every failure raises :class:`AnimError` with a stable code (spec §7):
``E_ANIM_DECODE``, ``E_ANIM_NO_FRAMES``, ``E_ANIM_TOO_MANY_FRAMES``,
``E_ANIM_FRAME_SIZE_MISMATCH``, ``E_ANIM_SHEET_META``.
"""

from __future__ import annotations

import json
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

MAX_ANIM_FRAMES_DEFAULT = 64
MAX_ANIM_FRAMES_HARD = 128

# Safety sweep 2027-01-01: a GIF whose header claims a 60000x60000 canvas used to
# allocate the canvas with np.zeros() and die with MemoryError (E_INTERNAL, exit 5)
# instead of a caused error.  Same limits as the still-image path (preprocess.py):
# max side 8192 px, 16,000,000 px per frame, and a total pixel budget over the set
# so a 64-frame 2000x2000 GIF cannot try to hold a gigabyte of RGBA frames.
MAX_ANIM_SIDE = 8192
MAX_ANIM_FRAME_PIXELS = 16_000_000
MAX_ANIM_TOTAL_PIXELS = 64_000_000

IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
ANIM_SUFFIXES = (".gif", ".apng", ".webp")

DEFAULT_DURATION_MS = 100


class AnimError(Exception):
    """A stable, reportable animation-input error (spec §7)."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = dict(details or {})

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "details": self.details}


@dataclass
class AnimFrame:
    index: int
    rgba: np.ndarray  # (H, W, 4) uint8
    duration_ms: int = DEFAULT_DURATION_MS


@dataclass
class AnimSet:
    frames: list[AnimFrame]
    source_kind: str            # gif | apng | webp | folder | sheet
    width: int
    height: int
    durations_ms: list[int] = field(default_factory=list)
    disposal_methods: list[int] | None = None
    loop: int | None = None
    warnings: list[str] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def count(self) -> int:
        return len(self.frames)


def dedupe_anim(anim: AnimSet) -> tuple[AnimSet, int]:
    """v3.0 (spec §8): merge consecutive identical frames (default off).

    The first frame of a run keeps its place and absorbs the durations of the
    duplicates after it.  Returns ``(new_anim, merged_count)``.
    """
    frames = list(anim.frames)
    if len(frames) < 2:
        return anim, 0
    kept: list[AnimFrame] = []
    durations: list[int] = []
    merged = 0
    for f in frames:
        if kept and np.array_equal(kept[-1].rgba, f.rgba):
            durations[-1] += int(f.duration_ms)
            merged += 1
            continue
        kept.append(AnimFrame(index=len(kept), rgba=f.rgba, duration_ms=int(f.duration_ms)))
        durations.append(int(f.duration_ms))
    if merged == 0:
        return anim, 0
    disposals = anim.disposal_methods
    if disposals is not None and len(disposals) == len(frames):
        new_disp: list[int] = []
        prev_rgba = None
        for i, f in enumerate(frames):
            if prev_rgba is not None and np.array_equal(prev_rgba, f.rgba):
                continue
            new_disp.append(disposals[i])
            prev_rgba = f.rgba
        disposals = new_disp
    out = AnimSet(frames=kept, source_kind=anim.source_kind, width=anim.width,
                  height=anim.height, durations_ms=durations,
                  disposal_methods=disposals, loop=anim.loop,
                  warnings=list(anim.warnings), meta=dict(anim.meta))
    return out, merged


# ---------------------------------------------------------------------------
# GIF: LZW + block parser + compositor (spec §8)
# ---------------------------------------------------------------------------

def _lzw_decode(data: bytes, min_code_size: int, expected: int) -> bytes:
    """GIF LZW decode (LSB-first codes, up to 12 bits)."""
    if min_code_size < 2 or min_code_size > 8:
        raise AnimError("E_ANIM_DECODE", f"GIF LZW min code size out of range: {min_code_size}")
    clear = 1 << min_code_size
    eoi = clear + 1
    base = [bytes([i]) for i in range(clear)]
    table = base + [b"", b""]
    code_size = min_code_size + 1
    out = bytearray()
    prev: bytes | None = None
    bitpos = 0
    nbits = len(data) * 8
    while bitpos + code_size <= nbits:
        code = 0
        for i in range(code_size):
            byte = data[(bitpos + i) >> 3]
            if (byte >> ((bitpos + i) & 7)) & 1:
                code |= 1 << i
        bitpos += code_size
        if code == clear:
            table = base + [b"", b""]
            code_size = min_code_size + 1
            prev = None
            continue
        if code == eoi:
            break
        if code < len(table):
            entry = table[code]
        elif code == len(table) and prev is not None:
            entry = prev + prev[:1]
        else:
            raise AnimError("E_ANIM_DECODE", "GIF LZW: bad code", {"code": code, "table": len(table)})
        out += entry
        if prev is not None and len(table) < 4096:
            table.append(prev + entry[:1])
            if len(table) == (1 << code_size) and code_size < 12:
                code_size += 1
        prev = entry
        if len(out) >= expected:
            # Some encoders keep going to EOI; enough pixels have been read.
            break
    if len(out) < expected:
        raise AnimError(
            "E_ANIM_DECODE",
            "GIF image data is shorter than its frame rectangle",
            {"got": len(out), "expected": expected},
        )
    return bytes(out[:expected])


def _deinterlace(pixels: bytes, w: int, h: int) -> bytes:
    out = bytearray(w * h)
    src = 0
    for start, step in ((0, 8), (4, 8), (2, 4), (1, 2)):
        for y in range(start, h, step):
            out[y * w : (y + 1) * w] = pixels[src : src + w]
            src += w
    return bytes(out)


def _skip_subblocks(data: bytes, pos: int) -> tuple[bytes, int]:
    chunks = []
    while True:
        if pos >= len(data):
            raise AnimError("E_ANIM_DECODE", "GIF: truncated sub-block")
        n = data[pos]
        pos += 1
        if n == 0:
            return b"".join(chunks), pos
        chunks.append(data[pos : pos + n])
        pos += n


def decode_gif(path: str | Path) -> dict[str, Any]:
    """Decode a GIF89a into fully composed RGBA frames (disposal applied)."""
    try:
        data = Path(path).read_bytes()
    except OSError as e:
        raise AnimError("E_ANIM_DECODE", f"cannot read GIF: {e}", {"path": str(path)})
    if len(data) < 13 or data[:6] not in (b"GIF87a", b"GIF89a"):
        raise AnimError("E_ANIM_DECODE", "not a GIF file", {"path": str(path)})
    width, height, packed, _bg, _aspect = struct.unpack_from("<HHBBB", data, 6)
    if width < 1 or height < 1:
        raise AnimError("E_ANIM_DECODE", f"GIF canvas is empty ({width}x{height})",
                        {"path": str(path), "size": [int(width), int(height)]})
    if max(width, height) > MAX_ANIM_SIDE or width * height > MAX_ANIM_FRAME_PIXELS:
        raise AnimError(
            "E_INPUT_TOO_LARGE",
            f"GIF frame is {width}x{height}; the limit is {MAX_ANIM_SIDE} px per side "
            f"and {MAX_ANIM_FRAME_PIXELS:,} px per frame",
            {"path": str(path), "size": [int(width), int(height)]},
        )
    pos = 13
    gct = None
    if packed & 0x80:
        n = 1 << ((packed & 7) + 1)
        if pos + 3 * n > len(data):
            raise AnimError("E_ANIM_DECODE", "GIF: truncated global colour table",
                            {"path": str(path)})
        gct = data[pos : pos + 3 * n]
        pos += 3 * n

    canvas = np.zeros((height, width, 4), dtype=np.uint8)
    frames: list[np.ndarray] = []
    durations: list[int] = []
    disposals: list[int] = []
    loop: int | None = None
    gce: dict[str, Any] | None = None

    while pos < len(data):
        block = data[pos]
        pos += 1
        if block == 0x3B:  # trailer
            break
        if block == 0x21:  # extension
            if pos >= len(data):
                raise AnimError("E_ANIM_DECODE", "GIF: truncated extension")
            label = data[pos]
            pos += 1
            if label == 0xF9:  # graphic control extension
                if pos + 6 > len(data) or data[pos] != 4:
                    raise AnimError("E_ANIM_DECODE", "GIF: bad graphic control extension")
                p = data[pos + 1]
                delay = struct.unpack_from("<H", data, pos + 2)[0]
                trans_index = data[pos + 4] if (p & 1) else None
                gce = {
                    "disposal": (p >> 2) & 7,
                    "delay_cs": delay,
                    "transparent": trans_index,
                }
                pos += 6  # size byte + 4 data bytes + terminator? (no: size(1)+4 bytes, then next block)
            elif label == 0xFF:  # application extension
                if pos >= len(data):
                    raise AnimError("E_ANIM_DECODE", "GIF: truncated application extension")
                size = data[pos]
                pos += 1
                app = data[pos : pos + size]
                pos += size
                body, pos = _skip_subblocks(data, pos)
                if app[:11] == b"NETSCAPE2.0" and len(body) >= 3 and body[0] == 1:
                    loop = struct.unpack_from("<H", body, 1)[0]
            else:
                if pos >= len(data):
                    raise AnimError("E_ANIM_DECODE", "GIF: truncated extension")
                size = data[pos]
                pos += 1 + size
                _, pos = _skip_subblocks(data, pos)
            continue
        if block == 0x2C:  # image descriptor
            if pos + 9 > len(data):
                raise AnimError("E_ANIM_DECODE", "GIF: truncated image descriptor")
            left, top, fw, fh, ipacked = struct.unpack_from("<HHHHB", data, pos)
            pos += 9
            palette = gct
            if ipacked & 0x80:
                n = 1 << ((ipacked & 7) + 1)
                if pos + 3 * n > len(data):
                    raise AnimError("E_ANIM_DECODE", "GIF: truncated local colour table",
                                    {"path": str(path)})
                palette = data[pos : pos + 3 * n]
                pos += 3 * n
            if palette is None:
                raise AnimError("E_ANIM_DECODE", "GIF: frame has no colour table")
            if pos >= len(data):
                raise AnimError("E_ANIM_DECODE", "GIF: truncated image data")
            min_code_size = data[pos]
            pos += 1
            body, pos = _skip_subblocks(data, pos)
            pixels = _lzw_decode(body, min_code_size, fw * fh)
            if ipacked & 0x40:
                pixels = _deinterlace(pixels, fw, fh)
            ncol = len(palette) // 3
            idx = np.frombuffer(pixels, dtype=np.uint8).reshape(fh, fw)
            rgba = np.zeros((fh, fw, 4), dtype=np.uint8)
            pal = np.frombuffer(palette, dtype=np.uint8).reshape(ncol, 3)
            safe = np.clip(idx.astype(np.int32), 0, ncol - 1)
            rgba[..., :3] = pal[safe]
            rgba[..., 3] = 255
            if gce and gce.get("transparent") is not None:
                rgba[idx == int(gce["transparent"])] = 0
            disposal = int(gce["disposal"]) if gce else 0
            delay_cs = int(gce["delay_cs"]) if gce else 0
            prev_canvas = canvas.copy() if disposal == 3 else None
            # composite the frame patch onto the canvas (transparent pixels do not cover)
            y0, x0 = int(top), int(left)
            y1, x1 = min(height, y0 + fh), min(width, x0 + fw)
            if y1 > y0 and x1 > x0:
                patch = rgba[: y1 - y0, : x1 - x0]
                dst = canvas[y0:y1, x0:x1]
                mask = patch[..., 3] > 0
                dst[mask] = patch[mask]
            frames.append(canvas.copy())
            durations.append(delay_cs * 10 if delay_cs > 0 else DEFAULT_DURATION_MS)
            disposals.append(disposal)
            if disposal == 2:  # restore to background → clear the frame rectangle
                canvas[max(0, y0) : min(height, y0 + fh), max(0, x0) : min(width, x0 + fw)] = 0
            elif disposal == 3 and prev_canvas is not None:
                canvas = prev_canvas
            gce = None
            continue
        raise AnimError("E_ANIM_DECODE", f"GIF: unknown block 0x{block:02X}", {"offset": pos - 1})

    if not frames:
        raise AnimError("E_ANIM_NO_FRAMES", "GIF has no frames", {"path": str(path)})
    return {
        "frames": frames,
        "width": width,
        "height": height,
        "durations_ms": durations,
        "disposal_methods": disposals,
        "loop": loop,
        "source_kind": "gif",
    }


# ---------------------------------------------------------------------------
# APNG / animated WebP through Pillow
# ---------------------------------------------------------------------------

def _decode_pillow_animation(path: Path, kind: str) -> dict[str, Any]:
    try:
        im = Image.open(path)
    except Exception as e:  # Pillow raises several types for bad files
        raise AnimError("E_ANIM_DECODE", f"cannot open {kind}: {e}", {"path": str(path)})
    try:
        n = int(getattr(im, "n_frames", 1))
        if n <= 1:
            raise AnimError("E_ANIM_NO_FRAMES", f"{kind} has a single frame", {"path": str(path)})
        frames: list[np.ndarray] = []
        durations: list[int] = []
        for i in range(n):
            im.seek(i)
            rgba = np.array(im.convert("RGBA"), dtype=np.uint8)
            frames.append(rgba)
            d = im.info.get("duration")
            try:
                d = int(d)
            except (TypeError, ValueError):
                d = DEFAULT_DURATION_MS
            durations.append(d if d > 0 else DEFAULT_DURATION_MS)
        w, h = frames[0].shape[1], frames[0].shape[0]
        for i, f in enumerate(frames):
            if f.shape[0] != h or f.shape[1] != w:
                raise AnimError(
                    "E_ANIM_FRAME_SIZE_MISMATCH",
                    "animation frames have different sizes",
                    {"frame_index": i, "size": [int(f.shape[1]), int(f.shape[0])], "expected": [int(w), int(h)]},
                )
        loop = im.info.get("loop")
        return {
            "frames": frames, "width": int(w), "height": int(h),
            "durations_ms": durations, "disposal_methods": None,
            "loop": int(loop) if isinstance(loop, int) else None, "source_kind": kind,
        }
    finally:
        try:
            im.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Frame folder / sheet + meta
# ---------------------------------------------------------------------------

def _natural_key(name: str) -> list[Any]:
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def load_folder(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    if not p.is_dir():
        raise AnimError("E_ANIM_DECODE", "not a folder", {"path": str(p)})
    files = sorted(
        (f for f in p.iterdir() if f.is_file() and f.suffix.lower() in IMAGE_SUFFIXES),
        key=lambda f: _natural_key(f.name),
    )
    if not files:
        raise AnimError("E_ANIM_NO_FRAMES", "folder has no image files", {"path": str(p)})
    frames: list[np.ndarray] = []
    size: tuple[int, int] | None = None
    for i, f in enumerate(files):
        try:
            with Image.open(f) as im:
                rgba = np.array(im.convert("RGBA"), dtype=np.uint8)
        except Exception as e:
            raise AnimError("E_ANIM_DECODE", f"cannot read frame: {e}", {"frame_index": i, "path": str(f)})
        h, w = rgba.shape[0], rgba.shape[1]
        if size is None:
            size = (w, h)
        elif (w, h) != size:
            raise AnimError(
                "E_ANIM_FRAME_SIZE_MISMATCH",
                "frame files have different sizes",
                {"frame_index": i, "path": str(f), "size": [int(w), int(h)], "expected": [int(size[0]), int(size[1])]},
            )
        frames.append(rgba)
    w, h = size or (0, 0)
    return {
        "frames": frames, "width": int(w), "height": int(h),
        "durations_ms": [DEFAULT_DURATION_MS] * len(frames),
        "disposal_methods": None, "loop": None, "source_kind": "folder",
        "meta": {"files": [f.name for f in files]},
    }


def _parse_grid(text: str) -> tuple[int, int]:
    m = re.fullmatch(r"\s*(\d+)\s*[xX×]\s*(\d+)\s*", str(text))
    if not m:
        raise AnimError("E_ANIM_SHEET_META", f"bad --grid value: {text!r} (use RxC, e.g. 4x2)")
    rows, cols = int(m.group(1)), int(m.group(2))
    if rows < 1 or cols < 1:
        raise AnimError("E_ANIM_SHEET_META", f"bad --grid value: {text!r}")
    return rows, cols


def _parse_cell(text: str) -> tuple[int, int]:
    m = re.fullmatch(r"\s*(\d+)\s*[xX×]\s*(\d+)\s*", str(text))
    if not m:
        raise AnimError("E_ANIM_SHEET_META", f"bad --cell value: {text!r} (use WxH, e.g. 64x64)")
    w, h = int(m.group(1)), int(m.group(2))
    if w < 1 or h < 1:
        raise AnimError("E_ANIM_SHEET_META", f"bad --cell value: {text!r}")
    return w, h


def _sheet_rects_from_json(js: dict[str, Any]) -> list[dict[str, Any]]:
    frames = js.get("frames")
    if isinstance(frames, dict):  # Aseprite hash form: {name: {frame:{...}, duration:...}}
        items = []
        for name, v in frames.items():
            if isinstance(v, dict) and isinstance(v.get("frame"), dict):
                items.append({"name": name, **v})
        frames = items
    if not isinstance(frames, list) or not frames:
        raise AnimError("E_ANIM_SHEET_META", "sheet.json has no frames list")
    out = []
    for i, fr in enumerate(frames):
        rect = fr.get("frame") if isinstance(fr, dict) else None
        if not isinstance(rect, dict):
            raise AnimError("E_ANIM_SHEET_META", f"sheet.json frame {i} has no frame rect")
        try:
            x, y, w, h = int(rect["x"]), int(rect["y"]), int(rect["w"]), int(rect["h"])
        except (KeyError, TypeError, ValueError):
            raise AnimError("E_ANIM_SHEET_META", f"sheet.json frame {i} has a bad frame rect")
        dur = fr.get("duration", DEFAULT_DURATION_MS) if isinstance(fr, dict) else DEFAULT_DURATION_MS
        try:
            dur = int(dur)
        except (TypeError, ValueError):
            dur = DEFAULT_DURATION_MS
        out.append({"x": x, "y": y, "w": w, "h": h, "duration": dur if dur > 0 else DEFAULT_DURATION_MS})
    return out


def load_sheet(
    path: str | Path,
    sheet_json: str | Path | None = None,
    grid: str | None = None,
    cell: str | None = None,
) -> dict[str, Any]:
    p = Path(path)
    if not p.is_file():
        raise AnimError("E_ANIM_DECODE", "sheet image not found", {"path": str(p)})
    try:
        with Image.open(p) as im:
            sheet = np.array(im.convert("RGBA"), dtype=np.uint8)
    except Exception as e:
        raise AnimError("E_ANIM_DECODE", f"cannot read sheet image: {e}", {"path": str(p)})
    H, W = sheet.shape[0], sheet.shape[1]

    rects: list[dict[str, Any]]
    if sheet_json is not None:
        try:
            js = json.loads(Path(sheet_json).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise AnimError("E_ANIM_SHEET_META", f"cannot read sheet.json: {e}", {"path": str(sheet_json)})
        rects = _sheet_rects_from_json(js)
    elif grid is not None and cell is not None:
        rows, cols = _parse_grid(grid)
        cw, ch = _parse_cell(cell)
        if rows * cw > H or cols * ch > W:
            raise AnimError(
                "E_ANIM_SHEET_META",
                "grid x cell does not fit the sheet image",
                {"grid": [rows, cols], "cell": [cw, ch], "sheet": [int(W), int(H)]},
            )
        rects = [
            {"x": c * cw, "y": r * ch, "w": cw, "h": ch, "duration": DEFAULT_DURATION_MS}
            for r in range(rows)
            for c in range(cols)
        ]
    else:
        raise AnimError(
            "E_ANIM_SHEET_META",
            "sheet input needs a sheet.json, or both --grid RxC and --cell WxH",
        )

    frames: list[np.ndarray] = []
    durations: list[int] = []
    size: tuple[int, int] | None = None
    for i, rc in enumerate(rects):
        x, y, w, h = rc["x"], rc["y"], rc["w"], rc["h"]
        if x < 0 or y < 0 or x + w > W or y + h > H or w <= 0 or h <= 0:
            raise AnimError(
                "E_ANIM_SHEET_META",
                "sheet frame rect is outside the image",
                {"frame_index": i, "rect": [x, y, w, h], "sheet": [int(W), int(H)]},
            )
        if size is None:
            size = (w, h)
        elif (w, h) != size:
            raise AnimError(
                "E_ANIM_FRAME_SIZE_MISMATCH",
                "sheet frame rects have different sizes",
                {"frame_index": i, "rect": [x, y, w, h], "expected": [int(size[0]), int(size[1])]},
            )
        frames.append(sheet[y : y + h, x : x + w].copy())
        durations.append(int(rc["duration"]))
    return {
        "frames": frames, "width": int(size[0]), "height": int(size[1]),
        "durations_ms": durations, "disposal_methods": None, "loop": None,
        "source_kind": "sheet", "meta": {"rects": rects},
    }


# ---------------------------------------------------------------------------
# Public entry
# ---------------------------------------------------------------------------

def detect_input_kind(path: str | Path) -> str:
    p = Path(path)
    if p.is_dir():
        return "folder"
    suffix = p.suffix.lower()
    if suffix == ".gif":
        return "gif"
    if suffix == ".apng":
        return "apng"
    if suffix == ".webp":
        return "webp"
    if suffix == ".png":
        try:
            with Image.open(p) as im:
                if int(getattr(im, "n_frames", 1)) > 1:
                    return "apng"
        except Exception:
            pass
        return "sheet"
    raise AnimError(
        "E_ANIM_DECODE",
        f"unsupported animation input: {p.name!r} (use GIF, APNG, animated WebP, a frame folder, or a sheet image with meta)",
        {"path": str(p), "suffix": suffix},
    )


def load_anim_set(
    path: str | Path,
    *,
    input_kind: str = "auto",
    sheet_json: str | Path | None = None,
    grid: str | None = None,
    cell: str | None = None,
    max_frames: int = MAX_ANIM_FRAMES_DEFAULT,
) -> AnimSet:
    """Load an animation input into RGBA frames, with spec §1 guards."""
    kind = detect_input_kind(path) if input_kind in (None, "", "auto") else input_kind
    if kind == "gif":
        raw = decode_gif(path)
    elif kind in ("apng", "webp"):
        raw = _decode_pillow_animation(Path(path), kind)
    elif kind == "folder":
        raw = load_folder(path)
    elif kind == "sheet":
        raw = load_sheet(path, sheet_json=sheet_json, grid=grid, cell=cell)
    else:
        raise AnimError("E_ANIM_DECODE", f"unknown input kind: {kind!r}")

    frames_raw = raw["frames"]
    n = len(frames_raw)
    if n == 0:
        raise AnimError("E_ANIM_NO_FRAMES", "animation has no frames", {"path": str(path)})
    limit = min(int(max_frames), MAX_ANIM_FRAMES_HARD)
    if n > limit:
        raise AnimError(
            "E_ANIM_TOO_MANY_FRAMES",
            f"animation has {n} frames; the limit is {limit} (--max-frames, hard cap {MAX_ANIM_FRAMES_HARD})",
            {"frames": n, "limit": limit, "hard_cap": MAX_ANIM_FRAMES_HARD},
        )
    w, h = int(raw["width"]), int(raw["height"])
    if w < 1 or h < 1:
        raise AnimError("E_ANIM_DECODE", f"animation canvas is empty ({w}x{h})",
                        {"path": str(path), "size": [w, h]})
    if max(w, h) > MAX_ANIM_SIDE or w * h > MAX_ANIM_FRAME_PIXELS:
        raise AnimError(
            "E_INPUT_TOO_LARGE",
            f"animation frame is {w}x{h}; the limit is {MAX_ANIM_SIDE} px per side "
            f"and {MAX_ANIM_FRAME_PIXELS:,} px per frame",
            {"path": str(path), "size": [w, h]},
        )
    if w * h * n > MAX_ANIM_TOTAL_PIXELS:
        raise AnimError(
            "E_INPUT_TOO_LARGE",
            f"animation is {w}x{h} x {n} frames ({w * h * n:,} px); the limit is "
            f"{MAX_ANIM_TOTAL_PIXELS:,} px per set",
            {"path": str(path), "size": [w, h], "frames": n,
             "total_px": w * h * n, "limit_px": MAX_ANIM_TOTAL_PIXELS},
        )
    for i, arr in enumerate(frames_raw):
        if arr.shape[0] != h or arr.shape[1] != w:
            raise AnimError(
                "E_ANIM_FRAME_SIZE_MISMATCH",
                "animation frames have different sizes",
                {"frame_index": i, "size": [int(arr.shape[1]), int(arr.shape[0])], "expected": [w, h]},
            )
    durations = list(raw.get("durations_ms") or [DEFAULT_DURATION_MS] * n)
    frames = [AnimFrame(index=i, rgba=frames_raw[i], duration_ms=int(durations[i])) for i in range(n)]
    return AnimSet(
        frames=frames,
        source_kind=raw["source_kind"],
        width=w,
        height=h,
        durations_ms=[int(d) for d in durations],
        disposal_methods=raw.get("disposal_methods"),
        loop=raw.get("loop"),
        warnings=list(raw.get("warnings", [])),
        meta=dict(raw.get("meta", {})),
    )
