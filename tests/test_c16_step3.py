"""v0.10, C16, step 3: what the human reads of a repeat — first what to do in Zephyr, then what the package did.  Requirements are called by the number their document
gives them, never by the id of the package; the cases of the earlier set by their number there, with its file named; a second CSV holds only what was written anew.
The commands: ``test_c16_step3_flow.py``."""
from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path
from typing import Any

import pytest

from tests.helpers_canon import canonical_fixture
from tests.test_carry import _document
from tests.test_verdict_per_case import _cross
from tools import carry, carry_records, run_facts, run_report

FILE = "TCDOC-d.r2.zephyr-scale.csv"
NEW_FILE = "TCDOC-d.r2.zephyr-scale.новые-1.csv"
BEFORE_FILE = "TCDOC-d.r2.zephyr-scale.только-новые-1.csv"  # as a run made before v0.11 has it


def _facts(**more: Any) -> dict[str, Any]:
    """What the report knows of a repeat that carried 2 of 3 cases and wrote one anew."""
    return {"carried": 2, "cases": 3, "run_id": "a" * 32, "models": "m", "affected": ["SREQ-0002"], "anew": ["TC-B1-0002"], "anew_labels": ["ТК-2"], "previous_file": "TCDOC-d.r1.html",
            "csv_file": FILE, "csv_cases": 3, "new_file": NEW_FILE, "new_cases": 1, "changed": ["P03"], "previous_day": "17.12.2026", **more}


def _section(facts: dict[str, Any], numbered: bool = True) -> list[str]:
    """The part «Что делать в Zephyr» of the report after a repeat: the printed advice and what stands beside it by the facts of the carry."""
    return run_report._zephyr_lines({"carried_cases": facts, "zephyr_said": {"full": ["## Что делать в Zephyr", "", "Совет."], "numbered": numbered}})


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


def test_the_receipt_names_the_requirements_of_which_one_of_several_is_gone() -> None:
    recorded = _recorded(among=("SREQ-0002", "SREQ-0003"), carried=("SREQ-0001", "SREQ-0004"))
    assert carry.earlier_split(_cross(), recorded, {"TC-1", "TC-5"}) == {"gone": [], "replaced": [], "with_removed": [], "absent": ["TC-2", "TC-3", "TC-4"]}


# ---- what to do in Zephyr, first --------------------------------------------------------------------------------------------------------------

def test_a_reason_of_a_carry_gives_no_advice_on_zephyr() -> None:
    """Live run r01 (28.12): «загрузите новый, а прошлый перенесите в архив» stood inside the reason, beside a row that kept the earlier cases: what to do is said by the rows alone."""
    assert [code for code, text in carry.REASONS.items() if "Zephyr" in text or "в архив" in text] == []


_FOR_THE_AGENT = re.compile(r"`|--[a-z]|скажет|\bповтори\b|\b(?:next|scan|prepare|submit|status|finish|ingest|fix)\b")


@pytest.mark.parametrize("details", [{}, {"was_target": "a", "now_target": "b", "leaning": ["P01"]}, {"was_target": "", "now_target": "b"}], ids=["plain", "with «Код:» and lines", "without «Код:» before"])
def test_a_reason_of_a_carry_says_nothing_to_the_person_that_is_for_the_agent(details: dict) -> None:
    """A reason is one string: what stands before «; fix: » the report says to the person, the rest is for the agent (№ 268: 7 reasons of 50 told a person «скажет `next`» and «--docs»)."""
    said = {code: carry_records.say(carry_records.reason_for(code, **details)).partition("; fix: ")[0] for code in carry_records.REASONS}
    assert {code: text for code, text in said.items() if _FOR_THE_AGENT.search(text)} == {}


def test_the_newer_run_that_gave_no_case_is_told_without_the_words_for_the_agent(tmp_path: Path) -> None:
    row = {"run_id": "a" * 32, "reason": "кейсы иные; fix: скажет `next`"}
    assert carry.passed_over_said(tmp_path, row, "b" * 32) == "Прогон (aaaaaaaa) новее, но кейсы взяты из прогона (bbbbbbbb): кейсы иные."


def _earlier(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, recorded: dict[str, Any], standing: set[str], taken: dict[str, Any], mended: dict[str, str] | None = None) -> dict[str, Any]:
    """What a repeat records of the earlier run of five cases; *taken*: ``(dropped, never loaded)`` of the choice by the name of the folder of the run."""
    from tools import accepted_set, orchestrate_test_case_revision, run_store

    source = {**_cross(), "document_id": "TCDOC-d", "revision": 1}
    for case in source["test_cases"]:
        case["title"] = f"Кейс {case['case_id']}"
    for module, name, value in ((accepted_set, "read_effective_canonical", lambda *_a: {"document": source}), (orchestrate_test_case_revision, "published_dir", lambda _run: tmp_path),
                                (orchestrate_test_case_revision, "shown_numbers", lambda *_a: {f"TC-{n}": n for n in range(1, 6)}), (run_store, "project_of", lambda _root: tmp_path),
                                (carry, "ended_on", lambda *_a: None), (carry, "run_views", lambda *_a: {})):
        monkeypatch.setattr(module, name, value)
    record = {**recorded, "source": {"run_id": "a" * 32, "attempt_id": "b"}}
    return carry._earlier_facts(tmp_path / "new", record, standing, lambda _project, run: taken.get(run.name, ({}, [])), mended)


