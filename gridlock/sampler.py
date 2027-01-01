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

                minority_adopted = _minority_pass_batch(
                    ok, var, opaque, r_lo, r_hi, minority_delta_e,
                    rgba, fg, x0c, x1c, y0c, y1c, _cell_px)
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

                minority_adopted = _minority_pass_batch(
                    ok, var, opaque, r_lo, r_hi, minority_delta_e,
                    rgba, fg, x0c, x1c, y0c, y1c, _cell_px)

    # leader-fixed clustering (bin 0.04) with weighted median
    # v0.5.6: flat sorted order + growing center matrix instead of a Python
    # dict/sort and a centers_arr rebuild per new leader (31,644 cells).
    rr_o, cc_o = np.nonzero(opaque)
    _w = np.maximum(1e-6, ar[rr_o, cc_o])
    order = np.lexsort((cc_o, rr_o, -_w))
    cell_index, centers_arr = _leader_cluster(ok, rr_o, cc_o, order, rows, cols)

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


def _leader_cluster(ok: np.ndarray, rr_o: np.ndarray, cc_o: np.ndarray, order: np.ndarray,
                    rows: int, cols: int) -> tuple[np.ndarray, np.ndarray]:
    """Leader-fixed clustering (bin 0.04): returns (cell_index, centers).

    v2.0 Step 3: while the centre count is small the sequential loop is
    evaluated in chunks with NumPy.  A cell whose distance to every existing
    centre is >= 0.04 opens a new centre and the rows after it are
    re-evaluated against the enlarged centre set, so the decisions and the
    cell->centre order are the same as the per-cell loop (same lexsort order,
    same 0.04 test, same argmin ties).

    v2.5 speed pass: the per-cell fallback loop (a noisy dense grid opened 681
    centres and spent ~6 s calling np.sqrt over the whole centre set for each
    of 213k cells) is replaced by an incremental sweep.  Each remaining cell
    keeps its nearest-centre distance (``dmin``) and centre index (``arg``);
    when a cell opens a new centre, only that new centre's column is evaluated
    for the remaining cells and a strictly smaller distance replaces the old
    one (a tie keeps the lower centre index, like np.argmin).  Same order, same
    0.04 test, same ties — the cell->centre map is bit-identical.
    """
    centers_cap = np.zeros((256, 3), dtype=np.float64)
    cell_index = np.full((rows, cols), -1, dtype=int)
    flat_idx = cell_index.reshape(-1)
    pts_ord = ok[rr_o[order], cc_o[order]]                # (N, 3) processing order
    cells_ord = rr_o[order].astype(np.int64) * cols + cc_o[order].astype(np.int64)
    n_pts_total = len(order)
    if n_pts_total == 0:
        return cell_index, centers_cap[:0].copy()

    centers_cap[0] = pts_ord[0]
    flat_idx[cells_ord[0]] = 0
    n_centers = 1
    if n_pts_total > 1:
        tail = pts_ord[1:]
        dmin = np.sqrt(((tail - centers_cap[0]) ** 2).sum(axis=1))
        arg = np.zeros(tail.shape[0], dtype=np.int64)
        n_tail = tail.shape[0]
        pos = 0
        while pos < n_tail:
            bad = np.flatnonzero(dmin[pos:] >= 0.04)
            if bad.size == 0:
                flat_idx[cells_ord[1 + pos:]] = arg[pos:]
                break
            k = pos + int(bad[0])
            if k > pos:
                flat_idx[cells_ord[1 + pos:1 + k]] = arg[pos:k]
            if n_centers == centers_cap.shape[0]:
                nxt = np.zeros((centers_cap.shape[0] * 2, 3), dtype=np.float64)
                nxt[:n_centers] = centers_cap
                centers_cap = nxt
            centers_cap[n_centers] = tail[k]
            flat_idx[cells_ord[1 + k]] = n_centers
            rest = tail[k + 1:]
            if rest.shape[0]:
                # v2.5 speed pass: distance >= |dL| in OKLab, so a point whose
                # L differs by >= 0.04 cannot be within 0.04 of the new centre
                # and cannot lower a dmin that is already < 0.04.  Points with
                # dmin >= 0.04 keep opening a centre either way (a skipped
                # distance is still >= 0.04).  Only the |dL| < 0.04 candidates
                # get the exact 3-D distance — same decisions, same argmin.
                dl = np.abs(rest[:, 0] - centers_cap[n_centers, 0])
                ci = np.flatnonzero(dl < 0.04)
                if ci.size:
                    dj = np.sqrt(((rest[ci] - centers_cap[n_centers]) ** 2).sum(axis=1))
                    base = k + 1
                    better = dj < dmin[base + ci]
                    if better.any():
                        upd = ci[better]
                        dmin[base + upd] = dj[better]
                        arg[base + upd] = n_centers
            n_centers += 1
            pos = k + 1
    return cell_index, centers_cap[:n_centers].copy()


