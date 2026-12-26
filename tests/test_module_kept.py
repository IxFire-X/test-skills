"""A module with code is not lost: beside a declaration of a workspace, and under the id a person gave it."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools import discover_project as discovery
from tools.init_skillsrc import ensure_skillsrc



def _files(root: Path, **files: str) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


PYTHON = {"pyproject.toml": '[project]\nname = "a"\nversion = "1"\ndependencies = ["fastapi", "pytest"]\n', "app/main.py": "x = 1\n", "tests/test_a.py": "def test_a(): pass\n",
          "package.json": '{"workspaces": ["frontend"]}', "frontend/package.json": '{"name": "f"}', "frontend/src/a.ts": "let a = 1\n"}
GO = {"go.work": "go 1.22\nuse .\nuse ./tools/gen\n", "go.mod": "module a\n", "main.go": "package main\n", "tools/gen/go.mod": "module gen\n", "tools/gen/main.go": "package main\n"}


@pytest.mark.parametrize(("files", "roots"), [(PYTHON, [".", "frontend"]), (GO, [".", "tools/gen"])], ids=["package.json", "go.work"])
def test_the_main_module_beside_a_workspace_is_found(tmp_path: Path, files: dict[str, str], roots: list[str]) -> None:
    assert [module["root"] for module in discovery.discover_project(_files(tmp_path, **files))["modules"]] == roots


def test_the_code_of_the_language_of_the_workspace_is_said_to_be_left_out_and_is_taken_by_name(tmp_path: Path) -> None:
    project = _files(tmp_path, **{"package.json": '{"workspaces": ["web"]}', "server/a.ts": "let a = 1\n", "web/package.json": '{"name": "w"}', "web/src/a.ts": "let a = 1\n"})
    found = discovery.discover_project(project)
    assert [module["root"] for module in found["modules"]] == ["web"] and any("--module" in line and "package.json" in line for line in found["warnings"]), found["warnings"]
    assert [module["root"] for module in discovery.discover_project(project, named=("root",))["modules"]] == [".", "web"]


def test_a_workspace_with_no_code_of_its_own_is_no_module(tmp_path: Path) -> None:
    project = _files(tmp_path, **{"package.json": '{"workspaces": ["web"]}', "jest.config.js": "x\n", "web/package.json": '{"name": "w"}', "web/src/a.ts": "let a = 1\n"})
    found = discovery.discover_project(project)
    assert [module["root"] for module in found["modules"]] == ["web"] and found["warnings"] == []


@pytest.mark.parametrize("module_id", ["backend", "back.end"])
def test_a_module_under_the_id_of_a_person_keeps_its_settings(tmp_path: Path, module_id: str) -> None:
    project = _files(tmp_path, **{"services/api/pyproject.toml": PYTHON["pyproject.toml"], "services/api/src/a.py": "x = 1\n", "services/api/tests/test_a.py": "def test_a(): pass\n"})
    assert ensure_skillsrc(project, {}, True)["status"] == "created"
    path = project / ".skillsrc"
    document = json.loads(path.read_text(encoding="utf-8"))
    [module] = document["modules"]
    module.update(id=module_id, service_url_env="STAND_URL")
    module["paths"]["exclude"] = ["**/gen/**"]
    module["test"]["level"] = "stand"
    path.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    assert ensure_skillsrc(project, {}, False)["status"] == "unchanged"
