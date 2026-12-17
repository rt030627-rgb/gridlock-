"""Step A2 — cell sampling (§5.2).

Area-weighted attribution (with integer cell bounds this is simply the pixels of
each cell), alpha hysteresis, leader-fixed clustering with weighted median, and
minority-feature preservation.

v0.2.5: the per-cell Python loop over columns is replaced by per-strip column
sums (`np.add.reduceat` over the cell edges) — the same accumulation the
original loop did, without the per-cell Python overhead.  A 16MP image still
streams one cell row at a time (A-09 memory budget).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .color_arr import rgb8_to_oklab_arr

# Small inputs use one 2-D prefix-sum pass (faster); larger inputs keep the
# A-09 streaming path so a 16MP image never holds a full H×W×3 float64 array.
_PREFIX_MAX_PIXELS = 1_000_000


@dataclass
class CellSample:
    ok: np.ndarray          # (rows, cols, 3) float64 OKLab representative
    alpha_ratio: np.ndarray # (rows, cols) float64
    opaque: np.ndarray      # (rows, cols) bool
    cell_index: np.ndarray  # (rows, cols) int (cluster id), -1 = unreached
    n_centers: int = 0
    centers: np.ndarray | None = None


def _cell_bounds(edges_x: list[int], edges_y: list[int]):
    for r in range(len(edges_y) - 1):
        for c in range(len(edges_x) - 1):
            yield r, c, edges_x[c], edges_x[c + 1], edges_y[r], edges_y[r + 1]


def _hysteresis_opaque(ar: np.ndarray, alpha_core: float, alpha_bg: float) -> np.ndarray:
    """Boundary cells (alpha_bg <= ar < alpha_core) become opaque when >=2 of
    their 8 neighbours are opaque (v0.8 §5.2)."""
    opaque = ar >= alpha_core
    boundary = (ar >= alpha_bg) & (ar < alpha_core)
    if not boundary.any():
        return opaque
    rows, cols = ar.shape
    padded = np.zeros((rows + 2, cols + 2), dtype=np.int8)
    padded[1:-1, 1:-1] = opaque
    nb = (padded[:-2, :-2] + padded[:-2, 1:-1] + padded[:-2, 2:]
          + padded[1:-1, :-2] + padded[1:-1, 2:]
          + padded[2:, :-2] + padded[2:, 1:-1] + padded[2:, 2:])
    opaque[boundary & (nb >= 2)] = True
    return opaque


def sample_cells(
    rgba: np.ndarray,
    fg: np.ndarray,
    edges_x: list[int],
    edges_y: list[int],
    alpha_core: float = 0.5,
    alpha_bg: float = 0.35,
) -> CellSample:
    rows = len(edges_y) - 1
    cols = len(edges_x) - 1
    H, W = rgba.shape[:2]
    ok = np.zeros((rows, cols, 3), dtype=np.float64)
    ar = np.zeros((rows, cols), dtype=np.float64)
    if rows <= 0 or cols <= 0:
        return CellSample(ok, ar, ar >= alpha_core,
                          np.full((rows, cols), -1, dtype=int), 0,
                          np.zeros((0, 3), dtype=np.float64))

    ex = np.asarray(edges_x, dtype=np.int64)
    ey = np.asarray(edges_y, dtype=np.int64)
    x0c = np.clip(ex[:-1], 0, W)
    x1c = np.clip(ex[1:], 0, W)
    y0c = np.clip(ey[:-1], 0, H)
    y1c = np.clip(ey[1:], 0, H)
    valid = x1c > x0c
    x_span = ex[1:] - ex[:-1]
    y_span = ey[1:] - ey[:-1]

    if H * W <= _PREFIX_MAX_PIXELS:
        # Small inputs: full-image 2-D prefix sums + rectangle lookups.
        lab = rgb8_to_oklab_arr(rgba[:, :, :3])
        wgt = rgba[:, :, 3].astype(np.float64) / 255.0 * fg.astype(np.float64)
        pw = np.zeros((H + 1, W + 1), dtype=np.float64)
        pw[1:, 1:] = np.cumsum(np.cumsum(wgt, axis=0), axis=1)
        pl = np.zeros((H + 1, W + 1, 3), dtype=np.float64)
        pl[1:, 1:] = np.cumsum(np.cumsum(lab * wgt[..., None], axis=0), axis=1)

        def _rect(P):
            return (P[y1c[:, None], x1c[None, :]] - P[y0c[:, None], x1c[None, :]]
                    - P[y1c[:, None], x0c[None, :]] + P[y0c[:, None], x0c[None, :]])

        rw = _rect(pw)
        rl = np.stack([_rect(pl[..., k]) for k in range(3)], axis=-1)
        area = np.outer(y_span, x_span).astype(np.float64)
        ar[:, :] = rw / np.maximum(1.0, area)
        nz = rw > 0
        ok[nz] = rl[nz] / rw[nz, None]
    else:
        # Large inputs: stream by cell row, only the current strip is converted
        # to OKLab so a 16MP input never holds a full H×W×3 float64 array
        # (A-09 memory budget).
        for r in range(rows):
            ry0, ry1 = int(ey[r]), int(ey[r + 1])
            sy0, sy1 = max(0, ry0), min(H, ry1)
            if sy1 <= sy0:
                continue
            strip_lab = rgb8_to_oklab_arr(rgba[sy0:sy1, :, :3])       # (sh, W, 3)
            strip_a = rgba[sy0:sy1, :, 3].astype(np.float64) / 255.0  # (sh, W)
            w = strip_a * fg[sy0:sy1].astype(np.float64)              # (sh, W)

            # column sums for this strip, then one reduceat over the cell edges
            col_w = w.sum(axis=0)                                     # (W,)
            col_lab = (strip_lab * w[..., None]).sum(axis=0)          # (W, 3)
            starts = np.where(valid, x0c, 0)
            if valid.all():
                seg_w = np.add.reduceat(col_w, starts)
                seg_lab = np.add.reduceat(col_lab, starts, axis=0)
            else:
                seg_w = np.array([col_w[a:b].sum() for a, b in zip(x0c, x1c)])
                seg_lab = np.array([col_lab[a:b].sum(axis=0) for a, b in zip(x0c, x1c)])
            seg_w = np.where(valid, seg_w, 0.0)
            area = (x_span * np.int64(ry1 - ry0)).astype(np.float64)
            ar[r, :] = seg_w / np.maximum(1.0, area)
            nz = seg_w > 0
            ok[r, nz] = seg_lab[nz] / seg_w[nz, None]

    opaque = _hysteresis_opaque(ar, alpha_core, alpha_bg)

    # leader-fixed clustering (bin 0.04) with weighted median
    cells = [(r, c) for r in range(rows) for c in range(cols) if opaque[r, c]]
    weights = {rc: max(1e-6, float(ar[rc])) for rc in cells}
    leaders = sorted(cells, key=lambda rc: (-weights[rc], rc))
    centers_list: list[np.ndarray] = []
    centers_arr = np.zeros((0, 3), dtype=np.float64)
    cell_index = np.full((rows, cols), -1, dtype=int)
    for r, c in leaders:
        lab_c = ok[r, c]
        best = -1
        if len(centers_list):
            d = np.sqrt(((centers_arr - lab_c) ** 2).sum(axis=1))
            j = int(np.argmin(d))
            if d[j] < 0.04:
                best = j
        if best < 0:
            centers_list.append(lab_c.copy())
            centers_arr = np.array(centers_list, dtype=np.float64)
            best = len(centers_list) - 1
        cell_index[r, c] = best

    centers = centers_arr.copy()
    if len(centers):
        rr, cc = np.nonzero(cell_index >= 0)
        cid = cell_index[rr, cc]
        wcell = np.maximum(1e-6, ar[rr, cc])
        labs = ok[rr, cc]
        for ci in range(len(centers)):
            m = cid == ci
            if not m.any():
                continue
            ws = wcell[m]
            lc = labs[m]
            for comp in range(3):
                vals = lc[:, comp]
                o2 = np.argsort(vals, kind="stable")
                cw2 = np.cumsum(ws[o2]) / ws.sum()
                j = int(np.searchsorted(cw2, 0.5))
                centers[ci, comp] = vals[o2[min(j, len(vals) - 1)]]
    return CellSample(ok, ar, opaque, cell_index, len(centers), centers)
