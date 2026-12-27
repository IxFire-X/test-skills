"""The first line of the «Итог» block: one table of the profile of a run by the state of a run, so that what was fixed once stays fixed."""
from __future__ import annotations

import pytest

from tools.run_report import _acceptance_lines

CASES_ONLY, MODE_B = "cases-only-v1", "local-pilot-v1"


def _acceptance(outcome: str, **changes) -> dict:
    base = {"verdict_given": "x", "outcome": outcome, "reason": None, "generated": 66, "accepted": 66, "removed": 0, "share": 20, "rejected_by_findings": 0, "rejected_with_group": 0,
            "coverage_gaps": [], "rejected_cases": [], "files": {"csv": "c.csv", "set": "s.md", "rejected": "r.md"}}
    return base | changes


WHOLE = _acceptance("ACCEPTED_WHOLE")
PARTIAL = _acceptance("PARTIAL", accepted=65, removed=1)
OVER = _acceptance("REWORK", reason="OVER_SHARE", accepted=46, removed=20)
ALL_SET = _acceptance("REWORK", reason="ALL_SET", accepted=0)
CLOSED = {"completion": "COMPLETE"}
NOT_WRITTEN = {"automation": False, "execution": "NOT_APPLICABLE", "accepted": False, "completion": "COMPLETE"}
GREEN = {"automation": True, "execution": "PASS", "accepted": True, "completion": "COMPLETE"}
RED = {"automation": True, "execution": "FAIL", "accepted": False, "completion": "COMPLETE"}
STATS = {"total": 5, "passed": 5, "failed": 0, "errors": 0}
FAILED = {"total": 5, "passed": 3, "failed": 2, "errors": 0}
OPEN = {"automation": False, "execution": None, "accepted": None}


def _reworked(state: str, outcome: str = "ACCEPTED_WHOLE", **changes) -> dict:
    rework = {"state": state, "accepted": 2, "accepted_first": 63, "sent": 3, "independent": True}
    return _acceptance(outcome, rework=rework, **changes)


AFTER_REWORK = _reworked("reviewed")
PARTIAL_2, PARTIAL_5 = _acceptance("PARTIAL", accepted=64, removed=2), _acceptance("PARTIAL", accepted=61, removed=5)
PARTIAL_REVIEWED = _reworked("reviewed", "PARTIAL", accepted=65, removed=1)
PARTIAL_UNFINISHED, PARTIAL_UNFINISHED_5 = _reworked("unfinished", "PARTIAL", accepted=65, removed=1), _reworked("unfinished", "PARTIAL", accepted=61, removed=5)
PARTIAL_AUTOMATION = {"automation": True, "execution": "PASS", "accepted": False, "completion": "COMPLETE"}

