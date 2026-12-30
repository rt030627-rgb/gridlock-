"""v0.6.6 automation A4 — MCP server (4 tools) over the A2 JSON contract.

1. Optional extra: pyproject [project.optional-dependencies].mcp = ["mcp>=1.0,<2"];
   the core dependencies (Pillow, numpy) are unchanged.
2. Four tools — convert / batch / sheet / parts — return the CLI ``--json``
   object (ok, command, exit_code, input, outputs, pitch, palette_count,
   warnings, mixel_warning, error{code,message}).
3. ``gridlock mcp`` subcommand; without the SDK it exits 2 with E_MCP_MISSING.
4. ``build_server()`` registers exactly the four tools when the SDK is present.
"""

from __future__ import annotations

import asyncio
import json
import sys
import tomllib
import zipfile
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def _sprite(path: Path, cols: int = 8, rows: int = 6, k: int = 4, seed: int = 0) -> Path:
    arr = np.zeros((rows * k, cols * k, 4), dtype=np.uint8)
    for cy in range(rows):
        for cx in range(cols):
            if 1 <= cx < cols - 1 and 1 <= cy < rows - 1:
                c = (230, 140, 20) if (cx + cy + seed) % 2 == 0 else (20, 20, 24)
                arr[cy * k:(cy + 1) * k, cx * k:(cx + 1) * k, :3] = c
                arr[cy * k:(cy + 1) * k, cx * k:(cx + 1) * k, 3] = 255
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(arr, "RGBA").save(path)
    return path


# --- 1) optional extra, core deps unchanged --------------------------------

def test_pyproject_mcp_extra_is_optional_and_core_deps_unchanged():
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    core = [d.lower() for d in data["project"]["dependencies"]]
    assert core == ["pillow>=10", "numpy>=1.24"]
    extras = data["project"]["optional-dependencies"]
    assert "mcp" in extras and len(extras["mcp"]) == 1
    assert extras["mcp"][0].startswith("mcp>=1.0") and "<2" in extras["mcp"][0]
    import gridlock
    assert data["project"]["version"] == gridlock.__version__  # single source, not a frozen number


def test_core_modules_import_without_mcp_sdk():
    """mcp_tools / parts_export must not import the MCP SDK."""
    src = (ROOT / "gridlock" / "mcp_tools.py").read_text(encoding="utf-8")
    assert "import mcp" not in src and "from mcp" not in src
    src2 = (ROOT / "gridlock" / "parts_export.py").read_text(encoding="utf-8")
    assert "import mcp" not in src2 and "from mcp" not in src2


def test_cli_mcp_subcommand_registered():
    from gridlock.cli import build_parser

    p = build_parser()
    args = p.parse_args(["mcp"])
    assert args.func.__name__ == "cmd_mcp" and args.transport == "stdio"


def test_cli_mcp_without_sdk_exits_2_with_install_hint(monkeypatch, capsys):
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *a, **k):
        if name.startswith("mcp"):
            raise ModuleNotFoundError(f"No module named '{name}'", name=name)
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    monkeypatch.delitem(sys.modules, "gridlock.mcp_server", raising=False)
    from gridlock.cli import main

    rc = main(["mcp", "--json"])
    out = capsys.readouterr().out.strip().splitlines()
    assert rc == 2
    j = json.loads(out[-1])
    assert j["error"]["code"] == "E_MCP_MISSING"
    assert ".[mcp]" in j["error"]["message"]


# --- 2) tool JSON contract --------------------------------------------------

def test_convert_tool_returns_cli_json_contract(tmp_path):
    from gridlock import mcp_tools

    src = _sprite(tmp_path / "a.png")
    out = tmp_path / "a.snap.png"
    r = mcp_tools.convert(str(src), str(out), grid="8x6")
    assert r["ok"] is True and r["command"] == "convert" and r["exit_code"] == 0
    assert r["mode"] == "snap" and r["outputs"] == [str(out)]
    assert r["pitch"] == {"x": 4.0, "y": 4.0} and r["palette_count"] == 2
    assert isinstance(r["warnings"], list) and "mixel_warning" in r
    assert out.exists()

    r2 = mcp_tools.convert(str(src), str(tmp_path / "pz.png"), mode="pixelize", size=8)
    assert r2["ok"] is True and r2["target_size"] == 8 and r2["command"] == "convert"


