"""M3 Stage B: Mode A-Sheet split, blueprint lock/validation, 6-stage gates,
height correction loop with alpha>=13 un-premultiply, and the packer/exporter.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .color_space import delta_e_ok, srgb8_to_oklab


# ---------------------------------------------------------------------------
# Mode A-Sheet split (§7.1)
# ---------------------------------------------------------------------------

@dataclass
class SheetFrame:
    idx: np.ndarray            # logical index grid
    x: int                     # offset within sheet (source coords)
    y: int
    w: int
    h: int


def split_sheet(
    sheet_idx: np.ndarray,
    n_frames: int,
    axis: str = "horizontal",
    min_gap: int = 1,
) -> list[tuple[int, int, int, int]]:
    """Split a sheet into n_frames equal cells; returns list of (x, y, w, h).

    Remainder > 0.25k is reported as a warning by the caller.
    """
    h, w = sheet_idx.shape
    if axis == "horizontal":
        cw = w // n_frames
        out = [(i * cw, 0, cw, h) for i in range(n_frames)]
    else:
        ch = h // n_frames
        out = [(0, i * ch, w, ch) for i in range(n_frames)]
    return out


def shift_zero_pad(frame_arr: np.ndarray, dx: int, dy: int) -> np.ndarray:
    """Shift an array by (dx, dy) with zero padding — no wrap-around.

    ``np.roll`` was used here and wrapped the last column/row onto the first,
    which changed the comparison at the sheet border (A-10).
    """
    h, w = frame_arr.shape[:2]
    out = np.zeros_like(frame_arr)
    if abs(dx) >= w or abs(dy) >= h:
        return out
    dst_y0, dst_y1 = max(0, dy), min(h, h + dy)
    dst_x0, dst_x1 = max(0, dx), min(w, w + dx)
    src_y0, src_y1 = dst_y0 - dy, dst_y1 - dy
    src_x0, src_x1 = dst_x0 - dx, dst_x1 - dx
    if dst_y1 > dst_y0 and dst_x1 > dst_x0:
        out[dst_y0:dst_y1, dst_x0:dst_x1] = frame_arr[src_y0:src_y1, src_x0:src_x1]
    return out


def align_sheet_phase(frame_idx: np.ndarray, ref_idx: np.ndarray, max_shift: int = 2) -> tuple[int, int]:
    """Local phase DP: find integer (dx, dy) aligning frame_idx to ref_idx (min mismatches)."""
    best = (0, 0)
    best_cost = None
    for dy in range(-max_shift, max_shift + 1):
        for dx in range(-max_shift, max_shift + 1):
            shifted = shift_zero_pad(frame_idx, dx, dy)
            cost = int((shifted != ref_idx).sum())
            if best_cost is None or cost < best_cost:
                best_cost = cost
                best = (dx, dy)
    return best


# ---------------------------------------------------------------------------
# Blueprint lock / landmarks
# ---------------------------------------------------------------------------

@dataclass
class Blueprint:
    source_size: tuple[int, int]
    pitch: float
    palette_hex: list[str]
    ground_y: int = 0
    center_x: int = 0
    pivot: tuple[float, float] = (0.0, 0.0)
    ref_height: int | None = None
    frames: list[dict[str, Any]] = field(default_factory=list)


def validate_blueprint(bp: Blueprint, idx: np.ndarray) -> list[str]:
    """Return a list of validation warnings (empty = OK)."""
    warns = []
    if bp.pitch <= 0:
        warns.append("blueprint_pitch_nonpositive")
    if bp.ground_y < 0 or bp.ground_y > idx.shape[0]:
        warns.append("blueprint_ground_y_out_of_range")
    if bp.center_x < 0 or bp.center_x > idx.shape[1]:
        warns.append("blueprint_center_x_out_of_range")
    return warns


# ---------------------------------------------------------------------------
# Gates (§7.2)
# ---------------------------------------------------------------------------

HARD = "HARD_FAIL"
FAIL = "FAIL"
WARN = "WARN"
PASS = "PASS"


@dataclass
class GateResult:
    name: str
    level: str
    ok: bool
    detail: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {"gate": self.name, "level": self.level, "ok": self.ok, "detail": self.detail}


def gate_palette(idx: np.ndarray, palette: np.ndarray) -> GateResult:
    n = palette.shape[0]
    ok = int(idx.max()) <= n if idx.size else True
    return GateResult("GATE_PALETTE", HARD, ok, {"max_index": int(idx.max()) if idx.size else 0, "palette_n": n})


def gate_alpha_binary(rgba_or_bool: np.ndarray) -> GateResult:
    """Alpha must be binary after quantisation: every cell 0 or 1 (bool grid)."""
    ok = bool(np.isin(rgba_or_bool, [0, 1]).all())
    return GateResult("GATE_ALPHA_BINARY", HARD, ok, {"values": sorted(set(np.unique(rgba_or_bool).tolist()))[:5]})


def _height(idx: np.ndarray) -> int:
    ys = np.nonzero(idx.any(axis=1))[0]
    return int(ys.max() - ys.min() + 1) if ys.size else 0


def _ground(idx: np.ndarray) -> int:
    ys = np.nonzero(idx.any(axis=1))[0]
    return int(ys.max() + 1) if ys.size else 0


def _center(idx: np.ndarray) -> int | None:
    ys = np.nonzero(idx.any(axis=1))[0]
    if ys.size == 0:
        return None
    last = int(ys.max())
    xs = np.nonzero(idx[last])[0]
    if xs.size == 0:
        return None
    return int(round((xs.min() + xs.max()) / 2.0))


def gate_height_drift(idx: np.ndarray, ref_height: int, tol: int = 1) -> GateResult:
    hgt = _height(idx)
    ok = abs(hgt - ref_height) <= tol
    return GateResult("GATE_HEIGHT_DRIFT", FAIL, ok, {"height": hgt, "ref": ref_height, "tol": tol})


def gate_ground_align(idx: np.ndarray, ground_y: int) -> GateResult:
    g = _ground(idx)
    ok = g == ground_y
    return GateResult("GATE_GROUND_ALIGN", FAIL, ok, {"ground": g, "ground_y": ground_y})


def gate_center_drift(idx: np.ndarray, ref_center: int, tol: int = 1) -> GateResult:
    c = _center(idx)
    ok = c is not None and abs(c - ref_center) <= tol
    return GateResult("GATE_CENTER_DRIFT", WARN, ok, {"center": c, "ref": ref_center})


def gate_width_drift(idx: np.ndarray, ref_width: int, tol: int = 1) -> GateResult:
    xs = np.nonzero(idx.any(axis=0))[0]
    ww = int(xs.max() - xs.min() + 1) if xs.size else 0
    ok = abs(ww - ref_width) <= tol
    return GateResult("GATE_WIDTH_DRIFT", WARN, ok, {"width": ww, "ref": ref_width})


def gate_outline(idx: np.ndarray, outline_indices: set[int]) -> GateResult:
    """Outline pixels are those adjacent to transparent; they must be in the reserved set."""
    h, w = idx.shape
    bad = 0
    for y in range(h):
        for x in range(w):
            if idx[y, x] == 0:
                continue
            if (y in (0, h - 1) or x in (0, w - 1)) or (
                (y > 0 and idx[y - 1, x] == 0) or (y + 1 < h and idx[y + 1, x] == 0)
                or (x > 0 and idx[y, x - 1] == 0) or (x + 1 < w and idx[y, x + 1] == 0)
            ):
                if int(idx[y, x]) not in outline_indices:
                    bad += 1
    return GateResult("GATE_OUTLINE", WARN, bad == 0, {"bad_outline_pixels": bad})


def gate_flicker(frames: list[np.ndarray], static_mask: np.ndarray, flicker_ratio: float = 0.15,
                 hist_l1: float = 0.25) -> GateResult:
    """Static-mask pixels that change > ratio, or per-frame histogram L1 > 0.25."""
    if len(frames) < 2:
        return GateResult("GATE_FLICKER", WARN, True, {"note": "single frame"})
    stacked = np.stack(frames)
    changed = (stacked != stacked[0]).any(axis=0)
    n_static = int(static_mask.sum())
    ratio = float((changed & static_mask).sum() / n_static) if n_static else 0.0
    # histogram L1 between consecutive frames
    l1s = []
    for a, b in zip(frames, frames[1:]):
        ha = np.bincount(a.ravel(), minlength=257).astype(float)
        hb = np.bincount(b.ravel(), minlength=257).astype(float)
        ha /= max(1.0, ha.sum())
        hb /= max(1.0, hb.sum())
        l1s.append(float(np.abs(ha - hb).sum()))
    worst_l1 = max(l1s)
    ok = ratio <= flicker_ratio and worst_l1 <= hist_l1
    return GateResult("GATE_FLICKER", WARN, ok, {"static_changed_ratio": round(ratio, 4),
                                                  "worst_hist_l1": round(worst_l1, 4)})


def gate_loop_seam(frames: list[np.ndarray]) -> GateResult:
    if len(frames) < 3:
        return GateResult("GATE_LOOP_SEAM", WARN, True, {"note": "need >=3 frames"})
    diffs = [float((a != b).mean()) for a, b in zip(frames, frames[1:])]
    seam = float((frames[-1] != frames[0]).mean())
    avg = sum(diffs) / len(diffs)
    ok = seam <= 2 * avg if avg > 0 else seam == 0
    return GateResult("GATE_LOOP_SEAM", WARN, ok, {"seam": round(seam, 4), "adjacent_mean": round(avg, 4)})


# ---------------------------------------------------------------------------
# Height correction loop (§7.2) — alpha >= 13 un-premultiply
# ---------------------------------------------------------------------------

def un_premultiply(rgba: np.ndarray, alpha_min: int = 13) -> np.ndarray:
    """Straight-alpha restoration with the alpha>=13 floor."""
    out = rgba.astype(np.float64).copy()
    a = out[:, :, 3]
    keep = a >= alpha_min
    for c in range(3):
        out[:, :, c] = np.where(keep, np.clip(out[:, :, c] * 255.0 / np.maximum(a, 1.0), 0, 255), 0.0)
    out[:, :, 3] = np.where(keep, a, 0.0)
    return out.astype(np.uint8)


def _resize_premultiplied(pre: np.ndarray, new_w: int, new_h: int) -> np.ndarray:
    """Scale a premultiplied RGBA float array: BOX when shrinking, NEAREST when enlarging."""
    from PIL import Image

    orig_h, orig_w = pre.shape[:2]
    shrinking = new_h < orig_h or new_w < orig_w
    # PIL takes integer RGBA; premultiplied floats are quantised to uint8.
    im = Image.fromarray(np.clip(pre, 0, 255).astype(np.uint8), mode="RGBA")
    resample = Image.BOX if shrinking else Image.NEAREST
    return np.asarray(im.resize((max(1, new_w), max(1, new_h)), resample), dtype=np.float64)


def _premultiply(rgba: np.ndarray) -> np.ndarray:
    out = rgba.astype(np.float64).copy()
    a = out[:, :, 3:4] / 255.0
    out[:, :, :3] = out[:, :, :3] * a
    return out


def _un_premultiply_floor(pre: np.ndarray, alpha_min: int = 13) -> np.ndarray:
    """Spec §7.2 straight restore: alpha>=13 -> C = clamp(C_pre*255/alpha); else alpha=0,RGB=0."""
    out = np.zeros_like(pre, dtype=np.float64)
    a = np.round(pre[:, :, 3]).clip(0, 255)
    keep = a >= alpha_min
    for c in range(3):
        out[:, :, c] = np.where(keep, np.clip(pre[:, :, c] * 255.0 / np.maximum(a, 1.0), 0, 255), 0.0)
    out[:, :, 3] = np.where(keep, a, 0.0)
    return np.round(out).astype(np.uint8)


def _rgba_height_loop_step(
    raw: np.ndarray,
    ref_height: int,
    palette_rgb: list[tuple[int, int, int]],
) -> tuple[np.ndarray | None, dict[str, Any]]:
    """One §7.2 correction pass: A0 fg -> premultiplied scale -> un-premultiply -> Stage A re-run."""
    from .pipeline import run_stage_a
    from .preprocess import step_a0

    a0 = step_a0(raw)
    ys, xs = np.nonzero(a0.fg)
    if ys.size == 0:
        return None, {"error": "empty_foreground"}
    y0, y1, x0, x1 = int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1
    crop = raw[y0:y1, x0:x1].copy()
    crop[~a0.fg[y0:y1, x0:x1]] = 0
    hgt = y1 - y0
    wdt = x1 - x0
    scale = ref_height / float(max(1, hgt))
    new_h = max(1, int(round(hgt * scale)))
    new_w = max(1, int(round(wdt * scale)))
    pre = _premultiply(crop)
    scaled = _resize_premultiplied(pre, new_w, new_h)
    straight = _un_premultiply_floor(scaled, 13)

    # bottom-center align onto a canvas of the source frame's size (grown if needed)
    H, W = raw.shape[:2]
    canvas_h = max(H, y1)
    canvas_w = max(W, x1)
    canvas = np.zeros((canvas_h, canvas_w, 4), dtype=np.uint8)
    dst_x = max(0, min(canvas_w - new_w, int(round((x0 + x1) / 2.0 - new_w / 2.0))))
    dst_y = max(0, y1 - new_h)
    canvas[dst_y:dst_y + new_h, dst_x:dst_x + new_w] = straight

    res = run_stage_a(canvas, palette_lock=palette_rgb)
    log = {
        "bbox": [x0, y0, x1, y1],
        "scale": round(float(scale), 4),
        "scaled_size": [new_w, new_h],
        "canvas_size": [canvas_w, canvas_h],
        "placed": [dst_x, dst_y],
        "stage_a_shape": list(res.idx.shape),
    }
    return res.idx, log


def correct_height(
    frame_idx: np.ndarray,
    ref_height: int,
    palette_hex: list[str],
    max_iters: int = 2,
    tol: int = 1,
    frames_raw: list[np.ndarray] | np.ndarray | None = None,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Height correction loop (§7.2, up to 2 passes); returns (final idx, log).

    With ``frames_raw`` the loop follows §7.2 for real: A0 foreground -> premultiplied
    BOX/NEAREST scale -> alpha>=13 un-premultiply -> bottom-center placement -> Stage A
    re-run with the palette locked. Without it (legacy callers) the logical index is
    resampled with nearest rows as before.
    """
    log: dict[str, Any] = {"attempts": [], "mode": "rgba" if frames_raw is not None else "logical_nearest"}
    cur = frame_idx
    palette_rgb: list[tuple[int, int, int]] = []
    for hx in palette_hex:
        hx = hx.lstrip("#")
        if len(hx) == 6:
            palette_rgb.append((int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)))
    raw = None
    if frames_raw is not None:
        raw = frames_raw[0] if isinstance(frames_raw, list) else frames_raw
    for it in range(max_iters):
        hgt = _height(cur)
        log["attempts"].append({"iter": it, "height": hgt, "ref": ref_height})
        if abs(hgt - ref_height) <= tol:
            log["ok"] = True
            return cur, log
        if raw is not None and palette_rgb:
            nxt, step_log = _rgba_height_loop_step(raw, ref_height, palette_rgb)
            log["attempts"][-1].update(step_log)
            if nxt is None:
                break
            cur = nxt
        elif raw is not None and not palette_rgb:
            log["attempts"][-1]["error"] = "no_palette_for_lock"
            break
        else:
            scale = ref_height / max(1, hgt)
            new_h = max(1, int(round(cur.shape[0] * scale)))
            ys = np.floor(np.arange(new_h) / scale).astype(int).clip(0, cur.shape[0] - 1)
            cur = cur[ys]
    log["ok"] = abs(_height(cur) - ref_height) <= tol
    return cur, log


