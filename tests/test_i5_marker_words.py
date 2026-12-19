"""I5: a mark of «unset» that only the marker wrote is said to be the marker's, not «в тексте» — in the stop, the report, the page, the questions and requirements.md."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_requirements_file import DOC, ROWS, _file, _marked, _table
from tools import cases_import, requirement_lines, requirements_file, run_report, scope_pause

LINE = "FR-01. Размер страницы не задан окончательно.\n"
MARKER = "FR-01. Размер страницы — требует уточнения."
SAID = "разметка пометила неясным: «требует уточнения» (в строке документа этих слов нет)"


def _row(sid: str, line: int, text: str) -> dict:
    return {"source_requirement_id": sid, "display_order": line, "text": text, "provenance": [f"docs/a.md:{line}"]}


def _marker(*texts: str) -> dict:
    return {"warnings": [], "artifacts": {"analytics_documentation": {"requirements": [_row(f"SREQ-{n}", n, text) for n, text in enumerate(texts, 1)]}}}


def test_a_mark_the_line_of_the_document_has_is_the_documents() -> None:
    rows = _marker("FR-01. Размер — TBD.")["artifacts"]["analytics_documentation"]["requirements"]
    assert requirement_lines.mark_origins(rows, {"SREQ-1": "TBD"}, {"docs/a.md": "FR-01. Размер — TBD.\n"}) == {"SREQ-1": "document"}


def test_a_mark_only_the_marker_wrote_is_the_markers() -> None:
    rows = _marker(MARKER)["artifacts"]["analytics_documentation"]["requirements"]
    assert requirement_lines.mark_origins(rows, {"SREQ-1": "требует уточнения"}, {"docs/a.md": LINE}) == {"SREQ-1": "marker"}


def test_a_mark_in_the_heading_above_the_line_is_not_the_lines() -> None:
    rows = [_row("SREQ-1", 3, MARKER)]
    texts = {"docs/a.md": "## Требует уточнения\n\nFR-01. Размер страницы не задан окончательно.\n"}
    assert requirement_lines.mark_origins(rows, {"SREQ-1": "требует уточнения"}, texts) == {"SREQ-1": "marker"}


def test_lines_of_the_document_that_cannot_be_read_are_unseen() -> None:
    rows = _marker(MARKER)["artifacts"]["analytics_documentation"]["requirements"]
    assert requirement_lines.mark_origins(rows, {"SREQ-1": "требует уточнения"}, {}) == {"SREQ-1": "unseen"}


def test_the_words_of_a_mark_are_its_own_where_the_document_has_it_and_the_markers_where_not() -> None:
    assert [requirement_lines.mark_said("TBD", origin) for origin in ("document", "marker", "unseen")] == [
        "в тексте «TBD»", "разметка пометила неясным: «TBD» (в строке документа этих слов нет)", "в записи разметки «TBD» (строка документа не прочитана)"]


def _gaps(monkeypatch: pytest.MonkeyPatch, text: str, line: str) -> list[dict]:
    monkeypatch.setattr(scope_pause, "document_texts", lambda *_args: {"docs/a.md": line})
    monkeypatch.setattr(cases_import, "run_skeleton", lambda *_args: {})
    return scope_pause.cut_gaps(_marker(text, "FR-02. Оплата картой.", "FR-03. Возврат."), Path("."), "a", {"attempts": []}, set())


def test_the_pause_says_who_marked_a_requirement_unclear_and_does_not_ask_for_a_word_of_the_product(monkeypatch: pytest.MonkeyPatch) -> None:
    (row,) = _gaps(monkeypatch, MARKER, LINE)
    assert (row["missing"], row["question"]) == (f"{SAID} — похоже, результат не задан", "Так и оставить, уточнить в документе или кейс всё же нужен?")


def test_the_pause_keeps_its_words_for_a_mark_the_line_of_the_document_has(monkeypatch: pytest.MonkeyPatch) -> None:
    (row,) = _gaps(monkeypatch, "FR-01. Размер — TBD.", "FR-01. Размер — TBD.\n")
    assert (row["missing"], row["question"]) == ("в тексте «TBD» — похоже, результат не задан", "Так и оставить, уточнить в документе или это слово продукта и кейс нужен?")


def test_the_reasons_of_the_stop_name_a_mark_of_the_document_and_of_the_marker() -> None:
    assert "от разметки" in dict(scope_pause.REASONS)["tbd"] and "от разметки" in scope_pause.LATER["tbd"]


def test_the_requirements_the_marker_asks_about_carry_where_their_mark_stands() -> None:
    rows = scope_pause.unclear_of(_marker(MARKER, "FR-02. Оплата — TBD."), {"docs/a.md": LINE + "FR-02. Оплата — TBD.\n"})
    assert [(row["source_requirement_id"], row["mark"], row["origin"]) for row in rows] == [("SREQ-1", "требует уточнения", "marker"), ("SREQ-2", "TBD", "document")]


def test_the_page_says_the_requirement_has_no_case_for_the_words_of_the_marker() -> None:
    rows = [{"source_requirement_id": "SREQ-3", "display_order": 3, "text": "Слова", "provenance": []}]
    report = {"unconfirmed": {"without_case": ["SREQ-3"], "cut_marks": {"SREQ-3": "требует уточнения"}, "cut_origin": {"SREQ-3": "marker"}}}
    assert run_report.left_out(report, rows, set())[0]["why"] == SAID


def test_the_questions_say_the_marker_marked_the_requirement_and_keep_the_words_for_the_documents_mark() -> None:
    rows = [{"source_requirement_id": "SREQ-1", "source": "SREQ-1", "mark": "требует уточнения", "text": MARKER, "origin": "marker"},
            {"source_requirement_id": "SREQ-2", "source": "SREQ-2", "mark": "TBD", "text": "FR-02. Оплата — TBD.", "origin": "document"}]
    text = run_report.analyst_questions([], unclear=rows)
    assert f"- SREQ-1: {SAID}: {MARKER}" in text and "- SREQ-2: в тексте требования отмечена неясность («TBD»): FR-02. Оплата — TBD." in text


def test_the_report_names_the_origin_of_a_mark_the_document_lacks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scope_pause, "unclear_rows", lambda *_args: [{"source_requirement_id": "SREQ-1", "no_case": True}])
    monkeypatch.setattr(scope_pause, "cut_marks", lambda *_args: {"SREQ-1": "требует уточнения"})
    monkeypatch.setattr(scope_pause, "cut_origins", lambda *_args: {"SREQ-1": "marker"})
    assert run_report._unconfirmed(Path("."), "a", {})["unconfirmed"]["cut_origin"] == {"SREQ-1": "marker"}


def test_the_file_of_requirements_names_the_marker_as_the_one_who_marked_and_shows_its_words(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root, _said = _marked(tmp_path, monkeypatch, capsys, [("FR-01. Телефон владельца — 10 цифр, требует уточнения.", f"{DOC}:3"), *ROWS[1:]])
    assert _table(root)["SREQ-0001"][2] == "ждёт вашего решения: " + SAID
    assert _table(root)["SREQ-0002"][2] == requirements_file.WAITING_CUT  # the mark of the document: as it was
    assert requirements_file.OTHER_WORDS_TITLE in _file(root) and "- SREQ-0001: «FR-01. Телефон владельца — 10 цифр, требует уточнения.»" in _file(root)


def _words_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], text: str) -> str:
    root, _said = _marked(tmp_path, monkeypatch, capsys, [(text, f"{DOC}:3"), *ROWS[1:]])
    return _file(root)


def test_the_words_of_the_marker_that_look_like_a_secret_are_not_shown_in_the_file_of_requirements(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    text = _words_file(tmp_path, monkeypatch, capsys, "FR-01. Вход на стенд: password: gapsecret99, требует уточнения.")
    assert "gapsecret99" not in text and f"- SREQ-0001: {requirements_file.HIDDEN_WORDS}" in text


def test_the_words_of_the_marker_are_cut_where_they_are_long_in_the_file_of_requirements(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    text = _words_file(tmp_path, monkeypatch, capsys, "FR-01. Телефон владельца, требует уточнения " + "слово " * 120)
    (line,) = [row for row in text.splitlines() if row.startswith("- SREQ-0001: «")]
    assert line.endswith("…»") and len(line) <= len("- SREQ-0001: «") + requirements_file.WORDS_LIMIT + 1
