"""GridLock ComfyUI nodes — thin adapters that call the GridLock core directly.

Node A ``GridLockNormalize``: ComfyUI ``IMAGE`` (``(B, H, W, 3|4)`` float in
``[0, 1]``) → true ``1×`` indexed pixel art.  Every numerical step is the
existing core: ``step_a0`` (A0), ``run_stage_a`` (A1..A5), ``encode_indexed_png``
(Indexed PNG with ``tRNS = 0``), ``pack_frames`` / ``build_sheet_json`` /
``_gpl_text`` / ``build_export_zip`` (Stage B sheet artifacts).  There is no
second implementation of the algorithm in this package.

Node B ``GridLockSaveAssets`` (``OUTPUT_NODE = True``): writes the bundle's
true ``1×`` ``mode=P`` PNGs, ``.gpl`` palette(s) and (optional) Sheet ZIP into
the ComfyUI output directory.

Transparency: ``alpha_cutoff`` (default ``200``; ``0`` = off) treats pixels
with ``alpha < alpha_cutoff`` (0..254) as transparent before A0/A2 — this is
how semi-transparent ground shadows baked into an RGBA cutout are dropped while
opaque (``alpha == 255``) body pixels stay untouched.  Output is always 1-bit
transparency (``mode=P`` with ``tRNS = 0``), so soft/glass alpha was never
preserved in the 1x sprite anyway.

Cleanup toggles (all optional; defaults chosen to avoid false deletions):
``alpha_cutoff=200`` drops semi-transparent (alpha < 200) shadow/ghost pixels
on RGBA inputs (0 = off); ``remove_corner_watermark=False`` (heuristic);
``remove_enclosed_holes=False`` (heuristic; needed for opaque RGB inputs);
``remove_shadows=False`` (opaque RGB contact shadow; RGBA inputs use
``alpha_cutoff``); ``remove_specks_max_px=0`` (off; ``speck_mode="isolated"``,
``speck_min_gap_px=4``).

``torch`` and ComfyUI's ``folder_paths`` are optional: the IMAGE bridge accepts
``torch.Tensor`` or ``numpy.ndarray`` and returns ``torch.Tensor`` only when
``torch`` can be imported (otherwise ``numpy.ndarray``), and ``folder_paths`` is
looked up lazily when a save runs.
"""

from __future__ import annotations

import io
import json
import math
import os
import re
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from ..cancel import BudgetExceeded, resolve_upload_mode, snap_time_budget
from ..filename_safety import _win_safe_component, sanitize_filename
from ..pipeline import run_stage_a
from ..png_io import encode_indexed_png
from ..preprocess import (A0Result, ALPHA_TRANSPARENT, SPECK_MODES,
                          _detect_corner_watermark, bg_distance_map,
                          remove_contact_shadows,
                          detect_corner_watermark_scaled, dilate_corner_watermark,
                          enclosed_bg_hole_mask, remove_stray_specks,
                          step_a0, step_a0_gradient)
from ..schemas import DEFAULT_PARAMS
from ..stage_b import pack_frames

#: Core palette upper bound.  The spec's parameter registry declares
#: ``DEFAULT_PARAMS["palette_max"] = 64`` and the studio/server palette
#: endpoints reject ``len(palette_hex) > 64`` (and ``parse_palette_file`` warns
#: above 64), so 64 is the real core cap.  The PNG encoder's hard limit is
#: 255 opaque colours because index 0 is the transparent slot (256 PLTE
#: entries in total); ``max_colors`` is clamped to this cap, never to 256.
MAX_COLORS_CAP = int(DEFAULT_PARAMS["palette_max"])

#: ComfyUI standard node category.
CATEGORY = "GridLock"

_IMAGE_MODES = ("auto", "snap", "pixelize")
_BG_REMOVE_MODES = ("auto", "off")
_BG_MODELS = ("corner", "gradient")
_SPECK_MODES = SPECK_MODES


# --- torch-optional tensor bridge -------------------------------------------

def _to_numpy_image(image: Any) -> np.ndarray:
    """Accept a ComfyUI IMAGE as ``torch.Tensor`` or ``numpy.ndarray``.

    Returns ``(B, H, W, C)`` float32, ``C`` in ``(3, 4)``.
    """
    if image is None:
        raise ValueError("image is required")
    if hasattr(image, "detach") and hasattr(image, "numpy"):
        try:
            image = image.detach().cpu().numpy()
        except Exception:  # noqa: BLE001 - not a torch tensor after all
            pass
    arr = np.asarray(image)
    if arr.ndim == 3:
        arr = arr[None, ...]
    if arr.ndim != 4 or arr.shape[-1] not in (3, 4):
        raise ValueError(f"IMAGE must be (B, H, W, 3|4), got shape {tuple(arr.shape)}")
    if arr.dtype != np.float32:
        arr = arr.astype(np.float32)
    return arr


