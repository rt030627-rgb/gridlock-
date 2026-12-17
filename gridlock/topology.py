"""Step A4 topology cleaning (§5.4) and Step A5 outline / Sel-out (§5.5, v0.9 정정 4)."""

from __future__ import annotations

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
    lengths = ends - starts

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


def topology_stats(idx: np.ndarray) -> tuple[int, int, int]:
    """(same-colour 8-connected components, alpha 8-connected, background 4-connected holes)."""
    fg = idx > 0
    alpha_cc = connected_components(fg, conn8=True)
    same = 0
    for v in np.unique(idx):
        if v == 0:
            continue
        same += connected_components(idx == v, conn8=True)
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
            for y in range(h):
                for x in range(w):
                    if idx[y, x] == 0 or prot[y, x]:
                        continue
                    bg4 = 0
                    nb8 = 0
                    for dy, dx in n4:
                        ny, nx = y + dy, x + dx
                        if 0 <= ny < h and 0 <= nx < w and idx[ny, nx] == 0:
                            bg4 += 1
                    if bg4 < 3:
                        continue
                    for dy, dx in n8:
                        ny, nx = y + dy, x + dx
                        if 0 <= ny < h and 0 <= nx < w and idx[ny, nx] > 0:
                            nb8 += 1
                    if nb8 <= 1:
                        idx[y, x] = 0
                        log.append({"rule": "isolated_alpha", "at": [int(y), int(x)]})
                        changed = True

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
        #    snap for later pixels): walk raster order, test the cheap four-window
        #    pattern inline and run the invariant only for candidates.
        snap = idx.copy()
        if h > 2 and w > 2:
            base_stats = topology_stats(snap)
            up = _shift(snap, 1, 0)
            left = _shift(snap, 0, 1)
            ul = _shift(snap, 1, 1)
            for y in range(1, h - 1):
                for x in range(1, w - 1):
                    v = snap[y, x]
                    if v == 0 or prot[y, x]:
                        continue
                    if up[y, x] == v and left[y, x] == v and ul[y, x] == v \
                            and snap[y - 1, x + 1] != v and snap[y + 1, x - 1] != v:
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
                        trial = snap.copy()
                        trial[y, x] = newv
                        if topology_stats(trial) == base_stats:
                            idx[y, x] = newv
                            snap[y, x] = newv
                            up[y, x] = left[y, x] = ul[y, x] = newv
                            up[y + 1, x] = newv      # up[y+1,x] = snap[y,x]
                            left[y, x + 1] = newv    # left[y,x+1] = snap[y,x]
                            ul[y + 1, x + 1] = newv  # ul[y+1,x+1] = snap[y,x]
                            log.append({"rule": "double_pixel", "at": [y, x], "to": int(newv)})
                            changed = True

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
