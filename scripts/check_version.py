#!/usr/bin/env python3
"""Version single-source check (A-19).

``pyproject.toml`` version == ``gridlock/__init__.py`` ``__version__`` == git tag
(``v0.2.0`` -> ``0.2.0``). Exits 1 on any mismatch.

Usage: ``python scripts/check_version.py [--tag v0.2.0]``
  --tag  explicit tag (default: ``$GITHUB_REF_NAME`` if it starts with ``v``;
         otherwise skipped with a note, unless ``--require-tag`` is given).
         ``git describe`` on HEAD is deliberately not used: the working tree can
         carry an older tag while the version is already bumped (v0.2.0 work on the
         v0.1.5 tag), and CI always passes the tag ref explicitly.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def pyproject_version() -> str:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    m = re.search(r'(?m)^version\s*=\s*"([^"]+)"', text)
    if not m:
        raise SystemExit("FAIL: no version in pyproject.toml")
    return m.group(1)


def init_version() -> str:
    text = (ROOT / "gridlock" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'(?m)^__version__\s*=\s*"([^"]+)"', text)
    if not m:
        raise SystemExit("FAIL: no __version__ in gridlock/__init__.py")
    return m.group(1)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default=None)
    ap.add_argument("--require-tag", action="store_true")
    args = ap.parse_args()

    pv = pyproject_version()
    iv = init_version()
    print(f"pyproject.toml version: {pv}")
    print(f"gridlock/__init__.py   : {iv}")
    ok = True
    if pv != iv:
        print(f"FAIL: version mismatch pyproject ({pv}) != __init__ ({iv})")
        ok = False

    tag = args.tag
    if tag is None:
        env_ref = os.environ.get("GITHUB_REF_NAME", "")
        tag = env_ref if env_ref.startswith("v") else None
    if tag:
        tv = tag[1:] if tag.startswith("v") else tag
        print(f"git tag                : {tag} -> {tv}")
        if tv != pv:
            print(f"FAIL: tag version ({tv}) != package version ({pv})")
            ok = False
    elif args.require_tag:
        print("FAIL: no git tag given/found and --require-tag was set")
        ok = False
    else:
        print("note: no git tag on HEAD — tag check skipped")

    print("OK: version single source consistent" if ok else "FAIL: version check failed")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
