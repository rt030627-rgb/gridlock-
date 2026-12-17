"""16MP (4000x4000) Stage A peak-memory measurement (spec §5.2 budget: < 150MB).

Spec MAX_PIXELS = 16,000,000, so the largest allowed input is 4000x4000 (4096x4096
is rejected by the header check). Measures:
  * tracemalloc peak during run_stage_a (data peak, interpreter excluded)
  * process VmHWM delta across run_stage_a
"""
from __future__ import annotations

import json
import sys
import time
import tracemalloc
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def vmhwm_mb() -> float | None:
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmHWM:"):
                    return int(line.split()[1]) / 1024.0
    except OSError:
        return None
    return None


def make_16mp(side: int = 4000):
    rng = np.random.default_rng(7)
    small = rng.integers(1, 6, size=(80, 80), dtype=np.uint8)
    big = np.kron(small, np.ones((side // 80, side // 80), dtype=np.uint8))
    pal = np.array([[0, 0, 0], [220, 60, 60], [60, 220, 90], [60, 110, 220], [220, 200, 60], [140, 70, 200]], np.uint8)
    rgba = np.zeros((side, side, 4), np.uint8)
    rgba[..., :3] = pal[big]
    rgba[..., 3] = 255
    return rgba


def measure() -> dict:
    from gridlock.pipeline import run_stage_a

    rgba = make_16mp()
    before = vmhwm_mb()
    after_load = vmhwm_mb()
    tracemalloc.start()
    t = time.perf_counter()
    r = run_stage_a(rgba, palette_size=16)
    elapsed = time.perf_counter() - t
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    after = vmhwm_mb()
    return {
        "input": list(rgba.shape),
        "idx_shape": list(r.idx.shape),
        "elapsed_s": round(elapsed, 2),
        "tracemalloc_peak_mb": round(peak / 1048576, 1),
        "vmhwm_before_mb": round(before or 0, 1),
        "vmhwm_after_load_mb": round(after_load or 0, 1),
        "vmhwm_after_stage_a_mb": round(after or 0, 1),
        "vmhwm_delta_stage_a_mb": round((after or 0) - (after_load or 0), 1),
        "budget_mb": 150,
        "os_peak_budget_mb": 79.5,
        "timings": r.report.timings_ms,
    }


def verdict(out: dict) -> str:
    """v0.2.5: OS peak (VmHWM delta; Windows PeakWorkingSet) is the primary gate,
    tracemalloc is the secondary one."""
    peak = out.get("vmhwm_delta_stage_a_mb")
    if peak is None:
        # Windows: PeakWorkingSet would be filled by the caller; fall back to tracemalloc
        return "PASS" if out["tracemalloc_peak_mb"] < 150 else "FAIL"
    ok = peak <= out.get("os_peak_budget_mb", 79.5) and out["tracemalloc_peak_mb"] < 150
    return "PASS" if ok else "FAIL"


if __name__ == "__main__":
    out = measure()
    out["status"] = verdict(out)
    Path(__file__).resolve().parents[1].joinpath("reports", "m1_memory_16mp.json").write_text(json.dumps(out, indent=2))
    print(json.dumps(out, indent=2))