def _to_numpy_mask(mask: Any) -> np.ndarray:
    """Accept a ComfyUI MASK as ``torch.Tensor`` or ``numpy.ndarray``.

    Returns ``(B, H, W)`` float32 in ``[0, 1]`` (1 = masked = transparent).
    """
    if mask is None:
        raise ValueError("mask is None")
    if hasattr(mask, "detach") and hasattr(mask, "numpy"):
        try:
            mask = mask.detach().cpu().numpy()
        except Exception:  # noqa: BLE001 - not a torch tensor after all
            pass
    arr = np.asarray(mask, dtype=np.float32)
    if arr.ndim == 2:
        arr = arr[None, ...]
    elif arr.ndim == 4 and arr.shape[-1] == 1:
        arr = arr[..., 0]
    if arr.ndim != 3:
        raise ValueError(f"MASK must be (B, H, W), got shape {tuple(np.asarray(mask).shape)}")
    return arr


def _to_image_output(arr: np.ndarray) -> Any:
    """Return ``torch.Tensor`` when torch is importable, else ``np.ndarray``."""
    try:
        import torch  # type: ignore
    except Exception:  # noqa: BLE001 - torch is optional
        return arr
    return torch.from_numpy(np.ascontiguousarray(arr))


def _frame_to_rgba(frame: np.ndarray,
                   mask_frame: np.ndarray | None = None) -> tuple[np.ndarray, str]:
    """``(H, W, 3|4)`` float [0, 1] → straight-alpha RGBA uint8 + alpha source.

    ``alpha_source`` is ``"image"`` when the frame already has an alpha
    channel, ``"mask"`` when the optional MASK input supplied it
    (``alpha = 255 × (1 − mask)``; a 4-channel frame keeps its own alpha),
    and ``"none"`` when neither was given (opaque).
    """
    x = np.clip(frame.astype(np.float64), 0.0, 1.0)
    rgb = (x[..., :3] * 255.0 + 0.5).astype(np.uint8)
    rgba = np.empty(rgb.shape[:2] + (4,), dtype=np.uint8)
    rgba[..., :3] = rgb
    if frame.shape[-1] == 4:
        rgba[..., 3] = (np.clip(x[..., 3], 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)
        src = "image"
    elif mask_frame is not None:
        m = np.clip(mask_frame.astype(np.float64), 0.0, 1.0)
        rgba[..., 3] = (255.0 * (1.0 - m) + 0.5).astype(np.uint8)
        src = "mask"
    else:
        rgba[..., 3] = 255
        src = "none"
    return rgba, src


def _idx_to_rgb(idx: np.ndarray, palette_rgb: list[tuple[int, int, int]]) -> np.ndarray:
    """Index grid (0 = transparent) → RGB uint8; transparent cells are (0, 0, 0)."""
    rgb = np.zeros(idx.shape + (3,), dtype=np.uint8)
    if palette_rgb:
        pal = np.asarray(palette_rgb, dtype=np.uint8)
        m = idx > 0
        rgb[m] = pal[idx[m] - 1]
    return rgb


# --- A0 / mode preparation (mirrors the Studio path) ------------------------

def _prepare_a0(rgba: np.ndarray, bg_remove: str, bg_model: str = "corner",
                bg_tolerance: float = 0.06, alpha_present: bool = False) -> A0Result:
    """A0 exactly as ``gridlock.server.studio.get_a0`` computes it (no cache).

    ``bg_remove="off"`` keeps every pixel opaque (``fg`` all True, ``bg_mode``
    ``"off"``), matching the v0.5.7 Studio toggle — unless the frame carries a
    real alpha channel (``alpha_present`` and A0 found transparency), in which
    case the alpha mask wins so transparency is never painted opaque.

    ``bg_model="corner"`` (default) is the unchanged ``step_a0`` path with
    ``tau_bg = bg_tolerance`` (default 0.06 = ``DEFAULT_PARAMS["tau_bg"]``).
    ``bg_model="gradient"`` uses ``step_a0_gradient``: a bilinear background
    field through the four corner patches + OKLab ΔE flood fill.
    """
    warns: list[str] = []
    if bg_model == "gradient":
        a0 = step_a0_gradient(rgba, tau_bg=bg_tolerance,
                              alpha_threshold=DEFAULT_PARAMS["alpha_threshold"],
                              warnings_out=warns)
    else:
        a0 = step_a0(rgba, tau_bg=bg_tolerance,
                     alpha_threshold=DEFAULT_PARAMS["alpha_threshold"],
                     warnings_out=warns)
    bg_off = str(bg_remove).lower() == "off"
    h, w = rgba.shape[:2]
    if bg_off and not (alpha_present and a0.bg_mode == "alpha"):
        fg = np.ones((h, w), dtype=bool)
        bg_mode = "off"
    else:
        fg = a0.fg
        bg_mode = a0.bg_mode
    return A0Result(rgba, fg, bg_mode, a0.bg_confidence, None, warns,
                    effective_tau=a0.effective_tau,
                    effective_tau_reason=a0.effective_tau_reason,
                    tau_diag=a0.tau_diag)


def _resolve_mode(mode: str, w: int, h: int, pixelize_size: int,
                  manual_pitch: float = 0.0) -> tuple[str, int | None, bool]:
    """``auto`` → Snap at <= 1024 px, Pixelize above (v0.5.6+ Studio upload).

    An explicit ``manual_pitch`` (> 0) implies the Snap path (phase scan only,
    no A1 search) and skips the auto-Pixelize switch.
    """
    if mode == "pixelize":
        return "pixelize", int(pixelize_size), False
    force_snap = manual_pitch > 0.0
    if mode == "auto":
        m, tgt, auto_pz = resolve_upload_mode("snap", w, h, pixelize_size,
                                              force_snap=force_snap)
        return m, (int(tgt) if m == "pixelize" else None), bool(auto_pz)
    return "snap", None, False


# --- sheet artifacts (Stage B packing, same layout as sheet_export_bytes) ---

def _build_sheet(frames: list[dict[str, Any]], target_hex: list[str]) -> dict[str, Any]:
    from ..server.sheet import build_sheet_json
    from ..server.studio import _gpl_text, build_export_zip, hex_to_rgb

    frames_idx = [f["idx"] for f in frames]
    packed = pack_frames(frames_idx)
    placements = packed["placements"]
    sheet_w = max(int(packed.get("width") or 0),
                  max(p["x"] + p["w"] for p in placements) + 1)
    sheet_h = max(int(packed.get("height") or 0),
                  max(p["y"] + p["h"] for p in placements) + 1)
    canvas = np.zeros((sheet_h, sheet_w), dtype=np.uint8)
    for p, a in zip(placements, frames_idx):
        x, y = p["x"], p["y"]
        h, w = a.shape
        canvas[y:y + h, x:x + w] = a
        # 1px extrude right/bottom (edge pixel repeated), identical to export
        if x + w < sheet_w:
            canvas[y:y + h, x + w] = a[:, -1]
        if y + h < sheet_h:
            canvas[y + h, x:x + w] = a[-1, :]
            if x + w < sheet_w:
                canvas[y + h, x + w] = a[-1, -1]
    pal_rgb = [hex_to_rgb(hx) for hx in target_hex]
    png = encode_indexed_png(sheet_w, sheet_h, pal_rgb, canvas.tobytes(), deterministic=True)
    js = build_sheet_json(placements, max(p["w"] for p in placements),
                          max(p["h"] for p in placements), target_hex, 1,
                          sheet_w, sheet_h)
    js_bytes = (json.dumps(js, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
    gpl = _gpl_text("gridlock", ["#000000"] + target_hex).encode("utf-8")
    zip_bytes = build_export_zip([("sheet.png", png), ("sheet.json", js_bytes),
                                  ("palette.gpl", gpl)])
    return {"sheet_png": png, "sheet_json": js_bytes, "palette_gpl": gpl,
            "zip": zip_bytes, "width": int(sheet_w), "height": int(sheet_h),
            "placements": placements}


# --- Node A ------------------------------------------------------------------

class GridLockNormalize:
    """Normalize a ComfyUI IMAGE into true 1× indexed pixel art."""

    CATEGORY = CATEGORY
    FUNCTION = "normalize"
    RETURN_TYPES = ("IMAGE", "MASK", "GRIDLOCK_BUNDLE", "STRING")
    RETURN_NAMES = ("image", "mask", "gridlock_bundle", "info_json")
    DESCRIPTION = (
        "GridLock: recover the pixel grid (Snap) or pixelize large images, "
        "clean topology, reduce the palette and return a true 1x indexed sprite "
        "with a transparent mask and a lossless bundle for GridLockSaveAssets."
    )

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {
                "image": ("IMAGE",),
                "mode": (list(_IMAGE_MODES), {"default": "auto"}),
                "pixelize_size": ("INT", {"default": 64, "min": 8, "max": 512, "step": 1}),
                "max_colors": ("INT", {"default": 0, "min": 0, "max": MAX_COLORS_CAP, "step": 1}),
                "bg_remove": (list(_BG_REMOVE_MODES), {"default": "auto"}),
                "manual_pitch": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 64.0, "step": 0.25}),
                "lock_batch_palette": ("BOOLEAN", {"default": True}),
                "bg_model": (list(_BG_MODELS), {"default": "corner"}),
                "bg_tolerance": ("FLOAT", {"default": 0.06, "min": 0.005, "max": 0.5, "step": 0.005}),
                "remove_corner_watermark": ("BOOLEAN", {"default": False}),
                "remove_enclosed_holes": ("BOOLEAN", {"default": False}),
                "remove_specks_max_px": ("INT", {"default": 0, "min": 0, "max": 256, "step": 1}),
                "speck_mode": (list(_SPECK_MODES), {"default": "isolated"}),
                "speck_min_gap_px": ("INT", {"default": 4, "min": 1, "max": 128, "step": 1}),
                "remove_shadows": ("BOOLEAN", {"default": False}),
                "alpha_cutoff": ("INT", {"default": 200, "min": 0, "max": 254, "step": 1}),
            },
            "optional": {
                "mask": ("MASK",),
            },
        }

    def normalize(self, image: Any, mode: str = "auto", pixelize_size: int = 64,
                  max_colors: int = 0, bg_remove: str = "auto",
                  manual_pitch: float = 0.0,
                  lock_batch_palette: bool = True,
                  bg_model: str = "corner", bg_tolerance: float = 0.06,
                  remove_corner_watermark: bool = False,
                  remove_enclosed_holes: bool = False,
                  remove_specks_max_px: int = 0,
                  speck_mode: str = "isolated",
                  speck_min_gap_px: int = 4,
                  remove_shadows: bool = False,
                  alpha_cutoff: int = 200,
                  mask: Any = None) -> tuple[Any, Any, dict[str, Any], str]:
        from ..server.studio import _gpl_text

        t0 = time.perf_counter()
        mode = str(mode)
        if mode not in _IMAGE_MODES:
            raise ValueError(f"mode must be one of {_IMAGE_MODES}, got {mode!r}")
        bg_remove = str(bg_remove).lower()
        if bg_remove not in _BG_REMOVE_MODES:
            raise ValueError(f"bg_remove must be one of {_BG_REMOVE_MODES}, got {bg_remove!r}")
        bg_model = str(bg_model).lower()
        if bg_model not in _BG_MODELS:
            raise ValueError(f"bg_model must be one of {_BG_MODELS}, got {bg_model!r}")
        bg_tol = float(bg_tolerance)
        if not math.isfinite(bg_tol) or bg_tol < 0.005 or bg_tol > 0.5:
            raise ValueError(f"bg_tolerance must be 0.005..0.5, got {bg_tolerance!r}")
        wm_toggle = bool(remove_corner_watermark)
        hole_toggle = bool(remove_enclosed_holes)
        speck_max = int(remove_specks_max_px)
        if speck_max < 0 or speck_max > 256:
            raise ValueError(f"remove_specks_max_px must be 0..256 (0 = off), got {remove_specks_max_px!r}")
        smode = str(speck_mode).lower()
        if smode not in _SPECK_MODES:
            raise ValueError(f"speck_mode must be one of {_SPECK_MODES}, got {speck_mode!r}")
        sgap = int(speck_min_gap_px)
        if sgap < 1 or sgap > 128:
            raise ValueError(f"speck_min_gap_px must be 1..128, got {speck_min_gap_px!r}")
        sh_toggle = bool(remove_shadows)
        acut = int(alpha_cutoff)
        if acut < 0 or acut > 254:
            raise ValueError(f"alpha_cutoff must be 0..254 (0 = off), got {alpha_cutoff!r}")
        mc = int(max_colors)
        if mc < 0 or mc > MAX_COLORS_CAP:
            raise ValueError(f"max_colors must be 0..{MAX_COLORS_CAP} (0 = auto), got {mc}")
        pz = int(pixelize_size)
        if pz < 2:
            raise ValueError(f"pixelize_size must be >= 2, got {pz}")
        pz = min(pz, 1024)
        mp = float(manual_pitch)
        if not math.isfinite(mp) or mp < 0.0 or mp > 64.0:
            raise ValueError(f"manual_pitch must be 0..64 (0 = auto), got {manual_pitch!r}")
        if 0.0 < mp < 1.0:
            raise ValueError(f"manual_pitch must be 0 (auto) or >= 1.0, got {mp}")

        frames_in = _to_numpy_image(image)
        batch = int(frames_in.shape[0])
        if batch < 1:
            raise ValueError("image batch is empty")
        mask_arr: np.ndarray | None = None
        if mask is not None:
            mask_arr = _to_numpy_mask(mask)
            if mask_arr.shape[0] == 1 and batch > 1:
                mask_arr = np.repeat(mask_arr, batch, axis=0)
            if mask_arr.shape[0] != batch:
                raise ValueError(f"mask batch {mask_arr.shape[0]} != image batch {batch}")
            if tuple(mask_arr.shape[1:]) != tuple(frames_in.shape[1:3]):
                raise ValueError(
                    f"mask spatial shape {tuple(mask_arr.shape[1:])} != image "
                    f"{tuple(frames_in.shape[1:3])}")

        lock_rgb: list[tuple[int, int, int]] | None = None
        frames: list[dict[str, Any]] = []
        for i in range(batch):
            rgba, alpha_src = _frame_to_rgba(
                frames_in[i], None if mask_arr is None else mask_arr[i])
            h, w = rgba.shape[:2]
            if w < 1 or h < 1:
                raise ValueError("image frame is empty")
            m, tgt, auto_pz = _resolve_mode(mode, w, h, pz, mp)
            ac_info: dict[str, Any] = {
                "alpha_cutoff": acut, "applied": False,
                "removed_pixels": 0,
                "before_transparent_ratio": round(float((rgba[:, :, 3] < ALPHA_TRANSPARENT).mean()), 6),
                "after_transparent_ratio": round(float((rgba[:, :, 3] < ALPHA_TRANSPARENT).mean()), 6),
            }
            if acut > 0:
                a_ch = rgba[:, :, 3].astype(np.int32)
                cut_mask = a_ch < acut
                newly = cut_mask & (a_ch >= ALPHA_TRANSPARENT)
                if alpha_src != "none" and newly.any():
                    rgba = rgba.copy()
                    rgba[cut_mask, 3] = 0
                    ac_info.update({
                        "applied": True,
                        "removed_pixels": int(newly.sum()),
                        "after_transparent_ratio": round(float(cut_mask.mean()), 6),
                    })
            a0 = _prepare_a0(rgba, bg_remove, bg_model, bg_tol,
                             alpha_present=(alpha_src != "none"))
            wm_info: dict[str, Any] = {
                "enabled": wm_toggle, "detected": False, "removed": False,
                "status": "disabled" if not wm_toggle else "not_detected",
            }
            if wm_toggle:
                if max(h, w) > 256:
                    det = detect_corner_watermark_scaled(a0.fg)
                else:
                    det = _detect_corner_watermark(a0.fg)
                if det is not None:
                    # grow past the anti-aliased halo so no fringe survives into
                    # the 1x cell sampling (pitch*1.5 px, at least 4 px)
                    wm_pitch = float(mp) if mp and mp > 0 else 2.0
                    wm_radius = max(4, int(np.ceil(wm_pitch * 1.5)))
                    core_px = int(det["pixels"])
                    det = dilate_corner_watermark(a0.fg, det, wm_radius)
                    fg2 = a0.fg.copy()
                    fg2[det["mask"]] = False
                    a0 = A0Result(a0.rgba, fg2, a0.bg_mode, a0.bg_confidence,
                                  a0.opacity, a0.warnings,
                                  effective_tau=a0.effective_tau,
                                  effective_tau_reason=a0.effective_tau_reason,
                                  tau_diag=a0.tau_diag)
                    wm_info = {"enabled": True, "detected": True, "removed": True,
                               "status": "removed", "pixels": int(det["pixels"]),
                               "pixels_core": core_px,
                               "dilate_radius": wm_radius,
                               "bbox": list(det["bbox"]), "ratio": float(det["ratio"])}
            sh_info: dict[str, Any] = {
                "enabled": sh_toggle, "detected": False, "removed": False,
                "status": "disabled" if not sh_toggle else "not_detected",
                "pixels": 0,
                "bg_ref": None,
                "before_transparent_ratio": round(1.0 - float(a0.fg.mean()), 6),
                "after_transparent_ratio": None,
            }
            if sh_toggle:
                fg_s, sh = remove_contact_shadows(rgba, a0, bg_model=bg_model)
                if sh["removed"]:
                    a0 = A0Result(a0.rgba, fg_s, a0.bg_mode, a0.bg_confidence,
                                  a0.opacity, a0.warnings,
                                  effective_tau=a0.effective_tau,
                                  effective_tau_reason=a0.effective_tau_reason,
                                  tau_diag=a0.tau_diag)
                sh_info.update(sh)
                sh_info["after_transparent_ratio"] = round(1.0 - float(a0.fg.mean()), 6)
            eh_info: dict[str, Any] = {
                "enabled": hole_toggle, "detected": False, "removed": False,
                "status": "disabled" if not hole_toggle else "not_detected",
            }
            if hole_toggle:
                tau_eff = a0.effective_tau if a0.effective_tau is not None else bg_tol
                eh = enclosed_bg_hole_mask(rgba, a0, tau_eff, bg_model=bg_model)
                rej = list(eh["rejected"]) if eh is not None else []
                eh_info = {"enabled": True, "detected": False, "removed": False,
                           "status": "not_detected", "holes_count": 0, "pixels": 0,
                           "rejected_count": len(rej),
                           "rejected": rej[:5]}
                if eh is not None and eh.get("mask") is not None:
                    fg3 = a0.fg.copy()
                    fg3[eh["mask"]] = False
                    a0 = A0Result(a0.rgba, fg3, a0.bg_mode, a0.bg_confidence,
                                  a0.opacity, a0.warnings,
                                  effective_tau=a0.effective_tau,
                                  effective_tau_reason=a0.effective_tau_reason,
                                  tau_diag=a0.tau_diag)
                    eh_info.update({"detected": True, "removed": True,
                                    "status": "removed",
                                    "holes_count": int(eh["holes"]),
                                    "pixels": int(eh["pixels"]),
                                    "bbox": list(eh["bbox"])})
            sp_info: dict[str, Any] = {
                "enabled": speck_max > 0, "mode": smode, "threshold": speck_max,
                "min_gap_px": sgap,
                "removed_components": 0, "removed_pixels": 0,
                "kept_high_contrast": 0, "kept_near_subject": 0,
                "gap_hist": {"0_2": 0, "3_5": 0, "6_11": 0, "12_plus": 0,
                             "le_min_gap": 0},
            }
            if speck_max > 0:
                d_bg = bg_distance_map(rgba, a0, bg_model)
                fg4, sp = remove_stray_specks(a0.fg, d_bg, speck_max, mode=smode,
                                              min_gap_px=sgap)
                sp_info["gap_hist"] = dict(sp["gap_hist"])
                if sp["removed_components"] > 0:
                    a0 = A0Result(a0.rgba, fg4, a0.bg_mode, a0.bg_confidence,
                                  a0.opacity, a0.warnings,
                                  effective_tau=a0.effective_tau,
                                  effective_tau_reason=a0.effective_tau_reason,
                                  tau_diag=a0.tau_diag)
                sp_info["removed_components"] = int(sp["removed_components"])
                sp_info["removed_pixels"] = int(sp["removed_pixels"])
                sp_info["kept_high_contrast"] = int(sp["kept_high_contrast"])
                sp_info["kept_near_subject"] = int(sp["kept_near_subject"])
            kwargs: dict[str, Any] = dict(
                mode=m,
                target_size=(tgt if m == "pixelize" else None),
                palette_size=(mc if mc > 0 else None),
                palette_lock=lock_rgb,
                a0_result=a0,
            )
            if m == "snap":
                if mp > 0.0:
                    kwargs["manual_pitch"] = (mp, mp)
                kwargs["time_budget_s"] = snap_time_budget(w, h)
            try:
                res = run_stage_a(rgba, **kwargs)
            except BudgetExceeded as exc:
                raise ValueError(
                    "Snap search exceeded the 6 s budget on this >1024 px image "
                    "(E_HIGH_RES_SNAP); use mode='auto' or 'pixelize'"
                ) from exc

            pal_rgb = [tuple(int(v) for v in c) for c in res.palette.rgb]
            if lock_batch_palette and batch > 1 and i == 0:
                lock_rgb = pal_rgb
            idx = res.idx
            rows, cols = int(idx.shape[0]), int(idx.shape[1])
            png = encode_indexed_png(cols, rows, pal_rgb, idx.tobytes(), deterministic=True)
            im = Image.open(io.BytesIO(png))
            im.load()
            im.info["transparency"] = 0
            pal_hex = list(res.palette.hexes)
            frames.append({
                "index": i,
                "image": im,
                "png_bytes": png,
                "width": cols,
                "height": rows,
                "idx": idx.copy(),
                "palette_hex": pal_hex,
                "palette_rgb": [list(c) for c in pal_rgb],
                "gpl": _gpl_text("gridlock", ["#000000"] + pal_hex),
                "pitch": [round(float(res.grid.pitch_x), 4),
                          round(float(res.grid.pitch_y), 4)],
                "mode_used": m,
                "auto_pixelized": bool(auto_pz),
                "bg_mode": str(a0.bg_mode),
                "effective_tau": a0.effective_tau,
                "effective_tau_reason": a0.effective_tau_reason,
                "tau_diag": a0.tau_diag,
                "alpha_source": alpha_src,
                "watermark": wm_info,
                "enclosed_holes": eh_info,
                "speck_cleanup": sp_info,
                "shadow_cleanup": sh_info,
                "alpha_cutoff": ac_info,
                "transparent_ratio": round(float((idx == 0).mean()), 6),
                "mixel_warning": (dict(res.report.mixel_warning) if res.report.mixel_warning
                                  else {"warn": False, "mixed_cells": 0, "fg_cells": 0, "ratio": 0.0}),
                "quality_lint": (dict(res.report.quality_lint) if getattr(res.report, "quality_lint", None)
                                  else None),
                "warnings": list(res.report.warnings),
            })

        # --- stack the 1x outputs; pad at the TOP-LEFT anchor (0, 0) --------
        max_h = max(f["height"] for f in frames)
        max_w = max(f["width"] for f in frames)
        padded = any(f["height"] != max_h or f["width"] != max_w for f in frames)
        rgb_out = np.zeros((batch, max_h, max_w, 3), dtype=np.float32)
        mask_out = np.ones((batch, max_h, max_w), dtype=np.float32)
        for i, f in enumerate(frames):
            h, w = f["height"], f["width"]
            rgb_out[i, :h, :w, :] = (_idx_to_rgb(f["idx"], [tuple(c) for c in f["palette_rgb"]])
                                     .astype(np.float32) / 255.0)
            mask_out[i, :h, :w] = (f["idx"] == 0).astype(np.float32)

        # --- sheet artifacts (B > 1 with a locked shared palette) -----------
        palette_shared = (batch == 1) or bool(lock_batch_palette)
        sheet = None
        if batch > 1 and lock_batch_palette:
            sheet = _build_sheet(frames, frames[0]["palette_hex"])
        palette_hex = (list(frames[0]["palette_hex"]) if palette_shared
                       else [f["palette_hex"] for f in frames])

        a0_effective_tau = (frames[0]["effective_tau"] if batch == 1
                            else [f["effective_tau"] for f in frames])
        a0_tau_reason = (frames[0]["effective_tau_reason"] if batch == 1
                         else [f["effective_tau_reason"] for f in frames])
        a0_tau_diag = (frames[0]["tau_diag"] if batch == 1
                       else [f["tau_diag"] for f in frames])
        elapsed_ms = int(round((time.perf_counter() - t0) * 1000.0))
        pad_anchor = "top-left" if padded else "none"

        def _per_frame(key: str) -> Any:
            if batch == 1:
                return frames[0][key]
            return [f[key] for f in frames]

        res_1x = ([frames[0]["width"], frames[0]["height"]] if batch == 1
                  else [[f["width"], f["height"]] for f in frames])
        info: dict[str, Any] = {
            "mode_used": _per_frame("mode_used"),
            "resolution_1x": res_1x,
            "pitch": _per_frame("pitch"),
            "palette_count": (len(frames[0]["palette_hex"]) if batch == 1
                              else [len(f["palette_hex"]) for f in frames]),
            "max_colors_cap": MAX_COLORS_CAP,
            "transparent_ratio": _per_frame("transparent_ratio"),
            "bg_model": bg_model,
            "bg_tolerance": bg_tol,
            "bg_tolerance_effective": a0_effective_tau,
            "effective_tau_reason": a0_tau_reason,
            "tau_diag": a0_tau_diag,
            "alpha_source": _per_frame("alpha_source"),
            "watermark": _per_frame("watermark"),
            "enclosed_holes": _per_frame("enclosed_holes"),
            "speck_cleanup": _per_frame("speck_cleanup"),
            "shadow_cleanup": _per_frame("shadow_cleanup"),
            "alpha_cutoff": _per_frame("alpha_cutoff"),
            "mixel_warning": _per_frame("mixel_warning"),
            "quality_lint": _per_frame("quality_lint"),
            "elapsed_ms": elapsed_ms,
            "frame_count": batch,
            "pad_anchor": pad_anchor,
        }
        info_json = json.dumps(info, ensure_ascii=False, separators=(",", ":"))

        bundle: dict[str, Any] = {
            "gridlock_bundle": True,
            "version": 1,
            "frame_count": batch,
            "frames": frames,
            "palette_hex": palette_hex,
            "palette_shared": palette_shared,
            "gpl": (frames[0]["gpl"] if palette_shared else None),
            "sheet": sheet,
            "pad_anchor": pad_anchor,
            "max_colors_cap": MAX_COLORS_CAP,
            "elapsed_ms": elapsed_ms,
            "info": info,
            "info_json": info_json,
        }
        return (_to_image_output(rgb_out), _to_image_output(mask_out), bundle, info_json)


