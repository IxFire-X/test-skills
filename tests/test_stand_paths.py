"""v0.11 (С31): the address of a stand is checked before the build, not after a hundred red tests — where no path of the cases is a path the project's own tests call and, with or without one first segment,
some are, the line beside the command of the build says so.  The value of the variable is never read, nothing is sent."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.helpers_accept import flow, python_answer, python_run
from tools import exec_commands, existing_tests, stand


def _document(*paths: str) -> dict[str, Any]:
    return {"test_cases": [{"steps": [{"inputs": [], "operation": {"method": "GET", "path": path}, "expectations": []}]} for path in paths]}


@pytest.mark.parametrize("cases, tests, found", [
    (["/api/users", "/api/users/{id}"], ["GET /users/{}"], ("api", True)),
    (["/users"], ["GET /api/users", "GET /api/pets"], ("api", False)),
    (["/api/users"], ["GET /api/users", "GET /other"], None),  # a path of both: the addresses agree
    (["/api/users"], ["GET /pets"], None),  # nothing to tell from
    (["/api/users"], [], None),  # a project without tests of its own
], ids=["cases-have-it", "tests-have-it", "same", "unrelated", "no-tests"])
def test_a_prefix_that_only_one_side_has_is_named(cases: list[str], tests: list[str], found: tuple[str, bool] | None) -> None:
    assert existing_tests.prefix_difference(_document(*cases), tests) == found


def test_the_method_of_a_call_is_part_of_the_path() -> None:
    assert existing_tests.prefix_difference(_document("/api/users"), ["POST /users"]) is None


def _materialized(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, found: tuple[str, bool] | None, at_stand: bool = True) -> dict:
    monkeypatch.setattr(stand, "module_stand", lambda *_: {"service_url_env": "PETS_URL", "tests_only": False} if at_stand else None)
    monkeypatch.setattr(existing_tests, "prefix_difference", lambda *_: found)
    run = python_run(tmp_path)
    log = flow(run, python_answer(run))
    assert log[-1][0] == "materialize" and log[-1][1] == 0, log
    return log[-1][2]


@pytest.mark.parametrize("found, words", [
    (("api", True), "Пути кейсов начинаются с /api, тесты проекта ходят без него. До сборки проверьте: PETS_URL плюс /api/… — настоящий адрес приложения?"),
    (("api", False), "Тесты проекта ходят с /api, а пути кейсов — без него. До сборки проверьте: PETS_URL оканчивается на /api?"),
], ids=["cases-have-it", "tests-have-it"])
def test_the_command_of_the_build_carries_the_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, found: tuple[str, bool], words: str) -> None:
    assert _materialized(tmp_path, monkeypatch, found=found)["stand_paths_note"] == words


@pytest.mark.parametrize("found, at_stand", [(None, True), (("api", True), False)], ids=["nothing-to-say", "no-stand"])
def test_nothing_is_said_where_there_is_nothing_to_say(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, found: tuple[str, bool] | None, at_stand: bool) -> None:
    assert "stand_paths_note" not in _materialized(tmp_path, monkeypatch, found=found, at_stand=at_stand)


def test_a_segment_that_reads_as_a_password_is_not_printed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    token = "gh" + "p_" + "A1b2C3d4E5f6G7h8J9k0L1m2"  # built in pieces
    assert token not in _materialized(tmp_path, monkeypatch, found=(token, True))["stand_paths_note"]
