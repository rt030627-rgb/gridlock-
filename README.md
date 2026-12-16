# GridLock

**English** | [한국어](README.ko.md)

[![CI](https://github.com/rt030627-rgb/gridlock-/actions/workflows/ci.yml/badge.svg)](https://github.com/rt030627-rgb/gridlock-/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](https://www.python.org/)

**Zero-token deterministic pixel-art normalizer & local studio.** Recover a clean pixel grid from a blurry, upscaled, or JPEG-crushed image, clean the topology, drop the background, and export game-ready Indexed PNGs, `.gpl` palettes, and Aseprite JSON — entirely offline, with no AI model in the loop.

![GridLock Studio — cat Before/After split](docs/assets/studio-cat-split.png)

![GridLock Studio — chibi Before/After split](docs/assets/studio-chibi-split.png)

## Quick Start

```bash
pip install -e .            # native window mode: pip install -e ".[app]"
gridlock app                # launch the local desktop studio
gridlock snap input.jpg -o output.png   # zero-token CLI
```

## Key Features

- **Zero-token, deterministic Stage A** — A0 background key → A1 grid recovery → A2 cell sampling → A3 palette → A4 topology → A5 sel-out, with byte-identical reproducibility.
- **Fractional pitch recovery** — FFT sub-bin parabolic interpolation finds non-integer upscale factors (e.g. 1024/48 = 21.333).
- **High-contrast orphan protection** — 1×1 eyes, cheek blushes and highlights survive `clean_topology` (OKLab ΔE ≥ 0.15 guard) instead of being deleted as noise.
- **Background removal** — solid-colour and checkerboard keys, plus a 1px JPEG ringing ring stripper, produce a transparent index 0.
- **Game-ready exports** — Indexed PNG (`IHDR` colour type 3 + `tRNS`), GIMP/Aseprite `.gpl`, Aseprite JSON, or a `.zip` bundle of all three.
- **Stage B consistency gates** — 8 sprite-sheet gates (palette, alpha, height drift, ground align, centre drift, width drift, outline, flicker/loop seam), height correction, packer, multi-sheet split.
- **Local-only desktop studio** — a 3-pane vanilla-JS studio (candidates, split compare, palette editing, mask brush, undo/redo, zoom/pan) served on `127.0.0.1` with a one-time `#token=` session exchange.
- **No copyleft dependencies** — only Pillow, numpy and scipy in the core closure (MIT/BSD/Apache only).

## Benchmarks

| Metric | Result |
| :--- | :--- |
| Gate A1 (clean nearest) | **100%** |
| Gate A2 (`grid_exact`, 16 corruption categories mean) | **83.59%** (≥ 80% pass) |
| 16 MP peak memory | **137.5 MB** (< 150 MB) |
| Tests | **110 passed** |
| Dependency licence audit | **0 copyleft** |

Remaining weak spots (documented, not tuned on the evaluation set): bicubic 25%, scale_odd 37.5%, bilinear 50%, gaussian_noise / salt_pepper 62.5%.

## How It Works

| Module | Role |
| :--- | :--- |
| `gridlock/preprocess.py` | A0: header limits, alpha / checker / solid background decision, blend-ring strip |
| `gridlock/grid_recover.py` | A1: profiles, shrinkage normalisation, FFT + autocorrelation + run-length candidates, integer-boundary DP with MDL λ_cell, pair evaluation |
| `gridlock/sampler.py` | A2: area-weighted sampling, alpha hysteresis, leader clustering, weighted median |
| `gridlock/palette.py` | A3: K-Means++, complete-linkage merge, OKLCH ramp, preset parsers, Bayer dither |
| `gridlock/topology.py` | A4 clean (orphan / double-pixel / stray), A5 sel-out |
| `gridlock/pipeline.py` | Stage A orchestration + diagnostic report (`GLSD1` semantic digest) |
| `gridlock/stage_b.py` | Mode A-Sheet, 8 gates, height correction, packer, Aseprite JSON |
| `gridlock/server/` | FastAPI local studio: upload, live preview, exports, security (allow-list · `#token` exchange · If-Match · Origin) |
| `gridlock/cli.py` | `snap` / `pixelize` / `bench` / `serve` / `app`, exit codes 0/2/3/4/5 |

## Development

```bash
python3 -m pytest tests/ -q
python3 scripts/check_licenses.py
python3 scripts/gate_a2_eval.py
python3 scripts/perf_budget.py
```

Spec amendments discovered during implementation are recorded in [`SPEC_AMENDMENTS.md`](SPEC_AMENDMENTS.md) (A-01 … A-17b).

## Roadmap & Support

- **Done:** M0 baseline · M1 Stage A (Gate A1 100%, Gate A2 83.59%) · M2 local server security + perf budget · M3 Stage B + exporter · Desktop Studio (A-17).
- **Planned:** standalone `.exe` / `.app` binaries · ComfyUI custom node · batch sprite-sheet UI.

*Want updates? Star or sponsor the project.*
