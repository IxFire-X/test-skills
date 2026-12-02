"""Campaign fixes 1.5, the stand: a module without application code is «tests only», a module with code gets a hint beside its default level,
the drift of ``.skillsrc`` at a stand is a line of ``status``, and the one rule of the cleanup is in the inserts of both roles."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_two_repos import _declare, _stand
from tools import execution_gate, pilot_state, stand
from tools.init_skillsrc import ensure_skillsrc
from tools.skillsrc_manifest import level_derived_note

ATTEMPT = {"module": "autotests", "policy_profile": "local-pilot-v1"}
POM = ("<project><modelVersion>4.0.0</modelVersion><groupId>g</groupId><artifactId>svc</artifactId><version>1</version>"
       "<dependencies><dependency><groupId>org.junit.jupiter</groupId><artifactId>junit-jupiter</artifactId></dependency></dependencies></project>")


@pytest.mark.parametrize(("paths", "tests_only"), [
    ({"tests": ["src/test/java"]}, True),  # no application code in the module (no-application-code)
    ({"tests": ["src/test/java"], "context": ["app"]}, True),  # the application beside it
    ({"source": ["src/main/java"], "tests": ["src/test/java"]}, False),  # the application and its tests in one module
])
def test_a_module_without_application_code_on_its_classpath_is_tests_only(monkeypatch: pytest.MonkeyPatch, paths: dict, tests_only: bool) -> None:
    module = {"root": "autotests", "paths": paths, "service_url_env": "PETCLINIC_URL", "test": {"level": "stand"}}
    monkeypatch.setattr(stand, "_frozen_module", lambda *_args: module)
    assert stand.module_stand(Path("."), Path("."), ATTEMPT)["tests_only"] is tests_only


def _service(tmp_path: Path) -> Path:
    """One module with its code and tests and a Maven wrapper (so the module gets a test block without ``mvn`` on the host)."""
    (tmp_path / "src" / "main" / "java").mkdir(parents=True)
    (tmp_path / "src" / "main" / "java" / "A.java").write_text("package a;\npublic class A {}\n", encoding="utf-8")
    (tmp_path / "pom.xml").write_text(POM, encoding="utf-8")
    for wrapper in ("mvnw", "mvnw.cmd"):
        (tmp_path / wrapper).write_text("", encoding="utf-8")
    return tmp_path


def test_init_of_a_module_with_code_says_how_to_name_a_stand(tmp_path: Path) -> None:
    report = ensure_skillsrc(_service(tmp_path), {}, True)
    assert report["status"] == "created" and [row for row in report["warnings"] if row.startswith("TEST_LEVEL_IN_PROCESS: ")], report


def test_init_in_the_cases_only_delivery_says_nothing_of_a_stand(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(execution_gate, "execution_available", lambda: False)
    report = ensure_skillsrc(_service(tmp_path), {}, True)
    assert not [row for row in report.get("warnings", []) if row.startswith("TEST_LEVEL_IN_PROCESS")]


def test_the_derived_in_process_level_names_the_stand_beside_the_key_to_write() -> None:
    _what, fix = level_derived_note({"id": "svc", "test": {}})
    assert "test.level: in-process" in fix and "test.level: stand и service_url_env: <ИМЯ>" in fix


@pytest.mark.parametrize(("matches", "service", "warned"), [(False, "PETCLINIC_URL", True), (True, "PETCLINIC_URL", False), (False, None, False)])
def test_status_says_when_the_skillsrc_of_a_module_at_a_stand_drifted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                       matches: bool, service: str | None, warned: bool) -> None:
    root = _stand(tmp_path)
    _declare(root, ["app"], service)  # a module with a context is at a stand by the old rule, with the variable named or not
    if service is None:
        (root / ".skillsrc").write_text((root / ".skillsrc").read_text(encoding="utf-8").replace('"paths": {"tests"', '"test": {"level": "in-process"}, "paths": {"tests"').replace(', "context": ["app"]', ""), encoding="utf-8")
    monkeypatch.setattr(pilot_state, "frozen_skillsrc_matches", lambda *_args: matches)
    note = stand.drift_warning(root, root / ".pilot-runs" / "run", ATTEMPT)
    assert (note is not None and note.startswith("STAND_SKILLSRC_DRIFT: ")) is warned


def test_init_of_several_modules_with_code_says_it_once_and_names_them(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_hunt2_second_pass import _fake_mvn, _microservices

    _fake_mvn(tmp_path, monkeypatch)
    project, ids = _microservices(tmp_path)
    receipt = ensure_skillsrc(project, {}, write=True, selected_module=ids["customers"])
    [row] = [row for row in receipt["warnings"] if row.startswith("TEST_LEVEL_IN_PROCESS")]
    assert row.startswith("TEST_LEVEL_IN_PROCESS: у модулей ") and ids["admin"] in row and ids["customers"] in row


# the texts approved by the user on 02.12 (texts-approval-20261202, п. 4–7), word for word
IN_PROCESS = ("TEST_LEVEL_IN_PROCESS: у {who} уровень автотестов in-process (тесты сами поднимают приложение); "
              "если они ходят в поднятый стенд — впишите в .skillsrc у модуля test.level: stand и service_url_env: <ИМЯ> — переменную окружения с адресом стенда")


def test_the_hint_of_init_for_one_module_is_the_approved_one(tmp_path: Path) -> None:
    report = ensure_skillsrc(_service(tmp_path), {}, True)
    [row] = [row for row in report["warnings"] if row.startswith("TEST_LEVEL_IN_PROCESS")]
    assert row == IN_PROCESS.format(who=f"модуля {report['module_ids'][0]}")  # approved 02.12


def test_the_hint_of_init_for_several_modules_is_the_approved_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_hunt2_second_pass import _fake_mvn, _microservices

    _fake_mvn(tmp_path, monkeypatch)
    project, ids = _microservices(tmp_path)
    report = ensure_skillsrc(project, {}, write=True, selected_module=ids["customers"])
    [row] = [row for row in report["warnings"] if row.startswith("TEST_LEVEL_IN_PROCESS")]
    named = [module for module in report["module_ids"] if module in (ids["admin"], ids["customers"])]
    assert row == IN_PROCESS.format(who=f"модулей {', '.join(named)}")  # approved 02.12


def test_the_derived_in_process_hint_of_ready_is_the_approved_one() -> None:
    _what, fix = level_derived_note({"id": "svc", "test": {}})
    assert fix == ("укажите в .skillsrc у модуля svc test.level: in-process; если тесты ходят в поднятый стенд — "
                   "test.level: stand и service_url_env: <ИМЯ> (переменная окружения с адресом стенда)")  # approved 02.12


def test_the_drift_line_of_status_is_the_approved_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _stand(tmp_path)
    _declare(root, ["app"], "PETCLINIC_URL")
    monkeypatch.setattr(pilot_state, "frozen_skillsrc_matches", lambda *_args: False)
    assert stand.drift_warning(root, root / ".pilot-runs" / "run", ATTEMPT) == (
        "STAND_SKILLSRC_DRIFT: .skillsrc изменён после scan — правила стенда в этом прогоне не действуют (адрес не сверяется с service_url_env, "
        "вкладыш стенда не читается); fix: верните .skillsrc как был или начните новый прогон тем же scan с --new-run")  # approved 02.12


def test_a_module_with_a_source_folder_and_a_stand_answered_gets_no_default_level_hint(tmp_path: Path) -> None:
    import shutil

    from tests.test_stand_setup import _init, _project, _tests_module

    root = _project(tmp_path)
    tests = root / "api-tests"
    shutil.rmtree(tests / "src")  # ``src`` with no code is the source folder; the tests lie in ``tests`` — the module is asked for its stand
    (tests / "src").mkdir()
    (tests / "src" / "readme.txt").write_text("x", encoding="utf-8")
    (tests / "tests" / "java").mkdir(parents=True)
    (tests / "tests" / "java" / "OwnerApiTest.java").write_text("class OwnerApiTest {}\n", encoding="utf-8")
    report = _init(root, service_url_env="PETCLINIC_URL", **{"paths.context": "no-application-code"})
    assert (_tests_module(root)["test"]["level"], _tests_module(root)["paths"]["source"]) == ("stand", ["src"])
    assert not [row for row in report["warnings"] if row.startswith("TEST_LEVEL_IN_PROCESS") and "api-tests" in row]
