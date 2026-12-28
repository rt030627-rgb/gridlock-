"""v2.5 (2.0 Step 6): deterministic quality lint — pass/fail checks, no score.

Why this exists
---------------
MonoPix already offers a quality feature, so this is not a differentiator but a
*trust device*: a list of mechanical, reproducible checks that say whether a
result has a mechanical defect (a stray speck, a 1px colour-noise checkerboard,
lost detail, a palette overflow, a mixel warning…).  It is **not** a subjective
score.

Validation first
----------------
A lint is only allowed to make an automatic judgement (``authoritative``) once it
has been validated against human ratings:

* Human evaluation set: at least ``VALIDATION_MIN_N`` (= 20) sprites from real
  use cases; a person marks each result "좋음(good)" or "나쁨(bad)".
* Gate: balanced accuracy of the lint's fail prediction against the human "bad"
  label must be >= ``VALIDATION_MIN_ACCURACY`` (= 0.75) and the false-pass rate
  (human said bad, lint passed) <= ``VALIDATION_MAX_FALSE_PASS`` (= 0.20).
* The harness is ``scripts/lint_validate.py`` (reads a labelled JSON, writes
  ``reports/lint_validation.json``).
* Until that file records ``status == "validated_ok"`` every lint output is
  *advisory only*: ``authoritative: false``, and callers must not use it to
  reject or rank a result (the README and the JSON say so).

When a metric disagrees with human judgement, no score is emitted: this module
never emits a numeric quality score at all — only per-check pass/fail, the
measured value, its threshold and a reason code.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np

LINT_VERSION = 1
VALIDATION_MIN_N = 20
VALIDATION_MIN_ACCURACY = 0.75
VALIDATION_MAX_FALSE_PASS = 0.20
VALIDATION_FILE = Path(__file__).resolve().parents[1] / "reports" / "lint_validation.json"

# check id → threshold (all deterministic, measured on the 1× idx grid)
THRESHOLDS = {
    "empty_output": 0,          # opaque cells must be > 0
    "speck_ratio": 0.02,        # isolated 1-cell opaque components / opaque cells
    "checker_ratio": 0.35,      # 2-colour alternating 1x1 pattern share of opaque cells
    "detail_loss_ratio": 0.90,  # cells whose sampled variance collapsed (flat) in busy cells
    "topology_churn_ratio": 0.25,  # topology fixes / cells
    "edge_touch_ratio": 0.60,   # opaque cells on the outer border / border cells
    "palette_overflow": 0,      # palette size above the requested limit
}


def load_validation() -> dict[str, Any]:
    """Read ``reports/lint_validation.json`` (missing → pending)."""
    try:
        d = json.loads(VALIDATION_FILE.read_text(encoding="utf-8"))
        if isinstance(d, dict):
            return d
    except Exception:
        pass
    return {"status": "pending", "n": 0}


def _check(cid: str, ok: bool, value: Any, threshold: Any, reason: str) -> dict[str, Any]:
    return {"id": cid, "pass": bool(ok), "value": value, "threshold": threshold,
            "reason": reason}


def _components4(mask: np.ndarray) -> int:
    """Count 4-connected components of a small boolean mask (Python, exact)."""
    h, w = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    n = 0
    ys, xs = np.nonzero(mask)
    for y0, x0 in zip(ys.tolist(), xs.tolist()):
        if seen[y0, x0]:
            continue
        n += 1
        stack = [(y0, x0)]
        seen[y0, x0] = True
        while stack:
            y, x = stack.pop()
            for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    stack.append((ny, nx))
    return n


def run_lint(
    idx: np.ndarray,
    *,
    palette_size: int | None = None,
    palette_limit: int | None = None,
    topology_fixes: int = 0,
    warnings: list[str] | None = None,
    mixel_warning: dict | None = None,
    cell_var: np.ndarray | None = None,
    validation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministic pass/fail lint for one Stage A result (no score).

    ``idx``: ``(rows, cols)`` uint8, 0 = transparent.  Everything else is
    optional context from the same Stage A run.  The result carries
    ``authoritative`` from the validation record: only ``validated_ok`` may be
    used for an automatic judgement.
    """
    idx = np.asarray(idx)
    rows, cols = int(idx.shape[0]), int(idx.shape[1])
    cells = max(1, rows * cols)
    opaque = idx > 0
    n_opaque = int(opaque.sum())
    warnings = list(warnings or [])
    val = validation if validation is not None else load_validation()
    checks: list[dict[str, Any]] = []

    # 1) empty output
    checks.append(_check("empty_output", n_opaque > 0, n_opaque, "> 0",
                         "ok" if n_opaque > 0 else "no opaque cell"))

    # 2) isolated specks: components of 1 cell
    if n_opaque:
        from .topology import _runs_cc  # noqa: F401  (kept for parity of imports)

        # label 4-connected components of opaque cells via numpy-free BFS on a
        # copy (safe, exact; grids are small in the lint path)
        lab = np.zeros_like(idx, dtype=np.int32)
        cur = 0
        sizes: list[int] = []
        ys, xs = np.nonzero(opaque)
        for y0, x0 in zip(ys.tolist(), xs.tolist()):
            if lab[y0, x0]:
                continue
            cur += 1
            sz = 0
            stack = [(y0, x0)]
            lab[y0, x0] = cur
            while stack:
                y, x = stack.pop()
                sz += 1
                for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                    if 0 <= ny < rows and 0 <= nx < cols and opaque[ny, nx] and not lab[ny, nx]:
                        lab[ny, nx] = cur
                        stack.append((ny, nx))
            sizes.append(sz)
        specks = sum(1 for s in sizes if s == 1)
        speck_ratio = round(specks / n_opaque, 4)
        checks.append(_check(
            "speck_ratio", speck_ratio <= THRESHOLDS["speck_ratio"], speck_ratio,
            THRESHOLDS["speck_ratio"],
            "ok" if speck_ratio <= THRESHOLDS["speck_ratio"]
            else f"{specks} single-cell specks of {n_opaque} opaque cells"))
    else:
        speck_ratio = 0.0
        # v2.5 weekend check 7: keep the checklist's fixed 7-check list even
        # when a check cannot apply (no opaque cell here; a grid smaller than
        # 3x3 for the checker; no cell variance for detail loss).
        checks.append(_check("speck_ratio", True, 0.0, THRESHOLDS["speck_ratio"],
                             "skipped: no opaque cell"))

    # 3) 1x1 two-colour checkerboard share of interior opaque cells
    if rows >= 3 and cols >= 3 and n_opaque:
        a = idx[1:-1, 1:-1]
        up, dn, lf, rt = idx[:-2, 1:-1], idx[2:, 1:-1], idx[1:-1, :-2], idx[1:-1, 2:]
        op = a > 0
        checker = op & (up == dn) & (lf == rt) & (up != a) & (lf != a) & (up == lf)
        chk = round(float(checker.sum()) / n_opaque, 4)
        checks.append(_check("checker_ratio", chk <= THRESHOLDS["checker_ratio"], chk,
                             THRESHOLDS["checker_ratio"],
                             "ok" if chk <= THRESHOLDS["checker_ratio"]
                             else "1x1 two-colour checkerboard cells dominate the sprite"))
    else:
        chk = 0.0
        checks.append(_check("checker_ratio", True, 0.0, THRESHOLDS["checker_ratio"],
                             "skipped: no opaque cell" if not n_opaque
                             else "skipped: grid smaller than 3x3"))

    # 4) detail loss: sampled cell variance collapsed on cells that had structure
    if cell_var is not None:
        cv = np.asarray(cell_var, dtype=np.float64)
        busy = cv > 0.0
        if busy.any():
            lost = round(1.0 - float(busy.sum()) / float(busy.size), 4)
            checks.append(_check("detail_loss_ratio", lost <= THRESHOLDS["detail_loss_ratio"],
                                 lost, THRESHOLDS["detail_loss_ratio"],
                                 "ok" if lost <= THRESHOLDS["detail_loss_ratio"]
                                 else "most cells carry no variance — detail may be lost"))
        else:
            checks.append(_check("detail_loss_ratio", True, 0.0,
                                 THRESHOLDS["detail_loss_ratio"],
                                 "skipped: no cell variance"))
    else:
        checks.append(_check("detail_loss_ratio", True, 0.0,
                             THRESHOLDS["detail_loss_ratio"],
                             "skipped: no cell variance input"))
    # 5) topology churn
    churn = round(float(topology_fixes) / cells, 4)
    checks.append(_check("topology_churn_ratio", churn <= THRESHOLDS["topology_churn_ratio"],
                         churn, THRESHOLDS["topology_churn_ratio"],
                         "ok" if churn <= THRESHOLDS["topology_churn_ratio"]
                         else f"{topology_fixes} topology fixes for {cells} cells"))

    # 6) border touch (sprite cropped at the frame edge)
    border = np.zeros((rows, cols), dtype=bool)
    border[0, :] = border[-1, :] = True
    border[:, 0] = border[:, -1] = True
    nb = int(border.sum())
    edge_touch = round(float((opaque & border).sum()) / max(1, nb), 4)
    checks.append(_check("edge_touch_ratio", edge_touch <= THRESHOLDS["edge_touch_ratio"],
                         edge_touch, THRESHOLDS["edge_touch_ratio"],
                         "ok" if edge_touch <= THRESHOLDS["edge_touch_ratio"]
                         else "sprite touches the frame border (cropped?)"))

    # 7) palette overflow (only when a limit was requested)
    if palette_limit is not None and palette_size is not None:
        over = int(palette_size) - int(palette_limit)
        checks.append(_check("palette_overflow", over <= 0, int(palette_size),
                             int(palette_limit),
                             "ok" if over <= 0 else f"palette {palette_size} > limit {palette_limit}"))

    failed = [c for c in checks if not c["pass"]]
    status = "validated_ok" if val.get("status") == "validated_ok" else "pending"
    return {
        "lint_version": LINT_VERSION,
        "checks": checks,
        "failed": [c["id"] for c in failed],
        "pass": len(failed) == 0,
        "advisory": status != "validated_ok",
        "validation": {"status": status, "n": int(val.get("n", 0) or 0),
                       "accuracy": val.get("accuracy"),
                       "method": "scripts/lint_validate.py — human good/bad labels, "
                                 "balanced accuracy >= 0.75 and false-pass <= 0.20, n >= 20"},
        "warnings": warnings,
        "mixel_warning": mixel_warning,
    }


