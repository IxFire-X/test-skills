"""build_context on a Russian Windows console (cp1251): a sign outside the code page in a requirement is no traceback."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_arrow_in_spec_is_answered_under_cp1251(tmp_path):
    (tmp_path / "spec.md").write_text("# Вход\n\nСистема SHALL перевести пользователя со входа → на главную страницу.\n", encoding="utf-8")
    env = {key: value for key, value in os.environ.items() if key != "PYTHONUTF8"} | {"PYTHONIOENCODING": "cp1251"}
    done = subprocess.run([sys.executable, "-B", "-m", "tools.build_context", "--project", str(tmp_path), "--docs", "spec.md"],
                          cwd=ROOT, env=env, capture_output=True, timeout=120)
    assert b"Traceback" not in done.stderr
    assert "→" in json.loads(done.stdout.decode("utf-8"))["artifacts"]["analytics_documentation"]["requirements"][0]["text"]
