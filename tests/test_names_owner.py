"""A string that is a name of ``tools/names.py`` is written there and nowhere else in ``tools/``; the code takes the constant."""
from __future__ import annotations

import ast
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"
OWNED = frozenset(("cases-only-v1", "local-pilot-v1", "ACCEPTED", "REJECTED"))
# file -> why it may still spell the string.  A file leaves this list when it takes the constant.
STILL_SPELLED = {
    "run_report.py": "another package edits this file; the table of verdict texts takes the constants there",
    "revision_selection.py": "another package edits this file; the verdict map takes the constants there",
}


def _spelled(path: Path) -> list[str]:
    return [f"{path.name}:{node.lineno}:{node.value}" for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in OWNED]


def test_no_module_spells_a_profile_or_a_verdict_but_the_owner_and_the_listed() -> None:
    found = [line for path in sorted(TOOLS.glob("*.py")) if path.name != "names.py" and path.name not in STILL_SPELLED for line in _spelled(path)]
    assert not found, found


def test_a_file_of_the_list_still_spells_a_name() -> None:
    clean = sorted(name for name in STILL_SPELLED if not _spelled(TOOLS / name))
    assert not clean, f"take {clean} off STILL_SPELLED"
