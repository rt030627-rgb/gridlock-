"""Step 3 — core speed optimisations (branch ``test/step3-speed``).

Bit-identical checks for the three v2.0 Step 3 rewrites:

* A4 ``_cc_of_mask`` — binary-mask row runs + union-find over run ids
  (reference: the old unique-background-label ``_runs_cc`` count).
* A2 leader clustering — chunked NumPy evaluation of the same sequential
  0.04-radius leader rule (reference: the per-cell Python loop), and the
  batched minority 2-means (reference: scalar ``_two_means`` per cell).
* A3 unique-colour compression — integer keys + np.unique + np.add.at
  (reference: the dict loop with Python round(x, 3), first-appearance order).

The references below are copied from the pre-Step-3 code so the tests do not
depend on the new implementation staying written the same way.
"""

from __future__ import annotations

import numpy as np
import pytest

from gridlock import sampler, topology
from gridlock.palette import build_palette


# --- references (pre-Step-3 behaviour) ----------------------------------------

def _old_cc_of_mask(mask: np.ndarray, conn8: bool = True) -> int:
    m = np.asarray(mask, dtype=bool)
    if not m.any():
        return 0
    v = np.ones(m.shape, dtype=np.int64)
    bg = ~m
    uniq = np.arange(m.size, dtype=np.int64).reshape(m.shape) + 2
    v[bg] = uniq[bg]
    return topology._runs_cc(v, conn8) - int(bg.sum())


def _old_leader(ok, rr_o, cc_o, order, rows, cols, thresh=0.04):
    centers_cap = np.zeros((256, 3), dtype=np.float64)
    n = 0
    ci = np.full((rows, cols), -1, dtype=int)
    for oi in order:
        r = int(rr_o[oi]); c = int(cc_o[oi])
        lab_c = ok[r, c]
        best = -1
        if n:
            d = np.sqrt(((centers_cap[:n] - lab_c) ** 2).sum(axis=1))
            j = int(np.argmin(d))
            if d[j] < thresh:
                best = j
        if best < 0:
            if n == centers_cap.shape[0]:
                nxt = np.zeros((centers_cap.shape[0] * 2, 3), dtype=np.float64)
                nxt[:n] = centers_cap
                centers_cap = nxt
            centers_cap[n] = lab_c
            best = n
            n += 1
        ci[r, c] = best
    return centers_cap[:n].copy(), ci


def _old_uniq(pts, ws):
    uniq: dict[tuple, float] = {}
    for p, w in zip(pts, ws):
        key = (round(float(p[0]), 3), round(float(p[1]), 3), round(float(p[2]), 3))
        uniq[key] = uniq.get(key, 0.0) + float(w)
    return np.array(list(uniq.keys())), np.array(list(uniq.values()))


# --- A4: _cc_of_mask ----------------------------------------------------------

@pytest.mark.parametrize("shape", [(5, 7), (40, 60), (252, 448)])
@pytest.mark.parametrize("p", [0.1, 0.5, 0.9])
@pytest.mark.parametrize("conn8", [True, False])
def test_cc_of_mask_matches_reference(shape, p, conn8):
    rng = np.random.default_rng(0)
    m = rng.random(shape) < p
    assert topology._cc_of_mask(m, conn8) == _old_cc_of_mask(m, conn8)


def test_cc_of_mask_edge_cases():
    assert topology._cc_of_mask(np.zeros((4, 4), dtype=bool)) == 0
    assert topology._cc_of_mask(np.ones((4, 4), dtype=bool)) == 1
    one = np.zeros((5, 5), dtype=bool); one[2, 2] = True
    assert topology._cc_of_mask(one) == 1
    # diagonal-only cells: 8-connected = 1, 4-connected = 2
    diag = np.eye(4, dtype=bool)
    assert topology._cc_of_mask(diag, True) == 1
    assert topology._cc_of_mask(diag, False) == 4


def _old_same_colour_cc(idx: np.ndarray) -> int:
    """Pre-Step-3 reference: unique background labels + _runs_cc - bg count."""
    v = np.asarray(idx)
    fg = v > 0
    if not fg.any():
        return 0
    w = np.where(fg, v, 0).astype(np.int64)
    bg = ~fg
    w[bg] = np.arange(w.size, dtype=np.int64).reshape(w.shape)[bg] + int(v.max()) + 2
    return topology._runs_cc(w) - int(bg.sum())


