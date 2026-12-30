"""GridLock 3.0 Step 5 — part identity across frames (spec §5).

The reference frame's part partition (``propose_parts``) is the template.  Every
other frame gets its labels by walking out from the reference, frame by frame:

1. **same position** — a part's region in the previous frame that is still
   opaque in this frame keeps its label; the overlap ratio decides confidence
   (>= ``OVERLAP_ACCEPT`` accepted, >= ``OVERLAP_REVIEW`` accepted but flagged
   for review, below that the part is not carried over);
2. **adjacency** — leftover opaque cells touching an assigned part grow into
   that part;
3. **colour family** — a leftover component with no adjacent part is matched to
   the part whose dominant colour is closest in OKLab (<= ``COLOUR_MATCH_DELTA_E``);
4. **new part** — a leftover component of at least ``min_part_px`` cells that
   matches nothing becomes a new part ``Part N (frame T+)``;
5. anything smaller stays in the **unknown** bucket (``UNKNOWN = -1``).

Nothing is finalised: the result is a proposal with ``tracks`` and ``review``
entries for the user to inspect (2.0 part editing tools apply unchanged).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np

from .anim_input import AnimError
from .color_arr import rgb8_to_oklab_arr
from .parts import propose_parts
from .topology import label_components

UNKNOWN = -1
OVERLAP_ACCEPT = 0.5
OVERLAP_REVIEW = 0.25
COLOUR_MATCH_DELTA_E = 0.08
MIN_PART_PX = 4


@dataclass
class AnimPartsResult:
    part_maps: list[np.ndarray]            # int32: 0 transparent, 1..k part id, -1 unknown
    names: list[str]                       # names[part_id - 1]
    tracks: list[dict[str, Any]] = field(default_factory=list)
    ref_frame: int = 0
    review: list[dict[str, Any]] = field(default_factory=list)
    unknown_px: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _palette_lab(palette_hex: Sequence[str]) -> np.ndarray:
    rgb = np.array([[int(h[i : i + 2], 16) for i in (1, 3, 5)] for h in palette_hex], dtype=np.uint8)
    return rgb8_to_oklab_arr(rgb)


def _dominant(idx: np.ndarray, mask: np.ndarray) -> int:
    vals = idx[mask]
    vals = vals[vals > 0]
    if vals.size == 0:
        return 0
    return int(np.bincount(vals).argmax())


def _adjacent_labels(comp: np.ndarray, new_map: np.ndarray) -> dict[int, int]:
    """How many boundary pixels each assigned label shares with this component."""
    grown = np.zeros_like(comp, dtype=bool)
    grown[1:, :] |= comp[:-1, :]
    grown[:-1, :] |= comp[1:, :]
    grown[:, 1:] |= comp[:, :-1]
    grown[:, :-1] |= comp[:, 1:]
    ring = grown & ~comp
    labels = new_map[ring]
    labels = labels[labels > 0]
    if labels.size == 0:
        return {}
    uniq, counts = np.unique(labels, return_counts=True)
    return {int(u): int(c) for u, c in zip(uniq, counts)}


def _propagate(
    prev_map: np.ndarray,
    prev_idx: np.ndarray,
    cur_idx: np.ndarray,
    palette_hex: Sequence[str],
    names: list[str],
    created_at: dict[int, int],
    review: list[dict[str, Any]],
    frame_t: int,
    *,
    overlap_accept: float,
    overlap_review: float,
    colour_match_delta_e: float,
    min_part_px: int,
) -> np.ndarray:
    cur_opaque = cur_idx > 0
    new_map = np.zeros(prev_map.shape, dtype=np.int32)
    pal_lab = _palette_lab(palette_hex)
    labels = [int(l) for l in np.unique(prev_map) if l > 0]
    dom: dict[int, int] = {}
    for p in labels:
        reg = prev_map == p
        if int(reg.sum()) == 0:
            continue
        dom[p] = _dominant(prev_idx, reg)
        ov = reg & cur_opaque
        n = int(reg.sum())
        m = int(ov.sum())
        ratio = (m / n) if n else 0.0
        if ratio >= overlap_accept:
            new_map[ov] = p
        elif ratio >= overlap_review:
            new_map[ov] = p
            review.append({"frame": int(frame_t), "part": int(p), "ratio": round(float(ratio), 3)})

    leftover = cur_opaque & (new_map == 0)
    if leftover.any():
        lab, ncomp = label_components(leftover, conn8=True)
        for c in range(1, ncomp + 1):
            comp = lab == c
            adj = _adjacent_labels(comp, new_map)
            if adj:
                # grow into the part it touches most (ties: lower id)
                best = max(adj.items(), key=lambda kv: (kv[1], -kv[0]))[0]
                new_map[comp] = best
                continue
            col = _dominant(cur_idx, comp)
            best_p, best_d = None, None
            if 0 < col <= len(pal_lab):
                for p, dcol in dom.items():
                    if not (0 < dcol <= len(pal_lab)):
                        continue
                    d = float(np.sqrt(((pal_lab[col - 1] - pal_lab[dcol - 1]) ** 2).sum()))
                    if best_d is None or d < best_d:
                        best_d, best_p = d, p
            if best_p is not None and best_d is not None and best_d <= colour_match_delta_e:
                new_map[comp] = best_p
            elif int(comp.sum()) >= min_part_px:
                new_id = len(names) + 1
                names.append(f"Part {new_id} (frame {frame_t}+)")
                created_at[new_id] = int(frame_t)
                new_map[comp] = new_id
            else:
                new_map[comp] = UNKNOWN
    return new_map


def track_parts(
    idx_frames: Sequence[np.ndarray],
    palette_hex: Sequence[str],
    *,
    ref_frame: int = 0,
    min_part_px: int = MIN_PART_PX,
    overlap_accept: float = OVERLAP_ACCEPT,
    overlap_review: float = OVERLAP_REVIEW,
    colour_match_delta_e: float = COLOUR_MATCH_DELTA_E,
    propose_kwargs: dict[str, Any] | None = None,
) -> AnimPartsResult:
    """Propagate the reference frame's parts across every frame (spec §5)."""
    frames = [np.asarray(a) for a in idx_frames]
    if not frames:
        raise AnimError("E_ANIM_NO_FRAMES", "no frames for part tracking", {"frames": 0})
    shape = frames[0].shape
    for i, a in enumerate(frames):
        if a.shape != shape:
            raise AnimError("E_ANIM_PART_TRACK", "frames have different shapes (align them first)",
                            {"frame_index": i, "shape": list(a.shape), "expected": list(shape)})
    n = len(frames)
    if not (0 <= int(ref_frame) < n):
        raise AnimError("E_ANIM_REF_FRAME", f"ref frame {ref_frame} is out of range (0..{n - 1})",
                        {"ref_frame": int(ref_frame), "frames": n})
    ref = int(ref_frame)
    if not (frames[ref] > 0).any():
        raise AnimError("E_ANIM_PART_TRACK", "reference frame has no opaque pixels",
                        {"frame_index": ref})
    prop = propose_parts(frames[ref], palette_hex, **(propose_kwargs or {}))
    ref_map = np.asarray(prop["part_map"], dtype=np.int32)
    k = int(ref_map.max()) if ref_map.size else 0
    names: list[str] = [f"Part {i}" for i in range(1, k + 1)]
    created_at: dict[int, int] = {}
    review: list[dict[str, Any]] = []

    maps: list[np.ndarray | None] = [None] * n
    maps[ref] = ref_map
    kw = dict(overlap_accept=float(overlap_accept), overlap_review=float(overlap_review),
              colour_match_delta_e=float(colour_match_delta_e), min_part_px=int(min_part_px))
    for t in range(ref + 1, n):
        maps[t] = _propagate(maps[t - 1], frames[t - 1], frames[t], palette_hex,
                             names, created_at, review, t, **kw)
    for t in range(ref - 1, -1, -1):
        maps[t] = _propagate(maps[t + 1], frames[t + 1], frames[t], palette_hex,
                             names, created_at, review, t, **kw)

    final_maps = [m if m is not None else np.zeros(shape, dtype=np.int32) for m in maps]
    unknown_px = [int((m == UNKNOWN).sum()) for m in final_maps]

    tracks: list[dict[str, Any]] = []
    for p in range(1, len(names) + 1):
        present = [t for t, m in enumerate(final_maps) if (m == p).any()]
        first = present[0] if present else None
        last = present[-1] if present else None
        # vanished frames: absent after the part's first appearance (to the end of the set)
        missing = [t for t in range(first, n) if t not in present] if present else []
        review_frames = sorted({int(r["frame"]) for r in review if int(r["part"]) == p})
        tracks.append({
            "id": p,
            "name": names[p - 1],
            "frames": present,
            "first_frame": first,
            "last_frame": last,
            "new_from": created_at.get(p),
            "missing": missing,
            "review_frames": review_frames,
        })

    warnings: list[str] = []
    for tr in tracks:
        if tr["new_from"] is not None:
            warnings.append(f"part {tr['id']}: new from frame {tr['new_from']}")
        if tr["missing"]:
            warnings.append(f"part {tr['id']}: missing in frames {tr['missing']}")
    for r in review:
        warnings.append(f"frame {r['frame']}: part {r['part']} needs review (overlap {r['ratio']})")
    if any(unknown_px):
        warnings.append(f"unknown cells: {sum(unknown_px)} across {sum(1 for u in unknown_px if u)} frame(s)")

    return AnimPartsResult(
        part_maps=final_maps,
        names=list(names),
        tracks=tracks,
        ref_frame=ref,
        review=review,
        unknown_px=unknown_px,
        warnings=warnings,
    )
