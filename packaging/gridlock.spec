# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the GridLock desktop app (A-19, onedir build).

Build:  pyinstaller packaging/gridlock.spec --noconfirm
Output: dist/GridLock/GridLock[.exe]  (Windows/Linux) or dist/GridLock.app (macOS)

Notes
-----
* onedir, UPX off, macOS strip off (bundle integrity).
* ``datas`` uses SPECPATH absolute paths so the build works from any cwd.
* No ``websockets`` hiddenimport: the studio never opens a WebSocket (the
  /ws/jobs route exists for API compatibility only). Explicitly excluded.
* pytest / tkinter / matplotlib are excluded from the bundle.
"""

import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

SPEC_DIR = Path(SPECPATH).resolve()
ROOT = SPEC_DIR.parent

datas = [
    (str(ROOT / "gridlock" / "server" / "static"), "gridlock/server/static"),
    (str(SPEC_DIR / "icon.ico"), "."),
]
if (SPEC_DIR / "icon.icns").exists():
    datas.append((str(SPEC_DIR / "icon.icns"), "."))

hiddenimports = [
    "gridlock.server.app",
    "gridlock.server.studio",
    "gridlock.server.bridge",
    "gridlock.server.smoke",
    "gridlock.server.security",
    "gridlock.server.store",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "multipart",
]

# pywebview + platform backends
try:
    datas += collect_data_files("webview")
except Exception:
    pass
for mod in ("webview", "webview.platforms", "webview.platforms.winforms",
            "webview.platforms.edgechromium", "webview.platforms.cocoa",
            "webview.platforms.gtk", "pythonnet", "clr_loader", "bottle"):
    try:
        if mod in ("webview",):
            hiddenimports += collect_submodules(mod)
        else:
            __import__(mod)
            hiddenimports.append(mod)
    except Exception:
        pass

# v0.2.5 Step 4: bundle diet — drop test suites / caches / locale trees that
# creep in through collect_data_files (webview ships its own tests).
datas = [d for d in datas
         if not any(part in ("tests", "test", "testsuite", "__pycache__", "locale", "locales")
                    for part in str(d[0]).replace("\\", "/").split("/"))]

excludes = [
    "pytest",
    "pip",
    "setuptools",
    "wheel",
    "tkinter",
    "matplotlib",
    "websockets",   # A-19: the studio UI does not use WebSockets
    "scipy",        # A-19 (P0-3): scipy was removed from the core
    "IPython",
    "notebook",
    "PIL.ImageQt",
]

a = Analysis(
    [str(SPEC_DIR / "entrypoint.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

# v0.2.5 Step 4: bundle diet — strip test packages / locale trees that pull
# into a.datas through package data collection.
_DROP = ("tests", "test", "testsuite", "__pycache__", "locale", "locales")
a.datas = [d for d in a.datas
           if not any(part in _DROP for part in str(d[0]).replace("\\", "/").split("/"))]
a.binaries = [b for b in a.binaries
              if not any(part in ("locale", "locales", "__pycache__")
                         for part in str(b[0]).replace("\\", "/").split("/"))]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="GridLock",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(SPEC_DIR / "icon.ico") if os.name == "nt" else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="GridLock",
)

if os.sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="GridLock.app",
        icon=str(SPEC_DIR / "icon.icns"),
        bundle_identifier="io.github.rt030627.gridlock",
        info_plist={
            "CFBundleName": "GridLock",
            "CFBundleDisplayName": "GridLock",
            "CFBundleShortVersionString": "0.2.5",
            "CFBundleVersion": "0.2.5",
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "12.0",
        },
    )
