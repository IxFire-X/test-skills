"""The module of a request by its paths (``--target``, then ``--docs``): one and only one module holds them, else the question as before."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_foreign_modules import _module
from tests.test_scan_plan_table import _scan
from tools import ready

DOC = "Поле «Имя» обязательно.\n"


def _write(project: Path, name: str) -> str:
    (project / name).parent.mkdir(parents=True, exist_ok=True)
    (project / name).write_text(DOC, encoding="utf-8")
    return name


def _project(tmp_path: Path, *modules: str) -> Path:
    for name in modules or ("api", "web"):
        _module(tmp_path, name)
    return tmp_path


def _module_row(report: dict) -> dict:
    [row] = [row for row in report["checks"] if row["id"] == "module"]
    return row


def test_a_document_inside_a_module_names_it(tmp_path: Path, monkeypatch) -> None:
    project = _project(tmp_path)
    doc = _write(project, "web/docs/req.md")
    row = _module_row(ready.check(project, [doc], "cases-only-v1"))
    assert row["level"] == "OK" and "web" in row["message"] and "по пути документа" in row["message"], row
    code, answer = _scan(project, monkeypatch, docs=[doc])
    assert code == 0 and any("web" in line for line in answer["warnings"]), answer
    [manifest] = project.glob(".pilot-runs/*/run-manifest.json")
    assert json.loads(manifest.read_text(encoding="utf-8"))["scan_request"]["module"] == "web"


def test_the_folder_of_the_code_names_the_module_before_the_document(tmp_path: Path) -> None:
    project = _project(tmp_path)
    (project / "api" / "src" / "only").mkdir()
    (project / "api" / "src" / "only" / "a.py").write_text("x = 1\n", encoding="utf-8")
    row = _module_row(ready.check(project, [_write(project, "docs/req.md")], "cases-only-v1", None, "src/only"))
    assert row["level"] == "OK" and "api" in row["message"], row


def test_the_document_decides_between_modules_that_have_the_folder(tmp_path: Path) -> None:
    project = _project(tmp_path)
    row = _module_row(ready.check(project, [_write(project, "web/req.md")], "cases-only-v1", None, "src"))
    assert row["level"] == "OK" and "web" in row["message"], row


def test_the_deepest_module_holds_the_document(tmp_path: Path) -> None:
    project = _project(tmp_path, ".", "web")
    row = _module_row(ready.check(project, [_write(project, "web/req.md")], "cases-only-v1"))
    assert row["level"] == "OK" and "web" in row["message"], row


@pytest.mark.parametrize(("docs", "target"), [(["docs/req.md"], None), (["api/req.md", "web/req.md"], None), (["docs/req.md"], "src"), (["api/req.md"], "nowhere")])
def test_paths_that_name_no_one_module_are_asked_about_and_leave_no_run(tmp_path: Path, monkeypatch, docs: list[str], target: str | None) -> None:
    project = _project(tmp_path)
    for name in docs:
        _write(project, name)
    code, answer = _scan(project, monkeypatch, docs=docs, target=target)
    assert code == 2 and answer["code"] == "MODULE_REQUIRED" and not (project / ".pilot-runs").exists(), answer


def test_a_document_alone_does_not_take_the_root_module_where_the_tests_would_go_by_it(tmp_path: Path) -> None:
    project = _project(tmp_path, ".", "web")
    doc = _write(project, "docs/req.md")
    assert _module_row(ready.check(project, [doc], "cases-only-v1"))["level"] == "OK"
    row = _module_row(ready.check(project, [doc], "local-pilot-v1"))
    assert row["level"] == "STOP" and "MODULE_REQUIRED" in row["message"], row


def test_the_root_module_is_taken_where_no_module_beside_it_can_hold_autotests(tmp_path: Path, monkeypatch) -> None:
    """A site or a folder of deployment beside the code: the package writes no autotests in TypeScript, so there is one place for them and nothing to ask."""
    project = _project(tmp_path, ".")
    (project / "website" / "pages").mkdir(parents=True)
    (project / "website" / "package.json").write_text('{"name": "site"}', encoding="utf-8")
    (project / "website" / "pages" / "a.ts").write_text("let a = 1\n", encoding="utf-8")
    code, answer = _scan(project, monkeypatch, docs=[_write(project, "docs/req.md")], profile="local-pilot-v1")
    assert answer.get("code") != "MODULE_REQUIRED" and code == 0, answer
    [manifest] = project.glob(".pilot-runs/*/run-manifest.json")
    assert json.loads(manifest.read_text(encoding="utf-8"))["scan_request"]["module"] == "root"


@pytest.mark.parametrize(("target", "read"), [("web/src", "src"), ("web", None)])
def test_a_folder_of_the_code_from_the_root_of_the_project_names_the_module_that_holds_it(tmp_path: Path, monkeypatch, target: str, read: str | None) -> None:
    """The root has a module too and held the path as well: it was taken in silence, and the tests went into it."""
    project = _project(tmp_path, ".", "web")
    doc = _write(project, "web/docs/req.md")
    row = _module_row(ready.check(project, [doc], "cases-only-v1", None, target))
    assert row["level"] == "OK" and "web" in row["message"], row
    code, answer = _scan(project, monkeypatch, docs=[doc], target=target)
    [manifest] = project.glob(".pilot-runs/*/run-manifest.json")
    request = json.loads(manifest.read_text(encoding="utf-8"))["scan_request"]
    assert code == 0 and (request["module"], request.get("target")) == ("web", read), (answer, request)
