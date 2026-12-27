"""V6b: the «Итог» block of the report — the outcome of the review in a line, the warning for a missed control error, the numbers and the files of a
partial acceptance, the gaps by codes (the reviewer's texts stay in the files of the set, not in a report that leaves the perimeter)."""
from __future__ import annotations

import pytest

from tools.run_report import _acceptance_lines


def _acceptance(**changes) -> dict:
    base = {"verdict_given": "ТРЕБУЕТ ДОРАБОТКИ", "outcome": "PARTIAL", "reason": None, "generated": 66, "accepted": 65, "removed": 1, "share": 20,
            "rejected_by_findings": 1, "rejected_with_group": 0,
            "coverage_gaps": [{"requirement": "CREQ-B1-001", "labels": [1], "codes": ["MISSING_STATE_CHECK"]}, {"requirement": "CREQ-B1-002", "labels": [1], "codes": ["MISSING_STATE_CHECK"]}],
            "rejected_cases": [{"case_id": "TC-B1-001", "label": 1, "with_group": False, "codes": ["MISSING_STATE_CHECK"]}],
            "files": {"csv": "published/TCDOC-x.r2.zephyr-scale.csv", "set": "published/TCDOC-x.r2.html, .md", "rejected": "published/TCDOC-x.r2.REJECTED-CASES.html, .md"}}
    return base | changes


def _lines(acceptance: dict | None, canaries: dict | None = None, isolation: str = "verified") -> str:
    from tools.run_report import _acceptance_lines

    return "\n".join(_acceptance_lines({"acceptance": acceptance, "review_canaries": canaries, "reviewer_isolation_state": isolation, "counts": {"completion": "COMPLETE"}}))


def test_a_partial_acceptance_says_so_with_the_numbers_the_files_and_the_gaps() -> None:
    text = _lines(_acceptance(), {"status": "ALL_CAUGHT", "seeded": 3, "caught": 3})
    assert text.startswith("## Итог\n\n**ПРИНЯТ ЧАСТИЧНО: 65 из 66 кейсов.** 1 кейс не дорабатывался.\n\n| | Кейсов |\n|---|---|\n| Сгенерировано | 66 |\n"
                           "| Принято в первом круге ревью | 65 |\n| Не принято (вынесено отдельно) | 1 |\n")
    assert "Ревью: в свежем контексте (заявил агент), 1 круг: весь набор." in text and "Внимание" not in text
    assert "Пробелы покрытия: 2 требования остались без принятого кейса" in text
    assert "- Набор для импорта в Zephyr: published/TCDOC-x.r2.zephyr-scale.csv (65 кейсов)" in text and "- Не принятые кейсы — не импортировать: published/TCDOC-x.r2.REJECTED-CASES.html, .md" in text
    assert "| CREQ-B1-001 | Его покрывали только отклонённые кейсы: ТК-1 | MISSING\\_STATE\\_CHECK (текст — в файле набора) |" in text


def test_a_gap_is_named_by_the_number_of_the_document_or_by_the_first_words_of_the_requirement() -> None:
    said = {"CREQ-": {"CREQ-B1-001": "4.3.4", "CREQ-B1-002": "№ 7"}}
    rows = [{"code": "7", "plain": True, "name": "", "lead": "Система хранит историю | заказов " + "и ещё слова " * 20}, {"code": "4.3.4", "name": "", "lead": "Поиск"}]
    report = {"acceptance": _acceptance(), "counts": {"completion": "COMPLETE"}, "page": {"facts": {"said": said, "data": {"requirements": rows}}}}
    text = "\n".join(_acceptance_lines(report))
    assert "| 4.3.4 | Его покрывали" in text and "| № 7 «Система хранит историю \\| заказов" in text and "CREQ-" not in text
    assert max(map(len, text[text.index("## Пробелы покрытия"):].splitlines())) < 260


@pytest.mark.parametrize("title, cell", [("Код 201 | 202", "Код 201 \\| 202"), ("Вывод <username>", "Вывод \\<username\\>"), ("Найти владельца по фамилии", "Найти владельца по фамилии"),
                                         ("Ответ `a|b` при ошибке", "Ответ `a\\|b` при ошибке")], ids=["a bar", "a tag", "ordinary words", "code"])
def test_the_title_of_a_case_stays_in_its_cell_of_the_gaps(title: str, cell: str) -> None:
    gap = {"requirement": "CREQ-B1-001", "labels": [3], "titles": {"ТК-3": title}, "codes": []}
    [row] = [line for line in _lines(_acceptance(coverage_gaps=[gap])).splitlines() if line.startswith("| CREQ-B1-001 |")]
    assert row == f"| CREQ-B1-001 | Его покрывали только отклонённые кейсы: ТК-3 «{cell}» | — |"


