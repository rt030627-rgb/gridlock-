"""v2.0 Step 4: semi-automatic parts split (proposal + non-destructive editing).

Pure numpy + Pillow.  Operates on an existing ``1x`` Indexed result
(``idx`` uint8, 0 = transparent, 1..N = palette index + 1).

Partition integrity invariant (checked by :func:`check_partition`):

* every transparent pixel (``idx == 0``) has ``part_id == 0``
* every opaque pixel (``idx > 0``) has exactly one ``part_id`` in ``1..K``
* part ids are contiguous ``1..K``

Compositing the per-part layers (``idx`` masked by ``part_map == p``) back
together reproduces the original index grid pixel-for-pixel.  The original
``1x`` sprite is never modified: a proposal is only a partition map, and the
user inspects / edits it before exporting.
"""

from __future__ import annotations

from typing import Any, Iterable, Sequence

from collections import deque

import numpy as np

from .color_space import srgb8_to_oklab
from .topology import label_components

PROPOSE_DEFAULTS = {
    "max_parts": 24,
    "min_part_px": 16,
    "conn8": True,
    "split_large": True,
    "split_min_island_px": 400,
    "color_split_delta_e": 0.16,
    # v2.0 Step 4 (scale-adaptive): how many pieces a large island is split
    # into by the distance-transform watershed.  2..16, default 8.
    "target_parts": 8,
    # watershed works on a downsampled copy whose long side is at most this
    "watershed_max_side": 400,
    # a colour seam (OKLab distance between neighbouring palette entries) this
    # large becomes a barrier the flood crosses only after open pixels
    "seam_delta_e": 0.10,
    # min part area as a fraction of the island area (scale-adaptive floor)
    "min_part_frac": 0.008,
    # v0.6.5: seeds whose saddle is >= this share of the smaller peak share one
    # body (no neck) and are merged instead of bisecting the torso
    "saddle_merge_ratio": 0.80,
}


# --- small helpers -----------------------------------------------------------

def _hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.strip().lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _bbox(mask: np.ndarray) -> list[int]:
    ys = np.flatnonzero(mask.any(axis=1))
    xs = np.flatnonzero(mask.any(axis=0))
    if ys.size == 0:
        return [0, 0, 0, 0]
    return [int(xs[0]), int(ys[0]), int(xs[-1] - xs[0] + 1), int(ys[-1] - ys[0] + 1)]


def _shift(arr: np.ndarray, dy: int, dx: int, fill=0) -> np.ndarray:
    out = np.full_like(arr, fill)
    h, w = arr.shape
    ys0, ys1 = max(0, dy), min(h, h + dy)
    xs0, xs1 = max(0, dx), min(w, w + dx)
    yd0, yd1 = max(0, -dy), min(h, h - dy)
    xd0, xd1 = max(0, -dx), min(w, w - dx)
    if ys1 > ys0 and xs1 > xs0:
        out[ys0:ys1, xs0:xs1] = arr[yd0:yd1, xd0:xd1]
    return out


def _erode(mask: np.ndarray, r: int) -> np.ndarray:
    m = mask.copy()
    for _ in range(r):
        m = m & _shift(m, 1, 0, False) & _shift(m, -1, 0, False) \
              & _shift(m, 0, 1, False) & _shift(m, 0, -1, False)
    return m


def _grow_labels(labels: np.ndarray, region: np.ndarray, steps: int) -> np.ndarray:
    """Grow labelled seeds into ``region`` (4-neighbourhood), up to ``steps`` rings."""
    lab = labels.copy()
    for _ in range(steps):
        unknown = region & (lab == 0)
        if not unknown.any():
            break
        cand = np.zeros_like(lab)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            cand = np.maximum(cand, _shift(lab, dy, dx, 0))
        lab = np.where(unknown & (cand > 0), cand, lab)
    return lab


def _fill_remaining(labels: np.ndarray, region: np.ndarray) -> np.ndarray:
    """Assign any unlabelled pixels of ``region`` to a neighbouring label (BFS)."""
    lab = labels.copy()
    guard = 0
    while True:
        unknown = region & (lab == 0)
        if not unknown.any():
            break
        cand = np.zeros_like(lab)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            cand = np.maximum(cand, _shift(lab, dy, dx, 0))
        nxt = np.where(unknown & (cand > 0), cand, lab)
        if np.array_equal(nxt, lab):
            # isolated island with no seed (should not happen): seed it here
            ys, xs = np.nonzero(unknown)
            nxt[ys[0], xs[0]] = int(lab.max()) + 1
        lab = nxt
        guard += 1
        if guard > 4096:
            break
    return lab


# --- proposal ----------------------------------------------------------------

def _families_for(idx: np.ndarray, palette_hex: Sequence[str], delta_e: float) -> np.ndarray:
    """Palette index -> colour-family id.  Families are greedily merged by OKLab."""
    fam = np.zeros(256, dtype=np.int32)
    vals = [int(v) for v in np.unique(idx[idx > 0])]
    if not vals:
        return fam
    labs = []
    for v in vals:
        h = palette_hex[v - 1] if v - 1 < len(palette_hex) else "#000000"
        labs.append(srgb8_to_oklab(_hex_to_rgb(h)))
    labs = np.asarray(labs, dtype=np.float64)
    reps: list[int] = []          # index into labs
    for i in range(len(vals)):
        d = np.sqrt(((labs[reps] - labs[i]) ** 2).sum(axis=1)) if reps else np.array([])
        if d.size and float(d.min()) <= delta_e:
            fam[vals[i]] = int(np.argmin(d)) + 1
        else:
            reps.append(i)
            fam[vals[i]] = len(reps)
    return fam


def _is_balanced(lab: np.ndarray, region: np.ndarray, max_dominant: float = 0.92) -> bool:
    """Reject a split where one piece swallowed almost everything.

    A meaningful proposal leaves at least two pieces of substance: the largest
    piece holds at most ``max_dominant`` of the region and the second largest
    at least 8% of it (or 4x min_part_px, whichever is smaller).
    """
    sizes = sorted((int(c) for c in np.bincount(lab[region].ravel())[1:] if c > 0), reverse=True)
    if len(sizes) < 2:
        return False
    area = int(region.sum())
    return sizes[0] <= max_dominant * area and sizes[1] >= max(16, 0.05 * area)



# --- scale-adaptive watershed engine (v2.0 Step 4 upgrade) --------------------
#
# The original proposal only eroded an island 1..10 px.  On a 672x378 sprite
# with 70k opaque pixels every limb joint is 10-35 px wide, so a 1-2 px
# erosion never separated anything and the whole silhouette stayed one part.
# The engine below is scale-adaptive: it measures the island's own thickness
# with a distance transform, picks core lobes where the body is thick, and
# grows them back with a priority flood weighted by that thickness so the
# boundary lands on the neck (the ridge between two cores) instead of an
# arbitrary straight cut.  Colour seams (dark outlines) are crossed last.

def _watershed_shift(a: np.ndarray, dy: int, dx: int, fill=0) -> np.ndarray:
    out = np.full_like(a, fill)
    h, w = a.shape[:2]
    ys0, ys1 = max(0, dy), min(h, h + dy)
    xs0, xs1 = max(0, dx), min(w, w + dx)
    yd0, yd1 = max(0, -dy), min(h, h - dy)
    xd0, xd1 = max(0, -dx), min(w, w - dx)
    if ys1 > ys0 and xs1 > xs0:
        out[ys0:ys1, xs0:xs1] = a[yd0:yd1, xd0:xd1]
    return out


def _downsample_mask(mask: np.ndarray, f: int) -> np.ndarray:
    if f <= 1:
        return mask
    h, w = mask.shape
    hs, ws = (h + f - 1) // f, (w + f - 1) // f
    pad = np.zeros((hs * f, ws * f), dtype=bool)
    pad[:h, :w] = mask
    return pad.reshape(hs, f, ws, f).any(axis=(1, 3))


def _upsample_labels(a: np.ndarray, f: int, shape: tuple[int, int]) -> np.ndarray:
    if f <= 1:
        return a
    h, w = shape
    return np.repeat(np.repeat(a, f, axis=0), f, axis=1)[:h, :w]


