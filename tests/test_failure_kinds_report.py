"""C20 step 1: what the human reads of the kinds of a failure — the first line of the report, the list of findings, the line about the flaky tests,
the lines of ``ingest`` and the stand (handoff/v010/plans/c20-plan.md § 3.3; the lines are approved by the lead, 17.12).

The first line says it in the words of a person who reads it the first time: «77 тестов сломались сами, до проверки; 16 нашли расхождение»."""
from __future__ import annotations

import pytest

from tests.test_report_first_line import CASES_ONLY, CLOSED, MODE_B, RED, WHOLE
from tools import exec_commands, exec_runner, project_inventory, quarantine, run_report, stand
from tools.run_pipeline import build_parser
from tools.run_report import _acceptance_lines

FIRST = "**Кейсы: принято 66 из 66. Автотесты: упали {failed} из {total} методов{kinds}, причин: 5. Прогон не принят.**"


def _report(kinds: dict | None, failed: int = 93, **changes) -> dict:
    groups = [{"rule": "text", "count": 1}] * 5
    report = {"acceptance": WHOLE, "review_canaries": None, "reviewer_isolation_state": "verified", "policy_profile": MODE_B, "counts": RED,
              "stops": {"reason_code": None}, "execution_stats": {"total": failed, "passed": 0, "failed": failed, "errors": 0}, "quarantine": [{}] * failed,
              "failure_groups": groups}
    return report | ({"failure_kinds": kinds} if kinds is not None else {}) | changes


def _first(report: dict) -> str:
    return _acceptance_lines(report)[2]


def test_the_report_names_the_kinds() -> None:
    assert _first(_report({"test_code": 77, "check": 16})) == FIRST.format(failed=93, total=93, kinds=" (77 тестов сломались сами, до проверки; 16 нашли расхождение)")


@pytest.mark.parametrize(("kinds", "words"), [
    ({"test_code": 1}, "1 тест сломался сам, до проверки"),
    ({"test_code": 2}, "2 теста сломались сами, до проверки"),
    ({"test_code": 21}, "21 тест сломался сам, до проверки"),
    ({"check": 1}, "1 нашёл расхождение"),
    ({"check": 5}, "5 нашли расхождение"),
    ({"project": 14}, "14 дошли до кода проекта, и он бросил исключение"),
    ({"unclear": 3}, "3 — по трассе не определить"),
    ({"check": 55, "project": 14, "unclear": 3}, "55 нашли расхождение; 14 дошли до кода проекта, и он бросил исключение; 3 — по трассе не определить"),
])
def test_the_words_of_each_kind(kinds: dict, words: str) -> None:
    assert f"({words})" in _first(_report(kinds))


def test_a_report_of_an_older_run_has_no_kinds() -> None:
    assert _first(_report(None)) == FIRST.format(failed=93, total=93, kinds="")


def test_cases_only_report_has_no_kind_words() -> None:
    line = _first({**_report({"test_code": 77, "check": 16}), "policy_profile": CASES_ONLY, "counts": CLOSED})
    assert "сломались" not in line and "расхождение" not in line


def _findings(report: dict) -> str:
    return next(line for line in _acceptance_lines(report) if line.startswith("Находки:"))


def test_the_findings_paragraph_defines_the_four_kinds() -> None:
    paragraph = _findings(_report({"test_code": 1}, 1, quarantine=[{"failure_class": "test_code"}]))
    assert all(word in paragraph for word in ("«проверка» — ", "«исключение в коде проекта» — ", "«ошибка кода теста» — ", "«неясно» — "))
    assert "assertion_failed" not in paragraph and "error — " not in paragraph


def test_the_findings_paragraph_of_an_older_run_is_as_it_was() -> None:
    assert "assertion_failed — не совпала проверка" in _findings(_report(None, 1, quarantine=[{"kind": "error"}]))


@pytest.mark.parametrize(("fields", "kind"), [
    ({"failure_class": "test_code"}, "ошибка кода теста"),
    ({"failure_class": "check"}, "проверка"),
    ({"failure_class": "project", "place": "OwnerService.java:88"}, "исключение в коде проекта: OwnerService.java:88"),
    ({"failure_class": "unclear"}, "неясно"),
    ({"kind": "assertion_failed"}, "assertion_failed"),
])
def test_the_line_of_a_finding_names_its_kind(fields: dict, kind: str) -> None:
    row = {"file": "src/test/java/ApiTest.java", "method": "ApiTest.a", "ref": "ASSERT-1", **fields}
    assert run_report._finding_line(row) == f"- src/test/java/ApiTest.java :: ApiTest.a (ASSERT-1, {kind})"


def test_a_place_that_reads_as_a_secret_is_not_shown() -> None:
    row = {"file": "f", "method": "m", "ref": "r", "failure_class": "project", "place": "password=hunter2hunter2.java:1"}
    assert "hunter2" not in run_report._finding_line(row)


# --- flaky tests ------------------------------------------------------------------------------------------------------------------------------

