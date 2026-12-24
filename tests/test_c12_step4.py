"""C12 step 4, after the live runs: a round lifts only what the human has seen (a reason that stood on the same line of the document — by its place and its start, not by the number the marking
gave — in the stop before it; a named section that was empty there); one requirement is one item of the pause, the other questions of it a line «Ещё: …»; the words of an item read without the code."""
from __future__ import annotations

import time
from pathlib import Path

import pytest

from tests.helpers_run import submit_scope
from tests.test_c12_named import DOC as NAMED_DOC, SECTIONS, TEXT as NAMED_TEXT, _named, _run as _run_named, _scope as _scope_named
from tests.test_c12_pause import DOC, STATUS_1, TEXT_3, _codes, _scope
from tests.test_c12_pause_text import _lines, _many, _numbered, _prepare, _status
from tools import pause_text, scope_pause


NEW_AFTER = "после правки документа появилось новое: "  # the reason of a stop of a round: said as the human sees it, not as the marking; the beginning stands once
GAP_LATER = NEW_AFTER + "у требования нет наблюдаемого результата"
TBD_TAIL = "требование помечено как неясное — в самом документе или моделью"
TBD_LATER = NEW_AFTER + TBD_TAIL


def _gap(n: int) -> str:
    return f"SREQ-{n:04d} сценарий ({DOC}:{n + 2}) — нет наблюдаемого канала — блокирует проверку — как проверить?"


def _answered(lines: list[str], at: int = 0) -> list[str]:
    """The lines of the document after the human's answer went to the end of one of them."""
    return [line + (" Ответ — 200." if number == at else "") for number, line in enumerate(lines)]


# ---- a round lifts what the human saw, not what came after the answer ------------------------------------------------------------------------------

def test_a_gap_on_a_requirement_the_stop_did_not_hold_stops_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    lines = _lines(4)
    _many(tmp_path, monkeypatch, capsys, lines, [_gap(3)])
    scope = _scope(_many(tmp_path, monkeypatch, capsys, _answered(lines), [_gap(3), _gap(4)]))
    assert scope["pending"] is True and scope["fresh"] == ["SREQ-0004"] and scope["round"] is None and _codes(scope) == ["gap"]
    assert [row["text"] for row in scope["reasons"]] == [GAP_LATER]