def _edt_chamfer(mask: np.ndarray) -> np.ndarray:
    """Distance to the nearest background pixel (chamfer 1 / sqrt(2)), pure numpy."""
    inf = 1e6
    d = np.where(mask, inf, 0.0).astype(np.float32)
    nb = mask & ~(_watershed_shift(mask, 1, 0, False) & _watershed_shift(mask, -1, 0, False)
                  & _watershed_shift(mask, 0, 1, False) & _watershed_shift(mask, 0, -1, False))
    d[nb] = 1.0
    steps = ((1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
             (1, 1, 1.4142), (1, -1, 1.4142), (-1, 1, 1.4142), (-1, -1, 1.4142))
    for _ in range(10000):
        m = d.copy()
        for dy, dx, c in steps:
            m = np.minimum(m, _watershed_shift(d, dy, dx, inf) + c)
        nxt = np.where(mask, np.minimum(d, m), 0.0)
        if np.array_equal(nxt, d):
            break
        d = nxt
    return d


def _seam_barrier(idx: np.ndarray, palette_hex: Sequence[str], delta_e: float) -> np.ndarray:
    """Pixels on a strong colour seam (an internal outline): crossed last."""
    if delta_e <= 0:
        return np.zeros(idx.shape, dtype=bool)
    vals = [int(v) for v in np.unique(idx[idx > 0])]
    if not vals:
        return np.zeros(idx.shape, dtype=bool)
    lab = np.zeros((256, 3), dtype=np.float64)
    for v in vals:
        hx = palette_hex[v - 1] if v - 1 < len(palette_hex) else "#000000"
        lab[v] = srgb8_to_oklab(_hex_to_rgb(hx))
    L = lab[idx]
    bar = np.zeros(idx.shape, dtype=bool)
    h, w = idx.shape
    for dy, dx in ((1, 0), (0, 1)):
        nb_idx = np.zeros_like(idx)
        nb_L = np.zeros_like(L)
        nb_idx[:h - dy, :w - dx] = idx[dy:, dx:]
        nb_L[:h - dy, :w - dx] = L[dy:, dx:]
        d = np.sqrt(((L - nb_L) ** 2).sum(axis=2))
        bar |= (idx != nb_idx) & (idx > 0) & (nb_idx > 0) & (d > delta_e)
    return bar


def _nms_peaks(D: np.ndarray, mask: np.ndarray, sep: float, kmax: int) -> list[tuple[int, int]]:
    """Greedy non-maximum suppression of distance-transform peaks."""
    ys, xs = np.nonzero(mask)
    order = np.argsort(-D[ys, xs])
    out: list[tuple[int, int]] = []
    sep2 = sep * sep
    for i in order:
        y, x = int(ys[i]), int(xs[i])
        if all((y - a) ** 2 + (x - b) ** 2 >= sep2 for a, b in out):
            out.append((y, x))
            if len(out) >= kmax:
                break
    return out


def _flood_labels(mask: np.ndarray, D: np.ndarray, seeds: np.ndarray,
                  barrier: np.ndarray | None = None) -> np.ndarray:
    """Priority flood: fill from high D (thick core) down, ridges last."""
    lv = np.round(D).astype(np.int32)

    def run(lab: np.ndarray, free: np.ndarray) -> np.ndarray:
        for t in np.unique(lv[free])[::-1]:
            ring = free & (lab == 0) & (lv == t)
            if not ring.any():
                continue
            for _ in range(4096):
                cand = np.zeros_like(lab)
                for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    cand = np.maximum(cand, _watershed_shift(lab, dy, dx, 0))
                nxt = np.where(ring & (lab == 0) & (cand > 0), cand, lab)
                if np.array_equal(nxt, lab):
                    break
                lab = nxt
        return lab

    lab = seeds.astype(np.int32).copy()
    if barrier is not None and barrier.any():
        lab = run(lab, mask & ~barrier)
    lab = run(lab, mask)
    return lab


def _grow_any(lab: np.ndarray, free: np.ndarray) -> np.ndarray:
    for _ in range(4096):
        unk = free & (lab == 0)
        if not unk.any():
            return lab
        cand = np.zeros_like(lab)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            cand = np.maximum(cand, _watershed_shift(lab, dy, dx, 0))
        nxt = np.where(unk & (cand > 0), cand, lab)
        if np.array_equal(nxt, lab):
            return lab
        lab = nxt
    return lab


def _merge_small(lab: np.ndarray, mask: np.ndarray, min_area: int) -> np.ndarray:
    """Absorb pieces below ``min_area`` into their largest neighbour."""
    lab = lab.copy()
    for _ in range(64):
        ids = [int(i) for i in np.unique(lab[mask]) if i > 0]
        if len(ids) < 2:
            break
        sizes = {i: int((lab == i).sum()) for i in ids}
        small = [i for i in ids if sizes[i] < min_area]
        if not small or len(small) == len(ids):
            break
        for s in small:
            m = lab == s
            nb = np.zeros_like(lab)
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nb = np.maximum(nb, _watershed_shift(lab, dy, dx, 0))
            vals = nb[m]
            vals = vals[(vals > 0) & (vals != s)]
            if vals.size:
                cand = [int(v) for v in np.unique(vals)]
                lab[m] = max(cand, key=lambda v: sizes.get(v, 0))
    return lab


def _relabel(lab: np.ndarray, mask: np.ndarray) -> np.ndarray:
    ids = [int(i) for i in np.unique(lab[mask]) if i > 0]
    lut = np.zeros(int(lab.max()) + 1, dtype=np.int32)
    for k, i in enumerate(ids, start=1):
        lut[i] = k
    return lut[lab]


def _island_contrast(idx: np.ndarray, palette_hex: Sequence[str], mask: np.ndarray) -> float:
    """v0.6.5: mean OKLab spread of the colours inside ``mask`` (0 = flat)."""
    vals = [int(v) for v in np.unique(idx[mask]) if v > 0]
    if len(vals) < 2:
        return 0.0
    lab = np.zeros((256, 3), dtype=np.float64)
    for v in vals:
        hx = palette_hex[v - 1] if v - 1 < len(palette_hex) else "#000000"
        lab[v] = srgb8_to_oklab(_hex_to_rgb(hx))
    L = lab[idx[mask]]
    mu = L.mean(axis=0)
    return float(np.sqrt(((L - mu) ** 2).sum(axis=1)).mean())


def _gradient_cost(idx: np.ndarray, palette_hex: Sequence[str],
                   delta_e: float = 0.10,
                   ref_override: float | None = None) -> np.ndarray:
    """v0.6.5: per-pixel crossing cost from the OKLab colour gradient.

    A dark outline or colour seam between two pixels gets a quadratic penalty,
    so a geodesic flood crosses the seam only after travelling through open
    colour.  Returns a float32 (H, W) map, 1.0 on flat colour.
    """
    vals = [int(v) for v in np.unique(idx[idx > 0])]
    g = np.zeros(idx.shape, dtype=np.float32)
    if not vals:
        return np.ones(idx.shape, dtype=np.float32)
    lab = np.zeros((256, 3), dtype=np.float64)
    for v in vals:
        hx = palette_hex[v - 1] if v - 1 < len(palette_hex) else "#000000"
        lab[v] = srgb8_to_oklab(_hex_to_rgb(hx))
    L = lab[idx]
    h, w = idx.shape
    for dy, dx in ((1, 0), (0, 1)):
        nb = np.zeros_like(L); nbi = np.zeros_like(idx)
        nb[:h - dy, :w - dx] = L[dy:, dx:]
        nbi[:h - dy, :w - dx] = idx[dy:, dx:]
        d = np.sqrt(((L - nb) ** 2).sum(axis=-1))
        d = np.where((nbi > 0) & (idx > 0), d, 0.0)
        g = np.maximum(g, d.astype(np.float32))
    ref = max(float(ref_override if ref_override is not None else delta_e), 1e-6)
    cost = 1.0 + 30.0 * (g / ref) ** 2
    return np.minimum(cost, 50.0).astype(np.float32)


def _gradient_ref(idx: np.ndarray, palette_hex: Sequence[str],
                  mask: np.ndarray, delta_e: float) -> float:
    """v0.6.5: scale-adaptive edge reference for a low-contrast island.

    A cloud or a smooth building wall has gradients well below ``delta_e``;
    using the island's own strong-gradient scale (90th percentile, floored at
    ``delta_e``) makes its real internal edges act as barriers instead of
    letting the flood cut straight through.
    """
    vals = [int(v) for v in np.unique(idx[mask]) if v > 0]
    if len(vals) < 2:
        return float(delta_e)
    lab = np.zeros((256, 3), dtype=np.float64)
    for v in vals:
        hx = palette_hex[v - 1] if v - 1 < len(palette_hex) else "#000000"
        lab[v] = srgb8_to_oklab(_hex_to_rgb(hx))
    L = lab[idx]
    h, w = idx.shape
    g = np.zeros((h, w), dtype=np.float32)
    for dy, dx in ((1, 0), (0, 1)):
        nb = np.zeros_like(L); nbi = np.zeros_like(idx)
        nb[:h - dy, :w - dx] = L[dy:, dx:]
        nbi[:h - dy, :w - dx] = idx[dy:, dx:]
        d = np.sqrt(((L - nb) ** 2).sum(axis=-1))
        d = np.where((nbi > 0) & (idx > 0), d, 0.0)
        g = np.maximum(g, d.astype(np.float32))
    gv = g[mask]
    if gv.size == 0:
        return float(delta_e)
    q = float(np.quantile(gv[gv > 0], 0.90)) if (gv > 0).any() else 0.0
    return max(float(delta_e), q)


def _geodesic_flood(mask: np.ndarray, seeds_xy: list[tuple[int, int]],
                    cost: np.ndarray, max_iter: int = 400) -> np.ndarray:
    """Multi-source shortest-path flood over ``mask`` with per-pixel cost.

    Pure numpy relaxation (no scipy): every pass relaxes the four
    neighbourhoods at once until the labels stop changing.  Seam pixels have a
    high crossing cost, so a part stops at an outline instead of crossing it.
    """
    inf = np.float32(1e9)
    dist = np.full(mask.shape, inf, dtype=np.float32)
    lab = np.zeros(mask.shape, dtype=np.int32)
    for k, (y, x) in enumerate(seeds_xy, start=1):
        dist[y, x] = 0.0
        lab[y, x] = k
    h, w = mask.shape
    for _ in range(max_iter):
        changed = False
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ys0, ys1 = max(0, dy), min(h, h + dy)
            xs0, xs1 = max(0, dx), min(w, w + dx)
            yd0, yd1 = max(0, -dy), min(h, h - dy)
            xd0, xd1 = max(0, -dx), min(w, w - dx)
            nd = np.full(mask.shape, inf, dtype=np.float32)
            nl = np.zeros(mask.shape, dtype=np.int32)
            nd[ys0:ys1, xs0:xs1] = dist[yd0:yd1, xd0:xd1] + cost[yd0:yd1, xd0:xd1]
            nl[ys0:ys1, xs0:xs1] = lab[yd0:yd1, xd0:xd1]
            better = (nd < dist) & (nl > 0) & mask
            if better.any():
                dist = np.where(better, nd, dist)
                lab = np.where(better, nl, lab)
                changed = True
        if not changed:
            break
    return lab


def _saddle_merge(sm: np.ndarray, D: np.ndarray,
                  seeds_xy: list[tuple[int, int]],
                  ratio: float = 0.80) -> list[tuple[int, int]]:
    """v0.6.5: drop seeds that sit in the same thick body (no real neck).

    A distance-transform peak inside a uniform torso is not a limb: the flood
    would bisect the torso with a straight cut.  Flood without barriers, read
    the saddle (highest D on the basin boundary) between every adjacent pair,
    and merge a pair when its saddle is close to the smaller peak
    (>= ``ratio`` x min(peak)).  A real neck has a low saddle and survives.
    """
    if len(seeds_xy) < 2:
        return seeds_xy
    n = len(seeds_xy)
    peak = np.array([float(D[y, x]) for y, x in seeds_xy])
    sd = np.zeros(sm.shape, dtype=np.int32)
    for k, (y, x) in enumerate(seeds_xy, start=1):
        sd[y, x] = k
    lab = _flood_labels(sm, D, sd, barrier=None)
    h, w = sm.shape
    saddles: dict[tuple[int, int], float] = {}
    for dy, dx in ((1, 0), (0, 1)):
        a = lab[:h - dy, :w - dx]; b = lab[dy:, dx:]
        da = D[:h - dy, :w - dx]; db = D[dy:, dx:]
        m = (a > 0) & (b > 0) & (a != b)
        if not m.any():
            continue
        for aa, bb, lv in zip(a[m].tolist(), b[m].tolist(),
                              np.minimum(da[m], db[m]).tolist()):
            key = (min(aa, bb), max(aa, bb))
            if lv > saddles.get(key, -1.0):
                saddles[key] = float(lv)
    groups = {k: [k] for k in range(1, n + 1)}
    for _ in range(n):
        best = None
        for (a, b), lvl in saddles.items():
            ga = [k for k, v in groups.items() if a in v]
            gb = [k for k, v in groups.items() if b in v]
            if not ga or not gb or ga[0] == gb[0]:
                continue
            ga, gb = ga[0], gb[0]
            if lvl >= ratio * min(peak[ga - 1], peak[gb - 1]):
                if best is None or lvl > best[0]:
                    best = (lvl, ga, gb)
        if best is None:
            break
        _, ga, gb = best
        keep, drop = (ga, gb) if peak[ga - 1] >= peak[gb - 1] else (gb, ga)
        groups[keep] += groups.pop(drop)
    return [seeds_xy[max(mem, key=lambda m: peak[m - 1]) - 1] for mem in groups.values()]


def _cleanup_fragments(lab: np.ndarray, mask: np.ndarray, min_area: int) -> np.ndarray:
    """v0.6.5: every part is one connected piece — absorb stray fragments.

    A 1-px pixel of a part disconnected from its body (the 'phantom' shard the
    owner saw) is moved into the neighbour part it touches most.  A fragment
    with no neighbour at all is cleared so ``_grow_any`` re-fills it.
    """
    out = lab.copy()
    ids = [int(i) for i in np.unique(out[mask]) if i > 0]
    h, w = out.shape
    for pid in ids:
        m = out == pid
        comp, n = label_components(m, conn8=True)
        if n <= 1:
            continue
        sizes = np.bincount(comp.ravel())[1:]
        main = int(np.argmax(sizes)) + 1
        for c in range(1, n + 1):
            if c == main:
                continue
            frag = comp == c
            nb = np.zeros_like(out)
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1),
                           (1, 1), (1, -1), (-1, 1), (-1, -1)):
                ys0, ys1 = max(0, dy), min(h, h + dy)
                xs0, xs1 = max(0, dx), min(w, w + dx)
                yd0, yd1 = max(0, -dy), min(h, h - dy)
                xd0, xd1 = max(0, -dx), min(w, w - dx)
                nb[ys0:ys1, xs0:xs1] = np.maximum(nb[ys0:ys1, xs0:xs1],
                                                  out[yd0:yd1, xd0:xd1])
            vals = nb[frag]
            vals = vals[(vals > 0) & (vals != pid)]
            if vals.size:
                cnt = np.bincount(vals)
                out[frag] = int(np.argmax(cnt))
            else:
                out[frag] = 0
    # a fragment that touched nothing is filled from the nearest part instead
    # of staying an empty hole (which would break the partition invariant)
    if (out[mask] == 0).any() and (out > 0).any():
        out = _grow_any(out, np.ones(out.shape, dtype=bool))
        out = np.where(mask, out, 0).astype(np.int32)
        left = mask & (out == 0)
        if left.any():
            # still isolated from every label: take the most common label
            ids = out[out > 0]
            out[left] = int(np.bincount(ids).argmax())
    return out


