"""Step 1 — ComfyUI custom node tests (branch ``test/comfyui-node``).

Covers the thin adapter in ``gridlock/comfyui/nodes.py`` and the root
``__init__.py`` entry point:

* Node A ``GridLockNormalize`` — single frame (B=1) and multi-frame (B=2) in
  ``auto`` / ``snap`` / ``pixelize``, ``bg_remove=auto|off``, ``manual_pitch``,
  ``lock_batch_palette=True/False``, ``max_colors`` cap = core palette cap (64),
  mismatched-dimension padding anchored TOP-LEFT, MASK polarity
  (1.0 transparent index 0, 0.0 opaque), info_json keys.
* Node B ``GridLockSaveAssets`` — saved PNG is ``mode == "P"`` with tRNS index 0,
  valid ``.gpl``, valid Sheet ZIP, path-traversal rejection, ``IS_CHANGED`` is
  NaN, repeated saves increment the counter without overwriting.
* Root ``__init__.py`` imports without torch / folder_paths and exposes the
  mappings.
* torch-optional bridge: accepts numpy and returns numpy when torch is absent.
"""

from __future__ import annotations

import io
import json
import sys
import zipfile
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


# --- helpers -----------------------------------------------------------------

def _sprite_float(cols=16, rows=16, k=4, bg=(30, 120, 220), alpha=True):
    """ComfyUI IMAGE ``(H, W, 3)`` float32 of a clean 4px-cell sprite."""
    cells = np.zeros((rows, cols, 4), dtype=np.uint8)
    cells[..., :3] = bg
    cells[..., 3] = 255
    cells[2:rows - 2, 2:cols - 2, :3] = (245, 245, 245)
    cells[4:8, 4:8, :3] = (230, 140, 20)
    cells[9:13, 9:13, :3] = (40, 90, 200)
    rgba = np.repeat(np.repeat(cells, k, axis=0), k, axis=1)
    arr = rgba[..., :3].astype(np.float32) / 255.0 if alpha else \
        (cells[..., :3].astype(np.float32) / 255.0)
    if not alpha:
        arr = np.repeat(np.repeat(arr, k, axis=0), k, axis=1)
    return arr


def _sprite_rgba_float(cols=16, rows=16, k=4, bg=(30, 120, 220), transparent_border=False):
    """``(H, W, 4)`` float32; optional transparent 1-cell border (alpha 0)."""
    cells = np.zeros((rows, cols, 4), dtype=np.uint8)
    cells[..., :3] = bg
    cells[..., 3] = 255
    cells[2:rows - 2, 2:cols - 2, :3] = (245, 245, 245)
    cells[4:8, 4:8, :3] = (230, 140, 20)
    cells[9:13, 9:13, :3] = (40, 90, 200)
    if transparent_border:
        cells[0, :, 3] = 0
        cells[-1, :, 3] = 0
        cells[:, 0, 3] = 0
        cells[:, -1, 3] = 0
    rgba = np.repeat(np.repeat(cells, k, axis=0), k, axis=1)
    return rgba.astype(np.float32) / 255.0


def _norm():
    from gridlock.comfyui.nodes import GridLockNormalize

    return GridLockNormalize()


def _saver():
    from gridlock.comfyui.nodes import GridLockSaveAssets

    return GridLockSaveAssets()


# --- Node A: basics ----------------------------------------------------------

def test_normalize_single_frame_auto_snap():
    img = _sprite_rgba_float()[None, ...]
    out_img, mask, bundle, info_json = _norm().normalize(img, mode="auto")
    info = json.loads(info_json)
    assert out_img.shape == (1, 16, 16, 3)
    assert out_img.dtype == np.float32
    assert mask.shape == (1, 16, 16)
    assert info["mode_used"] == "snap"
    assert info["resolution_1x"] == [16, 16]
    assert info["frame_count"] == 1
    assert info["pad_anchor"] == "none"
    assert info["max_colors_cap"] == 64
    assert bundle["gridlock_bundle"] is True
    f = bundle["frames"][0]
    assert f["image"].mode == "P"
    assert f["image"].size == (16, 16)
    assert f["image"].info.get("transparency") == 0
    assert len(f["palette_hex"]) == info["palette_count"]
    assert "<svg" not in f["gpl"] and f["gpl"].startswith("GIMP Palette")
    assert 0.0 <= info["transparent_ratio"] <= 1.0
    assert info["elapsed_ms"] >= 0