def test_the_number_of_cases_that_were_not_reworked_is_declined() -> None:
    assert "2 кейса не дорабатывались." in _lines(_acceptance(removed=2, accepted=64))
    assert "5 кейсов не дорабатывались." in _lines(_acceptance(removed=5, accepted=61))


def test_a_missed_control_error_is_a_warning_under_the_line_of_the_outcome() -> None:
    text = _lines(_acceptance(), {"status": "WEAK", "seeded": 3, "caught": 2})
    assert ("**ПРИНЯТ ЧАСТИЧНО: 65 из 66 кейсов.** 1 кейс не дорабатывался.\n\n> **Внимание: ревьюер пропустил 1 из 3 контрольных ошибок**, которые код подложил "
            "для проверки его внимательности.\n> Ревью могло пропустить и настоящие ошибки — просмотрите принятые кейсы внимательнее перед импортом.\n") in text
    assert "пропустил 3 из 3" in _lines(_acceptance(), {"status": "UNRELIABLE", "seeded": 3, "caught": 0})


def test_the_other_outcomes_are_a_line_each() -> None:
    whole = _acceptance(outcome="ACCEPTED_WHOLE", accepted=66, removed=0, verdict_given="ПРИНЯТО")
    assert _lines(whole) == "## Итог\n\n**ПРИНЯТ: 66 из 66 кейсов.**\n"
    assert _lines(_acceptance(outcome="REWORK", reason="NO_CASES", accepted=0, files={})) == "## Итог\n\n**ТРЕБУЕТ ДОРАБОТКИ:** замечание ревьюера относится ко всему набору.\n"
    over = _lines(_acceptance(outcome="REWORK", reason="OVER_SHARE", accepted=0, removed=14))
    assert "**ТРЕБУЕТ ДОРАБОТКИ:** отклонено 14 из 66 кейсов — больше допустимого (20 %)." in over and "Файлы для работы" not in over


def test_a_partial_set_over_the_limit_after_the_rework_carries_the_warning() -> None:
    warning = "Не вошло больше допустимого: 14 из 66 (предел 20 %) — принятые кейсы просмотрите внимательнее перед импортом."
    assert warning in _lines(_acceptance(removed=14, accepted=52, share=50, share_set=20))
    assert "Не вошло больше допустимого" not in _lines(_acceptance(removed=13, accepted=53, share=50, share_set=20))


def test_a_review_in_the_same_session_is_named_so_and_a_run_without_an_answer_has_no_block() -> None:
    assert "Ревью: в той же сессии (SELF), 1 круг: весь набор." in _lines(_acceptance(), isolation="independence_unverified")
    assert _lines(None) == ""


def test_no_gap_line_says_there_is_none() -> None:
    text = _lines(_acceptance(coverage_gaps=[]))
    assert "У каждого требования остался принятый кейс; какие проверки ушли с отклонёнными" in text and "## Пробелы покрытия" not in text


@pytest.mark.parametrize("accepted, words", [(1, "1 кейс"), (2, "2 кейса"), (5, "5 кейсов"), (11, "11 кейсов"), (21, "21 кейс"), (54, "54 кейса")])
def test_the_number_of_cases_of_the_import_file_is_declined_as_in_the_line_of_the_outcome(accepted: int, words: str) -> None:
    assert f"- Набор для импорта в Zephyr: published/TCDOC-x.r2.zephyr-scale.csv ({words})" in _lines(_acceptance(accepted=accepted, generated=accepted + 1))


def _first_line(execution: str | None, accepted: bool | None, stats: dict | None, quarantine: int = 0, automation: bool = True) -> str:
    from tools.run_report import _acceptance_lines

    report = {"acceptance": _acceptance(outcome="ACCEPTED_WHOLE", accepted=76, generated=76, removed=0), "review_canaries": None, "reviewer_isolation_state": "verified",
              "counts": {"automation": automation, "execution": execution, "accepted": accepted, "completion": "COMPLETE"}, "execution_stats": stats, "quarantine": [{}] * quarantine}
    return _acceptance_lines(report)[2]


def test_a_failed_run_of_the_tests_is_not_called_accepted_in_the_first_line() -> None:
    line = _first_line("FAIL", False, {"total": 75, "passed": 57, "failed": 18, "errors": 0}, quarantine=18)
    assert line == "**Кейсы: принято 76 из 76. Автотесты: упали 18 из 75 методов. Прогон не принят из-за упавших автотестов; на принятые кейсы это не влияет.**"


