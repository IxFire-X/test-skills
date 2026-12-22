"""v0.11: the folder of the package is found by its own ``SKILL.md`` — the entry sends the agent to the orchestrator, declares the rights the orchestrator declares and is in every
delivery.  The path the request names keeps working: the entry is one more way to the same file, nothing more."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from tools import pack_registry

ROOT = Path(__file__).resolve().parents[1]
ENTRY, ORCHESTRATE = ROOT / "SKILL.md", ROOT / "skills" / "orchestrate" / "SKILL.md"


def _lines(path: Path) -> bytes:
    return path.read_bytes().replace(b"\r\n", b"\n")


def _permissions(path: Path) -> bytes:
    text = _lines(path)
    start = text.index(b"\npermissions:\n")
    return text[start:text.index(b"\n---\n", start)]


def _name(path: Path) -> str:
    return re.search(r"^name: (\S+)$", path.read_text(encoding="utf-8"), re.MULTILINE).group(1)


def test_the_root_skill_points_to_the_orchestrator() -> None:
    body = ENTRY.read_text(encoding="utf-8")
    assert "`skills/orchestrate/SKILL.md`" in body and ORCHESTRATE.is_file()
    assert "python" not in body and "http" not in body  # it starts nothing and reaches nothing: it only says what to read


def test_the_root_skill_declares_the_same_permissions() -> None:
    assert _permissions(ENTRY) == _permissions(ORCHESTRATE)


def test_the_name_of_the_root_skill_is_no_name_of_a_skill_of_the_package() -> None:
    assert _name(ENTRY) == "test-skills" and _name(ENTRY) not in [_name(path) for path in (ROOT / "skills").glob("*/SKILL.md")]


@pytest.mark.parametrize("profile", ["mode-b", "cases-only"])
def test_the_root_skill_is_a_file_of_every_delivery(profile: str) -> None:
    paths = [row["path"] for row in pack_registry.registry_rows(ROOT)]
    assert "SKILL.md" in pack_registry.profile_paths(paths, profile)
