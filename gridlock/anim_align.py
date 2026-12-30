"""GridLock 3.0 Step 4 — baseline / canvas alignment (spec §4).

After Stage A has produced one 1× index grid per frame (already on the locked
pitch/phase), this module puts the frames on a common canvas:

* ``none``     — no shift; every frame is padded to the common (rows, cols).
                 GIF / sheet input already shares a canvas, so this is the
                 ``auto`` default for them.
* ``baseline`` — every grounded frame's lowest opaque row (feet) stands on one
                 ground line; the canvas is padded to the common height.
                 ``auto`` default for a frame folder.
* ``center``   — horizontal bounding-box centre aligned, then baseline.

Frames listed in ``airborne`` (jumps, dashes) are excluded from the baseline
computation and are never shifted.  The result carries the meta the sheet
writer records: ``baseline_aligned``, ``baseline``, ``baseline_shifts``,
``airborne``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

import numpy as np

from .anim_input import AnimError

ALIGN_MODES = ("auto", "baseline", "none", "center")


def resolve_align_mode(mode: str | None, source_kind: str) -> str:
    """``auto`` → none for GIF/APNG/WebP/sheet (shared canvas), baseline for a folder."""
    m = (mode or "auto").strip().lower()
    if m not in ALIGN_MODES:
        raise AnimError("E_ANIM_ALIGN",
                        f"align mode must be auto, baseline, none or center (got {mode!r})",
                        {"align": str(mode)})
    if m != "auto":
        return m
    return "none" if source_kind in ("gif", "apng", "webp", "sheet") else "baseline"


def parse_airborne(text: str | Iterable[int] | None) -> list[int]:
    """``"3,4"`` or ``[3, 4]`` → sorted unique frame indices."""
    if text is None:
        return []
    if isinstance(text, str):
        parts = [p.strip() for p in text.split(",") if p.strip() != ""]
        try:
            vals = [int(p) for p in parts]
        except ValueError:
            raise AnimError("E_ANIM_ALIGN", f"bad --airborne value: {text!r} (use comma indices, e.g. 3,4)",
                            {"airborne": str(text)})
    else:
        vals = [int(v) for v in text]
    return sorted(set(int(v) for v in vals))


@dataclass
class AlignResult:
    idx: list[np.ndarray]                 # aligned per frame, common (rows, cols)
    shifts: list[int]                     # vertical shift in cells per frame
    shifts_x: list[int]                   # horizontal shift in cells per frame (center mode)
    baseline: int | None                  # ground line row index + 1 (cells)
    mode: str                             # applied mode: baseline | none | center
    airborne: list[int] = field(default_factory=list)
    canvas: tuple[int, int] = (0, 0)      # (rows, cols)
    warnings: list[str] = field(default_factory=list)

    def meta(self) -> dict[str, Any]:
        """The sheet.json fields (spec §4)."""
        if self.mode == "none" and not any(self.shifts) and not any(self.shifts_x):
            return {"align": self.mode, "airborne": list(self.airborne)}
        out: dict[str, Any] = {"align": self.mode, "airborne": list(self.airborne)}
        if self.baseline is not None:
            out["baseline_aligned"] = True
            out["baseline"] = int(self.baseline)
            out["baseline_shifts"] = [int(s) for s in self.shifts]
        if any(self.shifts_x):
            out["center_shifts"] = [int(s) for s in self.shifts_x]
        return out


def _ground(a: np.ndarray) -> int:
    ys = np.nonzero(a.any(axis=1))[0]
    return int(ys.max() + 1) if ys.size else 0


def _bbox_center_x(a: np.ndarray) -> float | None:
    xs = np.nonzero(a.any(axis=0))[0]
    if xs.size == 0:
        return None
    return (float(xs.min()) + float(xs.max()) + 1.0) / 2.0


def _pad(a: np.ndarray, rows: int, cols: int, dy: int, dx: int) -> np.ndarray:
    out = np.zeros((rows, cols), dtype=a.dtype)
    h, w = a.shape
    y0, x0 = int(dy), int(dx)
    y1, x1 = min(rows, y0 + h), min(cols, x0 + w)
    if y1 > y0 and x1 > x0 and y0 >= 0 and x0 >= 0:
        out[y0:y1, x0:x1] = a[: y1 - y0, : x1 - x0]
    return out


def align_frames(
    idx_frames: list[np.ndarray],
    mode: str = "auto",
    *,
    source_kind: str = "gif",
    airborne: str | Iterable[int] | None = None,
    n_frames: int | None = None,
) -> AlignResult:
    """Align per-frame 1× index grids (spec §4)."""
    n = len(idx_frames) if n_frames is None else int(n_frames)
    if len(idx_frames) == 0:
        raise AnimError("E_ANIM_NO_FRAMES", "no frames to align", {"frames": 0})
    if len(idx_frames) != n:
        raise AnimError("E_ANIM_ALIGN", "frame count does not match the animation",
                        {"frames": len(idx_frames), "expected": n})
    applied = resolve_align_mode(mode, source_kind)
    air = parse_airborne(airborne)
    for i in air:
        if not (0 <= i < len(idx_frames)):
            raise AnimError("E_ANIM_ALIGN", f"--airborne frame {i} is out of range (0..{len(idx_frames) - 1})",
                            {"frame_index": i, "frames": len(idx_frames)})
    air_set = set(air)
    h_max = max(int(a.shape[0]) for a in idx_frames)
    w_max = max(int(a.shape[1]) for a in idx_frames)

    if applied == "none":
        rows, cols = h_max, w_max
        out = [_pad(a, rows, cols, 0, 0) for a in idx_frames]
        return AlignResult(idx=out, shifts=[0] * len(out), shifts_x=[0] * len(out),
                           baseline=None, mode="none", airborne=air, canvas=(rows, cols))

    # baseline (and center = horizontal centre + baseline)
    grounds = [0 if i in air_set else _ground(a) for i, a in enumerate(idx_frames)]
    baseline = max(grounds) if grounds else 0
    shifts = [0 if (i in air_set or g == 0) else int(baseline - g)
              for i, g in enumerate(grounds)]
    shifts_x = [0] * len(idx_frames)
    if applied == "center":
        centres = [_bbox_center_x(a) for a in idx_frames]
        valid = [c for i, c in enumerate(centres) if c is not None and i not in air_set]
        if valid:
            target = float(w_max) / 2.0
            for i, c in enumerate(centres):
                if c is None or i in air_set:
                    continue
                shifts_x[i] = int(round(target - c))
            left = min(0, min(sx for sx in shifts_x))
            right = max(w_max, max(sx + int(a.shape[1]) for sx, a in zip(shifts_x, idx_frames)))
            cols = int(right - left)
            if left != 0:
                shifts_x = [sx - left for sx in shifts_x]
        else:
            cols = w_max
    else:
        cols = w_max
    rows = max([baseline] + [s + int(a.shape[0]) for s, a in zip(shifts, idx_frames)])
    out = [_pad(a, rows, cols, s, sx) for a, s, sx in zip(idx_frames, shifts, shifts_x)]
    return AlignResult(idx=out, shifts=[int(s) for s in shifts],
                       shifts_x=[int(s) for s in shifts_x], baseline=int(baseline),
                       mode=applied, airborne=air, canvas=(int(rows), int(cols)))
