"""Words a person reads after the first live runs (24.12): one test a behaviour."""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import collection_file, doctor, pack_registry, pult, run_report, scan_plan

ROOT = Path(__file__).resolve().parents[1]


def _text(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def test_skill_keeps_the_verdict_word_and_incoming_paths_from_the_person() -> None:
    skill = _text("skills/orchestrate/SKILL.md")
    assert "say to the human nothing of the reviewer's verdict word" in skill and "no path of `incoming/`" in skill
    assert "implemented_unverified" not in skill


def test_doctor_of_cases_only_says_nothing_of_qualification(monkeypatch) -> None:
    manifest = {"qualification": {"state": "implemented_unverified", "ready_tuple": None}, "digest": "sha256:" + "0" * 64}
    monkeypatch.setattr(pack_registry, "verify_pack", lambda root: ("cases-only", manifest))
    assert "qualification" not in doctor.inspect_environment(ROOT)


def test_files_line_says_the_numbers_when_variants_share_them() -> None:
    said = {"TC-": {"TC-1": "ТК-1 (вариант 1)", "TC-2": "ТК-1 (вариант 2)", "TC-3": "ТК-2"}}
    line = run_report._zephyr_bullets({"said": said}, {"accepted": 3, "files": {"csv": "published/a.csv"}})[0]
    assert "(3 кейса; на странице приёмки это ТК-1…ТК-2: у части кейсов — варианты)" in line


@pytest.mark.parametrize(("state", "said"), [("applied", True), ("ignored", False), ("lost", False)])
def test_other_csv_are_named_as_not_to_load_only_where_a_choice_is_applied(state: str, said: bool) -> None:
    report = {"zephyr_file": {"state": "none", "filled": True, "file": "published/a.csv", "choice": {"state": state, "words": "Слова выбора.", "kept": 2}}}
    lines = run_report._zephyr_bullets(report, {"accepted": 3})
    assert ("- CSV без слова «выбор» в имени не грузите: в них набор без вашего выбора." in lines) is said, lines


def test_review_note_names_up_to_three_cases_by_title() -> None:
    titles = {"TC-1": "Вход", "TC-2": "Выход", "TC-3": "А", "TC-4": "Б"}
    assert run_report._cases_named(["TC-1", "TC-2", "REQ-1"], titles) == "TC-1 «Вход», TC-2 «Выход», REQ-1"
    assert run_report._cases_named(["TC-1", "TC-2", "TC-3", "TC-4"], titles) == "TC-1, TC-2, TC-3, TC-4"


def test_questions_say_operations_and_expectations_in_words() -> None:
    said = {"CAP-": {"CAP-B1-search_owners": "«search_owners»"}, "EXP-": {"EXP-B1-061-02-1": "ТК-61"}}
    text = run_report._with_main_questions("# Вопросы аналитику\n\nУ CAP-B1-search_owners и EXP-B1-061-02-1.\n", {"said": said})
    assert "У «search_owners» и ТК-61." in text


def test_questions_say_that_their_numbers_are_not_the_document_points() -> None:
    facts = {"said": {"TC-": {}}, "data": {"requirements": [{"plain": True, "code": "3"}]}, "summary": {}}
    assert "а не номера пунктов документа" in run_report._with_main_questions("# Вопросы аналитику\n\nтекст\n", facts)


def test_rewrite_words_of_a_retold_document() -> None:
    assert run_report.rewrite_words(1, 4) == ("Если впишете ответы в документ, большую часть кейсов придётся писать заново, "
                                              "через файл ответов otvety.md — столько же.")
    assert run_report.rewrite_words(4, 4) is None


def test_ready_promises_cleanup_only_where_the_system_deletes() -> None:
    assert "если в системе есть удаление" in scan_plan.SHARED_ROWS[True][0]


def test_ready_says_the_files_left_out_in_words() -> None:
    said = scan_plan.left_out_words({"CONTEXT_NOT_CODE": {"files": 2, "bytes": 5}, "CONTEXT_TOO_LARGE": {"files": 1, "bytes": 9}})
    assert said == "не код — 2 (5 Б), слишком крупные — 1 (9 Б)"


def test_quickstart_check_step_promises_no_cases() -> None:
    assert "## Только проверить готовность — секунды, кейсы не пишутся" in _text("QUICKSTART.md")


def test_no_divergence_claim_for_a_defect_run_is_dropped() -> None:
    assert pult.code_line_shown("Расхождений не найдено.", {"defect": ["x"]}, []) == ""
    assert pult.code_line_shown("Расходится.", {"defect": ["x"]}, ["1"]) == "Расходится."


def test_counts_of_the_report_carry_no_codes() -> None:
    assert "(SREQ)" not in _text("tools/run_report.py")


def test_triage_role_names_no_slot_its_input_has_not() -> None:
    assert "answer_slot" not in _text("skills/autotest-reviewer/modes/triage.md")


def test_defect_mode_asks_only_where_the_run_waits() -> None:
    assert "Where the run waits at the pause, it is a question" in _text("skills/orchestrate/references/mode-b.md")


def test_autotest_role_says_how_an_in_process_test_calls() -> None:
    role = _text("skills/tc-to-autotest/SKILL.md")
    assert "In-process: no `BASE_URL`; `Authorization` as the code reads it" in role


def test_postman_lines_say_vy() -> None:
    found = {"file": "a.postman.json", "requests": 1, "steps": 2, "scheme": True, "deletes": 0, "ready_deletes": 0, "delete_cases": [], "chosen": None}
    said = " ".join(collection_file.lines(found))
    assert "Импортируйте" in said and "Запускайте" in said and not any(word in said for word in ("впиши ", "сделай их", "Удали "))


def test_added_line_counts_the_cases_without_declension() -> None:
    added = {"from": "0" * 32, "labels": ["ТК-9"], "added": ["TC-9"], "kept": 181, "review": "р", "closes": {}}
    assert "Прежние кейсы прогона 00000000 (181) взяты как есть." in "\n".join(run_report._added_lines(added, {}, []))
