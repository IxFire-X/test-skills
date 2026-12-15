"""What a role must not do to the project it reads, and what its text must not promise."""
from __future__ import annotations

from pathlib import Path

import pytest

pytestmark = pytest.mark.contract
SKILLS = Path(__file__).resolve().parents[1] / "skills"
READ_ONLY = ("Project files are for you to read as text, never to run: no script of yours executes, imports or evaluates them (`exec`, `eval`, `import`), "
             "you start no build and no test, not even to read a table or a constant.")  # a marker ran a module of the project to read its table


def _role(name: str) -> str:
    return (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("role", ["context-marker", "tc-generator", "tc-to-autotest"])
def test_a_role_reads_the_project_and_never_runs_it(role: str) -> None:
    assert READ_ONLY in _role(role)


def test_the_generated_tests_still_import_the_project() -> None:
    assert "The generated tests import and call the project as usual." in _role("tc-to-autotest")


def test_a_generated_test_closes_what_it_opens() -> None:
    assert "Close what a test opens" in _role("tc-to-autotest")


def test_a_blocker_costs_its_own_case_only() -> None:
    assert "A blocker leaves its case without an autotest" in _role("tc-generator")


def test_the_marker_never_opens_the_csv_beside_the_read_list() -> None:
    assert "never open the CSV beside it" in _role("context-marker")