# --- v0.5.5: minority-feature preservation (spec §5.2) -----------------------
#
# "비중 15%~45%, 주 클러스터와 ΔE_OK >= 0.25, 8-이웃 중 1곳 이상에서
#  ΔE_OK < 0.08 유사 색 관측 시 채택(진단 기록)."
#
# The cell representative was the area-weighted mean only.  When a cell holds
# a small high-contrast feature (an eye pupil, a 1px highlight) the mean sits
# between the two colours and the feature is lost before A3 ever sees it.
# 2027-01-01: the vectorised 2-means path also covers large cells (up to
# _BATCH_MAX_PATCH pixels, e.g. 10x10 cells of a 2048 px photo) in chunks of
# about _BATCH_PIXEL_BUDGET pixels, so the scalar fallback is rare.  Same
# arithmetic per cell -> bit-identical results (checked on the dragon).
_BATCH_MAX_PATCH = 1024
_BATCH_PIXEL_BUDGET = 200_000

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


def _two_centre_labels(ll: np.ndarray, c: np.ndarray) -> np.ndarray:
    """argmin of the squared distance to two centres, batched over cells.

    2027-01-01: dot-product form |l|^2 - 2 l.c + |c|^2 (matmul, no (B,n,2,3)
    broadcast array) with an exact broadcast re-check wherever the two scores
    are within 1e-9, so the label is the same as
    ``((ll - c[:, None]) ** 2).sum(-1).argmin(-1)`` (ties pick centre 0).
    """
    l2 = (ll * ll).sum(-1)
    c2 = (c * c).sum(-1)
    dc = np.matmul(ll, c.transpose(0, 2, 1))
    dd = l2[:, :, None] - 2.0 * dc + c2[:, None, :]
    lab = np.argmin(dd, axis=-1)
    if dd.shape[-1] == 2:
        amb = np.abs(dd[:, :, 0] - dd[:, :, 1]) <= 1e-9
        if amb.any():
            bi, ni = np.nonzero(amb)
            ex = ((ll[bi, ni][:, None, :] - c[bi]) ** 2).sum(axis=-1)
            lab[bi, ni] = np.argmin(ex, axis=-1)
    return lab


