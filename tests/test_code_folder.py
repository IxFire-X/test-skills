"""v0.11, the first run: a module whose code lies in a folder discovery does not know (``app`` of a FastAPI backend) is not asked where its code is — one folder of code is
taken and said; several are named by the question, all of them folders of this module; the example answer is one the module takes, never a folder of another."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from tests.helpers_project import junction, write
from tools import init_skillsrc, ready

DOC = "docs/req.md"
TEXT = "# Требования\n\nFR-1. Система возвращает список.\n"
PROJECT = "[project]\nname = 'x'\ndependencies = ['fastapi', 'pytest']\n"  # an application: its build names a web framework; the test runner is no question


def _backend(tmp_path: Path, *folders: str, loose: bool = False) -> Path:
    """A project of a backend with *folders* of code, tests, and a sibling frontend."""
    project = tmp_path / "project"
    write(project, DOC, TEXT)
    write(project, "backend/pyproject.toml", PROJECT)
    write(project, "backend/tests/test_app.py", "def test_x():\n    pass\n")
    write(project, "backend/scripts/prestart.py", "X = 1\n")  # not the code of the application
    for folder in folders:
        write(project, f"backend/{folder}/main.py", "X = 1\n")
    if loose:
        write(project, "backend/main.py", "X = 1\n")
    write(project, "frontend/package.json", '{"name": "front"}\n')
    write(project, "frontend/src/main.ts", "export const x = 1\n")
    return project


def _ready(project: Path, profile: str = "cases-only-v1") -> dict[str, Any]:
    return ready.check(project, [DOC], profile, "backend", None, None, None)


def _stop(report: dict[str, Any]) -> dict[str, Any]:
    return next(row for row in report["checks"] if row["level"] == "STOP" and row["id"] == "skillsrc")


def _source(project: Path) -> list[str] | None:
    modules = json.loads((project / ".skillsrc").read_text(encoding="utf-8"))["modules"]
    return next(module for module in modules if module["id"] == "backend").get("paths", {}).get("source")


def test_one_folder_of_code_is_taken_and_said(tmp_path: Path) -> None:
    project = _backend(tmp_path, "app")
    report = _ready(project)
    assert not [row for row in report["checks"] if row["level"] == "STOP" and row["id"] in ("skillsrc", "module")], report["checks"]
    assert [row["message"] for row in report["checks"] if row["id"] == "skillsrc:code-folder"] == ["Код модуля backend: папка app — других папок с кодом в нём нет."]
    assert init_skillsrc.ensure_skillsrc(project, {}, write=True, selected_module="backend", autotests=False)["status"] == "created"
    assert _source(project) == ["app"]


@pytest.mark.parametrize("profile", ["cases-only-v1", "local-pilot-v1"])
def test_several_folders_of_code_are_named_by_the_question_and_only_folders_of_the_module(tmp_path: Path, profile: str) -> None:
    stop = _stop(_ready(_backend(tmp_path, "app", "worker"), profile))
    assert "app" in stop["message"] and "worker" in stop["message"] and "frontend" not in stop["message"] + stop["fix"], stop
    assert '"module:backend:paths.source": "app"' in stop["fix"], stop["fix"]


def test_autotests_ask_about_the_one_folder_and_offer_it_not_a_folder_of_another_module(tmp_path: Path) -> None:
    stop = _stop(_ready(_backend(tmp_path, "app"), "local-pilot-v1"))
    assert "где лежит исходный код модуля backend" in stop["message"] and "Папки с кодом в модуле: app" in stop["message"], stop["message"]
    assert '"module:backend:paths.source": "app"' in stop["fix"] and "frontend" not in stop["message"] + stop["fix"], stop


def test_an_answer_of_the_person_is_taken_for_a_question_the_package_would_answer_itself(tmp_path: Path) -> None:
    project = _backend(tmp_path, "app")  # one folder: taken without a question — unless the person, or an older instruction, answers it
    answered = init_skillsrc.ensure_skillsrc(project, {"module:backend:paths.source": "app"}, write=True, selected_module="backend", autotests=False)
    assert answered["status"] == "created" and _source(project) == ["app"], answered


def test_the_answer_of_several_folders_is_taken_by_init(tmp_path: Path) -> None:
    project = _backend(tmp_path, "app", "worker")
    answered = init_skillsrc.ensure_skillsrc(project, {"module:backend:paths.source": "app,worker"}, write=True, selected_module="backend", autotests=False)
    assert answered["status"] == "created" and _source(project) == ["app", "worker"], answered


def test_code_beside_the_folders_leaves_the_question(tmp_path: Path) -> None:
    message = _stop(_ready(_backend(tmp_path, "app", loose=True)))["message"]
    assert "где лежит исходный код модуля backend" in message and "Папки с кодом в модуле: app" in message, message


def test_the_example_of_a_question_about_the_code_of_another_module_is_no_folder_of_it(tmp_path: Path) -> None:
    project = _backend(tmp_path)  # tests only: no folder of code of its own, the sibling is a candidate
    stop = _stop(_ready(project))
    assert '"module:backend:paths.context": "no-application-code"' in stop["fix"], stop
    assert '": "frontend"' not in stop["fix"], stop["fix"]


def test_a_folder_that_holds_another_module_is_no_code_of_the_outer_one(tmp_path: Path) -> None:
    project = tmp_path / "project"
    write(project, DOC, TEXT)
    write(project, "pyproject.toml", PROJECT)
    write(project, "app/main.py", "X = 1\n")
    write(project, "tests/test_app.py", "def test_x():\n    pass\n")
    write(project, "packages/tool/pyproject.toml", PROJECT)
    write(project, "packages/tool/src/tool.py", "X = 1\n")
    receipt = init_skillsrc.ensure_skillsrc(project, {}, write=True, selected_module="root", autotests=False)
    assert receipt["status"] == "created", receipt
    modules = json.loads((project / ".skillsrc").read_text(encoding="utf-8"))["modules"]
    assert next(module for module in modules if module["id"] == "root")["paths"]["source"] == ["app"]


@pytest.mark.parametrize("left_out", ["venv", "node_modules", "build", "__pycache__"])
def test_a_folder_left_out_by_its_name_is_no_folder_of_code(tmp_path: Path, left_out: str) -> None:
    project = _backend(tmp_path, "app")
    write(project, f"backend/{left_out}/lib.py", "X = 1\n")
    assert init_skillsrc.ensure_skillsrc(project, {}, write=True, selected_module="backend", autotests=False)["status"] == "created"
    assert _source(project) == ["app"]


def test_a_junction_beside_the_code_is_no_folder_of_it_and_is_not_opened(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _backend(tmp_path, "app")
    write(tmp_path / "outside", "lib.py", "X = 1\n")
    junction(project / "backend" / "linked", tmp_path / "outside")
    opened: list[str] = []
    real = os.scandir
    monkeypatch.setattr(os, "scandir", lambda path=".": (opened.append(os.fspath(path)), real(path))[1])
    assert init_skillsrc.ensure_skillsrc(project, {}, write=True, selected_module="backend", autotests=False)["status"] == "created"
    assert _source(project) == ["app"]
    assert not [path for path in opened if Path(path).name == "linked"], opened