ACCEPTED, NO_TESTS = "**ПРИНЯТ: 66 из 66 кейсов.**", "**Кейсы: принято 66 из 66. Автотесты: в проект не записаны"
TABLE = [  # (profile, acceptance, counts, stops, stats, first line)
    pytest.param(CASES_ONLY, WHOLE, CLOSED, None, None, ACCEPTED, id="cases-only/accepted"),
    pytest.param(MODE_B, WHOLE, GREEN, None, STATS, "**Кейсы: принято 66 из 66. Автотесты: прошли 5 из 5 методов. Прогон принят.**", id="mode-b/accepted"),
    pytest.param(CASES_ONLY, PARTIAL, CLOSED, None, None, "**ПРИНЯТ ЧАСТИЧНО: 65 из 66 кейсов.** 1 кейс не дорабатывался.", id="cases-only/partial"),
    pytest.param(MODE_B, PARTIAL, GREEN, None, STATS, "**ПРИНЯТ ЧАСТИЧНО: 65 из 66 кейсов.** 1 кейс не дорабатывался. Автотесты: прошли 5 из 5 методов. Прогон принят.", id="mode-b/partial-green"),
    pytest.param(MODE_B, PARTIAL, NOT_WRITTEN, "AUTOMATION_REJECTED", None,
                 "**ПРИНЯТ ЧАСТИЧНО: 65 из 66 кейсов.** 1 кейс не дорабатывался. Автотесты: в проект не записаны (автоматизация отклонена ревью). Прогон не принят.", id="mode-b/partial-not-written"),
    pytest.param(CASES_ONLY, OVER, CLOSED, None, None, "**ТРЕБУЕТ ДОРАБОТКИ:** отклонено 20 из 66 кейсов — больше допустимого (20 %).", id="cases-only/not-accepted-over-share"),
    pytest.param(MODE_B, OVER, NOT_WRITTEN, "REWORK", None, "**ТРЕБУЕТ ДОРАБОТКИ:** отклонено 20 из 66 кейсов — больше допустимого (20 %).", id="mode-b/not-accepted-over-share"),
    pytest.param(CASES_ONLY, ALL_SET, CLOSED, None, None, "**ТРЕБУЕТ ДОРАБОТКИ:** замечание ревьюера относится ко всему набору.", id="cases-only/not-accepted-whole-set"),
    pytest.param(MODE_B, ALL_SET, NOT_WRITTEN, "REWORK", None, "**ТРЕБУЕТ ДОРАБОТКИ:** замечание ревьюера относится ко всему набору.", id="mode-b/not-accepted-whole-set"),
    pytest.param(CASES_ONLY, WHOLE, OPEN, None, None, "**Прогон не завершён. Кейсы: принято 66 из 66.**", id="cases-only/open"),
    pytest.param(MODE_B, WHOLE, OPEN, None, None, "**Прогон не завершён. Кейсы: принято 66 из 66.**", id="mode-b/open"),
    pytest.param(CASES_ONLY, PARTIAL, OPEN, None, None, "**Прогон не завершён. Кейсы: принято 65 из 66.** 1 кейс не дорабатывался.", id="cases-only/partial-open"),
    pytest.param(MODE_B, PARTIAL, OPEN, None, None, "**Прогон не завершён. Кейсы: принято 65 из 66.** 1 кейс не дорабатывался.", id="mode-b/partial-open"),
    pytest.param(CASES_ONLY, WHOLE, NOT_WRITTEN, "STAGE_RETRY_EXHAUSTED", None, ACCEPTED, id="cases-only/tests-not-written-says-nothing"),
    pytest.param(MODE_B, WHOLE, NOT_WRITTEN, "STAGE_RETRY_EXHAUSTED", None,
                 NO_TESTS + " (стадия автоматизации исчерпала единственный повтор). Прогон не принят.**", id="mode-b/tests-not-written-with-reason"),
    pytest.param(MODE_B, WHOLE, NOT_WRITTEN, None, None, NO_TESTS + ". Прогон не принят.**", id="mode-b/tests-not-written-no-reason"),
    pytest.param(CASES_ONLY, AFTER_REWORK, CLOSED, None, None, "**ПРИНЯТ: 66 из 66 кейсов (2 — после доработки).**", id="cases-only/accepted-after-rework"),
    pytest.param(MODE_B, AFTER_REWORK, GREEN, None, STATS, "**Кейсы: принято 66 из 66 (2 — после доработки). Автотесты: прошли 5 из 5 методов. Прогон принят.**", id="mode-b/accepted-after-rework"),
    pytest.param(CASES_ONLY, PARTIAL_REVIEWED, CLOSED, None, None, "**ПРИНЯТ ЧАСТИЧНО: 65 из 66 кейсов.** 1 кейс не прошёл ревью после доработки и в набор не вошёл.", id="cases-only/partial-reviewed"),
    pytest.param(CASES_ONLY, PARTIAL_UNFINISHED, CLOSED, None, None, "**ПРИНЯТ ЧАСТИЧНО: 65 из 66 кейсов.** Доработка 1 кейса не завершена.", id="cases-only/partial-unfinished-one"),
    pytest.param(CASES_ONLY, PARTIAL_UNFINISHED_5, CLOSED, None, None, "**ПРИНЯТ ЧАСТИЧНО: 61 из 66 кейсов.** Доработка 5 кейсов не завершена.", id="cases-only/partial-unfinished-five"),
    pytest.param(CASES_ONLY, PARTIAL_2, CLOSED, None, None, "**ПРИНЯТ ЧАСТИЧНО: 64 из 66 кейсов.** 2 кейса не дорабатывались.", id="cases-only/partial-two"),
    pytest.param(CASES_ONLY, PARTIAL_5, CLOSED, None, None, "**ПРИНЯТ ЧАСТИЧНО: 61 из 66 кейсов.** 5 кейсов не дорабатывались.", id="cases-only/partial-five"),
    pytest.param(None, WHOLE, NOT_WRITTEN, "STAGE_RETRY_EXHAUSTED", None, ACCEPTED, id="no-profile/tests-not-written-says-nothing"),
    pytest.param(MODE_B, WHOLE, PARTIAL_AUTOMATION, None, STATS, "**Кейсы: принято 66 из 66. Автотесты: прошли 5 из 5 методов. Прогон не принят.**", id="mode-b/tests-passed-run-not-accepted"),
    pytest.param(MODE_B, WHOLE, {**GREEN, "execution": "PASS"}, None, None, "**Кейсы: принято 66 из 66. Автотесты: результаты запуска не получены. Прогон принят.**", id="mode-b/passed-without-numbers"),
    pytest.param(CASES_ONLY, WHOLE, CLOSED, "FINALIZATION_INVALID", None, "**Кейсы: принято 66 из 66. Прогон не принят: запись о его закрытии не сходится, начните новый прогон.**", id="cases-only/closing-invalid"),
    pytest.param(CASES_ONLY, WHOLE, {"completion": "FATAL"}, None, None, "**Кейсы: принято 66 из 66. Прогон не принят: запись о его закрытии не сходится, начните новый прогон.**", id="cases-only/closing-fatal"),
    pytest.param(MODE_B, WHOLE, RED, None, FAILED, "**Кейсы: принято 66 из 66. Автотесты: упали 2 из 5 методов. Прогон не принят из-за упавших автотестов; на принятые кейсы это не влияет.**", id="mode-b/tests-failed"),
    pytest.param(MODE_B, WHOLE, {**RED, "execution": "NOT_RUNNABLE"}, None, None,
                 "**Кейсы: принято 66 из 66. Автотесты: тесты не запустились (сборка или окружение). Прогон не принят.**", id="mode-b/tests-not-runnable"),
    pytest.param(MODE_B, WHOLE, {**RED, "execution": "UNKNOWN"}, None, {**STATS, "total": 0, "passed": 0},
                 "**Кейсы: принято 66 из 66. Автотесты: результаты запуска не получены. Прогон не принят.**", id="mode-b/tests-no-results"),
    pytest.param(MODE_B, WHOLE, {**RED, "execution": "NOT_APPLICABLE"}, None, None,
                 "**Кейсы: принято 66 из 66. Автотесты: запуск не выполнен. Прогон не принят.**", id="mode-b/tests-written-not-run"),
]