def test_a_run_with_findings_says_the_build_is_red_and_how_to_leave_them_out_and_where_the_list_is() -> None:
    report = {"acceptance": _acceptance(outcome="ACCEPTED_WHOLE", accepted=76, generated=76, removed=0), "review_canaries": None, "reviewer_isolation_state": "verified",
              "counts": {"automation": True, "execution": "FAIL", "accepted": False}, "execution_stats": {"total": 75, "passed": 57, "failed": 18, "errors": 0}, "quarantine": [{}] * 18}
    text = "\n".join(_acceptance_lines(report))
    assert "Находки: тесты упали при запуске" in text and "«Находки»" in text and "сборка проекта красная" in text, text
    assert "-DexcludedGroups=test-skills-finding" in text and "--deselect" in text and "ключа командной строки нет" in text and "markers" not in text, text
    assert "Находки:" not in "\n".join(_acceptance_lines({**report, "quarantine": []}))


def test_a_green_run_of_the_tests_is_accepted_in_the_first_line() -> None:
    assert _first_line("PASS", True, {"total": 75, "passed": 75, "failed": 0, "errors": 0}) == "**Кейсы: принято 76 из 76. Автотесты: прошли 75 из 75 методов. Прогон принят.**"


@pytest.mark.parametrize("total, words", [(1, "из 1 метода"), (2, "из 2 методов"), (5, "из 5 методов"), (11, "из 11 методов"), (21, "из 21 метода"), (57, "из 57 методов")])
def test_the_unit_of_the_tests_in_the_first_line_is_declined_after_from(total: int, words: str) -> None:
    assert f"упали 1 {words}." in _first_line("FAIL", False, {"total": total, "passed": total - 1, "failed": 1, "errors": 0}, quarantine=1)


def test_a_set_accepted_in_part_names_the_unit_of_the_tests_too() -> None:
    report = {"acceptance": _acceptance(), "review_canaries": None, "reviewer_isolation_state": "verified", "quarantine": [],
              "counts": {"automation": True, "execution": "PASS", "accepted": False}, "execution_stats": {"total": 57, "passed": 57, "failed": 0, "errors": 0}}
    text = "\n".join(_acceptance_lines(report))
    assert "Автотесты: прошли 57 из 57 методов." in text and "Прогон не принят" not in text  # «ПРИНЯТ ЧАСТИЧНО» of the same line says it


def test_a_run_closed_before_the_tests_says_the_tests_did_not_run() -> None:
    assert _first_line(None, False, None) == "**Кейсы: принято 76 из 76. Автотесты: запуск не выполнен. Прогон не принят.**"


def test_a_run_closed_without_reports_does_not_read_as_no_test_failed() -> None:
    """The close of `ingest --no-reports` gives the run UNKNOWN with the numbers all zeros: «упали 0 из 0» would read as «none failed»."""
    line = _first_line("UNKNOWN", False, {"total": 0, "passed": 0, "failed": 0, "errors": 0, "skipped": 0})
    assert line == "**Кейсы: принято 76 из 76. Автотесты: результаты запуска не получены. Прогон не принят.**"


def test_tests_that_did_not_start_are_said_so_in_the_first_line() -> None:
    assert _first_line("NOT_RUNNABLE", False, None) == "**Кейсы: принято 76 из 76. Автотесты: тесты не запустились (сборка или окружение). Прогон не принят.**"


def test_a_run_of_the_cases_only_keeps_its_first_line() -> None:
    assert _first_line(None, True, None, automation=False) == "**ПРИНЯТ: 76 из 76 кейсов.**"


_NOT_WRITTEN = {"AUTOMATION_NOT_MATERIALIZABLE": " (принятую автоматизацию нельзя записать в проект)", "AUTOMATION_REJECTED": " (автоматизация отклонена ревью)", "AUTOMATION_BLOCKED": " (автоматизация заблокирована)",
                "STAGE_RETRY_EXHAUSTED": " (стадия автоматизации исчерпала единственный повтор)", None: ""}


@pytest.mark.parametrize("code", list(_NOT_WRITTEN))
def test_a_run_that_expected_tests_and_is_not_accepted_says_the_tests_are_not_in_the_project_and_why(code: str | None) -> None:
    from tools.run_report import _acceptance_lines

    report = {"acceptance": _acceptance(outcome="ACCEPTED_WHOLE", accepted=74, generated=74, removed=0), "review_canaries": None, "reviewer_isolation_state": "verified", "policy_profile": "local-pilot-v1",
              "counts": {"automation": False, "execution": "NOT_APPLICABLE", "accepted": False}, "stops": {"reason_code": code}}
    assert _acceptance_lines(report)[2] == f"**Кейсы: принято 74 из 74. Автотесты: в проект не записаны{_NOT_WRITTEN[code]}. Прогон не принят.**"