# --- Node B ------------------------------------------------------------------

def _resolve_output_dir(output_dir: str | None = None) -> Path:
    """Output directory: explicit arg → env override → ComfyUI → ``./output``."""
    if output_dir:
        return Path(output_dir).expanduser().resolve()
    env = os.environ.get("GRIDLOCK_COMFYUI_OUTPUT_DIR")
    if env:
        return Path(env).expanduser().resolve()
    try:
        import folder_paths  # type: ignore

        return Path(folder_paths.get_output_directory()).resolve()
    except Exception:  # noqa: BLE001 - standalone / tests without ComfyUI
        return (Path.cwd() / "output").resolve()


def _safe_prefix_parts(prefix: str) -> list[str]:
    """Split ``filename_prefix`` into safe path components inside the output dir.

    Rejects absolute paths, drive letters and any ``..`` / ``.`` component.
    """
    s = str(prefix if prefix is not None else "").replace("\\", "/").strip()
    if not s:
        return ["gridlock"]
    if s.startswith("/") or re.match(r"^[A-Za-z]:", s):
        raise ValueError("E_BAD_PREFIX: absolute paths are not allowed in filename_prefix")
    parts = [p for p in s.split("/") if p != ""]
    if not parts:
        return ["gridlock"]
    out: list[str] = []
    for p in parts:
        if p in (".", ".."):
            raise ValueError("E_BAD_PREFIX: path traversal ('..') is not allowed in filename_prefix")
        safe = sanitize_filename(p, "")
        if not safe or safe in (".", ".."):
            raise ValueError("E_BAD_PREFIX: invalid component in filename_prefix")
        safe = _win_safe_component(safe)
        if safe in (".", ".."):
            raise ValueError("E_BAD_PREFIX: invalid component in filename_prefix")
        out.append(safe)
    return out


