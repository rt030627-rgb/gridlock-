"""v0.3.0 Step 4 tests: Gate A3 eval_real harness + manifest schema + stretch decision."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[1]


def test_manifest_schema_and_example_shipped():
    schema = json.loads((ROOT / "datasets" / "real" / "manifest.schema.json").read_text(encoding="utf-8"))
    assert schema["type"] == "object" and "images" in schema["properties"]
    item = schema["properties"]["images"]["items"]
    for k in ("file", "cols", "rows"):
        assert k in item["required"]
    assert "cols" in item["properties"] and "rows" in item["properties"]
    ex = json.loads((ROOT / "datasets" / "real" / "manifest.example.json").read_text(encoding="utf-8"))
    assert ex["images"] and ex["images"][0]["cols"] >= 1


def test_gitignore_blocks_real_images_but_keeps_schema():
    gi = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "datasets/real/*" in gi
    assert "!datasets/real/manifest.schema.json" in gi
    assert "!datasets/real/manifest.example.json" in gi


def test_eval_real_make_example_and_evaluate(tmp_path):
    from scripts.eval_real import evaluate, make_example

    mp = make_example(tmp_path / "real")
    res = evaluate(mp)
    assert res["n"] == 1 and res["n_ok"] == 1
    assert res["grid_exact_rate"] == 1.0
    rows = res["images"][0]
    assert rows["status"] == "ok" and rows["recovered"] == [8, 6]
    assert rows["ambiguous"] is False
    assert rows["elapsed_ms"] >= 0


def test_eval_real_missing_and_broken_entries(tmp_path):
    from scripts.eval_real import evaluate

    d = tmp_path / "real"
    d.mkdir()
    (d / "bad.png").write_bytes(b"not an image")
    m = {"images": [
        {"file": "nope.png", "cols": 8, "rows": 6},
        {"file": "bad.png", "cols": 8, "rows": 6},
    ]}
    mp = d / "manifest.json"
    mp.write_text(json.dumps(m))
    res = evaluate(mp)
    assert res["n"] == 2 and res["n_ok"] == 0 and res["grid_exact"] == 0
    st = [r["status"] for r in res["images"]]
    assert st == ["missing", "error"]


def test_eval_real_cli_without_manifest_exits_2(tmp_path):
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "eval_real.py"),
                        "--manifest", str(tmp_path / "nope.json"),
                        "--out", str(tmp_path / "o.json")],
                       capture_output=True, text=True, cwd=str(ROOT))
    assert p.returncode == 2
    assert "no manifest" in p.stderr


def test_version_is_0_3_0_single_source():
    from gridlock import __version__

    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_version.py")],
                       capture_output=True, text=True, cwd=str(ROOT))
    assert p.returncode == 0, p.stdout + p.stderr
    # v0.3.5: pinned literal → follow the single source (both pyproject and __init__ print it)
    assert __version__ in p.stdout
    assert p.stdout.count(__version__) >= 2
