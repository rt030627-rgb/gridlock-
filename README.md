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
pip install -e ".[web,app]"   # studio + native window
gridlock app                  # launch the local desktop studio
gridlock snap input.jpg -o output.png   # zero-token CLI
```

### Standalone desktop app (no Python)

Prebuilt desktop app bundles are attached to each
[GitHub Release](https://github.com/rt030627-rgb/gridlock-/releases):

| Platform | Bundle | Requirements |
| :--- | :--- | :--- |
| Windows 10 / 11 x64 | `GridLock-v*-windows-x64.zip` | WebView2 runtime (preinstalled on Windows 11; install from Microsoft on Windows 10) |
| macOS Apple Silicon | `GridLock-v*-macos-arm64.zip` | macOS 12+ |

Unzip, then run `GridLock.exe` (Windows) or `GridLock.app` (macOS).

**Windows — SmartScreen.** A downloaded zip inherits the Mark-of-the-Web, so the
first run may show "Windows protected your PC" → *More info* → *Run anyway*.
If Python.Runtime.dll is still blocked, tick **Unblock** in the ZIP properties
before extracting, or run
`Get-ChildItem -Path "<extracted folder>" -Recurse | Unblock-File` in PowerShell.
(Unofficial upstream builds are unsigned.)

**macOS — first launch.** The app is ad-hoc signed, not notarized.
- **macOS 15 (Sequoia) and later:** double-click once; macOS blocks it → *System Settings › Privacy & Security* → **Open Anyway** → confirm with your password.
- **macOS 14 and earlier:** right-click the app → **Open** → **Open**.
- Advanced: `xattr -dr com.apple.quarantine /Applications/GridLock.app`.

**Updating.** Quit GridLock, replace the app folder with the new unzipped
bundle (your projects stay in `~/.gridlock`).
**Uninstalling.** Delete the app folder and `~/.gridlock` (projects, settings,
logs).

**Other platforms.** Intel Macs and Linux: run from source with
`pip install -e ".[web,app]"` and `gridlock app`.

### Verifying downloads

Each release attaches `SHA256SUMS.txt`. Check the archive with
`sha256sum -c SHA256SUMS.txt` (Linux/macOS) or
`Get-FileHash .\GridLock-*.zip -Algorithm SHA256` (PowerShell), and compare
with the release notes.

## Key Features

- **Zero-token, deterministic Stage A** — A0 background key → A1 grid recovery → A2 cell sampling → A3 palette → A4 topology → A5 sel-out, with byte-identical reproducibility.
- **Fractional pitch recovery** — FFT sub-bin parabolic interpolation finds non-integer upscale factors (e.g. 1024/48 = 21.333).
- **High-contrast orphan protection** — 1×1 eyes, cheek blushes and highlights survive `clean_topology` (OKLab ΔE ≥ 0.15 guard) instead of being deleted as noise.
- **Background removal** — solid-colour and checkerboard keys, plus a 1px JPEG ringing ring stripper, produce a transparent index 0.
- **Game-ready exports** — Indexed PNG (`IHDR` colour type 3 + `tRNS`), GIMP/Aseprite `.gpl`, Aseprite JSON, or a `.zip` bundle of all three. Studio export offers 1× / 4× / 8× nearest upscaling (the default 1× is unchanged).
- **Stage B consistency gates** — 8 sprite-sheet gates (palette, alpha, height drift, ground align, centre drift, width drift, outline, flicker/loop seam), height correction, packer, multi-sheet split.
- **Local-only desktop studio** — a 3-pane vanilla-JS studio (candidates, split compare, palette editing, mask brush, undo/redo, zoom/pan) served on `127.0.0.1` with a one-time `#token=` session exchange.
- **v0.3.0 — manual grid override** — `gridlock snap --pitch K|KX,KY` or `--grid WxH` (and the studio manual grid form) skips the candidate search and runs only the phase scan; an `ambiguous` banner appears when the grid is uncertain.
- **v0.3.0 — folder batch CLI** — `gridlock batch <in> -o <out>` streams one image at a time, preserves relative sub-paths with `--recursive`, skips existing outputs unless `--overwrite`, supports `--palette-lock` / `--palette-file` and `--scale 1|4|8`, and writes a JSON report.
- **v0.3.0 — multi-frame sheet studio** — drop 2+ images for a filmstrip, apply an atomic all-or-nothing palette lock to every frame (progress + cancel), and export a `sheet.png` + `sheet.json` + `palette.gpl` ZIP whose pixel coordinates scale together.
- **No copyleft dependencies** — only Pillow and numpy in the core closure (MIT/BSD/Apache only); `check_licenses.py` audits the full closure.

## Benchmarks

| Metric | Result |
| :--- | :--- |
| Gate A1 (clean nearest) | **100%** |
| Gate A2 (`grid_exact`, 16 corruption categories mean) | **87.5%** (≥ 80% pass) |
| 16 MP peak memory | **137.5 MB** (< 150 MB; VmHWM delta 78 MB) |
| 16 MP elapsed | **12.9 s** |
| phase_preview p95 | **29.43 ms** (budget 50 ms) |
| Stage A 1024 px | **942.2 ms** (budget 2000 ms) |
| Tests | **231 passed** |
| Dependency licence audit | **0 copyleft** |
| Packaged app smoke test | `--smoke-test` (static → exchange → Stage A → PNG export) |

