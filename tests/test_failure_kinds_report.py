"""C20 step 1: what the human reads of the kinds of a failure — the first line of the report, the list of findings, the line about the flaky tests,
the lines of ``ingest`` and the stand (handoff/v010/plans/c20-plan.md § 3.3; the lines are approved by the lead, 17.12).

The first line says it in the words of a person who reads it the first time: «77 — не удалась подготовка; 16 нашли расхождение».  Round 2 (17.12): no word says
a failure of the test is not a fault of the application — the set-up of a test asks the application, and its wrong answer is the application's."""
from __future__ import annotations

import pytest

from tests.test_report_first_line import CASES_ONLY, CLOSED, MODE_B, RED, WHOLE
from tools import exec_commands, exec_runner, project_inventory, quarantine, run_facts, run_report, stand
from tools.run_report import _acceptance_lines

FIRST = "**Кейсы: принято 66 из 66. Автотесты: упали {failed} из {total} методов{kinds}, групп похожих падений: 5. Прогон не принят из-за упавших автотестов; на принятые кейсы это не влияет.**"


def _report(kinds: dict | None, failed: int = 93, **changes) -> dict:
    groups = [{"rule": "text", "count": 1}] * 5
    report = {"acceptance": WHOLE, "review_canaries": None, "reviewer_isolation_state": "verified", "policy_profile": MODE_B, "counts": RED,
              "stops": {"reason_code": None}, "execution_stats": {"total": failed, "passed": 0, "failed": failed, "errors": 0}, "quarantine": [{}] * failed,
              "failure_groups": groups}
    return report | ({"failure_kinds": kinds} if kinds is not None else {}) | changes


def _first(report: dict) -> str:
    return _acceptance_lines(report)[2]


def test_the_report_names_the_kinds() -> None:
    assert _first(_report({"setup": 77, "check": 16})) == FIRST.format(failed=93, total=93, kinds=" (77 — не удалась подготовка; 16 нашли расхождение)")


@pytest.mark.parametrize(("kinds", "words"), [
    ({"setup": 1}, "1 — не удалась подготовка"),
    ({"setup": 21}, "21 — не удалась подготовка"),
    ({"test_code": 2}, "2 — исключение в коде теста, вне проверки"),
    ({"check": 1}, "1 нашёл расхождение"),
    ({"check": 5}, "5 нашли расхождение"),
    ({"project": 14}, "14 — исключение в коде проекта"),
    ({"unclear": 3}, "3 — по трассе не определить"),
    ({"setup": 55, "check": 16, "test_code": 2, "project": 14, "unclear": 3},
     "55 — не удалась подготовка; 16 нашли расхождение; 2 — исключение в коде теста, вне проверки; 14 — исключение в коде проекта; 3 — по трассе не определить"),
])
def test_the_words_of_each_kind(kinds: dict, words: str) -> None:
    assert f"({words})" in _first(_report(kinds))


def test_a_report_of_an_older_run_has_no_kinds() -> None:
    assert _first(_report(None)) == FIRST.format(failed=93, total=93, kinds="")


def test_cases_only_report_has_no_kind_words() -> None:
    line = _first({**_report({"setup": 77, "check": 16}), "policy_profile": CASES_ONLY, "counts": CLOSED})
    assert "подготовка" not in line and "расхождение" not in line


def _findings(report: dict) -> str:
    return next(line for line in _acceptance_lines(report) if line.startswith("Находки:"))


def test_the_findings_paragraph_defines_the_five_kinds() -> None:
    paragraph = _findings(_report({"test_code": 1}, 1, quarantine=[{"failure_class": "test_code"}]))
    assert all(word in paragraph for word in ("«проверка» — ", "«подготовка» — ", "«исключение в коде проекта» — ", "«исключение в коде теста» — ", "«неясно» — "))
    assert "assertion_failed" not in paragraph and "error — " not in paragraph


def test_the_paragraph_says_of_a_setup_that_the_answer_may_be_the_application() -> None:
    paragraph = _findings(_report({"setup": 1}, 1, quarantine=[{"failure_class": "setup"}]))
    assert ("«подготовка» — проверка кейса не выполнялась: на подготовительный запрос пришёл не тот ответ; причина — данные, доступ, адрес стенда или само приложение, "
            "прочтите ответ в тексте падения") in paragraph
    assert ("«исключение в коде теста» — тест упал вне проверки: чаще ошибка самого теста, но так же выглядит и неожиданный ответ приложения — прочтите текст падения") in paragraph


