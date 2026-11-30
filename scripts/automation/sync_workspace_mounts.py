"""Sync VS Code / Antigravity .code-workspace folders to docker-compose.workspace.yml."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "loom-api" / "src"))

from workspace.vscode_workspace import render_compose_override, resolve_workspace_folders  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Docker Compose mounts from a .code-workspace file.")
    parser.add_argument("workspace_file", type=Path, help="Path to the .code-workspace file")
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT / "docker-compose.workspace.yml",
        help="Output compose override file",
    )
    args = parser.parse_args()
    folders = resolve_workspace_folders(args.workspace_file)
    args.out.write_text(render_compose_override(folders), encoding="utf-8")
    print(json.dumps({"written": str(args.out), "folders": folders}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