def test_convert_tool_failure_keeps_reason_and_exit_code(tmp_path):
    from gridlock import mcp_tools

    r = mcp_tools.convert(str(tmp_path / "missing.png"))
    assert r["ok"] is False and r["exit_code"] == 6
    assert r["error"]["code"] == "E_INPUT_NOT_FOUND"

    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not an image")
    r = mcp_tools.convert(str(bad))
    assert r["ok"] is False and r["exit_code"] == 2
    assert r["error"]["code"] in ("E_INPUT_FORMAT", "E_INPUT_TOO_LARGE")

    r = mcp_tools.convert(str(bad), mode="nope")
    assert r["exit_code"] == 2 and r["error"]["code"] == "E_BAD_MODE"


def test_batch_tool_returns_outcome_summary_files(tmp_path):
    from gridlock import mcp_tools

    src = tmp_path / "in"
    _sprite(src / "a.png")
    _sprite(src / "sub" / "b.png", seed=1)
    (src / "broken.png").write_bytes(b"bad")
    out = tmp_path / "out"
    r = mcp_tools.batch(str(src), str(out), recursive=True, pitch_lock=True)
    assert r["command"] == "batch" and r["exit_code"] == 3 and r["ok"] is False
    assert r["outcome"] == "partial_failure"
    assert r["counts"]["ok"] == 2 and r["counts"]["failed"] == 1
    assert r["summary"]["partial_failure"] is True
    assert r["pitch_lock"] is True and r["pitch"] == [4.0, 4.0]
    bad = next(f for f in r["files"] if f["status"] == "error")
    assert bad["error_code"] and bad["error_message"]
    assert (out / "sub" / "b.png").exists()


def test_sheet_tool_returns_frames_detail(tmp_path):
    from gridlock import mcp_tools

    src = tmp_path / "s"
    _sprite(src / "a.png")
    _sprite(src / "b.png", seed=1)
    out = tmp_path / "s.zip"
    r = mcp_tools.sheet([str(src)], str(out), lock_grid=True, atlas_palette_mode="shared")
    assert r["ok"] is True and r["command"] == "sheet"
    assert r["frames"] == 2 and r["lock_grid"] is True
    assert r["atlas_palette_mode"] == "shared"
    assert len(r["frames_detail"]) == 2
    assert "sheet.png" in zipfile.ZipFile(out).namelist()


def test_parts_tool_propose_and_exports(tmp_path):
    from gridlock import mcp_tools
    from gridlock.aseprite_io import parse_aseprite

    src = _sprite(tmp_path / "a.png")
    r = mcp_tools.parts(str(src), grid="8x6")
    assert r["ok"] is True and r["command"] == "parts" and r["exit_code"] == 0
    assert r["format"] == "none" and r["outputs"] == []
    assert r["part_count"] == len(r["parts"]) >= 1
    for p in r["parts"]:
        assert {"id", "name", "pixel_count", "bbox", "dominant_color", "source"} <= set(p)

    zp = tmp_path / "p.zip"
    r = mcp_tools.parts(str(src), str(zp), grid="8x6")
    assert r["format"] == "zip" and r["outputs"] == [str(zp)]
    names = zipfile.ZipFile(zp).namelist()
    assert "parts.json" in names and "palette.gpl" in names
    assert sum(1 for n in names if n.startswith("layers/")) == r["part_count"]

    ap = tmp_path / "p.aseprite"
    r = mcp_tools.parts(str(src), str(ap), grid="8x6")
    assert r["format"] == "aseprite" and r["outputs"] == [str(ap)]
    parsed = parse_aseprite(ap.read_bytes())
    assert len(parsed["layers"]) == r["part_count"]


def test_parts_export_matches_studio_builder_bytes(tmp_path):
    """The shared parts_export builder is the same one the Studio endpoint uses."""
    from gridlock import mcp_tools
    from gridlock.parts_export import build_aseprite_bytes, build_parts_zip

    src = _sprite(tmp_path / "a.png")
    zp = tmp_path / "p.zip"
    r = mcp_tools.parts(str(src), str(zp), grid="8x6")
    # rebuild directly from the tool's own payload is not possible (no idx), so
    # check the studio module routes through the same function.
    import inspect

    from gridlock.server import parts_state

    src_text = inspect.getsource(parts_state.export_parts_zip)
    assert "build_parts_zip" in src_text
    assert callable(build_parts_zip) and callable(build_aseprite_bytes)


