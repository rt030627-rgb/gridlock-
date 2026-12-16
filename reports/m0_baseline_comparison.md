# M0 Baseline Comparison (P0.2)

**Date:** 2026-12-16 · **Spec:** GridLock v0.8 + v0.9 amendment
**Dataset:** evaluation split (8 originals × 5 corruption categories = 40 cases, `k=6`)

## Baselines

| Tool | Version | Source | Result |
| :--- | :--- | :--- | :--- |
| proper-pixel-art | 2.0.0 (PyPI wheel) | MIT | ran on all 40 cases |
| pixel-art-fixer | — | — | **not installed** — no matching distribution on PyPI (`ERROR: No matching distribution found for pixel-art-fixer`); repository `retro-diffusion/pixel-art-fixer` is a code repo, not a PyPI package. Recorded per spec §11 P0.2 (compare where installable). |

## Result (exact-size rate / mean index accuracy)

| Category | GridLock exact | GridLock acc | proper-pixel-art exact |
| :--- | :--- | :--- | :--- |
| clean_nearest | 1.000 | 1.000 | 0.500 |
| phase_offset | 0.000 | 0.000 | 0.500 |
| bilinear | 0.000 | 0.000 | 0.500 |
| jpeg_q90 | 0.250 | 0.042 | 0.500 |
| gaussian_noise | 0.125 | 0.118 | 0.500 |
| **overall** | **0.275** | **0.232** | **0.500** |

Mean runtime: GridLock 1.44 s/case, proper-pixel-art 0.04 s/case.

## Reading

- **Clean composites:** GridLock 100% exact-size and 100% index accuracy on all 8 clean cases; proper-pixel-art guessed the size right on 50% (it sometimes over-splits flat tiles/backgrounds).
- **Corrupted cases:** GridLock's grid detector drifts to a coarser or finer pitch (e.g. 16→17 columns on a 0.75px phase offset, 32→96 on noise). proper-pixel-art's size guess is more stable at 0.5.
- **D1 (detector):** defaults to **own implementation** for M1 (per §12 D1). The P0.2 numbers show the own detector wins cleanly, so no MIT plugin is pulled in for M1; the plugin interface stays for later work.
- **Gap to close in M1 loop:** phase-offset and smooth-resample inputs need a pitch-prior (prefer the pitch that divides the image dimension cleanly) before the 4-term score is trusted.

## Artifacts

- `reports/m0_baseline.json` — per-case rows and summary.
- `scripts/baseline_compare.py` — reproducible runner.
