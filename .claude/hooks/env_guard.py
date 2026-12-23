"""Owner's rule: each part of Byte is changed only on the machine that owns it.

PC (Windows): frontend/, app/, voice/training/, voice/models/ (the wake word is trained here).
Server (Linux): backend/, voice/ (the rest), deploy/, docker-compose.yml, .env.example.
Everything else (docs/, CLAUDE.md, README.md, .claude/, ...) is shared.

Two uses:
  Claude Code PreToolUse hook (JSON on stdin): exit 2 blocks the edit.
  python3 .claude/hooks/env_guard.py --staged (pre-commit): exit 1 blocks the commit.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

PC, SERVER = "pc", "server"

# First match wins, so the PC-owned corners of voice/ come before voice/.
OWNERS: tuple[tuple[str, str], ...] = (
    ("frontend/", PC),
    ("app/", PC),
    ("voice/training/", PC),
    ("voice/models/", PC),
    ("backend/", SERVER),
    ("voice/", SERVER),
    ("firmware/", SERVER),
    ("deploy/", SERVER),
    ("docker-compose.yml", SERVER),
    (".env.example", SERVER),
)

WHERE = {PC: "neste PC Windows", SERVER: "no servidor (Linux)"}
OWNER = {PC: "PC Windows", SERVER: "servidor"}


def this_machine() -> str:
    return PC if sys.platform == "win32" else SERVER


def owner(rel: str) -> str | None:
    rel = re.sub(r"^\.claude/worktrees/[^/]+/", "", rel.replace("\\", "/"))
    return next((who for prefix, who in OWNERS if rel.startswith(prefix)), None)


def foreign(rel: str, here: str) -> bool:
    who = owner(rel)
    return who is not None and who != here


def message(paths: list[str], here: str) -> str:
    lines = "\n".join(f"  {p} -> {OWNER[owner(p) or here]}" for p in paths)
    return (
        f"Regra de ambientes do Byte: esta sessão roda {WHERE[here]} e não pode alterar:\n"
        f"{lines}\nFaça essa mudança numa sessão da máquina dona (veja CLAUDE.md, Ambientes)."
    )


def check_hook(root: Path, here: str) -> int:
    data = json.load(sys.stdin)
    tool_input = data.get("tool_input") or {}
    raw = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not raw:
        return 0
    try:
        rel = Path(raw).resolve().relative_to(root).as_posix()
    except ValueError:
        return 0  # outside the repo
    if foreign(rel, here):
        sys.stderr.write(message([rel], here) + "\n")
        return 2
    return 0


def check_staged(here: str) -> int:
    out = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--no-renames", "-z"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    bad = [p for p in out.split("\0") if p and foreign(p, here)]
    if bad:
        sys.stderr.write(message(bad, here) + "\n")
        return 1
    return 0


def main() -> int:
    sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[union-attr]  # Windows defaults to cp1252
    here = this_machine()
    if "--staged" in sys.argv:
        return check_staged(here)
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).parents[2]).resolve()
    return check_hook(root, here)


if __name__ == "__main__":
    sys.exit(main())
