"""v0.11, the review of the lead on the first run: the helpers of a module of tests are no code of the application; a run of cases only writes no level of the tests where it asked nothing of the stand;
the command a stop prints takes the answer the same stop suggests."""
from __future__ import annotations

import json
import os
import shlex
import subprocess
from pathlib import Path
from typing import Any

import pytest

from tests.helpers_project import write
from tests.test_scan_plan_table import _scan
from tools import init_skillsrc, ready

ROOT = Path(__file__).resolve().parents[1]
DOC = "docs/req.md"
TEXT = "# Требования\n\nFR-1. Система возвращает список.\n"
BACKEND = "[project]\nname = 'b'\ndependencies = ['fastapi']\n"
TESTS = "[project]\nname = 't'\ndependencies = ['pytest']\n"
POM = "<project><modelVersion>4.0.0</modelVersion><groupId>a</groupId><artifactId>b</artifactId><version>1</version></project>\n"


def _with_e2e(tmp_path: Path, folder: str = "helpers") -> Path:
    """A backend with its sources and a module of end-to-end tests with a folder of its own beside the tests."""
    project = tmp_path / "project"
    write(project, DOC, TEXT)
    write(project, "backend/pyproject.toml", BACKEND)
    write(project, "backend/src/app.py", "X = 1\n")
    write(project, "e2e/pyproject.toml", TESTS)
    write(project, "e2e/tests/test_x.py", "def test_x():\n    pass\n")
    write(project, f"e2e/{folder}/client.py", "X = 1\n")
    return project


def _ready(project: Path, module: str | None, profile: str = "cases-only-v1") -> dict[str, Any]:
    return ready.check(project, [DOC], profile, module, None, None, None)


def _stop(report: dict[str, Any]) -> dict[str, Any]:
    return next(row for row in report["checks"] if row["level"] == "STOP" and row["id"] == "skillsrc")


def _module(project: Path, name: str) -> dict[str, Any]:
    return next(module for module in json.loads((project / ".skillsrc").read_text(encoding="utf-8"))["modules"] if module["id"] == name)


@pytest.mark.parametrize("folder", ["helpers", "pages", "client"])
def test_the_folder_beside_the_tests_of_a_module_is_not_taken_for_the_application(tmp_path: Path, folder: str) -> None:
    report = _ready(_with_e2e(tmp_path, folder), "e2e")
    assert "modules.e2e.paths.context" in _stop(report)["message"], report["checks"]
    assert not [row for row in report["checks"] if row["id"] == "skillsrc:code-folder"], report["checks"]


def test_autotests_ask_the_stand_of_a_module_with_helpers_and_take_the_answers(tmp_path: Path) -> None:
    project = _with_e2e(tmp_path)
    assert "service_url_env" in _stop(_ready(project, "e2e", "local-pilot-v1"))["message"]
    answers = {"module:e2e:service_url_env": "PETS_URL", "module:e2e:paths.context": "backend"}
    assert init_skillsrc.ensure_skillsrc(project, answers, write=True, selected_module="e2e")["status"] == "created"
    assert _module(project, "e2e")["service_url_env"] == "PETS_URL"


@pytest.mark.parametrize("autotests", [False, True], ids=["cases", "autotests"])
def test_the_folders_of_the_module_are_offered_and_their_answer_is_taken(tmp_path: Path, autotests: bool) -> None:
    project = _with_e2e(tmp_path, "client")
    said = [row["message"] for row in _ready(project, "e2e", "local-pilot-v1" if autotests else "cases-only-v1")["checks"] if row["id"] == "skillsrc:module-folders"]
    assert said and '"module:e2e:paths.source": "client"' in said[0], said
    answered = init_skillsrc.ensure_skillsrc(project, {"module:e2e:paths.source": "client"}, write=True, selected_module="e2e", autotests=autotests)
    assert answered["status"] == "created" and _module(project, "e2e")["paths"]["source"] == ["client"], answered


def _tests_only(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    write(project, DOC, TEXT)
    write(project, "pyproject.toml", TESTS)
    write(project, "tests/test_x.py", "def test_x():\n    pass\n")
    return project


def test_cases_write_no_level_of_the_tests_where_the_stand_was_not_asked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _tests_only(tmp_path)
    code, answer = _scan(project, monkeypatch, docs=[DOC])
    assert code == 0, answer
    assert "test" not in _module(project, "root"), _module(project, "root")
    receipt = init_skillsrc.ensure_skillsrc(project, {}, write=False)  # what autotests ask next
    assert [question["field"] for question in receipt["questions"]] == ["modules.root.service_url_env"], receipt


def _run_printed(fix: str, answers: dict[str, str], project: Path) -> dict[str, Any]:
    """The command the stop prints, as a person runs it: the answers in a file of the project, the printed line with its name."""
    path = write(project, ".pilot-runs/init/answers.json", json.dumps(answers))
    line = fix.split("повторите: ", 1)[1].replace("<файл>", f'"{path}"')
    done = subprocess.run(line if os.name == "nt" else shlex.split(line), cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=200)
    return json.loads(done.stdout)


def test_the_printed_command_takes_the_answer_of_a_question_about_the_code_of_another_module(tmp_path: Path) -> None:
    project = tmp_path / "project"
    write(project, DOC, TEXT)
    write(project, "app/pom.xml", POM)
    write(project, "app/src/main/java/a/Main.java", "package a; class Main {}\n")
    write(project, "autotests/pom.xml", POM)
    write(project, "autotests/src/test/java/a/MainTest.java", "package a; class MainTest {}\n")
    stop = _stop(_ready(project, "autotests"))
    report = _run_printed(stop["fix"], {"module:autotests:paths.context": "app"}, project)
    assert report["status"] == "created", report


def test_the_printed_command_takes_the_answer_about_the_folders_without_new_questions(tmp_path: Path) -> None:
    project = tmp_path / "project"
    write(project, DOC, TEXT)
    write(project, "pom.xml", POM)
    write(project, "build.gradle", "plugins { id 'java' }\n")
    write(project, "server/Main.java", "class Main {}\n")
    write(project, "client/Main.java", "class Main {}\n")
    stop = _stop(_ready(project, None))
    report = _run_printed(stop["fix"], {"module:root:paths.source": "server,client"}, project)
    assert report["status"] == "created", report
