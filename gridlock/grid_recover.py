"""Step A1 — grid recovery (§5.1 as amended by v0.9).

* Gradient profiles P_x / P_y with shrinkage normalisation P_x / (R_x + R_floor).
* Candidate pitches from autocorrelation and run-length combs.
* Phase-aware DP with integer pixel boundaries and MDL total cost + λ_cell·n.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

import numpy as np

from .cancel import BudgetExceeded, check_cancel
from .color_arr import rgb8_to_oklab_arr

# v0.5.0 Step 4: scale of the complexity penalty (term4). 1.0 = v0.4.x behaviour.
T4_SCALE = 0.9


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
    top_pairs: list[dict] = field(default_factory=list)   # A-17: studio candidates (x,y pair)


def _profiles(
    rgba: np.ndarray, fg: np.ndarray, w_alpha: float = 0.5, chunk_rows: int = 64
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return (P_x, R_x, P_y, R_y) arrays, length W and H respectively (index 0 unused).

    The OKLab conversion runs on 256-row strips and is accumulated in place, so a
    16MP input never holds a full H×W×3 float64 OKLab array (A-09 memory budget).
    """
    h, w = rgba.shape[:2]
    P_x = np.zeros(w, dtype=np.float64)
    R_x = np.zeros(w, dtype=np.float64)
    P_y = np.zeros(h, dtype=np.float64)
    R_y = np.zeros(h, dtype=np.float64)
    chunk = max(1, int(chunk_rows))

    prev_lab = None
    prev_a = None
    prev_fg = None
    for y0 in range(0, h, chunk):
        y1 = min(h, y0 + chunk)
        strip = rgba[y0:y1]
        lab = rgb8_to_oklab_arr(strip[:, :, :3])  # (chunk, W, 3)
        a = strip[:, :, 3].astype(np.float64)
        f = fg[y0:y1]

        d_lab_x = np.sqrt(((lab[:, 1:] - lab[:, :-1]) ** 2).sum(axis=-1))
        d_a_x = np.abs(a[:, 1:] - a[:, :-1]) / 255.0
        mask_x = f[:, 1:] | f[:, :-1]
        gx = np.where(mask_x, d_lab_x + w_alpha * d_a_x, 0.0)
        P_x[1:] += gx.sum(axis=0)
        R_x[1:] += mask_x.sum(axis=0)

        # vertical gradients inside the strip
        if y1 - y0 > 1:
            d_lab_y = np.sqrt(((lab[1:] - lab[:-1]) ** 2).sum(axis=-1))
            d_a_y = np.abs(a[1:] - a[:-1]) / 255.0
            mask_y = f[1:] | f[:-1]
            gy = np.where(mask_y, d_lab_y + w_alpha * d_a_y, 0.0)
            P_y[y0 + 1:y1] += gy.sum(axis=1)
            R_y[y0 + 1:y1] += mask_y.sum(axis=1)

        # seam between previous strip and this one
        if prev_lab is not None:
            d_lab_s = np.sqrt(((lab[0] - prev_lab) ** 2).sum(axis=-1))
            d_a_s = np.abs(a[0] - prev_a) / 255.0
            mask_s = f[0] | prev_fg
            gy = np.where(mask_s, d_lab_s + w_alpha * d_a_s, 0.0)
            P_y[y0] += gy.sum()
            R_y[y0] += mask_s.sum()

        prev_lab = lab[-1]
        prev_a = a[-1]
        prev_fg = f[-1]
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
        # A-08: ±1 suppression is skipped for small pitches (<=12) so a 5/7 peak
        # cannot knock the true 6 out of the list.
        if lam > 12 and any(abs(lam - o) <= 1 for o in out):
            continue
        out.append(lam)
        if len(out) >= top:
            break
    return sorted(out)


