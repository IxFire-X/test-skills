"""A path the person names is read from the project, and a command the package prints works as it is printed.

``--target``: from the root of the module, else (as a person copies it) from the root of the project, inside the module; «.», «./» and the module root itself are the
whole module; an absolute path stays refused.  ``--answers`` and ``--replacement-approval``: from the root of the project, wherever the command is run from.  Nothing leaves the module (``--target``)
or the project (the files) in any row.

One folder however it is named is one request.  A file named from the working folder, as a shell completes it, is read too where nothing lies under that name in the project."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tests.helpers_project import junction, write
from tests.helpers_run import scan_nested
from tests.test_documents_only import _built_later
from tests.test_first_run import _python_project
from tools import init_skillsrc, run_scan
from tools.command_text import HostStop
from tools.project_inventory import build_inventory

PACK = Path(__file__).resolve().parents[1]
PROJECT_FILE = "[project]\nname = 'x'\ndependencies = ['fastapi', 'pytest']\n"


def _root_module(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    for name in ("pyproject.toml", "docs/req.md", "src/a.py", "src/sub/b.py", "other/c.py"):
        write(project, name, "X = 1\n")
    (project / "empty").mkdir()
    write(tmp_path / "outside", "o.py", "X = 1\n")
    junction(project / "link", tmp_path / "outside")
    return project


def _inner_module(tmp_path: Path, *extra: str) -> Path:
    project = tmp_path / "project"
    for name in ("backend/pyproject.toml", "backend/src/a.py", "backend/tests/t.py", "frontend/src/m.ts", *extra):
        write(project, name, "X = 1\n")
    write(tmp_path / "outside", "o.py", "X = 1\n")
    junction(project / "backend" / "link", tmp_path / "outside")
    junction(project / "jbackend", project / "backend")  # a link beside the module that leads into it
    return project


def _inventory(project: Path, module_root: Path) -> dict[str, Any]:
    return build_inventory(project, module_root, generated_roots=(project / ".pilot-runs",))


def _taken(project: Path, base: str, target: str | None) -> set[str]:
    module_root = project if base == "." else project / base
    inventory = _inventory(project, module_root)
    ids = set(run_scan._context_scope_ids(inventory, project, module_root, target))
    return {item["project_path"] for item in inventory["files"] if item["opaque_id"] in ids}


def _all(project: Path, base: str) -> set[str]:
    return _taken(project, base, None)


def _named(project: Path, target: str) -> str:
    """The row of a table: ``{abs}`` is the project, ``{out}`` the folder beside it."""
    return target.replace("{abs}", str(project)).replace("{out}", str(project.parent / "outside"))


# --target, the module is the project

SRC = {"src/a.py", "src/sub/b.py"}


@pytest.mark.parametrize("target, expected", [
    ("src", SRC), ("src/", SRC), ("./src", SRC), (" src ", SRC), ("src/sub", {"src/sub/b.py"}), ("src\\sub", {"src/sub/b.py"}), ("other/c.py", {"other/c.py"}),
])
def test_a_folder_or_a_file_of_the_project_is_taken(tmp_path: Path, target: str, expected: set[str]) -> None:
    assert _taken(_root_module(tmp_path), ".", target) == expected


@pytest.mark.parametrize("target", [".", "./", ".\\"])
def test_a_dot_is_the_whole_project(tmp_path: Path, target: str) -> None:
    project = _root_module(tmp_path)
    assert _taken(project, ".", target) == _all(project, ".")


@pytest.mark.parametrize("target, why", [
    ("missing", "missing"), ("empty", "no eligible"), ("..", "stay inside"), ("../outside", "stay inside"), ("src/../other", "stay inside"),
    ("/src", "stay inside|missing"), ("{out}", "stay inside"), ("//server/share", "stay inside"), ("C:src", "stay inside"), ("", "stay inside"),
    ("link", "reparse"), ("link/o.py", "reparse"), ("{abs}/link", "stay inside"), ("{abs}/../outside", "stay inside"),
    ("{abs}", "stay inside"), ("{abs}/src", "stay inside"), ("{abs}\\src\\sub", "stay inside"),
    ("...", "only dots"), (". .", "only dots"), (".. .", "only dots"), ("src/...", "only dots"),
])
def test_what_is_outside_the_project_or_holds_no_file_is_refused(tmp_path: Path, target: str, why: str) -> None:
    project = _root_module(tmp_path)
    with pytest.raises(HostStop) as stop:
        _taken(project, ".", _named(project, target))
    assert stop.value.code == "SOURCE_TARGET_INVALID"
    assert any(part in str(stop.value) for part in why.split("|")), str(stop.value)


# --target, the module lies in a folder of the project

BACKEND_SRC = {"backend/src/a.py"}


@pytest.mark.parametrize("target, expected", [("src", BACKEND_SRC), ("./src", BACKEND_SRC), ("src/a.py", BACKEND_SRC), (".", None), ("./", None)])
def test_a_path_from_the_root_of_the_module_is_taken(tmp_path: Path, target: str, expected: set[str] | None) -> None:
    project = _inner_module(tmp_path)
    assert _taken(project, "backend", target) == (_all(project, "backend") if expected is None else expected)


@pytest.mark.parametrize("target, expected", [
    ("backend", None), ("backend/", None), ("./backend", None), ("backend/src", BACKEND_SRC), ("backend\\src\\a.py", BACKEND_SRC),
])
def test_a_path_as_it_is_seen_from_the_project_is_taken(tmp_path: Path, target: str, expected: set[str] | None) -> None:
    project = _inner_module(tmp_path)
    assert _taken(project, "backend", _named(project, target)) == (_all(project, "backend") if expected is None else expected)


def test_a_folder_of_the_module_that_is_called_as_the_module_stays_that_folder(tmp_path: Path) -> None:
    project = _inner_module(tmp_path, "backend/backend/x.py")
    assert _taken(project, "backend", "backend") == {"backend/backend/x.py"}


@pytest.mark.parametrize("target", [
    "frontend", "frontend/src", "../frontend", "..", "backend/../frontend", "backend/missing", "link", "backend/link", "{out}",
    "{abs}", "{abs}/frontend", "{abs}/frontend/src", "{abs}/backend", "{abs}/backend/src", "{abs}/backend/link",
    "jbackend", "jbackend/src", "...", "backend/. .",
])
def test_what_is_outside_the_module_or_absolute_is_refused(tmp_path: Path, target: str) -> None:
    project = _inner_module(tmp_path)
    with pytest.raises(HostStop) as stop:
        _taken(project, "backend", _named(project, target))
    assert stop.value.code == "SOURCE_TARGET_INVALID", str(stop.value)


@pytest.mark.parametrize("target", ["package.json", "frontend", "frontend/src"])
def test_what_lies_beside_the_module_is_refused_as_outside_it(tmp_path: Path, target: str) -> None:
    project = _inner_module(tmp_path, "package.json")  # a file of the root of the project is in the inventory of the module
    with pytest.raises(HostStop) as stop:
        _taken(project, "backend", target)
    assert "escapes selected module" in str(stop.value)


# the folder of code the request named, as init judges it


@pytest.mark.parametrize("base, code, named", [
    (".", "src", True), (".", "src/", True), (".", "src\\sub", True), (".", "src/a.py", False), (".", "missing", False), (".", "../outside", False),
    (".", "link", False), (".", None, False), (".", ".", True), (".", "./", True), (".", "{abs}/src", False),
])
def test_init_takes_the_folder_of_code_of_the_request(tmp_path: Path, base: str, code: str | None, named: bool) -> None:
    project = _root_module(tmp_path)
    assert init_skillsrc._code_folder(project.resolve(), base, None if code is None else _named(project, code)) is named


@pytest.mark.parametrize("code, named", [
    ("src", True), ("frontend", False), ("../frontend", False), ("backend/link", False), ("backend", True), ("backend/src", True), (".", True),
])
def test_init_takes_the_folder_of_code_of_an_inner_module(tmp_path: Path, code: str, named: bool) -> None:
    assert init_skillsrc._code_folder(_inner_module(tmp_path).resolve(), "backend", code) is named


@pytest.mark.parametrize("leads", ["project/backend", "outside"])
def test_a_module_behind_a_link_has_no_folder_of_code(tmp_path: Path, leads: str) -> None:
    project = _inner_module(tmp_path).resolve()
    write(tmp_path / "outside", "src/o.py", "X = 1\n")
    junction(project / "linked", tmp_path.resolve() / leads)
    assert init_skillsrc._code_folder(project, "linked", "src") is False


# one folder however it is named is one request


@pytest.mark.parametrize("again", ["services/api/src", "./src", "src/", "services\\api\\src"])
def test_a_folder_named_another_way_meets_the_open_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, again: str) -> None:
    project = _python_project(tmp_path, runtime=False)
    code, first = scan_nested(project, monkeypatch, target="src")
    assert code == 0, first
    code, second = scan_nested(project, monkeypatch, target=again)
    assert code == 2 and second["reason"] == "SCAN_RUN_IN_PROGRESS" and second["run_id"] == first["run_id"], second


# --answers and --replacement-approval of init

ANSWERS = ".pilot-runs/init/answers.json"


def _asking(tmp_path: Path) -> Path:
    """A project whose init asks where its code is: two folders of code."""
    project = tmp_path / "project"
    write(project, "pyproject.toml", PROJECT_FILE)
    write(project, "app/main.py", "X = 1\n")
    write(project, "worker/main.py", "X = 1\n")
    write(project, "tests/test_app.py", "def test_x():\n    pass\n")
    write(project, ANSWERS, json.dumps({"module:root:paths.source": "app"}))
    return project


def _init(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], cwd: Path, *words: str) -> tuple[int, dict[str, Any]]:
    cwd.mkdir(parents=True, exist_ok=True)
    monkeypatch.chdir(cwd)
    monkeypatch.setattr(sys, "argv", ["init_skillsrc", *words])
    try:
        code = init_skillsrc.main()
    except SystemExit as stop:  # a share is refused while the command line is read
        return int(stop.code or 0), {"status": "error"}
    return code, json.loads(capsys.readouterr().out)


def _answered(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], project: Path, cwd: Path, answers: str) -> tuple[int, dict[str, Any]]:
    return _init(monkeypatch, capsys, cwd, "--project", str(project), "--profile", "cases-only", "--answers", answers)


@pytest.mark.parametrize("where, answers", [
    ("project", ANSWERS), ("elsewhere", "{abs}/.pilot-runs/init/answers.json"),
    ("elsewhere", ANSWERS),
    pytest.param("elsewhere", ".pilot-runs\\init\\answers.json", marks=pytest.mark.skipif(os.name != "nt", reason="a backslash separates folders on Windows only")),
])
def test_the_file_of_answers_is_read_from_the_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], where: str, answers: str) -> None:
    project = _asking(tmp_path)
    cwd = project if where == "project" else tmp_path / where
    code, report = _answered(monkeypatch, capsys, project, cwd, _named(project, answers))
    assert code == 0 and report["status"] == "preview" and not report.get("questions"), report


@pytest.mark.parametrize("answers", ["../outside/answers.json", "{out}/answers.json", "link/answers.json", "//server/share/answers.json"])
def test_a_file_of_answers_outside_the_project_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], answers: str) -> None:
    project = _asking(tmp_path)
    write(tmp_path / "outside", "answers.json", json.dumps({"module:root:paths.source": "app"}))
    junction(project / "link", tmp_path / "outside")
    code, report = _answered(monkeypatch, capsys, project, tmp_path / "elsewhere", _named(project, answers))
    assert code == 2 and report["status"] == "error", report


def test_the_consent_file_is_read_from_the_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _asking(tmp_path)
    write(project, ".pilot-runs/init/approval.json", "[]")  # read, then refused as no object: the path was found
    code, report = _init(monkeypatch, capsys, tmp_path / "elsewhere", "--project", str(project), "--replacement-approval", ".pilot-runs/init/approval.json")
    assert code == 2 and report["errors"] == ["replacement approval must be an object"], report


@pytest.mark.parametrize("folder, project, answers", [
    (".", "project", "project/" + ANSWERS), ("project/sub", "{abs}", "a.json"),
])
def test_a_file_named_from_the_working_folder_is_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], folder: str, project: str,
                                                      answers: str) -> None:
    held = _asking(tmp_path)
    write(held, "sub/a.json", json.dumps({"module:root:paths.source": "app"}))
    code, report = _init(monkeypatch, capsys, tmp_path / folder, "--project", _named(held, project), "--profile", "cases-only", "--answers", answers)
    assert code == 0 and report["status"] == "preview" and not report.get("questions"), report


def test_the_consent_file_named_from_the_working_folder_is_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write(_asking(tmp_path), ".pilot-runs/init/approval.json", "[]")
    code, report = _init(monkeypatch, capsys, tmp_path, "--project", "project", "--replacement-approval", "project/.pilot-runs/init/approval.json")
    assert code == 2 and report["errors"] == ["replacement approval must be an object"], report


def test_the_consent_command_names_whole_the_answers_read_from_the_working_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _built_later(tmp_path, capsys).resolve()  # a .skillsrc of a project of documents that got code: its replacement is asked
    write(project, "sub/a.json", json.dumps({"module:root:service_url_env": "no-stand"}))
    code, report = _init(monkeypatch, capsys, project / "sub", "--project", str(project), "--answers", "a.json", "--write")
    assert code == 3 and f'--answers "{project / "sub" / "a.json"}"' in report["fix"], report


@pytest.mark.parametrize("flag, value", [
    ("--answers", "nowhere.json"), ("--answers", "{out}/answers.json"), ("--replacement-approval", "nowhere.json"),
])
def test_a_file_that_is_not_taken_is_refused_in_words_with_a_way_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], flag: str,
                                                                     value: str) -> None:
    project = _asking(tmp_path)
    write(tmp_path / "outside", "answers.json", "{}")
    code, report = _init(monkeypatch, capsys, tmp_path / "elsewhere", "--project", str(project), flag, _named(project, value))
    assert code == 2 and flag in report["message"] and "внутри проекта" in report["fix"], report


# a command that cannot be printed


@pytest.mark.parametrize("project", ["project", "{abs}"])
def test_a_project_that_no_command_can_name_is_refused_as_scan_refuses_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
                                                                          project: str) -> None:
    held = _asking(tmp_path / "R&D")
    code, report = _init(monkeypatch, capsys, tmp_path / "R&D", "--project", _named(held, project), "--profile", "cases-only")
    assert code == 2 and report["errors"] == ["COMMAND_NOT_PRINTABLE"] and "&" in report["fix"], report


def test_the_command_printed_with_the_questions_works_from_the_folder_of_the_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _asking(tmp_path)
    _, report = _init(monkeypatch, capsys, tmp_path / "elsewhere", "--project", str(project), "--profile", "cases-only")
    command = report["fix"].split("и повторите: ", 1)[1].replace("<файл>", ANSWERS)
    done = subprocess.run(command, cwd=PACK, shell=True, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0 and json.loads(done.stdout)["status"] == "created", done.stdout + done.stderr


@pytest.mark.parametrize("project", ["project", "{abs}"])
def test_every_path_of_the_printed_consent_command_is_whole(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, project: str) -> None:
    monkeypatch.chdir(tmp_path)
    proposal = {"proposed_digest": "sha256:" + "a" * 64, "original_digest": "sha256:" + "b" * 64}
    said = init_skillsrc.replacement_hint(Path(_named(tmp_path / "project", project)), proposal, answers=ANSWERS)
    whole = str(tmp_path / "project")
    assert f'--project "{whole}"' in said and f'--immutable-evidence-dir "{Path(whole) / ".pilot-runs" / "init"}"' in said, said
    assert f'--replacement-approval "{Path(whole) / ".pilot-runs" / "init" / "approval.json"}"' in said, said
