"""v2.5 (2.0 Step 6): validate the deterministic quality lint against humans.

Usage
  python3 scripts/lint_validate.py labels.json [--out reports/lint_validation.json]
  python3 scripts/lint_validate.py --init-template labels.json [--n 20]

``labels.json`` — a list of entries, each one a Stage A result a person rated:

  {"file": "dragon.png", "human": "good" | "bad",
   "pitch": 3.0, "palette_size": 16,          # optional Stage A options
   "idx": [[...], ...]}                       # optional: the 1× index grid
                                              # (rows x cols, 0 = transparent)

  * When ``idx`` is present the lint is run on it (other keys are passed as
    context).  Without ``idx`` the entry must carry ``"lint": {"pass": bool}``
    (precomputed).
  * ``human`` is the person's overall verdict: "good" (usable) or "bad"
    (defective).

Gate (set before the lint is written; see ``gridlock/lint.py``):
  n >= 20, balanced accuracy >= 0.75, false-pass rate <= 0.20.
Passing writes ``status: validated_ok`` — only then may the lint be used for an
automatic judgement.  Otherwise ``status: pending`` and the lint stays advisory.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gridlock.lint import VALIDATION_FILE, run_lint, validate_labels  # noqa: E402


def _entry_lint(e: dict) -> dict:
    lint = e.get("lint")
    if lint is not None:
        return lint
    if "idx" in e:
        import numpy as np

        return run_lint(
            np.asarray(e["idx"]),
            palette_size=e.get("palette_size"),
            palette_limit=e.get("palette_limit"),
            topology_fixes=int(e.get("topology_fixes", 0)),
            warnings=e.get("warnings") or [],
            validation={"status": "pending"},
        )
    raise ValueError("entry needs 'idx' or 'lint'")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("labels")
    ap.add_argument("--out", default=str(VALIDATION_FILE))
    ap.add_argument("--init-template", action="store_true")
    ap.add_argument("--n", type=int, default=20)
    a = ap.parse_args(argv)
    p = Path(a.labels)
    if a.init_template:
        tpl = [{"file": f"sample_{i:02d}.png", "human": "", "lint": {"pass": None}}
               for i in range(a.n)]
        p.write_text(json.dumps(tpl, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"template: {p} ({a.n} entries) — fill 'human' with good/bad and add the lint"
              " result (or the idx grid), then run without --init-template")
        return 0
    labels = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(labels, list) or not labels:
        print("labels must be a non-empty JSON list", file=sys.stderr)
        return 2
    for e in labels:
        if "lint" not in e and "idx" in e:
            e["lint"] = {"pass": _entry_lint(e).get("pass", False)}
    rec = validate_labels(labels)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    print(json.dumps(rec, ensure_ascii=False))
    return 0 if rec["status"] == "validated_ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