def _fft_peaks(profile: np.ndarray, length: int):
    """Return (k_int_list, k_float_list) from the 1D FFT power spectrum (A-08 + A-15).

    k_int_list is exactly the A-08 procedure (integer bins, no interpolation).
    k_float_list adds sub-bin parabolic interpolation
    `delta = 0.5*(m[f-1]-m[f+1])/(m[f-1]-2m[f]+m[f+1])`, `k = (length-1)/(f+delta)`
    for genuine local magnitude maxima whose k differs from an integer by >= 0.08 —
    this is how non-integer scales (scale_odd k+0.3, 1024/48 = 21.333) enter the
    candidate set. Kept separate so the integer candidate order is unchanged.
    """
    p = profile[1:length].astype(np.float64)
    n = p.size
    if n < 8:
        return [], []
    q = (p - p.mean()) * np.hanning(n)
    mag = np.abs(np.fft.rfft(q))
    spec = mag ** 2
    spec[0] = 0.0
    order = np.argsort(spec)[::-1]
    ints: list[float] = []
    for f in order:
        if f <= 0:
            continue
        k = float(int(round(n / float(f))))
        if k < 2 or k > n // 2:
            continue
        if k > 12 and any(abs(k - m) <= 1 for m in ints):
            continue
        if k <= 12 and k in ints:
            continue
        ints.append(k)

    floats: list[float] = []
    peak_max = float(mag[1:].max()) if mag.size > 1 else 0.0
    for f in order:
        fk = int(f)
        if fk < 1 or fk >= mag.size - 1:
            continue
        m0, m1, m2 = float(mag[fk - 1]), float(mag[fk]), float(mag[fk + 1])
        if not (m1 >= m0 and m1 >= m2):  # genuine local maximum only
            continue
        if m1 < 0.15 * peak_max:
            continue
        den = m0 - 2.0 * m1 + m2
        if abs(den) <= 1e-12:
            continue
        delta = float(max(-0.5, min(0.5, 0.5 * (m0 - m2) / den)))
        ff = fk + delta
        if ff <= 0:
            continue
        kf = (length - 1) / ff
        if kf < 2 or kf > n // 2:
            continue
        if abs(kf - round(kf)) < 0.08:
            continue
        if all(abs(kf - m) >= 0.15 for m in floats):
            floats.append(float(kf))
    return ints, floats


def _fft_candidates(profile: np.ndarray, length: int, top: int = 4) -> list[float]:
    """Integer FFT pitch candidates (A-08 behaviour kept for callers/tests)."""
    ints, _floats = _fft_peaks(profile, length)
    return ints[:top]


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


def _dp_phase(
    P: np.ndarray, W: int, k: float, x0: float, w_e: float, w_w: float,
    lambda_cell: float, band_factor: float = 0.5, band_min: float = 4.0,
    cache: dict | None = None,
) -> tuple[float, int, list[int]]:
    """Solve the integer-boundary DP for a given phase; returns (total_cost+λn, n, boundaries).

    v0.2.5 Step 2: `cache` (per recover_grid call) memoises (W, k, x0) — the coarse
    screen, the refine scan and the ±0.25 refinements evaluate the same phase twice
    in ~60% of calls; the result is a pure function of those keys.
    """
    if cache is not None:
        # id(P) disambiguates the x profile (Pn_x) from the y profile (Pn_y): a
        # square image has the same W on both axes, so (W, k, x0) alone collides.
        ck = (id(P), W, k, x0)
        hit = cache.get(ck)
        if hit is not None:
            return hit
    out = _dp_phase_uncached(P, W, k, x0, w_e, w_w, lambda_cell, band_factor, band_min)
    if cache is not None:
        cache[ck] = out
    return out


