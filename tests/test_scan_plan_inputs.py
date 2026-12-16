"""The plan of scan, round 2 — the inputs: ``ready`` says every input that stops a run, once each; a file that cannot be read and a ``.pilot-runs`` that is no folder are stops with a path, not a traceback.

``scan`` says one stop after another; ``ready`` says them all at once: one row for each input (a document, a reason), and a repeat is the same code about the same input."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tests.helpers_project import ADD, BASE, openspec_project, write
from tests.test_scan_plan_table import DOC, FIXTURE_MULTI, _project, _scan, _skillsrc, _stops, agree
from tools import ready


def _rows(report: dict, code: str = "TASK_DOC_OUTSIDE_CONTEXT") -> list[dict]:
    return [row for row in _stops(report) if code in row["message"]]


def _put(project: Path, *names: str) -> None:
    for name in names:
        write(project, name, "Требование: поле «Имя» обязательно.\n")


def test_two_documents_of_one_kind_are_two_rows_of_ready(tmp_path: Path, monkeypatch) -> None:
    project = _project(tmp_path)
    _put(project, "build/a.md", "build/b.md")
    rows = _rows(ready.check(project, ["build/a.md", "build/b.md"], "cases-only-v1"))
    assert sum("build/a.md" in row["message"] for row in rows) == 1 and sum("build/b.md" in row["message"] for row in rows) == 1, rows
    exit_code, refusal = _scan(project, monkeypatch, docs=["build/a.md", "build/b.md"])
    assert exit_code == 2 and refusal["reason"] == "TASK_DOC_OUTSIDE_CONTEXT" and "build/a.md" in refusal["detail"]  # scan says the first, as it did


def test_documents_the_inventory_leaves_out_by_two_rules_are_two_rows_of_ready(tmp_path: Path) -> None:
    project = _project(tmp_path)
    _put(project, "build/a.md", "node_modules/c.md")
    rows = _rows(ready.check(project, ["build/a.md", "node_modules/c.md"], "cases-only-v1"))
    assert sum("build/a.md" in row["message"] for row in rows) == 1 and sum("node_modules/c.md" in row["message"] for row in rows) == 1, rows


def test_a_document_that_does_not_read_and_a_document_that_is_left_out_are_two_rows_of_ready(tmp_path: Path) -> None:
    project = _project(tmp_path)
    (project / "docs" / "w.md").write_bytes("Случай\n".encode("cp1251"))
    _put(project, "build/r.md")
    report = ready.check(project, ["docs/w.md", "build/r.md"], "cases-only-v1")
    messages = " | ".join(row["message"] for row in _stops(report))
    assert "DOCS_ENCODING" in messages and "build/r.md" in messages, _stops(report)


def test_every_document_is_a_row_of_ready_while_no_module_is_chosen(tmp_path: Path) -> None:
    project = tmp_path / "multi"
    shutil.copytree(FIXTURE_MULTI, project)
    _put(project, "docs/api_key-a.md", "docs/api_key-b.md")
    write(project, "docs/jwt.md", "Пример: eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJlLXNpZ25hdHVyZQ\n")
    names = ["docs/api_key-a.md", "docs/api_key-b.md", "docs/jwt.md"]  # two of one kind, one of another
    report = ready.check(project, names, "cases-only-v1")
    rows = _rows(report)
    assert [sum(name in row["message"] for row in rows) for name in names] == [1, 1, 1], _stops(report)
    assert any("MODULE_REQUIRED" in row["message"] for row in _stops(report))


def test_documents_outside_the_module_that_the_rules_leave_out_are_every_one_a_row(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path / "multi"
    shutil.copytree(FIXTURE_MULTI, project)
    _put(project, "docs/api_key-a.md", "docs/api_key-b.md")  # the module api has its own folder: both lie outside it
    names = ["docs/api_key-a.md", "docs/api_key-b.md"]
    rows = _rows(ready.check(project, names, "cases-only-v1", "api"))
    assert [sum(name in row["message"] for row in rows) for name in names] == [1, 1], rows
    exit_code, refusal = _scan(project, monkeypatch, docs=names, module="api")
    assert exit_code == 2 and refusal["reason"] == "TASK_DOC_OUTSIDE_CONTEXT" and names[0] in refusal["detail"]


def test_a_document_that_does_not_read_hides_no_other_while_no_module_is_chosen(tmp_path: Path) -> None:
    project = tmp_path / "multi"
    shutil.copytree(FIXTURE_MULTI, project)
    (project / "docs" / "w.md").write_bytes("Случай\n".encode("cp1251"))
    _put(project, "docs/api_key-a.md")
    report = ready.check(project, ["docs/w.md", "docs/api_key-a.md"], "cases-only-v1")
    assert "DOCS_ENCODING" in " ".join(row["message"] for row in _stops(report)) and len(_rows(report)) == 1 and "docs/api_key-a.md" in _rows(report)[0]["message"], _stops(report)


def test_a_document_that_is_no_stop_is_no_row(tmp_path: Path) -> None:
    project = _project(tmp_path)
    _put(project, "build/a.md")
    rows = _rows(ready.check(project, [DOC, "build/a.md"], "cases-only-v1"))
    assert len(rows) == 1 and "build/a.md" in rows[0]["message"], rows


def test_a_section_of_a_prose_specification_is_no_unmarked_area(tmp_path: Path) -> None:
    project = openspec_project(tmp_path)
    write(project, BASE, "# Обзор\n\nПросто текст про владельцев.\n")
    named = ready.check(project, [ADD, BASE + "#Обзор"], "cases-only-v1")
    whole = ready.check(project, [ADD, BASE], "cases-only-v1")
    assert not [row for row in named["checks"] if row["id"] == "openspec:unmarked"], named["checks"]  # scan filters the rows of a section: no regression of the area is asked of a part
    assert [row for row in whole["checks"] if row["id"] == "openspec:unmarked"], whole["checks"]


def test_a_document_nobody_may_read_is_a_stop_with_its_path(tmp_path: Path, monkeypatch) -> None:
    project = _project(tmp_path)
    real = Path.read_bytes

    def deny(self: Path, *args, **kwargs):
        if self.name == "req.md":
            raise PermissionError(13, "Permission denied", str(self))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_bytes", deny)
    report = ready.check(project, [DOC], "cases-only-v1")
    assert report["status"] == "BLOCKED" and any("docs/req.md" in row["message"] for row in _stops(report)), report["checks"]
    exit_code, refusal = _scan(project, monkeypatch, docs=[DOC])
    assert exit_code == 2 and refusal["reason"] != "PermissionError" and "docs/req.md" in refusal["detail"] and refusal.get("fix") and not (project / ".pilot-runs").exists(), refusal


def test_a_csv_nobody_may_read_is_a_stop_with_its_path(tmp_path: Path, monkeypatch) -> None:
    project = _project(tmp_path)
    real = Path.read_bytes

    def deny(self: Path, *args, **kwargs):
        if self.suffix == ".csv":
            raise PermissionError(13, "Permission denied", str(self))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_bytes", deny)
    exit_code, refusal = _scan(project, monkeypatch, docs=[DOC], cases="cases/zephyr.csv")
    assert exit_code == 2 and refusal["reason"] != "PermissionError" and "cases/zephyr.csv" in refusal["detail"] and refusal.get("fix"), refusal
    report = ready.check(project, [DOC], "cases-only-v1", None, None, "cases/zephyr.csv")
    assert any("cases/zephyr.csv" in row["message"] for row in _stops(report)), report["checks"]


def test_a_run_folder_that_is_a_file(tmp_path: Path, monkeypatch) -> None:
    project = _project(tmp_path)
    (project / ".pilot-runs").write_text("not a folder", encoding="utf-8")
    agree(project, monkeypatch, "RUN_ROOT_UNSAFE", runs_left=True)
    exit_code, refusal = _scan(project, monkeypatch, docs=[DOC])
    assert "файл" in refusal["detail"] and "ссылк" not in refusal["detail"], refusal  # its own words: it is no link


def test_a_context_root_the_module_does_not_have(tmp_path: Path, monkeypatch) -> None:
    project = _project(tmp_path)
    manifest = json.loads((project / ".skillsrc").read_text(encoding="utf-8"))
    manifest["modules"][0].setdefault("paths", {})["context"] = ["no-such-folder"]
    _skillsrc(project, modules=manifest["modules"])
    agree(project, monkeypatch, "CONTEXT_ROOT_INVALID")
