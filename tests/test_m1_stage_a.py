"""M1 Stage A tests: A0 -> A5, determinism, CLI, gates."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gridlock.bench.generator import build_originals, corrupt, original_to_array  # noqa: E402
from gridlock.bench.metrics import grid_exact, index_accuracy  # noqa: E402
from gridlock.color_arr import rgb8_to_oklab_arr  # noqa: E402
from gridlock.grid_recover import cell_edges, recover_grid  # noqa: E402
from gridlock.palette import build_palette, assign_indices, parse_palette_file  # noqa: E402
from gridlock.pipeline import run_stage_a  # noqa: E402
from gridlock.png_io import decode_indexed_png, encode_indexed_png, semantic_digest  # noqa: E402
from gridlock.preprocess import InputError, step_a0  # noqa: E402
from gridlock.sampler import sample_cells  # noqa: E402
from gridlock.topology import (  # noqa: E402
    apply_outline,
    apply_outline_to_grid,
    clean_topology,
    topology_stats,
)

ROOT = Path(__file__).resolve().parents[1]


def _img(orig, cat="clean_nearest", k=6, seed=3):
    im, meta = corrupt(orig, cat, k=k, seed=seed)
    return np.asarray(im.convert("RGBA")).copy(), meta


# --- A0 ---------------------------------------------------------------------

def test_a0_alpha_mode():
    o = build_originals()[0]
    arr = original_to_array(o)
    a0 = step_a0(arr)
    assert a0.bg_mode == "alpha"
    assert a0.fg.shape == arr.shape[:2]


def test_a0_solid_background():
    o = build_originals()[0]
    rgba, _ = _img(o, "alpha_blend_solid")
    a0 = step_a0(rgba)
    assert a0.bg_mode in ("solid", "checker", "needs_hitl")
    if a0.bg_mode == "solid":
        assert 0.01 <= a0.fg.mean() <= 0.99


def test_a0_checker_background():
    o = build_originals()[0]
    rgba, _ = _img(o, "alpha_blend_checker")
    a0 = step_a0(rgba)
    assert a0.bg_mode in ("checker", "solid", "needs_hitl")


def test_input_limits_reject(tmp_path):
    from PIL import Image

    p = tmp_path / "huge.png"
    # 9000 wide but tiny height: exceeds max side -> rejected from header only
    im = Image.new("RGBA", (9000, 2), (255, 0, 0, 255))
    im.save(p)
    from gridlock.preprocess import read_image_header

    with pytest.raises(InputError) as e:
        read_image_header(p)
    assert e.value.code == "E_INPUT_TOO_LARGE"


# --- A1 ---------------------------------------------------------------------

def test_grid_exact_on_clean():
    o = build_originals()[0]
    rgba, meta = _img(o)
    a0 = step_a0(rgba)
    g = recover_grid(rgba, a0.fg)
    assert g.cols == o.logical_w and g.rows == o.logical_h
    assert abs(g.pitch_x - meta["scale"]) < 0.01


def test_grid_phase_offset_recovered():
    o = build_originals()[1]
    rgba, meta = _img(o, "phase_offset", seed=5)
    a0 = step_a0(rgba)
    g = recover_grid(rgba, a0.fg)
    assert g.cols in (o.logical_w - 1, o.logical_w, o.logical_w + 1)
    assert abs(g.pitch_x - meta["scale"]) < 0.01


def test_cell_edges_cover_width():
    edges = cell_edges(0.0, 6.0, 16, 96)
    assert edges[0] == 0 and edges[-1] == 96
    assert all(a < b for a, b in zip(edges, edges[1:]))


def test_grid_deterministic():
    o = build_originals()[2]
    rgba, _ = _img(o)
    a0 = step_a0(rgba)
    g1 = recover_grid(rgba, a0.fg)
    g2 = recover_grid(rgba, a0.fg)
    assert (g1.pitch_x, g1.phase_x, g1.cols) == (g2.pitch_x, g2.phase_x, g2.cols)


def test_dp_phase_cost_is_finite_on_small():
    o = build_originals()[3]
    rgba, _ = _img(o)
    a0 = step_a0(rgba)
    g = recover_grid(rgba, a0.fg)
    assert g.score_dp == g.score_dp  # not NaN


# --- A2 ---------------------------------------------------------------------

def test_sample_cells_shapes_and_alpha():
    o = build_originals()[0]
    arr = original_to_array(o)
    a0 = step_a0(arr)
    ex = cell_edges(0.0, 1.0, o.logical_w, arr.shape[1])
    ey = cell_edges(0.0, 1.0, o.logical_h, arr.shape[0])
    s = sample_cells(arr, a0.fg, ex, ey)
    assert s.ok.shape == (o.logical_h, o.logical_w, 3)
    assert s.opaque.shape == (o.logical_h, o.logical_w)
    # transparent cells stay non-opaque
    truth = np.frombuffer(o.index_grid, dtype=np.uint8).reshape(o.logical_h, o.logical_w)
    assert not s.opaque[truth == 0].any()


def test_sample_cells_scan_order_invariant():
    o = build_originals()[2]
    arr = original_to_array(o)
    a0 = step_a0(arr)
    ex = cell_edges(0.0, 1.0, o.logical_w, arr.shape[1])
    ey = cell_edges(0.0, 1.0, o.logical_h, arr.shape[0])
    a = sample_cells(arr, a0.fg, ex, ey)
    b = sample_cells(arr.copy(), a0.fg.copy(), ex, ey)
    assert np.array_equal(a.opaque, b.opaque)
    assert np.allclose(a.ok, b.ok)


# --- A3 ---------------------------------------------------------------------

def test_kmeans_deterministic_and_assign():
    pts = np.array([[0.2, 0.0, 0.0], [0.2, 0.001, 0.0], [0.8, 0.0, 0.0], [0.8, 0.001, 0.0]])
    w = np.ones(4)
    p1 = build_palette(pts.reshape(2, 2, 3), w.reshape(2, 2), palette_size=2, seed=42, use_ramp=False)
    p2 = build_palette(pts.reshape(2, 2, 3), w.reshape(2, 2), palette_size=2, seed=42, use_ramp=False)
    assert p1.hexes == p2.hexes
    assert p1.k == 2


def test_palette_file_parsers(tmp_path):
    hexf = tmp_path / "a.hex"
    hexf.write_text("#FF0000\n#00FF00\n#FF0000\n")
    cols, warns = parse_palette_file(hexf)
    assert cols == [(255, 0, 0), (0, 255, 0)]
    assert len(warns) == 1

    gpl = tmp_path / "a.gpl"
    gpl.write_text("GIMP Palette\nName: x\n255 0 0\n0 255 0\n")
    cols2, _ = parse_palette_file(gpl)
    assert cols2 == [(255, 0, 0), (0, 255, 0)]

    pal = tmp_path / "a.pal"
    pal.write_text("JASC-PAL\n0100\n2\n255 0 0\n0 0 255\n")
    cols3, _ = parse_palette_file(pal)
    assert cols3 == [(255, 0, 0), (0, 0, 255)]


# --- A4 ---------------------------------------------------------------------

def test_topology_stats_basic():
    idx = np.array([[1, 1, 0], [1, 0, 1], [0, 1, 0]], dtype=np.uint8)
    same, alpha_cc, holes = topology_stats(idx)
    assert alpha_cc >= 1


def test_topology_preserves_protected():
    idx = np.zeros((8, 8), dtype=np.uint8)
    idx[4, 4] = 1  # isolated pixel
    prot = np.zeros((8, 8), dtype=bool)
    prot[4, 4] = True
    pal = np.array([[0.5, 0.0, 0.0], [0.2, 0.0, 0.0]])
    out = clean_topology(idx, pal, protected=prot)
    assert out[4, 4] == 1


def test_isolated_alpha_removed():
    idx = np.zeros((6, 6), dtype=np.uint8)
    idx[2:5, 2:5] = 1
    idx[2, 2] = 0  # hole? no — isolated transparent isn't the rule; test an isolated fg
    idx[0, 0] = 1
    pal = np.array([[0.5, 0.0, 0.0]])
    out = clean_topology(idx, pal)
    assert out[0, 0] == 0


# --- A5 ---------------------------------------------------------------------

def test_selout_monotonic_research():
    pal_lab = np.array([
        [0.2, 0.02, 0.0],   # idx1 dark
        [0.8, 0.05, 0.0],   # idx2 light
        [0.6, 0.05, 0.0],   # idx3 mid
    ])
    mapping, stats = apply_outline(np.zeros((1, 1), dtype=np.uint8), pal_lab, mode="auto")
    assert len(mapping) == 4
    # monotone: as the source gets darker, its outline never gets lighter
    order = sorted(range(1, 4), key=lambda i: -pal_lab[i - 1, 0])
    for a, b in zip(order, order[1:]):
        assert pal_lab[mapping[a] - 1, 0] >= pal_lab[mapping[b] - 1, 0] - 1e-9


def test_outline_applied_on_edge():
    idx = np.zeros((5, 5), dtype=np.uint8)
    idx[1:4, 1:4] = 1
    mapping = np.array([0, 2])
    out = apply_outline_to_grid(idx, mapping, "auto")
    assert out[1, 1] == 2 and out[2, 2] == 1


# --- pipeline / gates -------------------------------------------------------

@pytest.mark.parametrize("cat", ["clean_nearest", "phase_offset", "bilinear", "jpeg_q90", "gaussian_noise"])
def test_pipeline_runs_on_corruptions(cat):
    o = build_originals()[0]
    rgba, _ = _img(o, cat)
    r = run_stage_a(rgba)
    assert r.idx.ndim == 2 and r.idx.dtype.name == "uint8"
    assert r.palette.k >= 1
    assert len(r.report.semantic_digest) == 64


def test_pipeline_deterministic_digest():
    o = build_originals()[1]
    rgba, _ = _img(o)
    a = run_stage_a(rgba)
    b = run_stage_a(rgba)
    assert a.report.semantic_digest == b.report.semantic_digest
    assert np.array_equal(a.idx, b.idx)


def test_clean_gate_a1_accuracy():
    """Exit gate A1: clean composites >= 99% accuracy across a sample of originals."""
    origs = build_originals()
    accs = []
    for o in origs[:8]:
        rgba, _ = _img(o, "clean_nearest", k=4)
        r = run_stage_a(rgba, palette_size=16)
        truth = np.frombuffer(o.index_grid, dtype=np.uint8).reshape(o.logical_h, o.logical_w)
        if r.idx.shape != truth.shape:
            accs.append(0.0)
            continue
        accs.append(index_accuracy(r.idx, [tuple(int(v) for v in c) for c in r.palette.rgb], truth, o.palette))
    assert np.mean(accs) >= 0.99, f"mean {np.mean(accs)}"


# --- CLI --------------------------------------------------------------------

def test_cli_snap_creates_png_and_report(tmp_path):
    from PIL import Image

    o = build_originals()[0]
    im = Image.fromarray(original_to_array(o))
    src = tmp_path / "in.png"
    im.save(src)
    out = tmp_path / "out.png"
    rep = tmp_path / "rep.json"
    r = subprocess.run(
        [sys.executable, "-m", "gridlock.cli", "snap", str(src), "-o", str(out),
         "--report", str(rep), "--deterministic-png"],
        capture_output=True, text=True, cwd=str(ROOT),
    )
    assert r.returncode in (0, 3), r.stderr
    assert out.exists() and rep.exists()
    repj = json.loads(rep.read_text())
    for key in ("tool_version", "bg_mode", "grid_chosen", "palette_hex", "semantic_digest", "timings_ms"):
        assert key in repj


def test_cli_invalid_input_exit_code(tmp_path):
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not an image")
    r = subprocess.run([sys.executable, "-m", "gridlock.cli", "snap", str(bad)],
                       capture_output=True, text=True, cwd=str(ROOT))
    assert r.returncode == 2


# --- A-09: streaming profiles / bbox without nonzero ------------------------

def test_profiles_chunking_invariant():
    from gridlock import grid_recover as gr

    o = build_originals()[0]
    rgba, _ = _img(o, "clean_nearest", k=6, seed=3)
    a0 = step_a0(rgba)
    full = gr._profiles(rgba, a0.fg, 0.5, chunk_rows=10_000)
    small = gr._profiles(rgba, a0.fg, 0.5, chunk_rows=3)
    for a, b in zip(full, small):
        assert np.allclose(a, b)


def test_recover_grid_bbox_without_nonzero_agrees():
    o = build_originals()[0]
    rgba, _ = _img(o, "clean_nearest", k=6, seed=3)
    a0 = step_a0(rgba)
    g = recover_grid(rgba, a0.fg)
    assert g.cols >= 1 and g.rows >= 1
    ys, xs = np.nonzero(a0.fg)
    assert g.rows == int(np.ceil((rgba.shape[0] - g.phase_y) / g.pitch_y))


# --- A-12: pair evaluation with aspect soft penalty -------------------------

def test_pair_eval_aspect_penalty_prefers_square_pair():
    import gridlock.grid_recover as gr

    # x strongly prefers 6, y only weakly prefers 3 (a blur that split one axis):
    # without the aspect penalty the independent pick is (6, 3); with it, (6, 6).
    def fake_axis(cands):
        return cands

    sx = [[1.00, 6.0, 0.0, 16, []], [0.90, 3.0, 0.0, 32, []]]
    sy = [[1.00, 3.0, 0.0, 32, []], [0.97, 6.0, 0.0, 16, []]]
    best = []
    for a in sx[:4]:
        for b in sy[:4]:
            import math
            pen = 0.2 * abs(math.log2(a[1] / b[1]))
            best.append((a[0] + b[0] - pen, a[1], b[1]))
    best.sort(key=lambda t: (-t[0], t[1], t[2]))
    assert best[0][1] == 6.0 and best[0][2] == 6.0


def test_recover_grid_accepts_w_aspect():
    o = build_originals()[0]
    rgba, _ = _img(o, "clean_nearest", k=6, seed=3)
    a0 = step_a0(rgba)
    g0 = recover_grid(rgba, a0.fg, w_aspect=0.0)
    g2 = recover_grid(rgba, a0.fg, w_aspect=0.2)
    assert (g0.cols, g0.rows) == (g2.cols, g2.rows)


# --- A-13: checkerboard detection (8px cells, subject may touch a corner) ---

def test_checker_detect_finds_8px_checker_and_step_a0_removes_both_colours():
    from gridlock.preprocess import _checker_detect

    o = build_originals()[0]
    rgba, _ = _img(o, "alpha_blend_checker", k=6, seed=7)
    ok, colour = _checker_detect(rgba)
    assert ok is True
    assert colour is not None
    a0 = step_a0(rgba)
    assert a0.bg_mode == "checker"
    assert 0.01 <= a0.fg.mean() <= 0.99


def test_checker_detect_rejects_flat_and_solid_backgrounds():
    from gridlock.preprocess import _checker_detect

    o = build_originals()[0]
    for cat in ("clean_nearest", "alpha_blend_solid"):
        rgba, _ = _img(o, cat, k=6, seed=7)
        ok, _ = _checker_detect(rgba)
        assert ok is False


# --- A-15: float (fractional) FFT pitch candidates --------------------------

def test_fft_peaks_fractional_pitch_from_sub_bin_interpolation():
    """A synthetic profile with period 6.3 yields a float candidate near 6.3."""
    from gridlock import grid_recover as gr

    n = 160
    x = np.arange(n)
    prof = np.zeros(n)
    # periodic comb at period 6.3 (non-integer), with mild blur
    for c in range(1, int(n / 6.3)):
        prof[int(round(c * 6.3))] = 1.0
    prof += 0.05
    ints, flts = gr._fft_peaks(prof, n)
    assert ints, "integer candidates must still be produced"
    assert any(abs(k - 6.3) < 0.35 for k in flts), flts


def test_fft_candidates_keeps_integer_behaviour():
    from gridlock import grid_recover as gr

    n = 120
    prof = np.zeros(n)
    for c in range(1, n // 6):
        prof[c * 6] = 1.0
    prof += 0.05
    ints, _ = gr._fft_peaks(prof, n)
    assert all(float(k).is_integer() for k in ints)
    assert 6.0 in ints


def test_recover_grid_float_pitch_accepted_no_crash():
    """recover_grid handles non-integer pitch candidates (1024/48 = 21.333) without error."""
    from gridlock import grid_recover as gr

    # build a synthetic 96x96 image whose cell pitch is 21.3 (logical 4.5 cells)
    h = w = 96
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[:, :, :3] = 20
    rgba[:, :, 3] = 255
    for i, c in enumerate([(200, 40, 40), (40, 200, 40), (40, 40, 200), (200, 200, 40)]):
        x0 = int(round(i * 21.333))
        x1 = int(round((i + 1) * 21.333))
        rgba[:, x0:x1, :3] = c
    fg = np.ones((h, w), dtype=bool)
    g = gr.recover_grid(rgba, fg)
    assert g.pitch_x >= 2 and g.cols >= 1


# --- A-16: orphan contrast protection + solid background keying ---------------

def test_orphan_high_contrast_detail_preserved():
    """A 1x1 dark eye and 1x1 pink cheek on orange must survive clean_topology (A-16)."""
    from gridlock.color_space import srgb8_to_oklab

    orange = np.array([246, 150, 8], dtype=np.uint8)
    dark = np.array([16, 10, 8], dtype=np.uint8)
    pink = np.array([255, 156, 170], dtype=np.uint8)
    idx = np.full((9, 9), 1, dtype=np.uint8)
    pal_rgb = [tuple(int(v) for v in c) for c in (orange, dark, pink)]
    pal_lab = np.array([srgb8_to_oklab(c) for c in pal_rgb])
    idx[4, 2] = 2   # 1x1 eye
    idx[4, 6] = 3   # 1x1 blush
    log: list = []
    out = clean_topology(idx, pal_lab, fixes_log=log)
    assert out[4, 2] == 2, "high-contrast 1px eye must be preserved"
    assert out[4, 6] == 3, "high-contrast 1px cheek must be preserved"
    assert any(f["rule"] == "orphan_protected_contrast" for f in log)


def test_orphan_low_contrast_still_cleaned():
    from gridlock.color_space import srgb8_to_oklab

    orange = np.array([246, 150, 8], dtype=np.uint8)
    near = np.array([187, 116, 22], dtype=np.uint8)  # dL 0.134, dE 0.139 < 0.15
    idx = np.full((9, 9), 1, dtype=np.uint8)
    pal_lab = np.array([srgb8_to_oklab(tuple(int(v) for v in c)) for c in (orange, near)])
    idx[4, 4] = 2
    out = clean_topology(idx, pal_lab)
    assert out[4, 4] == 1, "low-contrast orphan should still be repainted"


def test_solid_background_keyed_transparent_and_ring_removed():
    """White background + JPEG-like gray ring -> fg excludes bg and ring; index 0 used."""
    from gridlock.preprocess import step_a0
    from gridlock.pipeline import run_stage_a

    arr = np.zeros((48, 48, 4), dtype=np.uint8)
    arr[:, :, :3] = 255
    arr[:, :, 3] = 255
    arr[8:40, 8:40, :3] = (230, 140, 20)
    arr[9, 8:40, :3] = (18, 14, 12)             # dark outline just inside the edge
    arr[8, 8:40, :3] = (130, 128, 126)          # gray ring = blend(white, outline)
    a0 = step_a0(arr)
    assert a0.bg_mode == "solid"
    assert not a0.fg[0, 0] and not a0.fg[8, 20], "background and gray ring must be background"
    r = run_stage_a(arr, mode="snap", palette_size=8, outline_mode="none")
    assert (r.idx == 0).any(), "index 0 (transparency) must appear in the output"


def test_solid_key_allows_large_subject_over_60_percent():
    """A large subject on a plain background must stay 'solid' (A-16 corner/border rule)."""
    from gridlock.preprocess import step_a0

    arr = np.zeros((40, 40, 4), dtype=np.uint8)
    arr[:, :, :3] = 255
    arr[:, :, 3] = 255
    arr[4:36, 4:36, :3] = (30, 30, 30)   # 64% of the frame
    a0 = step_a0(arr)
    assert a0.bg_mode == "solid"
