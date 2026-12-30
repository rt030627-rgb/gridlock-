# Changelog

All notable changes to GridLock, from the user's point of view. The full engineering
details (spec amendments `A-NN`, measurements, gate numbers) live in
[`SPEC_AMENDMENTS.md`](SPEC_AMENDMENTS.md) and `reports/`.

Versioning is `v0.MINOR.PATCH` with no unstable 1.0 yet; the core Stage A path has been
byte-stable since v0.1.0 and every release keeps the golden corpus at 0 diff.

---

## [v0.7.6] — 2026-12-30

**Patch release — parts `.aseprite` export in the desktop app, a readable error toast, and the GitHub Pages shell.**

- **Fixed — parts `.aseprite` export in the desktop app** — the native save bridge
  (`gridlock/server/bridge.py`) rejected `.aseprite` (the extension whitelist had only
  `.png / .gpl / .json / .zip`), so *Export .aseprite* failed with `E_EXT`. `.aseprite` is now
  allowed and the exported file opens in Aseprite with one layer per part.
- **Error toast shows the cause** — the parts export toast no longer says just `error`: it shows
  the bridge's message/code, and the bridge records the failure (filename, code, message) in
  `~/.gridlock/logs/app.log`.
- **Web demo shell synced with Studio** — `gridlock/web/index.html` (the shell `build_web.py`
  copies for the GitHub Pages demo) had missed the 0.7.5 round 14/15 UI; one-line hints,
  per-face texture slots and the enlarged 3D preview modal are now in the web demo too.
- **Tests** 751 → 753 (2 new). Package version `0.7.6`.

## [v0.7.5] — 2026-12-30

**Set-level consistency · 3D preview · quality lint · dense-grid budget & lazy candidates · UI wording and i18n cleanup.**

- **Fixed palette matching** — `--palette-file` on `snap` / `pixelize` / `sheet` / MCP locks every
  opaque pixel to the colours of a `.gpl` / Lospec `.hex` / `.pal` palette file; the output palette
  is exactly the file's and `--json` reports `palette_source: "file"`.
