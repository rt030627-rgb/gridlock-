# --- 2.5 weekend self-check round 6 (2026-12-28 morning) --------------------------
# Found while checking the Studio 3D panel in headless Chromium:
#   * the 3D preview <img class="view3d-canvas"> had a class but no CSS rule, so
#     the preview rendered at its native 256/512 px inside the 248 px right panel
#     (panel scrollWidth 268 / 524 vs clientWidth 247): a horizontal scrollbar
#     appeared and the preview was clipped.  Fit it to the panel (max-width:100%)
#     and keep nearest sampling.
#   * after a palette edit (picker or palette undo/redo) the 3D preview kept the
#     old colours — pushPalette() never asked refreshView3d() to re-render, even
#     though the server render already reads the edited palette.

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_view3d_preview_canvas_rule_fits_panel():
    css = (ROOT / "gridlock" / "server" / "static" / "styles.css").read_text(encoding="utf-8")
    m = re.search(r"\.view3d-canvas[^{]*\{([^}]*)\}", css)
    assert m, "no .view3d-canvas CSS rule"
    body = m.group(1)
    assert "max-width" in body and "100%" in body
    assert "image-rendering" in body and "pixelated" in body


def test_view3d_preview_img_uses_the_canvas_class_in_both_shells():
    for rel in ("gridlock/server/static/index.html", "gridlock/web/index.html"):
        html = (ROOT / rel).read_text(encoding="utf-8")
        tag = re.search(r'<img[^>]*id="view3d-img"[^>]*>', html)
        assert tag, rel
        assert 'class="view3d-canvas"' in tag.group(0), rel


def test_palette_edit_refreshes_the_3d_preview():
    js = (ROOT / "gridlock" / "server" / "static" / "js" / "app.js").read_text(encoding="utf-8")
    start = js.index("async function pushPalette()")
    block = js[start:js.index("// ---- candidates", start)]
    assert "refreshView3d" in block