NEW_RUN = "scan с теми же --module, --docs, --profile и флагом --new-run"


def test_the_line_about_the_flaky_tests_says_what_to_do() -> None:
    assert quarantine.flaky_line(["ApiTest.a", "ApiTest.b"], 2) == (
        "Нестабильных тестов: 2 (упали, на повторе прошли): ApiTest.a, ApiTest.b. Нестабильный тест не считается прошедшим, поэтому результат запуска не определён. "
        f"Результат этой попытки записан и не меняется: разберитесь с этими тестами и начните новый прогон — {NEW_RUN}.")


def test_the_line_about_the_flaky_tests_shows_five_names_and_the_count() -> None:
    line = quarantine.flaky_line([f"T.m{index}" for index in range(7)], 7)
    assert "T.m0, T.m1, T.m2, T.m3, T.m4 и ещё 2." in line and "T.m5" not in line and line.startswith("Нестабильных тестов: 7 ")
    assert "и ещё 3." in quarantine.flaky_line([f"T.m{index}" for index in range(5)], 8)  # more flaky tests than the receipt named


def test_the_advice_of_the_flaky_line_is_a_command_the_scan_takes() -> None:
    args = build_parser().parse_args(["scan", "--project", ".", "--docs", "docs", "--module", ".", "--profile", "local-pilot-v1", "--new-run"])
    assert args.new_run is True and all(flag in quarantine.flaky_line(["a"], 1) for flag in ("--module", "--docs", "--profile", "--new-run"))


def test_a_flaky_run_is_not_called_lost_in_the_first_line() -> None:
    report = _report(None, 0, counts={"automation": True, "execution": "UNKNOWN", "accepted": False, "completion": "COMPLETE"},
                     execution_stats={"total": 5, "passed": 3, "failed": 0, "errors": 0, "flaky": 2}, quarantine=[], failure_groups=[])
    assert _first(report) == "**Кейсы: принято 66 из 66. Автотесты: нестабильных 2 из 5 методов (упали, на повторе прошли), результат не определён. Прогон не принят.**"


def test_ingest_tells_the_flaky_tests() -> None:
    report = {"verdict": "UNKNOWN", "flaky_methods": [{"nodeid": "FILE-1::SYMBOL-1"}, {"nodeid": "FILE-1::SYMBOL-2"}]}
    names = {"FILE-1::SYMBOL-1": "ApiTest.a", "FILE-1::SYMBOL-2": "ApiTest.b"}
    assert exec_commands._flaky_note(report, names) == {"flaky_note": quarantine.flaky_line(["ApiTest.a", "ApiTest.b"], 2)}


def test_ingest_says_nothing_of_a_run_without_flaky_tests() -> None:
    assert exec_commands._flaky_note({"verdict": "PASS"}, {}) == {}


# --- ingest: the classes and the stand -------------------------------------------------------------------------------------------------------

def _methods(**counts: int) -> list[dict]:
    return [{"nodeid": f"FILE-1::SYMBOL-{kind}-{index}", "kind": "error", "message": "SETUP-S1 owner was not created", "failure_type": "com.x.GenTest$SetupFailed",
             "failure_class": kind} for kind, count in counts.items() for index in range(count)]


def test_ingest_counts_the_classes() -> None:
    assert exec_commands._failure_classes({"failed_methods": _methods(test_code=15, check=81)}) == {"failure_classes": {"test_code": 15, "check": 81}}


def test_ingest_of_a_run_without_classes_says_none() -> None:
    assert exec_commands._failure_classes({"failed_methods": [{"nodeid": "F::S", "kind": "error", "message": "x"}]}) == {}
    assert exec_commands._failure_classes({"failed_methods": None}) == {}


@pytest.fixture
def at_a_stand(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stand, "module_stand", lambda *_: {"service_url_env": "PETCLINIC_URL", "tests_only": False})


def _stand_note(report: dict) -> dict:
    return exec_commands._stand_fail_note(None, None, {}, report)


def test_one_kind_of_setup_failure_on_a_stand_stops_with_the_variable(at_a_stand: None) -> None:
    note = _stand_note({"failed_methods": _methods(test_code=15, check=81)})["stand_fail_note"]
    assert note == ("Все 15 падений подготовки одинаковы — похоже на адрес или доступ к стенду, а не на ошибку тестов: проверьте адрес и доступ в PETCLINIC_URL "
                    f"и начните новый прогон — {NEW_RUN}.")


def test_a_setup_failure_without_a_stand_does_not(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stand, "module_stand", lambda *_: None)
    assert _stand_note({"failed_methods": _methods(test_code=77)}) == {}


def test_different_setup_failures_on_a_stand_do_not(at_a_stand: None) -> None:
    rows = _methods(test_code=3)
    rows[1]["message"] = "SETUP-S2 the answer was 500"
    assert _stand_note({"failed_methods": rows}) == {}


def test_a_single_setup_failure_on_a_stand_does_not(at_a_stand: None) -> None:
    assert _stand_note({"failed_methods": _methods(test_code=1, check=9)}) == {}


