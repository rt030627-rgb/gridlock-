"""Step A4 topology cleaning (§5.4) and Step A5 outline / Sel-out (§5.5, v0.9 정정 4)."""

from __future__ import annotations

import numpy as np
from scipy import ndimage as ndi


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


def connected_components(mask: np.ndarray, conn8: bool = True) -> int:
    if not mask.any():
        return 0
    if conn8:
        structure = np.ones((3, 3), dtype=int)
    else:
        structure = np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]], dtype=int)
    _, n = ndi.label(mask, structure=structure)
    return int(n)


def count_holes(bg_mask: np.ndarray) -> int:
    """Background 4-connected holes: components of bg not touching the image border."""
    if not bg_mask.any():
        return 0
    structure = np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]], dtype=int)
    lab, n = ndi.label(bg_mask, structure=structure)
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
    """
    idx = idx.copy()
    h, w = idx.shape
    log = fixes_log if fixes_log is not None else []
    prot = protected if protected is not None else np.zeros_like(idx, dtype=bool)

    for _round in range(max_rounds):
        changed = False

        # 1. Isolated Alpha: >=3 of 4 neighbours background and <=1 opaque 8-neighbour
        fg = idx > 0
        if int(fg.sum()) >= 16:
            for y in range(h):
                for x in range(w):
                    if idx[y, x] == 0 or prot[y, x]:
                        continue
                    nb4 = [idx[ny, nx] for ny, nx in _n4(y, x, h, w)]
                    bg4 = sum(1 for v in nb4 if v == 0)
                    nb8 = [idx[ny, nx] for ny, nx in _n8(y, x, h, w) if idx[ny, nx] > 0]
                    if bg4 >= 3 and len(nb8) <= 1:
                        idx[y, x] = 0
                        log.append({"rule": "isolated_alpha", "at": [y, x]})
                        changed = True

        # 2. Orphan Pixel
        snap = idx.copy()
        for y in range(h):
            for x in range(w):
                v = snap[y, x]
                if v == 0 or prot[y, x]:
                    continue
                has = False
                Lv = _luma_one(v, palette_lab)
                for ny, nx in _n8(y, x, h, w):
                    nv = snap[ny, nx]
                    if nv == 0:
                        continue
                    if nv == v or abs(Lv - _luma_one(nv, palette_lab)) < 0.12:
                        has = True
                        break
                if not has:
                    vals = [snap[ny, nx] for ny, nx in _n4(y, x, h, w) if snap[ny, nx] > 0]
                    if vals:
                        nb_lab = np.array([palette_lab[vv - 1] for vv in vals], dtype=np.float64)
                        nb_mean = nb_lab.mean(axis=0)
                        d = float(np.sqrt(((palette_lab[v - 1] - nb_mean) ** 2).sum()))
                        if d >= orphan_max_delta_e:
                            log.append({"rule": "orphan_protected_contrast", "at": [y, x], "to": int(v),
                                        "delta_e": round(d, 4)})
                            continue
                    if vals:
                        counts = {}
                        for vv in vals:
                            counts[vv] = counts.get(vv, 0) + 1
                        newv = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
                    else:
                        newv = 0
                    idx[y, x] = newv
                    log.append({"rule": "orphan_pixel", "at": [y, x], "to": int(newv)})
                    changed = True

        # 3. Double-Pixel
        snap = idx.copy()
        base_stats = topology_stats(snap)
        for y in range(1, h - 1):
            for x in range(1, w - 1):
                v = snap[y, x]
                if v == 0 or prot[y, x]:
                    continue
                up, left, ul = snap[y - 1, x], snap[y, x - 1], snap[y - 1, x - 1]
                if up == v and left == v and ul == v and snap[y - 1, x + 1] != v and snap[y + 1, x - 1] != v:
                    cand_vals = [snap[ny, nx] for ny, nx in _n4(y, x, h, w) if snap[ny, nx] != v]
                    if not cand_vals:
                        continue
                    counts = {}
                    for vv in cand_vals:
                        counts[vv] = counts.get(vv, 0) + 1
                    has_zero = 0 in counts
                    newv = sorted(counts.items(), key=lambda kv: (-kv[1], (0 if (has_zero and kv[0] == 0) else 1), kv[0]))[0][0]
                    trial = snap.copy()
                    trial[y, x] = newv
                    if topology_stats(trial) == base_stats:
                        idx[y, x] = newv
                        snap[y, x] = newv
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