def validate_labels(labels: list[dict[str, Any]]) -> dict[str, Any]:
    """Validate the lint against human labels: ``[{idx|file, human: "good"|"bad"}]``.

    A label entry may carry ``"lint": {"pass": bool}`` (precomputed) or an
    ``idx`` + optional context for ``run_lint``.  Returns the record written to
    ``reports/lint_validation.json``-shaped dict.
    """
    n = len(labels)
    tp = fp = tn = fn = 0
    for e in labels:
        human_bad = str(e.get("human", "")).lower() in ("bad", "나쁨", "0", "false")
        lint = e.get("lint")
        if lint is None and "idx" in e:
            lint = run_lint(np.asarray(e["idx"]), validation={"status": "pending"})
        lint_bad = (not bool(lint.get("pass", True))) if lint is not None else False
        if human_bad and lint_bad:
            tp += 1
        elif human_bad and not lint_bad:
            fn += 1
        elif (not human_bad) and lint_bad:
            fp += 1
        else:
            tn += 1
    bad_n = tp + fn
    good_n = tn + fp
    tpr = tp / bad_n if bad_n else 0.0
    tnr = tn / good_n if good_n else 0.0
    accuracy = round((tpr + tnr) / 2.0, 4) if (bad_n and good_n) else 0.0
    false_pass = round(fn / bad_n, 4) if bad_n else 0.0
    ok = (n >= VALIDATION_MIN_N and accuracy >= VALIDATION_MIN_ACCURACY
          and false_pass <= VALIDATION_MAX_FALSE_PASS)
    return {
        "status": "validated_ok" if ok else "pending",
        "n": n,
        "n_bad": bad_n,
        "n_good": good_n,
        "confusion": {"tp": tp, "fp": fp, "tn": tn, "fn": fn},
        "accuracy": accuracy,
        "false_pass_rate": false_pass,
        "thresholds": {"min_n": VALIDATION_MIN_N, "min_accuracy": VALIDATION_MIN_ACCURACY,
                       "max_false_pass": VALIDATION_MAX_FALSE_PASS},
        "lint_version": LINT_VERSION,
    }