Remaining weak spots (documented, not tuned on the evaluation set): bicubic 37.5%, scale_odd 50%, bilinear 50%. The two noise categories (gaussian_noise 87.5%, salt_pepper 100%) improved with v0.2.5's conditional A0 3×3 median.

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
| `gridlock/server/` | FastAPI local studio: upload, live preview, exports, security (allow-list · `#token` exchange · If-Match · Origin), native save bridge (`bridge.py`), packaged smoke test (`smoke.py`) |
| `packaging/` | Desktop app entry point, PyInstaller spec, icon generator, release constraints |
| `gridlock/cli.py` | `snap` / `pixelize` / `bench` / `batch` / `serve` / `app`, exit codes 0/2/3/4/5 |
| `gridlock/batch.py` | v0.3.0 folder batch: relpath-preserving, skip/overwrite, palette lock, per-file error isolation |
| `gridlock/server/sheet.py` | v0.3.0 multi-frame sheet: frame index, atomic palette-lock job, scaled sheet ZIP export |
| `scripts/eval_real.py` | v0.3.0 Gate A3 observation harness (`split=real`, observation only) |
| `gridlock/filename_safety.py` | v0.3.5 filename sanitising: Windows reserved devices, trailing dots/spaces, path parts |
| `gridlock/server/progress.py` | v0.4.0 per-step Stage A progress for the % loading overlay (in-memory) |
| `gridlock/server/frames.py` | v0.4.1 per-frame state (grid, palette, mask, params, A0 cache) |
| `gridlock/server/compute.py` | v0.4.1 cooperative-cancel job registry (progress, cancel, commit lock) |
| `gridlock/server/cache.py` | v0.4.2 per-frame stage cache keys (`source_hash` + `mask_version`) |
| `gridlock/cancel.py` | v0.4.1 cancel signal · 1024px high-res Snap time budget |

## Development

```bash
python3 -m pytest tests/ -q
python3 scripts/check_licenses.py
python3 scripts/gate_a2_eval.py
python3 scripts/perf_budget.py
```

Spec amendments discovered during implementation are recorded in [`SPEC_AMENDMENTS.md`](SPEC_AMENDMENTS.md) (A-01 … A-19).

### Building the desktop app

```bash
pip install -e ".[web,app]" pyinstaller
python packaging/make_icons.py
pyinstaller packaging/gridlock.spec --noconfirm
dist/GridLock/GridLock --smoke-test smoke.json    # headless check
```

Tagging `v*` runs `.github/workflows/release.yml`: version single-source check →
tests → licence audit → Windows/macOS builds → built-app smoke test → GitHub
Release with zips and `SHA256SUMS.txt`. The macOS arm64 zip is built on
GitHub's `macos-15` (Apple Silicon) runner as a best-effort job.

## Roadmap & Support

- **v0.4.2 — preview speed · UX fixes** — `E_HIGH_RES_SNAP` gets its own message and a one-click `Pixelize로 바로 열기` retry (the held `File` is released on retry, toast dismissal or any new upload) / added or switched frames carry their 3 candidate cards, `bg` and timings / `자동 복귀` syncs the grid inputs with the auto result / per-frame A0 + A1 stage cache keyed by `source_hash` + `mask_version` (A0/A1 skipped on pitch/phase/orphan_de edits, invalidated on mask or source change) / a new preview preempts only the same frame's running preview (palette-lock jobs untouched) / A4 topology vectorized (256 px sprite 1460 → ~295 ms, golden 168 cases 0 diff).
- **v0.4.1 — hotfix: frame isolation · cancel** — preview/palette/mask/export read and write the requested `frame_id`'s state (per-frame state, undo/redo stacks, manual grid, mode) / `+ 프레임 추가` and filmstrip drop always append, `파일 열기` starts a new project / cooperative cancel (`threading.Event`, `POST /jobs/{id}/cancel`, checked across A0–A4 and inside the A1 search loops, re-checked inside the commit lock) / Snap high-res (`max(w,h)>1024`) A1 time budget 6 s — the ≤1024 px path stays bit-identical / Pixelize size slider max `min(256, max(w,h))`, applying a manual grid in Pixelize switches to Snap.
- **v0.4.0 — six real-use bug fixes** — filmstrip frame switch swaps canvas/candidates/source (sequence guard) / top-level % step loading overlay with cancel / Pixelize-direct upload (`mode=pixelize`, skips Snap A1) with >1024 hint / Pixelize `target_size > source` clamp (no transparent cross-lines) / manual W×H↔pitch switch pre-fills current values, decimal input / Ctrl+V shows the overlay at once and adds to multi-frame sheets, Ctrl+C copies the result PNG.
- **v0.3.5 — hole audit · hardening** — input bounds (CLI `--pitch/--grid` zero/negative/NaN/inf/>1024, studio manual grid type/range) / `batch` never re-discovers its own output, symlink-safe, Windows reserved names, case-collision `~2` suffix / server: concurrent lock job `409`, cancel re-checked inside the commit lock, frame-id validation, strict `scale`, 64 MB ZIP cap / studio UI: editing locked during a lock job, filmstrip recovers after deleting the active frame, banner refresh / staging·fd·RSS stress re-checked.
- **Done:** M0 baseline · M1 Stage A (Gate A1 100%, Gate A2 87.5%) · M2 local server security + perf budget · M3 Stage B + exporter · Desktop Studio (A-17) · v0.1.5 studio stabilization · v0.2.0 standalone `.exe` / `.app` packaging + automated release pipeline (A-19) · v0.2.5 A1/A0 vectorization, conditional noise denoise, studio stress test · v0.3.0 manual grid override, folder batch CLI, multi-frame sheet studio + atomic palette lock, Gate A3 observation harness · v0.3.5 hole-audit hardening · v0.4.0 six real-use bug fixes.
- **Not adopted (v0.3.0 Stretch):** second-derivative boundary signal — improved `bilinear` (0.5→0.75 at w2=0.2) but regressed `bicubic` (0.375→0.25), so it was rejected per the "no category regression" rule (calibration split only).
- **Planned:** ComfyUI custom node.

*Want updates? Star or sponsor the project.*
