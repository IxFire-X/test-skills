"""No module of ``tools/`` is named like a test file: pytest started in the folder of the package would collect it as a test."""
from __future__ import annotations

from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"


def test_no_file_of_tools_is_named_test_star() -> None:
    assert sorted(path.name for path in TOOLS.rglob("test_*.py")) == []
