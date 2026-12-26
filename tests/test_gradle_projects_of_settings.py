"""A Gradle subproject whose build is written in the parent (``subprojects { … }``) has no build file of its own: ``settings.gradle`` names its folder, and it is a module."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers_project import write
from tools import ready
from tools.discover_project import _gradle_projects, discover_project

BUILD = "subprojects {\n  dependencies { testImplementation 'org.junit.jupiter:junit-jupiter:5.10.0' }\n}\n"
CODE = {f"{name}/src/main/java/A.java": "class A {}\n" for name in ("core", "web", "libs/api")}


def _project(tmp_path: Path, files: dict[str, str]) -> Path:
    for rel, text in {"docs/r.md": "FR-1. Returns a list.\n", **files}.items():
        write(tmp_path, rel, text)
    return tmp_path


@pytest.mark.parametrize("text, folders", [
    ("include 'core', 'web', 'libs:api'\n", ["core", "web", "libs/api"]),
    ("include(\n  \":core\",\n  \":web\",\n)\ninclude(\":libs:api\")\n", ["core", "web", "libs/api"]),
    ("rootProject.name = 'x'\n// include 'old'\n/* include 'older' */\nincludeBuild 'tools'\ninclude 'core'\n", ["core"]),
    ("include '../out', '/abs'\n", []),
], ids=["a list", "kotlin", "comments and another build", "out of the project"])
def test_the_folders_of_the_settings(text: str, folders: list[str]) -> None:
    assert _gradle_projects(text) == folders


def test_the_subprojects_are_modules_built_by_the_parent(tmp_path: Path) -> None:
    project = _project(tmp_path, {"settings.gradle": "include 'core', 'web', 'libs:api', 'gone', 'empty'\n", "build.gradle": BUILD, "empty/readme.txt": "x\n", **CODE})
    modules = {module["root"]: module for module in discover_project(project)["modules"]}
    assert list(modules) == ["core", "libs/api", "web"], modules
    assert modules["core"]["detected_from"] == ["build.gradle"] and modules["core"]["stack"]["build_tool"] == "gradle" and modules["core"]["test"]["framework"] == "junit5", modules["core"]
    rows = {row["id"]: row for row in ready.check(project, ["docs/r.md"], "cases-only-v1", "core")["checks"]}
    assert rows["module"]["level"] == "OK" and "module:foreign" not in rows, rows


def test_a_subproject_with_its_own_build_file_is_as_before(tmp_path: Path) -> None:
    project = _project(tmp_path, {"settings.gradle": "include 'core'\n", "build.gradle": BUILD, "core/build.gradle": "", "core/src/main/java/A.java": "class A {}\n"})
    assert [module["detected_from"] for module in discover_project(project)["modules"]] == [["core/build.gradle"]]
