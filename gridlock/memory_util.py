"""Platform-guarded release of freed heap pages (v0.3.0).

glibc keeps freed large buffers in the process; on Linux we ask it to return
them with ``malloc_trim(0)``. On Windows/macOS there is no such libc symbol, so
the helper is a no-op (never call malloc_trim unguarded — it crashes Windows).
"""

from __future__ import annotations

import sys


def maybe_malloc_trim() -> None:
    """Return freed heap pages to the OS on Linux only; no-op elsewhere."""
    if sys.platform != "linux":
        return
    try:
        import ctypes

        libc = ctypes.CDLL("libc.so.6")
        libc.malloc_trim(0)
    except Exception:
        pass