- **One pitch for the whole set** — `gridlock sheet --pitch K[KX,KY]` or `--pitch-lock` (the first
  frame's pitch) samples every frame on that pitch; `sheet.json` records `pitch_locked`, `pitch`,
  `pitch_source`.
- **Feet baseline alignment** — `gridlock sheet --align-baseline` shifts each frame so its lowest
  opaque row (feet) stands on one ground line; `sheet.json` records `baseline_aligned`, `baseline`
  and per-frame `baseline_shifts`.
- **Tile seam check** — `gridlock seam` wraps each tile and compares its left/right and top/bottom
  edges (mismatch ratio, max ΔE, positions); exit 4 when a seam is found, `--tol` / `--report`.
- **Engine metadata export** — `gridlock sheet --engine godot` writes a Godot 4 `SpriteFrames`
  `sheet_frames.tres` next to the sheet (`--engine-animation`, `--engine-fps`, `--engine-no-loop`).
- **3D preview and per-face textures** — `gridlock view3d` and the Studio *3D preview* put the 1×
  sprite on a cube / box / plane / octa (nearest sampling) with rotation preview, per-face texture
  slots (cube / box) and `.obj` + `.mtl` + 1× PNG or rotation GIF export.
- **Quality lint (advisory only — validation pending)** — a deterministic pass/fail `quality_lint`
  report (7 checks, no score). It must not be used for automatic judgement until a human-evaluation
  set validates it (`scripts/lint_validate.py`).
- **Dense-grid budget and lazy candidates** — a 20 s Stage A budget for dense grids with the reason
  recorded (`budget`), candidates denser than `CANDIDATE_AUTO_MAX_CELLS` (150,000 cells) left
  **pending** (`pending_reason: "dense_grid"`) until clicked, the best candidate at or below the cap
  rendered first, the others click-to-compute with a per-candidate cache, and a failed candidate
  retried by clicking again.
- **UI wording and i18n cleanup** — always-visible explanations cut to one line (full text in the
  tooltip and a click toast), the face-texture file picker localized in 4 languages, one-line
  candidate failure cards (detail in tooltip/toast, internal code tooltip-only), i18n 4 languages
  297 keys with parity.
- **Stabilisation** — validation/error-code fixes across view3d, seam, sheet, batch and lint
  (unreadable input → `E_INPUT_FORMAT` exit 2, non-finite angle/size/fps → `E_BAD_*`, GIF delay
  clamp, transparent-frame sheet remap skip, `.tres` name escaping), Studio records
  `sheet_register_failed` / `a1_cache_save_failed` warnings instead of swallowing them.
- **Filename safety (path traversal)** — `GridLockSaveAssets` validates `filename_prefix` with
  `_safe_prefix_parts`: absolute paths, drive letters and `.` / `..` components are rejected
  (`E_BAD_PREFIX`), and each component is sanitized, so the node cannot write outside the
  output directory.
- **Known limits, honestly:** the macOS arm64 bundle is built by CI only (`continue-on-error`) and
  is not manually verified; the example ComfyUI workflow ships with default widget values (set
  `mode=snap`, `manual_pitch=3.0`, `bg_model=gradient`, `alpha_cutoff=200` and wire the mask for an
  RGBA cutout); the ComfyUI Registry submission is **not Active yet**.
- Tests: 632 → **751 passed**, 4 skipped locally. Package version `0.7.5`.
- **Round 13 — dense candidates pre-judged by cell count** — a candidate denser than
  `CANDIDATE_AUTO_MAX_CELLS` (150,000 cells) is never attempted automatically: it stays
  **pending** with `pending_reason: "dense_grid"` and is only computed when clicked. The
  first screen renders the best-scoring candidate **at or below the cap** only (owner's
  dragon: pitch 3 449×253 = 113,597 cells); pitch 2 (673×379 = 255,067) stays pending.
  The other pending cards carry `pending_reason: "click_to_compute"`. If no candidate is
  at or below the cap, the least dense one is attempted so the first screen is never
  empty. Sheet frame candidates use the same rule. No output change (golden 168/0);
  k-means iteration count was **not** reduced — fewer iterations change the output
  digest (checked).
- **Round 12 — lazy candidates + candidate cache** — opening an image renders only the
  first (recommended) candidate; the other top-3 cards are **"click to compute"**
  placeholders (`pending: true`, no thumbnail). Clicking one runs Stage A for its grid
  and stores the result in a per-candidate cache (`cand_cache/<i>.json`), so clicking it
  again is instant. A candidate that hits the 20 s dense-grid budget is marked
  **failed** with its reason and can be retried by clicking again. The old "skipped"
  wording is gone (`cand.clickToCompute` / `cand.retryHint`, 4 languages, 284 keys).
  Sheet frames use the same lazy candidate list.
- **Round 12 — alpha-input speed (bit-identical)** — `assign_indices` measures only the
  opaque cells, the mixel 2-means loop stops when every cell has converged, and the
  k-means cluster update reuses the weighted points computed once. On the synthetic
  1344×756 alpha input (28 % foreground, 71.4 % transparent) pitch 3 2.48 s → ~2.4 s
  (VM, noisy), pitch 2 4.7 s → ~4.2–5.1 s. Target "pitch 3 half" was **not** reached;
  k-means (100 iterations) is the remaining blocker.
- **Speed, bit-identical output (golden 168/0)** — leader-cluster L-channel prefilter,
  vectorised minority-pass neighbourhood check with an active-set 2-means loop, and a
  chunked in-place K-Means++ distance loop. On the synthetic 1344×756 dense input:
  pitch 2 **29.8 s → 12.3 s**, pitch 3 **19.7 s → 6.3 s**, pitch 4 **12.4 s → 4.0 s**;
  face-photo pitch escalation **15.6 s → 5.3 s**.
- **Dense auto candidates are attempted** — a dense grid (≥ 65,536 cells) is no longer
  skipped up front; the 20 s dense-grid budget stays as the safety net, and a candidate
  that hits it is recorded as failed (`dense_grid_budget` + budget details) while the
  escalated pitch candidates continue.
- **Stabilisation** — `gridlock batch` per-file `error_code` now uses the CLI vocabulary
  (`E_INPUT_FORMAT`, `E_OUTPUT_WRITE`) instead of a PIL exception name; Studio records
  `sheet_register_failed` / `a1_cache_save_failed` warnings instead of swallowing them;
  unused 3D preview variables removed.

- **Round 13 — dense candidates pre-judged by cell count** — a candidate denser than
  `CANDIDATE_AUTO_MAX_CELLS` (150,000 cells) is never attempted automatically: it stays
  **pending** with `pending_reason: "dense_grid"` and is only computed when clicked. The
  first screen renders the best-scoring candidate **at or below the cap** only (owner's
  dragon: pitch 3 449×253 = 113,597 cells); pitch 2 (673×379 = 255,067) stays pending.
  The other pending cards carry `pending_reason: "click_to_compute"`. If no candidate is
  at or below the cap, the least dense one is attempted so the first screen is never
  empty. Sheet frame candidates use the same rule. No output change (golden 168/0);
  k-means iteration count was **not** reduced — fewer iterations change the output
  digest (checked).
- **Round 12 — lazy candidates + candidate cache** — opening an image renders only the
  first (recommended) candidate; the other top-3 cards are **"click to compute"**
  placeholders (`pending: true`, no thumbnail). Clicking one runs Stage A for its grid
  and stores the result in a per-candidate cache (`cand_cache/<i>.json`), so clicking it
  again is instant. A candidate that hits the 20 s dense-grid budget is marked
  **failed** with its reason and can be retried by clicking again. The old "skipped"
  wording is gone (`cand.clickToCompute` / `cand.retryHint`, 4 languages, 284 keys).
  Sheet frames use the same lazy candidate list.
- **Round 12 — alpha-input speed (bit-identical)** — `assign_indices` measures only the
  opaque cells, the mixel 2-means loop stops when every cell has converged, and the
  k-means cluster update reuses the weighted points computed once. On the synthetic
  1344×756 alpha input (28 % foreground, 71.4 % transparent) pitch 3 2.48 s → ~2.4 s
  (VM, noisy), pitch 2 4.7 s → ~4.2–5.1 s. Target "pitch 3 half" was **not** reached;
  k-means (100 iterations) is the remaining blocker.
- **Speed, bit-identical output (golden 168/0)** — leader-cluster L-channel prefilter,
  vectorised minority-pass neighbourhood check with an active-set 2-means loop, and a
  chunked in-place K-Means++ distance loop. On the synthetic 1344×756 dense input:
  pitch 2 **29.8 s → 12.3 s**, pitch 3 **19.7 s → 6.3 s**, pitch 4 **12.4 s → 4.0 s**;
  face-photo pitch escalation **15.6 s → 5.3 s**.
- **Dense auto candidates are attempted** — a dense grid (≥ 65,536 cells) is no longer
  skipped up front; the 20 s dense-grid budget stays as the safety net, and a candidate
  that hits it is recorded as failed (`dense_grid_budget` + budget details) while the
  escalated pitch candidates continue.
- **Stabilisation** — `gridlock batch` per-file `error_code` now uses the CLI vocabulary
  (`E_INPUT_FORMAT`, `E_OUTPUT_WRITE`) instead of a PIL exception name; Studio records
  `sheet_register_failed` / `a1_cache_save_failed` warnings instead of swallowing them;
  unused 3D preview variables removed.
- Tests: 728 → **730 passed** (round 11) → **734 passed** (round 12: +4), 4 skipped locally
  (Pyodide copy absent, MCP SDK extra absent).

---

## [v0.7.0] — 2026-12-24

**CLI automation (JSON + exit codes) · folder batch · MCP server · stabilisation.**

- **`--json` on every CLI command** — one JSON object on stdout: `ok`, `command`, `exit_code`,
  `input`, `outputs`, `pitch`, `palette_count`, `warnings`, `mixel_warning`, and `error{code,message}`
  on failure. Usage errors with `--json` still print JSON.
- **Reason-specific exit codes** (documented as a table in all four READMEs): `0` success,
  `1` `serve` / `app` (and `mcp`) failed to start, `2` bad input/options, `3` ambiguous grid or
  a batch with failed/ambiguous frames, `4` reserved, `5` internal error, `6` input not found,
  `7` conversion failed, `8` output write failed.
- **Folder batch A3** — `gridlock batch <folder> -o <out>` converts every image in the folder
  (`--recursive` includes sub-folders, relative paths preserved). One failing file does not stop
  the run: its entry keeps `error` plus `error_code` and `error_message`. `--json` adds `outcome`
  (`ok` / `ambiguous` / `partial_failure` / `failed`), `summary` (counts) and `files` (per-file
  results). `--pitch-lock` locks the first good frame's pitch for the whole folder and `--pitch
  K[KX,KY]` sets it explicitly (next to `--palette-lock` / `--palette-file`); `pitch_source` says
  which was used.
- **MCP server A4** — optional extra: `pip install -e ".[mcp]"` then `gridlock mcp` (stdio). Four
  tools — `convert`, `batch`, `sheet`, `parts` — returning the same `--json` contract (same reason
  codes and exit codes; an ambiguous grid or a partial batch failure is `ok: false, exit_code: 3`,
  not a transport error). Core dependencies stay numpy + Pillow; without the extra `gridlock mcp`
  exits 2 with `E_MCP_MISSING` and names the install command. README documents the client config
  (`mcpServers`). GridLock is not on PyPI — the PyPI `gridlock` is a different package.
- **Stabilisation** — a `mixel_warning` exception is recorded as `mixel_warning_failed` in
  `warnings` instead of being swallowed; four tautology tests fixed; README 64×36 caption states
  the palette count honestly (16 colours + transparent index = 17 entries); unused imports and
  dead legacy code removed (no behaviour change).
- Tests: 584 → **632 passed** locally (+1 skipped; with Playwright and the optional MCP extra) ·
  `check_golden.py --check` 168 cases, 0 diff · `check_licenses.py` 0 copyleft · `build_web.py`
  44 files · i18n 4-language key parity.
- **Known limits, honestly:** the macOS arm64 bundle is built by CI only (`continue-on-error`,
  not manually verified); the ComfyUI node is submitted to the ComfyUI Registry and still under
  review (0.6.5 Pending) — install by `git clone` for now; the example workflow ships with
  default widget values and points at ComfyUI's sample image — for an RGBA cutout set
  `mode=snap`, `manual_pitch=3.0`, `bg_model=gradient`, cleanup toggles on, `alpha_cutoff=200`,
  and wire `LoadImage.MASK → GridLockNormalize.mask`.
- Version: package version `0.7.0`; tag `v0.7.0` is created only after the owner's desktop-app
  real-machine check.

---

## [v0.6.5] — 2026-12-24

**Parts Split (Beta) · mixel diagnostic · sheet `lock_grid` · `shared_order` palette mode · accordion Studio panel.**

- **Parts Split (Beta)** — split the 1× sprite into named layers without touching the original:
  `Propose parts` (scale-adaptive watershed proposal), **Split with line** (the drawn stroke's own
  cells are the cut; an open end runs out along the shortest path inside the part), **boundary brush**
  (reassign pixels), **new part**, **rename** (click the name), **merge selected**, **delete selected**
  (the deleted part's pixels join the neighbour that shares the longest border — undoable; the last
  remaining part cannot be deleted), **hide/show** one part, **Undo/Redo** (40 steps), **Reset**.
  Part numbers are never reused after a delete — a fresh proposal / reset starts again at 1.
  Exports: **.aseprite** (one layer per part, UTF-8 layer names) and **Parts ZIP** (per-part 1×
  Indexed PNGs + `palette.gpl` + `parts.json`). Every edit keeps the partition invariant
  (every opaque pixel belongs to exactly one part) and is covered by `check_partition`.
- **`mixel_warning`** — diagnostic only: flags cells that span two source colours (Snap). The Stage A
  pixel output is unchanged (golden 168 cases, 0 diff). Suppressed in Pixelize mode (a re-sampled
  grid mixes colours by design).
- **`lock_grid`** — sheet export / `gridlock sheet --lock-grid`: every frame is sampled on frame 0's
  exact pitch + phase, so a multi-frame animation has no 1 px jitter.
- **`shared_order` atlas palette mode** — a third mode next to `shared` / `per_frame`: frame 0's slot
  order (1..K0) is locked and new colours are appended at the end.
- **Studio right panel is an accordion** — sections start collapsed, the open/closed state is
  remembered; the parts panel scrolls as one panel with its bottom action row pinned, and every
  label follows the language selector (4 languages).
- Tests: 437 → **584 passed** locally (576 without Playwright; 20 skipped when Playwright is not
  installed) · `check_golden.py --check` 168 cases, 0 diff · `check_licenses.py` 0 copyleft ·
  `build_web.py` 41 files · i18n 4-language key parity.
- **Known limits, honestly:** the macOS arm64 bundle is built by CI only (`continue-on-error`,
  not manually verified); the ComfyUI node is still a manual `git clone` install (**not in the
  ComfyUI Registry**); the example workflow ships with default widget values and points at
  ComfyUI's sample image — for an RGBA cutout set `mode=snap`, `manual_pitch=3.0`,
  `bg_model=gradient`, cleanup toggles on, `alpha_cutoff=200`, and wire
  `LoadImage.MASK → GridLockNormalize.mask`.
- Version: package version `0.6.5`; tag `v0.6.5` (Latest).

---

## [v0.6.0] — 2026-12-23

**ComfyUI custom node · Sheet ZIP atlas palette mode · bit-identical speedups.**

- **Step 1 — ComfyUI custom nodes** (`gridlock/comfyui/nodes.py`, `scripts/smoke_comfyui_node.py`):
  `GridLockNormalize` (thin adapter over the core: Snap/Pixelize, `bg_model` corner|gradient,
  `bg_tolerance`, optional `mask` alpha input) and `GridLockSaveAssets`. Opt-in cleanup toggles
  default off: `remove_corner_watermark=False`, `remove_enclosed_holes=False`,
  `remove_shadows=False`, `remove_specks_max_px=0` (speck mode `isolated`, `min_gap` 4 px).
  **`alpha_cutoff=200` is ON by default** (`0` = off): pixels with `alpha < 200` are cut
  (real-machine dragon: `transparent_ratio 0.705 → 0.728`, leg shadow and stray embers removed).
  `examples/comfyui_gridlock_workflow.json` wires `LoadImage.MASK → GridLockNormalize.mask`.
  Diagnostics: `scripts/inspect_region.py` with repeatable `--inspect-bbox x0,y0,x1,y1`
  (alpha histogram, relative colour axes), `shadow_cleanup.funnel`, `bg_ref` telemetry.
- **Step 2 — Sheet ZIP atlas palette mode** (`gridlock/server/sheet.py`, `web_bridge.py`,
  Studio UI ×4 languages, CLI): `--atlas-palette-mode shared|per_frame`. `shared` (default)
  keeps the old behaviour; `per_frame` gives each frame its own palette (indexed ≤ 255 colours
  else RGBA), writes `palettes/NNN_*.gpl`, and keeps `sheet.json` `meta.format` in sync.
  New CLI: `gridlock sheet`.
- **Step 3 — bit-identical speedups** (`topology.py`, `sampler.py`, `palette.py`):
  A4 alpha-CC binary-mask run union-find, A2 leader-cluster chunk vectorisation + batched
  minority 2-means, A3 unique-colour integer-key aggregation — **1.9×–4.2×** on Desktop and
  **2.1×–2.6×** on WASM, golden 168 cases 0 diff.
- Tests: 319 baseline → **437 passed, 10 skipped** (Step 1 +82, Step 3 +29, Step 2 +17;
  447 collected). Licence audit 0 copyleft. Web build 38 files / 154,910 B.
- **ComfyUI install is manual** (`git clone` into `custom_nodes` — not in the ComfyUI
  Registry yet). The example workflow's LoadImage points at ComfyUI's sample `example.png`
  and ships with default widget values; for an RGBA cutout set `mode=snap`,
  `manual_pitch=3.0`, `bg_model=gradient`, cleanup toggles on, `alpha_cutoff=200`, and wire
  `LoadImage.MASK → GridLockNormalize.mask`.
- **Real-machine verified (owner, 2026-12-23):** Windows x64 app — dragon 3501 ms, 72%
  transparent; Web demo — 3887 ms; ComfyUI node — `alpha_cutoff=200`, mask wired, clean output.
  macOS arm64 bundle is a best-effort build (not manually verified).
- Version: package version `0.6.0`; tag `v0.6.0` (Latest). `scripts/check_version.py` also
  accepts a `preview`/`rc`/`alpha`/`beta` tag for a matching PEP 440 pre-release of the same
  base version; the Release workflow marks such tags as pre-release and leaves `Latest` on
  the previous stable release.

---

## [v0.5.9] — 2026-12-21

**English MotW startup dialog · Zero-server browser demo (GitHub Pages + Pyodide).**

- Windows `Python.Runtime.dll` Mark-of-the-Web startup dialog is now locale-aware: English
  by default (2-step fix: right-click the `.zip` → Properties → Unblock → re-extract, or
  `Get-ChildItem -Recurse | Unblock-File` in PowerShell), Korean only when the OS UI locale
  starts with `ko`.
- **Web demo — [Try in Browser](https://rt030627-rgb.github.io/gridlock-/)**
  (`gridlock/web/` + `gridlock/web_bridge.py` + `scripts/build_web.py`): the same Studio UI
  runs 100% in the browser via Pyodide (Python 3.14 + numpy + Pillow WebAssembly, pinned
  Pyodide 314.0.8). No server, nothing uploaded; deployed to GitHub Pages
  (`.github/workflows/deploy-pages.yml`).
  - Same Studio API in memory (`WebBridge`): upload, Snap / Pixelize / >1024px auto-Pixelize,
    A0 HITL suggestions, magic wand, protection mask, palette edit, frames + Sheet ZIP,
    palette lock, PNG / .gpl / ZIP downloads, 4 languages.
  - Honest first-load overlay: states the ~25–40 MB first-visit download and local-only
    processing. Web banner notes the WASM speed limit and links to the desktop Releases;
    a fine-pitch (≤ 2.5 px) result shows a slow-pitch toast.
  - No SharedArrayBuffer / COOP-COEP: plain `postMessage` to a single Web Worker.
  - Core fix for 32-bit numpy (wasm32): `topology.py` run lengths cast to `np.intp` so
    `np.repeat` works on Pyodide; desktop numbers unchanged (golden 168 cases 0 diff).
- **Web demo upload hotfix** (found in the real browser on the live demo):
  - Any non-PNG image the browser can decode (JPEG / WebP / AVIF / GIF frame …) is now
    normalized to lossless PNG bytes in the browser (`createImageBitmap` +
    `OffscreenCanvas` → PNG) before it reaches Pyodide, so uploads no longer depend on
    the WebAssembly codec subset. Non-ASCII / Korean filenames (e.g. `이미지_c4d02464.jpg`)
    work end to end (upload → frame list → PNG / .gpl / ZIP / Sheet ZIP downloads).
  - Snap on a photo-sized image (e.g. 715×1024 JPEG) could pick a very dense grid
    (358×512 cells) and its A4 topology pass ran for minutes / exhausted WASM memory,
    surfacing as "could not read the image". In the web demo a Snap upload above
    **400,000 px** now switches to Pixelize at once (same banner + "Retry with Snap" as
    the >1024 px guard); desktop / CLI paths are unchanged.
  - wasm32-only fix in the A2 blocker sampler: `np.add.reduceat` indices are now `np.intp`
    (an int64 index raised `TypeError` on 32-bit numpy for images over 1 MP).
  - CI flake fix: the palette-lock job published its terminal status (`failed` /
    `cancelled`) before deleting its staging directory, so a poller could see the
    status and still find staging files (hit once on CI Python 3.11). Staging is now
    removed first.
  - New tests: wasm32 intp guard (incl. a >1 MP streaming sample), web Snap pixel limit,
    `WebBridge` JPEG + Korean filename + WebP, static UI PNG normalization, and a
    local-Pyodide browser E2E (skipped when no local copy is present).
- Tests 314 → **319 passed** locally (5 new in `tests/test_v059.py`, 0 skipped, 0 failed). The
  browser E2E needs a local Pyodide copy (or `GL_WEB_PYODIDE_DIR`) and skips where there is
  none, e.g. on CI (318 passed, 1 skipped there).

## [v0.5.8] — 2026-12-21

**Click a result dot → highlight its palette swatch.**

- With `Protection mask` and `Background eraser` off, a pure click (pointer moves ≤ 4 px) on
  a result dot in the **After** side of Split, **After** or **Grid** view reads that 1× pixel
  from an offscreen canvas instantly (no server round-trip).
- Transparent cell → `#0` (Transparent) swatch; otherwise the exact RGB match (nearest colour
  as fallback) gets the `.picked` outline and scrolls into view. The line under the palette
  reads `Selected: #7 · #8A2B1F` / `Selected: #0 · Transparent` (4 languages, 165 keys).