def _cap_parts(lab: np.ndarray, island: np.ndarray, min_px: int,
               k: int) -> np.ndarray | None:
    """v0.6.5: keep the k largest pieces (>= min_px), absorb the rest.

    Every strategy (watershed, bottleneck, colour family) funnels through here,
    so the single-piece-per-part cleanup runs for all of them: a stray 1-px
    fragment of a part is moved to the neighbour it touches (a 'phantom shard').
    """
    h, w = island.shape
    ids = [int(i) for i in np.unique(lab[island]) if i > 0]
    sizes = sorted(((int((lab == i).sum()), i) for i in ids), reverse=True)
    big = [i for c, i in sizes if c >= min_px]
    if len(big) < 2:
        return None
    keep = set(big[:k])
    # drop the kept ids from the map, then re-add them so absorb can grow them
    out = np.where(np.isin(lab, list(keep)), lab, 0)
    out = _fill_remaining(out, island)
    out = _absorb_small(out, island, min_px)
    out = _cleanup_fragments(out, island, min_px)
    if (out[island] == 0).any():
        out = _grow_any(out, np.ones(out.shape, dtype=bool))
    ids2 = [int(i) for i in np.unique(out[island]) if i > 0]
    if len(ids2) < 2:
        return None
    _, inv = np.unique(out[island], return_inverse=True)
    res = np.zeros((h, w), dtype=np.int32)
    res[island] = inv + 1
    return res