def test_the_same_reason_after_the_numbers_of_the_marking_moved_is_the_same_reason(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    lines = _lines(4)
    first = _many(tmp_path, monkeypatch, capsys, lines, [_gap(3)])
    moved = ["FR-00. Новое требование, которого раньше не было."] + _answered(lines)  # every number of the marking moves by one: the gap of FR-03 is SREQ-0004 now
    scope = _scope(_many(tmp_path, monkeypatch, capsys, moved, [_gap(4)]))
    assert scope["pending"] is False and scope["round"] == first.name and scope["fresh"] == []


def test_a_mark_of_unset_that_the_answer_brought_stops_in_the_round(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    lines = _lines(4)
    _many(tmp_path, monkeypatch, capsys, lines, [_gap(3)])
    contradicted = _answered(lines)
    contradicted[1] += " Требует уточнения."  # the marking found the answer against the next requirement and marked the line
    scope = _scope(_many(tmp_path, monkeypatch, capsys, contradicted, [_gap(3)]))
    assert scope["pending"] is True and scope["fresh"] == ["SREQ-0002"] and _codes(scope) == ["tbd"] and [row["text"] for row in scope["reasons"]] == [TBD_LATER]


def test_a_mark_of_unset_that_was_there_before_stays_lifted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    lines = _lines(4)
    lines[1] += " TBD."
    first = _many(tmp_path, monkeypatch, capsys, lines, [])
    scope = _scope(_many(tmp_path, monkeypatch, capsys, _answered(lines), []))
    assert scope["pending"] is False and scope["round"] == first.name and scope["fresh"] == []  # no case before, no case now: the human saw it


def test_new_questions_of_the_theme_never_stop_a_round(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    lines = _lines(4)
    first = _many(tmp_path, monkeypatch, capsys, lines, [STATUS_1, TEXT_3])
    scope = _scope(_many(tmp_path, monkeypatch, capsys, _answered(lines), [STATUS_1, TEXT_3, _status(2), _status(4)]))  # the marking asks differently from run to run: two questions it did not ask before
    assert scope["pending"] is False and scope["round"] == first.name and scope["fresh"] == [] and "theme" in _codes(scope)


def test_another_reason_on_a_line_the_stop_held_for_a_reason_stops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    lines = _lines(4)
    _many(tmp_path, monkeypatch, capsys, lines, [STATUS_1, TEXT_3])  # SREQ-0003 stood in the stop as a question of the theme
    answered = _answered(lines)
    answered[2] += " Требует уточнения."  # the answer put the line against another: now the line itself says it is unclear (no case for it)
    scope = _scope(_many(tmp_path, monkeypatch, capsys, answered, [STATUS_1, TEXT_3]))
    assert scope["pending"] is True and scope["fresh"] == ["SREQ-0003"] and _codes(scope) == ["tbd"]


def test_the_questions_of_the_theme_the_human_saw_stay_lifted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    lines = _lines(4)
    first = _many(tmp_path, monkeypatch, capsys, lines, [STATUS_1, TEXT_3])
    scope = _scope(_many(tmp_path, monkeypatch, capsys, _answered(lines), [STATUS_1, TEXT_3]))  # the marking asks again: the answer may have been «не знаю»
    assert scope["pending"] is False and scope["round"] == first.name and scope["reasons"]


def test_the_stop_of_a_round_shows_what_is_new_and_names_its_reason_in_the_words_of_the_human(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    lines = _lines(4)
    _many(tmp_path, monkeypatch, capsys, lines, [_gap(3)])
    root = _many(tmp_path, monkeypatch, capsys, _answered(lines), [_gap(3), _gap(4), STATUS_1, _status(2)])  # the gap of FR-03 is old, the gap of FR-04 is new, the two questions of the theme are lifted
    out = _prepare(capsys, root)
    assert [item["requirement"] for item in out["pause_items"]] == ["SREQ-0004"] and out["pause_reasons"] == [GAP_LATER]
    assert out["pause_text"].splitlines()[1] == f"Остановка: {GAP_LATER}."
    assert "FR-04. Операция номер 4" in out["pause_text"] and not any(word in out["pause_text"] for word in ("FR-01", "FR-02", "FR-03"))


def test_a_gap_and_a_mark_that_are_new_are_told_after_one_beginning(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    lines = _lines(4)
    _many(tmp_path, monkeypatch, capsys, lines, [_gap(3)])
    answered = _answered(lines)
    answered[1] += " Требует уточнения."
    root = _many(tmp_path, monkeypatch, capsys, answered, [_gap(3), _gap(4)])
    assert [row["text"] for row in _scope(root)["reasons"]] == [GAP_LATER, TBD_TAIL]
    assert _prepare(capsys, root)["pause_text"].splitlines()[1] == f"Остановка: {GAP_LATER}; {TBD_TAIL}."


# ---- a section the human was shown empty ----------------------------------------------------------------------------------------------------

def _changed(text: str) -> str:
    return text.replace("FR-01. Телефон владельца — 10 цифр.", "FR-01. Телефон владельца — 10 цифр. Ответ — 200.")


def test_a_named_section_the_earlier_stop_stood_on_does_not_stop_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    first = _run_named(tmp_path, monkeypatch, capsys, SECTIONS)
    assert _scope_named(first)["pending"] is True
    scope = _scope_named(_run_named(tmp_path, monkeypatch, capsys, SECTIONS, _changed(NAMED_TEXT)))  # the answer went into the document
    assert scope["pending"] is False and scope["round"] == first.name and _named(scope) == [("Пустой", True)]  # the line of the empty section stays for the file and the report


def test_a_named_section_that_the_earlier_stop_did_not_hold_stops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run_named(tmp_path, monkeypatch, capsys, SECTIONS)
    text = _changed(NAMED_TEXT) + "\n## Другой\n<div>Только разметка</div>\n"
    scope = _scope_named(_run_named(tmp_path, monkeypatch, capsys, [*SECTIONS, f"{NAMED_DOC}#Другой"], text))
    assert scope["pending"] is True and [row["heading"] for row in scope["named_new"]] == ["Другой"] and _codes(scope) == ["named"]


def test_a_named_section_the_earlier_run_did_not_stop_on_stops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run_named(tmp_path, monkeypatch, capsys, SECTIONS, no_pause=True)
    assert _scope_named(_run_named(tmp_path, monkeypatch, capsys, SECTIONS, _changed(NAMED_TEXT)))["pending"] is True


def test_a_named_section_the_human_answered_does_not_stop_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    first = _run_named(tmp_path, monkeypatch, capsys, SECTIONS)
    code, out = submit_scope(capsys, first, {"decision": "continue"})
    assert code == 0, out
    assert _scope_named(_run_named(tmp_path, monkeypatch, capsys, SECTIONS, _changed(NAMED_TEXT)))["pending"] is False


def test_a_named_section_stops_a_run_of_the_same_document(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run_named(tmp_path, monkeypatch, capsys, SECTIONS)
    assert _scope_named(_run_named(tmp_path, monkeypatch, capsys, SECTIONS))["pending"] is True  # an idle --new-run: nothing was answered in the document


def test_a_section_that_gave_a_requirement_before_stops_where_it_gives_none_now(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run_named(tmp_path, monkeypatch, capsys, SECTIONS, lines=(4, 5, 8, 11))  # the marking took a line of «Пустой» then
    assert _scope_named(_run_named(tmp_path, monkeypatch, capsys, SECTIONS, _changed(NAMED_TEXT)))["pending"] is True


# ---- one requirement, one item -------------------------------------------------------------------------------------------------------------

DOC_STATUS = _status(1)
CODE_ASK = "SREQ-0001 вопрос (src/main/Orders.java:12) — приложение отвечает ошибкой сервера — когда именно ожидается 409?"
MORE = "Ещё: Приложение отвечает ошибкой сервера. Когда именно ожидается 409?"


def _items(out: dict) -> list[dict]:
    return out["pause_items"]


def test_two_questions_of_one_requirement_are_one_item_and_the_second_is_a_line_more(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    out = _prepare(capsys, _many(tmp_path, monkeypatch, capsys, _lines(2), [DOC_STATUS, CODE_ASK], pause=True))
    assert _numbered(out["pause_text"]) == 1 and len(_items(out)) == 1
    assert ("1. Строка 3, docs/requirements.md: «FR-01. Операция номер 1 обрабатывает запрос и отвечает по документу.»\n"
            "   Документ не называет статус отказа. Какой статус вернуть при отказе?\n"
            f"   {MORE}\n") in out["pause_text"]
    assert _items(out)[0]["also"] == ["Приложение отвечает ошибкой сервера. Когда именно ожидается 409?"]


def test_the_question_that_is_the_words_of_the_document_comes_first_whatever_the_order_of_the_marking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    out = _prepare(capsys, _many(tmp_path, monkeypatch, capsys, _lines(2), [CODE_ASK, DOC_STATUS], pause=True))
    assert "   Документ не называет статус отказа. Какой статус вернуть при отказе?\n" in out["pause_text"] and out["pause_text"].count("Ещё:") == 1
    assert _items(out)[0]["ask"] == "какой статус вернуть при отказе?"


def test_an_item_stands_in_the_group_of_the_question_in_the_words_of_the_document(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    other = "SREQ-0001 вопрос поле (docs/requirements.md:3) — не сказано, какой длины поле — какая длина?"
    status = "SREQ-0001 вопрос (src/main/Orders.java:12) — код не называет статус — какой статус вернуть при отказе?"
    out = _prepare(capsys, _many(tmp_path, monkeypatch, capsys, _lines(2), [other, status], pause=True))
    item = _items(out)[0]
    assert len(_items(out)) == 1 and item["group"] == "другое" and item["ask"] == "какая длина?" and item["phrase"] == ""  # no phrase of a status for a question of a length
    assert item["also"] == ["Код не называет статус. Какой статус вернуть при отказе?"]


def test_a_mark_of_unset_and_a_question_of_one_requirement_are_one_item(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    lines = _lines(4)
    lines[2] += " TBD."
    out = _prepare(capsys, _many(tmp_path, monkeypatch, capsys, lines, [f"SREQ-0003 вопрос ({DOC}:5) — не сказано, сколько записей — сколько записей?"]))
    assert len(_items(out)) == 1 and _items(out)[0]["kind"] == "tbd" and _items(out)[0]["also"] == ["Не сказано, сколько записей. Сколько записей?"]


def test_the_limits_of_seven_and_twenty_count_requirements(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    said = [f"SREQ-{n:04d} вопрос ({DOC}:{n + 2}) — не сказано{n} — вопрос про документ {n}?" for n in range(1, 9)]
    said += [f"SREQ-{n:04d} вопрос (src/main/File{n}.java:3) — код делает иначе{n} — вопрос про код {n}?" for n in range(1, 9)]
    out = _prepare(capsys, _many(tmp_path, monkeypatch, capsys, _lines(8), said, pause=True))
    assert _numbered(out["pause_text"]) == 7 and len(_items(out)) == 8 and "Ещё 1 требование с вопросами: скажите «покажи все»" in out["pause_text"]
    assert out["pause_text"].count("Ещё:") == 7 and _numbered(out["pause_text_all"]) == 8


def test_nothing_is_lost_where_a_requirement_has_three_questions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    third = "SREQ-0001 вопрос (src/main/Other.java:7) — код читает иначе — что ждать от повтора?"
    out = _prepare(capsys, _many(tmp_path, monkeypatch, capsys, _lines(2), [DOC_STATUS, CODE_ASK, third], pause=True))
    assert len(_items(out)) == 1 and len(_items(out)[0]["also"]) == 2 and "Что ждать от повтора?" in out["pause_text"]


# ---- the words ------------------------------------------------------------------------------------------------------------------------------

def _item(unclear: str, ask: str) -> dict:
    return {"n": 1, "kind": "question", "group": "другое", "requirement": "SREQ-0001", "path": None, "line": None, "last_line": None, "quote": None, "unclear": unclear, "ask": ask,
            "insert_after": None, "after_block": False, "phrase": "", "also": []}


def test_a_question_that_ends_the_first_half_has_no_dot_after_it() -> None:
    text = pause_text.render([_item("где в проекте добавляется префикс (контекст приложения, прокси)?", "вопрос аналитику: считать ли /api частью адреса?")], [], None, 0)
    assert "прокси)? Вопрос аналитику: считать ли /api частью адреса?" in text and "?." not in text


@pytest.mark.parametrize("unclear", ["не названо, где добавляется префикс", "не названо, где добавляется префикс.", "где добавляется префикс!"])
def test_the_two_halves_of_an_item_are_joined_by_one_sentence_end(unclear: str) -> None:
    text = pause_text.render([_item(unclear, "что ждать?")], [], None, 0)
    assert ". Что ждать?" in text or "! Что ждать?" in text
    assert ".." not in text and "!." not in text


@pytest.mark.parametrize(("said", "shown"), [("createdAt и updatedAt отдаются в зоне сервера", "createdAt и updatedAt отдаются в зоне сервера"),
                                             ("unique_author_slug нарушен", "unique_author_slug нарушен"), ("limit=0 даёт ошибку", "limit=0 даёт ошибку"),
                                             ("tag, author и favorited заданы тремя методами", "tag, author и favorited заданы тремя методами"),
                                             ("повтор заголовка даёт ошибку", "Повтор заголовка даёт ошибку"), ("the status is not named", "The status is not named"),
                                             ("createdAt is not named", "createdAt is not named")])
def test_the_capital_letter_does_not_touch_the_name_of_a_field(said: str, shown: str) -> None:
    assert pause_text._capital(said) == shown


def test_the_marker_role_asks_for_a_question_that_a_person_reads_without_the_code() -> None:
    skill = (Path(__file__).resolve().parents[1] / "skills" / "context-marker" / "SKILL.md").read_text(encoding="utf-8")
    line = next(row for row in skill.splitlines() if row.strip().startswith("Words of a question:"))
    assert "no name of a class, method, annotation or table" in line and "in brackets at the end" in line
    assert "Was «" in line and "now «" in line and "unique_author_slug" in line  # one example of the live run: the words of the code, then the words of the document
    assert "(код: schema.sql:31)" in line.split("now «")[1] and "unique_author_slug" not in line.split("now «")[1]


def test_the_marker_role_asks_for_the_dash_every_warning_holds() -> None:
    skill = (Path(__file__).resolve().parents[1] / "skills" / "context-marker" / "SKILL.md").read_text(encoding="utf-8")
    assert "one free sentence, written `где — что` (every warning holds « — »)" in skill  # the schema refuses a warning without it


def test_the_place_of_a_requirement_is_found_in_a_big_document_in_a_time_that_does_not_grow_with_the_product() -> None:
    lines = [f"FR-{n:05d}. Операция номер {n} обрабатывает запрос и отвечает по документу." for n in range(30000)]
    requirements = [{"source_requirement_id": f"SREQ-{n:04d}", "text": lines[n * 90], "provenance": [f"docs/big.md:{n * 90 + 1 - 3}"]} for n in range(300)]  # every old line is three above where it stands now
    began = time.process_time()
    places = scope_pause._places(requirements, {"docs/big.md": "\n".join(lines)}, moved=True)
    assert time.process_time() - began < 5 and places["SREQ-0007"] == ("docs/big.md", 7 * 90 + 1) and places["SREQ-0299"] == ("docs/big.md", 299 * 90 + 1)


def test_the_skill_tells_the_agent_what_an_item_with_more_questions_is() -> None:
    skill = (Path(__file__).resolve().parents[1] / "skills" / "orchestrate" / "SKILL.md").read_text(encoding="utf-8")
    assert "an entry with `also` is one requirement with more questions" in skill and "answers all of them" in skill
