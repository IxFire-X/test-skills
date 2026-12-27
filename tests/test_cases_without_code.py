"""A run of cases only needs a document, not code: a project the package finds no code in, or whose stack it does not read, goes by the documents and the person is told; with autotests it stops."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.helpers_project import write
from tests.test_scan_plan_table import _scan
from tools import ready, run_scan
from tools.init_skillsrc import ensure_skillsrc

DOC = "docs/r.md"


def _project(tmp_path: Path, files: dict[str, str]) -> Path:
    for rel, text in {DOC: "# Требования\n\nFR-1. Возвращает список.\n", **files}.items():
        write(tmp_path, rel, text)
    return tmp_path


def _rows(project: Path, profile: str = "cases-only-v1", target: str | None = None) -> dict[str, dict[str, Any]]:
    return {row["id"]: row for row in ready.check(project, [DOC], profile, None, target)["checks"]}


def _stops(rows: dict[str, dict[str, Any]]) -> list[str]:
    return [name for name, row in rows.items() if row["level"] == "STOP" and name != "pack"]


@pytest.mark.parametrize("files, said", [
    ({"requirements.txt": "mkdocs\n", "mkdocs.yml": "site_name: x\n"}, "кода в модуле root пакет не нашёл"),
    ({"App.sln": "", "src/App.csproj": "<Project/>", "src/P.cs": "class P {}\n"}, "пакет не разбирает (.NET: *.csproj, *.sln)"),
    ({"tooling/export.py": "x = 1\n"}, "у кода проекта (*.py) нет файла сборки"),
], ids=["a build file alone", "another stack", "a script beside the documents"])
def test_ready_and_scan_go_by_the_documents(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, files: dict[str, str], said: str) -> None:
    project = _project(tmp_path, files)
    rows = _rows(project)
    assert not _stops(rows) and rows["module:foreign"]["level"] == "WARN" and said in rows["module:foreign"]["message"], rows
    given: list[str] = []
    batches = run_scan.select_context_batches

    def spy(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        found = batches(*args, **kwargs)
        given.extend(item["project_path"] for batch in found for item in batch["files"])
        return found

    monkeypatch.setattr(run_scan, "select_context_batches", spy)
    code, answer = _scan(project, monkeypatch, docs=[DOC])
    assert code == 0 and DOC in given and not [path for path in given if path.endswith((".cs", ".py"))], (answer, given)


def test_the_code_of_an_unread_stack_goes_when_its_folder_is_named(tmp_path: Path) -> None:
    from tools import scan_plan

    project = _project(tmp_path, {"App.sln": "", "src/P.cs": "class P {}\n"})

    def kept(target: str | None) -> list[str]:
        inventory = scan_plan.build_plan(project, [DOC], profile="cases-only-v1", target=target)["inventory"]
        ids = run_scan.context_preview(inventory, project, project, [DOC], target, None, True, True)[0]
        return [item["project_path"] for item in inventory["files"] if item["opaque_id"] in ids]

    assert "src/P.cs" not in kept(None) and DOC in kept(None) and "src/P.cs" in kept("src")


@pytest.mark.parametrize("folder", ["groovy", "scala"])
def test_a_language_of_the_jvm_the_package_does_not_know_asks_nothing(tmp_path: Path, folder: str) -> None:
    rows = _rows(_project(tmp_path, {"pom.xml": "<project/>", f"src/main/{folder}/A.{folder}": "class A {}\n"}))
    assert not _stops(rows) and "module:foreign" not in rows, rows


def test_folders_of_code_to_choose_from_are_still_asked(tmp_path: Path) -> None:
    assert _stops(_rows(_project(tmp_path, {"requirements.txt": "django\n", "shop/a.py": "x = 1\n", "cart/b.py": "x = 1\n"})))[0] == "skillsrc"


def test_autotests_still_stop(tmp_path: Path) -> None:
    assert _stops(_rows(_project(tmp_path, {"App.sln": "", "src/P.cs": "class P {}\n"}), "local-pilot-v1"))


def test_the_written_file_is_read_again(tmp_path: Path) -> None:
    project = _project(tmp_path, {"App.sln": "", "src/P.cs": "class P {}\n"})
    assert ensure_skillsrc(project, {}, True, autotests=False)["status"] == "created"
    rows = _rows(project)
    assert not _stops(rows) and rows["skillsrc"]["level"] == "OK", rows


@pytest.mark.parametrize("target, goes", [(None, "только по документам"), ("backend/app", "модель прочитает названную папку")], ids=["no folder", "the folder is named"])
def test_code_that_came_after_the_file_is_said_with_the_module_to_name(tmp_path: Path, target: str | None, goes: str) -> None:
    project = _project(tmp_path, {})
    assert ensure_skillsrc(project, {}, True)["status"] == "created"
    _project(tmp_path, {"backend/requirements.txt": "fastapi\n", "backend/app/main.py": "x = 1\n", "frontend/package.json": '{"name": "f"}', "frontend/src/App.tsx": "x\n"})
    row = _rows(project, target=target)["module:foreign"]
    assert "не разбирает (" not in row["message"] and "backend, frontend" in row["message"] and goes in row["message"], row
    assert "--module backend" in row["fix"] and "--target" not in row["fix"], row
    named = {item["id"]: item for item in ready.check(project, [DOC], "cases-only-v1", "backend")["checks"]}
    assert "module:foreign" not in named and named["module"]["level"] == "OK", named


def test_a_named_folder_of_an_unread_stack_is_not_advised_again(tmp_path: Path) -> None:
    row = _rows(_project(tmp_path, {"App.sln": "", "src/P.cs": "class P {}\n"}), target="src")["module:foreign"]
    assert "модель прочитает названную папку" in row["message"] and "fix" not in row, row


@pytest.mark.parametrize("files, no_code", [
    ({"requirements.txt": "mkdocs\n", "mkdocs.yml": "site_name: x\n"}, True),
    ({"App.sln": "", "src/App.csproj": "<Project/>", "src/P.cs": "class P {}\n"}, True),
    ({"requirements.txt": "django\n", "shop/a.py": "x = 1\n"}, False),
], ids=["no code at all", "code the run did not take", "code the run read"])
def test_the_report_knows_whether_the_run_was_given_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, files: dict[str, str], no_code: bool) -> None:
    from tools.run_report import build_report

    project = _project(tmp_path, files)
    code, answer = _scan(project, monkeypatch, docs=[DOC])
    assert code == 0, answer
    assert bool(build_report(project, answer["run_id"])[0].get("no_code")) is no_code


def test_a_build_at_the_root_after_the_file_offers_the_new_skillsrc(tmp_path: Path) -> None:
    project = _project(tmp_path, {})
    assert ensure_skillsrc(project, {}, True)["status"] == "created"
    _project(tmp_path, {"requirements.txt": "fastapi\n", "app/main.py": "x = 1\n"})
    row = _rows(project)["module:foreign"]
    assert "--module" not in row["fix"] and "tools.init_skillsrc --project" in row["fix"] and "без имени модуля" not in row["message"], row