def test_normalize_mask_polarity_and_rgb_transparent_black():
    img = _sprite_rgba_float(transparent_border=True)[None, ...]
    out_img, mask, bundle, _ = _norm().normalize(img, mode="snap", bg_remove="auto")
    idx = bundle["frames"][0]["idx"]
    # transparent cells: mask 1.0, RGB 0
    tr = idx == 0
    assert tr.any()
    assert np.all(mask[0][tr] == 1.0)
    assert np.all(out_img[0][tr] == 0.0)
    # opaque cells: mask 0.0
    assert np.all(mask[0][~tr] == 0.0)
    assert np.all(out_img[0][~tr].sum(axis=-1) > 0)


def test_normalize_snap_pixelize_modes_and_auto_switch():
    small = _sprite_rgba_float()[None, ...]
    _, _, b_snap, i_snap = _norm().normalize(small, mode="snap")
    assert json.loads(i_snap)["mode_used"] == "snap"
    _, _, b_pz, i_pz = _norm().normalize(small, mode="pixelize", pixelize_size=8)
    info_pz = json.loads(i_pz)
    assert info_pz["mode_used"] == "pixelize"
    assert b_pz["frames"][0]["image"].size == (8, 8)

    # > 1024 px: auto switches to pixelize with the target size
    big = np.zeros((1, 1152, 1152, 3), dtype=np.float32)
    big[:, :, :, :] = 0.2
    tiny = _sprite_float(8, 8, 8)  # 64 px, tile up
    big[0, :1152, :1152] = np.tile(tiny, (18, 18, 1))
    _, _, b_big, i_big = _norm().normalize(big, mode="auto", pixelize_size=32)
    info_big = json.loads(i_big)
    assert info_big["mode_used"] == "pixelize"
    assert max(b_big["frames"][0]["image"].size) <= 32


def test_normalize_bg_remove_off_keeps_solid_background():
    img = _sprite_rgba_float()[None, ...]  # opaque solid background
    _, _, b_auto, i_auto = _norm().normalize(img, mode="snap", bg_remove="auto")
    _, _, b_off, i_off = _norm().normalize(img, mode="snap", bg_remove="off")
    assert b_off["frames"][0]["bg_mode"] == "off"
    assert json.loads(i_off)["transparent_ratio"] == 0.0
    assert (b_off["frames"][0]["idx"] == 0).sum() == 0
    # auto mode detects the solid background and leaves transparent cells
    assert json.loads(i_auto)["transparent_ratio"] > 0.0
    assert b_auto["frames"][0]["bg_mode"] != "off"


def test_normalize_manual_pitch():
    img = _sprite_rgba_float()[None, ...]  # 16x16 cells at pitch 4
    _, _, b, i = _norm().normalize(img, mode="snap", manual_pitch=4.0)
    info = json.loads(i)
    assert info["pitch"] == [4.0, 4.0]
    assert info["resolution_1x"] == [16, 16]
    assert b["frames"][0]["pitch"] == [4.0, 4.0]
    # manual pitch on a >1024 px image still uses the Snap path (no auto switch)
    with pytest.raises(ValueError):
        _norm().normalize(img, manual_pitch=0.5)
    with pytest.raises(ValueError):
        _norm().normalize(img, manual_pitch=65.0)


