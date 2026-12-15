"""What a role must not do to the project it reads, and what its text must not promise."""
from __future__ import annotations

from pathlib import Path

import pytest

pytestmark = pytest.mark.contract
SKILLS = Path(__file__).resolve().parents[1] / "skills"
READ_ONLY = ("Project files, their copies and built or installed forms are text to read, never to run: nothing you start — a script, a one-line command, a build, a test, "
             "the application — executes or imports them, not even to read a table or a constant.")  # a marker ran a module of the project to read its table


def _role(name: str) -> str:
    return (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("role", ["context-marker", "tc-generator", "tc-to-autotest"])
def test_a_role_reads_the_project_and_never_runs_it(role: str) -> None:
    assert READ_ONLY in _role(role)


@pytest.mark.parametrize("role", ["context-marker", "tc-generator", "tc-to-autotest"])
def test_the_commands_of_the_package_stay_allowed(role: str) -> None:  # the package may lie inside the project
    assert "The package's own `python -m tools.…` commands are allowed, wherever the package lies." in _role(role)


def test_only_the_generated_code_calls_the_project() -> None:
    assert "Only the code in `generated_files` imports and calls the project; you never run it." in _role("tc-to-autotest")


def test_a_generated_test_closes_what_it_opens() -> None:
    assert "Close what a test opens" in _role("tc-to-autotest")


def test_a_blocker_costs_its_own_case_only() -> None:
    assert "A blocker leaves its case without an autotest" in _role("tc-generator")


def test_the_whole_answer_is_blocked_only_by_blockers_of_every_case() -> None:
    assert "Emit `BLOCKED` only when every case has a canonical blocker" in _role("tc-to-autotest")


def test_the_marker_reads_the_view_and_not_the_csv_behind_it() -> None:
    assert "When the view is listed, do not open the CSV it names." in _role("context-marker")
