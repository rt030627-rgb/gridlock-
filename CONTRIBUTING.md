# Contributing to GridLock

Thanks for wanting to help. GridLock is a small, deterministic Python project; a few conventions keep it predictable.

## Development setup

```bash
git clone https://github.com/rt030627-rgb/gridlock-.git
cd gridlock-
python3 -m venv .venv && source .venv/bin/activate
pip install -e . pytest
pip install fastapi uvicorn httpx python-multipart   # for the studio server tests
```

## Checks before a PR

```bash
python3 -m pytest tests/ -q            # all tests must pass (301 passed on v0.5.8)
python3 scripts/check_golden.py --check  # 168 golden cases, 0 diff
python3 scripts/check_licenses.py      # 0 copyleft in the dependency closure
```

Optional, slower:

```bash
python3 scripts/gate_a2_eval.py        # Gate A2 grid_exact >= 80%
python3 scripts/perf_budget.py         # M2 performance budget p95
```

## Rules

- **Deterministic output.** Stage A must be reproducible byte-for-byte: no wall-clock, no unseeded randomness. Use `gridlock/rng.py` (SplitMix64) when you need choice.
- **Do not tune on the evaluation set.** Grid-recovery tuning happens on the **calibration** split only; the evaluation split (`split=evaluation`) is for reporting only and is never touched by a change. The `split=real` inputs stay local (gitignored) — an image is only added to the public evaluation set with the reporter's explicit consent (the `quality_case` issue form has that checkbox). Never lower the Gate thresholds (Gate A2 `grid_exact` ≥ 80%) to make a change pass.
- **Golden corpus stays at 0 diff.** `python3 scripts/check_golden.py --check` must print `168 cases, 0 diff` unless the change is a recorded, intentional improvement in `SPEC_AMENDMENTS.md`.
- **Zero Copyleft.** The dependency closure (core: Pillow, numpy) must stay MIT / Apache-2.0 / BSD. `check_licenses.py` audits it; do not add a GPL/LGPL/AGPL package.
- **Engine vs. docs.** Documentation, issue forms and assets changes must not touch `gridlock/` engine code or rebuild binaries.
- **Spec changes live in `SPEC_AMENDMENTS.md`.** If you find the spec ambiguous, add an `A-NN` entry describing the symptom, the decision and the measurement — do not edit the frozen spec.
- **Licence policy.** Dependencies must be MIT, Apache-2.0 or BSD (no GPL/LGPL/AGPL). Run `scripts/check_licenses.py`.
- **Security.** The studio binds to `127.0.0.1` only. Keep the static allow-list, `#token=` session exchange, `If-Match` on state changes and Origin checks intact; see `SECURITY.md`.
- **No external CDN / framework** in the studio front end (vanilla JS + CSS only).

## Issue forms

Issues use GitHub Issue Forms in `.github/ISSUE_TEMPLATE/` (`bug_report.yml`, `quality_case.yml`, `feature_request.yml`, `config.yml`). Keep them valid YAML; `python3 -c "import yaml; yaml.safe_load(open('.github/ISSUE_TEMPLATE/bug_report.yml'))"` is enough to check.

## Commit / PR

- Keep commits focused; reference the `A-NN` amendment when one applies.
- Fill in the PR template checklist and mention the benchmark numbers you measured.
