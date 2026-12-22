"""ComfyUI custom-node entry point for the GridLock repository.

When this repository is cloned into ``ComfyUI/custom_nodes/gridlock-`` ComfyUI
loads this file and reads ``NODE_CLASS_MAPPINGS`` / ``NODE_DISPLAY_NAME_MAPPINGS``.
The nodes themselves live in ``gridlock/comfyui/nodes.py`` and call the
GridLock core directly.

This file imports nothing heavy at module load and does not touch ``torch`` or
``folder_paths``: those are optional and resolved lazily inside the nodes.

Local-folder compatibility
--------------------------
If the git checkout folder itself is named ``gridlock`` and its parent folder
is on ``sys.path`` (e.g. ``python -m pytest`` run from the checkout), Python
finds this file *as* the top-level package ``gridlock`` and would shadow the
real ``gridlock/`` package next to it.  In that case this file behaves as a
thin shim for the real package: it points ``__path__`` at ``gridlock/`` and
executes the package's own ``__init__.py``, so ``import gridlock.pipeline``
etc. still reaches the real code and the node mappings stay available.  Under
ComfyUI (folder ``gridlock-``) or an installed wheel the plain branch is used.
"""

from __future__ import annotations

import importlib
import importlib.util
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
_PKG_DIR = _ROOT / "gridlock"

NODE_CLASS_MAPPINGS: dict = {}
NODE_DISPLAY_NAME_MAPPINGS: dict = {}
_IMPORT_ERROR = None


def _load_nodes():
    """Import ``gridlock.comfyui.nodes`` from this repository."""
    if __name__ != "gridlock":
        if str(_ROOT) not in sys.path:
            sys.path.insert(0, str(_ROOT))
        return importlib.import_module("gridlock.comfyui.nodes")
    # Imported as ``gridlock`` = this file (checkout folder named gridlock).
    # After the shim below, ``gridlock.comfyui`` resolves inside the package.
    return importlib.import_module("gridlock.comfyui.nodes")


if __name__ == "gridlock" and (_PKG_DIR / "__init__.py").is_file():
    # Shadow shim: act as the real ``gridlock`` package (see module docstring).
    __path__ = [str(_PKG_DIR)]  # type: ignore[name-defined]
    _real_init = _PKG_DIR / "__init__.py"
    exec(compile(_real_init.read_text(encoding="utf-8"), str(_real_init), "exec"), globals())  # noqa: S102

try:
    _nodes = _load_nodes()
    NODE_CLASS_MAPPINGS = _nodes.NODE_CLASS_MAPPINGS
    NODE_DISPLAY_NAME_MAPPINGS = _nodes.NODE_DISPLAY_NAME_MAPPINGS
except Exception as _exc:  # noqa: BLE001 - never break ComfyUI startup
    _IMPORT_ERROR = _exc

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS"]
