"""Run: python3 .claude/hooks/test_env_guard.py"""

import json
import os
import subprocess
import sys
from pathlib import Path

from env_guard import PC, SERVER, foreign, owner, this_machine

assert owner("frontend/app.js") == PC
assert owner("app/README.md") == PC
assert owner("voice/training/wakeword_train.py") == PC
assert owner("voice/models/ei_byte.onnx") == PC
assert owner("voice/voice/session.py") == SERVER
assert owner("voice/pyproject.toml") == SERVER
assert owner("backend/app/main.py") == SERVER
assert owner("docker-compose.yml") == SERVER
assert owner(".claude/worktrees/x/backend/main.py") == SERVER
assert owner("docs/VOICE.md") is None
assert owner("CLAUDE.md") is None
assert owner("frontend-notes.md") is None
assert foreign("backend/main.py", PC)
assert not foreign("backend/main.py", SERVER)
assert not foreign("docs/x.md", PC)

ROOT = Path(__file__).resolve().parents[2]
HERE = this_machine()


def hook(rel: str) -> int:
    payload = json.dumps({"tool_input": {"file_path": str(ROOT / rel)}})
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(ROOT)}
    script = Path(__file__).with_name("env_guard.py")
    return subprocess.run(
        [sys.executable, str(script)], input=payload, text=True, env=env, capture_output=True
    ).returncode


mine = "frontend/app.js" if HERE == PC else "backend/main.py"
theirs = "backend/main.py" if HERE == PC else "frontend/app.js"
assert hook(mine) == 0
assert hook(theirs) == 2
assert hook("docs/VOICE.md") == 0
print(f"env_guard ok ({HERE})")
