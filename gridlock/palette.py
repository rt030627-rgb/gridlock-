"""Step A3 — palette: seeded OKLab K-Means++, complete-linkage merge, OKLCH ramp.

Also holds palette preset parsing (.hex/.gpl/.pal) and optional Bayer dithering.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .color_arr import oklab_to_rgb8_arr, rgb8_to_oklab_arr
from .color_space import delta_e_ok, oklab_to_oklch, oklch_to_oklab
from .rng import SplitMix64


@dataclass
class PaletteResult:
    rgb: np.ndarray            # (N, 3) uint8, idx1 order
    oklab: np.ndarray          # (N, 3) float64
    hexes: list[str]
    k: int
    level_assign: np.ndarray | None = None


def kmeans_pp(
    points: np.ndarray,
    weights: np.ndarray,
    k: int,
    seed: int = 42,
    max_iter: int = 100,
    tol: float = 1e-6,
    budget_check=None,
) -> tuple[np.ndarray, np.ndarray]:
    """Weighted K-Means++ (SplitMix64 seeded). Returns (centers (k,3), labels (n,))."""
    rng = SplitMix64(seed)
    n = points.shape[0]
    if n == 0 or k < 1:
        return np.zeros((0, 3)), np.zeros(0, dtype=int)
    k = min(k, n)
    # v2.0 Step 3: weighted index with NumPy cumulative sums instead of a Python
    # loop over list(weights) (214k points x k = 11 s in A3 on a noisy photo).
    # Same arithmetic as SplitMix64.choice_index: total = sum(w if w > 0 else
    # 0.0) in index order (np.sum pairwise), target = random() * total, the
    # first index whose inclusive prefix sum is > target (searchsorted side
    # "right"), else the last index.
    def _weighted_index(wv):
        # SplitMix64.choice_index on an array: the same sequential sum and the
        # same "first prefix sum > target" rule (cumsum adds in index order).
        wpos = np.where(wv > 0, wv, 0.0)
        csum = np.cumsum(wpos)
        total = float(csum[-1]) if n else 0.0
        if total <= 0.0:
            return 0
        target = rng.random() * total
        j = int(np.searchsorted(csum, target, side="right"))
        return min(j, n - 1)

    first = _weighted_index(weights)
    centers = [points[first].copy()]
    d2 = np.sum((points - centers[0]) ** 2, axis=1)
    for _ in range(1, k):
        w = np.clip(d2, 0, None) * weights
        if float(w.sum()) <= 0:
            idx = rng.randrange(n)
        else:
            idx = _weighted_index(w)
        centers.append(points[idx].copy())
        d2 = np.minimum(d2, np.sum((points - centers[-1]) ** 2, axis=1))
    centers = np.array(centers)

    labels = np.zeros(n, dtype=int)
    # v2.5 speed pass: the distance matrix is built in 4096-row chunks (a full
    # 210k x 16 float64 matrix is 27 MB and every pass over it misses cache;
    # the chunk stays in cache) and in place (dc = P @ C.T; dc *= -2;
    # dc += p2; dc += c2 — the same arithmetic in the same order, bit-identical
    # to p2[:, None] - 2.0 * (P @ C.T) + c2[None, :]).  p2 is constant across
    # iterations and is computed once.  The cluster update groups by a stable
    # argsort (same index order inside each cluster as the boolean mask, so the
    # weighted sums are bit-identical).
    p2 = np.einsum("ij,ij->i", points, points)
    # v2.5 round 12: the cluster update multiplies every point by its weight in
    # every iteration; the weights never change, so the product is computed once
    # (same elementwise product → bit-identical sums).
    pw = points * weights[:, None]
    _CH = 4096
    rows_all = np.arange(_CH)
    for _ in range(max_iter):
        if budget_check is not None:
            budget_check()   # v2.5 item 3: dense-grid time cap (raises BudgetExceeded)
        # v0.5.6: squared distances via the dot product (16.3 ms -> 2.4 ms per
        # iteration at 30,916 points x 16 centres).  Near-ties (gap < 1e-9 in
        # the dot form) are re-evaluated with the exact broadcast expression so
        # argmin picks the same centre as before.
        c2 = np.einsum("ij,ij->i", centers, centers)
        new_labels = np.empty(n, dtype=np.int64)
        amb_idx: list[np.ndarray] = []
        for s in range(0, n, _CH):
            e = min(n, s + _CH)
            dc = points[s:e] @ centers.T
            dc *= -2.0
            dc += p2[s:e, None]
            dc += c2[None, :]
            labc = np.argmin(dc, axis=1)
            new_labels[s:e] = labc
            if dc.shape[1] > 1:
                # v0.5.6: near-tie test without np.partition (12.3 ms -> 8.9 ms
                # per call): distance to the chosen centre, then count how many
                # centres are within 1e-9 of it.
                mc = dc[rows_all[:e - s], labc]
                amb = (dc <= (mc + 1e-9)[:, None]).sum(axis=1) > 1
                if amb.any():
                    amb_idx.append(np.flatnonzero(amb) + s)
        if amb_idx:
            for i in np.concatenate(amb_idx):
                ex = np.sum((points[i][None, :] - centers) ** 2, axis=1)
                new_labels[i] = int(np.argmin(ex))
        moved = 0.0
        order = np.argsort(new_labels, kind="stable")
        bounds = np.searchsorted(new_labels[order], np.arange(k + 1))
        for j in range(k):
            a, b = int(bounds[j]), int(bounds[j + 1])
            if a == b:
                # re-initialise empty cluster at the farthest point
                far = int(np.argmax(np.sum((points[:, None, :] - centers[None, :, :]) ** 2, axis=2).min(axis=1)))
                centers[j] = points[far].copy()
                continue
            idx = order[a:b]
            w = weights[idx]
            new_c = pw[idx].sum(axis=0) / max(1e-12, w.sum())
            moved = max(moved, float(np.linalg.norm(new_c - centers[j])))
            centers[j] = new_c
        labels = new_labels
        if moved < tol:
            break
    return centers, labels


def complete_linkage_merge(centers: np.ndarray, weights: np.ndarray, threshold: float = 0.03) -> tuple[np.ndarray, list[int]]:
    """Merge clusters whose max pairwise distance < threshold (complete linkage)."""
    pts = [c.copy() for c in centers]
    ws = list(weights)
    groups = [[i] for i in range(len(pts))]
    merged = True
    while merged and len(pts) > 1:
        merged = False
        best = None
        for i in range(len(pts)):
            for j in range(i + 1, len(pts)):
                # complete linkage: worst pairwise distance between members
                members_i = [centers[m] for m in groups[i]]
                members_j = [centers[m] for m in groups[j]]
                d = max(
                    float(np.linalg.norm(a - b)) for a in members_i for b in members_j
                )
                if d < threshold and (best is None or d < best[0]):
                    best = (d, i, j)
        if best is not None:
            _, i, j = best
            wi, wj = ws[i], ws[j]
            new_c = (pts[i] * wi + pts[j] * wj) / (wi + wj)
            pts[i] = new_c
            ws[i] = wi + wj
            groups[i] = groups[i] + groups[j]
            del pts[j], ws[j], groups[j]
            merged = True
    return np.array(pts), [g[0] for g in groups]


def build_ramp(
    seeds: np.ndarray,
    total_max: int = 64,
    steps: int = 5,
    L_offsets: tuple[float, ...] = (-0.18, -0.09, 0.0, 0.09, 0.18),
) -> np.ndarray:
    """Generate an OKLCH ramp around seeds (max 8 seeds, ΔE>=0.15 apart)."""
    chosen = []
    for s in seeds:
        if all(delta_e_ok(s, c) >= 0.15 for c in chosen):
            chosen.append(s)
        if len(chosen) >= 8:
            break
    if not chosen:
        return np.zeros((0, 3))
    n = len(chosen)
    # steps reduce from 5 to 3 if seed*steps exceeds max
    if n * steps > total_max:
        steps = 3
        L_offsets = (-0.18, 0.0, 0.18)
    out = []
    for seed in chosen:
        L0, a, b = seed
        Lc, C0, h = oklab_to_oklch(L0, a, b)
        for off in L_offsets[:steps]:
            Ln = min(0.98, max(0.02, Lc + off))
            Cs = C0 * (0.92 if off < 0 else 0.85 if off > 0 else 1.0)
            dh = max(-35.0, min(35.0, 120.0 * abs(off)))
            hh = (h + (265.0 - h) / 180.0 * dh if off < 0 else h + dh) % 360.0 if C0 >= 0.02 else h
            out.append(oklch_to_oklab(Ln, Cs, hh))
    return np.array(out)


def _compress_unique_colours(pts: np.ndarray, ws: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """v2.0 Step 3: quantise to 3 decimals and aggregate with NumPy.

    Python's round(x, 3) is round-half-even of the exact binary value; np.round
    multiplies by 1000 first, so values whose 1000x sits within 1e-9 of a
    half-integer are re-rounded with Python round (exact fallback).  Weights
    are summed in point order with np.add.at (same order as the dict loop),
    and the first-appearance order of the dict keys is kept.
    """
    t1000 = pts * 1000.0
    frac = t1000 - np.floor(t1000)
    amb_r, amb_c = np.nonzero(np.abs(frac - 0.5) < 1e-9)
    q = np.round(pts, 3)
    for ia, ic in zip(amb_r.tolist(), amb_c.tolist()):
        q[ia, ic] = round(float(pts[ia, ic]), 3)
    ki = np.rint(q * 1000.0).astype(np.int64)
    sk = np.ascontiguousarray(ki).view(
        np.dtype([("a", np.int64), ("b", np.int64), ("c", np.int64)])
    ).ravel()
    _, first, inv = np.unique(sk, return_index=True, return_inverse=True)
    rank = np.empty(len(first), dtype=np.int64)
    rank[np.argsort(first)] = np.arange(len(first))
    inv2 = rank[inv]
    acc = np.zeros(len(first), dtype=np.float64)
    np.add.at(acc, inv2, ws)
    order = np.argsort(first)
    return q[first[order]], acc


def build_palette(
    cell_lab: np.ndarray,
    cell_weights: np.ndarray,
    palette_size: int = 16,
    seed: int = 42,
    merge_delta_e: float = 0.03,
    use_ramp: bool = True,
    budget_check=None,
) -> PaletteResult:
    """Cluster opaque cell representatives into a palette and return idx1-ordered RGB."""
    pts = cell_lab.reshape(-1, 3)
    ws = cell_weights.reshape(-1)
    m = ws > 0
    pts, ws = pts[m], ws[m]
    # compress duplicate colours (quantised) while keeping frequency weight
    if pts.shape[0] == 0:
        return PaletteResult(np.zeros((0, 3), dtype=np.uint8), np.zeros((0, 3)), [], 0)

    # v2.0 Step 3: quantise to 3 decimals and aggregate with NumPy.  Python's
    # round(x, 3) is round-half-even of the exact binary value; np.round
    # multiplies by 1000 first, so values whose 1000x sits within 1e-9 of a
    # half-integer are re-rounded with Python round (exact fallback).  Weights
    # are summed in point order with np.add.at (same order as the dict loop),
    # and the first-appearance order of the dict keys is kept.
    u_pts, u_ws = _compress_unique_colours(pts, ws)

    # When the distinct cell colours already fit the palette, use them exactly
    # (spec §5.3: "고유 색 < K 시 고유 색 수로 축소") — no clustering distortion.
    if u_pts.shape[0] <= palette_size:
        centers = u_pts
        rgb = oklab_to_rgb8_arr(centers).astype(np.uint8)
        hexes = ["#%02X%02X%02X" % (int(r), int(g), int(b)) for r, g, b in rgb]
        return PaletteResult(rgb, rgb8_to_oklab_arr(rgb), hexes, len(hexes))

    k = min(palette_size, u_pts.shape[0])
    centers, labels = kmeans_pp(u_pts, u_ws, k, seed=seed, budget_check=budget_check)
    # v0.5.5: pass the weight each cluster ACTUALLY accumulated.  v0.5.0 passed
    # u_ws[:len(centers)] — the weights of the first k colours in the unique
    # list, not the clusters' own weights (kmeans_pp reorders/re-seeds centres),
    # so a merge averaged the wrong two clusters.
    cluster_w = np.bincount(labels, weights=u_ws, minlength=len(centers)).astype(np.float64)
    if len(cluster_w) > len(centers):
        cluster_w = cluster_w[: len(centers)]
    centers, _ = complete_linkage_merge(centers, cluster_w, threshold=merge_delta_e)
    if use_ramp and 0 < len(centers) < palette_size:
        ramped = build_ramp(centers, total_max=palette_size)
        offer = ramped if len(ramped) > len(centers) else centers
        # v0.5.5: keep only palette slots that an actual cell colour maps to.
        # build_ramp fills the empty slots with synthetic OKLCH tones; when none
        # of the observed colours is nearest to one of them the slot is unused
        # filler (palette bloat) and is dropped.
        all_c = np.vstack([centers, offer])
        d = np.sqrt(((u_pts[:, None, :] - all_c[None, :, :]) ** 2).sum(axis=-1))
        used = np.zeros(len(all_c), dtype=bool)
        used[np.argmin(d, axis=1)] = True
        if used.any():
            centers = all_c[used]
            # v0.5.5: a ramp slot can quantise to the same sRGB8 as a kept
            # centre — keep one palette entry per quantised colour.
            q = oklab_to_rgb8_arr(centers)
            seen = set()
            keep = []
            for i, c in enumerate(q):
                key = (int(c[0]), int(c[1]), int(c[2]))
                if key not in seen:
                    seen.add(key)
                    keep.append(i)
            if len(keep) < len(centers):
                centers = centers[keep]

    rgb = oklab_to_rgb8_arr(centers).astype(np.uint8)
    hexes = ["#%02X%02X%02X" % (int(r), int(g), int(b)) for r, g, b in rgb]
    return PaletteResult(rgb, rgb8_to_oklab_arr(rgb), hexes, len(hexes))


def palette_from_rgb(rgb: list[tuple[int, int, int]] | np.ndarray) -> PaletteResult:
    """Build a locked PaletteResult (idx1 order) from explicit RGB colours (§7.2)."""
    arr = np.asarray(rgb, dtype=np.uint8).reshape(-1, 3)
    hexes = ["#%02X%02X%02X" % (int(r), int(g), int(b)) for r, g, b in arr]
    return PaletteResult(arr, rgb8_to_oklab_arr(arr), hexes, len(hexes))


def assign_indices(cell_lab: np.ndarray, opaque: np.ndarray, palette: PaletteResult) -> np.ndarray:
    """Assign each opaque cell to nearest palette colour (idx1 = palette index + 1).

    v2.5 round 12: only the opaque cells are measured (a transparent-heavy grid
    like a 72 % alpha sprite has 28 % foreground cells).  The per-cell
    arithmetic is unchanged, so the result is bit-identical.
    """
    idx = np.zeros(cell_lab.shape[:2], dtype=np.uint8)
    if palette.k == 0:
        return idx
    m = np.asarray(opaque, dtype=bool)
    if not m.any():
        return idx
    pts = cell_lab[m]
    d = np.sqrt(((pts[:, None, :] - palette.oklab[None, :, :]) ** 2).sum(axis=-1))
    idx[m] = np.argmin(d, axis=-1).astype(np.uint8) + 1
    return idx


# --- preset parsers ---------------------------------------------------------

def parse_palette_file(path: str | Path) -> tuple[list[tuple[int, int, int]], list[str]]:
    """Parse .hex (Lospec), .gpl (GIMP) or JASC .pal; returns (rgb list, warnings)."""
    p = Path(path)
    text = p.read_text(errors="ignore")
    lines = [ln.strip() for ln in text.splitlines()]
    warnings: list[str] = []
    colors: list[tuple[int, int, int]] = []

    if p.suffix.lower() == ".gpl":
        for ln in lines:
            if not ln or ln.startswith("#") or ln.startswith("GIMP") or ln.startswith("Name:") \
                    or ln.startswith("Columns:") or ln == "":
                continue
            parts = ln.split()
            if len(parts) >= 3 and all(q.isdigit() for q in parts[:3]):
                colors.append((int(parts[0]), int(parts[1]), int(parts[2])))
    elif p.suffix.lower() == ".pal" and "JASC-PAL" in (lines[0] if lines else ""):
        for ln in lines[3:]:
            if not ln:
                continue
            parts = ln.split()
            if len(parts) >= 3:
                colors.append((int(parts[0]), int(parts[1]), int(parts[2])))
    else:  # .hex / plain hex list
        for ln in lines:
            h = ln.lstrip("#").strip()
            if len(h) == 6:
                try:
                    colors.append((int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)))
                except ValueError:
                    pass

    # dedupe keeping first occurrence
    seen = set()
    out = []
    for c in colors:
        if c in seen:
            warnings.append(f"duplicate palette colour {c} ignored")
            continue
        seen.add(c)
        out.append(c)
    if len(out) > 64:
        warnings.append(f"palette has {len(out)} colours (>64)")
    return out, warnings


def apply_bayer_dither(idx: np.ndarray, cell_lab: np.ndarray, palette: PaletteResult,
                       strength: float = 0.02) -> np.ndarray:
    """Optional 4x4 Bayer ordered dithering on OKLab L before nearest assignment."""
    if palette.k == 0:
        return idx
    bayer4 = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]], dtype=np.float64)
    h, w = idx.shape
    out = idx.copy()
    for y in range(h):
        for x in range(w):
            if out[y, x] == 0:
                continue
            t = (bayer4[y % 4, x % 4] + 0.5) / 16.0 - 0.5
            lab = cell_lab[y, x].copy()
            lab[0] += t * strength * 2
            d = np.sqrt(((palette.oklab - lab) ** 2).sum(axis=1))
            out[y, x] = int(np.argmin(d)) + 1
    return out
