"""A folder with its own build file is no module only where no code of its language lies in it: a backend beside a frontend is never left out in silence."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.helpers_project import write
from tools import ready
from tools.discover_project import discover_project
from tools.init_skillsrc import ensure_skillsrc

FRONT = {"frontend/package.json": '{"name": "front"}\n', "frontend/src/main.ts": "export const x = 1\n"}
BACK = {"backend/requirements.txt": "fastapi\n", "backend/app/main.py": "X = 1\n"}
JAVA = {"core/build.gradle": "", "core/src/main/java/A.java": "class A {}\n"}


def _project(tmp_path: Path, *files: dict[str, str]) -> Path:
    write(tmp_path, "docs/req.md", "FR-1. Returns a list.\n")
    for rel, text in {name: text for part in files for name, text in part.items()}.items():
        write(tmp_path, rel, text)
    return tmp_path


def _roots(project: Path, **asked: Any) -> list[str]:
    return [module["root"] for module in discover_project(project, **asked)["modules"]]


def _module_row(project: Path, doc: str, module: str | None = None) -> dict[str, Any]:
    return next(row for row in ready.check(project, [doc], "cases-only-v1", module)["checks"] if row["id"] == "module")


@pytest.mark.parametrize("files, roots", [
    ((BACK, FRONT), ["backend", "frontend"]),
    (({"backend/requirements.txt": "flask\n", "backend/main.py": "X = 1\n"}, FRONT), ["backend", "frontend"]),
    (({"svc/go.mod": "module a\n", "svc/cmd/main.go": "package main\n"}, FRONT), ["frontend", "svc"]),
    ((JAVA, {"web/package.json": "{}", "web/app/page.tsx": "x\n"}), ["core", "web"]),
], ids=["a folder of code", "code beside the build file", "go", "next"])
def test_a_module_with_code_stays(tmp_path: Path, files: tuple[dict[str, str], ...], roots: list[str]) -> None:
    assert _roots(_project(tmp_path, *files)) == roots


@pytest.mark.parametrize("files", [
    {"package.json": "{}", "commitlint.config.js": "x\n", ".eslintrc.js": "x\n", "scripts/a.js": "x\n"},
    {"examples/package.json": "{}", "examples/a.js": "x\n"},
    {"e2e/package.json": "{}", "e2e/login.js": "x\n"},
], ids=["the tools of the root", "examples", "e2e"])
def test_a_folder_of_tools_or_samples_is_still_no_module(tmp_path: Path, files: dict[str, str]) -> None:
    assert _roots(_project(tmp_path, JAVA, files)) == ["core"]


def test_a_folder_the_person_named_is_a_module(tmp_path: Path) -> None:
    project = _project(tmp_path, JAVA, {"examples/package.json": "{}", "examples/a.js": "x\n"})
    assert _roots(project, named=["examples"]) == ["core", "examples"]
    assert ensure_skillsrc(project, {"module:examples:paths.source": "."}, True, selected_module="examples", autotests=False)["status"] == "created"


def test_a_document_in_the_folder_keeps_it_only_with_code(tmp_path: Path) -> None:
    project = _project(tmp_path, JAVA, {"testing/package.json": "{}", "testing/a.js": "x\n", "site/package.json": "{}"})
    assert _roots(project, docs=["testing/req.md"]) == ["core", "testing"]
    assert _roots(project, docs=["site/req.md"]) == ["core"]


def test_a_document_of_the_backend_takes_the_backend(tmp_path: Path) -> None:
    project = _project(tmp_path, BACK, FRONT, {"backend/docs/r.md": "FR-1. Returns a list.\n"})
    assert "модуль backend" in _module_row(project, "backend/docs/r.md")["message"]
    row = _module_row(project, "docs/req.md")
    assert row["level"] == "STOP" and "backend, frontend" in row["message"], row
    assert _module_row(project, "docs/req.md", "backend")["level"] == "OK"


def test_a_document_of_a_module_the_file_lacks_is_not_run_on_the_written_one(tmp_path: Path) -> None:
    project = _project(tmp_path, FRONT)
    assert ensure_skillsrc(project, {}, True, autotests=False)["module_ids"] == ["frontend"]
    _project(tmp_path, BACK, {"backend/docs/r.md": "FR-1. Returns a list.\n"})
    assert "модуль backend" in _module_row(project, "backend/docs/r.md")["message"]
    assert "модуль frontend" in _module_row(project, "docs/req.md")["message"]
