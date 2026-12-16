"""Step A1 — grid recovery (§5.1 as amended by v0.9).

* Gradient profiles P_x / P_y with shrinkage normalisation P_x / (R_x + R_floor).
* Candidate pitches from autocorrelation and run-length combs.
* Phase-aware DP with integer pixel boundaries and MDL total cost + λ_cell·n.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .color_arr import rgb8_to_oklab_arr, srgb_to_linear_arr


@dataclass
class GridResult:
    pitch_x: float
    pitch_y: float
    phase_x: float
    phase_y: float
    cols: int
    rows: int
    score_dp: float
    score_uniform: float
    candidates: list[dict] = field(default_factory=list)
    ambiguous: bool = False
    warnings: list[str] = field(default_factory=list)


def _profiles(rgba: np.ndarray, fg: np.ndarray, w_alpha: float = 0.5) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return (P_x, R_x, P_y, R_y) arrays, length W and H respectively (index 0 unused)."""
    h, w = rgba.shape[:2]
    # Only foreground pixels contribute; background interior excluded.
    lab = rgb8_to_oklab_arr(rgba[:, :, :3])  # HxWx3
    a = rgba[:, :, 3].astype(np.float64)

    # horizontal gradient between x-1 and x
    d_lab_x = np.sqrt(((lab[:, 1:] - lab[:, :-1]) ** 2).sum(axis=-1))
    d_a_x = np.abs(a[:, 1:] - a[:, :-1]) / 255.0
    gx = d_lab_x + w_alpha * d_a_x
    mask_x = fg[:, 1:] | fg[:, :-1]
    gx = np.where(mask_x, gx, 0.0)
    P_x = np.zeros(w, dtype=np.float64)
    P_x[1:] = gx.sum(axis=0)
    R_x = np.zeros(w, dtype=np.float64)
    # contributing rows: rows where either side is fg
    R_x[1:] = mask_x.sum(axis=0)

    d_lab_y = np.sqrt(((lab[1:, :] - lab[:-1, :]) ** 2).sum(axis=-1))
    d_a_y = np.abs(a[1:, :] - a[:-1, :]) / 255.0
    gy = d_lab_y + w_alpha * d_a_y
    mask_y = fg[1:, :] | fg[:-1, :]
    gy = np.where(mask_y, gy, 0.0)
    P_y = np.zeros(h, dtype=np.float64)
    P_y[1:] = gy.sum(axis=1)
    R_y = np.zeros(h, dtype=np.float64)
    R_y[1:] = mask_y.sum(axis=1)
    return P_x, R_x, P_y, R_y


def _normalise(P: np.ndarray, R: np.ndarray, h_fg: float) -> np.ndarray:
    r_floor = max(4.0, 0.05 * h_fg)
    out = np.zeros_like(P)
    denom = R + r_floor
    out[1:] = P[1:] / denom[1:]
    out[0] = 0.0
    return out


def _autocorr_candidates(profile: np.ndarray, max_lag: int, top: int = 12) -> list[int]:
    p = profile[1:].astype(np.float64)
    if p.size < 4:
        return []
    p = p - p.mean()
    denom = float((p * p).sum())
    if denom <= 0:
        return []
    scores = [(lam, float((p[:-lam] * p[lam:]).sum()) / denom) for lam in range(2, min(max_lag, p.size - 1))]
    scores.sort(key=lambda x: (-x[1], x[0]))
    # take local maxima only
    out = []
    for lam, sc in scores:
        if sc <= 0.05:
            continue
        if any(abs(lam - o) <= 1 for o in out):
            continue
        out.append(lam)
        if len(out) >= top:
            break
    return sorted(out)