def _absorb_orphans(lab: np.ndarray, mask: np.ndarray,
                    orphan_ids: Sequence[int]) -> np.ndarray:
    """v0.6.5: give detached fragments of an aggregate part to the nearest part.

    A 'specks'/'misc' aggregate is a bundle of islands that touch nothing; when
    its total is below the scale-adaptive minimum it is not a real part, so its
    pixels join the nearest labelled part instead of being listed as a phantom.
    """
    ids = [int(i) for i in orphan_ids if int(i) > 0]
    if not ids:
        return lab
    orphan = np.isin(lab, ids) & mask
    if not orphan.any():
        return lab
    base = np.where(orphan, 0, lab).astype(np.int32)
    if not (base > 0).any():
        return lab
    # grow through the whole canvas (nearest labelled part by 4-neighbour
    # distance) but keep the result on opaque pixels only
    grown = _grow_any(base, np.ones(lab.shape, dtype=bool))
    return np.where(mask, grown, 0).astype(np.int32)


def _watershed_split(island: np.ndarray, idx: np.ndarray, palette_hex: Sequence[str],
                     opts: dict[str, Any], budget: int) -> np.ndarray | None:
    """Scale-adaptive split: distance-transform peaks + priority flood.

    v0.6.5: two seed strategies run on the same downsampled island and the one
    whose inter-part boundary sits on more internal outline (seam) pixels wins:

    * **lobe seeds** — connected components of (island minus the colour-seam
      barrier) are the parts an outline already separates; each keeps one
      distance-transform peak as its seed and the barrier pixels are filled
      last, so the cut snaps onto the dark outline instead of crossing it.
    * **D-peak seeds** — the previous distance-transform peak NMS flood, used
      when the sprite has no strong seams (or the lobe split is unbalanced).

    Returns a label map (0..k, k>=2) over ``island`` or ``None``.
    """
    area = int(island.sum())
    if budget < 2 or area < 8:
        return None
    h, w = island.shape
    max_side = int(opts.get("watershed_max_side", 400))
    f = max(1, int(np.ceil(max(h, w) / max_side))) if max(h, w) > max_side else 1
    sm = _downsample_mask(island, f)
    D = _edt_chamfer(sm) * f
    mx = float(D.max()) if D.size else 0.0
    if mx < 3.0:
        return None
    # scale-adaptive minimum piece area: fraction of the island, at least min_part_px
    min_area = max(int(opts["min_part_px"]), int(area * float(opts.get("min_part_frac", 0.008))))
    target = min(int(budget), max(2, int(opts.get("target_parts", 8))))
    bar = _seam_barrier(idx, palette_hex, float(opts.get("seam_delta_e", 0.10)))
    bar_sm = _downsample_mask(bar, f) if f > 1 else bar

    def _finish(lab: np.ndarray) -> np.ndarray | None:
        full = _upsample_labels(lab, f, (h, w))
        full = np.where(island, full, 0).astype(np.int32)
        full = _grow_any(full, island)
        full = _merge_small(full, island, min_area)
        # v0.6.5: a part must be one connected piece — absorb stray fragments
        # (the 1-px 'phantom' shard) into the neighbour they touch most
        full = _cleanup_fragments(full, island, min_area)
        full = _grow_any(full, island)
        full = _relabel(full, island)
        return full if int(full.max()) >= 2 else None

    cands: list[np.ndarray] = []

    # --- 1) outline-lobe seeds (v0.6.5 boundary refinement) -------------------
    if bar.any():
        # thicken the barrier by one pixel so a 1 px outline becomes a solid
        # wall the flood cannot slip around, then look at the pieces it leaves
        thick = _dilate1(bar)
        tsm = _downsample_mask(thick, f) if f > 1 else thick
        lobes = sm & ~tsm
        lab0, n = label_components(lobes, conn8=True)
        if n >= 2:
            counts = np.bincount(lab0.ravel())[1:]
            sm_area = max(1.0, float(f) * float(f))
            lobe_min = max(2.0, min_area / sm_area)
            order = np.argsort(-counts)
            seeds = np.zeros(sm.shape, dtype=np.int32)
            k = 0
            for li in order:
                if counts[li] < lobe_min or k >= target:
                    break
                ys, xs = np.nonzero(lab0 == (li + 1))
                j = int(np.argmax(D[ys, xs]))
                k += 1
                seeds[ys[j], xs[j]] = k
            if k >= 2:
                lab = _grow_any(seeds, sm & ~tsm)
                lab = _grow_any(lab, sm)
                fin = _finish(lab)
                if fin is not None:
                    cands.append(fin)
                    # a lobe split whose cut already follows the outline well
                    # AND leaves no giant piece is the answer: skip the
                    # (slower) D-peak candidate
                    if (_is_balanced(fin, island)
                            and _boundary_on_seam(fin, island, thick) >= 0.5
                            and float(np.bincount(fin[island]).max()) / float(max(1, area)) <= 0.45):
                        return fin
            # too few outline lobes (a sprite with only one or two seams):
            # subdivide the largest lobes by adding distance-transform peaks
            # inside them until ``target`` seeds exist
            if 1 <= k < target:
                big = [li for li in order if counts[li] >= lobe_min]
                for li in big[:3]:
                    if k >= target:
                        break
                    m = lab0 == (li + 1)
                    ys, xs = np.nonzero(m)
                    if ys.size < 4:
                        continue
                    dmax = float(D[ys, xs].max())
                    sep = max(3.0, dmax * 0.45)
                    sub = np.where(m, D, 0.0)
                    used = [(int(ys[int(np.argmax(D[ys, xs]))]),
                             int(xs[int(np.argmax(D[ys, xs]))]))]
                    for (py, px) in _nms_peaks(sub, m, sep, 2):
                        if k >= target:
                            break
                        if any((py - y) ** 2 + (px - x) ** 2 < sep * sep for y, x in used):
                            continue
                        k += 1
                        seeds[py, px] = k
                        used.append((py, px))
                if k >= 2:
                    lab = _grow_any(seeds, sm & ~tsm)
                    lab = _grow_any(lab, sm)
                    fin = _finish(lab)
                    if fin is not None:
                        cands.append(fin)

    # --- 2) distance-transform peak seeds (v0.6.5: geodesic seam-following) ---
    sep = max(3.0, mx * 0.45)
    seeds_xy = _nms_peaks(D, sm, sep, max(2, target))
    if len(seeds_xy) < 2:
        # fall back to a smaller separation so we still find a neck
        seeds_xy = _nms_peaks(D, sm, max(2.0, mx * 0.25), max(2, target))
    # v0.6.5: merge seeds that share one thick body (a saddle nearly as high as
    # the smaller peak is not a neck) so the flood does not bisect a torso
    seeds_xy = _saddle_merge(sm, D, seeds_xy, float(opts.get("saddle_merge_ratio", 0.80)))
    if len(seeds_xy) >= 2:
        # v0.6.5: flood on the colour-gradient cost so the cut follows dark
        # outlines / colour seams instead of cutting straight across a body
        # v0.6.5: on a low-contrast island (cloud, flat wall) the island's own
        # strong-gradient scale becomes the edge reference so real edges still
        # act as barriers and the cut does not slice straight through.
        d_seam = float(opts.get("seam_delta_e", 0.10))
        ref_g = d_seam
        if _island_contrast(idx, palette_hex, island) < 0.12:
            ref_g = _gradient_ref(idx, palette_hex, island, d_seam)
        cost_full = _gradient_cost(idx, palette_hex, d_seam, ref_override=ref_g)
        if f > 1:
            pad_h = sm.shape[0] * f
            pad_w = sm.shape[1] * f
            gp = np.ones((pad_h, pad_w), dtype=np.float32)
            gp[:h, :w] = cost_full
            cost_sm = gp.reshape(sm.shape[0], f, sm.shape[1], f).max(axis=(1, 3))
        else:
            cost_sm = cost_full
        lab = _geodesic_flood(sm, seeds_xy, cost_sm)
        fin = _finish(lab)
        if fin is not None:
            cands.append(fin)
        # keep the old thickness flood as a second candidate (a sprite whose
        # gradient is uniform still gets the distance-transform watershed)
        seeds = np.zeros(D.shape, dtype=np.int32)
        for k, (y, x) in enumerate(seeds_xy, start=1):
            seeds[y, x] = k
        lab2 = _flood_labels(sm, D, seeds, barrier=bar_sm)
        fin2 = _finish(lab2)
        if fin2 is not None:
            cands.append(fin2)

    if not cands:
        return None
    if len(cands) == 1:
        return cands[0]
    # keep balanced candidates first (a lobe split that leaves one giant part
    # is not a split); then among well-balanced ones prefer the cut that
    # follows the outline most; otherwise fall back to the most balanced.
    near = _dilate1(bar)

    def _largest_share(c: np.ndarray) -> float:
        return float(np.bincount(c[island]).max()) / float(max(1, area))

    bal = [c for c in cands if _is_balanced(c, island)]
    pool = bal or cands
    good = [c for c in pool if _largest_share(c) <= 0.45]
    # v0.6.5: prefer the cut that follows an outline (seam) and is NOT a
    # ruler-straight run across the body (a cloud/building must not be halved
    # by a horizontal line when a wavy cut exists)
    def _score(c: np.ndarray) -> tuple:
        seam = _boundary_on_seam(c, island, near)
        straight = _straight_ratio(c, island)
        return (seam - 0.6 * max(0.0, straight - 0.35), -straight, int(c.max()))
    if good:
        return max(good, key=_score)
    return min(pool, key=lambda c: (_largest_share(c), -_boundary_on_seam(c, island, near)))


