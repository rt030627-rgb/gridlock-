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
    # v0.5.5: per-cell OKLab variance + number of cells that adopted a minority
    # centroid under spec §5.2 (diagnostic record).
    var: np.ndarray | None = None
    minority_adopted: int = 0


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
    minority_ratio: tuple[float, float] | list[float] | None = None,
    minority_delta_e: float = 0.25,
) -> CellSample:
    rows = len(edges_y) - 1
    cols = len(edges_x) - 1
    H, W = rgba.shape[:2]
    ok = np.zeros((rows, cols, 3), dtype=np.float64)
    ar = np.zeros((rows, cols), dtype=np.float64)
    var = np.zeros((rows, cols), dtype=np.float64)
    if rows <= 0 or cols <= 0:
        return CellSample(ok, ar, ar >= alpha_core,
                          np.full((rows, cols), -1, dtype=int), 0,
                          np.zeros((0, 3), dtype=np.float64), var, 0)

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
        # v0.5.5: per-cell OKLab variance (E|lab|^2 - |mean|^2) for the
        # minority-feature gate — same prefix-sum pass, one extra plane.
        p2 = np.zeros((H + 1, W + 1), dtype=np.float64)
        p2[1:, 1:] = np.cumsum(np.cumsum(wgt * (lab ** 2).sum(-1), axis=0), axis=1)
        r2 = _rect(p2)
        area = np.outer(y_span, x_span).astype(np.float64)
        ar[:, :] = rw / np.maximum(1.0, area)
        nz = rw > 0
        ok[nz] = rl[nz] / rw[nz, None]
        long_var = np.zeros_like(var)
        second = np.zeros_like(var)
        second[nz] = r2[nz] / rw[nz]
        long_var[nz] = np.clip(second[nz] - (ok[nz] ** 2).sum(-1), 0.0, None)
        var[:, :] = long_var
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
            # v0.5.9: reduceat needs an intp index on 32-bit numpy (Pyodide/wasm32);
            # an int64 index raises TypeError there.
            starts = np.where(valid, x0c, 0).astype(np.intp)
            if valid.all():
                seg_w = np.add.reduceat(col_w, starts)
                seg_lab = np.add.reduceat(col_lab, starts, axis=0)
            else:
                seg_w = np.array([col_w[a:b].sum() for a, b in zip(x0c, x1c)])
                seg_lab = np.array([col_lab[a:b].sum(axis=0) for a, b in zip(x0c, x1c)])
            seg_w = np.where(valid, seg_w, 0.0)
            # v0.5.5: per-cell OKLab variance, same strip (no extra H×W array)
            col_lab2 = (w * (strip_lab ** 2).sum(-1)).sum(axis=0)
            if valid.all():
                seg_lab2 = np.add.reduceat(col_lab2, starts)
            else:
                seg_lab2 = np.array([col_lab2[a:b].sum() for a, b in zip(x0c, x1c)])
            seg_lab2 = np.where(valid, seg_lab2, 0.0)
            area = (x_span * np.int64(ry1 - ry0)).astype(np.float64)
            ar[r, :] = seg_w / np.maximum(1.0, area)
            nz = seg_w > 0
            ok[r, nz] = seg_lab[nz] / seg_w[nz, None]
            second = np.zeros(cols, dtype=np.float64)
            second[nz] = seg_lab2[nz] / seg_w[nz]
            var[r, nz] = np.clip(second[nz] - (ok[r, nz] ** 2).sum(-1), 0.0, None)

    opaque = _hysteresis_opaque(ar, alpha_core, alpha_bg)

    # v0.5.5: minority-feature preservation (spec §5.2).  Off unless the caller
    # passes minority_ratio, so the CLI default path stays bit-identical.
    minority_adopted = 0
    if minority_ratio is not None:
        try:
            r_lo, r_hi = float(minority_ratio[0]), float(minority_ratio[1])
        except Exception:  # noqa: BLE001 - bad param: ignore the feature
            r_lo, r_hi = 1.0, 0.0
        if r_hi > 0 and r_lo <= r_hi:
            if H * W <= _PREFIX_MAX_PIXELS:
                def _cell_px(_r, _c, _lab=lab, _wgt=wgt, _x0=x0c, _x1=x1c, _y0=y0c, _y1=y1c):
                    y0, y1, x0, x1 = int(_y0[_r]), int(_y1[_r]), int(_x0[_c]), int(_x1[_c])
                    if y1 <= y0 or x1 <= x0:
                        return None, None
                    return (_lab[y0:y1, x0:x1].reshape(-1, 3), _wgt[y0:y1, x0:x1].reshape(-1))

                minority_adopted = _minority_pass(
                    ok, var, opaque, r_lo, r_hi, minority_delta_e, _cell_px)
            else:
                def _cell_px(_r, _c, _rgba=rgba, _fg=fg, _x0=x0c, _x1=x1c, _y0=y0c, _y1=y1c,
                             _H=H, _W=W):
                    y0, y1 = max(0, int(_y0[_r])), min(_H, int(_y1[_r]))
                    x0, x1 = max(0, int(_x0[_c])), min(_W, int(_x1[_c]))
                    if y1 <= y0 or x1 <= x0:
                        return None, None
                    lab_c = rgb8_to_oklab_arr(_rgba[y0:y1, x0:x1, :3])
                    w_c = _rgba[y0:y1, x0:x1, 3].astype(np.float64) / 255.0 * _fg[y0:y1, x0:x1].astype(np.float64)
                    return lab_c.reshape(-1, 3), w_c.reshape(-1)

                minority_adopted = _minority_pass(
                    ok, var, opaque, r_lo, r_hi, minority_delta_e, _cell_px)

    # leader-fixed clustering (bin 0.04) with weighted median
    # v0.5.6: flat sorted order + growing center matrix instead of a Python
    # dict/sort and a centers_arr rebuild per new leader (31,644 cells).
    rr_o, cc_o = np.nonzero(opaque)
    _w = np.maximum(1e-6, ar[rr_o, cc_o])
    order = np.lexsort((cc_o, rr_o, -_w))
    centers_cap = np.zeros((256, 3), dtype=np.float64)
    centers_list: list[np.ndarray] = []
    n_centers = 0
    cell_index = np.full((rows, cols), -1, dtype=int)
    for oi in order:
        r = int(rr_o[oi]); c = int(cc_o[oi])
        lab_c = ok[r, c]
        best = -1
        if n_centers:
            d = np.sqrt(((centers_cap[:n_centers] - lab_c) ** 2).sum(axis=1))
            j = int(np.argmin(d))
            if d[j] < 0.04:
                best = j
        if best < 0:
            if n_centers == centers_cap.shape[0]:
                nxt = np.zeros((centers_cap.shape[0] * 2, 3), dtype=np.float64)
                nxt[:n_centers] = centers_cap
                centers_cap = nxt
            centers_cap[n_centers] = lab_c
            centers_list.append(lab_c.copy())
            best = n_centers
            n_centers += 1
        cell_index[r, c] = best
    centers_arr = centers_cap[:n_centers].copy()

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
    return CellSample(ok, ar, opaque, cell_index, len(centers), centers, var,
                      minority_adopted)


