"""Two build files of two languages in one folder: the code tells which is the module's; where both have code the person is asked once, and the build of the answered language is looked at."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tests.helpers_project import write
from tools.discover_project import discover_project
from tools.init_skillsrc import ensure_skillsrc

POM = ("<project><groupId>g</groupId><artifactId>a</artifactId><version>1</version><dependencies><dependency><groupId>org.junit.jupiter</groupId>"
       "<artifactId>junit-jupiter</artifactId></dependency></dependencies></project>")
FILES = {"pom.xml": POM, "mvnw": "x", "mvnw.cmd": "x", "package.json": '{"name": "a"}', "src/main/java/A.java": "class A {}\n", "src/test/java/ATest.java": "class ATest {}\n"}
WEB = {"src/main/webapp/a.ts": "x\n"}


def _project(tmp_path: Path, *files: dict[str, str]) -> Path:
    for rel, text in {name: text for part in files for name, text in part.items()}.items():
        write(tmp_path, rel, text)
    (tmp_path / "mvnw").chmod(0o755)
    return tmp_path


def _module(project: Path) -> dict[str, Any]:
    return json.loads((project / ".skillsrc").read_text(encoding="utf-8"))["modules"][0]


def test_the_tools_of_another_language_ask_nothing(tmp_path: Path) -> None:
    project = _project(tmp_path, FILES, {"webpack.config.js": "x\n"})
    assert ensure_skillsrc(project, {}, True)["status"] == "created"
    module = _module(project)
    assert (module["stack"]["language"], module["stack"]["build_tool"], module["test"]["framework"]) == ("java", "maven", "junit5"), module


def test_code_of_both_is_asked_and_the_answer_brings_the_build(tmp_path: Path) -> None:
    project = _project(tmp_path, FILES, WEB)
    asked = ensure_skillsrc(project, {}, False)
    assert [question["id"] for question in asked["questions"]] == ["module:root:stack.language"], asked
    assert ensure_skillsrc(project, {"module:root:stack.language": "java"}, True)["status"] == "created"
    module = _module(project)
    assert module["test"]["framework"] == "junit5" and module["stack"]["build_tool"] == "maven", module
    assert ensure_skillsrc(project, {}, False)["status"] == "unchanged"


def test_an_answer_that_is_no_language_of_the_folder_is_refused(tmp_path: Path) -> None:
    report = ensure_skillsrc(_project(tmp_path, FILES, WEB), {"module:root:stack.language": "go"}, True)
    assert report["status"] == "error" and report["errors"] == ["answer_unknown"], report


def test_the_module_is_found_by_both_files(tmp_path: Path) -> None:
    [module] = discover_project(_project(tmp_path, FILES))["modules"]
    assert module["detected_from"] == ["package.json", "pom.xml"], module