# ---------------------------------------------------------------------------
# Packer (§8)
# ---------------------------------------------------------------------------

def pack_frames(
    frames: list[np.ndarray],
    padding: int = 2,
    margin: int = 1,
    extrude: int = 1,
    max_size: int = 4096,
) -> dict[str, Any]:
    """Row-major shelf packing; validates padding >= 2*extrude and margin >= extrude."""
    if padding < 2 * extrude or margin < extrude:
        raise ValueError("E_INPUT_INVALID_CONFIG: require padding >= 2*extrude and margin >= extrude")
    if not frames:
        return {"width": 0, "height": 0, "placements": [], "sheets": []}
    h = max(f.shape[0] for f in frames)
    w = max(f.shape[1] for f in frames)
    n = len(frames)
    # simple grid layout: ceil(sqrt(n)) columns
    cols = int(np.ceil(np.sqrt(n)))
    rows = int(np.ceil(n / cols))
    cw = w * (1 + extrude) + padding
    ch = h * (1 + extrude) + padding
    sheet_w = margin * 2 + cols * cw
    sheet_h = margin * 2 + rows * ch
    if sheet_w > max_size or sheet_h > max_size:
        # split into multiple sheets
        return _pack_multi(frames, padding, margin, extrude, max_size)
    placements = []
    for i in range(n):
        cx = i % cols
        cy = i // cols
        x = margin + cx * cw
        y = margin + cy * ch
        placements.append({"index": i, "x": x, "y": y, "w": w, "h": h})
    return {"width": sheet_w, "height": sheet_h, "placements": placements,
            "sheets": [{"index": 0, "width": sheet_w, "height": sheet_h, "frames": list(range(n))}]}


