"""A string that is a name of ``tools/names.py`` is written there and nowhere else in ``tools/``; the code takes the constant."""
from __future__ import annotations

import ast
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"
OWNED = frozenset(("cases-only-v1", "local-pilot-v1", "ACCEPTED", "REJECTED"))


def test_no_module_spells_a_profile_or_a_verdict_but_the_owner() -> None:
    found = [f"{path.name}:{node.lineno}:{node.value}" for path in sorted(TOOLS.glob("*.py")) if path.name != "names.py"
             for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
             if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in OWNED]
    assert not found, found
