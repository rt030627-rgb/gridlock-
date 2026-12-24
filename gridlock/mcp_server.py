"""GridLock MCP server — exposes four GridLock tools to an AI agent.

Optional install::

    pip install -e ".[mcp]"
    gridlock mcp                      # stdio (Claude Desktop, Cursor, Codex…)

The MCP SDK is imported only when this module is imported, so the core package
and every other CLI command keep working without it.  Each tool returns the
same JSON object as the CLI ``--json`` output (A2 contract: ``ok``,
``exit_code``, ``error.code``, ``warnings`` …).
"""

from __future__ import annotations

from typing import Any

from . import mcp_tools

SERVER_NAME = "gridlock"
SERVER_INSTRUCTIONS = (
    "GridLock normalizes pixel-art images: recover a pixel grid from an "
    "upscaled/corrupted image (snap), pixelize a continuous-tone image, run a "
    "folder batch, build a sprite-sheet ZIP, or propose/export parts. Every "
    "tool returns the CLI --json contract: ok, command, exit_code, input, "
    "outputs, pitch, palette_count, warnings, mixel_warning, and error{code,message} "
    "on failure. Exit codes: 0 ok, 2 bad input/options, 3 ambiguous grid / "
    "partial batch failure, 6 input not found, 7 conversion failed, 8 output "
    "write failed, 5 internal error."
)


def build_server() -> Any:
    """Create the FastMCP server with the four GridLock tools registered."""
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP(SERVER_NAME, instructions=SERVER_INSTRUCTIONS)

    @mcp.tool(
        name="convert",
        description=(
            "Convert one image to pixel art. mode='snap' recovers the pixel grid "
            "from an upscaled/corrupted image (optional pitch='4' or grid='32x24' "
            "to skip grid detection); mode='pixelize' resamples a continuous-tone "
            "image to size pixels on the long edge. Returns the CLI --json contract "
            "(outputs, pitch, palette_count, warnings, mixel_warning, error)."
        ),
    )
    def convert(
        input: str,
        output: str | None = None,
        mode: str = "snap",
        pitch: str | None = None,
        grid: str | None = None,
        size: int = 32,
        palette_size: int | None = None,
        palette_file: str | None = None,
        outline: str | None = None,
        deterministic_png: bool = False,
        report: str | None = None,
    ) -> dict[str, Any]:
        return mcp_tools.convert(
            input, output, mode, pitch=pitch, grid=grid, size=size,
            palette_size=palette_size, palette_file=palette_file,
            outline=outline, deterministic_png=deterministic_png, report=report,
        )

    @mcp.tool(
        name="batch",
        description=(
            "Convert a folder of images (png/jpg/webp). recursive=True includes "
            "sub-folders and preserves relative paths. A per-file failure does not "
            "stop the run and is recorded with error_code/error_message. "
            "pitch_lock=True locks the first good frame's pitch for the whole "
            "folder; pitch='4' or '4,4' sets it explicitly; palette_lock/"
            "palette_file lock the palette. --json result includes outcome "
            "(ok|ambiguous|partial_failure|failed), summary, and a per-file files "
            "list. Exit code 3 when any frame failed or was ambiguous."
        ),
    )
    def batch(
        input: str,
        output: str,
        recursive: bool = False,
        overwrite: bool = False,
        palette_lock: bool = False,
        palette_file: str | None = None,
        pitch_lock: bool = False,
        pitch: str | None = None,
        scale: int = 1,
        strict: bool = False,
        palette_size: int | None = None,
        report: str | None = None,
    ) -> dict[str, Any]:
        return mcp_tools.batch(
            input, output, recursive=recursive, overwrite=overwrite,
            palette_lock=palette_lock, palette_file=palette_file,
            pitch_lock=pitch_lock, pitch=pitch, scale=scale, strict=strict,
            palette_size=palette_size, report=report,
        )

    @mcp.tool(
        name="sheet",
        description=(
            "Build a sprite-sheet ZIP (atlas) from image files and/or folders. "
            "atlas_palette_mode: 'shared' (all frames use frame 1's palette), "
            "'per_frame', or 'shared_order' (frame 0 order fixed, new colours "
            "appended). lock_grid=True samples every frame on frame 0's pitch and "
            "phase (no 1px jitter). Returns frames, scale, atlas_palette_mode, "
            "lock_grid and frames_detail."
        ),
    )
    def sheet(
        inputs: list[str] | str,
        output: str,
        scale: int = 1,
        atlas_palette_mode: str = "shared",
        lock_grid: bool = False,
        recursive: bool = False,
        palette_size: int | None = None,
        palette_file: str | None = None,
        pid: str | None = None,
    ) -> dict[str, Any]:
        return mcp_tools.sheet(
            inputs, output, scale=scale, atlas_palette_mode=atlas_palette_mode,
            lock_grid=lock_grid, recursive=recursive, palette_size=palette_size,
            palette_file=palette_file, pid=pid,
        )

    @mcp.tool(
        name="parts",
        description=(
            "Propose a part partition for one image (watershed, non-destructive) "
            "and optionally export it: format='zip' (per-part 1x Indexed PNGs + "
            "palette.gpl + parts.json) or 'aseprite' (multi-layer 8-bit Indexed "
            ".aseprite). format defaults from the output suffix, or 'none' for the "
            "proposal only. Optional pitch/grid skip grid detection; max_parts, "
            "min_part_px, target_parts tune the proposal. Returns part_count, "
            "parts (id, name, pixel_count, bbox, dominant_color, source), boundary."
        ),
    )
    def parts(
        input: str,
        output: str | None = None,
        format: str | None = None,
        pitch: str | None = None,
        grid: str | None = None,
        palette_size: int | None = None,
        outline: str | None = None,
        max_parts: int | None = None,
        min_part_px: int | None = None,
        target_parts: int | None = None,
    ) -> dict[str, Any]:
        return mcp_tools.parts(
            input, output, format=format, pitch=pitch, grid=grid,
            palette_size=palette_size, outline=outline, max_parts=max_parts,
            min_part_px=min_part_px, target_parts=target_parts,
        )

    return mcp


def run(transport: str = "stdio") -> None:
    """Start the MCP server (stdio by default)."""
    build_server().run(transport=transport)


if __name__ == "__main__":
    run()