def test_normalize_max_colors_cap_matches_core_palette_cap():
    from gridlock.comfyui.nodes import MAX_COLORS_CAP
    from gridlock.schemas import DEFAULT_PARAMS

    assert MAX_COLORS_CAP == DEFAULT_PARAMS["palette_max"] == 64
    schema = _norm().INPUT_TYPES()["required"]["max_colors"]
    assert schema[1]["min"] == 0 and schema[1]["max"] == 64
    assert schema[1]["max"] != 256

    img = _sprite_rgba_float()[None, ...]
    _, _, b, i = _norm().normalize(img, mode="snap", max_colors=2)
    assert len(b["frames"][0]["palette_hex"]) <= 2
    assert json.loads(i)["palette_count"] <= 2
    for bad in (-1, 65, 256):
        with pytest.raises(ValueError):
            _norm().normalize(img, max_colors=bad)


def test_normalize_rejects_bad_inputs():
    img = _sprite_rgba_float()[None, ...]
    with pytest.raises(ValueError):
        _norm().normalize(np.zeros((4, 4), dtype=np.float32))          # 2-D
    with pytest.raises(ValueError):
        _norm().normalize(np.zeros((1, 4, 4, 5), dtype=np.float32))    # 5 channels
    with pytest.raises(ValueError):
        _norm().normalize(img, mode="bogus")
    with pytest.raises(ValueError):
        _norm().normalize(img, bg_remove="bogus")
    with pytest.raises(ValueError):
        _norm().normalize(img, pixelize_size=1)


# --- Node A: multi-frame ------------------------------------------------------

def test_normalize_batch_locks_shared_palette_and_builds_sheet():
    f1 = _sprite_rgba_float(16, 16, 4, bg=(30, 120, 220))[None, ...]
    f2 = _sprite_rgba_float(16, 16, 4, bg=(200, 60, 60))[None, ...]
    batch = np.concatenate([f1, f2], axis=0)
    out_img, mask, bundle, info_json = _norm().normalize(
        batch, mode="snap", lock_batch_palette=True)
    info = json.loads(info_json)
    assert info["frame_count"] == 2
    assert isinstance(info["palette_count"], list) and len(info["palette_count"]) == 2
    assert info["palette_count"][0] == info["palette_count"][1]
    assert bundle["palette_shared"] is True
    assert bundle["frames"][0]["palette_hex"] == bundle["frames"][1]["palette_hex"]
    assert out_img.shape == (2, 16, 16, 3)
    sheet = bundle["sheet"]
    assert sheet is not None
    assert sheet["sheet_png"].startswith(b"\x89PNG")
    js = json.loads(sheet["sheet_json"].decode("utf-8"))
    assert len(js["frames"]) == 2 and js["meta"]["app"] == "GridLock"
    assert sheet["palette_gpl"].decode("utf-8").startswith("GIMP Palette")


def test_normalize_batch_independent_palettes_when_unlocked():
    f1 = _sprite_rgba_float(16, 16, 4, bg=(30, 120, 220))[None, ...]
    f2 = _sprite_rgba_float(16, 16, 4, bg=(200, 60, 60))[None, ...]
    batch = np.concatenate([f1, f2], axis=0)
    _, _, bundle, info_json = _norm().normalize(
        batch, mode="snap", lock_batch_palette=False)
    assert bundle["palette_shared"] is False
    assert bundle["sheet"] is None
    assert json.loads(info_json)["frame_count"] == 2
    # per-frame palettes may differ; both frames valid P images
    for f in bundle["frames"]:
        assert f["image"].mode == "P"