@pytest.mark.parametrize(("profile", "acceptance", "counts", "stops", "stats", "first"), TABLE)
def test_the_first_line_of_the_report_by_the_profile_and_the_state_of_the_run(profile: str, acceptance: dict, counts: dict, stops: str | None, stats: dict | None, first: str) -> None:
    report = {"acceptance": acceptance, "review_canaries": None, "reviewer_isolation_state": "verified", "policy_profile": profile, "counts": counts,
              "stops": {"reason_code": stops}, "execution_stats": stats, "quarantine": []}
    assert _acceptance_lines(report)[2] == first


@pytest.mark.parametrize(("left", "grouped", "said"), [
    (2, 1, "2 кейса не вошли в набор: 1 не прошёл ревью после доработки, 1 снят вместе со своей группой."),
    (5, 3, "5 кейсов не вошли в набор: 2 не прошли ревью после доработки, 3 сняты вместе со своей группой."),
    (2, 0, "2 кейса не прошли ревью после доработки и в набор не вошли."),
])
def test_a_case_taken_out_with_its_group_is_not_said_to_be_rejected(left: int, grouped: int, said: str) -> None:
    report = {"acceptance": _reworked("reviewed", "PARTIAL", accepted=66 - left, removed=left, rejected_with_group=grouped), "policy_profile": CASES_ONLY, "counts": CLOSED, "stops": {}, "quarantine": []}
    assert _acceptance_lines(report)[2] == f"**ПРИНЯТ ЧАСТИЧНО: {66 - left} из 66 кейсов.** {said}"


