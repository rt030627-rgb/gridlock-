"""v0.6.5: Comfy Registry metadata (metadata only — no publish, no API key)."""

from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_tool_comfy_metadata():
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    comfy = data["tool"]["comfy"]
    assert comfy["PublisherId"] == "rt030627-rgb"
    assert comfy["DisplayName"] == "GridLock"
    assert data["project"]["name"] == "gridlock"
    import gridlock
    assert data["project"]["version"] == gridlock.__version__  # single source, not a frozen number
    assert data["project"]["urls"]["Repository"] == "https://github.com/rt030627-rgb/gridlock-"


def test_comfyignore_excludes_dev_only_paths():
    lines = [
        line.strip()
        for line in (ROOT / ".comfyignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    for pattern in ("tests/", "scripts/", "docs/", "reports/", "gridlock/web/",
                    "gridlock/server/static/", "packaging/", ".github/"):
        assert pattern in lines, pattern
    # runtime entry points and core stay in the archive
    for keep in ("__init__.py", "gridlock/comfyui/nodes.py", "gridlock/pipeline.py",
                 "pyproject.toml", "LICENSE", "README.md"):
        assert keep not in lines
