# GridLock

[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md) | [简体中文](README.zh-CN.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Latest Release](https://img.shields.io/github/v/release/rt030627-rgb/gridlock-?label=release)](https://github.com/rt030627-rgb/gridlock-/releases/latest)
[![Try in Browser](https://img.shields.io/badge/Try%20in%20Browser-Web%20Demo-2ea44f.svg)](https://rt030627-rgb.github.io/gridlock-/)
[![CI](https://github.com/rt030627-rgb/gridlock-/actions/workflows/ci.yml/badge.svg)](https://github.com/rt030627-rgb/gridlock-/actions/workflows/ci.yml)
[![Zero Copyleft](https://img.shields.io/badge/dependencies-0%20copyleft-brightgreen.svg)](#benchmarks)
[![4 Languages](https://img.shields.io/badge/i18n-EN%20%7C%20KO%20%7C%20JA%20%7C%20ZH-blue.svg)](#key-features)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](https://www.python.org/)

> **Turn AI-generated images into real, editable pixel art before you open Aseprite or Pixelorama — 1× Indexed PNG, `.gpl` palette, and sprite sheets, 100% local & 0-token.**

![GridLock Studio — Snap candidates on the red dragon](docs/assets/0.7.6/01-snap-candidates.png)

**GridLock Studio 0.7.6 — Snap candidates on the red dragon.** The `449×253` pitch-3.00 candidate is marked *Best*; the result is a 16-colour 1× sprite (72% transparent, 4,199 ms).

### ▶ [Try in Browser — Zero-Install Web Demo](https://rt030627-rgb.github.io/gridlock-/)

**→ https://rt030627-rgb.github.io/gridlock-** · 100% client-side via Pyodide (images never leave your browser) · first load ~25–40 MB · large or dense sprites run faster in the native desktop app.

### ⬇ [Download — GitHub Releases](https://github.com/rt030627-rgb/gridlock-/releases)

**Windows x64 is the verified platform.** The latest release **v0.7.6** ships the Windows x64 zip and the macOS arm64 zip (CI-built, not manually verified).

### Parts Split, Aseprite layers and 3D preview (0.7.6)

![Parts Split — proposed boundary highlighted](docs/assets/0.7.6/03-parts-proposal.png)

**Parts Split (Beta).** *Propose parts* splits the 1× sprite into parts (here Part 1, 29,276 px · Part 2, 2,202 px) — fix the boundary with the brush or *Split with line*, then export.

![Aseprite — the exported .aseprite with 6 layers](docs/assets/0.7.6/12-aseprite-layers.png)

**Aseprite 1.3.18.7, opening the exported `.aseprite`** — one layer per part (Part 1–6); in this shot Part 4 is hidden.

![Aseprite layers toggling](docs/assets/0.7.6/13-aseprite-layers.gif)

**Toggling the part layers in Aseprite.**

![3D preview — cube rotation](docs/assets/0.7.6/11-3d-cube-rotation.gif)

**3D preview.** The 1× sprite on a cube (512, yaw 93°, pitch −9°) — export a rotation GIF, an OBJ ZIP or a PNG preview; *3D large* opens the bigger view.

![3D preview — large view](docs/assets/0.7.6/06-3d-large.png)

![GridLock desktop app — 0.7.6](docs/assets/0.7.6/09-desktop-app.png)

**The GridLock desktop app (Windows x64) — 0.7.6 UI.**

![GridLock web demo — 0.7.6 UI](docs/assets/0.7.6/10-web-demo.png)

**The web demo (GitHub Pages) with the same 0.7.6 UI.**

<details>
<summary>More screenshots</summary>

![Pixelorama — 1× Indexed PNG opened](docs/assets/02_pixelorama_full.png)

**Pixelorama, opened straight from the export.** The `1×` Indexed PNG (`672×378`) on a transparent checkerboard — every pixel intact, ready to draw on.

![Pixelorama — 4358% zoom, 1 px grid](docs/assets/03_pixelorama_zoom.png)

**Zoomed to 4358%.** A crisp 1 px grid: the head, eye, neck scales and wing claws stay sharp; the pencil edits one cell at a time.

![GridLock result — heaven scene, 448×252 indexed pixel art](docs/assets/06_heaven_448x252.png)

**A 448×252 1× Indexed PNG result** — a flat-background illustration from the same ComfyUI workflow (`bg_remove=off`), palette reduced to a clean pixel-art sprite.

![Parts Split — line split](docs/assets/0.7.6/02-parts-line-split.png)

![Parts Split — zoom](docs/assets/0.7.6/04-parts-zoom.png)

![3D preview panel](docs/assets/0.7.6/05-3d-preview.png)

</details>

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

**Latest release (v0.7.6) ships both zips:** `GridLock-v0.7.6-windows-x64.zip` (verified) and `GridLock-v0.7.6-macos-arm64.zip` (best-effort CI build, not manually verified). The macOS arm64 build is a best-effort CI job; when the `macos-15` runner is not assigned, a release ships without a macOS zip.

Unzip, then run `GridLock.exe` (Windows) or `GridLock.app` (macOS).

**Windows — unblock before extracting.** A downloaded zip inherits the
Mark-of-the-Web: tick **Unblock** in the ZIP's Properties (or run
`Unblock-File` on the archive) before extracting. If the first run still shows
"Windows protected your PC" → *More info* → *Run anyway*. If Python.Runtime.dll
is blocked after unzip, run
`Get-ChildItem -Path "<extracted folder>" -Recurse | Unblock-File` in PowerShell.
(Unofficial upstream builds are unsigned.)

**macOS — first launch.** The app is ad-hoc signed, not notarized (Gatekeeper).
- **macOS 15 (Sequoia) and later:** double-click once; macOS blocks it → *System Settings › Privacy & Security* → **Open Anyway** → confirm with your password.
- **macOS 14 and earlier:** right-click the app → **Open** → **Open**.
- Advanced: `xattr -dr com.apple.quarantine /Applications/GridLock.app`.

**Updating.** Quit GridLock, replace the app folder with the new unzipped
bundle (your projects stay in `~/.gridlock`). Running from source: `git pull` in the
checkout and reinstall (`pip install -e ".[web,app]"`) when dependencies change.
**Uninstalling.** Delete the app folder and `~/.gridlock` (projects, settings,
logs).

**Other platforms.** Intel Macs and Linux: run from source with
`pip install -e ".[web,app]"` and `gridlock app`.

### Browser demo (no install, no server)

The same Studio runs **entirely in your browser** at
<https://rt030627-rgb.github.io/gridlock-/> — GitHub Pages + Pyodide (Python, NumPy and
Pillow as WebAssembly). Images never leave your browser; there is no server and nothing is
uploaded. The first visit downloads the ~25–40 MB runtime (10–20 s), then it loads from
browser cache. Browser WASM is slower than native: fine-pitch results (≤ 2.5 px) may take
a while or hit Web time limits, and `gridlock batch` is desktop-only — use the standalone
app for full speed.

### ComfyUI custom node (manual install)

GridLock ships two ComfyUI nodes — **GridLock Normalize** and **GridLock Save Assets** — as a
custom node folder inside this repository. It is **not in the ComfyUI Registry yet**, so
ComfyUI Manager cannot search or install it; install by cloning into `custom_nodes`:

```bash
cd ComfyUI/custom_nodes
git clone https://github.com/rt030627-rgb/gridlock-.git gridlock-
```

Restart ComfyUI and look for the **GridLock** category (`GridLock Normalize`,
`GridLock Save Assets`). Requirements: numpy and Pillow, already present in a ComfyUI
environment. Keep the folder name `gridlock-` (as above), not `gridlock`.

- **Example workflow:** [`examples/comfyui_gridlock_workflow.json`](examples/comfyui_gridlock_workflow.json) —
  LoadImage → GridLock Normalize → GridLock Save Assets (+ PreviewImage).
  Its LoadImage points at the ComfyUI sample `example.png`, which may not exist in your
  install — pick your own image in the **LoadImage** node (choose file / upload).
- **The example ships with default widget values** (`mode=auto`, `pixelize_size=64`,
  `bg_model=corner`, cleanup toggles off) — queueing it as-is does **not** reproduce the
  clean dragon result. For an RGBA cutout like the dragon below, set
  **`mode=snap`, `manual_pitch=3.0`, `bg_model=gradient`**, and turn on
  **`remove_corner_watermark`, `remove_enclosed_holes`, `remove_shadows`** plus
  **`remove_specks_max_px=24`** (`alpha_cutoff` stays `200`). A flat background without
  alpha can use `bg_remove=off` and a matching `bg_model`.
- **Connect the mask:** wire `LoadImage`'s **MASK** output to `GridLock Normalize`'s **mask**
  input. ComfyUI delivers an RGBA image's alpha as a MASK, not inside the IMAGE tensor; without
  this link the alpha is lost and semi-transparent shadows cannot be cut.
- **`alpha_cutoff`** (default `200`, `0` = off): pixels with `alpha < 200` become transparent
  before Stage A, removing semi-transparent ground shadows baked into RGBA cutouts. The output
  is a 1× indexed PNG (`mode=P`, `tRNS` index 0 — 1-bit transparency).
- Optional cleanup toggles default off: `remove_corner_watermark`, `remove_enclosed_holes`,
  `remove_shadows`, `remove_specks_max_px` (`0` = off).
- If the folder is removed and ComfyUI restarted, a workflow shows "missing node pack / unknown
  pack" with no install button — clone it into `custom_nodes` again to restore.
- **Updating the node:** `cd ComfyUI/custom_nodes/gridlock- && git pull`, then restart ComfyUI.
- Headless check without ComfyUI: `python scripts/smoke_comfyui_node.py image.png --out out_dir`.

![ComfyUI workflow — GridLock Normalize on the dragon, MASK wired, alpha_cutoff 200](docs/assets/04_comfyui_workflow.png)

**ComfyUI — the example workflow on the dragon.** `LoadImage.MASK → GridLock Normalize.mask` wired, `mode=snap`, `manual_pitch=3.0`, `bg_model=gradient`, cleanup toggles on, `alpha_cutoff=200` → `448×252` indexed output.

![ComfyUI workflow — heaven scene with a flat background](docs/assets/05_comfyui_workflow_heaven.png)

**The same workflow on a flat-background scene** (`bg_remove=off`).

### MCP server — use GridLock as tools from an AI agent

GridLock can run as a **Model Context Protocol (MCP)** server so an agent (Claude Desktop,
Cursor, Codex, or any MCP client) calls GridLock directly as tools. The MCP SDK is an
optional extra — the core install stays numpy + Pillow:

```bash
pip install -e ".[mcp]"
gridlock mcp          # stdio server (JSON-RPC on stdin/stdout)
```

(Installed from a source checkout — GridLock is not published on PyPI; the extra only exists in this repository's `pyproject.toml`.)

Add it to the MCP client config, e.g. Claude Desktop `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "gridlock": {
      "command": "gridlock",
      "args": ["mcp"]
    }
  }
}
```

If `gridlock` is not on PATH, use `"command": "python", "args": ["-m", "gridlock.cli", "mcp"]`
(or the venv's Python). The server exposes **four tools**:

- **`convert`** — one image. `mode="snap"` recovers the grid (optional `pitch="4"` or
  `grid="32x24"` skips detection); `mode="pixelize"` resamples to `size` pixels on the long edge.
- **`batch`** — a folder. `recursive`, `overwrite`, `palette_lock` / `palette_file`,
  `pitch_lock` / `pitch`, `scale`, `strict`, `report`. A bad file does not stop the run.
- **`sheet`** — sprite-sheet ZIP (atlas). `inputs` (files/folders), `scale`,
  `atlas_palette_mode` (`shared` / `per_frame` / `shared_order`), `lock_grid`, `recursive`, `pid`.
- **`parts`** — part proposal + export. `format="zip"` (per-part 1× PNG + `palette.gpl` +
  `parts.json`) or `"aseprite"` (multi-layer); `pitch` / `grid`, `max_parts`, `min_part_px`,
  `target_parts`.

Every tool returns the same JSON object as the CLI `--json` output (see "CLI exit codes"):
`ok`, `command`, `exit_code`, `input`, `outputs`, `pitch`, `palette_count`, `warnings`,
`mixel_warning`, plus `error: {code, message}` on failure — the same reason codes and exit
codes. An ambiguous grid or a partial batch failure comes back as `ok: false, exit_code: 3`
(batch adds `outcome: "partial_failure"`), not as a transport error. Without the extra,
`gridlock mcp` exits 2 with `E_MCP_MISSING` and names the install command.

### Verifying downloads

Each release attaches `SHA256SUMS.txt`. Check the archive with
`sha256sum -c SHA256SUMS.txt` (Linux/macOS) or
`Get-FileHash .\GridLock-*.zip -Algorithm SHA256` (PowerShell), and compare
with the release notes.

## Key Features

### Stage A — deterministic pixel normalization (0 tokens)

- **A0 background key → A1 grid recovery → A2 cell sampling → A3 palette → A4 topology → A5 sel-out**, with byte-identical reproducibility.
- **A2 minority features · A3 weighted merge** — a high-contrast minority inside a cell (1×1 eyes, highlights) is kept as the cell representative, and palette merging uses each cluster's accumulated weight so small but real colours survive.
- **Snap — automatic grid recovery** — FFT sub-bin parabolic interpolation finds fractional pitches (e.g. 1024/48 = 21.333); integer-boundary DP with an MDL cell penalty picks the grid; high-contrast orphans (1×1 eyes, cheeks, highlights) are protected by an OKLab ΔE guard; solid-colour and checkerboard keys plus a 1px JPEG ringing-ring stripper leave a transparent index 0.
- **Pixelize — direct high-resolution path** — skips the heavy Snap search entirely for large illustrations. The long edge is `min(target_size, long edge)` and the short edge keeps the source aspect ratio (16:9 → 64×36, never squashed to a square), with pitch ≥ 1.0 guaranteed. A Snap search that exceeds its 6-second budget on images larger than 1024 px stops with a dedicated message and a one-click **Pixelize** retry.
- **Manual grid override** — `gridlock snap --pitch K|KX,KY` or `--grid WxH` (and the studio's manual W×H / pitch form) skips the candidate search and runs only the phase scan; an `ambiguous` banner appears when the grid is uncertain. Studio `Auto` returns to the automatic grid and syncs the inputs.
- **Fixed palette matching** — `gridlock snap --palette-file P` (also `pixelize`, `sheet` and the MCP `convert`/`sheet` tools) locks the result to the colours of a `.gpl` / Lospec `.hex` / `.pal` palette file: every opaque pixel is one of those colours, the output palette is exactly the file's, and `--json` reports `palette_source: "file"` and `palette`. A missing or empty palette file exits 2 (`E_PALETTE_FILE`).
- **One pitch for the whole set** — `gridlock sheet --pitch K[KX,KY]` (explicit) or `--pitch-lock` (the first frame's pitch) samples every frame on that pitch while still scanning each frame's phase; `sheet.json` records `pitch_locked`, `pitch` and `pitch_source`. `--lock-grid` (pitch + phase) cannot be combined with these (exit 2 `E_BAD_SHEET_OPTION`).
- **Feet baseline alignment** — `gridlock sheet --align-baseline` shifts every frame so its lowest opaque row (feet) stands on one ground line; the canvas is padded to a common height, and `sheet.json` records `baseline_aligned`, `baseline` and per-frame `baseline_shifts` (also in `--json`).
- **Tile seam check** — `gridlock seam tile.png ...` (files or folders) wraps each tile and compares its left/right and top/bottom edges: per edge pair it reports `compared`, `mismatch`, `mismatch_ratio`, `max_delta_e` and up to 64 `positions`, plus `seamless`. Exit 0 when every tile wraps cleanly, exit 4 (`EXIT_GATE`) when a seam is found; `--tol` allows a small OKLab colour distance, `--report` writes the JSON.
- **Engine metadata export** — `gridlock sheet --engine godot` adds a Godot 4 `SpriteFrames` resource `sheet_frames.tres` (one `AtlasTexture` per frame, region scaled with the sheet) next to `sheet.png` / `sheet.json` / `palette.gpl`; `--engine-animation NAME` (default `default`), `--engine-fps 5`, `--engine-no-loop`. `sheet.json` meta gains `engine`.
- **Dense-grid time cap** — a Snap grid with at least 65,536 cells (dense noise / periodic textures have no natural stopping point) gets a 30 s Stage A budget; when it runs out the run stops at the next stage boundary or k-means iteration and records why: CLI `--json` adds `budget: {reason, phase, budget_s, elapsed_s, grid}` to the `E_SNAP_BUDGET` error (exit 7), Studio returns `E_DENSE_GRID_BUDGET` with the same `budget` object. Normal grids are untouched; this is a cap + record, not a claimed speedup.
- **3D face-mapping preview** (`gridlock view3d`, Studio → *3D preview*) — puts the 1× sprite on a solid (shape `cube` / `box` / `plane` / `octa`, nearest sampling, UVs = the whole sprite on each face) and renders it rotating; export `.obj` + `.mtl` + 1× `texture.png` (ZIP) or a rotation GIF (default 24 frames, 12 fps → 2 s loop, 256×256). Studio endpoints: `GET /api/projects/{pid}/frames/{fid}/view3d?shape=&yaw=&pitch=&size=`, `POST …/view3d/export?format=png|gif|obj`.
- **Quality lint** (deterministic pass/fail, no score) — every Stage A run records `quality_lint` in the report and `--json` (`checks`, `failed`, `pass`, `advisory`, `validation`): isolated specks, 1×1 checkerboard, lost detail, topology churn, border touch, palette overflow. It is **advisory only** until a human-evaluation set validates it (`scripts/lint_validate.py`, gate: n ≥ 20, balanced accuracy ≥ 0.75, false-pass ≤ 0.20, recorded in `reports/lint_validation.json`) — do not use it for an automatic judgement before then.
- **Protection mask** — paint protected cells in the studio so the topology cleanup leaves them untouched.
- **Game-ready exports** — Indexed PNG (`IHDR` colour type 3 + `tRNS`, mode `P`, index 0 transparent), GIMP/Aseprite `.gpl`, Aseprite JSON, or a `.zip` bundle of all three. Studio export offers 1× / 4× / 8× nearest upscaling (the default 1× is the exact Indexed PNG).

### Background & editing tools

- **A0 HITL hints (4 kinds)** — corner watermark, double background, floor reflection and enclosed background holes (flat background pockets trapped inside the outline, 0.2–15% of the foreground) are detected and offered as suggestions. Nothing is auto-removed: apply, ignore (remembered per frame) or undo.
- **Remove background toggle** — `bg_remove: auto | off`, stored per frame and part of the cache key; `off` keeps the image fully opaque.
- **Background eraser (magic wand)** — one click erases the 4-connected region around the clicked pixel (OKLab ΔE ≤ 0.08) into the same undo stack; a single Undo restores it.
- **Click a result dot → highlight its palette swatch** — with Mask and Background eraser off, a pure click (≤ 4 px) on the After side samples that 1× pixel instantly and highlights the matching swatch (`#0` for transparent), with `Selected: #7 · #8A2B1F` under the palette.

### Stage B — multi-frame sheets

- **Multi-frame filmstrip** — drop 2+ images for a filmstrip, append frames with `+ Add frame`, switch, delete and reorder. Each frame keeps its own grid, palette, undo/redo, manual override, mode and protection mask.
- **Palette lock (all frames)** — apply the current palette to every frame as one atomic all-or-nothing job with progress and cancel.
- **Aseprite-compatible `Sheet ZIP`** — `sheet.png` + `sheet.json` (frame coordinates scale with the export 1×/4×/8×) + `palette.gpl`.
- **Atlas palette mode** — `shared` (default) locks all frames to one palette; `per_frame` keeps each frame's own colours (indexed ≤ 255 colours else RGBA), writes `palettes/NNN_*.gpl`, and is available in the Studio, the API/web bridge and `gridlock sheet --atlas-palette-mode per_frame`.

![Sheet ZIP with per_frame atlas palette mode — heaven, food, weapons, dragon](docs/assets/07_sheet_per_frame.png)

**Sheet ZIP with `per_frame` palettes** — four frames (heaven, food, weapons, dragon) each keep their own colours in one sheet.

### Parts Split (Beta) — one sprite → named layers

- **Parts Split panel** (right panel → `Parts Split (Beta)`, collapsed by default) — propose parts from the 1× sprite, fix boundaries, then export; the original sprite is never modified.
- **Propose parts** — scale-adaptive watershed proposal (target parts / max parts / min px), `Reset` re-proposes, `Undo`/`Redo` keep 40 steps.
- **Split with line · boundary brush · new part** — draw a line across a part to divide it (the drawn stroke's own cells are the cut; an open end runs out along the shortest path inside the part), paint boundary pixels to move them to another part, or create a new part.
- **Merge / delete / hide / rename** — check parts to **merge selected** or **delete selected** (the deleted part's pixels join the neighbour sharing the longest border; the last remaining part cannot be deleted; Undo restores it), hide one part with its eye button, click a name to rename. Part numbers are never reused after a delete — only a fresh proposal / reset starts again at 1.
- **Exports** — `.aseprite` (one layer per part, UTF-8 layer names) and **Parts ZIP** (per-part 1× Indexed PNGs + `palette.gpl` + `parts.json`). Every edit keeps the partition invariant.

### Convenience

- **Studio in 4 languages (EN / KO / JA / ZH)** — header language selector, applied instantly without reload and saved; auto-detected from `navigator.language` on first visit.
- **Clipboard round-trip** — `Ctrl+C` copies the result PNG (Indexed, at the selected scale); `Ctrl+V` pastes an image straight into the studio (adds a frame in a multi-frame sheet).
- **`gridlock batch` CLI** — folder batch: streams one image at a time, preserves relative sub-paths with `--recursive`, skips existing outputs unless `--overwrite`, supports `--palette-lock` / `--palette-file`, `--pitch-lock` / `--pitch K[KX,KY]` (one pitch for the whole folder: first good frame or an explicit value) and `--scale 1|4|8`, keeps going after a per-file failure and records its reason (`error_code`, `error_message`), and writes a JSON report. `--json` adds `outcome` (`ok` / `ambiguous` / `partial_failure` / `failed`), `summary` and a per-file `files` list.
- **Local-only desktop studio** — a 3-pane vanilla-JS studio served on `127.0.0.1` with a one-time `#token` fragment exchanged for a session cookie, `If-Match` revisions and an Origin allow-list.
- **No copyleft dependencies** — only Pillow and numpy in the core closure (MIT/BSD/Apache only); `check_licenses.py` audits the full closure.

## Importing into game tools

- **Aseprite** — `File → Open` the `1×` Indexed PNG, then `Palette → Load Palette` the `.gpl`. For a sheet, use the `Sheet ZIP` (`sheet.png` + `sheet.json` + `palette.gpl`) and import it as an Aseprite sheet.

![Aseprite with the dragon 1× Indexed PNG and its palette](docs/assets/08_aseprite_dragon.png)

**Aseprite, opened straight from the dragon export** — the palette on the left matches the sprite's colours.
- **Pixelorama (free, open source)** — Drag the `1×` PNG and the `.gpl` straight into the window. For a sheet, pick `Spritesheet (new project)` and choose `sheet.png`.
- **Godot / Unity** — Import the `1×` Indexed PNG with a Nearest filter (filter = Point, mipmaps off); read `sheet.json` for the frame rectangles and build the animation from the sheet.

## Troubleshooting

<details>
<summary>Windows — the app is blocked at first launch</summary>

A downloaded zip inherits the Mark-of-the-Web. Tick **Unblock** in the ZIP's Properties (or run `Unblock-File .\GridLock-v*.zip`) before extracting. If the app still shows "Windows protected your PC" → **More info** → **Run anyway**. If `Python.Runtime.dll` is still blocked after unzip, run `Get-ChildItem -Path "<extracted folder>" -Recurse | Unblock-File` in PowerShell.
</details>

<details>
<summary>macOS — Gatekeeper says the app cannot be opened</summary>

The build is ad-hoc signed only (no notarization). On macOS 15 (Sequoia)+: try to open once → *System Settings › Privacy & Security* → **Open Anyway** → confirm. On macOS 14 and earlier: right-click the app → **Open** → **Open**. Or `xattr -dr com.apple.quarantine /Applications/GridLock.app`.
</details>

<details>
<summary>A large image opened in Pixelize — how do I force Snap?</summary>

Images with a long edge above 1024 px open in the fast Pixelize path. Click **Retry with Snap** in the banner to run the full grid search (6 s budget), or enter a manual `W×H` / pitch.
</details>

<details>
<summary>An export came out with the wrong name or the Korean filename broke</summary>

Since v0.5.7 export headers use RFC 5987 (`filename` ASCII fallback + UTF-8 `filename*`) and ZIP members carry the UTF-8 flag, so Korean/CJK filenames round-trip on Windows. Please open an issue if a name still breaks.
</details>

## Benchmarks

| Metric | Result |
| :--- | :--- |
| Gate A1 (clean nearest) | **100%** |
| Gate A2 (`grid_exact`, 16 corruption categories mean) | **88.3%** (0.8828) · aligned **81.1%** (0.8109) |
| 16 MP peak memory | **137.5 MB** (< 150 MB; VmHWM delta 78 MB) |
| 16 MP elapsed | **12.9 s** |
| phase_preview p95 | **29.43 ms** (budget 50 ms) |
| Stage A 1024 px | **942.2 ms** (budget 2000 ms) |
| Golden digests | **168 cases (0 diff)** |
| Tests | **753 passed, 4 skipped** locally (with Playwright and the optional MCP extra; tests skip when either is absent) — `python3 -m pytest tests -q` |
| Dependency licence audit | **0 copyleft** |
| Packaged app smoke test | `--smoke-test` (static → exchange → Stage A → PNG export) |

Remaining weak spots (documented, not tuned on the evaluation set): bicubic 25.0%, scale_odd 37.5%, bilinear 62.5%. The two noise categories (gaussian_noise 87.5%, salt_pepper 100%) improved with v0.2.5's conditional A0 3×3 median.

**Known limits (v0.7.6):**

- The macOS arm64 bundle is built by CI only (GitHub's `macos-15` runner, `continue-on-error`) and is not manually verified; Windows x64 is the verified platform. **v0.7.6 includes the macOS arm64 zip** (CI-built, not manually verified).
- The ComfyUI custom node is a manual `git clone` install — it is submitted to the ComfyUI Registry but is **not Active yet** (still pending), so ComfyUI Manager cannot install it yet.
- The MCP server needs the optional extra (`pip install -e ".[mcp]"`) — GridLock is not published on PyPI (the PyPI `gridlock` is a different package).
- The example workflow ships with default widget values (a trap: they point at ComfyUI's sample image and the defaults are not tuned for a cutout); for an RGBA cutout set `mode=snap`, `manual_pitch=3.0`, `bg_model=gradient`, cleanup toggles on, `alpha_cutoff=200`, and wire `LoadImage.MASK → GridLockNormalize.mask`.

## CLI exit codes

Every subcommand (`snap` / `pixelize` / `bench` / `batch` / `sheet` / `seam` / `serve` / `app`) accepts
`--json`: one JSON object on stdout with `ok`, `command`, `exit_code`, `input`, `outputs`,
`pitch`, `palette_count`, `warnings` and `mixel_warning` (plus `error` on failure). The exit
code says *why* a run failed:

| Code | Meaning |
| :--- | :--- |
| `0` | success |
| `1` | `serve` / `app` only: the app window or local server failed to start (`mcp`: the server failed to start) |
| `2` | bad arguments/options (`E_BAD_GRID_OVERRIDE`, `E_INPUT_FORMAT`, `E_INPUT_NOT_DIR`, `E_BAD_SCALE`, …) |
| `3` | grid is ambiguous (`snap`) / batch had failed or ambiguous frames (batch `--json` separates the cases with `outcome`: `ok`, `ambiguous`, `partial_failure`, `failed`) |
| `4` | a gate check failed — `seam` found a tile seam (`EXIT_GATE`) |
| `5` | unexpected internal error (`E_INTERNAL`) |
| `6` | input file or folder not found (`E_INPUT_NOT_FOUND`) |
| `7` | conversion failed (`E_SNAP_BUDGET`, Stage A error) |
| `8` | an output file could not be written (`E_OUTPUT_WRITE`) |

## How It Works

| Module | Role |
| :--- | :--- |
| `gridlock/preprocess.py` | A0: header limits, alpha / checker / solid background decision, blend-ring strip |
| `gridlock/grid_recover.py` | A1: profiles, shrinkage normalisation, FFT + autocorrelation + run-length candidates, integer-boundary DP with MDL λ_cell, pair evaluation |
| `gridlock/sampler.py` | A2: area-weighted sampling, alpha hysteresis, leader clustering, weighted median |
| `gridlock/palette.py` | A3: K-Means++, complete-linkage merge, OKLCH ramp, preset parsers, Bayer dither |
| `gridlock/topology.py` | A4 clean (orphan / double-pixel / stray), A5 sel-out |
| `gridlock/pipeline.py` | Stage A orchestration, Pixelize aspect-kept sizing, diagnostic report (`GLSD1` digest) |
| `gridlock/stage_b.py` | Mode A-Sheet, 8 gates, height correction, packer, Aseprite JSON |
| `gridlock/server/` | FastAPI local studio: upload, live preview, exports, security (allow-list · `#token` exchange · If-Match · Origin), native save bridge (`bridge.py`), packaged smoke test (`smoke.py`) |
| `gridlock/server/static/` | Studio shell (`index.html`, `styles.css`), `js/app.js`, `js/i18n.js` (EN/KO/JA/ZH dictionaries) |
| `packaging/` | Desktop app entry point, PyInstaller spec, icon generator, release constraints |
| `gridlock/cli.py` | `snap` / `pixelize` / `bench` / `batch` / `sheet` / `seam` / `serve` / `app` / `mcp`, `--json`, exit codes 0/1/2/3/4/5/6/7/8 |
| `gridlock/mcp_server.py` | MCP server (optional extra `.[mcp]`): 4 tools `convert` / `batch` / `sheet` / `parts`, same JSON contract as `--json` |
| `gridlock/mcp_tools.py` | MCP tool bodies without the SDK: run the CLI `--json` path, plus `parts` propose/export (zip · aseprite) |
| `gridlock/parts_export.py` | Shared Parts ZIP / `.aseprite` builders (Studio and MCP produce identical bytes) |
| `gridlock/batch.py` | Folder batch: relpath-preserving, skip/overwrite, palette lock, pitch lock (`--pitch-lock` / `--pitch`), per-file error isolation with reason codes |
| `gridlock/server/sheet.py` | Multi-frame sheet: frame index, atomic palette-lock job, scaled sheet ZIP export |
| `scripts/eval_real.py` | Gate A3 observation harness (`split=real`, observation only) |
| `gridlock/filename_safety.py` | Filename sanitising: Windows reserved devices, trailing dots/spaces, path parts |
| `gridlock/server/progress.py` | Per-step Stage A progress for the % loading overlay (in-memory) |
| `gridlock/server/frames.py` | Per-frame state (grid, palette, mask, params, A0 cache) |
| `gridlock/server/compute.py` | Cooperative-cancel job registry (progress, cancel, commit lock) |
| `gridlock/server/cache.py` | Per-frame stage cache keys (`source_hash` + `mask_version`) |
| `gridlock/cancel.py` | Cancel signal · 1024px high-res Snap time budget |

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

- **v0.7.6 — patch: parts `.aseprite` export · error cause · web demo shell** — the desktop save bridge now allows `.aseprite` (it was missing from the extension whitelist, so *Export .aseprite* failed with `E_EXT`), the parts export toast shows the real cause and the bridge logs the failure to `~/.gridlock/logs/app.log`, and the GitHub Pages shell (`gridlock/web/index.html`) is synced with the 0.7.5 Studio UI (one-line hints, per-face textures, enlarged 3D preview). Tests 751 → 753. Package version `0.7.6`.
- **v0.7.5 — set-level consistency · 3D preview · quality lint · dense-grid budget & lazy candidates · UI wording and i18n cleanup** — fixed-palette matching (`--palette-file`), one pitch for the whole set (`sheet --pitch` / `--pitch-lock`), feet baseline alignment (`--align-baseline`), tile seam check (`gridlock seam`), Godot `.tres` engine metadata (`sheet --engine godot`), 3D preview (`gridlock view3d`, Studio 3D preview + per-face textures, OBJ/GIF export), deterministic `quality_lint` (advisory only — validation pending), dense-grid 20 s cap with recorded reason, lazy candidates (click to compute, cache, failed retry), 4-language UI wording and i18n cleanup (one-line hints with tooltip detail, localized file picker). Tests 632 → 751. Package version `0.7.5`.
- **v0.7.0 — CLI automation (JSON + exit codes) · folder batch · MCP server** — every CLI command accepts `--json` (one object: `ok`, `command`, `exit_code`, `input`, `outputs`, `pitch`, `palette_count`, `warnings`, `mixel_warning`, `error{code,message}`) and exits with a reason-specific code (0 ok, 2 bad input, 3 ambiguous grid / partial batch, 6 not found, 7 conversion failed, 8 output write failed); `gridlock batch` converts a folder (optional `--recursive`), keeps going when one file fails and records each failure's `error_code` / `error_message`, and adds `--pitch-lock` / `--pitch` to lock one pitch across the folder (next to `--palette-lock`), with `outcome` (`ok` / `ambiguous` / `partial_failure` / `failed`), `summary` and `files` in `--json`; the optional **MCP server** (`gridlock mcp`, extra `.[mcp]`) exposes four tools — `convert`, `batch`, `sheet`, `parts` — returning the same JSON contract; legacy code cleanup, `mixel_warning_failed` recorded instead of silently swallowed, tautology tests fixed. Tests 584 → 632. Package version `0.7.0`.
- **v0.6.5 — Parts Split (Beta) · mixel diagnostic · sheet `lock_grid` · `shared_order` palette mode · accordion panel** — propose parts from the 1× sprite, split with a drawn line (its own cells are the cut, ends take the shortest path), boundary brush, merge / delete (pixels join the longest-border neighbour, undoable) / hide / rename, .aseprite + Parts ZIP export; part numbers are never reused after a delete. `mixel_warning` flags mixed-colour cells (diagnostic only, golden 0 diff; off in Pixelize), `--lock-grid` samples every sheet frame on frame 0's grid, `shared_order` locks frame 0's palette slots and appends new colours, the right panel is an accordion. Tests 437 → 584. Package version `0.6.5`.
- **v0.5.9 — English MotW dialog · browser demo (GitHub Pages + Pyodide)** — the Windows `Python.Runtime.dll` Mark-of-the-Web startup dialog is now locale-aware (English by default with the Unblock steps, Korean only when the OS UI locale is `ko`). A zero-server web demo runs the same Studio in the browser via Pyodide (pinned 314.0.8, Python 3.14 + NumPy + Pillow WASM): in-memory `WebBridge` with the same API (upload, Snap/Pixelize, A0 HITL, wand, mask, palette, frames + Sheet ZIP, palette lock, PNG/.gpl/ZIP exports, 4 languages), an honest first-load overlay (~25–40 MB, local-only), a Web-mode banner + slow-pitch toast linking to the desktop Releases, plain `postMessage` to one Web Worker (no SharedArrayBuffer/COOP-COEP), `scripts/build_web.py` and a GitHub Pages workflow. Core: `topology.py` run lengths cast to `np.intp` for wasm32 numpy (golden 168 cases 0 diff). Tests 301 → 319.
- **v0.5.8 — click a result dot → highlight its palette swatch** — with Mask and Background eraser off, a pure click (≤ 4 px move) on a result dot in the After side of Split / After / Grid samples that 1× pixel offscreen (no server round-trip) and highlights the matching palette swatch (`.picked`): index 0 for a transparent cell, otherwise the exact RGB or nearest palette entry, with `Selected: #7 · #8A2B1F` shown under the palette. Drags/pans, the split handle and Before-side clicks are ignored; Esc, a new upload, a frame switch and palette undo/redo clear the pick. i18n: 165 keys × 4 languages.
- **v0.5.7 — CJK filenames · background toggle · background eraser · enclosed-hole hint** — RFC 5987 download headers (ASCII `filename` fallback + UTF-8 `filename*`) on every export, exports named after the source file stem, UTF-8 ZIP flag (0x800), and UTF-8-reconfigured CLI/batch stdout so a Windows cp949 console never crashes on Korean/Japanese/Chinese paths. The `Remove background` toggle (`bg_remove: auto | off`) is stored per frame, part of the cache key, and keeps the image fully opaque when off. The `Background eraser` magic wand (`POST /frames/{fid}/a0-wand`) erases the 4-connected region around the clicked source pixel (ΔE ≤ 0.08) on the same undo stack (one Undo restores it). A fourth A0 HITL hint `enclosed_bg_holes` detects flat background pockets trapped inside the outline (0.2%–15% of foreground) — detection only, with apply / ignore / undo. i18n: 163 keys × 4 languages.
- **v0.5.6 — extreme speed · high-res auto-Pixelize** — Stage A bottlenecks removed with bit-identical output: A0 solid-background flood fill rewritten as span fills over a per-corner-OKLab passable test (1344×756: 11.0 s → 0.22 s), A4 same-colour components via row-runs + vectorised union-find and in-place double-pixel trials (448×252: 19.4 s → 1.9 s), A3 k-means distances by dot product (with an exact re-check inside 1e-9 ties), A2 leader clustering on a flat sorted array, Pixelize mode builds its grid from `pixelize_dims` without running the A1 search. Golden 168 cases 0 diff (semantic digests unchanged), Gate A1 8/8, Gate A2 grid_exact 0.8828 / aligned 0.8109 unchanged. High-resolution Snap uploads (long edge > 1024 px) now open in Pixelize immediately with the current slider size (default 64) and a 4-language banner ("opened in Pixelize for speed") offering **Retry with Snap** (the old 6 s budget path) or Dismiss; ≤ 1024 px uploads are unchanged. Progress percentages now creep toward the next step so the overlay never looks frozen.
- **v0.5.5 — A3 weight fix · A2 minority features · A0 HITL hints** — `complete_linkage_merge` now receives each cluster's own accumulated weight; `build_ramp` keeps only palette slots an observed cell colour maps to (palette 1077 → 941 colours across the golden corpus). A2 implements the declared `minority_ratio` / `minority_delta_e` (spec §5.2): a high-contrast minority inside a cell is kept as the cell representative. A0 gains three detect-only HITL hints (corner watermark, double background, floor reflection): nothing is auto-removed, Studio shows Apply/Ignore with a per-frame Undo that restores the frame; ignored kinds stay hidden per frame. Gate A1 8/8, Gate A2 grid_exact mean 0.8828 (aligned 0.7395 → 0.8109), golden 168 → 54 changed (corrupt only; originals 0 diff; mean aligned accuracy 0.8015 → 0.8559; 3 cases −0.016 max).
- **v0.5.0 — A1 grid detection ablation** — Step 1: `term2` 0/0 guard (uniform foreground gets the neutral 0.5) + coarse sample rows 32 → 64; Step 4: `term4` complexity penalty scaled by `T4_SCALE = 0.9` (recovers 2 calibration cases, no regressions). Steps 2 (coarse top3 → top5) and 3 (fractional candidate gate) were measured on calibration only and rolled back (0 gain; 36% cost / 1 loss). Gate A1 clean_nearest 100%, Gate A2 grid_exact mean 0.8828 (from 0.875), golden 168 → 2 changed (1 wrong → correct, 1 wrong → wrong), all other cases 0 diff.
- **v0.4.5 — Pixelize aspect ratio · unified high-res toast · Studio i18n** — Pixelize keeps the source aspect ratio (long edge = target, short edge scaled; 16:9 → 64×36, square inputs bit-identical) / `E_HIGH_RES_SNAP` shows the same dedicated toast + one-click Pixelize button for the first upload **and** `+ Add frame` (toast always on the top layer) / Studio in EN · KO · JA · ZH with a header language selector (instant, saved, auto-detected), `t(key, params)` placeholders and a 139-key 4-language parity test / 4-language READMEs.
- **v0.4.2 — preview speed · UX fixes** — `E_HIGH_RES_SNAP` own message + one-click Pixelize retry (held `File` released on retry, toast dismissal or any new upload) / added or switched frames carry their 3 candidate cards, `bg` and timings / `Auto` syncs the grid inputs with the auto result / per-frame A0 + A1 stage cache keyed by `source_hash` + `mask_version` / a new preview preempts only the same frame's running preview / A4 topology vectorized (256 px sprite 1460 → ~295 ms, golden 168 cases 0 diff).
- **v0.4.1 — hotfix: frame isolation · cancel** — preview/palette/mask/export read and write the requested `frame_id`'s state (per-frame state, undo/redo stacks, manual grid, mode) / `+ Add frame` and filmstrip drop always append, `Open file` starts a new project / cooperative cancel (`threading.Event`, `POST /jobs/{id}/cancel`, checked across A0–A4 and inside the A1 search loops, re-checked inside the commit lock) / Snap high-res (`max(w,h)>1024`) A1 time budget 6 s — the ≤1024 px path stays bit-identical / Pixelize size slider max `min(256, max(w,h))`, applying a manual grid in Pixelize switches to Snap.
- **v0.4.0 — six real-use bug fixes** — filmstrip frame switch swaps canvas/candidates/source (sequence guard) / top-level % step loading overlay with cancel / Pixelize-direct upload (`mode=pixelize`, skips Snap A1) with >1024 hint / Pixelize `target_size > source` clamp / manual W×H↔pitch switch pre-fills current values, decimal input / Ctrl+V shows the overlay at once and adds to multi-frame sheets, Ctrl+C copies the result PNG.
- **v0.3.5 — hole audit · hardening** — input bounds (CLI `--pitch/--grid`, studio manual grid) / `batch` never re-discovers its own output, symlink-safe, Windows reserved names, case-collision `~2` suffix / server: concurrent lock job `409`, cancel re-checked inside the commit lock, frame-id validation, strict `scale`, 64 MB ZIP cap / studio UI: editing locked during a lock job, filmstrip recovers after deleting the active frame, banner refresh / staging·fd·RSS stress re-checked.
- **Done:** M0 baseline · M1 Stage A (Gate A1 100%, Gate A2 87.5%) · M2 local server security + perf budget · M3 Stage B + exporter · Desktop Studio (A-17) · v0.1.5 studio stabilization · v0.2.0 standalone `.exe` / `.app` packaging + automated release pipeline (A-19) · v0.2.5 A1/A0 vectorization, conditional noise denoise, studio stress test · v0.3.0 manual grid override, folder batch CLI, multi-frame sheet studio + atomic palette lock, Gate A3 observation harness · v0.3.5 hole-audit hardening · v0.4.0 six real-use bug fixes · v0.4.1 frame isolation + cooperative cancel · v0.4.2 preview cache · preemptive cancel · A4 acceleration · v0.4.5 Pixelize aspect ratio · unified high-res toast · Studio i18n · v0.5.0 A1 grid detection ablation · v0.5.5 A3 cluster-weight merge · A2 minority-feature preservation · A0 HITL background hints · v0.5.6 bit-identical speed-up · high-res auto-Pixelize · v0.5.7 CJK filenames · background toggle · background eraser · enclosed-hole hint · v0.5.8 dot-click palette highlight · v0.5.9 MotW locale dialog · browser demo.
- **Not adopted (v0.3.0 Stretch):** second-derivative boundary signal — improved `bilinear` (0.5→0.75 at w2=0.2) but regressed `bicubic` (0.375→0.25), so it was rejected per the "no category regression" rule (calibration split only).
- **v0.6.0 — ComfyUI custom node · Sheet ZIP atlas palette mode · bit-identical speedups** — manual-install ComfyUI nodes (`GridLock Normalize`, `GridLock Save Assets`; `alpha_cutoff=200` default, `LoadImage.MASK → mask` wired in the example workflow), Sheet ZIP `shared` / `per_frame` atlas palette mode + `gridlock sheet` CLI, and bit-identical 1.9×–4.2× desktop / 2.1×–2.6× WASM speedups. Package version `0.6.0`.

Full milestone history (v0.1.0 → v0.7.6): [`CHANGELOG.md`](CHANGELOG.md).

*Want updates? Star or sponsor the project.*