PASSED = {"automation": True, "execution": "PASS", "accepted": False, "completion": "PARTIAL"}


@pytest.mark.parametrize(("acceptance", "reason", "split", "first"), [
    (WHOLE, "AUTOMATION_PARTIAL", {"manual": [{}] * 5}, "**Кейсы: принято 66 из 66. Автотесты: прошли 5 из 5 методов. Прогон принят частично: 5 кейсов без автотестов, проверьте их вручную.**"),
    (WHOLE, "AUTOMATION_PARTIAL", {"manual": [{}]}, "**Кейсы: принято 66 из 66. Автотесты: прошли 5 из 5 методов. Прогон принят частично: 1 кейс без автотестов, проверьте его вручную.**"),
    (WHOLE, "AUTOMATION_PARTIAL", None, "**Кейсы: принято 66 из 66. Автотесты: прошли 5 из 5 методов. Прогон принят частично: часть кейсов без автотестов, проверьте их вручную.**"),
    (PARTIAL, "PARTIAL_ACCEPTED", None, "**ПРИНЯТ ЧАСТИЧНО: 65 из 66 кейсов.** 1 кейс не дорабатывался. Автотесты: прошли 5 из 5 методов."),
], ids=["manual-five", "manual-one", "manual-unknown", "cases-in-part"])
def test_a_run_whose_tests_all_passed_is_accepted_in_part_and_says_what_is_missing(acceptance: dict, reason: str, split: dict | None, first: str) -> None:
    from tools.run_outcome import run_state

    report = {"acceptance": acceptance, "review_canaries": None, "reviewer_isolation_state": "verified", "policy_profile": MODE_B, "counts": PASSED, "stops": {"reason_code": reason},
              "execution_stats": STATS, "quarantine": [], "automation_split": split}
    assert (_acceptance_lines(report)[2], run_state(report)) == (first, "partial")


def test_the_report_without_a_review_has_no_first_line() -> None:
    assert _acceptance_lines({"acceptance": None, "policy_profile": MODE_B, "counts": CLOSED}) == []


def test_failed_tests_with_known_causes_say_how_many() -> None:
    report = {"acceptance": WHOLE, "review_canaries": None, "reviewer_isolation_state": "verified", "policy_profile": MODE_B, "counts": RED,
              "stops": {"reason_code": None}, "execution_stats": FAILED, "quarantine": [{}] * 2, "failure_groups": [{"rule": "assertion", "count": 1}, {"rule": "other", "count": 1}]}
    assert _acceptance_lines(report)[2] == "**Кейсы: принято 66 из 66. Автотесты: упали 2 из 5 методов, групп похожих падений: 2. Прогон не принят из-за упавших автотестов; на принятые кейсы это не влияет.**"