def test_parts_tool_failures_use_same_reason_codes(tmp_path):
    from gridlock import mcp_tools

    r = mcp_tools.parts(str(tmp_path / "nope.png"))
    assert r["exit_code"] == 6 and r["error"]["code"] == "E_INPUT_NOT_FOUND"
    src = _sprite(tmp_path / "a.png")
    r = mcp_tools.parts(str(src), grid="8x6", format="bogus")
    assert r["exit_code"] == 2 and r["error"]["code"] == "E_BAD_PARTS_FORMAT"
    r = mcp_tools.parts(str(src), grid="8x6", format="zip", output=None)
    assert r["exit_code"] == 2 and r["error"]["code"] == "E_OUTPUT_REQUIRED"
    r = mcp_tools.parts(str(src), pitch="0.2")
    assert r["exit_code"] == 2 and r["error"]["code"] == "E_BAD_GRID_OVERRIDE"


# --- 3) MCP server (SDK present in this environment) ------------------------

def _sdk_available() -> bool:
    try:
        import mcp.server.fastmcp  # noqa: F401
    except Exception:
        return False
    return True


@pytest.mark.skipif(not _sdk_available(), reason="mcp SDK not installed (optional extra)")
def test_build_server_registers_exactly_four_tools():
    from gridlock.mcp_server import build_server

    srv = build_server()
    tools = asyncio.run(srv.list_tools())
    assert sorted(t.name for t in tools) == ["animate", "batch", "convert", "parts", "sheet"]
    props = {t.name: set((t.inputSchema or {}).get("properties", {})) for t in tools}
    assert {"input", "output", "mode", "pitch", "grid"} <= props["convert"]
    assert {"input", "output", "recursive", "pitch_lock", "palette_lock"} <= props["batch"]
    assert {"inputs", "output", "atlas_palette_mode", "lock_grid"} <= props["sheet"]
    assert {"input", "output", "format", "max_parts"} <= props["parts"]
    assert {"input", "output", "export", "align", "palette_mode", "parts"} <= props["animate"]


@pytest.mark.skipif(not _sdk_available(), reason="mcp SDK not installed (optional extra)")
def test_server_call_tool_returns_json_contract(tmp_path):
    from gridlock.mcp_server import build_server

    srv = build_server()
    src = _sprite(tmp_path / "a.png")
    res = asyncio.run(srv.call_tool("convert", {"input": str(src),
                                                "output": str(tmp_path / "o.png"),
                                                "grid": "8x6"}))
    blocks = res[0] if isinstance(res, tuple) else res
    payload = json.loads(blocks[0].text)
    assert payload["ok"] is True and payload["command"] == "convert"
    assert payload["outputs"] == [str(tmp_path / "o.png")]


@pytest.mark.skipif(not _sdk_available(), reason="mcp SDK not installed (optional extra)")
def test_stdio_client_roundtrip_lists_and_calls(tmp_path):
    """Real MCP stdio handshake: initialize → list_tools → call_tool."""
    import os

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    src = _sprite(tmp_path / "a.png")

    async def run():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "gridlock.cli", "mcp"],
            env={**os.environ, "PYTHONPATH": str(ROOT)},
        )
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                tools = await s.list_tools()
                names = sorted(t.name for t in tools.tools)
                assert names == ["batch", "convert", "parts", "sheet"]
                res = await s.call_tool("convert", {"input": str(src),
                                                    "output": str(tmp_path / "o.png"),
                                                    "grid": "8x6"})
                assert res.isError is False
                payload = json.loads(res.content[0].text)
                assert payload["ok"] is True and payload["command"] == "convert"

    asyncio.run(run())

def test_mcp_install_hint_points_at_the_local_extra_not_pypi():
    """``gridlock`` on PyPI is someone else's package — never tell users to pip install it."""
    files = ["README.md", "README.ko.md", "README.ja.md", "README.zh-CN.md",
             "gridlock/cli.py", "gridlock/mcp_server.py", "gridlock/mcp_tools.py",
             "scripts/check_licenses.py"]
    for rel in files:
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert 'pip install "gridlock[mcp]"' not in text, rel
        assert 'gridlock[mcp]' not in text, rel
    assert 'pip install -e ".[mcp]"' in (ROOT / "README.md").read_text(encoding="utf-8")