def _dilate1(mask: np.ndarray) -> np.ndarray:
    out = mask.copy()
    out[:-1, :] |= mask[1:, :]
    out[1:, :] |= mask[:-1, :]
    out[:, :-1] |= mask[:, 1:]
    out[:, 1:] |= mask[:, :-1]
    return out


def _boundary_mask(lab: np.ndarray, island: np.ndarray) -> np.ndarray:
    """Pixels of ``island`` that touch a different part id (4-neighbour)."""
    b = np.zeros(lab.shape, dtype=bool)
    b[:-1, :] |= (lab[:-1, :] != lab[1:, :]) & island[:-1, :] & island[1:, :]
    b[1:, :] |= (lab[:-1, :] != lab[1:, :]) & island[:-1, :] & island[1:, :]
    b[:, :-1] |= (lab[:, :-1] != lab[:, 1:]) & island[:, :-1] & island[:, 1:]
    b[:, 1:] |= (lab[:, :-1] != lab[:, 1:]) & island[:, :-1] & island[:, 1:]
    return b


def _boundary_on_seam(lab: np.ndarray, island: np.ndarray, bar: np.ndarray) -> float:
    """Share of inter-part boundary pixels that sit on an internal outline."""
    if not bar.any():
        return 0.0
    b = _boundary_mask(lab, island)
    n = int(b.sum())
    if n == 0:
        return 0.0
    return float((b & bar).sum()) / float(n)


def _straight_ratio(lab: np.ndarray, island: np.ndarray) -> float:
    """v0.6.5: share of boundary pixels that sit on a perfectly straight run."""
    b = _boundary_mask(lab, island)
    n = int(b.sum())
    if n == 0:
        return 0.0
    up = np.zeros_like(b); up[1:, :] = b[:-1, :]
    dn = np.zeros_like(b); dn[:-1, :] = b[1:, :]
    lf = np.zeros_like(b); lf[:, 1:] = b[:, :-1]
    rt = np.zeros_like(b); rt[:, :-1] = b[:, 1:]
    straight = b & ((up & dn) | (lf & rt))
    return float(straight.sum()) / float(n)


def _seam_edges(idx: np.ndarray, palette_hex: Sequence[str], delta_e: float) -> np.ndarray:
    """Both sides of every strong colour seam (symmetric, for reporting)."""
    if delta_e <= 0:
        return np.zeros(idx.shape, dtype=bool)
    vals = [int(v) for v in np.unique(idx[idx > 0])]
    if not vals:
        return np.zeros(idx.shape, dtype=bool)
    lab = np.zeros((256, 3), dtype=np.float64)
    for v in vals:
        hx = palette_hex[v - 1] if v - 1 < len(palette_hex) else "#000000"
        lab[v] = srgb8_to_oklab(_hex_to_rgb(hx))
    L = lab[idx]
    out = np.zeros(idx.shape, dtype=bool)
    h, w = idx.shape
    for dy, dx in ((1, 0), (0, 1)):
        nb_idx = np.zeros_like(idx)
        nb_L = np.zeros_like(L)
        nb_idx[:h - dy, :w - dx] = idx[dy:, dx:]
        nb_L[:h - dy, :w - dx] = L[dy:, dx:]
        d = np.sqrt(((L - nb_L) ** 2).sum(axis=2))
        e = (idx != nb_idx) & (idx > 0) & (nb_idx > 0) & (d > delta_e)
        out |= e
        e2 = np.zeros_like(e)
        e2[dy:, dx:] = e[:h - dy, :w - dx]
        out |= e2
    return out


def boundary_metrics(idx: np.ndarray, palette_hex: Sequence[str],
                     part_map: np.ndarray, seam_delta_e: float = 0.10) -> dict[str, float]:
    """v0.6.5: how well the inter-part boundary follows internal outlines.

    ``on_seam_ratio``  — boundary pixels that are themselves on a colour seam
    ``near_seam_ratio`` — boundary pixels on or next to (1 px) a colour seam
    ``straight_ratio`` — boundary pixels whose two opposite 4-neighbours are
    both boundary (a straight horizontal/vertical cut segment)
    """
    idx = np.asarray(idx)
    island = idx > 0
    pm = np.asarray(part_map)
    bar = _seam_edges(idx, palette_hex, seam_delta_e)
    b = _boundary_mask(pm, island)
    n = int(b.sum())
    if n == 0:
        return {"boundary_px": 0.0, "on_seam_ratio": 0.0,
                "near_seam_ratio": 0.0, "straight_ratio": 0.0}
    near = _dilate1(bar)
    up = np.zeros_like(b); up[1:, :] = b[:-1, :]
    dn = np.zeros_like(b); dn[:-1, :] = b[1:, :]
    lf = np.zeros_like(b); lf[:, 1:] = b[:, :-1]
    rt = np.zeros_like(b); rt[:, :-1] = b[:, 1:]
    straight = b & ((up & dn) | (lf & rt))
    return {
        "boundary_px": float(n),
        "on_seam_ratio": float((b & bar).sum()) / float(n),
        "near_seam_ratio": float((b & near).sum()) / float(n),
        "straight_ratio": float(straight.sum()) / float(n),
    }


def _split_island(island: np.ndarray, idx: np.ndarray, palette_hex: Sequence[str],
                  opts: dict[str, Any], budget: int) -> tuple[np.ndarray, str]:
    """Try to split one connected island into at most ``budget`` pieces.

    Strategy order: (1) morphological bottleneck separation — erode until the
    body breaks into 2+ substantial pieces, then grow the seeds back;
    (2) colour-family regions — connected components inside each OKLab colour
    family (a dragon's body, wings, flames and eyes land in different
    families).  Tiny fragments are always absorbed into a neighbour so a
    complex sprite never shatters into hundreds of 1-2 px shards.
    Returns ``(label map 0..m, source)``.
    """
    h, w = island.shape
    area = int(island.sum())
    min_px = int(opts["min_part_px"])
    budget = max(1, int(budget))
    whole = np.zeros((h, w), dtype=np.int32)
    whole[island] = 1
    if not opts.get("split_large") or area < int(opts["split_min_island_px"]) or budget < 2:
        return whole, "island"
    # v0.6.5: a near-uniform island (cloud, flat wall, plain backdrop) has no
    # colour seam — the watershed / colour-family splits would just slice it
    # at random.  Only a real morphological neck (bottleneck) may split it.
    low_contrast = _island_contrast(idx, palette_hex, island) < 0.05

    def _cap(lab: np.ndarray, k: int) -> np.ndarray | None:
        """Keep the k largest pieces (>= min_px) and absorb the rest."""
        return _cap_parts(lab, island, min_px, k)

    candidates: list[tuple[np.ndarray, str]] = []

    # 0) scale-adaptive distance-transform watershed (v2.0 Step 4 upgrade):
    #    works on 64x64 sprites and 672x378 dragons alike because every
    #    threshold is derived from the island's own thickness.
    if not low_contrast:
        ws = _watershed_split(island, idx, palette_hex, opts, budget)
        if ws is not None and _is_balanced(ws, island):
            capped = _cap(ws, budget)
            if capped is not None:
                return capped, "watershed"

    # 1) bottleneck separation
    max_r = int(opts.get("bottleneck_max_radius", 10))
    for r in range(1, max_r + 1):
        er = _erode(island, r)
        if not er.any():
            break
        seeds, n = label_components(er, conn8=True)
        if n < 2:
            continue
        counts = np.bincount(seeds.ravel())[1:]
        big = [i + 1 for i, c in enumerate(counts) if c >= min_px]
        if len(big) < 2:
            continue
        seeds = np.where(np.isin(seeds, big[:budget]), seeds, 0)
        full = _grow_labels(seeds, island, r + 2)
        full = _fill_remaining(full, island)
        full = _absorb_small(full, island, min_px)
        capped = _cap(full, budget)
        if capped is not None and _is_balanced(capped, island):
            candidates.append((capped, "bottleneck"))
            break

    # 2) colour-family regions
    fam = _families_for(idx, palette_hex, float(opts["color_split_delta_e"])) if not low_contrast else np.zeros_like(idx)
    fidx = fam[idx]
    combined = np.zeros((h, w), dtype=np.int32)
    nxt = 0
    for f in [int(x) for x in np.unique(fidx[island]) if x > 0]:
        fm = island & (fidx == f)
        if not fm.any():
            continue
        sub, n = label_components(fm, conn8=True)
        counts = np.bincount(sub.ravel())[1:]
        for b in range(1, n + 1):
            if counts[b - 1] >= min_px:
                nxt += 1
                combined[sub == b] = nxt
    if nxt >= 2:
        combined = _fill_remaining(combined, island)
        combined = _absorb_small(combined, island, min_px)
        capped = _cap(combined, budget)
        if capped is not None and _is_balanced(capped, island):
            candidates.append((capped, "region"))
    if candidates:
        # prefer the richer proposal: more pieces (both already passed the
        # balance check, so neither is a "one piece swallowed everything" split)
        candidates.sort(key=lambda c: (-int(c[0].max()), c[1] != "region"))
        return candidates[0]
    return whole, "island"


