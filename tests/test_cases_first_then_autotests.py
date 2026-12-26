"""Cases first, then autotests: what ``.skillsrc`` of a run of cases only lacks is asked, or added, at the first request for autotests; nothing written is changed, and a later run of cases only still
carries the cases of the first."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tests.helpers_project import write
from tests.test_scan_plan_table import _scan
from tools import carry, ready
from tools.init_skillsrc import ensure_skillsrc
from tools.pilot_state import derive_state

DOC = "docs/r.md"
JAVA = {"pom.xml": ("<project><groupId>g</groupId><artifactId>a</artifactId><version>1</version><dependencies><dependency><groupId>org.junit.jupiter</groupId>"
                    "<artifactId>junit-jupiter</artifactId></dependency></dependencies></project>"),
        "mvnw": "x", "mvnw.cmd": "x", "src/main/java/A.java": "class A {}\n", "src/test/java/ATest.java": "class ATest {}\n"}
PYTHON = {"requirements.txt": "fastapi\n", "app/main.py": "X = 1\n", "tests/test_a.py": "def test_a():\n    pass\n"}
ANSWER = {"module:root:test.framework": "pytest"}


def _project(tmp_path: Path, files: dict[str, str]) -> Path:
    """The project after its first run of cases only: ``.skillsrc`` is written, with no word of the tests."""
    for rel, text in {DOC: "# Требования\n\nFR-1. Возвращает список.\n", **files}.items():
        write(tmp_path, rel, text)
    if "mvnw" in files:
        (tmp_path / "mvnw").chmod(0o755)
    assert ensure_skillsrc(tmp_path, {}, True, autotests=False)["status"] == "created"
    path = tmp_path / ".skillsrc"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["modules"][0].pop("test", None)
    document["modules"][0]["shared_data"] = True
    path.write_bytes((json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return tmp_path


def _module(project: Path) -> dict[str, Any]:
    return json.loads((project / ".skillsrc").read_text(encoding="utf-8"))["modules"][0]


def _rows(project: Path, profile: str) -> dict[str, dict[str, Any]]:
    return {row["id"]: row for row in ready.check(project, [DOC], profile)["checks"]}


def test_a_runner_seen_in_the_build_is_added_and_said(tmp_path: Path) -> None:
    project = _project(tmp_path, JAVA)
    before, rows = _module(project), _rows(project, "local-pilot-v1")
    assert rows["skillsrc"]["level"] == "OK" and "настройки автотестов модуля root первый scan допишет" in rows["skillsrc"]["message"], rows["skillsrc"]
    assert rows["execution:build"]["level"] == "OK" and _module(project) == before, rows["execution:build"]
    assert ensure_skillsrc(project, {}, True)["status"] == "updated"
    after = _module(project)
    assert after.pop("test")["framework"] == "junit5" and after == before


def test_a_runner_the_build_does_not_show_is_asked_and_the_answer_needs_no_replacement(tmp_path: Path) -> None:
    project = _project(tmp_path, PYTHON)
    before, row = _module(project), _rows(project, "local-pilot-v1")["skillsrc"]
    assert row["level"] == "STOP" and "pytest" in row["message"] and "module:root:test.framework" in row["fix"], row
    assert ensure_skillsrc(project, ANSWER, True)["status"] == "updated"
    after = _module(project)
    assert after.pop("test")["framework"] == "pytest" and after == before
    assert _rows(project, "local-pilot-v1")["skillsrc"]["level"] == "OK"


def test_cases_only_asks_nothing_and_adds_nothing(tmp_path: Path) -> None:
    project = _project(tmp_path, PYTHON)
    held = (project / ".skillsrc").read_bytes()
    assert _rows(project, "cases-only-v1")["skillsrc"]["level"] == "OK"
    assert ensure_skillsrc(project, {}, True, autotests=False)["status"] != "updated" and (project / ".skillsrc").read_bytes() == held


def test_the_first_scan_with_autotests_adds_and_says_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, JAVA)
    code, answer = _scan(project, monkeypatch, docs=[DOC], profile="local-pilot-v1")
    assert code == 0 and "test" in _module(project), answer
    assert any("дописаны настройки автотестов модуля root" in line for line in answer["warnings"]), answer


def _code_differences(project: Path, first: dict[str, Any], second: dict[str, Any]) -> list[str]:
    source_root, root = Path(first["run_root"]), Path(second["run_root"])
    source_state, state = derive_state(source_root), derive_state(root)
    return carry.code_differences(project, root, state, state["attempts"][-1],
                                  {"run_id": source_root.name, "root": source_root, "state": source_state, "attempt": source_state["attempts"][-1]})


@pytest.mark.parametrize("more, kept", [({}, []), ({"shared_data": False}, [".skillsrc"])], ids=["the tests alone", "another key beside them"])
def test_the_added_tests_do_not_stop_the_carry_of_cases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, more: dict[str, Any], kept: list[str]) -> None:
    project = _project(tmp_path, PYTHON)
    code, first = _scan(project, monkeypatch, docs=[DOC])
    assert code == 0, first
    assert ensure_skillsrc(project, ANSWER, True)["status"] == "updated"
    document = json.loads((project / ".skillsrc").read_text(encoding="utf-8"))
    document["modules"][0].update(more)
    (project / ".skillsrc").write_bytes((json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    code, second = _scan(project, monkeypatch, docs=[DOC])
    assert code == 0 and _code_differences(project, first, second) == kept, second


GRADLE = {"build.gradle": "plugins { id 'java' }\ndependencies { testImplementation 'org.junit.jupiter:junit-jupiter:5.10.0' }\n", "gradlew": "x", "gradlew.bat": "x"}
TESTS_MODULE = {"api-tests/pom.xml": JAVA["pom.xml"], "api-tests/mvnw": "x", "api-tests/mvnw.cmd": "x", "api-tests/src/test/java/ApiTest.java": "import org.junit.jupiter.api.Test;\nclass ApiTest { @Test void a() {} }\n",
                "shop/src/main/java/Shop.java": "class Shop {}\n"}


def _between(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, files: dict[str, str], answers: dict[str, str]) -> tuple[set[str], list[str]]:
    """``(what the first request for autotests added to the module, what keeps the cases of the first run out of the next run of cases only)``."""
    project = _project(tmp_path, files)
    code, first = _scan(project, monkeypatch, docs=[DOC])
    assert code == 0, first
    before = _module(project)
    assert ensure_skillsrc(project, answers, True)["status"] == "updated"
    after = _module(project)
    added = {name for name in after if name not in before} | {f"{name}.{key}" for name in ("stack", "paths") for key in after.get(name) or {} if key not in (before.get(name) or {})}
    code, second = _scan(project, monkeypatch, docs=[DOC])
    assert code == 0, second
    return added, _code_differences(project, first, second)


def test_the_build_tool_added_for_the_tests_does_not_stop_the_carry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    added, kept = _between(tmp_path, monkeypatch, {**JAVA, **GRADLE}, {"module:root:stack.build_tool": "maven"})
    assert added >= {"test", "stack.build_tool"} and kept == [], (added, kept)


def test_the_address_of_the_stand_added_for_the_tests_does_not_stop_the_carry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    added, kept = _between(tmp_path, monkeypatch, TESTS_MODULE, {"module:api-tests:service_url_env": "SHOP_URL", "module:api-tests:paths.context": "no-application-code"})
    assert added >= {"test", "service_url_env"} and kept == [], (added, kept)


def test_a_folder_of_code_added_for_the_tests_stops_the_carry_by_its_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    added, kept = _between(tmp_path, monkeypatch, TESTS_MODULE, {"module:api-tests:service_url_env": "SHOP_URL", "module:api-tests:paths.context": "shop/src/main/java"})
    assert "paths.context" in added and kept == ["shop/src/main/java/Shop.java"], (added, kept)
