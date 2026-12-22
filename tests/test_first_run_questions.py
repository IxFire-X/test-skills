"""v0.11, the first run: a run of cases only asks nothing that only autotests need — the build tool, the test runner, the address of the stand — and not the
folder of the code the request named; what is not asked is not written into ``.skillsrc``.  The autotests keep asking."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tests.helpers_project import junction, write
from tests.test_scan_plan_table import _scan, _stops
from tools import init_skillsrc, ready

DOC = "docs/req.md"
TEXT = "# Требования\n\nFR-1. Система возвращает список.\n"
POM = "<project><modelVersion>4.0.0</modelVersion><groupId>a</groupId><artifactId>b</artifactId><version>1</version></project>\n"


def _java(tmp_path: Path, **files: str) -> Path:
    project = tmp_path / "project"
    write(project, DOC, TEXT)
    write(project, "pom.xml", POM)
    for name, text in files.items():
        write(project, name, text)
    return project


def both_builds(tmp_path: Path) -> Path:
    return _java(tmp_path, **{"build.gradle": "plugins { id 'java' }\n", "src/main/java/a/Main.java": "package a; class Main {}\n"})


def no_framework(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    write(project, DOC, TEXT)
    write(project, "pyproject.toml", "[project]\nname = 'x'\n")
    write(project, "src/app.py", "X = 1\n")
    write(project, "tests/test_app.py", "def test_x():\n    pass\n")
    return project


def only_tests(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    write(project, DOC, TEXT)
    write(project, "pyproject.toml", "[project]\nname = 'x'\n")
    write(project, "lib/app.py", "X = 1\n")
    write(project, "tests/test_app.py", "def test_x():\n    pass\n")
    return project


def no_source(tmp_path: Path) -> Path:
    return _java(tmp_path, **{"server/Main.java": "class Main {}\n", "client/Main.java": "class Main {}\n"})  # two folders of code, neither a source root discovery knows


def _ready(project: Path, profile: str = "cases-only-v1", target: str | None = None) -> dict[str, Any]:
    return ready.check(project, [DOC], profile, None, target, None, None)


def _skillsrc_module(project: Path) -> dict[str, Any]:
    return json.loads((project / ".skillsrc").read_text(encoding="utf-8"))["modules"][0]


def _scan_ok(project: Path, monkeypatch: pytest.MonkeyPatch, **request: Any) -> dict[str, Any]:
    code, answer = _scan(project, monkeypatch, docs=[DOC], **request)
    assert code == 0, answer
    return _skillsrc_module(project)


@pytest.mark.parametrize("make", [both_builds, no_framework, only_tests], ids=["two-build-files", "no-test-framework", "tests-only"])
def test_cases_ask_nothing_only_autotests_need(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, make) -> None:
    project = make(tmp_path)
    assert _stops(_ready(project)) == []
    module = _scan_ok(project, monkeypatch)
    assert "test" not in module and "service_url_env" not in module, module
    assert (project / "build.gradle").is_file() == ("build_tool" not in module["stack"]), module  # two build tools: none is guessed; one: it stands


def test_ready_says_which_build_files_there_are(tmp_path: Path) -> None:
    said = [row["message"] for row in _ready(both_builds(tmp_path))["checks"] if row["id"] == "skillsrc:build-tool"]
    assert said == ["Сборщик: в проекте есть и Maven (pom.xml), и Gradle (build.gradle). Для кейсов это неважно — не спрашиваю. Для автотестов уточнить, какой из них рабочий."]


def test_a_named_code_folder_is_not_asked_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = no_source(tmp_path)
    assert _stops(_ready(project, target="server")) == []
    assert "source" not in _scan_ok(project, monkeypatch, target="server").get("paths", {})


def test_the_code_question_stays_without_a_folder(tmp_path: Path) -> None:
    assert [row["id"] for row in _stops(_ready(no_source(tmp_path)))] == ["skillsrc", "module"]


@pytest.mark.parametrize("make", [both_builds, only_tests], ids=["two-build-files", "tests-only"])
def test_autotests_still_ask(tmp_path: Path, make) -> None:
    assert [row["id"] for row in _stops(_ready(make(tmp_path), "local-pilot-v1"))] == ["skillsrc", "module"]


@pytest.mark.parametrize("target", ["..", "../project/server", "missing", "linked", "pom.xml", "ABSOLUTE"])
def test_a_folder_outside_or_through_a_link_does_not_answer(tmp_path: Path, target: str) -> None:
    project = no_source(tmp_path)
    write(tmp_path / "outside", "Main.java", "class Main {}\n")
    junction(project / "linked", tmp_path / "outside")
    target = str(project / "server") if target == "ABSOLUTE" else target
    assert [row["id"] for row in _stops(_ready(project, target=target))][:1] == ["skillsrc"]
    assert init_skillsrc.ensure_skillsrc(project, {}, write=False, autotests=False, code=target)["status"] == "needs_input"


def test_a_module_outside_the_task_keeps_its_question(tmp_path: Path) -> None:
    project = tmp_path / "project"
    write(project, DOC, TEXT)
    for name in ("app", "tool"):
        write(project, f"{name}/pom.xml", POM)
        write(project, f"{name}/src/main/java/a/Main.java", "package a; class Main {}\n")
    write(project, "tool/build.gradle", "plugins { id 'java' }\n")
    receipt = init_skillsrc.ensure_skillsrc(project, {}, write=True, selected_module="app", autotests=False)
    assert receipt["status"] == "created" and receipt["module_ids"] == ["app"], receipt


def test_scan_says_the_question_it_waits_for(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, answer = _scan(no_source(tmp_path), monkeypatch, docs=[DOC])
    assert code == 3 and "module:root:paths.source" in answer.get("fix", ""), answer


def test_the_row_of_two_build_files_does_not_print_an_id_that_is_a_secret(tmp_path: Path) -> None:
    token = "gh" + "p_" + "A1b2C3d4E5f6G7h8J9k0L1m2"  # built in pieces
    project = tmp_path / "project"
    write(project, DOC, TEXT)
    write(project, f"{token}/pom.xml", POM)
    write(project, f"{token}/build.gradle", "plugins { id 'java' }\n")
    write(project, f"{token}/src/main/java/a/Main.java", "package a; class Main {}\n")
    report = ready.check(project, [DOC], "cases-only-v1", None, None, None, None)
    rows = [row for row in report["checks"] if row["id"] == "skillsrc:build-tool"]
    assert len(rows) == 1 and token not in rows[0]["message"], rows


def test_a_written_build_tool_is_not_asked_about_again(tmp_path: Path) -> None:
    project = both_builds(tmp_path)
    answers = {"module:root:stack.build_tool": "maven", "module:root:test.framework": "junit5"}  # what the person said when autotests were asked for
    assert init_skillsrc.ensure_skillsrc(project, answers, write=True)["status"] == "created"
    assert [(row["id"], row["level"]) for row in _ready(project)["checks"] if row["id"].startswith("skillsrc")] == [("skillsrc", "OK")]


def test_cases_with_another_module_to_read_ask_where_the_code_is_not_the_stand(tmp_path: Path) -> None:
    project = tmp_path / "project"
    write(project, DOC, TEXT)
    write(project, "app/pom.xml", POM)
    write(project, "app/src/main/java/a/Main.java", "package a; class Main {}\n")
    write(project, "autotests/pom.xml", POM)
    write(project, "autotests/src/test/java/a/MainTest.java", "package a; class MainTest {}\n")
    receipt = init_skillsrc.ensure_skillsrc(project, {}, write=False, selected_module="autotests", autotests=False)
    assert [question["field"] for question in receipt["questions"]] == ["modules.autotests.paths.context"], receipt
