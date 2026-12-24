"""v0.4.1 headless Chromium E2E: frame isolation, undo separation, append."""

from __future__ import annotations

import io
import socket
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "gridlock" / "server" / "static"
CHROME = Path.home() / ".cache/ms-playwright/chromium-1259/chrome-linux64/chrome"


def _png(cols, rows, k, seed):
    from PIL import Image

    arr = np.full((rows * k, cols * k, 4), 255, dtype=np.uint8)
    for cy in range(rows):
        for cx in range(cols):
            if 1 <= cx < cols - 1 and 1 <= cy < rows - 1:
                c = (230, 140, 20) if (cx + cy + seed) % 2 == 0 else (20, 20, 24)
                arr[cy * k:(cy + 1) * k, cx * k:(cx + 1) * k, :3] = c
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


def _open_all_sections(pg):
    """v0.6.5: right panel sections start collapsed; open them for the test."""
    pg.evaluate("""() => {
      document.querySelectorAll('#right-panel .acc').forEach(s => {
        if (!s.classList.contains('open')) {
          const h = s.querySelector('.acc-head'); if (h) h.click();
        }
      });
    }""")
    pg.wait_for_timeout(80)


def _serve(tmp_path):
    import uvicorn
    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    sec = Security(port=0)
    app = create_app(tmp_path / "projects", sec, STATIC)
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    sec.port = port
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                                        log_level="warning", log_config=None))
    threading.Thread(target=srv.run, daemon=True).start()
    for _ in range(200):
        if srv.started:
            break
        time.sleep(0.05)
    return srv, port, sec


def _canvas_hash(pg):
    return pg.evaluate("""() => {
      const c = document.getElementById('canvas');
      const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
      let h = 0; for (let i = 0; i < d.length; i += 97) h = (h * 31 + d[i]) >>> 0;
      return h;
    }""")


@pytest.mark.skipif(not CHROME.exists(), reason="no chromium")
def test_e2e_frame_isolation_and_append(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    srv, port, sec = _serve(tmp_path)
    f = [tmp_path / f"a{i}.png" for i in range(3)]
    f[0].write_bytes(_png(8, 6, 4, 0))
    f[1].write_bytes(_png(6, 4, 6, 1))
    f[2].write_bytes(_png(5, 5, 5, 2))
    try:
        with pw.sync_playwright() as p:
            br = p.chromium.launch(executable_path=str(CHROME),
                                   args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--no-sandbox"])
            pg = br.new_context(locale="ko-KR", viewport={"width": 1400, "height": 900}).new_page()
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{port}/#token={sec.boot_token}")
            pg.wait_for_selector("#btn-open")
            _open_all_sections(pg)
            # upload 2 files -> multi-frame project (0 + one added frame)
            pg.set_input_files("#file-input", [str(f[0]), str(f[1])])
            pg.wait_for_function("document.querySelectorAll('#filmstrip .fchip').length === 2", timeout=120000)
            time.sleep(0.6)
            # uploadBlob loads frame 0 then addSheetFiles selects frame f1; go to frame 0
            pg.click("#filmstrip .fchip:nth-child(1)")
            time.sleep(1.5)
            # --- frame 1: verify grid, apply pitch 1,1
            pg.select_option("#manual-kind", "pitch")
            pg.fill("#manual-a", "1")
            pg.fill("#manual-b", "1")
            pg.click("#manual-apply")
            pg.wait_for_function("document.getElementById('manual-status').textContent.indexOf('pitch 1') >= 0", timeout=60000)
            time.sleep(0.6)
            st0 = pg.evaluate("({cols: state_cols()})") if False else None
            f0_info = pg.evaluate("({cols: window.__gl ? 0 : document.getElementById('info').textContent})")
            # --- switch to frame 2 -> independent state, canvas changes
            pg.click("#filmstrip .fchip:nth-child(2)")
            time.sleep(2.0)
            h2 = _canvas_hash(pg)
            # frame 2 must NOT show direct input pitch 1 for frame 1's manual state
            ms = pg.inner_text("#manual-status")
            assert "pitch 1" not in ms, ms
            # apply pitch 1,1 on frame 2 too, then check frame 1 keeps its own result
            pg.select_option("#manual-kind", "pitch")
            pg.fill("#manual-a", "1")
            pg.fill("#manual-b", "1")
            pg.click("#manual-apply")
            pg.wait_for_function("document.getElementById('manual-status').textContent.indexOf('pitch 1') >= 0", timeout=60000)
            time.sleep(0.6)
            # back to frame 1: manual pitch 1,1 still restored in the inputs
            pg.click("#filmstrip .fchip:nth-child(1)")
            time.sleep(2.0)
            assert pg.input_value("#manual-a") == "1.00" or pg.input_value("#manual-a") == "1"
            assert pg.input_value("#manual-b") == "1.00" or pg.input_value("#manual-b") == "1"
            # --- append with "+ 프레임 추가": 2 -> 3 frames, existing untouched
            pg.set_input_files("#frame-input", [str(f[2])])
            pg.wait_for_function("document.querySelectorAll('#filmstrip .fchip').length === 3", timeout=120000)
            time.sleep(0.8)
            assert pg.evaluate("document.querySelectorAll('#filmstrip .fchip').length") == 3
            # active frame is the new one (3rd)
            assert pg.evaluate("document.querySelector('#filmstrip .fchip.active .fnum').textContent") == "3"
            # --- per-frame undo isolation: edit palette on frame 3 then undo
            def swatch_colors():
                return pg.evaluate("Array.from(document.querySelectorAll('#palette .swatch')).slice(1).map(d => d.style.background)")

            frame3_pal = swatch_colors()
            pg.click("#palette .swatch:nth-child(2)")          # attaches onchange to #color-input
            pg.evaluate("""() => {
              const inp = document.getElementById('color-input');
              inp.value = '#112233';
              inp.dispatchEvent(new Event('change'));
            }""")
            time.sleep(0.8)
            edited_pal = swatch_colors()
            assert edited_pal != frame3_pal and edited_pal[0] == "rgb(17, 34, 51)"
            pg.click("#undo-btn")
            time.sleep(0.8)
            assert swatch_colors() == frame3_pal
            # frame 1 keeps its own palette (no change leaked from frame 3)
            pg.click("#filmstrip .fchip:nth-child(1)")
            time.sleep(1.5)
            assert swatch_colors() == frame3_pal

            # --- Pixelize target slider max follows the source size            # --- Pixelize target slider max follows the source size
            pg.click("#mode-group button[data-mode='pixelize']")
            mx = pg.evaluate("document.getElementById('target-size').max")
            assert int(mx) <= 256
            # applying a manual grid in Pixelize switches back to Snap
            pg.select_option("#manual-kind", "grid")
            pg.click("#manual-apply")
            time.sleep(1.0)
            assert pg.evaluate("document.querySelector('#mode-group .seg.active') ? document.querySelector('#mode-group .seg.active').dataset.mode : null") == "snap"
            assert not errs, errs[:3]
            br.close()
    finally:
        srv.should_exit = True