# --- v0.5.5: minority-feature preservation (spec §5.2) -----------------------
#
# "비중 15%~45%, 주 클러스터와 ΔE_OK >= 0.25, 8-이웃 중 1곳 이상에서
#  ΔE_OK < 0.08 유사 색 관측 시 채택(진단 기록)."
#
# The cell representative was the area-weighted mean only.  When a cell holds
# a small high-contrast feature (an eye pupil, a 1px highlight) the mean sits
# between the two colours and the feature is lost before A3 ever sees it.
_MINORITY_VAR_GATE = 0.004
_MINORITY_NEIGHBOUR_RADIUS = 0.08


def _two_means(ll: np.ndarray, ww: np.ndarray, iters: int = 12):
    """Weighted 2-means over the pixels of one cell.

    Initialised at the cell mean and the farthest pixel (deterministic, no
    RNG).  Returns (dominant centroid, minority centroid, minority weight
    ratio) where the heavier cluster is the dominant one.
    """
    tot = ww.sum()
    if tot <= 0:
        return None
    mu = (ll * ww[:, None]).sum(0) / tot
    d2 = ((ll - mu) ** 2).sum(1)
    c = np.array([mu, ll[int(np.argmax(d2))]], dtype=np.float64)
    lab = np.zeros(len(ll), dtype=int)
    for _ in range(iters):
        dd = ((ll[:, None, :] - c[None, :, :]) ** 2).sum(-1)
        new_lab = np.argmin(dd, axis=1)
        if np.array_equal(new_lab, lab) and _ > 0:
            break
        lab = new_lab
        for k in range(2):
            m = lab == k
            if m.any() and ww[m].sum() > 0:
                c[k] = (ll[m] * ww[m][:, None]).sum(0) / ww[m].sum()
    w0 = float(ww[lab == 0].sum())
    w1 = float(ww[lab == 1].sum())
    if w0 >= w1:
        return c[0], c[1], w1 / max(1e-12, w0 + w1)
    return c[1], c[0], w0 / max(1e-12, w0 + w1)


def _minority_pass(
    ok: np.ndarray,
    var: np.ndarray,
    opaque: np.ndarray,
    ratio_lo: float,
    ratio_hi: float,
    delta_e: float,
    cell_pixels,
) -> int:
    """Adopt the minority centroid as the cell representative where the spec
    §5.2 condition holds; returns how many cells were adopted.

    ``cell_pixels(r, c)`` returns (flat OKLab (n,3), flat weight (n,)) of one
    cell's pixels, or (None, None) when the cell is empty.  Neighbour tests compare the minority
    centroid with the pre-adoption representatives (``ok``), so the result is
    independent of scan order.
    """
    rows, cols = opaque.shape
    cand = opaque & (var > _MINORITY_VAR_GATE)
    if not cand.any():
        return 0
    means = ok.copy()
    adopted = 0
    rr, cc = np.nonzero(cand)
    for r, c in zip(rr, cc):
        ll, ww = cell_pixels(int(r), int(c))
        if ll is None or ww is None or ww.sum() <= 0 or len(ll) < 2:
            continue
        res = _two_means(ll, ww)
        if res is None:
            continue
        dom, mino, ratio = res
        if not (ratio_lo <= ratio <= ratio_hi):
            continue
        if float(np.sqrt(((mino - dom) ** 2).sum())) < delta_e:
            continue
        hit = False
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                if dr == 0 and dc == 0:
                    continue
                r2, c2 = int(r) + dr, int(c) + dc
                if 0 <= r2 < rows and 0 <= c2 < cols and opaque[r2, c2]:
                    if float(np.sqrt(((means[r2, c2] - mino) ** 2).sum())) < _MINORITY_NEIGHBOUR_RADIUS:
                        hit = True
                        break
            if hit:
                break
        if hit:
            ok[r, c] = mino
            adopted += 1
    return adopted