def test_normalize_batch_padding_is_top_left_and_transparent():
    # same 64x64 source pixels, different detected 1x grids:
    # frame 0: 16x16 cells at k=4 -> 16x16 ; frame 1: 8x8 cells at k=8 -> 8x8
    f0 = _sprite_rgba_float(16, 16, 4)[None, ...]
    f1 = _sprite_rgba_float(8, 8, 8, bg=(200, 60, 60))[None, ...]
    assert f0.shape == f1.shape == (1, 64, 64, 4)
    batch = np.concatenate([f0, f1], axis=0)   # same source px, different 1x dims
    out_img, mask, bundle, info_json = _norm().normalize(
        batch, mode="snap", lock_batch_palette=False)
    info = json.loads(info_json)
    assert info["pad_anchor"] == "top-left"
    assert out_img.shape == (2, 16, 16, 3) and mask.shape == (2, 16, 16)
    f1_idx = bundle["frames"][1]["idx"]
    h1, w1 = f1_idx.shape
    assert (h1, w1) == (4, 4) and (h1, w1) != (16, 16)   # really mismatched
    assert bundle["frames"][1]["image"].size == (w1, h1)
    # top-left anchored: padded region (below / right of w1 x h1) is mask 1.0, rgb 0
    assert np.all(mask[1, h1:, :] == 1.0)
    assert np.all(mask[1, :, w1:] == 1.0)
    assert np.all(out_img[1, h1:, :] == 0.0)
    assert np.all(out_img[1, :, w1:] == 0.0)
    # the w1 x h1 content matches the unpadded frame exactly (no shift)
    exp = np.zeros((h1, w1, 3), dtype=np.float32)
    pal = np.asarray(bundle["frames"][1]["palette_rgb"], dtype=np.uint8)
    m = f1_idx > 0
    exp[m] = pal[f1_idx[m] - 1].astype(np.float32) / 255.0
    assert np.allclose(out_img[1, :h1, :w1], exp)
    assert np.array_equal(mask[1, :h1, :w1], (f1_idx == 0).astype(np.float32))
    # frame 0 (the larger one) fills the 16x16 canvas exactly
    assert bundle["frames"][0]["image"].size == (16, 16)


# --- Node B: saving -----------------------------------------------------------

def test_save_assets_png_gpl_and_palette_mode():
    from PIL import Image

    out_img, mask, bundle, _ = _norm().normalize(_sprite_rgba_float()[None, ...], mode="snap")
    with pytest.MonkeyPatch.context() as mp:
        pass
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        out = _saver().save(bundle, filename_prefix="gridlock", output_dir=td)
        saved = out["result"][0].splitlines()
        assert len(saved) == 2
        png = Path(saved[0]); gpl = Path(saved[1])
        assert png.name == "gridlock_00001_.png"
        assert gpl.name == "gridlock_00001_.gpl"
        im = Image.open(png); im.load()
        assert im.mode == "P"
        assert im.info.get("transparency") == 0
        # raw tRNS chunk must be a single index-0 byte (0x00)
        raw = png.read_bytes()
        idx = raw.find(b"tRNS")
        assert idx > 0
        chunk_len = int.from_bytes(raw[idx - 4:idx], "big")
        assert chunk_len == 1
        assert raw[idx + 4:idx + 5] == b"\x00"
        # the 1x PNG (not an upscale) keeps the 1x dimensions
        assert im.size == (16, 16)
        text = gpl.read_text(encoding="utf-8")
        assert text.startswith("GIMP Palette")
        lines = [ln for ln in text.splitlines() if "\t" in ln]
        assert len(lines) == len(bundle["frames"][0]["palette_hex"]) + 1
        assert "index 0 is transparent" in text
        assert out["ui"]["images"] == [
            {"filename": "gridlock_00001_.png", "subfolder": "", "type": "output"}]


def test_save_assets_sheet_zip_and_batch_names():
    f1 = _sprite_rgba_float(16, 16, 4)[None, ...]
    f2 = _sprite_rgba_float(16, 16, 4, bg=(200, 60, 60))[None, ...]
    _, _, bundle, _ = _norm().normalize(np.concatenate([f1, f2]), mode="snap")
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        out = _saver().save(bundle, filename_prefix="hero", output_dir=td,
                            export_sheet_zip=True)
        saved = [Path(p) for p in out["result"][0].splitlines()]
        names = [p.name for p in saved]
        assert names == ["hero_00001_f00_.png", "hero_00001_f01_.png",
                         "hero_00001_.gpl", "hero_00001_sheet.zip"]
        with zipfile.ZipFile(saved[-1]) as zf:
            assert sorted(zf.namelist()) == ["palette.gpl", "sheet.json", "sheet.png"]
            assert zf.read("sheet.png").startswith(b"\x89PNG")
            js = json.loads(zf.read("sheet.json").decode("utf-8"))
            assert len(js["frames"]) == 2
        assert len(out["ui"]["images"]) == 2
        assert out["ui"]["images"][1]["filename"] == "hero_00001_f01_.png"