- Drags/pans, the split handle, the Before side and the Before view are ignored; Esc, a new
  upload, a frame switch and palette undo/redo clear the pick. Clicking the highlighted swatch
  still opens the colour picker.
- No engine change: golden 168 cases 0 diff, Gate A1 8/8, Gate A2 0.8828 / aligned 0.8109.
- Tests 296 → **301 passed** (5 new, `tests/test_v058.py`).

## [v0.5.7] — 2026-12-21

**CJK filenames on Windows · Background toggle · Background eraser · Enclosed-hole hint.**

- Korean/Chinese/Japanese filenames no longer break on Windows `cp949`: every export sends
  RFC 5987 `Content-Disposition` (`filename` ASCII fallback + `filename*=UTF-8''…`), ZIP
  members carry the UTF-8 flag, exports keep the source file stem, and CLI/batch stdout is
  reconfigured to UTF-8 with `errors="replace"`.
- `Remove background` toggle (`bg_remove: auto | off`) per frame, part of the cache key; `off`
  keeps the whole image opaque.
- `Background eraser` (magic wand, `POST /api/projects/{pid}/frames/{fid}/a0-wand`): click a
  pixel to erase its 4-connected region (OKLab ΔE ≤ 0.08) into the same undo stack — one Undo
  restores it.