def _next_counter(folder: Path, stem: str) -> int:
    """1 + the highest ``<stem>_NNNNN_...`` counter already in ``folder``."""
    pat = re.compile(r"^" + re.escape(stem) + r"_(\d{5})(?:_|\.)")
    best = 0
    if folder.is_dir():
        for p in folder.iterdir():
            m = pat.match(p.name)
            if m:
                best = max(best, int(m.group(1)))
    return best + 1


class GridLockSaveAssets:
    """Write the GridLock bundle's 1x Indexed PNGs, .gpl and Sheet ZIP."""

    CATEGORY = CATEGORY
    FUNCTION = "save"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("saved_paths",)
    OUTPUT_NODE = True
    DESCRIPTION = (
        "GridLock: save true 1x indexed PNG (mode=P, tRNS index 0), .gpl palette "
        "and optionally the multi-frame Sheet ZIP into the ComfyUI output folder."
    )

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {
                "gridlock_bundle": ("GRIDLOCK_BUNDLE",),
                "filename_prefix": ("STRING", {"default": "gridlock"}),
                "export_png": ("BOOLEAN", {"default": True}),
                "export_gpl": ("BOOLEAN", {"default": True}),
                "export_sheet_zip": ("BOOLEAN", {"default": False}),
            }
        }

    @classmethod
    def IS_CHANGED(cls, **kwargs: Any) -> float:
        # NaN != NaN: ComfyUI never treats a re-queue as cached, so files that
        # were deleted or overwritten are always written again.
        return float("nan")

    def save(self, gridlock_bundle: dict[str, Any], filename_prefix: str = "gridlock",
             export_png: bool = True, export_gpl: bool = True,
             export_sheet_zip: bool = False,
             output_dir: str | None = None) -> dict[str, Any]:
        if not isinstance(gridlock_bundle, dict) or not gridlock_bundle.get("gridlock_bundle"):
            raise ValueError("gridlock_bundle must come from GridLockNormalize")
        frames = list(gridlock_bundle.get("frames") or [])
        if not frames:
            raise ValueError("gridlock_bundle has no frames")

        parts = _safe_prefix_parts(filename_prefix)
        stem = parts[-1]
        sub_parts = parts[:-1]
        root = _resolve_output_dir(output_dir)
        folder = root.joinpath(*sub_parts) if sub_parts else root
        folder.mkdir(parents=True, exist_ok=True)

        n = _next_counter(folder, stem)
        multi = len(frames) > 1

        def _pnames(counter: int) -> dict[str, list[str]]:
            pngs = ([f"{stem}_{counter:05d}_.png"] if not multi else
                    [f"{stem}_{counter:05d}_f{i:02d}_.png" for i in range(len(frames))])
            if gridlock_bundle.get("palette_shared", True):
                gpls = [f"{stem}_{counter:05d}_.gpl"]
            else:
                gpls = [f"{stem}_{counter:05d}_f{i:02d}_.gpl" for i in range(len(frames))]
            sheet = [f"{stem}_{counter:05d}_sheet.zip"]
            return {"png": pngs, "gpl": gpls, "sheet": sheet}

        names = _pnames(n)
        while any((folder / nm).exists() for grp in names.values() for nm in grp):
            n += 1
            names = _pnames(n)

        saved: list[Path] = []
        images_ui: list[dict[str, str]] = []
        sub_posix = "/".join(sub_parts)

        if export_png:
            for f, nm in zip(frames, names["png"]):
                data = f.get("png_bytes")
                if data is None:
                    data = encode_indexed_png(
                        int(f["width"]), int(f["height"]),
                        [tuple(int(v) for v in c) for c in f["palette_rgb"]],
                        np.asarray(f["idx"], dtype=np.uint8).tobytes(),
                        deterministic=True)
                p = folder / nm
                p.write_bytes(data)
                saved.append(p)
                images_ui.append({"filename": nm, "subfolder": sub_posix, "type": "output"})

        if export_gpl:
            if gridlock_bundle.get("palette_shared", True):
                texts = [frames[0]["gpl"]]
            else:
                texts = [f["gpl"] for f in frames]
            for nm, txt in zip(names["gpl"], texts):
                p = folder / nm
                p.write_text(txt, encoding="utf-8")
                saved.append(p)

        sheet = gridlock_bundle.get("sheet")
        if export_sheet_zip and sheet:
            p = folder / names["sheet"][0]
            p.write_bytes(sheet["zip"])
            saved.append(p)

        saved_paths = "\n".join(str(p) for p in saved)
        return {"ui": {"images": images_ui}, "result": (saved_paths,)}


NODE_CLASS_MAPPINGS = {
    "GridLockNormalize": GridLockNormalize,
    "GridLockSaveAssets": GridLockSaveAssets,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "GridLockNormalize": "GridLock Normalize",
    "GridLockSaveAssets": "GridLock Save Assets",
}