def _absorb_small(labels: np.ndarray, region: np.ndarray, min_px: int) -> np.ndarray:
    """Merge label components smaller than ``min_px`` into a neighbouring label."""
    lab = labels.copy()
    for _ in range(8):
        changed = False
        ids = [int(i) for i in np.unique(lab[region]) if i > 0]
        sizes = {i: int((lab == i).sum()) for i in ids}
        small = [i for i in ids if sizes[i] < min_px]
        if len(small) == len(ids) or not small:
            break
        for s in small:
            m = lab == s
            neigh = np.zeros_like(lab)
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                neigh = np.maximum(neigh, _shift(lab, dy, dx, 0))
            nb = neigh[m]
            nb = nb[nb > 0]
            nb = nb[nb != s]
            if nb.size:
                lab[m] = int(np.bincount(nb).argmax())
                changed = True
        if not changed:
            break
    return lab


def propose_parts(idx: np.ndarray, palette_hex: Sequence[str], *,
                  max_parts: int = PROPOSE_DEFAULTS["max_parts"],
                  min_part_px: int = PROPOSE_DEFAULTS["min_part_px"],
                  conn8: bool = True,
                  split_large: bool = True,
                  split_min_island_px: int = PROPOSE_DEFAULTS["split_min_island_px"],
                  color_split_delta_e: float = PROPOSE_DEFAULTS["color_split_delta_e"],
                  bottleneck_max_radius: int = 10,
                  target_parts: int = PROPOSE_DEFAULTS["target_parts"],
                  watershed_max_side: int = PROPOSE_DEFAULTS["watershed_max_side"],
                  seam_delta_e: float = PROPOSE_DEFAULTS["seam_delta_e"],
                  min_part_frac: float = PROPOSE_DEFAULTS["min_part_frac"]) -> dict[str, Any]:
    """Propose a part partition for an indexed grid.

    Returns ``{"part_map": int32 (H,W), "parts": [...metadata...]}``.
    """
    idx = np.asarray(idx)
    if idx.ndim != 2 or idx.dtype != np.uint8:
        raise ValueError("idx must be a 2-D uint8 array")
    h, w = idx.shape
    opts = {
        "max_parts": int(max(1, max_parts)),
        "min_part_px": int(max(1, min_part_px)),
        "split_large": bool(split_large),
        "split_min_island_px": int(split_min_island_px),
        "color_split_delta_e": float(color_split_delta_e),
        "bottleneck_max_radius": int(bottleneck_max_radius),
        "target_parts": int(max(2, min(16, int(target_parts)))),
        "watershed_max_side": int(max(64, int(watershed_max_side))),
        "seam_delta_e": float(seam_delta_e),
        "min_part_frac": float(min_part_frac),
    }
    opaque = idx > 0
    part_map = np.zeros((h, w), dtype=np.int32)
    sources: list[str] = []
    if not opaque.any():
        return {"part_map": part_map, "parts": []}

    islands, n_isl = label_components(opaque, conn8=conn8)
    isl_ids = [int(i) for i in range(1, n_isl + 1)]
    isl_sizes = {i: int((islands == i).sum()) for i in isl_ids}

    # Tiny islands (anti-alias specks, stray embers) never become their own
    # parts: they are collected into ONE "Specks" part at the end so complex
    # sprites do not shatter into hundreds of 1-2 px shards.
    tiny = [i for i in isl_ids if isl_sizes[i] < opts["min_part_px"]]
    big_ids = [i for i in isl_ids if isl_sizes[i] >= opts["min_part_px"]]

    # keep at most max_parts big islands; smallest overflow islands go to a misc part
    keep = big_ids
    misc: list[int] = []
    room = opts["max_parts"] - (1 if tiny else 0)
    if len(big_ids) > max(1, room):
        order = sorted(big_ids, key=lambda i: (-isl_sizes[i], i))
        keep = order[: max(1, room - 1)]
        misc = order[max(1, room - 1):]
        keep_set = set(keep)
        keep = [i for i in big_ids if i in keep_set]

    reserve = 1 if (tiny or misc) else 0
    nxt = 0
    for i in keep:
        im = islands == i
        sub, src = _split_island(im, idx, palette_hex, opts,
                                 max(1, opts["max_parts"] - nxt - reserve))
        # cap: if adding this island's pieces would exceed max_parts, keep whole
        m = int(sub.max())
        remaining = opts["max_parts"] - nxt
        if m > remaining:
            sub = np.zeros((h, w), dtype=np.int32)
            sub[im] = 1
            src = "island"
            m = 1
        sel = sub > 0
        part_map[sel] = sub[sel] + nxt
        sources.extend([src] * m)
        nxt += m

    agg_ids: list[int] = []
    if misc:
        nxt += 1
        msk = np.isin(islands, misc)
        part_map[msk] = nxt
        sources.append("island")
        agg_ids.append(nxt)

    if tiny:
        nxt += 1
        msk = np.isin(islands, tiny)
        part_map[msk] = nxt
        sources.append("specks")
        agg_ids.append(nxt)

    # v0.6.5: a specks/misc bundle is a pile of detached fragments, not a real
    # part.  When its total is below the scale-adaptive minimum it is a phantom
    # entry: give its pixels to the nearest real part and drop it from the list.
    has_real = any(i not in agg_ids for i in range(1, nxt + 1))
    if agg_ids and has_real:
        agg_floor = max(opts["min_part_px"], int(int(opaque.sum()) * opts["min_part_frac"]))
        absorb = [a for a in agg_ids if int((part_map == a).sum()) < agg_floor]
        if absorb:
            part_map = _absorb_orphans(part_map, part_map > 0, absorb)
            old_ids = [i for i in range(1, nxt + 1) if (part_map == i).any()]
            lut = np.zeros(nxt + 1, dtype=np.int32)
            for new_id, old in enumerate(old_ids, start=1):
                lut[old] = new_id
            part_map = lut[part_map]
            sources = [sources[old - 1] for old in old_ids]
            nxt = len(old_ids)

    names = [f"Part {i}" for i in range(1, nxt + 1)]
    meta = part_metadata(idx, part_map, palette_hex, names, sources)
    return {"part_map": part_map, "parts": meta["parts"], "sources": sources,
            "boundary": boundary_metrics(idx, palette_hex, part_map,
                                         float(opts["seam_delta_e"]))}


def part_metadata(idx: np.ndarray, part_map: np.ndarray, palette_hex: Sequence[str],
                  names: Sequence[str], sources: Sequence[str] | None = None) -> dict[str, Any]:
    k = int(part_map.max()) if part_map.size else 0
    parts: list[dict[str, Any]] = []
    for p in range(1, k + 1):
        m = part_map == p
        cnt = int(m.sum())
        if cnt == 0:
            parts.append({"id": p, "name": names[p - 1] if p - 1 < len(names) else f"Part {p}",
                          "pixel_count": 0, "bbox": [0, 0, 0, 0], "dominant_color": None,
                          "source": (sources[p - 1] if sources and p - 1 < len(sources) else "island")})
            continue
        vals = idx[m]
        vals = vals[vals > 0]
        dom = None
        if vals.size:
            c = int(np.bincount(vals).argmax())
            if 0 < c <= len(palette_hex):
                dom = palette_hex[c - 1].upper()
        parts.append({
            "id": p,
            "name": names[p - 1] if p - 1 < len(names) else f"Part {p}",
            "pixel_count": cnt,
            "bbox": _bbox(m),
            "dominant_color": dom,
            "source": (sources[p - 1] if sources and p - 1 < len(sources) else "island"),
        })
    return {"parts": parts, "count": k}


