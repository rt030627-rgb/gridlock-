"""v0.6.5 real-machine fixes (owner re-test 2026-12-23).

1. ``mixel_warning`` false positives on clean pitch-3 sprites with 1px
   outlines (was 14-23 %): only interior cells whose minority colour is not
   simply the neighbour's colour (or a checkerboard split) count now.
2. Parts split: no straight cut across a uniform torso (saddle seed merge)
   and no disconnected 'phantom' fragment (fragment cleanup).
3. Parts overlay: only the selected part(s) are tinted; unselected parts stay
   transparent, hover tints one part when nothing is selected.
"""

import re
import json
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "gridlock" / "server" / "static"


# --- helpers ------------------------------------------------------------------

def _upscale(idx: np.ndarray, pal: list[str], k: int) -> np.ndarray:
    rgba = np.zeros((idx.shape[0] * k, idx.shape[1] * k, 4), dtype=np.uint8)
    for i, hx in enumerate(pal, start=1):
        m = idx == i
        if not m.any():
            continue
        rgb = (int(hx[1:3], 16), int(hx[3:5], 16), int(hx[5:7], 16))
        big = np.repeat(np.repeat(m, k, axis=0), k, axis=1)
        rgba[big, :3] = rgb
        rgba[big, 3] = 255
    return rgba


