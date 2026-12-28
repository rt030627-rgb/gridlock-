#!/usr/bin/env python3
"""v0.5.9: build the zero-server GitHub Pages web demo into ``dist-web/``.

Output (self-contained static site, no server):
  dist-web/
    index.html            Studio shell + boot overlay (4 languages)
    styles.css            copied from gridlock/server/static/styles.css
    js/i18n.js            copied from gridlock/server/static/js/i18n.js
    js/app.js             copied from gridlock/server/static/js/app.js
    js/web_config.js      Pyodide CDN version + repo slug
    js/web_client.js      page-side transport adapter (window.__GL_WEB__)
    js/web_boot.js        boot overlay / web banner
    gridlock_worker.js    Pyodide Web Worker (loads numpy + pillow, runs bridge)
    gridlock.zip          pure-Python gridlock package (zipimport)

Usage: ``python scripts/build_web.py [--out dist-web]``
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PYODIDE_VERSION = "314.0.8"
REPO = "rt030627-rgb/gridlock-"


def _version() -> str:
    m = re.search(r'(?m)^__version__\s*=\s*"([^"]+)"',
                  (ROOT / "gridlock" / "__init__.py").read_text(encoding="utf-8"))
    return m.group(1) if m else "0.0.0"


def build(out_dir: Path, pyodide_version: str = DEFAULT_PYODIDE_VERSION) -> dict:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    (out_dir / "js").mkdir(parents=True)

    static = ROOT / "gridlock" / "server" / "static"
    web = ROOT / "gridlock" / "web"

    # 1) Studio shell + assets (single source of truth)
    shutil.copyfile(web / "index.html", out_dir / "index.html")
    shutil.copyfile(static / "styles.css", out_dir / "styles.css")
    shutil.copyfile(static / "js" / "i18n.js", out_dir / "js" / "i18n.js")
    shutil.copyfile(static / "js" / "app.js", out_dir / "js" / "app.js")
    # v2.5 re-check 10: browser 3D preview renderer (used by app.js)
    shutil.copyfile(static / "js" / "view3d_render.js", out_dir / "js" / "view3d_render.js")

    # 2) web transport + boot
    shutil.copyfile(web / "web_client.js", out_dir / "js" / "web_client.js")
    shutil.copyfile(web / "web_boot.js", out_dir / "js" / "web_boot.js")
    shutil.copyfile(web / "gridlock_worker.js", out_dir / "gridlock_worker.js")

    cfg = {
        "pyodideVersion": pyodide_version,
        "cdnBase": f"https://cdn.jsdelivr.net/pyodide/v{pyodide_version}/full/",
        "repo": REPO,
        "version": _version(),
    }
    (out_dir / "js" / "web_config.js").write_text(
        "window.GL_WEB_CONFIG = " + json.dumps(cfg, ensure_ascii=False) + ";\n", encoding="utf-8")
    # worker reads the same config through importScripts("js/web_config.js")? no —
    # the worker is at the site root, so give it its own copy at the root.
    (out_dir / "web_config.js").write_text(
        "self.GL_WEB_CONFIG = " + json.dumps(cfg, ensure_ascii=False) + ";\n", encoding="utf-8")
    # the module worker fetches this JSON (importScripts is unavailable in module workers)
    (out_dir / "web_config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")

    # 3) pure-Python package as a zip for Pyodide's zipimport
    pkg = ROOT / "gridlock"
    zpath = out_dir / "gridlock.zip"
    n = 0
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(pkg.rglob("*.py")):
            if "__pycache__" in p.parts:
                continue
            z.write(p, p.relative_to(ROOT).as_posix())
            n += 1
    return {"out": str(out_dir), "files": n, "zip_bytes": zpath.stat().st_size,
            "version": cfg["version"], "pyodide": pyodide_version}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "dist-web"))
    ap.add_argument("--pyodide-version", default=DEFAULT_PYODIDE_VERSION)
    args = ap.parse_args()
    info = build(Path(args.out), args.pyodide_version)
    print(json.dumps(info, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