def test_save_assets_parallel_palettes_write_per_frame_gpl():
    f1 = _sprite_rgba_float(16, 16, 4)[None, ...]
    f2 = _sprite_rgba_float(16, 16, 4, bg=(200, 60, 60))[None, ...]
    _, _, bundle, _ = _norm().normalize(np.concatenate([f1, f2]), mode="snap",
                                        lock_batch_palette=False)
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        out = _saver().save(bundle, filename_prefix="solo", output_dir=td,
                            export_png=False, export_sheet_zip=True)
        names = [Path(p).name for p in out["result"][0].splitlines()]
        assert names == ["solo_00001_f00_.gpl", "solo_00001_f01_.gpl"]  # no sheet
        assert out["ui"]["images"] == []


def test_save_assets_path_traversal_rejected():
    _, _, bundle, _ = _norm().normalize(_sprite_rgba_float()[None, ...], mode="snap")
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        for bad in ("../escape", "sub/../../escape", "/abs/path", "C:/win/path",
                    "a/./b", ".."):
            with pytest.raises(ValueError):
                _saver().save(bundle, filename_prefix=bad, output_dir=str(root / "out"))
        assert not (root / "escape_00001_.png").exists()
        assert not (root / "out" / "escape_00001_.png").exists()
        # a safe subfolder INSIDE the output dir is allowed
        out = _saver().save(bundle, filename_prefix="sub/dir/spr", output_dir=str(root / "out"))
        p = Path(out["result"][0].splitlines()[0])
        assert p.parent == (root / "out" / "sub" / "dir").resolve()
        assert out["ui"]["images"][0]["subfolder"] == "sub/dir"


def test_save_assets_is_changed_is_nan_and_repeated_save_increments():
    import math

    from gridlock.comfyui.nodes import GridLockSaveAssets

    nan = GridLockSaveAssets.IS_CHANGED(gridlock_bundle={}, filename_prefix="x")
    assert math.isnan(nan)
    # instance call goes through the classmethod too
    assert math.isnan(_saver().IS_CHANGED(gridlock_bundle={}))

    _, _, bundle, _ = _norm().normalize(_sprite_rgba_float()[None, ...], mode="snap")
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        p1 = _saver().save(bundle, filename_prefix="dup", output_dir=td)["result"][0].splitlines()[0]
        p2 = _saver().save(bundle, filename_prefix="dup", output_dir=td)["result"][0].splitlines()[0]
        p3 = _saver().save(bundle, filename_prefix="dup", output_dir=td)["result"][0].splitlines()[0]
        assert Path(p1).name == "dup_00001_.png"
        assert Path(p2).name == "dup_00002_.png"
        assert Path(p3).name == "dup_00003_.png"
        assert len({p1, p2, p3}) == 3
        assert all(Path(p).exists() for p in (p1, p2, p3))
        # a deleted file is re-created at the NEXT counter (never overwritten)
        Path(p1).unlink()
        p4 = _saver().save(bundle, filename_prefix="dup", output_dir=td)["result"][0].splitlines()[0]
        assert Path(p4).name == "dup_00004_.png"
        assert not Path(p1).exists()


def test_save_assets_rejects_non_bundle_and_honours_env_dir(monkeypatch):
    import tempfile

    with pytest.raises(ValueError):
        _saver().save({"not": "a bundle"}, output_dir="/tmp")

    _, _, bundle, _ = _norm().normalize(_sprite_rgba_float()[None, ...], mode="snap")
    with tempfile.TemporaryDirectory() as td:
        monkeypatch.setenv("GRIDLOCK_COMFYUI_OUTPUT_DIR", td)
        out = _saver().save(bundle, filename_prefix="envout")
        p = Path(out["result"][0].splitlines()[0])
        assert p.parent == Path(td).resolve()
        assert p.exists()