- Fourth A0 HITL suggestion `enclosed_bg_holes`: flat background trapped inside an outline
  (0.2–15% of the foreground) is detected only; apply / ignore (remembered per frame) / undo.
- Text parity 163 keys × 4 languages; golden 168 0 diff.

## [v0.5.6] — 2026-12-20

**Extreme speed without changing a single bit · High-res auto-Pixelize.**

- Stage A bottlenecks removed with **bit-identical output**: A0 solid-background flood fill
  rewritten as span fills (1344×756: 11.0 s → 0.22 s), A4 same-colour components via row-runs
  + vectorised union-find and in-place double-pixel trials (448×252: 19.4 s → 1.9 s), A3
  k-means distances by dot product, A2 leader clustering on a flat sorted array.
- Uploads with a long edge over 1024 px open in **Pixelize** immediately with the current
  slider size (default 64) and a banner offering **Retry with Snap** (the old 6 s budget
  path) or Dismiss. ≤ 1024 px uploads are unchanged.
- Golden 168 cases 0 diff (semantic digests unchanged), Gate A1 8/8, Gate A2 unchanged.

## [v0.5.5] — 2026-12-19

**A3 weight fix · A2 minority features · A0 HITL hints.**

- `complete_linkage_merge` now receives each cluster's own accumulated weight, and
  `build_ramp` keeps only palette slots an observed cell colour actually maps to (golden
  palette 1077 → 941 colours).