def _minority_pass_batch(
    ok: np.ndarray,
    var: np.ndarray,
    opaque: np.ndarray,
    ratio_lo: float,
    ratio_hi: float,
    delta_e: float,
    rgba: np.ndarray,
    fg: np.ndarray,
    x0c: np.ndarray,
    x1c: np.ndarray,
    y0c: np.ndarray,
    y1c: np.ndarray,
    cell_pixels,
    max_patch: int = _BATCH_MAX_PATCH,
) -> int:
    """v2.0 Step 3: ``_minority_pass`` with the per-cell 2-means evaluated in
    batches over cells of the same pixel patch size.

    Same arithmetic per cell as ``_two_means`` (the batch loop runs the same
    operations row-wise with the same convergence break), same candidate list
    in raster order, same neighbour test against the pre-adoption snapshot
    ``ok``.  Measured bit-identical on the noisy 1344x756 snap workload
    (adopted 11841 both, ok maxdiff 0); 21.8 s -> 8.0 s.  Cells with a patch
    larger than ``max_patch`` pixels (or an empty patch) fall back to the
    scalar ``_two_means`` path.
    """
    rows, cols = opaque.shape
    cand = opaque & (var > _MINORITY_VAR_GATE)
    if not cand.any():
        return 0
    means = ok.copy()
    adopted = 0
    rr, cc = np.nonzero(cand)
    hs = (y1c[rr] - y0c[rr]).astype(np.int64)
    ws = (x1c[cc] - x0c[cc]).astype(np.int64)
    key = hs * np.int64(100000) + ws

    def _scalar(r: int, c: int) -> None:
        nonlocal adopted
        ll, ww = cell_pixels(r, c)
        if ll is None or ww is None or ww.sum() <= 0 or len(ll) < 2:
            return
        res = _two_means(ll, ww)
        if res is None:
            return
        dom, mino, ratio = res
        if not (ratio_lo <= ratio <= ratio_hi):
            return
        if float(np.sqrt(((mino - dom) ** 2).sum())) < delta_e:
            return
        hit = False
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                if dr == 0 and dc == 0:
                    continue
                r2, c2 = r + dr, c + dc
                if 0 <= r2 < rows and 0 <= c2 < cols and opaque[r2, c2]:
                    if float(np.sqrt(((means[r2, c2] - mino) ** 2).sum())) < _MINORITY_NEIGHBOUR_RADIUS:
                        hit = True
                        break
            if hit:
                break
        if hit:
            ok[r, c] = mino
            adopted += 1

    for k in np.unique(key):
        sel = np.flatnonzero(key == k)
        hh = int(hs[sel[0]]); ww_ = int(ws[sel[0]])
        if hh <= 0 or ww_ <= 0:
            continue
        n = hh * ww_
        if n < 2:
            continue
        if n > max_patch:
            for i in sel:
                _scalar(int(rr[i]), int(cc[i]))
            continue
        r_all = rr[sel]; c_all = cc[sel]
        step = max(1, _BATCH_PIXEL_BUDGET // n)
        for s0 in range(0, len(sel), step):
            r_sel = r_all[s0:s0 + step]
            c_sel = c_all[s0:s0 + step]
            ys = y0c[r_sel][:, None] + np.arange(hh)[None, :]
            xs = x0c[c_sel][:, None] + np.arange(ww_)[None, :]
            Y = np.broadcast_to(ys[:, :, None], (len(r_sel), hh, ww_))
            X = np.broadcast_to(xs[:, None, :], (len(r_sel), hh, ww_))
            ll = rgb8_to_oklab_arr(rgba[Y, X, :3]).reshape(len(r_sel), n, 3)
            wwv = (rgba[Y, X, 3].astype(np.float64) / 255.0
                   * fg[Y, X].astype(np.float64)).reshape(len(r_sel), n)
            tot = wwv.sum(axis=1)
            valid = tot > 0
            B = len(r_sel)
            mu = (ll * wwv[:, :, None]).sum(axis=1) / np.where(valid, tot, 1.0)[:, None]
            d2 = ((ll - mu[:, None, :]) ** 2).sum(axis=2)
            far = np.argmax(d2, axis=1)
            c = np.stack([mu, ll[np.arange(B), far]], axis=1)
            labl = np.zeros((B, n), dtype=np.int64)
            # v2.5 speed pass: only the cells that have not converged are evaluated
            # in each iteration (the old loop re-evaluated the full batch for all 12
            # iterations — 53k cells x 16 px on a 336x189 grid).  A converged cell
            # keeps its labels and centroids, so the result is bit-identical.
            act = np.flatnonzero(valid)
            for it in range(12):
                if act.size == 0:
                    break
                la = ll[act]
                wa = wwv[act]
                ca = c[act]
                new_lab = _two_centre_labels(la, ca)
                old_lab = labl[act]
                conv = np.all(new_lab == old_lab, axis=1) & (it > 0)
                upd = ~conv
                if upd.any():
                    ui = np.flatnonzero(upd)
                    la_u = la[ui]
                    wa_u = wa[ui]
                    lab_u = new_lab[ui]
                    ca_u = ca[ui].copy()
                    for kk in range(2):
                        m = (lab_u == kk)
                        wsum = (wa_u * m).sum(axis=1)
                        good = m.any(axis=1) & (wsum > 0)
                        num = (la_u * (wa_u * m)[:, :, None]).sum(axis=1)
                        ca_u[:, kk] = np.where(good[:, None],
                                               num / np.where(good, wsum, 1.0)[:, None], ca_u[:, kk])
                    c[act[ui]] = ca_u
                    labl[act[ui]] = lab_u
                act = act[upd]
            w0 = (wwv * (labl == 0)).sum(axis=1)
            w1 = (wwv * (labl == 1)).sum(axis=1)
            dom = np.where((w0 >= w1)[:, None], c[:, 0], c[:, 1])
            mino = np.where((w0 >= w1)[:, None], c[:, 1], c[:, 0])
            denom = np.maximum(1e-12, w0 + w1)
            ratio = np.where(w0 >= w1, w1 / denom, w0 / denom)
            de = np.sqrt(((mino - dom) ** 2).sum(axis=1))
            okc = valid & (ratio >= ratio_lo) & (ratio <= ratio_hi) & (de >= delta_e)
            # v2.5 speed pass: the neighbour test is evaluated for every candidate
            # at once (8 offset passes) instead of one Python loop + up to 8 tiny
            # numpy sums per cell (316k sum calls, 1.7 s on a 336x189 grid).  The
            # test reads the pre-adoption snapshot ``means`` only, so the result
            # does not depend on the order cells are adopted.
            sel_ok = np.flatnonzero(okc)
            if sel_ok.size:
                rs = r_sel[sel_ok]
                cs = c_sel[sel_ok]
                mis = mino[sel_ok]
                hit = np.zeros(sel_ok.size, dtype=bool)
                for dr in (-1, 0, 1):
                    for dc in (-1, 0, 1):
                        if dr == 0 and dc == 0:
                            continue
                        r2 = rs + dr
                        c2 = cs + dc
                        inb = (r2 >= 0) & (r2 < rows) & (c2 >= 0) & (c2 < cols)
                        if not inb.any():
                            continue
                        r2c = np.clip(r2, 0, rows - 1)
                        c2c = np.clip(c2, 0, cols - 1)
                        test = inb & opaque[r2c, c2c] & ~hit
                        if not test.any():
                            continue
                        ti = np.flatnonzero(test)
                        d = np.sqrt(((means[r2c[ti], c2c[ti]] - mis[ti]) ** 2).sum(axis=1))
                        hit[ti[d < _MINORITY_NEIGHBOUR_RADIUS]] = True
                for i in sel_ok[hit]:
                    ok[int(r_sel[i]), int(c_sel[i])] = mino[i]
                adopted += int(hit.sum())
    return adopted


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


# --- v0.6.5: mixed-pixel-size (mixel) diagnostic ------------------------------
# Purely diagnostic: never changes a single output pixel (golden stays 0 diff).
#
# A "mixel" cell is a foreground cell that two distinct colours split roughly
# half-and-half — the signature of a sprite whose pixels come in two sizes (or
# of a grid that is slightly off).
#
# v0.6.5 re-calibration (real-machine fix): on real AI sprites at pitch 3 a
# 1 px outline or colour border that crosses a cell leaves 33-44 % of the cell
# in the neighbour's colour.  Those cells are NOT mixels — they are ordinary
# outline cells, and counting them gave 14-23 % false positives on clean
# sprites.  A cell now counts only when it is
#   * interior  — all four orthogonal neighbour cells are foreground (an edge
#                 cell always has a legitimate two-colour boundary), and
#   * unexplained — its minority colour is not simply the dominant colour of
#                 one of those four neighbours (a border cell is explained by
#                 the neighbour it touches; a mixed-pixel cell is not), or
#   * complex  — its two colours alternate inside the cell (the per-pixel
#                 label map has at least h+w transitions, i.e. the pattern is
#                 not a single straight cut).
# Genuine half-pitch / mixed-size cells keep their alternating pattern and
# their unexplained minority, so they still trigger the warning.

MIXEL_RATIO_MIN = 0.30      # minority share must be >= 30 % of the cell
MIXEL_DELTA_E = 0.08        # the two colours must actually differ (OKLab)
MIXEL_VAR_GATE = 0.004      # same variance gate as the minority pass
MIXEL_NEIGH_TOL = 0.10      # OKLab distance that explains a minority colour
# v0.6.5 (2nd recalibration): a smooth colour gradient across one cell also
# splits it ~50/50 between two centroids, so ratio alone still fired on soft
# food/illustration shading at large pitch (21 px -> 22 %).  A real mixed-pixel
# cell is two *flat* sub-colours: its pixels sit tight around the two centroids.
# ``within`` = weighted mean distance to the assigned centroid divided by the
# centroid separation.  Flat mixel cells: ~0.0-0.15; smooth gradients: ~0.25-0.40.
MIXEL_WITHIN_MAX = 0.20
MIXEL_WARN_RATIO = 0.05     # warn when >= 5 % of foreground cells are mixed
MIXEL_WARN_CELLS = 8        # ... and at least 8 such cells exist
_MIXEL_MAX_CELLS = 40000    # deterministic subsample cap for huge photos


def _mixel_cell_mean(rgba: np.ndarray, fg: np.ndarray,
                     y0: int, y1: int, x0: int, x1: int) -> np.ndarray | None:
    """Weighted OKLab mean colour of one cell (None when it has no weight)."""
    cell = rgba[y0:y1, x0:x1]
    ww = (cell[:, :, 3].astype(np.float64) / 255.0
          * fg[y0:y1, x0:x1].astype(np.float64)).reshape(-1)
    tot = float(ww.sum())
    if tot <= 0.0:
        return None
    ll = rgb8_to_oklab_arr(cell[:, :, :3].reshape(-1, 3))
    return (ll * ww[:, None]).sum(0) / tot


def _mixel_scan(rgba: np.ndarray, fg: np.ndarray,
                x0c: np.ndarray, x1c: np.ndarray, y0c: np.ndarray, y1c: np.ndarray,
                opaque: np.ndarray, var: np.ndarray,
                ratio_min: float = MIXEL_RATIO_MIN,
                delta_e: float = MIXEL_DELTA_E,
                max_cells: int = _MIXEL_MAX_CELLS,
                neigh_tol: float = MIXEL_NEIGH_TOL,
                within_max: float = MIXEL_WITHIN_MAX,
                max_patch: int = _BATCH_MAX_PATCH) -> dict:
    """Count interior foreground cells that two colours split without a border reason."""
    rows, cols = opaque.shape
    fg_cells = int(opaque.sum())
    cand = opaque & (var > MIXEL_VAR_GATE)
    rr, cc = np.nonzero(cand)
    total_cand = int(len(rr))
    if total_cand == 0:
        return {"mixed_cells": 0, "fg_cells": fg_cells, "ratio": 0.0, "sampled": False}
    scale = 1.0
    if total_cand > max_cells:
        stride = int(np.ceil(total_cand / float(max_cells)))
        rr, cc = rr[::stride], cc[::stride]
        scale = float(total_cand) / float(len(rr))
    # interior = all four orthogonal neighbour cells are foreground
    interior = np.zeros(len(rr), dtype=bool)
    if rows >= 3 and cols >= 3:
        ok = (rr > 0) & (cc > 0) & (rr < rows - 1) & (cc < cols - 1)
        rr_s = np.clip(rr, 1, max(1, rows - 2))
        cc_s = np.clip(cc, 1, max(1, cols - 2))
        ok &= (opaque[rr_s - 1, cc_s] & opaque[rr_s + 1, cc_s]
               & opaque[rr_s, cc_s - 1] & opaque[rr_s, cc_s + 1])
        interior = ok
    hs = (y1c[rr] - y0c[rr]).astype(np.int64)
    ws = (x1c[cc] - x0c[cc]).astype(np.int64)
    key = hs * np.int64(100000) + ws
    mixed = 0
    for k in np.unique(key):
        sel = np.flatnonzero(key == k)
        hh = int(hs[sel[0]]); ww_ = int(ws[sel[0]])
        if hh <= 0 or ww_ <= 0:
            continue
        n = hh * ww_
        if n < 4:
            continue
        if n > max_patch:
            # large patch: scalar 2-means per cell (rare)
            for i in sel:
                y0 = int(y0c[rr[i]]); y1 = int(y1c[rr[i]])
                x0 = int(x0c[cc[i]]); x1 = int(x1c[cc[i]])
                ll = rgb8_to_oklab_arr(rgba[y0:y1, x0:x1, :3]).reshape(-1, 3)
                wwv = (rgba[y0:y1, x0:x1, 3].astype(np.float64) / 255.0
                       * fg[y0:y1, x0:x1].astype(np.float64)).reshape(-1)
                res = _two_means(ll, wwv)
                if res is None:
                    continue
                dom, mino, ratio = res
                de_ = float(np.sqrt(((mino - dom) ** 2).sum()))
                if ratio < ratio_min or de_ < delta_e:
                    continue
                if not interior[i]:
                    continue
                d0_ = np.sqrt(((ll - dom) ** 2).sum(axis=1))
                d1_ = np.sqrt(((ll - mino) ** 2).sum(axis=1))
                resid_ = np.where(d1_ < d0_, d1_, d0_)
                wd_ = float((wwv * resid_).sum() / max(1e-12, wwv.sum())) / max(1e-12, de_)
                if wd_ > within_max:
                    continue
                # complex test needs the per-pixel labels
                labl = _mixel_labels(ll, wwv, dom, mino)
                if labl is None:
                    continue
                l3 = labl.reshape(hh, ww_)
                tr = int((l3[:-1, :] != l3[1:, :]).sum()) + int((l3[:, :-1] != l3[:, 1:]).sum())
                if tr >= hh + ww_:
                    mixed += 1
                    continue
                if not _mixel_neigh_explains(rgba, fg, opaque, rr[i], cc[i], mino,
                                             y0c, y1c, x0c, x1c, neigh_tol):
                    mixed += 1
            continue
        r_all = rr[sel]; c_all = cc[sel]
        step = max(1, _BATCH_PIXEL_BUDGET // n)
        for s0 in range(0, len(sel), step):
            r_sel = r_all[s0:s0 + step]
            c_sel = c_all[s0:s0 + step]
            sel_c = sel[s0:s0 + step]
            ys = y0c[r_sel][:, None] + np.arange(hh)[None, :]
            xs = x0c[c_sel][:, None] + np.arange(ww_)[None, :]
            Y = np.broadcast_to(ys[:, :, None], (len(r_sel), hh, ww_))
            X = np.broadcast_to(xs[:, None, :], (len(r_sel), hh, ww_))
            ll = rgb8_to_oklab_arr(rgba[Y, X, :3]).reshape(len(r_sel), n, 3)
            wwv = (rgba[Y, X, 3].astype(np.float64) / 255.0
                   * fg[Y, X].astype(np.float64)).reshape(len(r_sel), n)
            tot = wwv.sum(axis=1)
            valid = tot > 0
            B = len(r_sel)
            mu = (ll * wwv[:, :, None]).sum(axis=1) / np.where(valid, tot, 1.0)[:, None]
            d2 = ((ll - mu[:, None, :]) ** 2).sum(axis=2)
            far = np.argmax(d2, axis=1)
            c = np.stack([mu, ll[np.arange(B), far]], axis=1)
            labl = np.zeros((B, n), dtype=np.int64)
            active = valid.copy()
            for it in range(12):
                # v2.5 round 12: every cell has converged → the remaining iterations
                # change nothing (upd is all False), so stop early (bit-identical).
                if not active.any():
                    break
                new_lab = _two_centre_labels(ll, c)
                conv = np.all(new_lab == labl, axis=1) & (it > 0)
                upd = active & ~conv
                lab_new = np.where(upd[:, None], new_lab, labl)
                for kk in range(2):
                    m = (lab_new == kk)
                    wsum = (wwv * m).sum(axis=1)
                    good = upd & m.any(axis=1) & (wsum > 0)
                    num = (ll * (wwv * m)[:, :, None]).sum(axis=1)
                    c[:, kk] = np.where(good[:, None],
                                        num / np.where(good, wsum, 1.0)[:, None], c[:, kk])
                labl = lab_new
                active = active & ~conv
            w0 = (wwv * (labl == 0)).sum(axis=1)
            w1 = (wwv * (labl == 1)).sum(axis=1)
            dom = np.where((w0 >= w1)[:, None], c[:, 0], c[:, 1])
            mino = np.where((w0 >= w1)[:, None], c[:, 1], c[:, 0])
            denom = np.maximum(1e-12, w0 + w1)
            ratio = np.where(w0 >= w1, w1 / denom, w0 / denom)
            de = np.sqrt(((mino - dom) ** 2).sum(axis=1))
            # v0.6.5: tightness of the two clusters — a smooth gradient fails this
            # 2027-01-01: labels are the nearest-centroid labels of the final
            # centroids (same as the scalar path's _mixel_labels), not the last
            # k-means assignment — the two differ for cells that stopped early.
            d0 = np.sqrt(((ll - dom[:, None, :]) ** 2).sum(axis=2))
            d1 = np.sqrt(((ll - mino[:, None, :]) ** 2).sum(axis=2))
            labl = (d1 < d0).astype(np.int64)
            resid = np.where(labl == 0, d0, d1)
            within = (wwv * resid).sum(axis=1) / np.maximum(1e-12, wwv.sum(axis=1))
            wd = within / np.maximum(1e-12, de)
            sel_mask = (valid & (ratio >= ratio_min) & (de >= delta_e)
                        & (wd <= within_max) & interior[sel_c])
            if not sel_mask.any():
                continue
            l3 = labl.reshape(B, hh, ww_)
            tr = ((l3[:, :-1, :] != l3[:, 1:, :]).sum(axis=(1, 2))
                  + (l3[:, :, :-1] != l3[:, :, 1:]).sum(axis=(1, 2)))
            complex_ = tr >= (hh + ww_)
            for i in np.flatnonzero(sel_mask):
                if complex_[i]:
                    mixed += 1
                    continue
                if not _mixel_neigh_explains(rgba, fg, opaque, int(rr[sel_c[i]]), int(cc[sel_c[i]]),
                                             mino[i], y0c, y1c, x0c, x1c, neigh_tol):
                    mixed += 1
    if scale != 1.0:
        mixed = int(round(mixed * scale))
    return {"mixed_cells": int(mixed), "fg_cells": fg_cells,
            "ratio": float(mixed) / float(max(1, fg_cells)), "sampled": bool(scale != 1.0)}


def _mixel_labels(ll: np.ndarray, ww: np.ndarray,
                  dom: np.ndarray, mino: np.ndarray) -> np.ndarray | None:
    """Per-pixel 0/1 labels for a large cell, by nearest of the two centroids."""
    if ww.sum() <= 0:
        return None
    d0 = ((ll - dom) ** 2).sum(axis=1)
    d1 = ((ll - mino) ** 2).sum(axis=1)
    return (d1 < d0).astype(np.int64)


def _mixel_neigh_explains(rgba: np.ndarray, fg: np.ndarray, opaque: np.ndarray,
                          r: int, c: int, mino: np.ndarray,
                          y0c: np.ndarray, y1c: np.ndarray,
                          x0c: np.ndarray, x1c: np.ndarray, tol: float) -> bool:
    """True when a 4-neighbour cell's mean colour is the cell's minority colour.

    A cell whose minority colour is simply the colour of the neighbouring cell
    is an ordinary border cell, not a mixed-pixel cell.
    """
    rows, cols = opaque.shape
    for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        r2 = r + dr; c2 = c + dc
        if r2 < 0 or c2 < 0 or r2 >= rows or c2 >= cols or not opaque[r2, c2]:
            continue
        mu = _mixel_cell_mean(rgba, fg, int(y0c[r2]), int(y1c[r2]),
                              int(x0c[c2]), int(x1c[c2]))
        if mu is None:
            continue
        if float(np.sqrt(((mu - mino) ** 2).sum())) <= tol:
            return True
    return False


def mixel_warning(rgba: np.ndarray, fg: np.ndarray,
                  edges_x: list[int], edges_y: list[int],
                  opaque: np.ndarray, var: np.ndarray | None,
                  mode: str = "snap") -> dict:
    """v0.6.5: the ``mixel_warning`` payload for one Stage A result.

    Pixelize re-samples the whole image to a chosen grid, so a cell that spans
    two source colours is expected — the mixed-pixel-size warning only makes
    sense for Snap (grid recovery).  In Pixelize the banner is suppressed and
    the reason is recorded in ``reason``.
    """
    if str(mode) == "pixelize":
        return {"warn": False, "mixed_cells": 0, "fg_cells": int(opaque.sum()),
                "ratio": 0.0, "suppressed": True, "reason": "pixelize_mode"}
    if var is None or opaque.size == 0:
        return {"warn": False, "mixed_cells": 0, "fg_cells": int(opaque.sum()), "ratio": 0.0}
    H, W = rgba.shape[:2]
    ex = np.asarray(edges_x, dtype=np.int64)
    ey = np.asarray(edges_y, dtype=np.int64)
    x0c = np.clip(ex[:-1], 0, W); x1c = np.clip(ex[1:], 0, W)
    y0c = np.clip(ey[:-1], 0, H); y1c = np.clip(ey[1:], 0, H)
    st = _mixel_scan(rgba, fg, x0c, x1c, y0c, y1c, opaque, var)
    warn = bool(st["ratio"] >= MIXEL_WARN_RATIO and st["mixed_cells"] >= MIXEL_WARN_CELLS)
    return {"warn": warn, "mixed_cells": int(st["mixed_cells"]),
            "fg_cells": int(st["fg_cells"]), "ratio": round(float(st["ratio"]), 4),
            "reason": "mixed_cells" if warn else "ok"}