def _run_length_candidates(rgba: np.ndarray, axis: int, top: int = 12) -> list[int]:
    """D2 run-length comb: pitch divides frequent run lengths of equal colour."""
    a = rgba[:, :, :3] if axis == 1 else np.transpose(rgba[:, :, :3], (1, 0, 2))
    h, w = a.shape[:2]
    if w < 4:
        return []
    runs: dict[int, int] = {}
    step = max(1, h // 64)
    for y in range(0, h, step):
        row = a[y]
        uniq = (row[1:] != row[:-1]).any(axis=-1)
        cuts = np.flatnonzero(uniq) + 1
        prev = 0
        for c in list(cuts) + [w]:
            l = int(c) - prev
            if l >= 2:
                runs[l] = runs.get(l, 0) + 1
            prev = int(c)
    # score lags by how well they divide runs
    scored = []
    for lam in range(2, w // 2 + 1):
        s = 0.0
        for l, cnt in runs.items():
            rem = l % lam
            if rem == 0:
                s += cnt
            elif rem >= lam // 2:
                s += cnt * 0.3
        scored.append((lam, s))
    scored.sort(key=lambda x: (-x[1], x[0]))
    out = []
    for lam, _ in scored:
        if any(abs(lam - o) <= 1 for o in out):
            continue
        out.append(lam)
        if len(out) >= top:
            break
    return sorted(out)


def _band_limits(x0: float, i: int, k: float, W: int, delta_max: float) -> tuple[int, int]:
    centre = x0 + i * k
    lo = int(math.ceil(centre - delta_max))
    hi = int(math.floor(centre + delta_max))
    lo = max(lo, max(1, int(math.ceil(0.7 * k * 0 + 0)) if False else 1))
    hi = min(hi, W - 1)
    if lo > hi:
        return (0, -1)
    return lo, hi


def _dp_phase(
    P: np.ndarray, W: int, k: float, x0: float, w_e: float, w_w: float,
    lambda_cell: float, band_factor: float = 0.5, band_min: float = 4.0,
) -> tuple[float, int, list[int]]:
    """Solve the integer-boundary DP for a given phase; returns (total_cost+λn, n, boundaries)."""
    n = int(math.ceil((W - x0) / k))
    if n < 1:
        return (float("inf"), 0, [])
    delta_max = min(2 * k, max(band_min, band_factor * k))

    # candidate positions for boundary i (1..n-1)
    cands: list[np.ndarray] = []
    for i in range(1, n):
        centre = x0 + i * k
        lo = max(1, int(math.ceil(centre - delta_max)))
        hi = min(W - 1, int(math.floor(centre + delta_max)))
        if lo > hi:
            return (float("inf"), n, [])
        cands.append(np.arange(lo, hi + 1))

    INF = float("inf")
    if n == 1:
        total = 0.0
        return (total + lambda_cell * n, n, [])

    first = cands[0]
    # first boundary cost uses width from x0 (real)
    dp = -w_e * P[first] + w_w * ((first - x0) - k) ** 2 / (k * k)
    back: list[np.ndarray] = []

    for i in range(1, n - 1):
        prev_pos = cands[i - 1]
        cur = cands[i]
        width = cur[None, :] - prev_pos[:, None]  # (m_prev, m_cur)
        pen = w_w * ((width - k) ** 2) / (k * k)
        valid = (width >= 0.7 * k) & (width <= 1.3 * k)
        cost = np.where(valid, dp[:, None] + pen, INF)
        best_prev = np.argmin(cost, axis=0)
        dp = cost[best_prev, np.arange(cur.size)] - w_e * P[cur]
        back.append(best_prev)

    # last cell: width from last boundary to x_n (real)
    x_n = x0 + n * k
    last_pos = cands[-1]
    width_last = x_n - last_pos
    valid = (width_last >= 0.7 * k) & (width_last <= 1.3 * k)
    cost_last = np.where(valid, dp + w_w * ((width_last - k) ** 2) / (k * k), INF)
    j = int(np.argmin(cost_last))
    total = float(cost_last[j])
    if not math.isfinite(total):
        return (INF, n, [])

    boundaries: list[int] = []
    for i in range(n - 2, 0, -1):
        boundaries.append(int(cands[i][j]))
        j = int(back[i - 1][j])
    boundaries.append(int(cands[0][j]))
    boundaries.reverse()
    return (total + lambda_cell * n, n, boundaries)


def _phase_scan(
    P: np.ndarray, W: int, k: float, w_e: float, w_w: float, lambda_cell: float,
    step: float = 0.25,
) -> tuple[float, float, int, list[int]]:
    """Scan x0 in (-k, 0] at `step` px (default 0.25); (best_cost, best_x0, n, boundaries)."""
    best_cost = float("inf")
    best_x0 = 0.0
    best_n = 0
    best_b = []
    steps = max(1, int(round(k / step)))
    seen: dict[int, tuple[float, int, list[int]]] = {}
    for s in range(steps):
        x0 = -k + s * step if s > 0 else 0.0
        # several x0 values produce the same integer bands -> cache by rounded centre
        key = int(round(x0 * 4)) * 7919 + int(round((W - x0) / k)) * 31
        if key in seen:
            cost, n, b = seen[key]
        else:
            cost, n, b = _dp_phase(P, W, k, x0, w_e, w_w, lambda_cell)
            seen[key] = (cost, n, b)
        if cost < best_cost:
            best_cost, best_x0, best_n, best_b = cost, x0, n, b
    return best_cost, best_x0, best_n, best_b


def recover_grid(
    rgba: np.ndarray,
    fg: np.ndarray,
    w_alpha: float = 0.5,
    w_e: float = 1.0,
    w_w: float = 2.0,
    lambda_cell: float = 0.05,
    top_candidates: int = 12,
) -> GridResult:
    """Detect (pitch_x, phase_x, cols) and (pitch_y, phase_y, rows)."""
    h, w = rgba.shape[:2]
    P_x, R_x, P_y, R_y = _profiles(rgba, fg, w_alpha)

    ys, xs = np.nonzero(fg)
    if ys.size == 0:
        return GridResult(1.0, 1.0, 0.0, 0.0, w, h, 0.0, 0.0, [], True, ["empty_fg"])
    h_fg = float(ys.max() - ys.min() + 1)

    Pn_x = _normalise(P_x, R_x, h_fg)
    Pn_y = _normalise(P_y, R_y, h_fg)
    lab = rgb8_to_oklab_arr(rgba[:, :, :3])

    def candidates_for(profile: np.ndarray, rgba_axis: int, length: int) -> list[int]:
        ac = _autocorr_candidates(profile, max_lag=max(2, min(length // 2, 512)), top=top_candidates)
        rl = _run_length_candidates(rgba, axis=rgba_axis, top=top_candidates)
        merged = []
        for k in ac + rl:
            for kk in (k,):
                if 2 <= kk < length and all(abs(kk - m) > 1 for m in merged):
                    merged.append(kk)
        return merged[:top_candidates]

    cand_x = candidates_for(Pn_x, 1, w)
    cand_y = candidates_for(Pn_y, 0, h)

    def score_candidate(k: float, axis: int, P: np.ndarray, length: int, step: float = 0.25,
                        rows_max: int = 256):
        """4-term candidate score (§5.1): boundary energy ratio, within-segment purity,
        round-trip deltaE, and a complexity penalty for cell count."""
        cost, x0, n, bnds = _phase_scan(P, length, float(k), w_e, w_w, lambda_cell, step=step)
        edges = [int(round(x0 + i * k)) for i in range(1, n)]
        edges = [e for e in edges if 1 <= e < length]

        # term 1: share of total boundary energy that falls on chosen boundaries
        tot_e = float(P[1:length].sum())
        term1 = float(P[edges].sum()) / tot_e if (edges and tot_e > 0) else 0.0

        # term 2/3: purity along the axis — vectorised via bincount (lab precomputed)
        if axis == 1:
            lab_a, fg_a = lab, fg
        else:
            lab_a, fg_a = lab.transpose(1, 0, 2), fg.T
        # subsample rows for the purity term (deterministic stride)
        if lab_a.shape[0] > rows_max:
            stride = int(np.ceil(lab_a.shape[0] / rows_max))
            lab_a = lab_a[::stride]
            fg_a = fg_a[::stride]
        cuts = np.array([0] + edges + [length], dtype=int)
        if len(cuts) < 2:
            term2 = 0.0
            term3 = 0.0
        else:
            ns = len(cuts) - 1
            seg_id = np.zeros(length, dtype=np.int32)
            for ci in range(ns):
                seg_id[cuts[ci]:cuts[ci + 1]] = ci
            rows = lab_a.shape[0]
            flat_m = fg_a.reshape(-1)
            idx = (np.arange(rows, dtype=np.int64)[:, None] * ns + seg_id[None, :]).reshape(-1)[flat_m]
            cnt = np.bincount(idx, minlength=rows * ns).astype(np.float64)
            cnt_safe = np.where(cnt > 0, cnt, 1.0)
            L = lab_a[:, :, 0].reshape(-1)[flat_m]
            sumL = np.bincount(idx, weights=L, minlength=rows * ns)
            sumL2 = np.bincount(idx, weights=L * L, minlength=rows * ns)
            meanL = sumL / cnt_safe
            varL = np.maximum(0.0, sumL2 / cnt_safe - meanL ** 2)
            wvar = float((varL * cnt).sum() / max(1.0, cnt.sum()))
            # per-pixel dE to its (row, segment) centroid
            cent = np.empty((rows * ns, 3), dtype=np.float64)
            for comp in range(3):
                v = lab_a[:, :, comp].reshape(-1)[flat_m]
                cent[:, comp] = np.bincount(idx, weights=v, minlength=rows * ns) / cnt_safe
            cent_full = cent.reshape(rows, ns, 3)
            d = lab_a - cent_full[np.arange(rows)[:, None], seg_id[None, :]]
            de = np.sqrt((d ** 2).sum(axis=2))[fg_a]
            wde = float(de.mean()) if de.size else 0.0
            total_var = float(L.var()) if L.size else 0.0
            term2 = 1.0 - min(1.0, wvar / total_var) if total_var > 0 else 0.0
            term3 = 1.0 - min(1.0, wde / 0.2)
        term4 = -0.5 * math.log2(max(1, n) * max(1, n)) / math.log2(256.0 * 256.0)
        return term1, term2, term3, term4, x0, n, bnds

    def _share(k: float, P: np.ndarray, length: int) -> float:
        """Cheap screen: share of total boundary energy lying on evenly spaced edges (no phase)."""
        kk = int(round(k))
        if kk < 2:
            return 0.0
        edges = np.arange(kk, length, kk)
        tot = float(P[1:length].sum())
        if edges.size == 0 or tot <= 0:
            return 0.0
        return float(P[edges].sum()) / tot

    def score_axis(cands: list[int], P: np.ndarray, length: int, axis: int):
        # 1) screen: coarse phase step + few sample rows, full 4-term score
        coarse = []
        for k in cands:
            t1, t2, t3, t4, x0, n, bnds = score_candidate(
                float(k), axis, P, length,
                step=max(0.5, float(k) / 8.0), rows_max=32)
            coarse.append((t1 + t2 + t3 + t4, float(k)))
        coarse.sort(key=lambda t: (-t[0], t[1]))
        # 2) refine the top 3 at 0.25px with 256 sample rows
        scored = []
        for _, k in coarse[:2]:
            t1, t2, t3, t4, x0, n, bnds = score_candidate(k, axis, P, length, step=0.25, rows_max=128)
            scored.append([t1 + t2 + t3 + t4, float(k), x0, n, bnds])
        scored.sort(key=lambda t: (-t[0], t[1]))
        return scored

    scored_x = score_axis(cand_x, Pn_x, w, 1)
    scored_y = score_axis(cand_y, Pn_y, h, 0)
    bx = scored_x[0]
    by = scored_y[0]

    def uniform_score(P: np.ndarray, k: float, length: int) -> float:
        if k <= 1:
            return 0.0
        xs_ = np.arange(1, int(round(length / k))) * k
        xs_ = xs_[xs_ < length]
        if xs_.size == 0:
            return 0.0
        return float(P[np.round(xs_).astype(int)].mean())

    cands_report = []
    for sc, k, x0, n, _b in scored_x[:5]:
        cands_report.append({"axis": "x", "pitch": float(k), "score": round(sc, 5),
                             "score_uniform": uniform_score(Pn_x, float(k), w), "cols": n})
    for sc, k, x0, n, _b in scored_y[:5]:
        cands_report.append({"axis": "y", "pitch": float(k), "score": round(sc, 5),
                             "score_uniform": uniform_score(Pn_y, float(k), h), "rows": n})

    pitch_x = bx[1]
    pitch_y = by[1]
    cols = bx[3]
    rows = by[3]
    ambiguous = bool(len(scored_x) > 1 and (bx[0] - scored_x[1][0]) < 0.03) or \
        bool(len(scored_y) > 1 and (by[0] - scored_y[1][0]) < 0.03)

    return GridResult(
        pitch_x=pitch_x,
        pitch_y=pitch_y,
        phase_x=bx[2],
        phase_y=by[2],
        cols=cols,
        rows=rows,
        score_dp=bx[0],
        score_uniform=uniform_score(Pn_x, pitch_x, w),
        candidates=cands_report,
        ambiguous=ambiguous,
    )


def cell_edges(phase: float, pitch: float, count: int, length: int) -> list[int]:
    """Return integer cell boundaries [e_0, e_1, ..., e_count] clipped to [0,length]."""
    edges = []
    for i in range(count + 1):
        e = int(round(phase + i * pitch))
        edges.append(max(0, min(length, e)))
    return edges
