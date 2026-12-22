"""GridLock ComfyUI custom node package (Step 1: thin adapter over the core).

``nodes.py`` holds the two nodes; everything numerical is delegated to the
existing ``gridlock`` core (``run_stage_a``, ``step_a0``, ``encode_indexed_png``,
``pack_frames``), so there is no second implementation of the Stage A / Stage B
algorithms here.

This module never imports ``torch`` or ComfyUI's ``folder_paths`` at import
time: the node functions accept ``torch.Tensor`` or ``numpy.ndarray`` for the
``IMAGE`` value (duck-typed) and look up ``folder_paths`` lazily when a save
runs, so unit tests and the smoke script work without either package.
"""

from __future__ import annotations

from .nodes import (
    MAX_COLORS_CAP,
    NODE_CLASS_MAPPINGS,
    NODE_DISPLAY_NAME_MAPPINGS,
    GridLockNormalize,
    GridLockSaveAssets,
)

__all__ = [
    "MAX_COLORS_CAP",
    "NODE_CLASS_MAPPINGS",
    "NODE_DISPLAY_NAME_MAPPINGS",
    "GridLockNormalize",
    "GridLockSaveAssets",
]