# --- partition integrity -----------------------------------------------------

def check_partition(idx: np.ndarray, part_map: np.ndarray) -> None:
    """Raise ValueError if the partition integrity invariant is violated."""
    idx = np.asarray(idx)
    part_map = np.asarray(part_map)
    if idx.shape != part_map.shape:
        raise ValueError("shape mismatch")
    if not np.array_equal(part_map == 0, idx == 0):
        raise ValueError("transparent/opaque pixels do not match part_id 0")
    if (part_map < 0).any():
        raise ValueError("negative part id")
    ids = np.unique(part_map[part_map > 0])
    k = int(part_map.max()) if part_map.size else 0
    if ids.size and (ids.min() != 1 or ids.max() != k or ids.size != k):
        raise ValueError("part ids are not contiguous 1..K")


def compose_parts(idx: np.ndarray, part_map: np.ndarray) -> list[np.ndarray]:
    """One index grid per part (pixels of other parts become 0).  Union == idx."""
    k = int(part_map.max()) if part_map.size else 0
    out = []
    for p in range(1, k + 1):
        layer = np.zeros_like(idx)
        m = part_map == p
        layer[m] = idx[m]
        out.append(layer)
    return out


# --- non-destructive edits ---------------------------------------------------

def _renumber(part_map: np.ndarray) -> np.ndarray:
    ids = [int(i) for i in np.unique(part_map) if i > 0]
    lut = np.zeros(int(part_map.max()) + 1 if part_map.size else 1, dtype=np.int32)
    for n, i in enumerate(ids, start=1):
        lut[i] = n
    return lut[part_map]


def reassign_pixels(part_map: np.ndarray, idx: np.ndarray, coords: Iterable[Sequence[int]],
                    target_part_id: int) -> np.ndarray:
    """Move opaque pixels in ``coords`` to ``target_part_id``.  Transparent pixels stay 0."""
    pm = np.array(part_map, dtype=np.int32, copy=True)
    idx = np.asarray(idx)
    h, w = pm.shape
    tgt = int(target_part_id)
    if tgt < 1:
        raise ValueError("target part id must be >= 1")
    for xy in coords:
        x, y = int(xy[0]), int(xy[1])
        if 0 <= x < w and 0 <= y < h and idx[y, x] > 0:
            pm[y, x] = tgt
    return pm


def merge_parts(part_map: np.ndarray, part_ids: Sequence[int]) -> np.ndarray:
    """Merge 2+ parts into the lowest id; ids are renumbered contiguously."""
    pm = np.array(part_map, dtype=np.int32, copy=True)
    ids = sorted({int(i) for i in part_ids if int(i) > 0})
    if len(ids) < 2:
        raise ValueError("need at least two part ids to merge")
    for i in ids:
        if i > pm.max():
            raise ValueError(f"unknown part id {i}")
    keep = ids[0]
    for i in ids[1:]:
        pm[pm == i] = keep
    return _renumber(pm)


def delete_parts(part_map: np.ndarray, part_ids: Sequence[int]) -> np.ndarray:
    """v0.6.5: drop one or more parts — their pixels join a neighbouring part.

    A partition must still cover every opaque pixel exactly once, so each
    deleted region is given to the remaining part that shares the longest
    border with it.  A region with no remaining neighbour at all falls back to
    the nearest remaining part through the transparent canvas (BFS).  The last
    remaining part cannot be deleted.
    """
    pm = np.array(part_map, dtype=np.int32, copy=True)
    k = int(pm.max()) if pm.size else 0
    ids = sorted({int(i) for i in part_ids if int(i) > 0})
    if not ids:
        raise ValueError("E_BAD_PART_ID")
    for i in ids:
        if i > k:
            raise ValueError("E_BAD_PART_ID")
    if len(ids) >= k:
        raise ValueError("E_CANT_DELETE_LAST")
    mask = np.isin(pm, ids)
    h, w = pm.shape
    rem = (pm > 0) & ~mask
    lab, n = label_components(mask, conn8=False)
    for c in range(1, n + 1):
        comp = lab == c
        votes: dict[int, int] = {}
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            sh = _shift(pm, dy, dx, 0)
            nb = sh[comp & (sh > 0) & ~np.isin(sh, ids)]
            if nb.size:
                vals, counts = np.unique(nb, return_counts=True)
                for v, cnt in zip(vals.tolist(), counts.tolist()):
                    votes[int(v)] = votes.get(int(v), 0) + int(cnt)
        if votes:
            target = max(votes.items(), key=lambda kv: (kv[1], -kv[0]))[0]
            pm[comp] = target
            continue
        # isolated region: nearest remaining part through the empty canvas
        dist: dict[tuple[int, int], tuple[int, int] | None] = {}
        q: deque[tuple[int, int]] = deque()
        for y, x in zip(*np.nonzero(comp)):
            dist[(int(y), int(x))] = None
            q.append((int(y), int(x)))
        hit: tuple[int, int] | None = None
        while q and hit is None:
            y, x = q.popleft()
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                ny, nx = y + dy, x + dx
                if ny < 0 or nx < 0 or ny >= h or nx >= w:
                    continue
                if pm[ny, nx] == 0 and (ny, nx) not in dist:
                    dist[(ny, nx)] = (y, x)
                    q.append((ny, nx))
                elif pm[ny, nx] > 0 and not np.isin(pm[ny, nx], ids):
                    hit = (ny, nx)
                    break
        if hit is None:
            raise ValueError("E_CANT_DELETE_LAST")
        pm[comp] = int(pm[hit])
    return _renumber(pm)


def delete_part(part_map: np.ndarray, part_id: int) -> np.ndarray:
    """Delete one part (see :func:`delete_parts`)."""
    return delete_parts(part_map, [part_id])


def create_part(part_map: np.ndarray, idx: np.ndarray, coords: Iterable[Sequence[int]]) -> np.ndarray:
    """Move opaque pixels in ``coords`` into a brand-new part id (K+1)."""
    pm = np.array(part_map, dtype=np.int32, copy=True)
    idx = np.asarray(idx)
    h, w = pm.shape
    new_id = int(pm.max()) + 1 if pm.size else 1
    for xy in coords:
        x, y = int(xy[0]), int(xy[1])
        if 0 <= x < w and 0 <= y < h and idx[y, x] > 0:
            pm[y, x] = new_id
    if new_id > pm.max() or (pm == new_id).sum() == 0:
        raise ValueError("no opaque pixels selected")
    return pm


def split_part(part_map: np.ndarray, part_id: int, coords: Iterable[Sequence[int]],
               idx: np.ndarray | None = None) -> np.ndarray:
    """Carve the selected opaque pixels of ``part_id`` into a new part."""
    pm = np.array(part_map, dtype=np.int32, copy=True)
    pid = int(part_id)
    coords = [(int(x), int(y)) for x, y in coords]
    if idx is None:
        idx = (pm > 0).astype(np.uint8)
    return create_part(pm, idx, [(x, y) for (x, y) in coords if pm[y, x] == pid])


def raster_line(points: Iterable[Sequence[float]], shape: tuple[int, int]) -> np.ndarray:
    """v0.6.5: rasterise a user-drawn polyline into a boolean cell mask.

    ``points`` are cell coordinates ``[x, y]`` (x = column, y = row) from one
    end to the other; a Bresenham walk connects consecutive points so a fast
    drag still leaves a continuous 4-connected line.
    """
    h, w = int(shape[0]), int(shape[1])
    out = np.zeros((h, w), dtype=bool)
    pts = [(int(round(float(p[0]))), int(round(float(p[1])))) for p in points if len(p) >= 2]
    if not pts:
        return out
    for i in range(len(pts)):
        x0, y0 = pts[i]
        if 0 <= x0 < w and 0 <= y0 < h:
            out[y0, x0] = True
        if i == 0:
            continue
        x1, y1 = pts[i - 1]
        dx, dy = abs(x0 - x1), abs(y0 - y1)
        sx = 1 if x1 < x0 else -1
        sy = 1 if y1 < y0 else -1
        err = dx - dy
        x, y = x1, y1
        for _ in range(dx + dy + 2):
            if 0 <= x < w and 0 <= y < h:
                out[y, x] = True
            if x == x0 and y == y0:
                break
            e2 = 2 * err
            if e2 > -dy:
                err -= dy
                x += sx
            if e2 < dx:
                err += dx
                y += sy
    return out


