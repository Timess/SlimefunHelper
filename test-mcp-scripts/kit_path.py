"""Runtime resolver for the controller-mcp tools directory (`--kit-path` or `SLIME_MCP_KIT_PATH`)."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ENV_VAR = "SLIME_MCP_KIT_PATH"


def add_kit_path_arg(parser: argparse.ArgumentParser) -> None:
    """Register `--kit-path` on `parser` if not already present."""
    if not any("--kit-path" in action.option_strings for action in parser._actions):
        parser.add_argument(
            "--kit-path",
            default=os.environ.get(ENV_VAR),
            help=f"path to the controller-mcp tools directory (or set {ENV_VAR})",
        )


def resolve_kit_path(raw: str | None, script_file: str | Path) -> Path:
    """Resolve `raw` directly or relative to an ancestor directory of `script_file`."""
    if not raw:
        raise SystemExit(f"error: --kit-path or {ENV_VAR} is required")
    kit_dir = Path(raw)
    if not kit_dir.is_absolute() and not kit_dir.exists():
        for parent in Path(script_file).resolve().parents:
            candidate = parent / kit_dir
            if candidate.exists():
                kit_dir = candidate
                break
    if not kit_dir.is_dir():
        raise SystemExit(f"error: --kit-path directory not found: {raw}")
    return kit_dir.resolve()


def bootstrap_kit_path(script_file: str | Path, argv: list[str] | None = None) -> Path:
    """Parse `--kit-path` / `SLIME_MCP_KIT_PATH` early and insert the resolved directory into `sys.path`."""
    pre = argparse.ArgumentParser(add_help=False)
    add_kit_path_arg(pre)
    known, _ = pre.parse_known_args(argv)
    kit_dir = resolve_kit_path(known.kit_path, script_file)
    kit_str = str(kit_dir)
    if kit_str not in sys.path:
        sys.path.insert(0, kit_str)
    return kit_dir
