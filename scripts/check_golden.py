"""Golden digest snapshot over the benchmark corpus (v0.2.5 Step 0).

Covers:
  * 40 benchmark originals, clean nearest upscaled x4  -> case ``orig/<name>``
  * 16 corruption categories on the evaluation originals (<=32px logical, k=6)
    -> case ``corrupt/<category>/<name>``

Records the GLSD1 ``semantic_digest`` plus index shape for each case.
``--check`` recomputes and exits 1 on any difference (the "digest change == 0"
gate every optimisation commit must pass); CI runs it as a step.

Usage:
  python3 scripts/check_golden.py            # write reports/golden_digests.json
  python3 scripts/check_golden.py --check    # verify (0 diff)
  python3 scripts/check_golden.py --check --quick   # subset (for tests)
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gridlock.bench.generator import (  # noqa: E402
    CORRUPTIONS, build_originals, corrupt, original_to_array,
)
from gridlock.pipeline import run_stage_a  # noqa: E402

SNAPSHOT = ROOT / "reports" / "golden_digests.json"
K_ORIG = 4
K_CORRUPT = 6


def _upscale(arr: np.ndarray, k: int) -> np.ndarray:
    return np.kron(arr, np.ones((k, k, 1), dtype=np.uint8))


def run_all(quick: bool = False) -> dict:
    origs = build_originals()
    out: dict[str, dict] = {}
    for o in origs[:6] if quick else origs:
        rgba = _upscale(original_to_array(o), K_ORIG)
        r = run_stage_a(rgba, palette_size=16)
        out[f"orig/{o.name}"] = {"digest": r.report.semantic_digest,
                                 "shape": list(r.idx.shape)}
    ev = [o for o in origs if o.split == "evaluation" and o.logical_w <= 32]
    cats = CORRUPTIONS[:2] if quick else CORRUPTIONS
    for cat in cats:
        for o in (ev[:1] if quick else ev):
            im, _ = corrupt(o, cat, k=K_CORRUPT, seed=7)
            rgba = np.asarray(im.convert("RGBA")).copy()
            r = run_stage_a(rgba, palette_size=16)
            out[f"corrupt/{cat}/{o.name}"] = {"digest": r.report.semantic_digest,
                                               "shape": list(r.idx.shape)}
    return {"version": "v0.2.0", "corpus": {"orig_k": K_ORIG, "corrupt_k": K_CORRUPT,
                                             "corrupt_seed": 7},
            "n_cases": len(out), "cases": out}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--quick", action="store_true", help="subset for fast tests (do not write)")
    args = ap.parse_args(argv)

    t0 = time.time()
    if args.check:
        if not SNAPSHOT.exists():
            print(f"snapshot missing: {SNAPSHOT}", file=sys.stderr)
            return 2
        snap = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
        cur = run_all(quick=args.quick)
        diffs = []
        for k, want in snap["cases"].items():
            if args.quick and k not in cur["cases"]:
                continue
            got = cur["cases"].get(k)
            if got is None:
                diffs.append(f"{k}: missing")
            elif got != want:
                diffs.append(f"{k}: digest {want['digest'][:16]} -> {got['digest'][:16]}")
        if diffs:
            print("GOLDEN MISMATCH (%d):" % len(diffs), file=sys.stderr)
            for d in diffs[:40]:
                print("  " + d, file=sys.stderr)
            return 1
        n = len(cur["cases"]) if args.quick else snap["n_cases"]
        print(f"golden OK: {n} cases, 0 diff ({time.time() - t0:.1f}s)")
        return 0

    snap = run_all()
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT.write_text(json.dumps(snap, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {SNAPSHOT} ({snap['n_cases']} cases, {time.time() - t0:.1f}s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
