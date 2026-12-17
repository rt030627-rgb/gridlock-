"""Golden semantic-digest snapshot (v0.2.5 Step 1 guard).

Runs Stage A on a fixed, deterministic synthetic corpus (no benchmark-generator
dependency, so build time stays well under a second) and records for each case:

  * ``semantic_digest`` (GLSD1: size + palette + index grid)
  * ``idx_shape`` and ``grid_chosen``
  * ``palette_hex``

``--check`` recomputes every case and exits 1 if any field differs from the
snapshot.  This is the "digest change == 0" gate of the v0.2.5 plan: a
vectorisation or float32 change that alters any output is caught here.

Usage:
  python3 scripts/golden_digests.py            # write reports/golden_digests_v020.json
  python3 scripts/golden_digests.py --check    # verify against the snapshot
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gridlock.pipeline import run_stage_a  # noqa: E402

SNAPSHOT = ROOT / "reports" / "golden_digests_v020.json"
PAL5 = [(220, 60, 60), (60, 220, 90), (60, 110, 220), (220, 200, 60), (140, 70, 200)]


def _rgba_from_grid(grid: np.ndarray, pal: list[tuple[int, int, int]], alpha: np.ndarray | None = None) -> np.ndarray:
    h, w = grid.shape
    out = np.zeros((h, w, 4), dtype=np.uint8)
    for v, (r, g, b) in enumerate(pal, start=1):
        m = grid == v
        out[m, 0] = r
        out[m, 1] = g
        out[m, 2] = b
    out[..., 3] = 255 if alpha is None else alpha
    return out


def build_cases() -> list[tuple[str, np.ndarray, dict]]:
    """Deterministic synthetic cases covering clean, odd pitch, phase, alpha, noise, pixelize."""
    cases: list[tuple[str, np.ndarray, dict]] = []

    def grid(seed: int, n: int) -> np.ndarray:
        return np.random.default_rng(seed).integers(1, 6, size=(n, n), dtype=np.uint8)

    # 1. clean nearest, integer pitch 8 (16x16 cells -> 128px)
    g = grid(101, 16)
    cases.append(("clean16_k8", _rgba_from_grid(np.kron(g, np.ones((8, 8), np.uint8)), PAL5),
                  {"palette_size": 8}))

    # 2. odd pitch 7 (24x24 cells -> 168px)
    g = grid(102, 24)
    cases.append(("clean24_k7_odd", _rgba_from_grid(np.kron(g, np.ones((7, 7), np.uint8)), PAL5),
                  {"palette_size": 8}))

    # 3. phase offset on a 16x16 grid, pitch 8 (content shifted 2 px = 0.25 cell)
    g = grid(103, 16)
    src = np.kron(g, np.ones((8, 8), np.uint8))
    cases.append(("phase_2px_k8", _rgba_from_grid(np.roll(src, 2, axis=1), PAL5), {"palette_size": 8}))

    # 4. transparent background sprite with a soft alpha ring (alpha path + hysteresis)
    g = grid(104, 16)
    k = 8
    alpha = np.full((16, 16), 255, dtype=np.uint8)
    alpha[0, :] = 0
    alpha[:, 0] = 0
    alpha[15, :] = 0
    alpha[:, 15] = 0
    alpha[1, 1] = 96   # boundary-alpha cell (0.376) -> hysteresis candidate
    alpha[1, 2] = 140  # boundary-alpha cell (0.549 -> core)
    big_g = np.kron(g, np.ones((k, k), np.uint8))
    big_alpha = np.kron(alpha, np.ones((k, k), np.uint8))
    rgba = _rgba_from_grid(big_g, PAL5, alpha=big_alpha)
    cases.append(("alpha_sprite_k8", rgba, {"palette_size": 8}))

    # 5. gaussian noise over a clean grid (tie-break / nearest robustness)
    g = grid(105, 16)
    clean = _rgba_from_grid(np.kron(g, np.ones((8, 8), np.uint8)), PAL5)
    n = np.random.default_rng(1050).normal(0.0, 12.0, size=(128, 128, 1))
    noisy = clean.copy()
    noisy[..., :3] = np.clip(clean[..., :3].astype(np.float64) + n, 0, 255).astype(np.uint8)
    cases.append(("gaussian_noise_k8", noisy, {"palette_size": 8}))

    # 6. pixelize mode with an explicit target size
    g = grid(106, 20)
    cases.append(("pixelize_t16", _rgba_from_grid(np.kron(g, np.ones((5, 5), np.uint8)), PAL5),
                  {"palette_size": 8, "mode": "pixelize", "target_size": 16}))

    # 7. protected-mask studio hook (A-18): one cell force-protected
    g = grid(107, 16)
    rg = np.kron(g, np.ones((8, 8), np.uint8))
    prot = np.zeros((16, 16), dtype=bool)
    prot[8, 8] = True
    cases.append(("protected_cell", _rgba_from_grid(rg, PAL5), {"palette_size": 8, "protected": prot}))

    # 8. grid_override candidate (A-17 studio path)
    g = grid(108, 16)
    cases.append(("grid_override", _rgba_from_grid(np.kron(g, np.ones((8, 8), np.uint8)), PAL5),
                  {"palette_size": 8, "grid_override": {
                      "pitch_x": 8.0, "pitch_y": 8.0, "phase_x": 0.0, "phase_y": 0.0,
                      "cols": 16, "rows": 16}}))

    return cases


def _run_case(rgba: np.ndarray, kwargs: dict) -> dict:
    kw = dict(kwargs)
    res = run_stage_a(rgba, **kw)
    gc = res.report.grid_chosen or {}
    return {
        "semantic_digest": res.report.semantic_digest,
        "idx_shape": list(res.idx.shape),
        "palette_hex": list(res.report.palette_hex),
        "grid_chosen": {k: gc.get(k) for k in ("pitch_x", "pitch_y", "phase_x", "phase_y", "cols", "rows")},
    }


def compute() -> dict:
    snap = {"version": "v0.2.0", "commit": "968641d", "cases": {}}
    for name, rgba, kwargs in build_cases():
        snap["cases"][name] = _run_case(rgba, kwargs)
    return snap


def check(snap: dict) -> tuple[bool, list[str]]:
    diffs: list[str] = []
    current = compute()
    for name, want in snap["cases"].items():
        got = current["cases"].get(name)
        if got is None:
            diffs.append(f"{name}: missing in current run")
            continue
        if got != want:
            for k in ("semantic_digest", "idx_shape", "palette_hex", "grid_chosen"):
                if got.get(k) != want.get(k):
                    diffs.append(f"{name}.{k}: {want.get(k)!r} -> {got.get(k)!r}")
    extra = set(current["cases"]) - set(snap["cases"])
    if extra:
        diffs.append(f"new cases not in snapshot: {sorted(extra)}")
    return (not diffs), diffs


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true", help="verify against the snapshot")
    ap.add_argument("--write", action="store_true", help="(re)write the snapshot")
    args = ap.parse_args(argv)

    if args.check:
        if not SNAPSHOT.exists():
            print(f"snapshot missing: {SNAPSHOT}", file=sys.stderr)
            return 2
        snap = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
        ok, diffs = check(snap)
        if ok:
            print(f"golden digests OK ({len(snap['cases'])} cases)")
            return 0
        print("GOLDEN DIGEST MISMATCH:", file=sys.stderr)
        for d in diffs:
            print("  " + d, file=sys.stderr)
        return 1

    snap = compute()
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT.write_text(json.dumps(snap, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {SNAPSHOT} ({len(snap['cases'])} cases)")
    for name, c in snap["cases"].items():
        print(f"  {name:20s} {c['semantic_digest'][:16]} {c['idx_shape']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
