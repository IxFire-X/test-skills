"""What a closed run came to, in the last words of ``report`` and ``status`` (``run_outcome.ask``): «Готово» is said of an accepted set alone."""
from __future__ import annotations

import pytest

from tools import run_outcome
from tools.run_outcome import ask, no_set_lines

CASES_ONLY, MODE_B = "cases-only-v1", "local-pilot-v1"
WHOLE, PART, BACK = {"outcome": "ACCEPTED_WHOLE", "generated": 62, "accepted": 62}, {"outcome": "PARTIAL", "generated": 62, "accepted": 60}, {"outcome": "REWORK", "generated": 62, "accepted": 0}
CLOSED = {"completion": "COMPLETE", "accepted": False, "execution": "NOT_APPLICABLE", "automation": False, "review_verdict": "ПРИНЯТО"}
RAN = {**CLOSED, "automation": True, "execution": "PASS"}
STATS, FELL = {"total": 57, "passed": 57, "failed": 0, "errors": 0}, {"total": 57, "passed": 44, "failed": 12, "errors": 1}


@pytest.mark.parametrize(("profile", "acceptance", "counts", "reason", "stats", "said"), [
    (CASES_ONLY, WHOLE, CLOSED, None, None, "Готово, отчёт: R."),
    (MODE_B, WHOLE, {**RAN, "accepted": True}, None, STATS, "Готово, отчёт: R."),
    (CASES_ONLY, PART, CLOSED, "PARTIAL_ACCEPTED", None, "Набор принят частично: 60 из 62 кейсов. Отчёт: R."),
    (CASES_ONLY, BACK, CLOSED, "REWORK", None, "Набор не принят ревью. Отчёт: R."),
    (MODE_B, BACK, CLOSED, "REWORK", None, "Набор не принят ревью. Отчёт: R."),
    (CASES_ONLY, None, {**CLOSED, "review_verdict": None}, "REVIEW_UNUSABLE", None, "Прогон закрыт, набор не проверен. Отчёт: R."),
    (CASES_ONLY, None, CLOSED, "INDEPENDENCE_UNVERIFIED", None, "Набор не принят: не подтверждено ревью в свежей сессии. Отчёт: R."),
    (MODE_B, WHOLE, RAN, "AUTOMATION_PARTIAL", STATS, "Прогон принят частично: 5 кейсов без автотестов. Отчёт: R."),
    (MODE_B, PART, RAN, "PARTIAL_ACCEPTED", STATS, "Прогон принят частично: 60 из 62 кейсов. Отчёт: R."),
    (MODE_B, WHOLE, {**RAN, "execution": "FAIL"}, None, FELL, "Кейсы приняты, автотесты: упали 13 из 57. Отчёт: R."),
    (MODE_B, PART, {**RAN, "execution": "FAIL"}, None, FELL, "Кейсы приняты частично, автотесты: упали 13 из 57. Отчёт: R."),
    (MODE_B, WHOLE, CLOSED, "STAGE_RETRY_EXHAUSTED", None, "Кейсы приняты, автотесты в проект не записаны. Отчёт: R."),
    (MODE_B, WHOLE, {**RAN, "execution": "NOT_RUNNABLE"}, None, None, "Кейсы приняты, автотесты не запустились. Отчёт: R."),
    (MODE_B, WHOLE, {**RAN, "execution": "UNKNOWN"}, "EXECUTION_UNKNOWN", None, "Кейсы приняты, результат автотестов не получен. Отчёт: R."),
    (CASES_ONLY, WHOLE, {"completion": "FATAL"}, None, None, "Прогон не принят: запись о его закрытии не сходится, начните новый прогон. Отчёт: R."),
], ids=["whole", "tests-passed", "in-part", "sent-back", "sent-back-with-tests", "no-verdict", "same-session", "manual-cases", "cases-in-part-tests-passed", "fell", "in-part-fell", "not-written",
        "did-not-start", "no-result", "closing-invalid"])
def test_the_last_words_of_a_closed_run_say_what_it_came_to(profile: str, acceptance: dict | None, counts: dict, reason: str | None, stats: dict | None, said: str) -> None:
    report = {"policy_profile": profile, "acceptance": acceptance, "counts": counts, "stops": {"reason_code": reason}, "execution_stats": stats, "automation_split": {"manual": [{}] * 5}}
    assert ask(report, "R") == said


ELSEWHERE = "Кейсы приняты, автотесты: результат запуска из другой папки к этим файлам не относится. Отчёт: R."


@pytest.mark.parametrize(("facts", "said"), [
    ({"moved_run": {"changed": 2, "ran": True}}, ELSEWHERE),
    ({"moved_run": {"changed": 2, "ran": True}, "counts": {**RAN, "accepted": True}}, ELSEWHERE),
    ({"run_record_unread": True}, "Кейсы приняты, автотесты: запуск был, но запись о нём не читается. Отчёт: R."),
    ({"moved_run": {"changed": 0, "ran": True}}, "Прогон принят частично: 2 кейса без автотестов. Отчёт: R."),
], ids=["other-files", "other-files-accepted", "unread", "same-files"])
def test_the_last_words_say_no_result_the_first_line_does_not_show(facts: dict, said: str) -> None:
    report = {"policy_profile": MODE_B, "acceptance": WHOLE, "counts": RAN, "stops": {"reason_code": "AUTOMATION_PARTIAL"}, "execution_stats": STATS, "automation_split": {"manual": [{}] * 2}, **facts}
    assert ask(report, "R") == said
    if "Прогон принят частично" not in said:
        assert run_outcome.tests_said(report)[0] in said


def test_a_check_accepts_nothing_and_is_done() -> None:
    assert ask({"check": True}, "R") == "Готово, отчёт: R."


