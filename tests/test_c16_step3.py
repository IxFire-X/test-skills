"""v0.10, C16, step 3: what the human reads of a repeat — first what to do in Zephyr, then what the package did.  Requirements are called by the number their document
gives them, never by the id of the package; the cases of the earlier set by their number there, with its file named; a second CSV holds only what was written anew.
The commands: ``test_c16_step3_flow.py``."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

import pytest

from tests.helpers_canon import canonical_fixture
from tests.test_carry import _document
from tests.test_verdict_per_case import _cross
from tools import carry, run_facts, run_report

FILE = "TCDOC-d.r2.zephyr-scale.csv"
NEW_FILE = "TCDOC-d.r2.zephyr-scale.новые-1.csv"
BEFORE_FILE = "TCDOC-d.r2.zephyr-scale.только-новые-1.csv"  # as a run made before v0.11 has it


def _facts(**more: Any) -> dict[str, Any]:
    """What the report knows of a repeat that carried 2 of 3 cases and wrote one anew."""
    return {"carried": 2, "cases": 3, "run_id": "a" * 32, "models": "m", "affected": ["SREQ-0002"], "anew": ["TC-B1-0002"], "anew_labels": ["ТК-2"], "previous_file": "TCDOC-d.r1.html",
            "csv_file": FILE, "csv_cases": 3, "new_file": NEW_FILE, "new_cases": 1, "changed": ["P03"], "previous_day": "17.12.2026", **more}


def _text(lines: list[str]) -> str:
    return "\n".join(lines)


# ---- the words of a requirement and of a list ------------------------------------------------------------------------------------------------

def test_a_requirement_is_called_by_the_number_its_document_gives_it() -> None:
    assert carry.requirement_label({"text": "P03. Список пуст", "provenance": ["docs/a.md:47"]}) == "P03"
    assert carry.requirement_label({"text": "FR-12.4. Список пуст", "provenance": ["docs/a.md:47"]}) == "FR-12.4"


def test_a_requirement_without_a_number_is_called_by_its_line() -> None:
    assert carry.requirement_label({"text": "Список пуст", "provenance": ["docs/a.md:47 — список"]}) == "строка 47"


@pytest.mark.parametrize("text", ["- **FR-12.4** Список пуст", "* **FR-12.4**: Список пуст", "## FR-12.4 Список пуст", "> FR-12.4. Список пуст", "> - **FR-12.4.** Список пуст"])
def test_a_number_under_the_marking_of_markdown_is_the_number(text: str) -> None:
    assert carry.requirement_label({"text": text, "provenance": ["docs/a.md:47"]}) == "FR-12.4"


def test_a_line_of_one_of_several_documents_names_the_document() -> None:
    assert carry.requirement_label({"text": "Список пуст", "provenance": ["docs/a.md:47"]}, documents=2) == "строка 47 (a.md)"


def test_a_list_is_cut_at_ten_and_the_rest_is_counted() -> None:
    assert carry.said_list(["a", "b", "c"], 2) == "a, b и ещё 1" and carry.said_list(["a", "b"], 2) == "a, b"


def test_numbers_of_cases_are_ranges_and_cut_at_forty() -> None:
    assert carry.case_numbers_said(["ТК-1", "ТК-2", "ТК-3", "ТК-7"]) == "ТК-1…3, ТК-7"
    assert carry.case_numbers_said([f"ТК-{number}" for number in range(1, 91, 2)]).endswith(" и ещё 5")


# ---- the cases of the earlier set that do not stand ----------------------------------------------------------------------------------------

def test_a_case_of_a_requirement_that_is_gone_is_gone_the_others_are_replaced() -> None:
    assert carry.old_cases_left(_cross(), {"TC-1", "TC-4"}, {"SREQ-0004"}) == (["TC-5"], ["TC-2", "TC-3"])


def test_a_case_of_a_removed_requirement_that_checks_another_one_too_is_replaced() -> None:
    assert carry.old_cases_left(_cross(), {"TC-1", "TC-4", "TC-5"}, {"SREQ-0002"}) == (["TC-2"], ["TC-3"])


def test_nothing_is_left_of_a_set_every_case_of_which_stands() -> None:
    assert carry.old_cases_left(_document(["а"], [(1,)]), {"TC-1"}, set()) == ([], [])


# ---- of those that are replaced: written again, checked a removed one too, or just not there -------------------------------------------------------

def _split(standing: set[str], removed: set[str], carried: set[str], unsure: set[str] = frozenset()) -> tuple[list[str], list[str], list[str]]:
    """``(replaced, with_removed, absent)`` of the cases of ``_cross()`` (TC-1: the first requirement, TC-2: the second, TC-3: both, TC-4: the third, TC-5: the fourth);
    *carried*: the requirements of the earlier set that the new run carried, *removed* those known to be gone, *unsure* those of which one of two is."""
    source = _cross()
    _gone, left = carry.old_cases_left(source, standing, removed)
    return carry.split_left(source, left, removed, carried, unsure)


def test_a_case_of_a_requirement_written_again_is_replaced() -> None:
    assert _split({"TC-1", "TC-4", "TC-5"}, set(), {"SREQ-0001", "SREQ-0003", "SREQ-0004"}) == (["TC-2", "TC-3"], [], [])


def test_a_case_that_checked_a_removed_requirement_and_one_that_stays_has_nothing_in_its_place() -> None:
    assert _split({"TC-1", "TC-4", "TC-5"}, {"SREQ-0002"}, {"SREQ-0001", "SREQ-0003", "SREQ-0004"}) == ([], ["TC-3"], [])


def test_a_case_that_checked_a_removed_requirement_and_one_written_again_is_replaced() -> None:
    assert _split({"TC-4", "TC-5"}, {"SREQ-0002"}, {"SREQ-0003", "SREQ-0004"}) == (["TC-1", "TC-3"], [], [])


def test_a_case_that_is_left_out_of_a_requirement_that_stays_is_only_absent() -> None:
    assert _split({"TC-2", "TC-3", "TC-4", "TC-5"}, set(), {"SREQ-0001", "SREQ-0002", "SREQ-0003", "SREQ-0004"}) == ([], [], ["TC-1"])


def test_a_case_of_a_removed_requirement_and_one_of_which_one_is_gone_is_only_absent() -> None:
    """TC-3 checks the first requirement (removed) and the second (one of two is gone): the code cannot say that the case checked a requirement that is gone."""
    assert _split({"TC-4", "TC-5"}, {"SREQ-0001"}, {"SREQ-0003", "SREQ-0004"}, unsure={"SREQ-0002"}) == ([], [], ["TC-2", "TC-3"])


def test_a_requirement_of_which_one_is_gone_and_which_is_not_known_leaves_its_cases_only_absent() -> None:
    assert _split({"TC-1", "TC-4", "TC-5"}, set(), {"SREQ-0001", "SREQ-0003", "SREQ-0004"}, unsure={"SREQ-0002"}) == ([], [], ["TC-2", "TC-3"])


def _recorded(*, removed: tuple[str, ...] = (), among: tuple[str, ...] = (), carried: tuple[str, ...]) -> dict[str, Any]:
    """What the receipt ``carried-cases`` of a repeat records of the requirements of ``_cross()``: those carried (``carried_from``), those removed, those of which one of several is."""
    return {"removed": [{"id": name, "text": "x"} for name in removed], **({"removed_among": [{"count": 1, "of": [{"id": name, "text": "x"} for name in among]}]} if among else {}),
            "batches": [{"requirements": [{"source_requirement_id": f"N{number}", "carried_from": name, "print": "p"} for number, name in enumerate(carried)]}]}


def test_the_receipt_of_a_repeat_sorts_the_cases_that_do_not_stand_into_four_kinds() -> None:
    """TC-1 is the only case standing; TC-2: the second requirement (removed), TC-3: the first and the second, TC-4: the third (changed), TC-5: the fourth (carried; its case was cut)."""
    recorded = _recorded(removed=("SREQ-0002",), carried=("SREQ-0001", "SREQ-0004"))
    assert carry.earlier_split(_cross(), recorded, {"TC-1"}) == {"gone": ["TC-2"], "replaced": ["TC-4"], "with_removed": ["TC-3"], "absent": ["TC-5"]}


def test_the_cases_of_a_requirement_out_of_the_scope_are_apart_and_stay_in_force() -> None:
    recorded = {**_recorded(carried=("SREQ-0001", "SREQ-0004")), "outside": [{"id": "SREQ-0002", "text": "x"}]}
    assert carry.earlier_split(_cross(), recorded, {"TC-1"}) == {"gone": [], "replaced": ["TC-4"], "with_removed": [], "absent": ["TC-5"], "outside": ["TC-2", "TC-3"]}


def test_the_report_leaves_the_cases_out_of_the_scope_in_zephyr() -> None:
    lines = run_report._zephyr_lines(_facts(gone=None, replaced=None, outside=["п. 3.1", "п. 3.4"], outside_cases=["ТК-5 «Вход»"]))
    assert "- Вне охвата этого прогона: п. 3.1, п. 3.4. Кейсы прошлого набора по ним (ТК-5 «Вход») остаются в силе, в архив их не убирайте." in lines, lines
    assert not any("Уберите в архив" in line for line in lines), lines


def test_the_receipt_names_the_requirements_of_which_one_of_several_is_gone() -> None:
    recorded = _recorded(among=("SREQ-0002", "SREQ-0003"), carried=("SREQ-0001", "SREQ-0004"))
    assert carry.earlier_split(_cross(), recorded, {"TC-1", "TC-5"}) == {"gone": [], "replaced": [], "with_removed": [], "absent": ["TC-2", "TC-3", "TC-4"]}


# ---- what to do in Zephyr, first --------------------------------------------------------------------------------------------------------------

def test_the_section_of_zephyr_says_which_file_to_load_where_the_earlier_set_is_there_and_where_it_is_not() -> None:
    lines = run_report._zephyr_lines(_facts())
    assert lines[:2] == ["## Что делать в Zephyr", ""]
    assert f"- Набор прошлого прогона (aaaaaaaa, 17.12.2026) уже загружен — загрузите только новое: {NEW_FILE} (1 кейс)." in lines  # the earlier set by its run and day: the name of its file is the name of this one
    assert f"- Не загружали — загрузите весь набор этого прогона: {FILE} (3 кейса). Оба файла сразу не грузите: будут дубли." in lines


def test_the_two_sets_of_one_document_and_one_revision_are_never_named_alike() -> None:
    """Live (A1): the earlier set and this one are both «…r1.zephyr-scale.csv»; the person loaded the wrong one or took all for loaded."""
    lines = run_report._zephyr_lines(_facts())
    first, second = (next(row for row in lines if row.startswith(start)) for start in ("- Набор прошлого прогона", "- Не загружали"))
    assert FILE not in first and "aaaaaaaa" in first and "17.12.2026" in first
    assert FILE in second and "aaaaaaaa" not in second and "этого прогона" in second


def test_where_the_journal_of_the_earlier_run_does_not_say_when_it_ended_the_set_is_named_by_its_run_alone() -> None:
    lines = run_report._zephyr_lines(_facts(previous_day=None))
    assert f"- Набор прошлого прогона (aaaaaaaa) уже загружен — загрузите только новое: {NEW_FILE} (1 кейс)." in lines
    assert f"- Не загружали — загрузите весь набор этого прогона: {FILE} (3 кейса). Оба файла сразу не грузите: будут дубли." in lines


def test_where_nothing_is_new_there_is_no_second_file_and_no_warning_of_two() -> None:
    text = _text(run_report._zephyr_lines(_facts(new_file=None, new_cases=0)))
    assert "- Набор прошлого прогона (aaaaaaaa, 17.12.2026) уже загружен — новых кейсов нет, загружать нечего." in text and "Оба файла" not in text and "новые" not in text


def test_the_cases_of_requirements_that_are_gone_are_for_the_archive() -> None:
    lines = run_report._zephyr_lines(_facts(gone=["ТК-5", "ТК-6", "ТК-7"]))
    assert "- Уберите в архив: ТК-5…7 прошлого набора — их требований в документе больше нет." in lines


@pytest.mark.parametrize(("facts", "line"), [
    ({"gone": ["ТК-36"]}, "- Уберите в архив: ТК-36 прошлого набора — его требования в документе больше нет."),
    ({"replaced": ["ТК-36"]}, "- Проверьте: ТК-36 прошлого набора — вместо него написаны новые. Лишний уберите в архив."),
    ({"with_removed": ["ТК-36"]}, "- Проверьте: ТК-36 прошлого набора — в новом наборе его нет: он проверял и удалённое требование. Не нужен — уберите в архив."),
    ({"absent": ["ТК-36"]}, "- Проверьте: ТК-36 прошлого набора — в новом наборе его нет. Лишний уберите в архив."),
], ids=["gone", "replaced", "with_removed", "absent"])
def test_one_case_is_said_in_the_singular(facts: dict[str, Any], line: str) -> None:
    assert line in run_report._zephyr_lines(_facts(**facts))


def test_the_cases_that_were_replaced_are_for_the_human_to_check() -> None:
    lines = run_report._zephyr_lines(_facts(replaced=["ТК-1", "ТК-3"]))
    assert "- Проверьте: ТК-1, ТК-3 прошлого набора — вместо них написаны новые. Лишние уберите в архив." in lines


def test_cases_that_checked_a_removed_requirement_too_are_not_said_to_be_replaced() -> None:
    """Live (the removal of T02): ТК-33…35 checked it together with a requirement that stays, nothing was written in their place; ТК-53 and ТК-64 were written again."""
    lines = run_report._zephyr_lines(_facts(replaced=["ТК-53", "ТК-64"], with_removed=["ТК-33", "ТК-34", "ТК-35"]))
    assert "- Проверьте: ТК-53, ТК-64 прошлого набора — вместо них написаны новые. Лишние уберите в архив." in lines
    assert "- Проверьте: ТК-33…35 прошлого набора — в новом наборе их нет: они проверяли и удалённое требование. Не нужны — уберите в архив." in lines


def test_cases_that_do_not_stand_for_no_reason_the_code_counted_are_only_said_to_be_absent() -> None:
    lines = run_report._zephyr_lines(_facts(absent=["ТК-7"]))
    assert "- Проверьте: ТК-7 прошлого набора — в новом наборе его нет. Лишний уберите в архив." in lines and "вместо" not in _text(lines)


def test_where_nothing_is_new_the_cases_that_do_not_stand_are_not_said_to_be_replaced() -> None:
    """Nothing was written anew: «вместо них написаны новые» would say what the code did not count; what is true is that the cases are not in the new set."""
    text = _text(run_report._zephyr_lines(_facts(replaced=["ТК-1", "ТК-3"], new_file=None, new_cases=0)))
    assert "- Проверьте: ТК-1, ТК-3 прошлого набора — в новом наборе их нет. Лишние уберите в архив." in text and "вместо них" not in text


def test_where_the_file_of_the_earlier_set_is_not_there_the_numbers_are_of_its_document() -> None:
    lines = run_report._zephyr_lines(_facts(replaced=["ТК-1"], previous_file=None))
    assert "Номера прошлого набора — по документу кейсов прогона aaaaaaaa. Не удаляйте кейсы: вместе с ними пропадёт история запусков." in lines
    assert "None" not in _text(lines)


def test_the_earlier_file_is_named_where_a_number_of_it_is() -> None:
    lines = run_report._zephyr_lines(_facts(replaced=["ТК-1"]))
    assert f"Номера прошлого набора — по документу кейсов прогона aaaaaaaa: .pilot-runs/{'a' * 32}/published/TCDOC-d.r1.html. Не удаляйте кейсы: вместе с ними пропадёт история запусков." in lines


def test_no_number_of_the_earlier_set_no_word_of_its_file() -> None:
    assert "TCDOC-d.r1.html" not in _text(run_report._zephyr_lines(_facts()))


def test_the_keys_of_zephyr_are_the_last_line_in_one_sentence() -> None:
    lines = run_report._zephyr_lines(_facts(gone=["ТК-5"]))
    assert lines[-2:] == ["- Нужно сохранить прежние ключи Zephyr — повторяйте по выгрузке (--cases).", ""]


@pytest.mark.parametrize("word", ["заархивируйте", "удалите", "SREQ", "TC-B"])
def test_the_section_of_zephyr_says_no_word_that_deletes_and_no_id_of_the_package(word: str) -> None:
    assert word not in _text(run_report._zephyr_lines(_facts(gone=["ТК-5"], replaced=["ТК-1"])))


def test_the_counts_of_cases_are_said_in_the_words_of_the_language() -> None:
    assert [run_report._cases(number) for number in (1, 2, 5, 11, 21, 22)] == ["1 кейс", "2 кейса", "5 кейсов", "11 кейсов", "21 кейс", "22 кейса"]


def test_cases_of_the_document_and_cases_of_the_csv_are_both_said_where_they_differ() -> None:
    assert "(3 кейса в CSV; в документе кейсов они под 2 номерами)" in _text(run_report._zephyr_lines(_facts(new_cases=3, anew_labels=["ТК-2", "ТК-3"])))


# ---- what the package did, below ----------------------------------------------------------------------------------------------------------------

def test_the_part_about_the_repeat_keeps_the_approved_line_under_a_heading_of_its_own() -> None:
    lines = run_report._repeat_lines({"carried_cases": _facts()})
    assert lines[:2] == ["## Подробнее о повторе", ""] and lines[2].startswith("- Перенесено без переписывания: 2 из 3 кейсов — их требования и строки документов")


def test_what_was_written_anew_is_named_by_the_numbers_of_the_document_and_the_requirements_by_theirs() -> None:
    assert "- Написано заново: ТК-2 (1). Изменены требования: P03." in run_report._repeat_lines({"carried_cases": _facts()})


def test_removed_requirements_are_named_in_the_same_line() -> None:
    assert "- Написано заново: ТК-2 (1). Изменены требования: P03. Удалены требования: P05." in run_report._repeat_lines({"carried_cases": _facts(removed=["P05"])})


def test_where_nothing_was_written_anew_the_line_says_so() -> None:
    assert "- Написано заново: ничего. Удалены требования: P05." in run_report._repeat_lines({"carried_cases": _facts(anew=[], anew_labels=[], changed=[], removed=["P05"])})


def test_the_requirements_are_cut_at_ten() -> None:
    lines = run_report._repeat_lines({"carried_cases": _facts(changed=[f"P{number:02d}" for number in range(1, 13)])})
    assert any(row.endswith("P10 и ещё 2.") for row in lines), lines


def test_fewer_cases_are_said_by_the_requirement_of_the_document_and_the_counts() -> None:
    lines = run_report._repeat_lines({"carried_cases": _facts(fewer=[{"requirement": "P03", "was": 6, "now": 4}], fewer_count=1)})
    assert "- Кейсов стало меньше у требований: P03 (было 6, стало 4) — проверьте, всё ли нужное покрыто." in lines


def test_the_lines_that_moved_up_or_went_are_not_in_the_part_below() -> None:
    text = _text(run_report._repeat_lines({"carried_cases": _facts()}))
    assert "CSV — весь набор" not in text and "Переписаны кейсы требований" not in text and "SREQ" not in text


def test_a_run_that_carries_nothing_has_neither_part() -> None:
    assert run_report._repeat_lines({"model_calls": []}) == []


# ---- the line of finish --------------------------------------------------------------------------------------------------------------------------

def test_finish_says_which_file_to_load_where_the_earlier_set_is_there_and_where_it_is_not() -> None:
    text = run_facts.human_summary({"outcome": "ACCEPTED_WHOLE", "generated": 3, "accepted": 3, "removed": 0}, f"published/{FILE}", True, (f"published/{NEW_FILE}", 1))
    assert text == (f"Кейсы приняты (3 из 3). В Zephyr: прошлый набор уже там — грузите published/{NEW_FILE} (1 кейс); не загружали — загрузите весь набор этого прогона: "
                    f"published/{FILE}. Оба файла сразу не грузите: будут дубли.")


def test_finish_names_the_earlier_set_by_its_run_and_day_as_the_report_does() -> None:
    text = run_facts.human_summary({"outcome": "ACCEPTED_WHOLE", "generated": 3, "accepted": 3, "removed": 0}, f"published/{FILE}", True, (f"published/{NEW_FILE}", 1),
                                   previous="aaaaaaaa, 17.12.2026")
    assert text == (f"Кейсы приняты (3 из 3). В Zephyr: набор прошлого прогона (aaaaaaaa, 17.12.2026) уже там — грузите published/{NEW_FILE} (1 кейс); не загружали — "
                    f"загрузите весь набор этого прогона: published/{FILE}. Оба файла сразу не грузите: будут дубли.")


GENERIC = "что из него грузить — в report.md, раздел „Что делать в Zephyr“."


def test_finish_does_not_say_nothing_is_new_where_the_second_file_is_not_one() -> None:
    """The run of a package before had no second file and wrote cases anew; a cut and a repeated run leave two: only the report counts what is new."""
    text = run_facts.human_summary({"outcome": "ACCEPTED_WHOLE", "generated": 3, "accepted": 3, "removed": 0}, f"published/{FILE}", True, (None, 0))
    assert text == f"Кейсы приняты (3 из 3). Файл всего набора: published/{FILE}; {GENERIC}"


def test_finish_of_a_set_taken_in_part_names_the_rejected_cases_before_the_pointer() -> None:
    text = run_facts.human_summary({"outcome": "PARTIAL", "generated": 3, "accepted": 2, "removed": 1}, f"published/{FILE}", True, (None, 0))
    assert text.endswith(f"Файл всего набора: published/{FILE}, отклонённые — published/TCDOC-d.r2.REJECTED-CASES.html; {GENERIC}"), text


def _published(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *names: str) -> tuple[Path, Path]:
    """A run that carries, with the files *names* in its folder of the set: ``(project, run root)``."""
    monkeypatch.setattr(carry, "carries", lambda *_args: True)
    root = tmp_path / ".pilot-runs" / "run"
    (root / "published").mkdir(parents=True)
    for name in names:
        (root / "published" / name).write_text("x", encoding="utf-8")
    return tmp_path, root


DOCUMENT = {"document_id": "TCDOC-d", "revision": 2}


def test_the_second_file_the_run_names_is_the_one_of_its_set_and_only_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, root = _published(tmp_path, monkeypatch, NEW_FILE)
    assert run_facts._new_only(project, root, "a", DOCUMENT, None) == (f".pilot-runs/run/published/{NEW_FILE}", 1)


def test_the_second_file_of_a_run_made_before_is_found_under_its_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, root = _published(tmp_path, monkeypatch, BEFORE_FILE)
    assert run_facts._new_only(project, root, "a", DOCUMENT, None) == (f".pilot-runs/run/published/{BEFORE_FILE}", 1)


def test_the_file_of_an_earlier_revision_in_the_folder_is_no_second_file_of_this_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, root = _published(tmp_path, monkeypatch, "TCDOC-d.r1.zephyr-scale.новые-2.csv", NEW_FILE)  # the folder holds what the earlier revisions wrote: the set of the accepted one is named
    assert run_facts._new_only(project, root, "a", DOCUMENT, None) == (f".pilot-runs/run/published/{NEW_FILE}", 1)
    assert run_facts._new_only(project, root, "a", {**DOCUMENT, "revision": 3}, None) == (None, 0)


def test_two_second_files_of_one_set_are_none_that_is_told(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, root = _published(tmp_path, monkeypatch, NEW_FILE, "TCDOC-d.r2.zephyr-scale.новые-3.csv")  # a cut run and its repeat: the latest by its name is no knowledge
    assert run_facts._new_only(project, root, "a", DOCUMENT, None) == (None, 0)


def test_no_second_file_is_none_that_is_told(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, root = _published(tmp_path, monkeypatch)
    assert run_facts._new_only(project, root, "a", DOCUMENT, None) == (None, 0)


def test_finish_of_a_run_that_carries_nothing_keeps_its_bytes() -> None:
    text = run_facts.human_summary({"outcome": "ACCEPTED_WHOLE", "generated": 3, "accepted": 3, "removed": 0}, f"published/{FILE}", True)
    assert text == f"Кейсы приняты (3 из 3), файл для Zephyr готов: published/{FILE}."


# ---- the second file -------------------------------------------------------------------------------------------------------------------------------

def test_the_second_file_is_named_by_the_set_and_the_number_of_its_cases() -> None:
    assert carry.new_only_name({"document_id": "TCDOC-d", "revision": 2}, 4) == "TCDOC-d.r2.zephyr-scale.новые-4.csv"


def _two_cases() -> dict[str, Any]:
    document = canonical_fixture()
    second = json.loads(json.dumps(document["test_cases"][0], ensure_ascii=False).replace("batch-a-001", "batch-a-002"))
    second["title"] = "Другой кейс"
    document["test_cases"].append(second)
    return document


def test_the_second_file_holds_the_cases_written_anew_and_no_other() -> None:
    rows = list(csv.reader(io.StringIO(carry.new_only_csv(_two_cases(), ["TC-batch-a-002"], "zephyr-scale-step-row-24-v7", None).decode("utf-8-sig"))))
    assert len(rows) == 2 and rows[0][1] == "Name" and "Другой кейс" in rows[1][1], rows  # the head and the one case


def test_cases_of_a_set_that_are_not_carried_are_the_new_ones() -> None:
    document = _two_cases()
    listed = {(document["test_cases"][0]["case_id"], carry.case_digest(document["test_cases"][0]))}
    assert carry.new_case_ids(document, listed) == ["TC-batch-a-002"]


def test_a_case_that_stands_under_its_id_with_other_bytes_is_a_new_one() -> None:
    document = _two_cases()
    listed = {(case["case_id"], carry.case_digest(case)) for case in document["test_cases"]}
    document["test_cases"][1] = {**document["test_cases"][1], "title": "Другое название"}
    assert carry.new_case_ids(document, listed) == ["TC-batch-a-002"]


# ---- the first report warns of a document that is hard to carry ---------------------------------------------------------------------------

def test_a_document_stood_word_for_word_in_less_than_half_is_hard_to_carry() -> None:
    assert run_report._paraphrase_line(16, 48) == ("- После правки документа большую часть кейсов придётся писать заново: дословно в документе стоят 16 из 48 требований, остальные разметка пересказала. "
                                                  "Нумерованные пункты («REQ-1. …») переносятся лучше связного текста.")


def test_a_document_stood_word_for_word_in_half_to_four_fifths_is_partly_hard_to_carry() -> None:
    assert "После правки документа часть кейсов придётся писать заново: дословно в документе стоят 30 из 48 требований" in run_report._paraphrase_line(30, 48)


@pytest.mark.parametrize("said", [(40, 48), (48, 48), (0, 0)])
def test_a_document_that_stood_word_for_word_enough_is_no_warning(said: tuple[int, int]) -> None:
    assert run_report._paraphrase_line(*said) is None


def test_the_warning_has_its_words_in_the_list_of_warnings() -> None:
    assert run_report._warning_line("CV_PARAPHRASED", {"paraphrase": {"verbatim": 16, "total": 48}}).startswith("- После правки документа большую часть кейсов")


# ---- the reason of the lines outside the blocks ----------------------------------------------------------------------------------------------

def test_the_reason_of_the_lines_outside_the_requirements_says_where_to_put_the_answer_of_the_analyst() -> None:
    assert carry.say(carry.reason_for("DOCS_OUTSIDE", path="docs/a.md")) == ("изменены строки вне требований: docs/a.md. Ответ на вопрос аналитика ставьте в строку требования "
                                                                         "или сразу под ней: новый раздел заставляет писать все кейсы заново")


def test_a_run_without_the_receipt_of_a_carry_reads_no_journal(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import run_journal

    monkeypatch.setattr(run_journal, "derive_state", lambda *_args: pytest.fail("the journal is read"))
    assert carry.carries(tmp_path, "a" * 32) is False and carry.carries(tmp_path, "not an attempt") is False


# ---- the second file is made where a set is published ----------------------------------------------------------------------------------------

def test_the_set_a_rework_closes_is_offered_for_the_second_file(tmp_path: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.test_rework_stage import _closed, _reviewed
    from tools import review_steps

    told: list[tuple[Any, ...]] = []
    run, _done = _reviewed(tmp_path, monkeypatch)
    monkeypatch.setattr(review_steps, "_write_new_only", lambda *args: told.append(args))
    _closed(run, capsys)
    assert [(args[0], args[1], args[2]["revision"]) for args in told] == [(run["run_root"], run["attempt_id"], 2)]


def test_a_few_cases_are_named_with_their_titles_and_many_by_ranges() -> None:
    lines = run_report._zephyr_lines(_facts(gone=["ТК-5", "ТК-6", "ТК-7"], previous_titles={"ТК-5": "Вход", "ТК-6": "Выход", "ТК-7": "Сброс"}))
    assert any("ТК-5 «Вход», ТК-6 «Выход», ТК-7 «Сброс»" in line for line in lines), lines
    many = [f"ТК-{number}" for number in range(1, 14)]
    assert carry.case_numbers_said(many, titles=dict.fromkeys(many, "Вход")) == "ТК-1…13"
    assert "ТК-2 «Вход» (1)" in run_report._anew_line(_facts(titles={"ТК-2": "Вход"}))