- A2 implements `minority_ratio` / `minority_delta_e` (spec §5.2): a high-contrast minority
  inside a cell (1×1 eyes, highlights) is kept as the cell representative.
- A0 gains three detect-only HITL hints — corner watermark, double background, floor
  reflection. Nothing is auto-removed; Studio offers Apply / Ignore with a per-frame Undo.
- Gate A1 8/8, Gate A2 `grid_exact` 0.8828 (aligned 0.7395 → 0.8109).

## [v0.5.0] — 2026-12-18

**A1 grid-detection ablation.**

- Step 1: `term2` 0/0 guard (uniform foreground → neutral 0.5) + coarse sample rows 32 → 64.
- Step 4: `term4` complexity penalty `T4_SCALE = 0.9` (recovers 2 calibration cases, no
  regressions).
- Steps 2 and 3 (coarse top3 → top5, fractional candidate gate) were measured on the
  calibration split and rolled back.
- Gate A2 `grid_exact` 0.875 → 0.8828; golden 168 → 2 changed.

## [v0.4.5] — 2026-12-18

**Pixelize aspect ratio · unified high-res toast · Studio i18n.**

- Pixelize keeps the source aspect ratio (16:9 → 64×36, square inputs bit-identical).
- `E_HIGH_RES_SNAP` shows the same dedicated toast and one-click Pixelize button for the
  first upload and `+ Add frame`.