NO_VERDICT = {**CLOSED, "review_verdict": None}
OPEN = {"completion": None, "review_verdict": None}
ANEW = " Загружать в Zephyr нечего. Скажите агенту начать новый прогон"


@pytest.mark.parametrize(("counts", "stops", "said", "page"), [
    (OPEN, {}, "Набор ещё не проверен ревью: загружать в Zephyr пока нечего.", "набор ещё не проверен."),
    (OPEN, {"rework": True}, "Ревью вернуло часть кейсов, идёт доработка: загружать в Zephyr пока нечего.", "идёт доработка."),
    (OPEN, {"left": "2026-12-23T10:00:00Z"}, f"**Прогон оставлен до ревью: набор не проверен.**{ANEW}.", "набор не проверен."),
    (NO_VERDICT, {"reason_code": "REVIEW_UNUSABLE"}, f"**Прогон закрыт, а ревью не закончилось: набор не проверен.**{ANEW}.", "набор не проверен."),
    (NO_VERDICT, {"reason_code": "REVIEW_CONTEXT_LIMIT", "window_closed": True},
     "**Прогон закрыт: ревью не поместилось в окно модели, набор не проверен.** Загружать в Zephyr нечего. Начните новый прогон по разделам документа.", "набор не проверен."),
    (CLOSED, {"reason_code": "INDEPENDENCE_UNVERIFIED"},
     f"**Набор не принят: ревьюер его одобрил, но не подтверждено, что он работал в свежей сессии.**{ANEW}; если согласны на ревью в той же сессии, скажите и это.", "набор не принят."),
    (CLOSED, {"reason_code": "REWORK"}, "Набор не принят ревью: загружать в Zephyr нечего.", "набор не принят."),
], ids=["open", "rework", "left", "no-verdict", "window", "same-session", "rejected"])
def test_a_run_without_a_set_says_yet_only_where_it_goes_on(counts: dict, stops: dict, said: str, page: str) -> None:
    assert no_set_lines({"counts": counts, "stops": stops}) == (said, f"Страницы приёмки нет: {page}")


@pytest.mark.parametrize("reason", ["BASELINE_DRIFT", "SKILLSRC_DRIFT", "BASELINE_INCOMPLETE"])
@pytest.mark.parametrize("acceptance", [WHOLE, PART], ids=["whole", "in-part"])
def test_a_run_closed_over_changed_files_is_not_accepted_and_says_why(acceptance: dict, reason: str) -> None:
    report = {"policy_profile": MODE_B, "acceptance": acceptance, "counts": RAN, "stops": {"reason_code": reason}, "execution_stats": STATS}
    why = "Прогон не принят: файлы проекта или среда сборки изменились до его закрытия, начните новый прогон."
    assert (run_outcome.run_state(report), run_outcome.tests_clause(report), ask(report, "R")) == ("not_accepted", f"Автотесты: прошли 57 из 57 методов. {why}", f"{why} Отчёт: R.")


def test_the_words_of_a_changed_project_give_way_to_a_result_that_is_not_shown() -> None:
    report = {"policy_profile": MODE_B, "acceptance": WHOLE, "counts": RAN, "stops": {"reason_code": "BASELINE_DRIFT"}, "moved_run": {"changed": 2, "ran": True}}
    assert ask(report, "R") == ELSEWHERE


@pytest.mark.parametrize(("counts", "reason", "stats", "said"), [
    ({"execution": "UNKNOWN"}, "EXECUTION_UNKNOWN", {"total": 10, "passed": 7, "skipped": 3}, "Кейсы приняты, результат автотестов не определён: пропущено 3 из 10"),
    ({"execution": "UNKNOWN"}, "EXECUTION_UNKNOWN", {"total": 10, "passed": 8, "skipped": 0, "flaky": 2}, "Кейсы приняты, результат автотестов не определён: нестабильных 2 из 10"),
    ({"execution": "UNKNOWN"}, "EXECUTION_UNKNOWN", {"total": 10, "passed": 7, "skipped": 1, "flaky": 2}, "Кейсы приняты, результат автотестов не определён: нестабильных 2 и пропущено 1 из 10"),
    ({"execution": "NOT_APPLICABLE"}, "MATERIALIZATION_INCOMPLETE", None, "Кейсы приняты, автотесты не запускались"),
], ids=["skipped", "flaky", "both", "written-in-part"])
def test_a_result_that_was_received_or_never_asked_is_not_said_to_be_missing(counts: dict, reason: str, stats: dict | None, said: str) -> None:
    report = {"policy_profile": MODE_B, "acceptance": WHOLE, "counts": {**RAN, **counts}, "stops": {"reason_code": reason}, "execution_stats": stats}
    assert ask(report, "R") == f"{said}. Отчёт: R."


@pytest.mark.parametrize(("facts", "said"), [
    ({"policy_profile": CASES_ONLY, "acceptance": PART, "counts": CLOSED}, "Набор принят частично: 60 из 62 кейсов, но файла для Zephyr в прогоне нет"),
    ({"policy_profile": MODE_B, "acceptance": WHOLE, "counts": {**RAN, "execution": "FAIL"}, "execution_stats": FELL}, "Кейсы приняты, автотесты: упали 13 из 57, но файла для Zephyr в прогоне нет"),
    ({"policy_profile": CASES_ONLY, "acceptance": BACK, "counts": CLOSED}, "Набор не принят ревью"),
], ids=["in-part", "tests-fell", "sent-back"])
def test_the_last_words_say_that_the_file_is_gone(facts: dict, said: str) -> None:
    assert ask({"stops": {}, **facts, "zephyr_gone": {"csv": "x.csv"}}, "R") == f"{said}. Отчёт: R."
