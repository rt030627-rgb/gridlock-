## Summary

<!-- What does this PR change and why? -->

## Checklist

- [ ] `python3 -m pytest -q` passes locally (301 passed on v0.5.8)
- [ ] `python3 scripts/check_golden.py --check` reports `168 cases, 0 diff`
- [ ] `python3 scripts/check_licenses.py` passes (0 copyleft dependencies)
- [ ] Behaviour/spec changes are recorded in `SPEC_AMENDMENTS.md` (A-NN entry) when applicable
- [ ] Evaluation-set benchmarks were not tuned (`grid_exact` gate ≥ 80% untouched; `split=evaluation` never used for tuning)
- [ ] Docs updated if user-facing (`README.md` / `README.ko.md` / `README.ja.md` / `README.zh-CN.md`, `CHANGELOG.md`)

## Notes for reviewers

<!-- Anything worth calling out: trade-offs, screenshots, follow-up work. -->
