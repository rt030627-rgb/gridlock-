#!/usr/bin/env python3
"""Representative benchmark matrix for GridLock (2027-01-01).

Measures wall time, peak RSS and output size for every CLI feature on four
representative inputs:

  * small   64x64 sprite (pixel art, transparent background)
  * large   1024x1024 (16x upscaled scene, opaque)
  * dragon  docs/assets/08_aseprite_dragon.png (2048x1222, the owner's case)
  * gif     480x270, 64 frames, 32 colours (synthetic, deterministic)

Every case runs in its own Python process (``--one <id>``) so the peak RSS is
that case's own ``ru_maxrss`` and the timing is a cold CLI run (interpreter
start-up included).  The parent prints a Markdown table and writes JSON.

Usage:
  python3 scripts/bench_matrix.py                 # all cases, table + reports/bench_matrix.json
  python3 scripts/bench_matrix.py --json out.json
  python3 scripts/bench_matrix.py --only snap_small,animate_gif_remove
"""

from __future__ import annotations

import argparse
import json
import resource
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DRAGON = ROOT / "docs" / "assets" / "08_aseprite_dragon.png"

# --------------------------------------------------------------------------- inputs


def make_small() -> Image.Image:
    """64x64 pixel-art sprite: transparent background, 6 opaque colours."""
    a = np.zeros((64, 64, 4), dtype=np.uint8)
    yy, xx = np.mgrid[0:64, 0:64]
    body = (yy >= 20) & (yy < 52) & (np.abs(xx - 32) <= 14)
    head = ((yy - 22) ** 2 + (xx - 32) ** 2) <= 14 ** 2
    legs = (yy >= 52) & (yy < 60) & ((np.abs(xx - 24) < 5) | (np.abs(xx - 40) < 5))
    a[body | head | legs] = (70, 120, 210, 255)
    a[(body & (yy >= 36)) | legs] = (40, 80, 160, 255)
    a[head & (yy < 26)] = (120, 190, 250, 255)
    a[(yy >= 20) & (yy < 24) & (np.abs(xx - 26) < 2)] = (20, 20, 30, 255)
    a[(yy >= 20) & (yy < 24) & (np.abs(xx - 38) < 2)] = (20, 20, 30, 255)
    a[(yy >= 30) & (yy < 33) & (np.abs(xx - 32) < 5)] = (240, 220, 90, 255)
    return Image.fromarray(a, "RGBA")


def make_large() -> Image.Image:
    """1024x1024: 16x nearest upscale of the small sprite on a solid background."""
    small = make_small()
    bg = Image.new("RGBA", (64, 64), (52, 60, 84, 255))
    bg.alpha_composite(small)
    return bg.resize((1024, 1024), Image.NEAREST)