def test_same_colour_cc_fast_matches_runs_cc():
    rng = np.random.default_rng(1)
    for shape, k in [((20, 20), 4), ((60, 80), 6), ((120, 200), 8)]:
        g = rng.integers(0, k + 1, size=shape).astype(np.int16)
        assert topology._same_colour_cc_fast(g) == _old_same_colour_cc(g)


def test_topology_stats_unchanged_on_random_grid():
    rng = np.random.default_rng(2)
    g = rng.integers(0, 4, size=(40, 60)).astype(np.int16)
    same, alpha_cc, holes = topology.topology_stats(g)
    assert same == _old_same_colour_cc(g)
    assert alpha_cc == _old_cc_of_mask(g > 0)
    assert holes == topology.count_holes(~(g > 0))


# --- A2: leader clustering + minority batch ----------------------------------

@pytest.mark.parametrize("shape,spread", [((60, 80), 0.01), ((80, 100), 0.3), ((30, 30), 0.02)])
def test_leader_clustering_matches_reference(shape, spread):
    rng = np.random.default_rng(3)
    rows, cols = shape
    ok = rng.normal(0, spread, (rows, cols, 3)) + np.array([0.5, 0.0, 0.0])
    ar = rng.random((rows, cols))
    opaque = np.ones((rows, cols), bool)
    rr_o, cc_o = np.nonzero(opaque)
    w = np.maximum(1e-6, ar[rr_o, cc_o])
    order = np.lexsort((cc_o, rr_o, -w))
    c_old, ci_old = _old_leader(ok, rr_o, cc_o, order, rows, cols)
    ci_new, c_new = sampler._leader_cluster(ok, rr_o, cc_o, order, rows, cols)
    assert np.array_equal(ci_new, ci_old)
    assert np.array_equal(c_new, c_old)


def test_leader_clustering_crosses_chunk_and_cap_boundaries():
    """Force many chunks and the >128 centre switch: decisions stay identical."""
    rng = np.random.default_rng(7)
    rows, cols = 90, 120
    ok = rng.random((rows, cols, 3))
    ar = rng.random((rows, cols))
    opaque = np.ones((rows, cols), bool)
    rr_o, cc_o = np.nonzero(opaque)
    w = np.maximum(1e-6, ar[rr_o, cc_o])
    order = np.lexsort((cc_o, rr_o, -w))
    c_old, ci_old = _old_leader(ok, rr_o, cc_o, order, rows, cols)
    ci_new, c_new = sampler._leader_cluster(ok, rr_o, cc_o, order, rows, cols)
    assert len(c_old) > 128          # exercises the cap switch
    assert np.array_equal(ci_new, ci_old)
    assert np.array_equal(c_new, c_old)