- Studio in **EN · KO · JA · ZH**: header language selector (instant, saved, auto-detected),
  139 keys with placeholders; 4-language READMEs.

## [v0.4.2] — 2026-12-18

**Preview speed · UX fixes.**

- Per-frame A0 + A1 stage cache keyed by `source_hash` + `mask_version`; a new preview
  preempts only the same frame's running preview.
- A4 topology vectorised (256 px sprite 1460 → ~295 ms, golden 0 diff).
- High-res toast with one-click Pixelize retry; `Auto` syncs the grid inputs; added or
  switched frames carry candidate cards, `bg` and timings.

## [v0.4.1] — 2026-12-17

**Hotfix: frame isolation · cooperative cancel.**

- Preview / palette / mask / export read and write the requested `frame_id`'s state
  (per-frame state, undo/redo, manual grid, mode).
- Cooperative cancel (`POST /api/jobs/{id}/cancel`, checked across A0–A4 and inside the A1
  search loops, re-checked inside the commit lock).
- Snap high-res (`max(w, h) > 1024`) A1 time budget 6 s; ≤ 1024 px stays bit-identical.

## [v0.4.0] — 2026-12-17

**Six real-use bug fixes.**

- Filmstrip frame switch swaps canvas / candidates / source with a sequence guard.
- Top-level `%` step loading overlay with cancel; Pixelize-direct upload (`mode=pixelize`)
  with a >1024 px hint; `target_size > source` clamp.