def make_gif(path: Path) -> None:
    """480x270, 64 frames, 32 colours: static floor tiles + pillar, moving sprite
    with a glow ring (same recipe as the 3.0 animate benchmark fixture)."""
    w, h, pitch, n_frames = 480, 270, 6, 64
    frames = []
    for i in range(n_frames):
        a = np.zeros((h, w, 3), dtype=np.uint8)
        a[:] = (38, 46, 66)
        a[h // 2:] = (30, 36, 52)
        for y in range(0, h, pitch * 4):
            a[y:y + 2, :] = (52, 60, 84)
        a[60:210, 380:400] = (70, 78, 100)
        cx = int(40 + (w - 120) * (0.5 - 0.5 * np.cos(2 * np.pi * i / n_frames)))
        cy = int(150 + 30 * np.sin(2 * np.pi * i / n_frames * 2))
        cx -= cx % pitch
        cy -= cy % pitch
        a[cy:cy + 3 * pitch, cx:cx + 2 * pitch] = (220, 70, 60)
        a[cy:cy + pitch, cx:cx + pitch] = (250, 210, 90)
        y0, y1 = max(0, cy - 4), cy + 3 * pitch + 4
        x0, x1 = max(0, cx - 4), cx + 2 * pitch + 4
        sub = a[y0:y1, x0:x1]
        a[y0:y1, x0:x1] = np.where(sub == (38, 46, 66), (120, 90, 80), sub)
        frames.append(Image.fromarray(a, "RGB").convert(
            "P", palette=Image.ADAPTIVE, colors=32))
    frames[0].save(path, save_all=True, append_images=frames[1:],
                   duration=60, loop=0)


def build_inputs(d: Path) -> dict[str, Path]:
    d.mkdir(parents=True, exist_ok=True)
    small = d / "small.png"
    large = d / "large.png"
    gif = d / "bench.gif"
    make_small().save(small)
    make_large().save(large)
    if not gif.exists():
        make_gif(gif)
    # 4 frame files for sheet/batch and one tile for seam
    fdir = d / "frames"
    fdir.mkdir(parents=True, exist_ok=True)
    frames = []
    for i in range(4):
        im = make_small()
        arr = np.asarray(im).copy()
        arr[..., 3] = np.where(arr[..., 3] > 0, 255, 0)
        arr = arr  # same sprite each frame: unambiguous grid
        fp = fdir / f"frame{i}.png"
        Image.fromarray(arr, "RGBA").save(fp)
        frames.append(fp)
    tile = d / "tile.png"
    t = np.zeros((32, 32, 4), dtype=np.uint8)
    yy, xx = np.mgrid[0:32, 0:32]
    m = ((yy // 4 + xx // 4) % 2) == 0
    t[..., 0] = np.where(m, 60, 90)
    t[..., 1] = np.where(m, 90, 130)
    t[..., 2] = np.where(m, 140, 180)
    t[..., 3] = 255
    Image.fromarray(t, "RGBA").save(tile)
    return {"small": small, "large": large, "gif": gif, "dragon": DRAGON,
            "frames": frames, "frames_dir": fdir, "tile": tile}


# --------------------------------------------------------------------------- cases

def cases(inp: dict[str, Path], out: Path) -> list[dict]:
    fr = inp["frames"]
    return [
        {"id": "snap_small", "feature": "snap", "input": "small 64x64",
         "argv": ["snap", str(inp["small"]), "-o", str(out / "snap_small.png"), "--json"]},
        {"id": "pixelize_small", "feature": "pixelize", "input": "small 64x64",
         "argv": ["pixelize", str(inp["small"]), "--size", "16",
                  "-o", str(out / "pixelize_small.png"), "--json"]},
        {"id": "snap_large", "feature": "snap", "input": "large 1024x1024",
         "argv": ["snap", str(inp["large"]), "-o", str(out / "snap_large.png"), "--json"]},
        {"id": "pixelize_large", "feature": "pixelize", "input": "large 1024x1024",
         "argv": ["pixelize", str(inp["large"]), "--size", "64",
                  "-o", str(out / "pixelize_large.png"), "--json"]},
        {"id": "snap_dragon", "feature": "snap", "input": "dragon 2048x1222",
         "argv": ["snap", str(inp["dragon"]), "-o", str(out / "snap_dragon.png"), "--json"]},
        {"id": "pixelize_dragon", "feature": "pixelize", "input": "dragon 2048x1222",
         "argv": ["pixelize", str(inp["dragon"]), "--size", "64",
                  "-o", str(out / "pixelize_dragon.png"), "--json"]},
        {"id": "sheet_4", "feature": "sheet", "input": "4x small 64x64",
         "argv": ["sheet", *[str(p) for p in fr], "-o", str(out / "sheet_4.zip"), "--json"]},
        {"id": "seam_tile", "feature": "seam", "input": "tile 32x32",
         "argv": ["seam", str(inp["tile"]), "--json"]},
        {"id": "view3d_small", "feature": "view3d", "input": "small 64x64",
         "argv": ["view3d", str(inp["small"]), "-o", str(out / "view3d_small.png"), "--json"]},
        {"id": "batch_4", "feature": "batch", "input": "4x small 64x64",
         "argv": ["batch", str(inp["frames_dir"]), "-o", str(out / "batch_4"), "--json"]},
        {"id": "animate_gif_remove", "feature": "animate", "input": "gif 480x270x64",
         "argv": ["animate", str(inp["gif"]), "-o", str(out / "anim_remove"),
                  "--background", "remove", "--json"]},
        {"id": "animate_gif_keep", "feature": "animate", "input": "gif 480x270x64",
         "argv": ["animate", str(inp["gif"]), "-o", str(out / "anim_keep"),
                  "--background", "keep", "--json"]},
        {"id": "animate_gif_parts", "feature": "animate(parts)", "input": "gif 480x270x64",
         "argv": ["animate", str(inp["gif"]), "-o", str(out / "anim_parts"),
                  "--background", "remove", "--parts", "--gif", "--export", "all",
                  "--json"]},
    ]


# --------------------------------------------------------------------------- one case

def run_one(case_id: str, work: Path) -> int:
    inp = build_inputs(work / "in")
    out = work / "out"
    out.mkdir(parents=True, exist_ok=True)
    c = next(c for c in cases(inp, out) if c["id"] == case_id)
    from gridlock.cli import main  # noqa: PLC0415

    t0 = time.perf_counter()
    rc = main(c["argv"])
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
    size = 0
    target = None
    for a in c["argv"]:
        if a.startswith(str(out)):
            target = Path(a)
    if target is not None:
        if target.is_dir():
            size = sum(p.stat().st_size for p in target.rglob("*") if p.is_file())
        elif target.exists():
            size = target.stat().st_size
    print("BENCH_RESULT " + json.dumps({
        "id": case_id, "rc": int(rc), "ms": round(elapsed_ms, 1),
        "rss_mb": round(rss_mb, 1), "out_bytes": int(size)}))
    return 0


# --------------------------------------------------------------------------- parent

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--one")
    ap.add_argument("--work", default=None)
    ap.add_argument("--json", dest="json_out", default=str(ROOT / "reports" / "bench_matrix.json"))
    ap.add_argument("--only", default=None, help="comma separated case ids")
    ap.add_argument("--repeats", type=int, default=1)
    a = ap.parse_args()

    if a.one:
        return run_one(a.one, Path(a.work))

    work = Path(a.work) if a.work else Path(tempfile.mkdtemp(prefix="gl_bench_matrix_"))
    inp = build_inputs(work / "in")
    cs = cases(inp, work / "out")
    if a.only:
        keep = set(a.only.split(","))
        cs = [c for c in cs if c["id"] in keep]

    results = []
    for c in cs:
        runs = []
        for _ in range(max(1, a.repeats)):
            # fresh out dir per run so an existing file does not change the size
            od = work / "out"
            if od.exists():
                shutil.rmtree(od)
            od.mkdir(parents=True)
            p = subprocess.run([sys.executable, str(Path(__file__).resolve()),
                                "--one", c["id"], "--work", str(work)],
                               cwd=str(ROOT), capture_output=True, text=True, timeout=900)
            line = next((ln for ln in p.stdout.splitlines() if ln.startswith("BENCH_RESULT ")), None)
            if line is None:
                print(p.stdout[-2000:], p.stderr[-2000:], file=sys.stderr)
                raise SystemExit(f"case {c['id']} produced no result")
            runs.append(json.loads(line[len("BENCH_RESULT "):]))
        r = runs[-1]
        r["feature"] = c["feature"]
        r["input"] = c["input"]
        results.append(r)
        print(f"{r['id']:<22} {r['feature']:<16} {r['input']:<18} "
              f"{r['ms']/1000:6.2f}s  rss {r['rss_mb']:7.1f}MB  out {r['out_bytes']:>9}  rc {r['rc']}",
              flush=True)

    payload = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
               "inputs": {"small": "64x64 sprite", "large": "1024x1024 upscale",
                          "dragon": "docs/assets/08_aseprite_dragon.png 2048x1222",
                          "gif": "480x270, 64 frames, 32 colours (synthetic)"},
               "cases": results}
    Path(a.json_out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.json_out).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print("wrote", a.json_out)
    if not a.work:
        shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
