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


def _tag_matches(tag_version: str, pkg_version: str) -> bool:
    """Accept a pre-release tag for a PEP 440 pre-release package version.

    e.g. tag ``v0.6.0-preview`` (PEP 440 normalizes ``0.6.0-preview`` to
    ``0.6.0rc0``) matches package version ``0.6.0rc1`` — same base release,
    both pre-releases. Stable tags still require an exact match.
    """
    try:
        from packaging.version import InvalidVersion, Version
    except Exception:  # pragma: no cover - packaging missing
        return False
    try:
        tv = Version(tag_version)
        pv = Version(pkg_version)
    except InvalidVersion:
        return False
    if tv == pv:
        return True
    return (
        tv.base_version == pv.base_version
        and tv.is_prerelease
        and pv.is_prerelease
        and "preview" in tag_version.lower()
    )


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
        if tv != pv and not _tag_matches(tv, pv):
            print(f"FAIL: tag version ({tv}) != package version ({pv})")
            ok = False
        elif tv != pv:
            print(f"note: pre-release tag {tag} accepted for package version {pv}")
    elif args.require_tag:
        print("FAIL: no git tag given/found and --require-tag was set")
        ok = False
    else:
        print("note: no git tag on HEAD — tag check skipped")

    print("OK: version single source consistent" if ok else "FAIL: version check failed")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