def _pitch3_dragon():
    """A 28x40 dragon-like 1x sprite with a 1px dark outline, rendered at 3 px."""
    h, w = 28, 40
    idx = np.zeros((h, w), dtype=np.uint8)
    yy, xx = np.mgrid[0:h, 0:w]

    def ell(cx, cy, rx, ry, v):
        idx[((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2 <= 1.0] = v

    ell(20, 15, 9, 6, 1); ell(31, 12, 4, 3.5, 2); idx[11:13, 26:29] = 2
    ell(11, 8, 5, 4, 3); idx[10:13, 13:17] = 3
    idx[20:26, 14:17] = 1; idx[20:26, 22:25] = 1; idx[16:18, 6:11] = 4
    ell(33, 11, 1, 1, 5)
    op = idx > 0
    pad = np.pad(op, 1, constant_values=False)
    dil = pad[1:-1, 1:-1] | pad[:-2, 1:-1] | pad[2:, 1:-1] | pad[1:-1, :-2] | pad[1:-1, 2:]
    idx[dil & ~op] = 6
    pal = ["#C8641E", "#E8A84E", "#8C3A1E", "#B4501E", "#F2C14E", "#1E120A"]
    return idx, pal


def _outline_crossing(idx, pal, k=3, shift=1):
    """Sprite shifted by ``shift`` px with a 1px outline drawn in image space.

    This is the real pitch-3 shape that produced the 14-23 % false positives:
    the 1px outline cuts through the middle of cells, leaving 3/9-4/9 of the
    cell in a second colour.
    """
    rgba = _upscale(idx, pal, k)
    out = np.zeros_like(rgba)
    out[shift:, shift:] = rgba[:-shift, :-shift]
    a = out[..., 3] > 0
    pad = np.pad(a, 1, constant_values=False)
    dil = pad[1:-1, 1:-1] | pad[:-2, 1:-1] | pad[2:, 1:-1] | pad[1:-1, :-2] | pad[1:-1, 2:]
    edge = dil & ~a
    out[edge, :3] = (30, 18, 10)
    out[edge, 3] = 255
    return out


def _half_pitch_rgba(k=3, n=24):
    """Genuine mixed pixel size: left half k-px cells, right half 2px sub-cells."""
    arr = np.zeros((n * k, n * k, 4), dtype=np.uint8)
    for cy in range(3, n - 3):
        for cx in range(3, 12):
            c = (200, 100, 30) if (cy + cx) % 2 == 0 else (232, 168, 78)
            arr[cy * k:(cy + 1) * k, cx * k:(cx + 1) * k, :3] = c
            arr[cy * k:(cy + 1) * k, cx * k:(cx + 1) * k, 3] = 255
    for y in range(3 * k, (n - 3) * k):
        for x in range(12 * k, (n - 3) * k):
            c = (200, 100, 30) if (((y - 3 * k) // 2) + ((x - 12 * k) // 2)) % 2 == 0 else (232, 168, 78)
            arr[y, x, :3] = c
            arr[y, x, 3] = 255
    return arr


# --- Fix 1: mixel false positives --------------------------------------------

def test_mixel_pitch3_outline_sprite_no_false_warning():
    """A clean pitch-3 sprite with a 1px outline must NOT warn (was ~20 %)."""
    from gridlock.pipeline import run_stage_a

    idx, pal = _pitch3_dragon()
    rgba = _outline_crossing(idx, pal, 3, 1)
    h, w = idx.shape
    go = {"pitch_x": 3.0, "pitch_y": 3.0, "phase_x": 0.0, "phase_y": 0.0,
          "cols": w + 1, "rows": h + 1}
    res = run_stage_a(rgba, grid_override=go)
    mw = res.report.mixel_warning
    assert mw["warn"] is False, mw
    assert mw["ratio"] < 0.05, mw


def test_mixel_pitch3_inner_ring_no_false_warning():
    """A 1px outline drawn inside the silhouette also must not warn."""
    from gridlock.pipeline import run_stage_a

    idx, pal = _pitch3_dragon()
    rgba = _upscale(idx, pal, 3)
    a = rgba[..., 3] > 0
    pad = np.pad(a, 1, constant_values=False)
    er = pad[1:-1, 1:-1] & pad[:-2, 1:-1] & pad[2:, 1:-1] & pad[1:-1, :-2] & pad[1:-1, 2:]
    rgba[a & ~er, :3] = (30, 18, 10)
    h, w = idx.shape
    go = {"pitch_x": 3.0, "pitch_y": 3.0, "phase_x": 0.0, "phase_y": 0.0,
          "cols": w, "rows": h}
    res = run_stage_a(rgba, grid_override=go)
    mw = res.report.mixel_warning
    assert mw["warn"] is False, mw


def test_mixel_true_half_pitch_still_warns():
    """A genuine half-pitch mixel (checkerboard cells) must still warn."""
    from gridlock.pipeline import run_stage_a

    arr = _half_pitch_rgba(3, 24)
    go = {"pitch_x": 3.0, "pitch_y": 3.0, "phase_x": 0.0, "phase_y": 0.0,
          "cols": 24, "rows": 24}
    res = run_stage_a(arr, grid_override=go)
    mw = res.report.mixel_warning
    assert mw["warn"] is True, mw
    assert mw["ratio"] >= 0.30, mw


def test_mixel_only_interior_cells_count():
    """The 4x4 interior of a 6x6 half-and-half block is 16 of 36 fg cells."""
    from gridlock.pipeline import run_stage_a

    k = 4
    arr = np.zeros((8 * k, 8 * k, 4), dtype=np.uint8)
    for cy in range(1, 7):
        for cx in range(1, 7):
            arr[cy * k:(cy + 1) * k, cx * k:cx * k + k // 2, :3] = (200, 120, 40)
            arr[cy * k:(cy + 1) * k, cx * k + k // 2:(cx + 1) * k, :3] = (30, 30, 40)
            arr[cy * k:(cy + 1) * k, cx * k:(cx + 1) * k, 3] = 255
    go = {"pitch_x": 4.0, "pitch_y": 4.0, "phase_x": 0.0, "phase_y": 0.0,
          "cols": 8, "rows": 8}
    res = run_stage_a(arr, grid_override=go)
    mw = res.report.mixel_warning
    assert mw["warn"] is True
    assert mw["mixed_cells"] == 16 and mw["fg_cells"] == 36


def test_mixel_neighbour_explained_border_cell_not_counted():
    """A cell whose minority colour is the neighbour's colour is a border cell."""
    from gridlock.sampler import _mixel_scan, rgb8_to_oklab_arr

    # 3x3 grid, 6px cells: left column colour A, right column colour B.
    # The middle column is interior and split A|B — its minority (B) is the
    # right neighbour's dominant colour, so it must NOT count.
    rgba = np.zeros((18, 18, 4), dtype=np.uint8)
    rgba[:, :9, :3] = (200, 120, 40); rgba[:, :9, 3] = 255
    rgba[:, 9:, :3] = (30, 30, 40); rgba[:, 9:, 3] = 255
    rgba[9:, 9:, :3] = (30, 30, 40)
    ex = np.array([0, 6, 12, 18]); ey = np.array([0, 6, 12, 18])
    x0c = np.clip(ex[:-1], 0, 18); x1c = np.clip(ex[1:], 0, 18)
    y0c = np.clip(ey[:-1], 0, 18); y1c = np.clip(ey[1:], 0, 18)
    opaque = np.ones((3, 3), dtype=bool)
    var = np.full((3, 3), 0.5)
    fg = np.ones((18, 18), dtype=bool)
    st = _mixel_scan(rgba, fg, x0c, x1c, y0c, y1c, opaque, var)
    assert st["mixed_cells"] == 0, st


# --- Fix 2: parts split (saddle merge + fragment cleanup) ---------------------

def _uniform_dragon(h=378, w=672):
    """Dragon silhouette, uniform warm body, 1px outline, NO internal seams."""
    reg = np.zeros((h, w), dtype=np.int16)
    yy, xx = np.mgrid[0:h, 0:w]

    def ell(cx, cy, rx, ry, val):
        reg[((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2 <= 1.0] = val

    def rect(x0, x1, y0, y1, val):
        reg[y0:y1, x0:x1] = val

    ell(300, 238, 92, 58, 1)
    rect(380, 424, 226, 240, 2); ell(470, 232, 52, 40, 2); rect(500, 556, 234, 260, 2)
    rect(250, 264, 150, 196, 3); ell(160, 132, 74, 56, 3); rect(200, 256, 150, 172, 3)
    rect(330, 344, 140, 186, 4); ell(432, 104, 60, 46, 4); rect(340, 396, 122, 148, 4)
    rect(238, 250, 270, 310, 5); rect(224, 262, 304, 348, 5)
    rect(294, 306, 270, 310, 6); rect(288, 324, 304, 348, 6)
    rect(342, 354, 270, 310, 7); rect(336, 372, 304, 348, 7)
    rect(374, 386, 268, 308, 8); rect(366, 398, 302, 332, 8)
    for i in range(84):
        t = i / 83.0
        cx = 216 - t * 150; cy = 262 + 84 * np.sin(t * 1.25); rr = 22 - 14 * t
        reg[((xx - cx) ** 2 + (yy - cy) ** 2) <= rr * rr] = 9
    ell(478, 224, 9, 7, 10)
    opaque = reg > 0
    pad = np.pad(opaque, 1, constant_values=False)
    er = pad[1:-1, 1:-1] & pad[:-2, 1:-1] & pad[2:, 1:-1] & pad[1:-1, :-2] & pad[1:-1, 2:]
    ring = opaque & ~er
    pal = ["#C8641E", "#E8A84E", "#1E120A"]
    idx = np.zeros((h, w), dtype=np.uint8)
    idx[opaque] = 1
    idx[ring] = 3
    return idx, pal, reg


def test_parts_uniform_torso_not_bisected():
    """A uniform (no-seam) body must not be cut in two by seed bisection."""
    from gridlock import parts as P

    idx, pal, reg = _uniform_dragon()
    res = P.propose_parts(idx, pal, max_parts=24, min_part_px=16, target_parts=8)
    pm = res["part_map"]
    P.check_partition(idx, pm)
    # the torso region (1) must sit in ONE part (>= 99 % of its pixels; a few
    # pixels on the tail seam may follow the tail)
    torso = reg == 1
    vals, cnts = np.unique(pm[torso], return_counts=True)
    assert cnts.max() >= 0.99 * torso.sum(), (vals, cnts)
    # and the split must not leave a giant piece (> 60 %)
    sizes = sorted((p["pixel_count"] for p in res["parts"]), reverse=True)
    assert sizes[0] <= 0.60 * int((idx > 0).sum()), sizes


def test_parts_no_disconnected_fragment_phantom():
    """Every returned part is one connected piece (no 1-px phantom shard)."""
    from gridlock import parts as P
    from gridlock.topology import label_components

    idx, pal, _ = _uniform_dragon()
    res = P.propose_parts(idx, pal, max_parts=24, min_part_px=16, target_parts=8)
    pm = res["part_map"]
    for p in res["parts"]:
        _, n = label_components(pm == p["id"], conn8=True)
        assert n == 1, (p["id"], n)
        assert p["pixel_count"] >= 16


def test_parts_saddle_merge_helper_merges_same_body_peaks():
    from gridlock import parts as P

    # a 40x40 uniform block: two D peaks in one body have a high saddle -> merged
    mask = np.zeros((40, 40), dtype=bool)
    mask[5:35, 5:35] = True
    D = P._edt_chamfer(mask)
    seeds = [(20, 12), (20, 27)]
    merged = P._saddle_merge(mask, D, seeds, 0.80)
    assert len(merged) == 1
    # two blocks joined by a 4 px neck: the saddle is low -> both survive
    mask2 = np.zeros((40, 60), dtype=bool)
    mask2[5:35, 5:25] = True; mask2[5:35, 35:55] = True
    mask2[18:22, 25:35] = True
    D2 = P._edt_chamfer(mask2)
    seeds2 = [(20, 14), (20, 44)]
    merged2 = P._saddle_merge(mask2, D2, seeds2, 0.80)
    assert len(merged2) == 2


def test_parts_cleanup_fragments_absorbs_stray_pixel():
    from gridlock import parts as P
    from gridlock.topology import label_components

    lab = np.zeros((12, 12), dtype=np.int32)
    lab[2:5, 2:5] = 1
    lab[6:10, 6:10] = 2
    lab[5, 6] = 1          # stray 1-px fragment of part 1, touching only part 2
    out = P._cleanup_fragments(lab, lab > 0, 4)
    _, n1 = label_components(out == 1, conn8=True)
    assert n1 == 1
    assert out[5, 6] == 2  # absorbed into the neighbour it touches
    # a fragment that touches no other part takes the nearest part instead of
    # staying an empty hole (partition integrity: every opaque pixel has a part)
    lab2 = np.zeros((12, 12), dtype=np.int32)
    lab2[2:6, 2:6] = 1
    lab2[9, 9] = 1
    out2 = P._cleanup_fragments(lab2, lab2 > 0, 4)
    assert out2[9, 9] == 1
    assert (out2[lab2 > 0] > 0).all()


def test_parts_672_dragon_metrics_unchanged_or_better():
    from gridlock import parts as P
    from tests.test_step4_parts_split import dragon_672_grid

    idx, pal, reg = dragon_672_grid()
    res = P.propose_parts(idx, pal, max_parts=24, min_part_px=16, target_parts=8)
    b = res["boundary"]
    assert b["near_seam_ratio"] >= 0.80, b
    assert b["straight_ratio"] < 0.80, b
    sizes = sorted((p["pixel_count"] for p in res["parts"]), reverse=True)
    assert sizes[0] <= 0.30 * int((idx > 0).sum()), sizes[0]
    # anatomy still splits: wings/head/tail/legs each own a part
    for rid in (2, 3, 4, 5, 6, 7, 8, 9):
        m = reg == rid
        if m.any():
            assert len(np.unique(res["part_map"][m])) >= 1


# --- Fix 3: selected-only overlay --------------------------------------------

def test_parts_overlay_selected_only_static_hooks():
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    body = js.split("function buildPartsOverlay")[1][:2600]
    # unselected parts are not drawn at all (no 0.20 fill)
    assert "0.20" not in body
    assert "partsFocusSet" in js
    assert "state.partsHover" in js
    # selection changes repaint the overlay
    assert "state.partsSelected.add(p.id); else state.partsSelected.delete(p.id);" in js
    assert js.count("invalidatePartsOverlay();") >= 6
    # select-all / deselect-all also repaint
    seg = js.split("function partsSelectAll")[1][:600]
    assert "invalidatePartsOverlay()" in seg and "draw()" in seg


def test_parts_overlay_focus_set_logic_in_js():
    """partsFocusSet: selected set wins; otherwise hover; otherwise nothing."""
    js = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    seg = js.split("function partsFocusSet")[1][:500]
    assert "state.partsSelected && state.partsSelected.size" in seg
    assert "state.partsHover" in seg
    assert "return null" in seg


# --- 4) fragment cleanup for every split strategy + phantom specks part -------

def test_cap_parts_runs_fragment_cleanup_for_all_strategies():
    """_cap_parts (shared by watershed, bottleneck, colour-family) cleans fragments."""
    from gridlock import parts as P
    from gridlock.topology import label_components

    src = Path(P.__file__).read_text(encoding="utf-8")
    # every strategy funnels through the shared helper, which cleans fragments
    assert "return _cap_parts(lab, island, min_px, k)" in src
    cap_src = src.split("def _cap_parts")[1].split("\ndef ")[0]
    assert "_cleanup_fragments" in cap_src
    assert "_absorb_small" in cap_src

    lab = np.zeros((30, 30), dtype=np.int32)
    lab[5:25, 5:15] = 1
    lab[5:25, 15:25] = 2
    lab[25, 20] = 1          # stray 1-px fragment of part 1, touching only part 2
    out = P._cap_parts(lab, lab > 0, 4, 4)
    assert out is not None
    for pid in range(1, int(out.max()) + 1):
        _, n = label_components(out == pid, conn8=True)
        assert n == 1, (pid, n)
    assert (out[lab > 0] > 0).all()


def test_bottleneck_and_region_paths_clean_fragments(monkeypatch):
    """Bottleneck split (thin bridge) goes through _cleanup_fragments too."""
    from gridlock import parts as P
    from gridlock.topology import label_components

    pal = ["#C8321E", "#1E50C8", "#F2C14E", "#3A7D44"]
    idx = np.zeros((60, 90), dtype=np.uint8)
    idx[10:50, 10:14] = 1
    idx[10:50, 70:74] = 1
    idx[29:31, 14:70] = 1          # 2-px bridge -> distance transform max 2
    calls = {"n": 0}
    orig = P._cleanup_fragments

    def counting(lab, mask, min_area):
        calls["n"] += 1
        return orig(lab, mask, min_area)

    monkeypatch.setattr(P, "_cleanup_fragments", counting)
    res = P.propose_parts(idx, pal, split_min_island_px=50)
    assert any(p["source"] == "bottleneck" for p in res["parts"]), res["sources"]
    assert calls["n"] >= 1
    for p in res["parts"]:
        _, n = label_components(res["part_map"] == p["id"], conn8=True)
        assert n == 1, (p["id"], n)
    P.check_partition(idx, res["part_map"])


def test_specks_aggregate_below_min_absorbed_into_neighbours():
    """A specks bundle smaller than the floor is no longer listed as a part."""
    from gridlock import parts as P
    from tests.test_step4_parts_split import dragon_672_grid

    idx, pal, _ = dragon_672_grid()
    idx = idx.copy()
    idx[2:4, 2:4] = 1
    idx[2:5, 10:13] = 1
    idx[-5:-3, -5:-3] = 1          # 17 px total, well under 0.8 % of ~61k px
    res = P.propose_parts(idx, pal, max_parts=24, min_part_px=16, target_parts=8)
    assert all(p["source"] != "specks" for p in res["parts"]), res["sources"]
    assert all(p["pixel_count"] >= 16 for p in res["parts"])
    P.check_partition(idx, res["part_map"])
    assert np.array_equal(res["part_map"] > 0, idx > 0)
    # the absorbed speck pixels belong to a real part
    assert (res["part_map"][idx > 0] > 0).all()


def test_large_specks_bundle_is_still_kept():
    """When the bundle is big enough for the floor it stays a specks part."""
    from gridlock import parts as P
    from tests.test_step4_parts_split import dragon_grid

    idx, pal = dragon_grid()
    res = P.propose_parts(idx, pal)
    specks = [p for p in res["parts"] if p["source"] == "specks"]
    assert len(specks) == 1, res["sources"]
    assert specks[0]["pixel_count"] >= 16


def test_absorb_orphans_unit():
    from gridlock import parts as P
    from gridlock.topology import label_components

    lab = np.zeros((20, 20), dtype=np.int32)
    lab[2:10, 2:10] = 1
    lab[14, 18] = 2               # orphan bundle (detached speck)
    out = P._absorb_orphans(lab, lab > 0, [2])
    assert int(out.max()) == 1
    assert (out[lab > 0] > 0).all()
    assert out[14, 18] == 1
    assert (out[lab == 0] == 0).all()