def _extend_stroke(pts: Sequence[tuple[float, float]], part: np.ndarray,
                   shape: tuple[int, int]) -> np.ndarray:
    """v0.6.5: the drawn stroke as a barrier, run out to the part's edge.

    The stroke's own cells are the cut — pixel for pixel.  A drag often lifts
    the pen inside the shape, so an open end must still reach the part's edge
    or the cut does not close.  Each open end is continued by the SHORTEST
    4-connected path inside the part (BFS), never a straight ray: a ray can
    shoot off through the body and cut somewhere the user did not draw.  The
    path cannot cross the stroke itself, and it stops at the first cell that
    touches the part's boundary.  Nothing is chosen from connected components.
    """
    h, w = shape
    barrier = raster_line(pts, (h, w)) & part
    if len(pts) < 2 or not barrier.any():
        return barrier

    def _end_cell(end_i: int, step: int) -> tuple[int, int] | None:
        """First cell of the stroke (walking in from the end) that is in the part."""
        x, y = pts[end_i]
        cx, cy = int(round(x)), int(round(y))
        if 0 <= cy < h and 0 <= cx < w and part[cy, cx]:
            return cy, cx
        j = end_i
        while 0 <= j + step < len(pts):
            x, y = pts[j]
            cx, cy = int(round(x)), int(round(y))
            if 0 <= cy < h and 0 <= cx < w and part[cy, cx]:
                return cy, cx
            j += step
        return None

    def _edge_path(start: tuple[int, int]) -> list[tuple[int, int]]:
        dist: dict[tuple[int, int], tuple[int, int] | None] = {start: None}
        q = deque([start])
        goal: tuple[int, int] | None = None
        while q:
            y, x = q.popleft()
            if (y == 0 or not part[y - 1, x]) or (y == h - 1 or not part[y + 1, x]) or \
               (x == 0 or not part[y, x - 1]) or (x == w - 1 or not part[y, x + 1]):
                goal = (y, x)
                break
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                ny, nx = y + dy, x + dx
                if ny < 0 or nx < 0 or ny >= h or nx >= w or not part[ny, nx]:
                    continue
                if (ny, nx) in dist:
                    continue
                if barrier[ny, nx] and (ny, nx) != start:
                    continue
                dist[(ny, nx)] = (y, x)
                q.append((ny, nx))
        path: list[tuple[int, int]] = []
        cur = goal
        while cur is not None:
            path.append(cur)
            cur = dist[cur]
        return path

    for end_i, step in ((0, 1), (len(pts) - 1, -1)):
        cell = _end_cell(end_i, step)
        if cell is None:
            continue
        for py, px in _edge_path(cell):
            barrier[py, px] = True
    return barrier


def split_by_line(part_map: np.ndarray, idx: np.ndarray,
                  points: Iterable[Sequence[float]],
                  min_fragment: int = 8) -> np.ndarray:
    """v0.6.5: cut parts along a user-drawn line from end to end.

    The stroke's own cells are the cut — pixel for pixel.  They are removed
    from the part (each open end run out along the stroke's own direction to
    the part's edge, see ``_extend_stroke``) and the pixels left over are
    labelled by 4-connectivity, so the split follows the stroke's real shape: a
    curve cuts along the curve, not along a straight chord between its
    endpoints, and no side is decided by guessing from a chord or a polygon.

    Only the islands the stroke actually crosses are divided: the largest piece
    keeps the original id and the other pieces (>= ``min_fragment`` px) become
    new parts.  Islands the stroke did not touch stay in the original part; a
    piece below ``min_fragment`` px is a crumb of the cut and stays with the
    largest piece.  A stroke that does not divide a part leaves it whole
    (``E_LINE_NO_SPLIT``).  The stroke's own cells are then given to the
    nearest piece so the partition invariant (every opaque pixel belongs to
    exactly one part) holds.
    """
    pm = np.array(part_map, dtype=np.int32, copy=True)
    idx = np.asarray(idx)
    h, w = pm.shape
    line = raster_line(points, (h, w)) & (pm > 0)
    if not line.any():
        raise ValueError("E_EMPTY_LINE")
    if not ((pm > 0) & ~line).any():
        raise ValueError("E_EMPTY_LINE")
    pts = [(float(p[0]), float(p[1])) for p in points if len(p) >= 2]
    if len(pts) < 2:
        raise ValueError("E_EMPTY_LINE")

    touched = sorted({int(v) for v in np.unique(pm[line]) if v > 0})
    out = pm.copy()
    next_id = int(pm.max())
    split_any = False
    for orig in touched:
        part = pm == orig
        barrier = _extend_stroke(pts, part, (h, w))
        lab0, n0 = label_components(part, conn8=False)
        lab1, n1 = label_components(part & ~barrier, conn8=False)
        if n1 < 2:
            continue                    # the stroke only nicked this part
        sizes = {c: int((lab1 == c).sum()) for c in range(1, n1 + 1)}
        # every pixel starts in the original part, so untouched islands stay put
        for c in range(1, n1 + 1):
            out[lab1 == c] = orig
        by_island: dict[int, list[int]] = {}
        for c in range(1, n1 + 1):
            vals = lab0[lab1 == c]
            island = int(np.bincount(vals).argmax()) if vals.size else 0
            by_island.setdefault(island, []).append(c)
        for _island, comps in by_island.items():
            if len(comps) < 2:
                continue                # this island was not cut by the stroke
            comps.sort(key=lambda c: -sizes[c])
            rest = [c for c in comps[1:] if sizes[c] >= min_fragment]
            if not rest:
                continue                # only crumbs: leave the island whole
            next_id += 1
            for c in rest:
                out[lab1 == c] = next_id
            split_any = True
    if not split_any:
        raise ValueError("E_LINE_NO_SPLIT")

    # the stroke's own cells go to the nearest piece
    out = np.where(pm > 0, out, 0).astype(np.int32)
    unassigned = (pm > 0) & (out == 0)
    if unassigned.any():
        out = _grow_any(out, np.ones((h, w), dtype=bool))
    left = (pm > 0) & (out == 0)
    if left.any():
        ids = out[out > 0]
        out[left] = int(np.bincount(ids).argmax())
    out = np.where(pm > 0, out, 0).astype(np.int32)
    return _renumber(out)


def rename_part(names: Sequence[str], part_id: int, name: str) -> list[str]:
    out = list(names)
    i = int(part_id) - 1
    if i < 0 or i >= len(out):
        raise ValueError("unknown part id")
    nm = (name or "").strip()[:64]
    out[i] = nm or out[i]
    return out


def sync_names(names: Sequence[str], count: int, sources: Sequence[str] | None = None,
               old_sources: Sequence[str] | None = None) -> tuple[list[str], list[str]]:
    """Keep name/source lists the same length as the part count after edits."""
    nm = list(names[:count])
    while len(nm) < count:
        nm.append(f"Part {len(nm) + 1}")
    src = list((sources if sources is not None else old_sources or [])[:count])
    while len(src) < count:
        src.append("island")
    return nm, src


# --- v0.6.5: part numbers are never reused -----------------------------------
#
# Part ids inside the part map must stay contiguous 1..K (the partition
# invariant), so the number a person sees is the auto name "Part N".  After a
# part is deleted that name is gone from the list, and counting the list again
# handed out the same N to the next new part ("Part 2" twice, and two layers
# with the same name in the exported .aseprite).  ``next_num`` remembers the
# next number to hand out; only a fresh proposal / reset starts over at 1.

import re as _re

_PART_NUM_RE = _re.compile(r"^\s*Part\s+(\d+)\s*$")


def next_part_num(names: Sequence[str], next_num: int | None = None) -> int:
    """The number the next new part gets: past every number used so far."""
    n = int(next_num or 1)
    for nm in names:
        m = _PART_NUM_RE.match(str(nm))
        if m:
            n = max(n, int(m.group(1)) + 1)
    return max(n, 1)


def fill_part_names(names: Sequence[str], count: int, next_num: int | None = None
                    ) -> tuple[list[str], int]:
    """Grow ``names`` to ``count`` with fresh, never-reused part numbers."""
    nm = list(names[:count])
    seq = next_part_num(nm, next_num)
    while len(nm) < count:
        nm.append(f"Part {seq}")
        seq += 1
    return nm, max(seq, next_part_num(nm, next_num))