def _dp_phase_uncached(
    P: np.ndarray, W: int, k: float, x0: float, w_e: float, w_w: float,
    lambda_cell: float, band_factor: float = 0.5, band_min: float = 4.0,
) -> tuple[float, int, list[int]]:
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
    step: float = 0.25, cache: dict | None = None, cancel_event=None,
    budget_check=None,
) -> tuple[float, float, int, list[int]]:
    """Scan x0 in (-k, 0] at `step` px (default 0.25); (best_cost, best_x0, n, boundaries)."""
    best_cost = float("inf")
    best_x0 = 0.0
    best_n = 0
    best_b = []
    steps = max(1, int(round(k / step)))
    seen: dict[int, tuple[float, int, list[int]]] = {}
    for s in range(steps):
        if (s & 7) == 0:
            check_cancel(cancel_event)   # v0.4.1: cooperative cancel inside the scan
            if budget_check is not None:
                budget_check()
        x0 = -k + s * step if s > 0 else 0.0
        # several x0 values produce the same integer bands -> cache by rounded centre
        key = int(round(x0 * 4)) * 7919 + int(round((W - x0) / k)) * 31
        if key in seen:
            cost, n, b = seen[key]
        else:
            cost, n, b = _dp_phase(P, W, k, x0, w_e, w_w, lambda_cell, cache=cache)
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
    w_aspect: float = 0.20,
    cancel_event=None,
    time_budget_s: float | None = None,
) -> GridResult:
    """Detect (pitch_x, phase_x, cols) and (pitch_y, phase_y, rows).

    v0.4.1: ``cancel_event`` (cooperative cancel) and ``time_budget_s`` (Snap
    high-resolution guard, only passed when max(w, h) > 1024) are optional and
    leave the <= 1024 px path unchanged.
    """
    check_cancel(cancel_event)
    _t_start = time.monotonic()

    def _budget() -> None:
        if time_budget_s is not None and (time.monotonic() - _t_start) > time_budget_s:
            raise BudgetExceeded("snap_a1_budget_exceeded")

    h, w = rgba.shape[:2]
    P_x, R_x, P_y, R_y = _profiles(rgba, fg, w_alpha)

    # bbox without np.nonzero: on 16MP all-foreground input nonzero() allocates
    # two int64 arrays (256MB). Reduce to per-axis booleans first (A-09).
    rows_has = fg.any(axis=1)
    cols_has = fg.any(axis=0)
    if not rows_has.any() or not cols_has.any():
        return GridResult(1.0, 1.0, 0.0, 0.0, w, h, 0.0, 0.0, [], True, ["empty_fg"])
    y_lo = int(np.argmax(rows_has))
    y_hi = int(h - 1 - np.argmax(rows_has[::-1]))
    x_lo = int(np.argmax(cols_has))
    x_hi = int(w - 1 - np.argmax(cols_has[::-1]))
    h_fg = float(y_hi - y_lo + 1)
    w_fg = float(x_hi - x_lo + 1)

    Pn_x = _normalise(P_x, R_x, h_fg)
    Pn_y = _normalise(P_y, R_y, w_fg)
    # v0.2.5 Step 2: one DP memo for the whole recover_grid call (exact (W,k,x0) key)
    dp_cache: dict = {}

    def candidates_for(profile: np.ndarray, rgba_axis: int, length: int) -> list[int]:
        # A-08: per-detector quota (FFT 4 / autocorrelation 4 / run-length 4) so no
        # single detector fills the budget with multiples of the base pitch.
        quota = max(1, top_candidates // 3)
        ff_int, ff_flt = _fft_peaks(profile, length)
        ff = ff_int[:quota]
        ac = _autocorr_candidates(profile, max_lag=max(2, min(length // 2, 512)), top=quota)
        rl = _run_length_candidates(rgba, axis=rgba_axis, top=quota)

        def _push(dst: list[float], kk: float) -> bool:
            if 2 <= kk < length and all(abs(kk - m) > 1 for m in dst):
                dst.append(float(kk))
                return True
            return False

        def _push_float(dst: list[float], kk: float) -> bool:
            if 2 <= kk < length and all(abs(kk - m) >= 0.15 for m in dst):
                dst.append(float(kk))
                return True
            return False

        merged: list[float] = []
        for group in (ff, ac, rl):
            for kk in group:
                _push(merged, kk)
        # divisor injection: a detected multiple p implies p/2, p/3, p/4 as
        # candidate base pitches (a 24px autocorrelation peak may hide a 6px grid)
        seeds = list(merged)
        for p in seeds[:6]:
            for div in (2, 3, 4):
                if p % div == 0:
                    _push(merged, p // div)
        # A-15: fractional FFT pitches (sub-bin parabolic interpolation) are added
        # after the integer set, so they can never displace an integer candidate.
        # Their divisors too (24.68/4 = 6.17 covers scale_odd's 6.31 pitch, which
        # the integer-only divisor injection cannot reach).
        for kk in ff_flt[:1]:
            # only accept a fractional pitch as a refinement of a nearby integer
            # candidate (scale_odd 6.31 next to 6); a lone fractional peak far from
            # any integer (bilinear 23.26 vs 24) is often a spectral side lobe
            if any(abs(kk - m) <= 0.35 for m in merged):
                _push_float(merged, kk)
        return merged[: top_candidates + 6]

    check_cancel(cancel_event)
    _budget()
    cand_x = candidates_for(Pn_x, 1, w)
    check_cancel(cancel_event)
    _budget()
    cand_y = candidates_for(Pn_y, 0, h)

    def score_candidate(k: float, axis: int, P: np.ndarray, length: int, step: float = 0.25,
                        rows_max: int = 256, x0_fixed: float | None = None,
                        lab_cache: dict | None = None):
        """4-term candidate score (§5.1): boundary energy ratio, within-segment purity,
        round-trip deltaE, and a complexity penalty for cell count."""
        if x0_fixed is not None:
            c0, n, bnds = _dp_phase(P, length, float(k), x0_fixed, w_e, w_w, lambda_cell,
                                    cache=dp_cache)
            cost, x0 = c0, x0_fixed
        else:
            cost, x0, n, bnds = _phase_scan(P, length, float(k), w_e, w_w, lambda_cell,
                                            step=step, cache=dp_cache, cancel_event=cancel_event,
                                            budget_check=_budget)
        edges = sorted({int(e) for e in bnds if 1 <= int(e) < length})

        # term 1: comb contrast (A-08) — boundary energy vs cell-centre energy.
        # share-of-energy took `sum(cuts)/sum(all)`, which shrinks with the number
        # of cuts and therefore favours 2px/3px lattices on blurry input. Contrast
        # between chosen cuts and the midpoints of the cells they delimit is ~1
        # for the true period, ~0 for half (cuts fall inside a cell) and for double
        # (moments where every cell boundary is a cut).
        if edges:
            cuts_all = [0] + edges + [length]
            mids = []
            for a, b in zip(cuts_all, cuts_all[1:]):
                m = int((a + b) // 2)
                if 1 <= m < length:
                    mids.append(m)
            bvals = P[np.array(edges, dtype=int)]
            mvals = P[np.array(mids, dtype=int)] if mids else np.zeros(1)
            contrast = float((bvals.mean() - mvals.mean()) / (bvals.mean() + mvals.mean() + 1e-9))
            contrast = max(-1.0, min(1.0, contrast))
            # A-08: contrast alone stays high for multiples (their cuts are also
            # true cuts and midpoints can land on another boundary), so it is
            # multiplied by the boundary-energy share, which prefers the finest
            # period that explains the energy.
            tot_e = float(P[1:length].sum())
            share = float(bvals.sum()) / tot_e if tot_e > 0 else 0.0
            term1 = contrast * share
        else:
            term1 = 0.0

        # term 2/3: purity along the axis. Only the sampled rows are converted to
        # OKLab, so the candidate score never holds a whole-image float64 array.
        # v0.2.5 (Step 2): the sampled-rows OKLab conversion does not depend on the
        # candidate, so score_axis passes a cache and every candidate after the
        # first reuses it (removes ~40 repeated conversions per axis).
        ck = (axis, rows_max)
        if lab_cache is not None and ck in lab_cache:
            lab_a, fg_a = lab_cache[ck]
        elif axis == 1:
            row_idx = np.arange(0, rgba.shape[0], max(1, int(np.ceil(rgba.shape[0] / rows_max))))
            lab_a = rgb8_to_oklab_arr(rgba[row_idx, :, :3])
            fg_a = fg[row_idx]
            if lab_cache is not None:
                lab_cache[ck] = (lab_a, fg_a)
        else:
            col_idx = np.arange(0, rgba.shape[1], max(1, int(np.ceil(rgba.shape[1] / rows_max))))
            lab_a = np.transpose(rgb8_to_oklab_arr(rgba[:, col_idx, :3]), (1, 0, 2))
            fg_a = fg[:, col_idx].T
            if lab_cache is not None:
                lab_cache[ck] = (lab_a, fg_a)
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
            # v0.5.0 Step 1: a non-varying foreground (uniform colour, so total_var is
            # numerically zero) gives no purity information — use the neutral value
            # instead of an arbitrary 1.0 (k divides the constant) or 0.0.  ratio
            # wvar/total_var on float noise used to strip term2 of its meaning.
            if total_var > 1e-9:
                term2 = 1.0 - min(1.0, wvar / total_var)
            else:
                term2 = 0.5
            term3 = 1.0 - min(1.0, wde / 0.2)
        term4 = -0.5 * T4_SCALE * math.log2(max(1, n) * max(1, n)) / math.log2(256.0 * 256.0)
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
        # v0.2.5 (Step 2): sampled-row OKLab cache per rows_max (one axis at a time)
        lab_cache: dict = {}
        # 1) screen: coarse phase step + few sample rows, full 4-term score
        coarse = []
        for k in cands:
            check_cancel(cancel_event)   # v0.4.1: cancel between candidates
            _budget()
            t1, t2, t3, t4, x0, n, bnds = score_candidate(
                float(k), axis, P, length,
                step=max(0.5, float(k) / 8.0), rows_max=64, lab_cache=lab_cache)
            coarse.append((t1 + t2 + t3 + t4, float(k)))
        coarse.sort(key=lambda t: (-t[0], t[1]))
        # 2) refine the top 3: 0.5px full scan then 0.25px in a ±0.5 window around the
        # best phase (same 0.25px final resolution, about half the DP calls).
        # (v0.2.5 Step 2: a coarse-gap early exit was measured on the calibration set
        # but rejected — it changed the digest on corrupt/phase_offset, and the golden
        # 0-diff rule outranks the small saving; all coarse gaps were <= 0.063.)
        scored = []
        for _, k in coarse[:3]:
            check_cancel(cancel_event)
            _budget()
            kf = float(k)
            h = max(0.5, kf / 8.0)
            t1, t2, t3, t4, x0, n, bnds = score_candidate(kf, axis, P, length, step=h, rows_max=128,
                                                          lab_cache=lab_cache)
            base = t1 + t2 + t3 + t4
            cx0 = x0
            for dx in (-0.25, 0.25):
                c = cx0 + dx
                if c > 0:
                    continue
                r1, r2, r3, r4, rx0, rn, rb = score_candidate(kf, axis, P, length, step=0.25, rows_max=128,
                                                               x0_fixed=c, lab_cache=lab_cache)
                if r1 + r2 + r3 + r4 > base:
                    base, x0, n, bnds = r1 + r2 + r3 + r4, rx0, rn, rb
            scored.append([base, kf, x0, n, bnds])
        scored.sort(key=lambda t: (-t[0], t[1]))
        return scored

    scored_x = score_axis(cand_x, Pn_x, w, 1)
    scored_y = score_axis(cand_y, Pn_y, h, 0)

    # §5.1 pair evaluation (A-12): pick the (k_x, k_y) pair jointly with an aspect
    # soft penalty, so a blur/resample that makes one axis fall to a divisor (3px
    # vs 6px) cannot win while the other axis is strongly right.
    pairs = []
    for sx in scored_x[:4]:
        for sy in scored_y[:4]:
            pen = w_aspect * abs(math.log2(sx[1] / sy[1])) if sx[1] > 0 and sy[1] > 0 else 0.0
            pairs.append((sx[0] + sy[0] - pen, sx, sy))
    pairs.sort(key=lambda t: (-t[0], t[1][1], t[2][1]))
    _pair_score, bx, by = pairs[0]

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

    # A-17: expose the top (pitch_x, pitch_y) pairs for the studio candidate panel.
    top_pairs = []
    for ps, sx, sy in pairs[:3]:
        top_pairs.append({
            "score": round(float(ps), 5),
            "pitch_x": float(sx[1]), "pitch_y": float(sy[1]),
            "phase_x": float(sx[2]), "phase_y": float(sy[2]),
            "cols": int(sx[3]), "rows": int(sy[3]),
        })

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
        top_pairs=top_pairs,
    )


MAX_MANUAL_CELLS = 1024


def recover_grid_manual(
    rgba: np.ndarray,
    fg: np.ndarray,
    cancel_event=None,
    *,
    pitch_x: float | None = None,
    pitch_y: float | None = None,
    cols: int | None = None,
    rows: int | None = None,
    w_alpha: float = 0.5,
    w_e: float = 1.0,
    w_w: float = 2.0,
    lambda_cell: float = 0.05,
) -> GridResult:
    """v0.3.0 Step 1: phase-only grid from an explicit pitch or W×H (A1 skipped).

    No candidate search: the artist supplies the pitch (or the logical W×H) and
    only the phase scan (the §5.1 DP) runs on each axis. Invalid overrides raise
    InputError("E_BAD_GRID_OVERRIDE").
    """
    from .preprocess import InputError

    h, w = rgba.shape[:2]

    def _axis(pitch: float | None, count: int | None, length: int, name: str) -> tuple[float, int]:
        if count is not None:
            try:
                count = int(count)
            except (TypeError, ValueError):
                raise InputError("E_BAD_GRID_OVERRIDE", f"bad {name} count")
            if count < 1 or count > MAX_MANUAL_CELLS:
                raise InputError("E_BAD_GRID_OVERRIDE",
                                 f"{name} count must be 1..{MAX_MANUAL_CELLS} (got {count})")
            k = length / float(count)
        else:
            try:
                k = float(pitch)  # type: ignore[arg-type]
            except (TypeError, ValueError):
                raise InputError("E_BAD_GRID_OVERRIDE", f"bad {name} pitch")
            if not math.isfinite(k) or k < 1.0:
                raise InputError("E_BAD_GRID_OVERRIDE", f"{name} pitch must be >= 1.0 (got {pitch})")
            count = int(round(length / k))
            if count < 1 or count > MAX_MANUAL_CELLS:
                raise InputError("E_BAD_GRID_OVERRIDE",
                                 f"{name} count must be 1..{MAX_MANUAL_CELLS} (got {count})")
        if k < 1.0:
            raise InputError("E_BAD_GRID_OVERRIDE", f"{name} pitch must be >= 1.0 (got {k:.3f})")
        return float(k), int(count)

    px_, cols_ = _axis(pitch_x, cols, w, "x")
    py_, rows_ = _axis(pitch_y, rows, h, "y")

    rows_has = fg.any(axis=1)
    cols_has = fg.any(axis=0)
    if not rows_has.any() or not cols_has.any():
        return GridResult(px_, py_, 0.0, 0.0, cols_, rows_, 0.0, 0.0, [], True,
                          ["empty_fg", "manual_grid"])

    y_lo = int(np.argmax(rows_has))
    y_hi = int(h - 1 - np.argmax(rows_has[::-1]))
    x_lo = int(np.argmax(cols_has))
    x_hi = int(w - 1 - np.argmax(cols_has[::-1]))
    h_fg = float(y_hi - y_lo + 1)
    w_fg = float(x_hi - x_lo + 1)

    P_x, R_x, P_y, R_y = _profiles(rgba, fg, w_alpha)
    Pn_x = _normalise(P_x, R_x, h_fg)
    Pn_y = _normalise(P_y, R_y, w_fg)
    cache: dict = {}
    cost_x, x0, _nx, _bx = _phase_scan(Pn_x, w, px_, w_e, w_w, lambda_cell, cache=cache)
    cost_y, y0, _ny, _by = _phase_scan(Pn_y, h, py_, w_e, w_w, lambda_cell, cache=cache)

    def _uniform(P: np.ndarray, k: float, length: int) -> float:
        if k <= 1:
            return 0.0
        xs_ = np.arange(1, int(round(length / k))) * k
        xs_ = xs_[xs_ < length]
        if xs_.size == 0:
            return 0.0
        return float(P[np.round(xs_).astype(int)].mean())

    cands = [
        {"axis": "x", "pitch": px_, "score": round(float(cost_x), 5),
         "score_uniform": _uniform(Pn_x, px_, w), "cols": cols_},
        {"axis": "y", "pitch": py_, "score": round(float(cost_y), 5),
         "score_uniform": _uniform(Pn_y, py_, h), "rows": rows_},
    ]
    pair = {"score": round(float(cost_x + cost_y), 5), "pitch_x": px_, "pitch_y": py_,
            "phase_x": float(x0), "phase_y": float(y0), "cols": cols_, "rows": rows_}
    return GridResult(
        pitch_x=px_, pitch_y=py_, phase_x=float(x0), phase_y=float(y0),
        cols=cols_, rows=rows_, score_dp=float(cost_x + cost_y),
        score_uniform=_uniform(Pn_x, px_, w), candidates=cands,
        ambiguous=False, warnings=["manual_grid"], top_pairs=[pair],
    )


def cell_edges(phase: float, pitch: float, count: int, length: int) -> list[int]:
    """Return integer cell boundaries [e_0, e_1, ..., e_count] clipped to [0,length]."""
    edges = []
    for i in range(count + 1):
        e = int(round(phase + i * pitch))
        edges.append(max(0, min(length, e)))
    return edges


def candidate_plan(pairs: list[dict], img_w: int, img_h: int) -> list[dict]:
    """v2.5 owner re-check 9/10: order candidate grids to try.

    A dense pair (>= DENSE_CELL_THRESHOLD cells) gets pitch-escalated variants:
    x1.5 and the smallest integer scale whose cell count drops below the
    threshold.  The same rule is used for face-texture photos (re-check 10,
    failure 3).

    v2.5 speed pass (owner direction): a dense candidate is no longer marked
    ``skipped`` — it is attempted like any other candidate, with the 20 s
    dense-grid budget left as the safety net.  The escalated variants stay in
    the plan right after it as fallbacks for a grid that does hit the budget.
    """
    import math

    from .cancel import DENSE_CELL_THRESHOLD

    def _pitch_key(p: dict) -> tuple[float, float]:
        return (round(float(p["pitch_x"]), 4), round(float(p["pitch_y"]), 4))

    def _scaled_pair(pair: dict, scale: float) -> dict:
        px = float(pair["pitch_x"]) * scale
        py = float(pair["pitch_y"]) * scale
        phx, phy = float(pair["phase_x"]), float(pair["phase_y"])
        return {"score": float(pair.get("score", 0.0)), "pitch_x": px, "pitch_y": py,
                "phase_x": phx, "phase_y": phy,
                "cols": max(1, int(math.ceil((img_w - phx) / px))),
                "rows": max(1, int(math.ceil((img_h - phy) / py)))}

    plan: list[dict] = []
    seen_pitch: set[tuple[float, float]] = set()
    for pair in pairs[:3]:
        cells = int(pair["cols"]) * int(pair["rows"])
        if cells < DENSE_CELL_THRESHOLD:
            if _pitch_key(pair) not in seen_pitch:
                seen_pitch.add(_pitch_key(pair))
                plan.append({"pair": pair, "escalated": False})
            continue
        # v2.5 speed pass: the dense pair is attempted, not skipped
        if _pitch_key(pair) not in seen_pitch:
            seen_pitch.add(_pitch_key(pair))
            plan.append({"pair": pair, "escalated": False})
        k = 2
        while cells / (k * k) >= DENSE_CELL_THRESHOLD:
            k += 1
        for sc in (1.5, float(k)):
            ep = _scaled_pair(pair, sc)
            if _pitch_key(ep) in seen_pitch:
                continue
            seen_pitch.add(_pitch_key(ep))
            plan.append({"pair": ep, "escalated": True})
    return plan
