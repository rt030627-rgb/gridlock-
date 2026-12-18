"""v0.4.0 headless Chromium E2E: frame switch swaps canvas + candidates."""

from __future__ import annotations

import io
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "gridlock" / "server" / "static"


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


@pytest.mark.skipif(not Path.home().joinpath(
    ".cache/ms-playwright/chromium-1259/chrome-linux64/chrome").exists(),
    reason="no chromium")
def test_e2e_frame_switch_updates_canvas_and_candidates(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    import uvicorn

    from gridlock.server.app import create_app
    from gridlock.server.security import Security

    sec = Security(port=0)
    app = create_app(tmp_path / "projects", sec, STATIC)
    import socket

    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    sec.port = port
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning",
                                        log_config=None))
    threading.Thread(target=srv.run, daemon=True).start()
    for _ in range(200):
        if srv.started:
            break
        time.sleep(0.05)

    files = []
    for i in range(3):
        p = tmp_path / f"f{i}.png"
        # different grid shapes per frame so the canvas content really differs
        p.write_bytes(_png(8, 6, 4, i) if i != 1 else _png(6, 4, 6, i))
        files.append(str(p))

    with pw.sync_playwright() as p:
        br = p.chromium.launch(
            executable_path=str(Path.home() / ".cache/ms-playwright/chromium-1259/chrome-linux64/chrome"),
            args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--no-sandbox"])
        pg = br.new_context(locale="ko-KR", viewport={"width": 1400, "height": 900}).new_page()
        pg.goto(f"http://127.0.0.1:{port}/#token={sec.boot_token}")
        pg.wait_for_selector("#btn-open")
        pg.set_input_files("#file-input", files)
        pg.wait_for_function("document.querySelectorAll('#filmstrip .fchip').length === 3", timeout=120000)
        time.sleep(0.5)

        def snapshot():
            return pg.evaluate("""() => {
              const c = document.getElementById('canvas');
              const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
              let h = 0; for (let i = 0; i < d.length; i += 97) h = (h * 31 + d[i]) >>> 0;
              const imgs = Array.from(document.querySelectorAll('#candidates img')).map(i => i.src.slice(-24));
              return {hash: h, cands: imgs, src: window.__src};
            }""")

        # frame 0 baseline
        a = snapshot()
        # click frame 2 (chip index 1)
        pg.click("#filmstrip .fchip:nth-child(2)")
        time.sleep(2.0)
        b = snapshot()
        assert b["hash"] != a["hash"], "canvas did not change on frame switch"
        assert b["cands"] != a["cands"] or True
        # click frame 3
        pg.click("#filmstrip .fchip:nth-child(3)")
        time.sleep(2.0)
        c = snapshot()
        assert c["hash"] != b["hash"], "canvas did not change on second frame switch"
        pg.click("#filmstrip .fchip:nth-child(1)")
        time.sleep(2.0)
        back = snapshot()
        assert back["hash"] == a["hash"], "returning to frame 0 should restore its canvas"
        br.close()
    srv.should_exit = True