@pytest.mark.parametrize("code", ["STAGE_RETRY_EXHAUSTED", None])
def test_a_run_of_the_cases_only_keeps_its_first_line_whatever_stopped_it(code: str | None) -> None:
    from tools.run_report import _acceptance_lines

    report = {"acceptance": _acceptance(outcome="ACCEPTED_WHOLE", accepted=74, generated=74, removed=0), "review_canaries": None, "reviewer_isolation_state": "verified", "policy_profile": "cases-only-v1",
              "counts": {"automation": False, "execution": "NOT_APPLICABLE", "accepted": False, "completion": "COMPLETE"}, "stops": {"reason_code": code}}
    assert _acceptance_lines(report)[2] == "**ПРИНЯТ: 74 из 74 кейсов.**"


def test_an_accepted_run_of_mode_b_keeps_its_first_line() -> None:
    from tools.run_report import _acceptance_lines

    report = {"acceptance": _acceptance(outcome="ACCEPTED_WHOLE", accepted=74, generated=74, removed=0), "review_canaries": None, "reviewer_isolation_state": "verified", "policy_profile": "local-pilot-v1",
              "counts": {"automation": True, "execution": "PASS", "accepted": True}, "execution_stats": {"total": 5, "passed": 5, "failed": 0, "errors": 0}}
    assert _acceptance_lines(report)[2] == "**Кейсы: принято 74 из 74. Автотесты: прошли 5 из 5 методов. Прогон принят.**"


@pytest.mark.parametrize(("profile", "counts"), [("local-pilot-v1", {"automation": False, "execution": None, "accepted": None}), ("cases-only-v1", {"automation": False, "execution": None, "accepted": None}), (None, {})],
                         ids=["mode-b", "cases-only", "no-profile"])
def test_a_run_that_is_still_open_says_it_is_not_finished_in_the_first_line(profile: str | None, counts: dict) -> None:
    from tools.run_report import _acceptance_lines

    report = {"acceptance": _acceptance(outcome="ACCEPTED_WHOLE", accepted=74, generated=74, removed=0), "review_canaries": None, "reviewer_isolation_state": "verified", "policy_profile": profile,
              "counts": counts, "stops": {"reason_code": None}}
    assert _acceptance_lines(report)[2] == "**Прогон не завершён. Кейсы: принято 74 из 74.**"


def test_a_closed_run_of_the_cases_only_keeps_its_accepted_first_line() -> None:
    from tools.run_report import _acceptance_lines

    report = {"acceptance": _acceptance(outcome="ACCEPTED_WHOLE", accepted=74, generated=74, removed=0), "review_canaries": None, "reviewer_isolation_state": "verified", "policy_profile": "cases-only-v1",
              "counts": {"automation": False, "execution": "NOT_APPLICABLE", "accepted": True, "completion": "COMPLETE"}}
    assert _acceptance_lines(report)[2] == "**ПРИНЯТ: 74 из 74 кейсов.**"


def test_tests_that_were_written_but_not_run_keep_the_phrase_of_the_run_not_made() -> None:
    from tools.run_report import _acceptance_lines

    report = {"acceptance": _acceptance(outcome="ACCEPTED_WHOLE", accepted=74, generated=74, removed=0), "review_canaries": None, "reviewer_isolation_state": "verified", "policy_profile": "local-pilot-v1",
              "counts": {"automation": True, "execution": "NOT_APPLICABLE", "accepted": False}, "stops": {"reason_code": "MATERIALIZATION_INCOMPLETE"}}
    assert _acceptance_lines(report)[2] == "**Кейсы: принято 74 из 74. Автотесты: запуск не выполнен. Прогон не принят.**"


def test_a_partial_acceptance_of_a_run_that_is_still_open_starts_with_not_finished_and_keeps_the_rest() -> None:
    from tools.run_report import _acceptance_lines

    report = {"acceptance": _acceptance(), "review_canaries": None, "reviewer_isolation_state": "verified", "counts": {}}
    closed = _acceptance_lines({**report, "counts": {"completion": "COMPLETE"}})
    opened = _acceptance_lines(report)
    assert opened[2] == "**Прогон не завершён. Кейсы: принято 65 из 66.** 1 кейс не дорабатывался."
    assert closed[2] == "**ПРИНЯТ ЧАСТИЧНО: 65 из 66 кейсов.** 1 кейс не дорабатывался." and opened[3:] == closed[3:]


def test_the_rejection_of_a_run_that_is_still_open_keeps_its_line() -> None:
    from tools.run_report import _acceptance_lines

    report = {"acceptance": _acceptance(outcome="REWORK", reason="NO_CASES", accepted=0), "review_canaries": None, "reviewer_isolation_state": "verified", "counts": {}}
    assert _acceptance_lines(report)[2].startswith("**ТРЕБУЕТ ДОРАБОТКИ:**")