def test_minority_pass_batch_matches_scalar(monkeypatch):
    """_minority_pass_batch must adopt the same cells as the scalar pass."""
    # 8x8 cells of 3x3 px, checkerboard of blue / yellow cells.  Each cell has
    # 7 px of its own colour and 2 px of the other, so 2-means finds a minority
    # of ratio 2/9 (~0.22, inside [0.15, 0.45]), ΔE is large, and the
    # minority colour matches a neighbour cell's mean (< 0.08) -> adopted.
    h = w = 24
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[..., 3] = 255
    blue = (30, 120, 220); yellow = (230, 180, 40)
    for cy in range(8):
        for cx in range(8):
            y0, x0 = cy * 3, cx * 3
            if (cy + cx) % 2 == 0:
                # 7 blue + 2 yellow -> minority yellow (ratio 2/9)
                rgba[y0:y0 + 3, x0:x0 + 3, :3] = blue
                rgba[y0, x0, :3] = yellow
                rgba[y0 + 1, x0 + 1, :3] = yellow
            else:
                # solid yellow neighbour: mean matches the minority colour
                rgba[y0:y0 + 3, x0:x0 + 3, :3] = yellow
    fg = np.ones((h, w), dtype=bool)
    ex = list(range(0, w + 1, 3))
    ey = list(range(0, h + 1, 3))

    s_batch = sampler.sample_cells(rgba, fg, ex, ey, alpha_core=0.5, alpha_bg=0.35,
                                   minority_ratio=[0.15, 0.45], minority_delta_e=0.25)

    def _scalar_shim(ok, var, opaque, r_lo, r_hi, delta_e, _rgba, _fg,
                     x0c, x1c, y0c, y1c, cell_pixels, **kw):
        return sampler._minority_pass(ok, var, opaque, r_lo, r_hi, delta_e, cell_pixels)

    monkeypatch.setattr(sampler, "_minority_pass_batch", _scalar_shim)
    s_scalar = sampler.sample_cells(rgba, fg, ex, ey, alpha_core=0.5, alpha_bg=0.35,
                                    minority_ratio=[0.15, 0.45], minority_delta_e=0.25)
    assert s_batch.minority_adopted == s_scalar.minority_adopted
    assert s_batch.minority_adopted > 0
    assert np.array_equal(s_batch.ok, s_scalar.ok)
    assert np.array_equal(s_batch.cell_index, s_scalar.cell_index)
    assert np.array_equal(s_batch.centers, s_scalar.centers)


# --- A3: unique colour compression --------------------------------------------

def test_palette_unique_compression_matches_dict_reference():
    from gridlock.palette import _compress_unique_colours
    rng = np.random.default_rng(5)
    base = rng.random((500, 3)) * 0.2
    base[:50] = base[50:100]
    base[100:120] = np.round(base[100:120], 3)
    pts = np.vstack([base, np.array([[0.0005, 0.0015, 0.0025], [0.1235, 0.4565, 0.7895],
                                     [0.1235, 0.4565, 0.7895]])])
    ws = rng.random(len(pts)) + 0.01
    u_old, w_old = _old_uniq(pts, ws)
    u_new, w_new = _compress_unique_colours(pts, ws)
    assert np.array_equal(u_new, u_old)
    assert np.array_equal(w_new, w_old)


def test_palette_weights_aggregate_in_point_order():
    """Duplicate weights are summed in point order (same float sum as dict)."""
    from gridlock import palette as P
    seen = {}
    orig = P.kmeans_pp

    def spy(points, weights, k, seed=42, max_iter=100, tol=1e-6, budget_check=None):
        seen["pts"] = points.copy()
        seen["ws"] = weights.copy()
        return orig(points, weights, k, seed, max_iter, tol, budget_check=budget_check)

    pts = np.array([[0.1, 0.2, 0.3]] * 3 + [[0.4, 0.5, 0.6]] * 2, dtype=np.float64)
    ws = np.array([0.1, 0.2, 0.3, 0.7, 0.9])
    P.kmeans_pp = spy
    try:
        P.build_palette(pts.reshape(1, -1, 3), ws.reshape(1, -1), palette_size=1, seed=42,
                        merge_delta_e=0.03)
    finally:
        P.kmeans_pp = orig
    assert np.array_equal(seen["pts"], np.array([[0.1, 0.2, 0.3], [0.4, 0.5, 0.6]]))
    assert np.array_equal(seen["ws"], np.array([0.1 + 0.2 + 0.3, 0.7 + 0.9]))


def test_palette_unique_order_is_first_appearance():
    pts = np.array([[0.10, 0.20, 0.30],
                    [0.40, 0.50, 0.60],
                    [0.10, 0.20, 0.30],
                    [0.70, 0.80, 0.90]]).reshape(1, 4, 3)
    ws = np.array([1.0, 2.0, 3.0, 4.0]).reshape(1, 4)
    res = build_palette(pts, ws, palette_size=16, seed=42, merge_delta_e=0.03)
    from gridlock.color_arr import oklab_to_rgb8_arr
    expect = oklab_to_rgb8_arr(np.array([[0.10, 0.20, 0.30],
                                         [0.40, 0.50, 0.60],
                                         [0.70, 0.80, 0.90]])).astype(np.uint8)
    assert np.array_equal(res.rgb, expect)
