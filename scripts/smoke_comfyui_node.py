#!/usr/bin/env python3
"""Standalone smoke test for the GridLock ComfyUI custom node (no ComfyUI needed).

Runs ``GridLockNormalize`` → ``GridLockSaveAssets`` on 1+ local images and
prints the ``info_json`` summary plus every saved path, so the owner can check
``mode=P`` / ``tRNS=0`` / ``.gpl`` / Sheet ZIP in Pixelorama before opening
ComfyUI.

Usage::

    python scripts/smoke_comfyui_node.py image1.png [image2.png ...] \
        [--out DIR] [--mode auto|snap|pixelize] [--pixelize-size 64] \
        [--max-colors 0] [--bg-remove auto|off] [--manual-pitch 0.0] \
        [--bg-model corner|gradient] [--bg-tolerance 0.06] \
        [--remove-corner-watermark] \
        [--no-batch-palette] [--prefix gridlock] [--sheet-zip]

All images are passed as ONE multi-frame batch (B = number of files).
Exit code 0 when every file was processed and saved.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load_image_as_float(path: Path) -> np.ndarray:
    """Load an image as ComfyUI-style float32 (H, W, 3) in [0, 1]."""
    from PIL import Image

    with Image.open(path) as im:
        if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
            im = im.convert("RGBA")
            arr = np.asarray(im, dtype=np.float32) / 255.0
            return arr
        im = im.convert("RGB")
        return np.asarray(im, dtype=np.float32) / 255.0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="GridLock ComfyUI node smoke test")
    ap.add_argument("images", nargs="+", help="input image path(s)")
    ap.add_argument("--out", default=str(Path.cwd() / "gridlock_comfyui_out"),
                    help="output directory (overrides the ComfyUI output folder)")
    ap.add_argument("--mode", default="auto", choices=["auto", "snap", "pixelize"])
    ap.add_argument("--pixelize-size", type=int, default=64)
    ap.add_argument("--max-colors", type=int, default=0)
    ap.add_argument("--bg-remove", default="auto", choices=["auto", "off"])
    ap.add_argument("--manual-pitch", type=float, default=0.0)
    ap.add_argument("--bg-model", default="corner", choices=["corner", "gradient"])
    ap.add_argument("--bg-tolerance", type=float, default=0.06)
    ap.add_argument("--remove-corner-watermark", action="store_true",
                    help="opt-in: remove a detected detached corner blob from fg")
    ap.add_argument("--remove-enclosed-holes", action="store_true",
                    help="opt-in: clear enclosed background holes inside fg")
    ap.add_argument("--remove-specks-max-px", type=int, default=0,
                    help="opt-in: drop detached fg specks up to N full-res px (0 = off)")
    ap.add_argument("--speck-mode", default="isolated",
                    choices=["bg_like", "isolated", "all_small"],
                    help="which detached specks count (default isolated)")
    ap.add_argument("--speck-min-gap-px", type=int, default=4,
                    help="isolated mode: min gap to the main subject in full-res px")
    ap.add_argument("--remove-shadows", action="store_true",
                    help="opt-in: remove neutral contact/ground shadow adjacent to bg")
    ap.add_argument("--alpha-cutoff", type=int, default=200,
                    help="treat pixels with alpha < N as transparent (default 200; 0 = off)")
    ap.add_argument("--no-batch-palette", action="store_true",
                    help="lock_batch_palette=False (each frame its own palette)")
    ap.add_argument("--prefix", default="gridlock")
    ap.add_argument("--sheet-zip", action="store_true")
    args = ap.parse_args(argv)

    from gridlock.comfyui.nodes import GridLockNormalize, GridLockSaveAssets

    frames = []
    alphas = []
    for p in args.images:
        fr = _load_image_as_float(Path(p))
        if fr.shape[-1] == 4:
            # ComfyUI LoadImage delivers IMAGE as RGB and carries transparency
            # in the MASK output (1 = transparent).  Mirror that here: keep the
            # alpha channel as a mask instead of discarding it.
            frames.append(fr[..., :3].copy())
            alphas.append(1.0 - fr[..., 3])
        else:
            frames.append(fr)
            alphas.append(None)

    has_alpha = any(a is not None for a in alphas)
    if len(frames) == 1:
        batch = frames[0][None, ...]
    else:
        h = max(f.shape[0] for f in frames)
        w = max(f.shape[1] for f in frames)
        # pad bottom-right to show the top-left anchor works when sizes differ
        batch = np.zeros((len(frames), h, w, 3), dtype=np.float32)
        for i, f in enumerate(frames):
            batch[i, :f.shape[0], :f.shape[1], :] = f
    mask_batch = None
    if has_alpha:
        h, w = batch.shape[1], batch.shape[2]
        mask_batch = np.zeros((len(frames), h, w), dtype=np.float32)
        for i, (f, a) in enumerate(zip(frames, alphas)):
            fh, fw = f.shape[:2]
            if a is not None:
                mask_batch[i, :fh, :fw] = a
            # padded area outside a smaller frame is transparent
            mask_batch[i, fh:, :] = 1.0
            mask_batch[i, :, fw:] = 1.0

    norm = GridLockNormalize()
    img, mask, bundle, info_json = norm.normalize(
        batch,
        mode=args.mode,
        pixelize_size=args.pixelize_size,
        max_colors=args.max_colors,
        bg_remove=args.bg_remove,
        manual_pitch=args.manual_pitch,
        lock_batch_palette=not args.no_batch_palette,
        bg_model=args.bg_model,
        bg_tolerance=args.bg_tolerance,
        remove_corner_watermark=args.remove_corner_watermark,
        remove_enclosed_holes=args.remove_enclosed_holes,
        remove_specks_max_px=args.remove_specks_max_px,
        speck_mode=args.speck_mode,
        speck_min_gap_px=args.speck_min_gap_px,
        remove_shadows=args.remove_shadows,
        alpha_cutoff=args.alpha_cutoff,
        mask=mask_batch,
    )

    saver = GridLockSaveAssets()
    out = saver.save(
        bundle,
        filename_prefix=args.prefix,
        export_png=True,
        export_gpl=True,
        export_sheet_zip=args.sheet_zip,
        output_dir=args.out,
    )
    saved = out["result"][0]

    print("info_json:")
    print(json.dumps(json.loads(info_json), ensure_ascii=False, indent=2))
    print(f"IMAGE output shape: {tuple(img.shape)} dtype={getattr(img, 'dtype', type(img))}")
    print(f"MASK output shape: {tuple(mask.shape)}")
    fc = bundle["frame_count"]
    print(f"frames: {fc}  palette_shared={bundle['palette_shared']}  "
          f"sheet={'yes' if bundle.get('sheet') else 'no'}")
    for f in bundle["frames"]:
        im = f["image"]
        print(f"  frame {f['index']}: {im.size[0]}x{im.size[1]} mode={im.mode} "
              f"transparency={im.info.get('transparency')} "
              f"palette={len(f['palette_hex'])} pitch={f['pitch']} "
              f"mode_used={f['mode_used']} trans_ratio={f['transparent_ratio']}")
    print("saved_paths:")
    for line in saved.splitlines():
        print("  " + line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