- Manual W×H ↔ pitch switch pre-fills current values and accepts decimals.
- `Ctrl+V` shows the overlay immediately (adds a frame in multi-frame sheets); `Ctrl+C`
  copies the result PNG.

## [v0.3.5] — 2026-12-16

**Hole audit · hardening.**

- Input bounds (CLI `--pitch/--grid`, studio manual grid); `batch` never re-discovers its own
  output, skips symlinks, sanitises Windows reserved names and case-collision `~2` suffixes.
- Server: concurrent lock job `409`, cancel re-checked inside the commit lock, frame-id
  validation, strict `scale`, 64 MB ZIP cap.
- Studio UI: editing locked during a lock job; active-frame delete reloads frame 0;
  banner refresh; `lockBusy` gates preview/upload/select/delete/add/export.

## [v0.3.0] — 2026-12-16

**Manual grid input · folder batch CLI · multi-frame sheets · Gate A3 harness.**

- Manual grid: `gridlock snap --pitch K|KX,KY` or `--grid WxH` and the studio W×H / pitch
  form skip the candidate search and run only the phase scan.
- `gridlock batch`: folder batch with `--recursive`, skip/overwrite, `--palette-lock`,
  `--scale 1|4|8` and a JSON report.
- Multi-frame filmstrip, atomic palette lock across frames, Aseprite-compatible `Sheet ZIP`.
- `scripts/eval_real.py` Gate A3 observation harness (`split=real`, observation only).
  The 2nd-derivative boundary experiment was rejected (bicubic / scale_odd regressions).