def test_no_word_of_the_package_tells_that_a_failure_of_the_test_is_not_a_fault_of_the_application() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    texts = [path for pattern in ("tools/*.py", "skills/**/*.md", "docs/*.md", "*.md") for path in root.glob(pattern)]
    said = [path.name for path in texts if any(phrase in path.read_text(encoding="utf-8") for phrase in ("сломались сами", "сломался сам", "до проверки", "это не дефект приложения"))]
    assert texts and said == []


def test_the_findings_paragraph_of_an_older_run_is_as_it_was() -> None:
    assert "assertion_failed — не совпала проверка" in _findings(_report(None, 1, quarantine=[{"kind": "error"}]))


@pytest.mark.parametrize(("fields", "kind"), [
    ({"failure_class": "test_code"}, "исключение в коде теста"),
    ({"failure_class": "setup"}, "подготовка"),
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

FIX = "новый прогон того же запроса: scan --project . --docs docs --module . --profile local-pilot-v1 --new-run"


def test_the_line_about_the_flaky_tests_of_a_run_without_a_result_says_what_to_do() -> None:
    assert quarantine.flaky_line(["ApiTest.a", "ApiTest.b"], 2, FIX) == (
        "Нестабильных тестов: 2 (упали, на повторе прошли): ApiTest.a, ApiTest.b. Нестабильный тест не считается прошедшим, поэтому результат запуска не определён. "
        f"Результат этой попытки записан и не меняется: разберитесь с этими тестами, затем {FIX}")


def test_the_line_beside_a_failed_run_does_not_say_the_result_is_not_known() -> None:
    line = quarantine.flaky_line(["ApiTest.a"], 1, FIX, failed=True)
    assert line == "Ещё нестабильных: 1 (упали, на повторе прошли): ApiTest.a. Нестабильный тест не считается прошедшим."
    assert "не определён" not in line and "прогон" not in line


def test_the_line_about_the_flaky_tests_shows_five_names_and_the_count() -> None:
    line = quarantine.flaky_line([f"T.m{index}" for index in range(7)], 7, FIX)
    assert "T.m0, T.m1, T.m2, T.m3, T.m4 и ещё 2." in line and "T.m5" not in line and line.startswith("Нестабильных тестов: 7 ")
    assert "и ещё 3." in quarantine.flaky_line([f"T.m{index}" for index in range(5)], 8, FIX)  # more flaky tests than the receipt named


def test_the_package_has_one_copy_of_the_advice_of_a_new_run() -> None:
    from tools import model_inputs

    assert not hasattr(quarantine, "NEW_RUN_ADVICE") and callable(model_inputs.new_run_fix)


def test_the_flaky_note_of_ingest_gives_the_command_of_the_run_not_a_phrase_of_its_own(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from tools import model_inputs

    monkeypatch.setattr(model_inputs, "new_run_fix", lambda root: f"FIX-OF-{root.name}")
    report = {"verdict": "UNKNOWN", "flaky_methods": [{"nodeid": "FILE-1::SYMBOL-1"}]}
    assert exec_commands._flaky_note(report, {"FILE-1::SYMBOL-1": "ApiTest.a"}, tmp_path)["flaky_note"].endswith(f"затем FIX-OF-{tmp_path.name}")


def test_a_flaky_run_is_not_called_lost_in_the_first_line() -> None:
    report = _report(None, 0, counts={"automation": True, "execution": "UNKNOWN", "accepted": False, "completion": "COMPLETE"},
                     execution_stats={"total": 5, "passed": 3, "failed": 0, "errors": 0, "flaky": 2}, quarantine=[], failure_groups=[])
    assert _first(report) == "**Кейсы: принято 66 из 66. Автотесты: нестабильных 2 из 5 методов (упали, на повторе прошли), результат не определён. Прогон не принят.**"


def test_a_failed_run_with_a_flaky_test_has_a_result_and_the_line_does_not_deny_it() -> None:
    report = _report(None, 1, counts={"automation": True, "execution": "FAIL", "accepted": False, "completion": "COMPLETE"}, flaky={"count": 1, "methods": ["ApiTest.c"], "fix": FIX},
                     execution_stats={"total": 5, "passed": 3, "failed": 1, "errors": 0, "flaky": 1}, quarantine=[{}], failure_groups=[])
    lines = _acceptance_lines(report)
    assert "упали 1 из 5 методов" in lines[2] and quarantine.flaky_line(["ApiTest.c"], 1, FIX, failed=True) in lines
    assert not any("результат запуска не определён" in line for line in lines)


def test_ingest_tells_the_flaky_tests_and_a_failed_run_has_the_other_words(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from tools import model_inputs

    monkeypatch.setattr(model_inputs, "new_run_fix", lambda root: FIX)
    names = {"FILE-1::SYMBOL-1": "ApiTest.a", "FILE-1::SYMBOL-2": "ApiTest.b"}
    flaky = [{"nodeid": "FILE-1::SYMBOL-1"}, {"nodeid": "FILE-1::SYMBOL-2"}]
    assert exec_commands._flaky_note({"verdict": "UNKNOWN", "flaky_methods": flaky}, names, tmp_path) == {"flaky_note": quarantine.flaky_line(["ApiTest.a", "ApiTest.b"], 2, FIX)}
    assert exec_commands._flaky_note({"verdict": "FAIL", "flaky_methods": flaky}, names, tmp_path) == {"flaky_note": quarantine.flaky_line(["ApiTest.a", "ApiTest.b"], 2, FIX, failed=True)}


def test_ingest_says_nothing_of_a_run_without_flaky_tests(tmp_path) -> None:
    assert exec_commands._flaky_note({"verdict": "PASS"}, {}, tmp_path) == {}


def test_the_line_of_numbers_for_the_human_counts_the_flaky_tests(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import pilot_state
    from tools.run_facts import run_numbers

    rows = [{"file_id": "F", "symbol_id": name, "status": status} for name, status in (("a", "PASSED"), ("b", "FAILED"), ("c", "FLAKY"), ("d", "FLAKY"))]
    payload = {"verdict": "FAIL", "execution_source": {"statement": "reports"}, "execution_evidence": rows, "stats": {"total": 4, "passed": 1, "failed": 1, "errors": 0, "skipped": 0, "flaky": 2}}
    symbols = [{"file_id": "F", "symbol_id": name, "locator": {"kind": "python_module_function", "function_name": f"test_{name}"}} for name in "abcd"]
    monkeypatch.setattr(pilot_state, "read_attempt_receipt", lambda *_args: {"record": {"payload": payload}})
    monkeypatch.setattr(pilot_state, "derive_state", lambda *_args: {"events": []})
    monkeypatch.setattr(run_facts, "automation_artifact", lambda *_args: {"artifacts": {"generated_symbols": symbols}})
    assert run_numbers(tmp_path, "0" * 32)["for_human"] == ("По отчётам пакета: тестовых методов 4, прошли 1, упали 1, пропущены 0, нестабильных 2; упали: test_b. Сверьте с выводом вашей сборки.")


def test_how_to_use_says_what_a_flaky_run_is() -> None:
    from pathlib import Path

    guide = (Path(__file__).resolve().parent.parent / "HOW-TO-USE-AUTOTESTS.md").read_text(encoding="utf-8")
    assert any("UNKNOWN" in line and "нестабильн" in line for line in guide.splitlines())


# --- ingest: the classes and the stand -------------------------------------------------------------------------------------------------------

def _methods(**counts: int) -> list[dict]:
    return [{"nodeid": f"FILE-1::SYMBOL-{kind}-{index}", "kind": "error", "message": f"SETUP-S{index}: 403 " + '{"detail":"Forbidden"}', "failure_type": "com.x.GenTest$SetupFailed",
             "failure_class": kind} for kind, count in counts.items() for index in range(count)]


def test_ingest_counts_the_classes() -> None:
    assert exec_commands._failure_classes({"failed_methods": _methods(setup=15, check=81)}) == {"failure_classes": {"setup": 15, "check": 81}}


def test_ingest_of_a_run_without_classes_says_none() -> None:
    assert exec_commands._failure_classes({"failed_methods": [{"nodeid": "F::S", "kind": "error", "message": "x"}]}) == {}
    assert exec_commands._failure_classes({"failed_methods": None}) == {}


@pytest.fixture
def at_a_stand(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stand, "module_stand", lambda *_: {"service_url_env": "PETCLINIC_URL", "tests_only": False})


def _stand_note(rows: list[dict], passed: int | None = 0) -> dict:
    return exec_commands._stand_fail_note(None, None, {}, {"failed_methods": rows, **({"stats": {"passed": passed, "total": passed + len(rows)}} if passed is not None else {})})


def _network(count: int, type_: str = "java.net.ConnectException", message: str = "<redacted>") -> list[dict]:
    return [{"nodeid": f"FILE-1::SYMBOL-net-{index}", "kind": "error", "message": message, "failure_type": type_, "failure_class": "unclear"} for index in range(count)]


def test_no_test_passed_and_the_setups_got_one_answer_stops_with_the_variable(at_a_stand: None) -> None:
    note = _stand_note(_methods(setup=15, check=81))["stand_fail_note"]
    assert note == ("Ни один тест не прошёл, и 15 падений подготовки одинаковы (ответ 403): сначала проверьте адрес и доступ в PETCLINIC_URL. "
                    "Если они верны — это ответ приложения: прочтите текст падения.")


def test_the_id_of_the_setup_and_the_time_are_no_part_of_the_key(at_a_stand: None) -> None:
    rows = _methods(setup=3)
    for index, row in enumerate(rows):
        row["message"] = f"SETUP-B1-15{index}-0{index} failed: HTTP 404 " + '{"timestamp":"2026-12-09T02:00:53.498831Z"}'
    assert "ответ 404" in _stand_note(rows)["stand_fail_note"]


def test_a_stand_that_cannot_be_reached_stops_whatever_the_class_of_the_failure(at_a_stand: None) -> None:
    note = _stand_note(_network(5))["stand_fail_note"]
    assert note.startswith("Ни один тест не прошёл, и 5 падений подготовки одинаковы (нет соединения): сначала проверьте адрес и доступ в PETCLINIC_URL.")


@pytest.mark.parametrize("type_", ["java.net.ConnectException", "java.net.UnknownHostException", "java.net.NoRouteToHostException", "java.net.http.HttpConnectTimeoutException",
                                   "org.springframework.web.client.ResourceAccessException"])
def test_the_network_types_of_a_stand(type_: str, at_a_stand: None) -> None:
    assert "нет соединения" in _stand_note(_network(2, type_))["stand_fail_note"]


def test_a_run_with_a_passed_test_says_nothing_of_the_stand(at_a_stand: None) -> None:
    assert _stand_note(_methods(setup=2), passed=8) == {}  # eight tests passed and POST /orders answers 500: the application, not the address


def test_a_run_whose_passed_tests_are_not_known_says_nothing_of_the_stand(at_a_stand: None) -> None:
    assert _stand_note(_methods(setup=3), passed=None) == {}
    assert exec_commands._stand_fail_note(None, None, {}, {"failed_methods": _methods(setup=3), "stats": {"passed": 0, "total": 0}}) == {}  # numbers of a run that read no report


def test_the_setups_of_two_answers_do_not_make_one_cause(at_a_stand: None) -> None:
    rows = _methods(setup=3)
    rows[1]["message"] = "SETUP-S9: 404 not found"
    assert _stand_note(rows) == {}


def test_a_setup_and_a_network_failure_are_two_causes(at_a_stand: None) -> None:
    assert _stand_note(_methods(setup=2) + _network(2)) == {}


def test_setups_with_no_text_or_a_masked_one_have_no_key(at_a_stand: None) -> None:
    rows = _methods(setup=3)
    for row in rows:
        row["message"] = "SETUP-S1: <redacted>"
    assert _stand_note(rows) == {}
    for row in rows:
        row["message"] = ""
    assert _stand_note(rows) == {}


def test_setups_without_the_code_of_an_answer_have_no_key(at_a_stand: None) -> None:
    rows = _methods(setup=3)
    for row in rows:
        row["message"] = "SETUP-B1-150-01: boom"
    assert _stand_note(rows) == {}


def test_an_error_of_the_test_is_no_failure_of_the_stand(at_a_stand: None) -> None:
    assert _stand_note(_methods(test_code=4)) == {}


def test_a_stand_without_a_stand_does_not(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stand, "module_stand", lambda *_: None)
    assert _stand_note(_methods(setup=77)) == {}


def test_a_single_setup_failure_on_a_stand_does_not(at_a_stand: None) -> None:
    assert _stand_note(_methods(setup=1, check=9)) == {}


def test_checks_alone_on_a_stand_do_not(at_a_stand: None) -> None:
    assert _stand_note(_methods(check=16)) == {}


def test_the_name_of_the_stand_variable_is_shown_by_the_rule_of_the_words(at_a_stand: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stand, "module_stand", lambda *_: {"service_url_env": "PASSWORD=hunter2hunter2", "tests_only": False})
    assert "hunter2" not in _stand_note(_methods(setup=4)).get("stand_fail_note", "")


def test_the_answer_on_a_closed_attempt_has_these_lines_for_ingest_and_for_no_other_stage(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import pilot_state

    monkeypatch.setattr(pilot_state, "read_terminal_result", lambda *_args: {"verification": "FAIL", "accepted": False})
    monkeypatch.setattr(pilot_state, "exit_code", lambda _terminal: 1)
    for name in ("_quarantine_summary", "_style_notes", "_report_mismatch", "_run_numbers", "_automation_split"):
        monkeypatch.setattr(exec_commands, name, lambda *_args, **_kwargs: {})
    monkeypatch.setattr(exec_commands, "_late_lines", lambda _coordinates: {"failure_classes": {"setup": 3}})
    printed: list[dict] = []
    monkeypatch.setattr(exec_commands, "_print", printed.append)
    coordinates = {"run_root": "run", "attempt": {"attempt_id": "A" * 32}, "manifest": {"run_id": "RUN-1", "project": "project"}}
    exec_commands._terminal_answer(coordinates, "ingest")
    exec_commands._terminal_answer(coordinates, "materialize")
    assert ["failure_classes" in row for row in printed] == [True, False]


def test_a_repeated_ingest_tells_the_lines_again(monkeypatch: pytest.MonkeyPatch, tmp_path, at_a_stand: None) -> None:
    from tools import model_inputs, pilot_state

    monkeypatch.setattr(model_inputs, "new_run_fix", lambda root: FIX)
    payload = {"verdict": "FAIL", "stats": {"passed": 0, "total": 4}, "failed_methods": _methods(setup=3), "flaky_methods": [{"nodeid": "FILE-1::SYMBOL-1"}]}
    monkeypatch.setattr(pilot_state, "read_attempt_receipt", lambda *_args: {"record": {"payload": payload}})
    monkeypatch.setattr(exec_commands, "_method_names", lambda root: {"FILE-1::SYMBOL-1": "ApiTest.a"})
    lines = exec_commands._late_lines({"run_root": str(tmp_path), "attempt": {"attempt_id": "A" * 32}, "manifest": {"project": str(tmp_path)}})
    assert set(lines) == {"failure_classes", "stand_fail_note", "flaky_note"} and lines["failure_classes"] == {"setup": 3}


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
    report = _report(None, 0, counts={"automation": True, "execution": "UNKNOWN", "accepted": False, "completion": "COMPLETE"}, flaky={"count": 2, "methods": ["ApiTest.a", "ApiTest.b"], "fix": FIX},
                     execution_stats={"total": 5, "passed": 3, "failed": 0, "errors": 0, "flaky": 2}, quarantine=[], failure_groups=[])
    assert quarantine.flaky_line(["ApiTest.a", "ApiTest.b"], 2, FIX) in _acceptance_lines(report)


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


def test_a_check_that_quotes_a_network_exception_is_the_word_of_the_application() -> None:
    """The application answered and showed the refusal of its own dependency: the check did not hold, the stand did answer.  A set-up that wraps the exception read no answer."""
    from tools.quarantine import stand_is_silent

    text = "expected the page to hold «Ivan» but it was «java.net.ConnectException: Connection refused»"
    for name in ("org.opentest4j.AssertionFailedError", "java.lang.AssertionError", "org.junit.ComparisonFailure", "org.opentest4j.MultipleFailuresError"):
        assert not stand_is_silent(name, text), name
    assert stand_is_silent("com.x.OwnerTest$SetupFailed", "SETUP-B1-001-1 failed: java.net.ConnectException: Connection refused")
    assert stand_is_silent("java.io.UncheckedIOException", "java.net.ConnectException: Connection refused")
    assert not stand_is_silent("com.microsoft.playwright.TimeoutError", "Timeout 30000ms exceeded. waiting for locator(\"#save\")")  # a Java type of the name of a Python one: the page did not show the element, the stand answered
    assert stand_is_silent("TimeoutError", "timed out")  # pytest names a type without its package
