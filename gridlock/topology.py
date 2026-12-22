"""Step A4 topology cleaning (§5.4) and Step A5 outline / Sel-out (§5.5, v0.9 정정 4)."""

from __future__ import annotations

import heapq

import numpy as np


def _n4(y, x, h, w):
    for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        ny, nx = y + dy, x + dx
        if 0 <= ny < h and 0 <= nx < w:
            yield ny, nx


def _n8(y, x, h, w):
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy == 0 and dx == 0:
                continue
            ny, nx = y + dy, x + dx
            if 0 <= ny < h and 0 <= nx < w:
                yield ny, nx


def _luma(idx: np.ndarray, palette_lab: np.ndarray) -> np.ndarray:
    """Map idx (0 transparent) to OKLab L (0 for transparent)."""
    out = np.zeros(idx.shape, dtype=np.float64)
    m = idx > 0
    out[m] = palette_lab[idx[m] - 1, 0]
    return out


def _row_runs(mask: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return (starts, ends) of True runs per row (python lists of lists)."""
    h, w = mask.shape
    rows = mask.tolist()
    runs: list[list[tuple[int, int]]] = []
    for y in range(h):
        row = rows[y]
        out: list[tuple[int, int]] = []
        x = 0
        while x < w:
            if row[x]:
                x0 = x
                while x < w and row[x]:
                    x += 1
                out.append((x0, x))
            else:
                x += 1
        runs.append(out)
    return runs


def label_components(mask: np.ndarray, conn8: bool = True) -> tuple[np.ndarray, int]:
    """Connected-component labelling without scipy (A-19, P0-3).

    Row-run union-find, fully vectorised in NumPy: each maximal True run in a
    row is a node; touching runs on adjacent rows become edges (vertical
    overlap for 4-connectivity, plus the two diagonal touches for
    8-connectivity) and the forest is flattened by pointer jumping. Labels are
    1..n in raster order of first appearance, so the result equals
    ``scipy.ndimage.label`` with a 4- or 8-connected structure.
    """
    m = np.asarray(mask, dtype=bool)
    if m.ndim != 2:
        raise ValueError("mask must be 2-D")
    h, w = m.shape
    if not m.any():
        return np.zeros((h, w), dtype=np.int32), 0
    # crop to the bounding box of True cells (sparse masks are the common case)
    if not m.all():
        ys = np.flatnonzero(m.any(axis=1))
        xs = np.flatnonzero(m.any(axis=0))
        y0, y1 = int(ys[0]), int(ys[-1]) + 1
        x0, x1 = int(xs[0]), int(xs[-1]) + 1
        if (y1 - y0) < h or (x1 - x0) < w:
            sub, n = label_components(m[y0:y1, x0:x1], conn8=conn8)
            out = np.zeros((h, w), dtype=np.int32)
            out[y0:y1, x0:x1] = sub
            return out, n
    lab = np.zeros((h, w), dtype=np.int32)

    # --- run-length encode each row (vectorised) --------------------------
    pad = np.zeros((h, w + 2), dtype=np.int8)
    pad[:, 1:-1] = m
    d = np.diff(pad, axis=1)                      # (h, w+1)
    sy, sx = np.nonzero(d == 1)                   # run starts (inclusive), raster order
    _, ex = np.nonzero(d == -1)                   # run ends (exclusive)
    n_runs = len(sy)
    rows = sy.astype(np.int64)
    starts = sx.astype(np.int64)
    ends = ex.astype(np.int64)
    # v0.5.9: intp so np.repeat works on 32-bit numpy too (Pyodide/wasm32)
    lengths = (ends - starts).astype(np.intp)

    # cell -> node id (-1 where False), built without Python loops
    flat_nodes = np.full(h * w, -1, dtype=np.int64)
    run_start_cell = rows * w + starts
    total_cells = int(lengths.sum())
    run_of_cell = np.repeat(np.arange(n_runs, dtype=np.int64), lengths)
    flat_nodes[np.repeat(run_start_cell, lengths) + (
        np.arange(total_cells, dtype=np.int64)
        - np.repeat(np.cumsum(lengths) - lengths, lengths))] = run_of_cell
    node_img = flat_nodes.reshape(h, w)

    # --- edges between touching runs on adjacent rows (vectorised) --------
    ea_parts = []
    eb_parts = []

    def _add(a, b):
        keep = (a >= 0) & (b >= 0) & (a != b)
        if keep.any():
            ea_parts.append(a[keep])
            eb_parts.append(b[keep])

    top, bot = node_img[:-1], node_img[1:]
    _add(top, bot)                                 # vertical overlap (4-conn)
    if conn8:
        _add(top[:, :-1], bot[:, 1:])              # diagonal down-right
        _add(top[:, 1:], bot[:, :-1])              # diagonal down-left

    parent = np.arange(n_runs, dtype=np.int64)
    if ea_parts:
        ea = np.concatenate(ea_parts)
        eb = np.concatenate(eb_parts)
        while True:
            pa = parent[ea]
            pb = parent[eb]
            lo = np.minimum(pa, pb)
            da = pa > lo
            db = pb > lo
            if not (da.any() or db.any()):
                break
            if da.any():
                parent[ea[da]] = lo[da]
            if db.any():
                parent[eb[db]] = lo[db]
            while True:                            # path halving
                pp = parent[parent]
                if np.array_equal(pp, parent):
                    break
                parent = pp
        while True:
            pp = parent[parent]
            if np.array_equal(pp, parent):
                break
            parent = pp

    # --- label in raster order of first appearance -------------------------
    uniq, first_idx = np.unique(parent, return_index=True)
    order = np.argsort(first_idx)
    root_to_label = np.zeros(n_runs, dtype=np.int32)
    root_to_label[uniq[order]] = np.arange(1, len(uniq) + 1, dtype=np.int32)
    run_label = root_to_label[parent]
    n = len(uniq)

    # --- paint the runs into the label image -------------------------------
    out_flat = np.zeros(h * w, dtype=np.int32)
    out_flat[np.repeat(run_start_cell, lengths) + (
        np.arange(total_cells, dtype=np.int64)
        - np.repeat(np.cumsum(lengths) - lengths, lengths))] = np.repeat(run_label, lengths)
    return out_flat.reshape(h, w), int(n)


def connected_components(mask: np.ndarray, conn8: bool = True) -> int:
    if not mask.any():
        return 0
    _, n = label_components(mask, conn8=conn8)
    return int(n)


def count_holes(bg_mask: np.ndarray) -> int:
    """Background 4-connected holes: components of bg not touching the image border."""
    if not bg_mask.any():
        return 0
    lab, n = label_components(bg_mask, conn8=False)
    if n == 0:
        return 0
    border = set(lab[0, :]) | set(lab[-1, :]) | set(lab[:, 0]) | set(lab[:, -1])
    return sum(1 for i in range(1, n + 1) if i not in border)


def _same_colour_cc_fast(idx: np.ndarray) -> int:
    """v0.5.6: sum of 8-connected components of (idx == v) over v > 0.

    Explicit colour runs per row + union-find over run ids (NumPy edge build,
    Python union of the (deduped) edge list).  Same count as ``_runs_cc`` with
    unique background labels; measured 26 ms -> 3.8 ms on a 448x252 grid where
    this function runs ~230 times per A4 pass (double-pixel trials).
    """
    v = np.asarray(idx)
    fg = v > 0
    if not fg.any():
        return 0
    h, w = v.shape
    start = np.zeros((h, w), dtype=bool)
    start[:, 0] = fg[:, 0]
    start[:, 1:] = fg[:, 1:] & (~fg[:, :-1] | (v[:, 1:] != v[:, :-1]))
    n_runs = int(start.sum())
    rid = np.cumsum(start.ravel()).reshape(h, w) - 1
    ea: list[np.ndarray] = []
    eb: list[np.ndarray] = []

    def _add(a, b, cond):
        keep = cond & (a != b)
        if keep.any():
            ea.append(a[keep])
            eb.append(b[keep])

    a, b = rid[:-1], rid[1:]
    _add(a, b, (v[:-1] == v[1:]) & fg[:-1])
    _add(a[:, :-1], b[:, 1:], (v[:-1, :-1] == v[1:, 1:]) & fg[:-1, :-1])
    _add(a[:, 1:], b[:, :-1], (v[:-1, 1:] == v[1:, :-1]) & fg[:-1, 1:])
    parent = np.arange(n_runs, dtype=np.int32)
    if ea:
        # v2.0 Step 3: no packed-key np.unique (int64 key + division); edges
        # are plain (A, B) pairs and each pass lowers the larger root to the
        # smaller one with np.minimum.at, then fully compresses.  The root set
        # is the same connected components (the count does not depend on
        # union order).  parent is int32 (n_runs < 2**31).
        A = np.concatenate(ea).astype(np.int32)
        B = np.concatenate(eb).astype(np.int32)
        while True:
            pa = parent[A]
            pb = parent[B]
            if np.array_equal(pa, pb):
                break
            lo = np.minimum(pa, pb)
            hi = np.maximum(pa, pb)
            np.minimum.at(parent, hi, lo)
            while True:
                pp = parent[parent]
                if np.array_equal(pp, parent):
                    break
                parent = pp
        while True:
            pp = parent[parent]
            if np.array_equal(pp, parent):
                break
            parent = pp
    return int(len(np.unique(parent)))


def _runs_cc(vals: np.ndarray, conn8: bool = True) -> int:
    """Connected components of a label image (cells connect when adjacent and equal).

    v0.4.2: one run-length union-find pass over every label at once — gives the
    same count as summing ``connected_components(vals == v)`` over v, but in a
    single vectorised pass (A4 double-pixel trials call this repeatedly).
    """
    m = vals
    h, w = m.shape
    if h == 0 or w == 0:
        return 0
    dr = np.empty((h, w), dtype=bool)
    dr[:, 0] = True
    dr[:, 1:] = m[:, 1:] != m[:, :-1]
    sy, sx = np.nonzero(dr)
    if len(sy) == 0:
        return 0
    ends = np.empty(len(sy), dtype=np.int64)
    ends[:-1] = np.where(sy[1:] == sy[:-1], sx[1:], w)
    ends[-1] = w
    starts = sx.astype(np.int64)
    rows = sy.astype(np.int64)
    # v0.5.9: intp so np.repeat works on 32-bit numpy too (Pyodide/wasm32)
    lengths = (ends - starts).astype(np.intp)
    n_runs = len(sy)
    flat = np.full(h * w, -1, dtype=np.int64)
    total = int(lengths.sum())
    run_of_cell = np.repeat(np.arange(n_runs, dtype=np.int64), lengths)
    offs = np.arange(total, dtype=np.int64) - np.repeat(np.cumsum(lengths) - lengths, lengths)
    flat[np.repeat(rows * w + starts, lengths) + offs] = run_of_cell
    node = flat.reshape(h, w)
    ea_parts: list[np.ndarray] = []
    eb_parts: list[np.ndarray] = []

    def _add(a, b, cond):
        keep = cond & (a >= 0) & (b >= 0) & (a != b)
        if keep.any():
            ea_parts.append(a[keep])
            eb_parts.append(b[keep])

    top_i, bot_i = m[:-1], m[1:]
    nt, nb = node[:-1], node[1:]
    _add(nt, nb, top_i == bot_i)
    if conn8:
        _add(nt[:, :-1], nb[:, 1:], top_i[:, :-1] == bot_i[:, 1:])
        _add(nt[:, 1:], nb[:, :-1], top_i[:, 1:] == bot_i[:, :-1])
    parent = np.arange(n_runs, dtype=np.int64)
    if ea_parts:
        ea = np.concatenate(ea_parts)
        eb = np.concatenate(eb_parts)
        while True:
            pa = parent[ea]
            pb = parent[eb]
            lo = np.minimum(pa, pb)
            da = pa > lo
            db = pb > lo
            if not (da.any() or db.any()):
                break
            if da.any():
                parent[ea[da]] = lo[da]
            if db.any():
                parent[eb[db]] = lo[db]
            while True:
                pp = parent[parent]
                if np.array_equal(pp, parent):
                    break
                parent = pp
        while True:
            pp = parent[parent]
            if np.array_equal(pp, parent):
                break
            parent = pp
    return int(len(np.unique(parent)))


def _cc_of_mask(mask: np.ndarray, conn8: bool = True) -> int:
    """Connected components of ``mask`` (True cells only).

    v2.0 Step 3: binary-mask row runs + union-find over run ids, the same
    algorithm as ``_same_colour_cc_fast``.  The old path gave every background
    cell a unique label and ran ``_runs_cc`` over it, so a half-empty 448x252
    grid produced ~113k runs (213 ms per call; A4 calls it once per
    double-pixel trial).  True cells only: 7 ms on the same grid, identical
    count.  Run ids and parents are int32 (n_runs < 2**31); only the packed
    edge key is int64.
    """
    m = np.asarray(mask, dtype=bool)
    if not m.any():
        return 0
    h, w = m.shape
    start = np.zeros((h, w), dtype=bool)
    start[:, 0] = m[:, 0]
    start[:, 1:] = m[:, 1:] & ~m[:, :-1]
    n_runs = int(start.sum())
    if n_runs == 0:
        return 0
    rid = (np.cumsum(start.ravel()) - 1).astype(np.int32).reshape(h, w)
    ea: list[np.ndarray] = []
    eb: list[np.ndarray] = []

    def _add(a, b, cond):
        keep = cond & (a != b)
        if keep.any():
            ea.append(a[keep])
            eb.append(b[keep])

    a, b = rid[:-1], rid[1:]
    _add(a, b, m[:-1] & m[1:])
    if conn8:
        _add(a[:, :-1], b[:, 1:], m[:-1, :-1] & m[1:, 1:])
        _add(a[:, 1:], b[:, :-1], m[:-1, 1:] & m[1:, :-1])
    parent = np.arange(n_runs, dtype=np.int32)
    if ea:
        A = np.concatenate(ea).astype(np.int32)
        B = np.concatenate(eb).astype(np.int32)
        while True:
            pa = parent[A]
            pb = parent[B]
            if np.array_equal(pa, pb):
                break
            lo = np.minimum(pa, pb)
            hi = np.maximum(pa, pb)
            np.minimum.at(parent, hi, lo)
            while True:
                pp = parent[parent]
                if np.array_equal(pp, parent):
                    break
                parent = pp
        while True:
            pp = parent[parent]
            if np.array_equal(pp, parent):
                break
            parent = pp
    return int(len(np.unique(parent)))


def _same_colour_cc(idx: np.ndarray) -> int:
    """Sum of 8-connected components of (idx == v) over v > 0 (background ignored)."""
    return _same_colour_cc_fast(idx)


def topology_stats(idx: np.ndarray) -> tuple[int, int, int]:
    """(same-colour 8-connected components, alpha 8-connected, background 4-connected holes)."""
    fg = idx > 0
    alpha_cc = _cc_of_mask(fg, conn8=True)
    same = _same_colour_cc(idx)
    holes = count_holes(~fg)
    return same, alpha_cc, holes


def _shift(arr, dy, dx):
    """Out-of-bounds filled copy: out[i,j] = arr[i-dy, j-dx]."""
    h, w = arr.shape[:2]
    out = np.zeros_like(arr)
    yd = slice(max(dy, 0), h + min(dy, 0))
    ys = slice(max(-dy, 0), h + min(-dy, 0))
    xd = slice(max(dx, 0), w + min(dx, 0))
    xs = slice(max(-dx, 0), w + min(-dx, 0))
    out[yd, xd] = arr[ys, xs]
    return out


def _ring_groups(snap: np.ndarray, y: int, x: int, colour: int) -> int:
    """Number of 8-connected groups of ``colour`` cells in the 8-ring of (y, x)."""
    h, w = snap.shape
    y0 = max(0, y - 1); y1 = min(h, y + 2)
    x0 = max(0, x - 1); x1 = min(w, x + 2)
    sub = snap[y0:y1, x0:x1] == colour
    cells = [(yy, xx) for yy, xx in zip(*np.nonzero(sub))
             if not (yy + y0 == y and xx + x0 == x)]
    if not cells:
        return 0
    cellset = set(cells)
    groups = 0
    while cellset:
        groups += 1
        stack = [cellset.pop()]
        while stack:
            cy, cx = stack.pop()
            for ddy in (-1, 0, 1):
                for ddx in (-1, 0, 1):
                    nc = (cy + ddy, cx + ddx)
                    if nc in cellset:
                        cellset.remove(nc)
                        stack.append(nc)
    return groups


def clean_topology(
    idx: np.ndarray,
    palette_lab: np.ndarray,
    protected: np.ndarray | None = None,
    max_rounds: int = 3,
    fixes_log: list | None = None,
    orphan_max_delta_e: float = 0.15,
) -> np.ndarray:
    """Apply isolated-alpha / orphan / double-pixel rules with post-recolour invariants.

    Orphan Pixel protection: an isolated 1px cell whose OKLab distance to the mean of its
    opaque 4-neighbours is >= ``orphan_max_delta_e`` is treated as an intentional detail
    (eye, blush, highlight) and is not repainted — only logged as
    ``orphan_protected_contrast``.

    v0.2.5: rules 1 and 2 evaluate all pixels against the rule snapshot with shifted
    arrays (same decisions, same log order — raster order); rule 3 keeps its sequential
    invariant check but only walks the double-pixel candidates.
    """
    idx = idx.copy()
    h, w = idx.shape
    log = fixes_log if fixes_log is not None else []
    prot = protected if protected is not None else np.zeros_like(idx, dtype=bool)
    n8 = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))
    n4 = ((-1, 0), (1, 0), (0, -1), (0, 1))
    luma = np.concatenate([[0.0], np.asarray(palette_lab, dtype=np.float64)[:, 0]])

    for _round in range(max_rounds):
        changed = False

        # 1. Isolated Alpha: >=3 of 4 neighbours background and <=1 opaque 8-neighbour.
        #    Sequential in raster order (an earlier clear changes later counts), so
        #    the loop is kept as is.
        fg = idx > 0
        if int(fg.sum()) >= 16:
            # v0.4.2: vectorised prefilter + raster-ordered candidate heap.  The
            # rule is still evaluated in raster order against the live idx (an
            # earlier clear changes later counts); only cells that can possibly
            # match are visited, and clears re-queue later neighbours.
            zero = (~fg).astype(np.int8)
            near_bg4 = np.zeros((h, w), dtype=np.int8)
            for dy, dx in n4:
                near_bg4 += _shift(zero, dy, dx).astype(np.int8)
            near_fg8 = np.zeros((h, w), dtype=np.int8)
            for dy, dx in n8:
                near_fg8 += _shift(fg.astype(np.int8), dy, dx).astype(np.int8)
            c1 = fg & ~prot & (near_bg4 >= 3) & (near_fg8 <= 1)
            ys1, xs1 = np.nonzero(c1)
            heap1 = [(int(y), int(x)) for y, x in zip(ys1, xs1)]
            heapq.heapify(heap1)
            queued1 = set(heap1)
            while heap1:
                y, x = heapq.heappop(heap1)
                if idx[y, x] == 0 or prot[y, x]:
                    continue
                bg4 = 0
                for dy, dx in n4:
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < h and 0 <= nx < w and idx[ny, nx] == 0:
                        bg4 += 1
                if bg4 < 3:
                    continue
                nb8 = 0
                for dy, dx in n8:
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < h and 0 <= nx < w and idx[ny, nx] > 0:
                        nb8 += 1
                if nb8 <= 1:
                    idx[y, x] = 0
                    log.append({"rule": "isolated_alpha", "at": [int(y), int(x)]})
                    changed = True
                    # clearing this cell can make later neighbours candidates
                    for dy in (-1, 0, 1):
                        for dx in (-1, 0, 1):
                            if dy == 0 and dx == 0:
                                continue
                            ny, nx = y + dy, x + dx
                            if not (0 <= ny < h and 0 <= nx < w):
                                continue
                            if (ny, nx) <= (y, x) or (ny, nx) in queued1:
                                continue
                            if idx[ny, nx] == 0 or prot[ny, nx]:
                                continue
                            b4 = 0
                            for ddy, ddx in n4:
                                ay, ax = ny + ddy, nx + ddx
                                if 0 <= ay < h and 0 <= ax < w and idx[ay, ax] == 0:
                                    b4 += 1
                            if b4 < 3:
                                continue
                            o8 = 0
                            for ddy, ddx in n8:
                                ay, ax = ny + ddy, nx + ddx
                                if 0 <= ay < h and 0 <= ax < w and idx[ay, ax] > 0:
                                    o8 += 1
                            if o8 <= 1:
                                queued1.add((ny, nx))
                                heapq.heappush(heap1, (ny, nx))

        # 2. Orphan Pixel (decided against the snapshot; raster-order log)
        snap = idx.copy()
        v = snap
        Lv = luma[v]
        has = np.zeros((h, w), dtype=bool)
        for dy, dx in n8:
            nv = _shift(snap, dy, dx)
            has |= (nv > 0) & ((nv == v) | (np.abs(Lv - luma[nv]) < 0.12))
        cand = (snap > 0) & ~prot & ~has
        if cand.any():
            for y, x in zip(*np.nonzero(cand)):
                vv = int(snap[y, x])
                vals = [int(snap[y + dy, x + dx]) for dy, dx in n4
                        if 0 <= y + dy < h and 0 <= x + dx < w
                        and snap[y + dy, x + dx] > 0]
                if vals:
                    nb_lab = palette_lab[np.array(vals) - 1]
                    d = float(np.sqrt(((palette_lab[vv - 1] - nb_lab.mean(axis=0)) ** 2).sum()))
                    if d >= orphan_max_delta_e:
                        log.append({"rule": "orphan_protected_contrast", "at": [int(y), int(x)],
                                    "to": vv, "delta_e": round(d, 4)})
                        continue
                    counts: dict[int, int] = {}
                    for c in vals:
                        counts[c] = counts.get(c, 0) + 1
                    newv = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
                else:
                    newv = 0
                idx[y, x] = newv
                log.append({"rule": "orphan_pixel", "at": [int(y), int(x)], "to": int(newv)})
                changed = True

        # 3. Double-Pixel — sequential in raster order (each accepted fix changes
        #    snap for later pixels): test the cheap four-window pattern inline and
        #    run the invariant only for candidates.
        #    v0.4.2: the scan order and semantics are unchanged, but instead of
        #    testing every cell we seed a raster-ordered candidate heap from one
        #    vectorised prefilter pass and re-queue the (later) neighbours a fix
        #    can newly enable.
        snap = idx.copy()
        if h > 2 and w > 2:
            base_stats = topology_stats(snap)
            same0 = base_stats[0]
            up = _shift(snap, 1, 0)
            left = _shift(snap, 0, 1)
            ul = _shift(snap, 1, 1)

            def _dp_cond(y: int, x: int) -> bool:
                v = snap[y, x]
                return (v != 0 and not prot[y, x]
                        and up[y, x] == v and left[y, x] == v and ul[y, x] == v
                        and snap[y - 1, x + 1] != v and snap[y + 1, x - 1] != v)

            core = snap[1:-1, 1:-1]
            m3 = ((core != 0) & ~prot[1:-1, 1:-1]
                  & (up[1:-1, 1:-1] == core) & (left[1:-1, 1:-1] == core)
                  & (ul[1:-1, 1:-1] == core)
                  & (_shift(snap, -1, 1)[1:-1, 1:-1] != core)
                  & (_shift(snap, 1, -1)[1:-1, 1:-1] != core))
            ys3, xs3 = np.nonzero(m3)
            heap = [(int(y) + 1, int(x) + 1) for y, x in zip(ys3, xs3)]
            heapq.heapify(heap)
            queued = set(heap)
            while heap:
                y, x = heapq.heappop(heap)
                if not _dp_cond(y, x):
                    continue
                v = snap[y, x]
                cand_vals = [int(snap[y + dy, x + dx]) for dy, dx in n4
                             if snap[y + dy, x + dx] != v]
                if not cand_vals:
                    continue
                counts: dict[int, int] = {}
                for c in cand_vals:
                    counts[c] = counts.get(c, 0) + 1
                has_zero = 0 in counts
                newv = sorted(counts.items(), key=lambda kv: (
                    -kv[1], (0 if (has_zero and kv[0] == 0) else 1), kv[0]))[0][0]
                if newv != 0 and v != 0:
                    # v0.5.6: the foreground mask is unchanged (both nonzero), so
                    # alpha_cc and holes cannot move.  If both the old and the new
                    # colour form a single 8-connected ring group around (y,x),
                    # the same-colour count does not move either (proven and
                    # measured: 147 of 230 candidates in the 448x252 workload).
                    # Otherwise re-count the same-colour components in place.
                    if (_ring_groups(snap, y, x, int(v)) == 1
                            and _ring_groups(snap, y, x, int(newv)) == 1):
                        ok_trial = True
                    else:
                        snap[y, x] = newv
                        ok_trial = _same_colour_cc(snap) == same0
                        snap[y, x] = v
                else:
                    trial = snap.copy()
                    trial[y, x] = newv
                    ok_trial = topology_stats(trial) == base_stats
                if ok_trial:
                    idx[y, x] = newv
                    snap[y, x] = newv
                    up[y, x] = left[y, x] = ul[y, x] = newv
                    up[y + 1, x] = newv      # up[y+1,x] = snap[y,x]
                    left[y, x + 1] = newv    # left[y,x+1] = snap[y,x]
                    ul[y + 1, x + 1] = newv  # ul[y+1,x+1] = snap[y,x]
                    log.append({"rule": "double_pixel", "at": [y, x], "to": int(newv)})
                    changed = True
                    # a fix can make these later cells newly eligible
                    for ny, nx in ((y, x + 1), (y + 1, x - 1), (y + 1, x), (y + 1, x + 1)):
                        if 1 <= ny < h - 1 and 1 <= nx < w - 1 and (ny, nx) not in queued:
                            if _dp_cond(ny, nx):
                                queued.add((ny, nx))
                                heapq.heappush(heap, (ny, nx))

        if not changed:
            break
    return idx


def _luma_one(v: int, palette_lab: np.ndarray) -> float:
    if v <= 0:
        return 0.0
    return float(palette_lab[v - 1, 0])


def apply_outline(
    idx: np.ndarray,
    palette_lab: np.ndarray,
    mode: str = "preset",
    outline_index: int | None = None,
    ramp_index: int | None = None,
    target_dl: float = 0.18,
    warnings: list | None = None,
) -> tuple[np.ndarray, dict]:
    """Step A5: pick outline colour per source colour (Sel-out) with monotonic re-search.

    v0.9 정정 4: on inversion, re-search candidates with L <= L(prev) instead of copying.
    Returns (map_source->outline dict as int array length N+1, stats).
    """
    n = palette_lab.shape[0]
    mapping = np.zeros(n + 1, dtype=int)
    warn_count = 0
    ws = warnings if warnings is not None else []

    if mode == "preset" and outline_index is not None:
        for i in range(1, n + 1):
            mapping[i] = outline_index
        return mapping, {"mode": "preset", "warn": 0}

    # auto: for each source colour find candidate with L_cand < L_src minimising score
    order = sorted(range(1, n + 1), key=lambda i: (-float(palette_lab[i - 1, 0]), i))
    for i in order:
        Ls, a_s, b_s = palette_lab[i - 1]
        C_s = float(np.hypot(a_s, b_s))
        h_s = float(np.degrees(np.arctan2(b_s, a_s)) % 360.0)
        cands = [j for j in range(1, n + 1) if j != i and palette_lab[j - 1, 0] < Ls]
        scored = []
        for j in cands:
            Lc, a_c, b_c = palette_lab[j - 1]
            C_c = float(np.hypot(a_c, b_c))
            h_c = float(np.degrees(np.arctan2(b_c, a_c)) % 360.0)
            dL = abs(float(Lc - Ls) - target_dl)
            dh = abs((h_c - h_s + 180) % 360 - 180)
            dh_term = 0.0 if (C_s < 0.02 or C_c < 0.02) else 0.5 * dh / 180.0
            scored.append((dL + dh_term, j))
        if not scored:
            mapping[i] = 1 + int(np.argmin(palette_lab[:, 0]))
            continue
        scored.sort(key=lambda t: (t[0], t[1]))
        mapping[i] = scored[0][1]

    # monotonicity: iterate sources in descending L_src
    for k, i in enumerate(order):
        if k == 0:
            continue
        prev = order[k - 1]
        mi, mp = mapping[i], mapping[prev]
        if mi > 0 and palette_lab[mi - 1, 0] > palette_lab[mp - 1, 0] + 1e-9:
            # re-search with constraint L_cand <= L(prev colour)
            limit = float(palette_lab[mp - 1, 0])
            cands = [j for j in range(1, n + 1) if j != i and palette_lab[j - 1, 0] <= limit]
            if cands:
                Ls = float(palette_lab[i - 1, 0])
                best = None
                for j in cands:
                    dL = abs(float(palette_lab[j - 1, 0] - Ls) - target_dl)
                    if best is None or (dL, j) < best:
                        best = (dL, j)
                mapping[i] = best[1]
            else:
                mapping[i] = mp
                warn_count += 1
                ws.append(f"selout_fallback_copy:{i}")
    return mapping, {"mode": "auto", "warn": warn_count}


def apply_outline_to_grid(idx: np.ndarray, mapping: np.ndarray, outline_mode: str = "none") -> np.ndarray:
    """Outline pixels: foreground pixels 4-adjacent to transparent get the outline colour."""
    if outline_mode == "none":
        return idx
    out = idx.copy()
    h, w = idx.shape
    for y in range(h):
        for x in range(w):
            if idx[y, x] == 0:
                continue
            if any(idx[ny, nx] == 0 for ny, nx in _n4(y, x, h, w)) or y == 0 or x == 0 or y == h - 1 or x == w - 1:
                out[y, x] = mapping[int(idx[y, x])]
    return out