def test_checks_alone_on_a_stand_do_not(at_a_stand: None) -> None:
    assert _stand_note({"failed_methods": _methods(check=16)}) == {}


def test_the_name_of_the_stand_variable_is_shown_by_the_rule_of_the_words(at_a_stand: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stand, "module_stand", lambda *_: {"service_url_env": "PASSWORD=hunter2hunter2", "tests_only": False})
    assert "hunter2" not in _stand_note({"failed_methods": _methods(test_code=4)}).get("stand_fail_note", "")


# --- the classes of the project come from the inventory, the generated sources from the answer ----------------------------------------------

def _inventory(*files: tuple[str, str, str]) -> dict:
    return {"files": [{"project_path": path, "kind": kind, "language": language} for path, kind, language in files]}


def test_the_project_classes_come_from_the_inventory_without_a_walk(monkeypatch: pytest.MonkeyPatch) -> None:
    import os
    from pathlib import Path

    def refuse(*_args, **_kwargs):
        raise AssertionError("the disk is not walked (U11)")

    monkeypatch.setattr(os, "walk", refuse)
    monkeypatch.setattr(os, "scandir", refuse)
    monkeypatch.setattr(Path, "rglob", refuse)
    monkeypatch.setattr(Path, "iterdir", refuse)
    main, tests = project_inventory.java_classes(_inventory(
        ("src/main/java/com/x/OwnerService.java", "source", "java"), ("src/main/java/com/x/JwtConfig.java", "config", "java"),
        ("src/test/java/com/x/OwnerTest.java", "test", "java"), ("src/main/resources/application.yml", "config", "yaml"), ("app/service.py", "source", "python")))
    assert (main, tests) == (frozenset({"com.x.OwnerService", "com.x.JwtConfig"}), frozenset({"com.x.OwnerTest"}))


def test_a_path_of_two_thousand_characters_names_no_class() -> None:
    assert project_inventory.java_classes(_inventory(("a/" * 1000 + "java/p/X.java", "source", "java"))) == (frozenset(), frozenset())


def test_the_classes_of_a_neighbour_module_are_the_classes_of_the_project() -> None:
    main, _tests = project_inventory.java_classes(_inventory(("api/src/main/java/com/a/Api.java", "source", "java"), ("core/src/main/java/com/b/Core.java", "source", "java")))
    assert main == frozenset({"com.a.Api", "com.b.Core"})


def test_the_generated_sources_are_those_of_the_classes_the_run_bound() -> None:
    pair = ("FILE-1", "SYMBOL-1")
    from tools.run_tests import RunnerCompatibility

    compatibility = RunnerCompatibility("READY", (pair,), {pair: {"locator": {"class_fqn": "p.ApiTest", "method_name": "a"}}}, {}, ())
    automation = {"artifacts": {"generated_files": [{"file_id": "FILE-1", "path": "src/test/java/p/ApiTest.java", "content": "a\nb\nc"}, {"file_id": "FILE-2", "path": "x", "content": "z"}]}}
    assert exec_runner.generated_sources(compatibility, automation) == {"p.ApiTest": ["a", "b", "c"]}


def test_the_report_names_the_flaky_tests_with_what_to_do() -> None:
    report = _report(None, 0, counts={"automation": True, "execution": "UNKNOWN", "accepted": False, "completion": "COMPLETE"}, flaky={"count": 2, "methods": ["ApiTest.a", "ApiTest.b"]},
                     execution_stats={"total": 5, "passed": 3, "failed": 0, "errors": 0, "flaky": 2}, quarantine=[], failure_groups=[])
    assert quarantine.flaky_line(["ApiTest.a", "ApiTest.b"], 2) in _acceptance_lines(report)


def test_the_report_of_a_run_without_flaky_tests_has_no_such_line() -> None:
    assert not any(line.startswith("Нестабильных") for line in _acceptance_lines(_report(None)))


def test_a_java_ingest_hands_the_classes_of_the_project_and_a_python_one_does_not(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(exec_commands, "_project_classes", lambda _coordinates: (frozenset({"p.Main"}), frozenset({"p.MainTest"})))
    assert exec_commands._failure_context("java", {}) == {"project_classes": frozenset({"p.Main"}), "test_classes": frozenset({"p.MainTest"})}
    assert exec_commands._failure_context("python", {}) == {}


def test_an_inventory_that_does_not_read_back_names_no_classes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(exec_commands, "_project_classes", lambda _coordinates: None)
    assert exec_commands._failure_context("java", {}) == {}


def test_the_guide_of_the_agent_hands_the_new_lines_of_ingest_to_the_human() -> None:
    from pathlib import Path

    guide = (Path(__file__).resolve().parent.parent / "skills" / "orchestrate" / "references" / "mode-b.md").read_text(encoding="utf-8")
    assert "`flaky_note`" in guide and "`stand_fail_note`" in guide and "pass them to the human as they are" in guide
