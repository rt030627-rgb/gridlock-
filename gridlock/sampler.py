"""Step A2 — cell sampling (§5.2).

Area-weighted attribution (with integer cell bounds this is simply the pixels of
each cell), alpha hysteresis, leader-fixed clustering with weighted median, and
minority-feature preservation.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .color_arr import rgb8_to_oklab_arr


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

    # Stream by cell row: only the current strip is converted to OKLab so a
    # 16MP input never holds a full H×W×3 float64 array (A-09 memory budget).
    for r in range(rows):
        y0, y1 = edges_y[r], edges_y[r + 1]
        y0c, y1c = max(0, y0), min(H, y1)
        if y1c <= y0c:
            continue
        strip_lab = rgb8_to_oklab_arr(rgba[y0c:y1c, :, :3])
        strip_a = rgba[y0c:y1c, :, 3].astype(np.float64) / 255.0
        strip_fg = fg[y0c:y1c]
        for c in range(cols):
            x0, x1 = edges_x[c], edges_x[c + 1]
            x0c, x1c = max(0, x0), min(W, x1)
            if x1c <= x0c:
                continue
            area = (x1 - x0) * (y1 - y0)
            w = strip_a[:, x0c:x1c] * strip_fg[:, x0c:x1c].astype(np.float64)
            ar[r, c] = float(w.sum() / max(1, area))
            wsum = float(w.sum())
            if wsum > 0:
                ok[r, c] = (strip_lab[:, x0c:x1c] * w[..., None]).sum(axis=(0, 1)) / wsum

    opaque = ar >= alpha_core
    # hysteresis: 0.35..0.5 promoted only when 8-connected to >=2 confirmed opaque
    boundary = (ar >= alpha_bg) & (ar < alpha_core)
    if boundary.any():
        for r, c in zip(*np.nonzero(boundary)):
            nb = 0
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    if dr == 0 and dc == 0:
                        continue
                    rr, cc = r + dr, c + dc
                    if 0 <= rr < rows and 0 <= cc < cols and opaque[rr, cc]:
                        nb += 1
            if nb >= 2:
                opaque[r, c] = True

    # leader-fixed clustering (bin 0.04) with weighted median
    cells = [(r, c) for r in range(rows) for c in range(cols) if opaque[r, c]]
    weights = {rc: max(1e-6, float(ar[rc])) for rc in cells}
    leader_assigned: dict[int, int] = {}
    leaders = sorted(cells, key=lambda rc: (-weights[rc], rc))
    centers = []
    cell_index = np.full((rows, cols), -1, dtype=int)
    for r, c in leaders:
        lab_c = ok[r, c]
        best = -1
        best_d = 999.0
        for i, ctr in enumerate(centers):
            d = float(np.sqrt(((lab_c - ctr) ** 2).sum()))
            if d < 0.04 and d < best_d:
                best, best_d = i, d
        if best < 0:
            centers.append(lab_c.copy())
            best = len(centers) - 1
        cell_index[r, c] = best

    centers = np.array(centers, dtype=np.float64)
    _seed_centers = centers.copy()
    for ci in range(len(centers)):
        idx = np.argwhere(cell_index == ci)
        if len(idx) == 0:
            continue
        ws = np.array([weights[(int(a), int(b))] for a, b in idx])
        labs = np.array([ok[int(a), int(b)] for a, b in idx])
        order = np.argsort(ws)[::-1]
        cw = np.cumsum(ws[order])
        half = cw[-1] / 2.0
        # weighted median via cumulative weight on sorted-by-weight (approximation of 50% point)
        # use per-component quantile weighted by weight:
        for comp in range(3):
            vals = labs[:, comp]
            o2 = np.argsort(vals)
            cw2 = np.cumsum(ws[o2]) / ws.sum()
            j = int(np.searchsorted(cw2, 0.5))
            centers[ci, comp] = vals[o2[min(j, len(vals) - 1)]]
    return CellSample(ok, ar, opaque, cell_index, len(centers), centers)