def _pack_multi(frames, padding, margin, extrude, max_size):
    sheets = []
    cur = []
    cur_w = 0
    placements = []
    idx = 0
    h = max(f.shape[0] for f in frames)
    w = max(f.shape[1] for f in frames)
    cw = w * (1 + extrude) + padding
    ch = h * (1 + extrude) + padding
    max_cols = max(1, (max_size - 2 * margin) // cw)
    max_rows = max(1, (max_size - 2 * margin) // ch)
    per_sheet = max_cols * max_rows
    for i in range(0, len(frames), per_sheet):
        chunk = list(range(i, min(i + per_sheet, len(frames))))
        cols = min(max_cols, len(chunk))
        rows = int(np.ceil(len(chunk) / cols))
        sw = margin * 2 + cols * cw
        sh = margin * 2 + rows * ch
        sheets.append({"index": len(sheets), "width": sw, "height": sh, "frames": chunk})
        for j, fi in enumerate(chunk):
            placements.append({"index": fi, "x": margin + (j % cols) * cw,
                               "y": margin + (j // cols) * ch, "w": w, "h": h, "sheet": len(sheets) - 1})
    return {"width": sheets[0]["width"], "height": sheets[0]["height"],
            "placements": placements, "sheets": sheets}


def aseprite_json(
    frames: list[np.ndarray],
    placements: list[dict[str, Any]],
    palette_hex: list[str],
    pivot: tuple[float, float] = (0.0, 0.0),
    source_size: tuple[int, int] | None = None,
    tag: str = "default",
    duration_ms: int = 100,
) -> dict[str, Any]:
    """Aseprite JSON array format with frames + meta.frameTags + slices.pivot."""
    if source_size is None:
        source_size = (frames[0].shape[1], frames[0].shape[0])
    out_frames = []
    for i, (f, p) in enumerate(zip(frames, placements)):
        out_frames.append({
            "filename": f"{tag}_{i:02d}",
            "frame": {"x": p["x"], "y": p["y"], "w": f.shape[1], "h": f.shape[0]},
            "duration": duration_ms,
            "trimmed": False,
        })
    return {
        "frames": out_frames,
        "meta": {
            "app": "GridLock",
            "format": "I8",
            "size": {"w": max((p["x"] + p["w"]) for p in placements) if placements else 0,
                     "h": max((p["y"] + p["h"]) for p in placements) if placements else 0},
            "frameTags": [{"name": tag, "from": 0, "to": max(0, len(frames) - 1), "direction": "forward"}],
            "slices": [{"name": "pivot", "keys": [
                {"frame": 0, "bounds": {"x": 0, "y": 0, "w": source_size[0], "h": source_size[1]},
                 "pivot": {"x": int(pivot[0]), "y": int(pivot[1])}}
            ]}],
        },
    }
