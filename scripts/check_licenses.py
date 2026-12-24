#!/usr/bin/env python3
"""Dependency licence audit: walk the project's own dependency closure and fail on copyleft.

Only the closure of the declared runtime/dev dependencies is audited (the VM has
unrelated system packages such as chardet which are not part of GridLock).
"""
from __future__ import annotations

import re
import sys

COPYLEFT_MARKERS = ("GPL", "AGPL", "LGPL", "GNU General Public", "GNU Lesser", "GNU Affero")
ROOT_DEPS = ("Pillow", "numpy", "fastapi", "uvicorn", "httpx", "python-multipart", "pywebview")
# Optional extras (``pip install "gridlock[mcp]"``): audited when installed, skipped otherwise.
OPTIONAL_DEPS = ("mcp",)

NORM = re.compile(r"[-_.]+")


def _norm(name: str) -> str:
    return NORM.sub("-", name).lower()


def _req_name(req: str) -> str:
    m = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", req)
    return _norm(m.group(1)) if m else ""


def closure() -> dict:
    import importlib.metadata as md

    dists = {}
    for dist in md.distributions():
        name = dist.metadata.get("Name")
        if not name:
            continue
        dists[_norm(name)] = dist

    seen: dict[str, object] = {}
    # A-19: a declared root dependency that is not installed must fail the audit
    # (previously an uninstalled root silently dropped out of the closure).
    missing = [_norm(r) for r in ROOT_DEPS if _norm(r) not in dists]
    if missing:
        raise SystemExit("FAIL: declared root dependencies not installed: " + ", ".join(missing))
    roots = list(ROOT_DEPS) + [r for r in OPTIONAL_DEPS if _norm(r) in dists]
    stack = [_norm(r) for r in roots]
    while stack:
        n = stack.pop()
        if n in seen:
            continue
        d = dists[n]
        seen[n] = d
        for req in d.requires or []:
            # skip conditional extras (e.g. "; extra == 'x'")
            if "extra ==" in req:
                continue
            rn = _req_name(req)
            if rn and rn in dists and rn not in seen:
                stack.append(rn)
    return seen


def main() -> int:
    seen = closure()
    bad = []
    for n, d in sorted(seen.items()):
        lic = (d.metadata.get("License") or "").strip()
        cls = " | ".join(d.metadata.get_all("Classifier") or [])
        lic_cls = [c for c in (d.metadata.get_all("Classifier") or [])
                   if c.startswith("License ::")]
        # When the package declares an OSI licence classifier, that is its own
        # licence. (Some packages embed bundled third-party notice text in the
        # License field which mentions GPL/LGPL while the package itself is
        # BSD/MIT.)
        if lic_cls:
            blob = " | ".join(lic_cls).upper()
        else:
            blob = (lic + " " + cls).upper()
        if any(m in blob for m in COPYLEFT_MARKERS):
            bad.append((n, lic[:120]))
    print(f"closure packages audited: {len(seen)}")
    print("  " + ", ".join(sorted(seen)))
    if bad:
        for n, lic in bad:
            print("COPYLEFT:", n, "-", lic)
        print(f"FAIL: {len(bad)} copyleft dependency(ies) in closure")
        return 1
    print("OK: 0 copyleft dependencies (GPL/LGPL/AGPL) in dependency closure")
    return 0


if __name__ == "__main__":
    sys.exit(main())