def _first(first: str) -> str:
    """The state of a run as the first line of the report says it: the last word of the verdict it holds."""
    if first.startswith("**ТРЕБУЕТ ДОРАБОТКИ") or "Прогон не принят" in first:
        return "not_accepted"
    if first.startswith("**Прогон не завершён"):
        return "open"
    if first.startswith("**ПРИНЯТ ЧАСТИЧНО"):
        return "partial"
    return "accepted"


@pytest.mark.parametrize(("profile", "acceptance", "counts", "stops", "stats", "first"), TABLE)
def test_the_state_of_the_run_is_the_word_of_the_first_line_of_the_report(profile: str, acceptance: dict, counts: dict, stops: str | None, stats: dict | None, first: str) -> None:
    from tools.run_outcome import run_state

    report = {"acceptance": acceptance, "review_canaries": None, "reviewer_isolation_state": "verified", "policy_profile": profile, "counts": counts,
              "stops": {"reason_code": stops}, "execution_stats": stats, "quarantine": []}
    assert run_state(report) == _first(first)


def test_a_report_with_no_review_has_no_state_that_is_accepted() -> None:
    from tools.run_outcome import run_state

    assert run_state({"acceptance": None, "policy_profile": MODE_B, "counts": CLOSED}) == "open"


def test_the_words_of_the_tests_and_whether_the_closing_accepted_the_run_are_one_answer() -> None:
    from tools.run_outcome import tests_said

    report = {"acceptance": WHOLE, "policy_profile": MODE_B, "counts": RED, "stops": {"reason_code": None}, "execution_stats": FAILED, "quarantine": [{}] * 2, "failure_groups": []}
    assert tests_said(report) == ("упали 2 из 5 методов", False)


def test_a_first_run_that_failed_on_an_attempt_still_open_is_said_and_the_run_stays_open() -> None:
    """The closing says nothing of the run yet: the words of the tests, no verdict — and the page takes the same pair (the two met in one function and a line came back where a pair is read)."""
    from tools.run_outcome import run_state, tests_clause, tests_said

    report = {"policy_profile": "local-pilot-v1", "counts": {"execution": "FAIL"}, "execution_stats": {"total": 3, "failed": 1, "errors": 1}, "acceptance": {"outcome": "ACCEPTED_WHOLE"}}
    assert tests_said(report) == ("упали 2 из 3; попытка не закрыта", None)
    assert tests_clause(report) == "Автотесты: упали 2 из 3; попытка не закрыта."
    assert run_state(report) == "open"


@pytest.mark.parametrize(("acceptance", "counts", "stops", "said"), [
    (PARTIAL, RED, None, "Прогон не принят из-за упавших автотестов; на принятые кейсы это не влияет."),                                   # a set accepted in part is an accepted set
    (WHOLE, RED, "FINALIZATION_INVALID", "Прогон не принят: запись о его закрытии не сходится, начните новый прогон."),
    (WHOLE, {**RED, "execution": "NOT_RUNNABLE"}, None, "Прогон не принят."),   # nothing fell: the tests did not start
    (WHOLE, {**RED, "execution": "UNKNOWN"}, None, "Прогон не принят."),
], ids=["set-in-part", "closing-invalid", "not-runnable", "no-result"])
def test_failed_tests_are_named_as_the_reason_only_where_they_are_it(acceptance: dict, counts: dict, stops: str | None, said: str) -> None:
    from tools.run_outcome import tests_clause

    report = {"acceptance": acceptance, "policy_profile": MODE_B, "counts": counts, "stops": {"reason_code": stops}, "execution_stats": FAILED, "quarantine": []}
    assert tests_clause(report).endswith(said), tests_clause(report)


def test_the_tests_of_another_folder_are_not_named_as_the_reason() -> None:
    from tools.run_outcome import tests_clause

    report = {"acceptance": WHOLE, "policy_profile": MODE_B, "counts": RED, "stops": {}, "execution_stats": FAILED, "quarantine": [], "moved_run": {"changed": 1, "ran": True}}
    assert tests_clause(report).endswith("Прогон не принят."), tests_clause(report)