## [v0.2.5] — 2026-12-15

**A1/A0 vectorization · conditional noise denoise · studio stress test.**

- A0 conditional 3×3 median improves `gaussian_noise` and `salt_pepper` to 87.5% / 100%.
- Packaged-app smoke test (`--smoke-test`); studio stress test.

## [v0.2.0] — 2026-12-15

**Standalone `.exe` / `.app` packaging + automated release pipeline (A-19).**

- PyInstaller bundle (`packaging/gridlock.spec`) with a WebView2 / pywebview window.
- Tagging `v*` runs CI: version check → tests → licence audit → Windows/macOS builds →
  built-app smoke test → GitHub Release with zips and `SHA256SUMS.txt`.

## [v0.1.5] — 2026-12-14

**Studio stabilization.**

- Protection mask, preview concurrency, step loading overlay, `_MEIPASS` resource paths,
  legacy cleanup.

## [v0.1.0] — 2026-12-13

**First tagged release: Stage A + CLI + local studio (M0–M3).**

- A0 background key → A1 grid recovery → A2 cell sampling → A3 palette → A4 topology →
  A5 sel-out, byte-identical and deterministic (SplitMix64), no AI model.
- Snap (FFT sub-bin fractional pitch, MDL integer-boundary DP, OKLab ΔE orphan guard) and
  Pixelize (high-resolution direct path).
- Indexed PNG (`mode=P`, `tRNS`, index 0 transparent), `.gpl` palette, Aseprite JSON, ZIP.
- Local FastAPI studio on `127.0.0.1` (one-time `#token` exchange, `If-Match`, Origin
  allow-list, static allow-list).
- Baseline: Gate A1 100%, Gate A2 `grid_exact` 83.6% (16 categories), 16 MP memory 137.4 MB.

---

[v0.5.8]: https://github.com/rt030627-rgb/gridlock-/releases/tag/v0.5.8
[v0.5.7]: https://github.com/rt030627-rgb/gridlock-/releases/tag/v0.5.7
[v0.5.6]: https://github.com/rt030627-rgb/gridlock-/releases/tag/v0.5.6
[v0.5.5]: https://github.com/rt030627-rgb/gridlock-/releases/tag/v0.5.5
[v0.5.0]: https://github.com/rt030627-rgb/gridlock-/releases/tag/v0.5.0
[v0.4.5]: https://github.com/rt030627-rgb/gridlock-/releases/tag/v0.4.5
[v0.4.2]: https://github.com/rt030627-rgb/gridlock-/releases/tag/v0.4.2
[v0.4.1]: https://github.com/rt030627-rgb/gridlock-/releases/tag/v0.4.1
[v0.4.0]: https://github.com/rt030627-rgb/gridlock-/releases/tag/v0.4.0
[v0.3.5]: https://github.com/rt030627-rgb/gridlock-/releases/tag/v0.3.5
[v0.3.0]: https://github.com/rt030627-rgb/gridlock-/releases/tag/v0.3.0
[v0.2.5]: https://github.com/rt030627-rgb/gridlock-/releases/tag/v0.2.5
[v0.2.0]: https://github.com/rt030627-rgb/gridlock-/releases/tag/v0.2.0
[v0.1.5]: https://github.com/rt030627-rgb/gridlock-/releases/tag/v0.1.5
[v0.1.0]: https://github.com/rt030627-rgb/gridlock-/releases/tag/v0.1.0