# --- root __init__.py / torch-optional bridge ---------------------------------

def test_root_init_exposes_mappings_without_torch_or_folder_paths(monkeypatch):
    import importlib.util

    monkeypatch.setitem(sys.modules, "torch", None)
    monkeypatch.setitem(sys.modules, "folder_paths", None)
    spec = importlib.util.spec_from_file_location("comfy_node_entry_test", ROOT / "__init__.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod._IMPORT_ERROR is None
    assert set(mod.NODE_CLASS_MAPPINGS) == {"GridLockNormalize", "GridLockSaveAssets"}
    assert mod.NODE_DISPLAY_NAME_MAPPINGS == {
        "GridLockNormalize": "GridLock Normalize",
        "GridLockSaveAssets": "GridLock Save Assets",
    }
    cls = mod.NODE_CLASS_MAPPINGS["GridLockNormalize"]
    assert cls.CATEGORY == "GridLock"
    assert mod.NODE_CLASS_MAPPINGS["GridLockSaveAssets"].OUTPUT_NODE is True


def test_root_init_imported_under_own_name_gridlock(monkeypatch):
    """If the clone folder is named ``gridlock`` ComfyUI imports the root file as
    the module ``gridlock``; the loader must still find the real package."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("gridlock", ROOT / "__init__.py")
    mod = importlib.util.module_from_spec(spec)
    saved = sys.modules.get("gridlock")
    sys.modules["gridlock"] = mod
    try:
        spec.loader.exec_module(mod)
        assert mod._IMPORT_ERROR is None, mod._IMPORT_ERROR
        assert set(mod.NODE_CLASS_MAPPINGS) == {"GridLockNormalize", "GridLockSaveAssets"}
    finally:
        if saved is not None:
            sys.modules["gridlock"] = saved
        else:
            sys.modules.pop("gridlock", None)


def test_nodes_return_numpy_when_torch_absent(monkeypatch):
    monkeypatch.setitem(sys.modules, "torch", None)
    out_img, mask, _, _ = _norm().normalize(_sprite_rgba_float()[None, ...], mode="snap")
    assert isinstance(out_img, np.ndarray) and isinstance(mask, np.ndarray)
    # and accepts a duck-typed torch-like object (detach().cpu().numpy())
    class FakeTensor:
        def __init__(self, a): self._a = a
        def detach(self): return self
        def cpu(self): return self
        def numpy(self): return self._a

    _, _, _, info = _norm().normalize(FakeTensor(_sprite_rgba_float()[None, ...]), mode="snap")
    assert json.loads(info)["frame_count"] == 1


def test_input_types_shape():
    it = _norm().INPUT_TYPES()
    ni = it["required"]
    assert list(ni) == ["image", "mode", "pixelize_size", "max_colors", "bg_remove",
                        "manual_pitch", "lock_batch_palette",
                        "bg_model", "bg_tolerance", "remove_corner_watermark",
                        "remove_enclosed_holes", "remove_specks_max_px",
                        "speck_mode", "speck_min_gap_px", "remove_shadows",
                        "alpha_cutoff"]
    assert list(it["optional"]) == ["mask"]
    assert ni["bg_model"][0] == ["corner", "gradient"] and ni["bg_model"][1]["default"] == "corner"
    assert ni["bg_tolerance"][1]["default"] == 0.06
    assert ni["remove_corner_watermark"][1]["default"] is False
    assert ni["remove_enclosed_holes"][1]["default"] is False
    assert ni["remove_specks_max_px"][1]["default"] == 0
    assert ni["speck_mode"][0] == ["bg_like", "isolated", "all_small"]
    assert ni["speck_mode"][1]["default"] == "isolated"
    assert ni["speck_min_gap_px"][1]["default"] == 4
    assert ni["remove_shadows"][1]["default"] is False
    assert ni["alpha_cutoff"][1]["default"] == 200
    assert ni["mode"][0] == ["auto", "snap", "pixelize"]
    assert ni["bg_remove"][0] == ["auto", "off"]
    assert ni["manual_pitch"][1]["max"] == 64.0
    assert ni["pixelize_size"][1]["min"] == 8 and ni["pixelize_size"][1]["max"] == 512
    si = _saver().INPUT_TYPES()["required"]
    assert list(si) == ["gridlock_bundle", "filename_prefix", "export_png",
                        "export_gpl", "export_sheet_zip"]
    from gridlock.comfyui.nodes import GridLockNormalize, GridLockSaveAssets

    assert GridLockNormalize.RETURN_TYPES == ("IMAGE", "MASK", "GRIDLOCK_BUNDLE", "STRING")
    assert GridLockNormalize.RETURN_NAMES == ("image", "mask", "gridlock_bundle", "info_json")
    assert GridLockSaveAssets.RETURN_TYPES == ("STRING",)
    assert GridLockSaveAssets.RETURN_NAMES == ("saved_paths",)


def test_example_workflow_json_is_valid_and_wired():
    p = ROOT / "examples" / "comfyui_gridlock_workflow.json"
    wf = json.loads(p.read_text(encoding="utf-8"))
    types = [n["type"] for n in wf["nodes"]]
    assert "LoadImage" in types and "GridLockNormalize" in types and "GridLockSaveAssets" in types
    by_id = {n["id"]: n for n in wf["nodes"]}
    links = {l[0]: l for l in wf["links"]}
    # link 1: LoadImage.IMAGE -> GridLockNormalize.image ; link 3: bundle -> saver
    assert links[1][1] == by_id[1]["id"] and links[1][3] == by_id[2]["id"]
    assert links[3][2] == 2 and links[3][3] == by_id[3]["id"]
    saver = next(n for n in wf["nodes"] if n["type"] == "GridLockSaveAssets")
    assert saver["inputs"][0]["type"] == "GRIDLOCK_BUNDLE"
    # LoadImage.MASK -> GridLockNormalize.mask (alpha travels as MASK)
    mask_links = [l for l in wf["links"] if l[5] == "MASK"]
    assert len(mask_links) == 1
    ml = mask_links[0]
    assert ml[1] == by_id[1]["id"] and ml[2] == 1      # LoadImage output slot 1 = MASK
    assert ml[3] == by_id[2]["id"] and ml[4] == 1      # GridLockNormalize input slot 1 = mask
    gl = by_id[2]
    assert gl["inputs"][1]["name"] == "mask" and gl["inputs"][1]["link"] == ml[0]
    assert by_id[1]["outputs"][1]["name"] == "MASK" and by_id[1]["outputs"][1]["links"] == [ml[0]]
    # widget count matches INPUT_TYPES required widgets
    from gridlock.comfyui.nodes import GridLockNormalize
    it = GridLockNormalize.INPUT_TYPES()["required"]
    widgets = [k for k, v in it.items() if v[0] in ("INT", "FLOAT", "BOOLEAN") or isinstance(v[0], list)]
    assert len(gl["widgets_values"]) == len(widgets), (gl["widgets_values"], widgets)
    assert gl["widgets_values"][widgets.index("alpha_cutoff")] == 200


def test_smoke_script_runs_end_to_end(tmp_path):
    import subprocess

    from PIL import Image

    def _save(path, bg):
        a = _sprite_rgba_float(16, 16, 4, bg=bg)
        Image.fromarray((a[..., :3] * 255).astype(np.uint8), "RGB").save(path)

    p1, p2 = tmp_path / "a.png", tmp_path / "b.png"
    _save(p1, (30, 120, 220)); _save(p2, (200, 60, 60))
    out = tmp_path / "out"
    r = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "smoke_comfyui_node.py"),
         str(p1), str(p2), "--out", str(out), "--sheet-zip"],
        capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stderr
    assert '"frame_count": 2' in r.stdout
    assert "mode=P" in r.stdout
    names = sorted(p.name for p in out.iterdir())
    assert len(names) == 4
    assert any(n.endswith("_sheet.zip") for n in names)
