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


def align_sheet_phase(frame_idx: np.ndarray, ref_idx: np.ndarray) -> tuple[int, int]:
    """Local phase DP: find integer (dx, dy) aligning frame_idx to ref_idx (min mismatches)."""
    best = (0, 0)
    best_cost = None
    h, w = ref_idx.shape
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            shifted = np.roll(np.roll(frame_idx, dy, axis=0), dx, axis=1)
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


def correct_height(
    frame_idx: np.ndarray,
    ref_height: int,
    palette_hex: list[str],
    max_iters: int = 2,
    tol: int = 1,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Attempt up to 2 correction loops; returns (final idx, log)."""
    log: dict[str, Any] = {"attempts": []}
    cur = frame_idx
    for it in range(max_iters):
        hgt = _height(cur)
        log["attempts"].append({"iter": it, "height": hgt, "ref": ref_height})
        if abs(hgt - ref_height) <= tol:
            log["ok"] = True
            return cur, log
        # nearest-neighbour row scaling to the reference height is not possible on
        # logical indices without the source RGBA — Stage A re-run handles it in the
        # full pipeline. Here we do a deterministic nearest resampling.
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