def test_a_carried_case_put_right_by_the_rework_is_paired_with_its_new_number(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Live run 84, the second repeat (27.12): the report said of ТК-12 «в новом файле его нет», and its better version lay there as ТК-10: two cases of one name in Zephyr."""
    facts = _earlier(monkeypatch, tmp_path, _recorded(carried=("SREQ-0001", "SREQ-0002", "SREQ-0003", "SREQ-0004")), {"TC-1", "TC-2"}, {"new": ({"TC-4": "ТК-9"}, [])}, {"TC-3": "ТК-7", "TC-4": "ТК-9"})
    assert (facts["mended"], facts["mended_out"], facts["absent"]) == (["ТК-3 → ТК-7"], ["ТК-4 → ТК-9"], ["ТК-5"])


def test_a_case_taken_out_or_out_of_the_scope_is_recorded_by_its_number(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """``report.json`` holds no title of a case (the owner's word, 27.12): the record of the carry is its data."""
    recorded = {**_recorded(carried=("SREQ-0001", "SREQ-0004")), "outside": [{"id": "SREQ-0002", "text": "x"}]}
    facts = _earlier(monkeypatch, tmp_path, recorded, set(), {"a" * 32: ({"TC-1": "ТК-1", "TC-3": "ТК-3"}, ["TC-1"])})
    assert (facts["taken_out"], facts["taken_out_loaded"], facts["outside_cases"]) == (["ТК-1"], ["ТК-3"], ["ТК-2"])



def test_where_the_file_of_the_earlier_set_is_not_there_no_file_is_named_for_the_numbers() -> None:
    lines = _section(_facts(previous_file=None))  # the numbers «ТК-n» are still of a run the person has to know
    assert f"- Номера прежних кейсов — по документу кейсов прогона {'a' * 8}." in lines and "None" not in _text(lines), lines


def test_the_earlier_file_is_named_where_a_number_of_it_is() -> None:
    assert f"- Номера прежних кейсов — по `.pilot-runs/{'a' * 32}/published/TCDOC-d.r1.html`." in _section(_facts())


def test_no_number_of_the_earlier_set_no_word_of_its_file() -> None:
    assert "TCDOC-d.r1.html" not in _text(_section(_facts(), numbered=False))


def test_the_keys_of_zephyr_are_the_last_line_in_one_sentence() -> None:
    assert _section(_facts())[-2:] == ["- Нужно сохранить прежние ключи Zephyr — повторяйте по выгрузке (--cases).", ""]


def test_the_counts_of_cases_are_said_in_the_words_of_the_language() -> None:
    assert [run_report._cases(number) for number in (1, 2, 5, 11, 21, 22)] == ["1 кейс", "2 кейса", "5 кейсов", "11 кейсов", "21 кейс", "22 кейса"]


# ---- what the package did, below ----------------------------------------------------------------------------------------------------------------

def test_the_part_about_the_repeat_keeps_the_approved_line_under_a_heading_of_its_own() -> None:
    lines = run_report._repeat_lines({"carried_cases": _facts()})
    assert lines[:2] == ["## Подробнее о повторе", ""] and lines[2].startswith("- Перенесено без переписывания: 2 из 3 кейсов — их требования и строки документов")


def test_what_was_written_anew_is_named_by_the_numbers_of_the_document_and_the_requirements_by_theirs() -> None:
    assert "- Написано заново: ТК-2 (1). Изменены требования: P03." in run_report._repeat_lines({"carried_cases": _facts()})


def test_removed_requirements_are_named_in_the_same_line() -> None:
    assert "- Написано заново: ТК-2 (1). Изменены требования: P03. В этом наборе нет: P05 (удалено из документа или не записано разметкой)." in run_report._repeat_lines({"carried_cases": _facts(removed=["P05"])})


def test_where_nothing_was_written_anew_the_line_says_so() -> None:
    assert "- Написано заново: ничего. В этом наборе нет: P05 (удалено из документа или не записано разметкой)." in run_report._repeat_lines({"carried_cases": _facts(anew=[], anew_labels=[], changed=[], removed=["P05"])})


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
                                                                         "или сразу под ней: новый раздел без требований заставляет писать все кейсы заново")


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
