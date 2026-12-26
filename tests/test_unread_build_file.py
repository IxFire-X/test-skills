"""A build file that does not read stops only the module it belongs to, with the file, the cause and the line; that of a module outside the task warns; what a build itself reads is read."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.helpers_project import write
from tools import ready
from tools.discover_project import discover_project
from tools.init_skillsrc import ensure_skillsrc

BACK = {"backend/pyproject.toml": "[project]\nname = 'a'\n", "backend/src/a.py": "X = 1\n", "backend/docs/r.md": "FR-1. Returns a list.\n"}
CONFLICT = '{\n<<<<<<< HEAD\n  "name": "a"\n'


def _project(tmp_path: Path, files: dict[str, str]) -> Path:
    for rel, text in {"docs/r.md": "FR-1. Returns a list.\n", **files}.items():
        write(tmp_path, rel, text)
    return tmp_path


def _rows(project: Path, module: str | None = None, doc: str = "docs/r.md") -> dict[str, dict[str, Any]]:
    return {row["id"]: row for row in ready.check(project, [doc], "cases-only-v1", module)["checks"]}


@pytest.mark.parametrize("name, text", [("package.json", '{"name": "a"}'), ("pyproject.toml", "[project]\nname = 'a'\n")])
def test_a_byte_order_mark_is_no_fault(tmp_path: Path, name: str, text: str) -> None:
    (_project(tmp_path, {"src/a.py": "X = 1\n", "src/a.ts": "x\n"}) / name).write_bytes(b"\xef\xbb\xbf" + text.encode())
    assert discover_project(tmp_path)["errors"] == []


@pytest.mark.parametrize("ref", ["./core", "core/", "./core/"])
def test_a_module_of_a_pom_is_read_as_maven_reads_it(tmp_path: Path, ref: str) -> None:
    pom = "<project><artifactId>a</artifactId>{}</project>"
    project = _project(tmp_path, {"pom.xml": pom.format(f"<modules><module>{ref}</module></modules>"), "core/pom.xml": pom.format(""), "core/src/main/java/A.java": "class A {}\n"})
    assert [module["root"] for module in discover_project(project)["modules"]] == ["core"]


def test_the_stop_names_the_file_the_cause_and_the_line_once(tmp_path: Path) -> None:
    rows = _rows(_project(tmp_path, {**BACK, "frontend/package.json": CONFLICT}))
    said = rows["skillsrc"]
    assert said["level"] == "STOP" and "frontend/package.json" in said["message"] and "конфликта слияния, строка 2" in said["message"], said
    assert "--module" in said["fix"] and "module" not in rows, rows


@pytest.mark.parametrize("module, doc", [("backend", "docs/r.md"), (None, "backend/docs/r.md")], ids=["named", "by the document"])
def test_a_neighbour_that_does_not_read_warns(tmp_path: Path, module: str | None, doc: str) -> None:
    project = _project(tmp_path, {**BACK, "frontend/package.json": CONFLICT})
    rows = _rows(project, module, doc)
    assert rows["skillsrc"]["level"] == rows["module"]["level"] == "OK" and "backend" in rows["module"]["message"], rows
    assert rows["build:samples"]["level"] == "WARN" and "frontend/package.json" in rows["build:samples"]["message"], rows
    assert ensure_skillsrc(project, {}, True, selected_module="backend", autotests=False)["status"] == "created"


def test_the_module_of_the_task_that_does_not_read_stops(tmp_path: Path) -> None:
    rows = _rows(_project(tmp_path, {**BACK, "backend/pyproject.toml": "[project\n"}), "backend")
    assert rows["skillsrc"]["level"] == "STOP" and "backend/pyproject.toml" in rows["skillsrc"]["message"] and "строке 1" in rows["skillsrc"]["message"], rows


def test_a_broken_parent_of_the_module_stops(tmp_path: Path) -> None:
    project = _project(tmp_path, {"pom.xml": "<project><unclosed", "core/pom.xml": "<project/>", "core/src/main/java/A.java": "class A {}\n"})
    assert discover_project(project, named=["core"])["errors"] == ["invalid manifest: pom.xml"]


def test_a_written_skillsrc_goes_on_when_a_neighbour_breaks(tmp_path: Path) -> None:
    project = _project(tmp_path, BACK)
    assert ensure_skillsrc(project, {}, True, autotests=False)["status"] == "created"
    write(project, "frontend/package.json", CONFLICT)
    assert _rows(project)["skillsrc"]["level"] == "OK"
    write(project, "backend/pyproject.toml", "[project\n")
    row = _rows(project)["skillsrc"]
    assert row["level"] == "WARN" and "backend/pyproject.toml" in row["message"], row
