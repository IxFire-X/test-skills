"""q3: a place the document marks unclear (or the marker asks about) is a question for the analyst — and the run does not stop."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_marker_parts import _marker, _requirements
from tests.helpers_run import shared_parts_run
from tools import pilot_state, pult, requirements_file, run_report, scope_pause
from tools.run_report import build_report, write_report

FIRST = "SREQ-batch-a-001"
ASK = f"{FIRST} вопрос (docs/feature.md:3) — не сказано, какой код вернёт отказ — какой код ответа должен вернуть отказ?"
GAP = "REQ-1 сценарий (docs/feature.md#pay) — нет наблюдаемого канала — блокирует проверку оплаты — как проверить оплату?"


def _marked_run(tmp_path: Path, first: str, warnings: list[str] | None = None):
    """A run whose marker has two requirements, the first with the given text, and the given warnings."""
    root, attempt_id, baseline, receipts = shared_parts_run(tmp_path, files=1)
    pilot_state.publish_model_request(root, attempt_id, "context-marker:baseline", model_id="m", invocation_id="marker",
                                      input_digests=[baseline["requirements"]["digest"], baseline["inventory_digest"], receipts[0]["digest"]])
    rows = [dict(row, text=text) for row, text in zip(_requirements(), [first, "REQ-2 Возврат средств клиенту."])]
    pilot_state.publish_model_stage_artifact(root, attempt_id, "context-marker:baseline", _marker(["src/part0.py — x"], warnings or [], requirements=rows))
    return root, attempt_id


@pytest.mark.parametrize("text", [
    "REQ-1 Отказ даёт 400. Неподтверждённое условие: код отказа не описан.",
    "REQ-1 Точный код контракт не задаёт.",
])
def test_a_marked_requirement_is_a_question_and_the_run_does_not_stop(tmp_path: Path, text: str) -> None:
    root, attempt_id = _marked_run(tmp_path, text, warnings=[GAP])  # even with a gap that names it
    assert scope_pause.scope_state(root, attempt_id)["pending"] is False
    assert [row["source_requirement_id"] for row in scope_pause.unclear_rows(root, attempt_id)] == [FIRST]


@pytest.mark.parametrize("text", [
    "REQ-1 Размер страницы — TBD.",
    "REQ-1 Формат даты требует уточнения.",
    "REQ-1 Лимит — открытый вопрос.",
])
def test_a_requirement_the_code_cuts_is_a_question_and_the_run_stops_at_the_pause(tmp_path: Path, text: str) -> None:
    root, attempt_id = _marked_run(tmp_path, text, warnings=[GAP])  # the mark of an unset result: the code leaves it out, and the human is asked first, as of one the model leaves out
    assert scope_pause.scope_state(root, attempt_id)["pending"] is True
    assert [row["source_requirement_id"] for row in scope_pause.unclear_rows(root, attempt_id)] == [FIRST]


def test_a_bare_not_set_is_no_mark(tmp_path: Path) -> None:
    root, attempt_id = _marked_run(tmp_path, "REQ-1 Поле, у которого не задан `dump_default`, в результате отсутствует.")
    assert scope_pause.unclear_rows(root, attempt_id) == []


def test_a_gap_on_an_unmarked_requirement_still_pauses(tmp_path: Path) -> None:
    root, attempt_id = _marked_run(tmp_path, "REQ-1 Оплата заказа картой.", warnings=[GAP])
    assert scope_pause.scope_state(root, attempt_id)["pending"] is True


def test_the_question_of_a_contradiction_in_the_form_of_the_role_is_a_question(tmp_path: Path) -> None:
    warning = f"{FIRST} вопрос (docs/feature.md:6) — противоречит SREQ-batch-a-002 — какое верно?"
    root, attempt_id = _marked_run(tmp_path, "REQ-1 На странице 5 владельцев.", warnings=[warning])
    assert [row["question"] for row in scope_pause.unclear_rows(root, attempt_id)] == ["какое верно?"]


def test_a_three_field_question_of_the_marker_asks_and_does_not_pause(tmp_path: Path) -> None:
    root, attempt_id = _marked_run(tmp_path, "REQ-1 Оплата заказа картой.", warnings=[ASK])
    assert scope_pause.scope_state(root, attempt_id)["pending"] is False
    assert [row["question"] for row in scope_pause.unclear_rows(root, attempt_id)] == ["какой код ответа должен вернуть отказ?"]


@pytest.mark.parametrize("warning", [
    "SREQ-nope вопрос (docs/feature.md:3) — не сказано — что вернуть?",  # the requirement is not in the marker
    f"{FIRST} вопрос (docs/feature.md:3) — не сказано — что вернуть",  # no question mark
    f"{FIRST} — не сказано — что вернуть?",  # no word «вопрос»
])
def test_a_three_field_warning_the_code_cannot_check_is_no_question(tmp_path: Path, warning: str) -> None:
    root, attempt_id = _marked_run(tmp_path, "REQ-1 Оплата заказа картой.", warnings=[warning])
    assert scope_pause.unclear_rows(root, attempt_id) == []


def test_the_question_of_the_marker_and_the_mark_on_one_requirement_are_one_block(tmp_path: Path) -> None:
    root, attempt_id = _marked_run(tmp_path, "REQ-1 Размер страницы — TBD.", warnings=[ASK])
    rows = scope_pause.unclear_rows(root, attempt_id)
    assert len(rows) == 1 and rows[0]["question"].endswith("отказ?")


def test_the_requirement_the_human_left_out_keeps_its_question_for_the_analyst(tmp_path: Path) -> None:
    root, attempt_id = _marked_run(tmp_path, "REQ-1 Размер страницы — TBD.")
    answer = {"decision": "exclude", "excluded": [FIRST], "reason": "не в этом релизе"}
    scope_pause.commit_decision(root, attempt_id, scope_pause.prepare_decision(root, attempt_id, answer))
    assert [row["source_requirement_id"] for row in scope_pause.unclear_rows(root, attempt_id)] == [FIRST]  # no answer hides the question of the analyst


def test_the_questions_file_holds_the_text_and_the_report_only_the_number(tmp_path: Path) -> None:
    root, _attempt_id = _marked_run(tmp_path, "REQ-1 Размер страницы — TBD.")
    write_report(root.parent.parent, root.name)
    questions = (root / "questions-for-analyst.md").read_text(encoding="utf-8")
    assert "## Неясности в требованиях" in questions and "Размер страницы" in questions and "какое поведение требуется?" in questions
    report = json.loads((root / "report.json").read_text(encoding="utf-8"))
    assert report["unconfirmed"] == {"count": 1, "requirements": [FIRST]}
    assert "Размер страницы" not in json.dumps(report, ensure_ascii=False) + (root / "report.md").read_text(encoding="utf-8")


def test_a_run_without_marks_has_no_unconfirmed_entry(tmp_path: Path) -> None:
    root, _attempt_id = _marked_run(tmp_path, "REQ-1 Оплата заказа картой.")
    report, _warnings = build_report(root.parent.parent, root.name)
    assert "unconfirmed" not in report


def test_a_multiline_requirement_is_one_line_in_the_questions() -> None:  # a «#### Scenario:» inside the text broke the sections of the file
    from tools.run_report import analyst_questions

    text = "Требование.\n#### Scenario: Один\n- WHEN a"
    said = analyst_questions([], unclear=[{"source_requirement_id": "SREQ-1", "mark": "TBD", "text": text}], imported={"gaps": [{"source_requirement_id": "SREQ-2", "text": text}]})
    assert not [line for line in said.splitlines() if line.startswith("####")]


def test_a_model_line_with_a_scope_head_is_shown_only_among_other_remarks(tmp_path: Path) -> None:
    said = ["Объём неполный: нет — выдумано моделью", "Не применено: ADDED «Оплата» (openspec/changes/pay/specs/a/spec.md:3) — выдумано моделью"]
    root, attempt_id = _marked_run(tmp_path, "REQ-1 Оплата принимается.", warnings=[GAP, *said])
    draft = requirements_file.write_draft(root, attempt_id).read_text(encoding="utf-8")
    write_report(root.parent.parent, root.name)
    for questions in (draft, (root / "questions-for-analyst.md").read_text(encoding="utf-8")):
        before, other = questions.split("## Прочее", 1)
        assert "выдумано" not in before and all(line in other for line in said), questions
    page = (root / "report.json").read_text(encoding="utf-8") + (root / "report.md").read_text(encoding="utf-8")
    assert "выдумано" not in page


def test_an_answer_in_a_copy_of_the_draft_of_the_pause_is_taken_after_the_report_has_rewritten_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    said = run_report._with_main_questions  # the report of a numbered run says a requirement by its number, the draft by its id
    monkeypatch.setattr(run_report, "_with_main_questions", lambda text, facts: pult.say_ids(said(text, facts), {"SREQ-": {FIRST: "№ 1"}}, kinds=("SREQ-",)))
    root, attempt_id = _marked_run(tmp_path, "REQ-1 Отказ даёт ошибку.", warnings=[ASK, GAP, "замечание разметки — без формы"])
    asked = requirements_file.write_draft(root, attempt_id, questions=True).read_text(encoding="utf-8").split("\n")
    at = next(number for number, line in enumerate(asked) if "какой код ответа должен вернуть отказ?" in line)
    copy = [*asked[:at + 1], "404", *asked[at + 1:], "- двадцать символов"]  # the person copies the draft into the file of answers, writes under the question and a line of their own
    write_report(root.parent.parent, root.name)
    assert FIRST not in (root / "questions-for-analyst.md").read_text(encoding="utf-8")  # the draft's lines are gone from the file
    split = {"docs/feature.md": ["# Возврат", "", "REQ-1 Отказ даёт ошибку."], "docs/otvety.md": copy}
    rows = [{"source_requirement_id": FIRST, "text": "REQ-1 Отказ даёт ошибку.", "provenance": ["docs/feature.md:3"]}]
    with scope_pause.reading_for(root.parent.parent):
        found = scope_pause.answers_of(rows, split)
        cited = [dict(rows[0], provenance=[*rows[0]["provenance"], *(f"docs/otvety.md:{first}" for _path, first, _last, places in found if places)])]
        said = scope_pause.answers_text(cited, {path: "\n".join(lines) for path, lines in split.items()}) or ""
    refused = [line for line in said.split("\n") if line.startswith("Не засчитано")]  # their own line is told, and no line of the draft
    assert [(first, places) for _path, first, _last, places in found if places] == [(at + 2, {("docs/feature.md", 3)})] and len(refused) == 1 and "двадцать символов" in refused[0], (found, said)
