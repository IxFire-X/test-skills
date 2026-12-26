"""C12 step 4, round 3 (the review of the code): a round lifts only what the human has seen.  Where the code is not sure what a row stands on — the requirement is not found in the document,
two stand on one line, the row was past the twenty of the pause, the section may have given its requirement away — the run stops: a pause too many costs a minute, a pause lifted wrongly
a requirement that goes without a case."""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import pytest

from tests.helpers_run import api_with_capsys
from tests.test_c12_named import DOC as NAMED_DOC, _run as _run_named, _scope as _scope_named
from tests.test_c12_pause import DOC, _scan, _scope
from tests.test_c12_pause_text import _lines, _many, _prepare
from tests.test_c12_step4 import _answered, _gap
from tools import run_status, scope_pause
from tools.run_journal import derive_state


def _gap_at(n: int, line: int) -> str:
    return f"SREQ-{n:04d} сценарий ({DOC}:{line}) — нет наблюдаемого канала — блокирует проверку — как проверить?"


def _marked(project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], lines: list[str], requirements: list[tuple[int, str]], warnings: list[str]) -> Path:
    """A run on a document of ``lines`` (the first is on line 3) with the marking ``requirements`` — each ``(line, the words of the requirement)``, as many as the marking wishes on a line."""
    text = "# Требования\n\n" + "\n".join(lines) + "\n"
    root = _scan(project, monkeypatch, capsys, text)
    digest = "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
    rows = [{"source_requirement_id": f"SREQ-{n:04d}", "display_order": n, "text": words, "provenance": [f"{DOC}:{line}"], "digest": digest} for n, (line, words) in enumerate(requirements, start=1)]
    code, out = api_with_capsys(capsys, ["prepare", "--run-root", str(root), "--stage", "context-marker:baseline"])
    assert code == 0, out
    Path(out["result"]["answer_slot"]).write_text(json.dumps({"schema_version": "5.0.0", "stage": "context-marker", "warnings": warnings, "artifacts": {
        "analytics_documentation": {"requirements": rows}, "source_code_and_diff": {"sources": ["(none) — no authorized source files"]}}}, ensure_ascii=False), encoding="utf-8")
    code, out = api_with_capsys(capsys, ["submit", "--run-root", str(root), "--stage", "context-marker:baseline"])
    assert code == 0, out
    return root


# ---- 1: the third run in a row ----------------------------------------------------------------------------------------------------------------

def test_a_run_after_a_stop_that_showed_only_the_new_does_not_show_the_list_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    lines = _lines(5)
    _many(tmp_path, monkeypatch, capsys, lines, [_gap(3)])  # the first stop: the gap of FR-03
    once = _answered(lines)
    second = _many(tmp_path, monkeypatch, capsys, once, [_gap(3), _gap(5)])  # the second: only the gap of FR-05 is new, and it stops
    assert _scope(second)["pending"] is True and _scope(second)["fresh"] == ["SREQ-0005"]
    third = _scope(_many(tmp_path, monkeypatch, capsys, _answered(once, at=1), [_gap(3), _gap(5)]))  # the human edits again: both gaps were shown
    assert third["pending"] is False and third["round"] == second.name


def test_a_run_after_a_stop_that_showed_the_new_stops_on_what_was_new_after_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    lines = _lines(5)
    _many(tmp_path, monkeypatch, capsys, lines, [_gap(3)])
    once = _answered(lines)
    _many(tmp_path, monkeypatch, capsys, once, [_gap(3), _gap(5)])
    third = _scope(_many(tmp_path, monkeypatch, capsys, _answered(once, at=1), [_gap(3), _gap(4), _gap(5)]))  # FR-04 got a gap after the second answer
    assert third["pending"] is True and third["fresh"] == ["SREQ-0004"]


# ---- 2: two requirements on one line ----------------------------------------------------------------------------------------------------------

TWO = ["FR-01. Поле name обязательно; поле email обязательно.", "FR-02. Поиск по фамилии возвращает список."]
TWO_REQUIREMENTS = [(3, "FR-01. Поле name обязательно"), (3, "поле email обязательно."), (4, TWO[1])]


def test_the_gap_of_the_second_requirement_of_a_line_is_not_the_gap_the_first_one_had(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _marked(tmp_path, monkeypatch, capsys, TWO, TWO_REQUIREMENTS, [_gap_at(1, 3)])
    scope = _scope(_marked(tmp_path, monkeypatch, capsys, _answered(TWO, at=1), TWO_REQUIREMENTS, [_gap_at(1, 3), _gap_at(2, 3)]))
    assert scope["pending"] is True and "SREQ-0002" in scope["fresh"]


def test_two_requirements_on_one_line_are_not_told_apart_so_the_run_stops_for_them(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _marked(tmp_path, monkeypatch, capsys, TWO, TWO_REQUIREMENTS, [_gap_at(1, 3), _gap_at(2, 3)])
    scope = _scope(_marked(tmp_path, monkeypatch, capsys, _answered(TWO, at=1), TWO_REQUIREMENTS, [_gap_at(1, 3), _gap_at(2, 3)]))
    assert scope["pending"] is True and sorted(scope["fresh"]) == ["SREQ-0001", "SREQ-0002"]  # doubt goes to the stop


# ---- 3: the words of the requirement are not in the document ----------------------------------------------------------------------------------

def test_a_requirement_the_document_does_not_hold_word_for_word_is_new_where_the_lines_moved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    lines = _lines(4)
    retold = [(n + 2, f"Требование {n}: слова разметки, не слова документа") for n in range(1, 5)]
    _marked(tmp_path, monkeypatch, capsys, lines, retold, [_gap_at(3, 5)])
    shifted = [lines[0], "Ответ на FR-01: статус 200."] + lines[1:]  # a line of the answer went in: FR-02 stands on line 5 now, where the gap of FR-03 stood
    moved = [(3, retold[0][1]), (5, retold[1][1]), (6, retold[2][1]), (7, retold[3][1])]
    scope = _scope(_marked(tmp_path, monkeypatch, capsys, shifted, moved, [_gap_at(2, 5)]))
    assert scope["pending"] is True and scope["fresh"] == ["SREQ-0002"]


def test_a_requirement_shorter_than_the_search_is_new_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    lines = ["FR-01. Да.", "FR-02. Нет.", "FR-03. Может."]
    _marked(tmp_path, monkeypatch, capsys, lines, [(3, "Да"), (4, "Нет"), (5, "Может")], [_gap_at(2, 4)])  # the words are short: no line is looked for
    shifted = ["Общий ответ: статус 200.", *lines]  # a line went in above: FR-01 stands on line 4 now, where the gap of FR-02 stood
    scope = _scope(_marked(tmp_path, monkeypatch, capsys, shifted, [(4, "Да"), (5, "Нет"), (6, "Может")], [_gap_at(1, 4)]))
    assert scope["pending"] is True and scope["fresh"] == ["SREQ-0001"]


# ---- 4: only what the pause showed is seen ----------------------------------------------------------------------------------------------------

def test_a_gap_past_the_twenty_of_the_pause_is_not_a_gap_the_human_saw(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    lines = _lines(22)
    gaps = [_gap(n) for n in range(1, 23)]
    first = _many(tmp_path, monkeypatch, capsys, lines, gaps)
    assert len(_prepare(capsys, first)["pause_items"]) == 20  # the last two stand only in questions-for-analyst.md
    scope = _scope(_many(tmp_path, monkeypatch, capsys, _answered(lines), gaps))
    assert scope["pending"] is True and scope["fresh"] == ["SREQ-0021", "SREQ-0022"]


def test_the_twenty_the_pause_showed_stay_lifted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    lines = _lines(20)
    gaps = [_gap(n) for n in range(1, 21)]
    first = _many(tmp_path, monkeypatch, capsys, lines, gaps)
    scope = _scope(_many(tmp_path, monkeypatch, capsys, _answered(lines), gaps))
    assert scope["pending"] is False and scope["round"] == first.name


# ---- 5: a section that gave its requirement away ----------------------------------------------------------------------------------------------

BEFORE = "# Требования\n\n## Первый\nFR-01. Телефон владельца — 10 цифр.\nFR-02. Поиск по фамилии.\n\n## Третий\nFR-03. Список визитов — по 5 на странице.\n"
AFTER = "# Требования\n\n## Первый\nFR-01. Телефон владельца — 10 цифр.\nFR-03. Список визитов — по 5 на странице.\nFR-02. Поиск по фамилии.\n\n## Третий\n"  # FR-03 went to the first section
SECTIONS = [f"{NAMED_DOC}#Первый", f"{NAMED_DOC}#Третий"]
GAP_1 = f"SREQ-0001 сценарий ({NAMED_DOC}:4) — нет наблюдаемого канала — блокирует проверку — как проверить?"


def test_a_section_that_a_requirement_left_is_empty_now_and_was_not_then(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run_named(tmp_path, monkeypatch, capsys, SECTIONS, BEFORE, (4, 5, 8), warnings=(GAP_1,))
    scope = _scope_named(_run_named(tmp_path, monkeypatch, capsys, SECTIONS, AFTER, (4, 5, 6), warnings=(GAP_1,)))
    assert scope["pending"] is True and [row["heading"] for row in scope["named_new"]] == ["Третий"]


def test_a_section_left_empty_as_before_stays_lifted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    empty = BEFORE.replace("FR-03. Список визитов — по 5 на странице.\n", "")
    _run_named(tmp_path, monkeypatch, capsys, SECTIONS, empty, (4, 5), warnings=(GAP_1,))
    answered = empty.replace("FR-01. Телефон владельца — 10 цифр.", "FR-01. Телефон владельца — 10 цифр. Ответ — 200.")
    scope = _scope_named(_run_named(tmp_path, monkeypatch, capsys, SECTIONS, answered, (4, 5), warnings=(GAP_1,)))
    assert scope["pending"] is False and scope["named_new"] == []


# ---- 6: what ``scan`` prints at the stop of a round -------------------------------------------------------------------------------------------

def test_scan_lists_the_new_gaps_at_the_stop_of_a_round(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    lines = _lines(5)
    _many(tmp_path, monkeypatch, capsys, lines, [_gap(3)])
    root = _many(tmp_path, monkeypatch, capsys, _answered(lines), [_gap(3), _gap(5)])
    shown = run_status._scope_pause(root, str(derive_state(root)["attempts"][-1]["attempt_id"]))
    assert shown is not None and [row["requirement"] for row in shown["scope_gaps"]] == ["SREQ-0005"]


# ---- 7: the first line of the requirement, where the words do not stand at the start of a line ----------------------------------------------------

MARKUP = ["FR-01. Поле **name** обязательно, при пропуске — ошибка проверки.", "FR-02. Поиск по `фамилии` возвращает список визитов владельца."]
MARKUP_WORDS = ["Поле name обязательно, при пропуске — ошибка проверки.", "Поиск по фамилии возвращает список визитов владельца."]  # the marking told them without the markup


def _shifted(lines: list[str]) -> list[str]:
    return ["Общий ответ: статус 200.", *lines]  # a line went in above: every number goes down by one


def test_a_requirement_the_marking_told_without_the_markup_of_the_document_is_found_by_its_first_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    first = _marked(tmp_path, monkeypatch, capsys, MARKUP, [(3, MARKUP_WORDS[0]), (4, MARKUP_WORDS[1])], [_gap_at(1, 3)])
    scope = _scope(_marked(tmp_path, monkeypatch, capsys, _shifted(MARKUP), [(4, MARKUP_WORDS[0]), (5, MARKUP_WORDS[1])], [_gap_at(1, 4)]))
    assert scope["pending"] is False and scope["round"] == first.name


def test_a_requirement_of_a_heading_and_a_body_is_found_by_the_words_of_the_heading(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    spec = ["### Requirement: Создание владельца", "Система SHALL создавать владельца по телефону.", "### Requirement: Поиск владельца", "Система SHALL искать владельца по фамилии."]
    words = ["### Requirement: Создание владельца\nСистема SHALL создавать владельца по телефону.", "### Requirement: Поиск владельца\nСистема SHALL искать владельца по фамилии."]
    first = _marked(tmp_path, monkeypatch, capsys, spec, [(3, words[0]), (5, words[1])], [_gap_at(1, 3)])
    scope = _scope(_marked(tmp_path, monkeypatch, capsys, _shifted(spec), [(4, words[0]), (6, words[1])], [_gap_at(1, 4)]))
    assert scope["pending"] is False and scope["round"] == first.name


def test_a_first_line_that_stands_twice_in_the_document_finds_no_place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    twice = [MARKUP[0], "Копия: Поле **name** обязательно, при пропуске — ошибка проверки."]
    _marked(tmp_path, monkeypatch, capsys, twice, [(3, MARKUP_WORDS[0])], [_gap_at(1, 3)])
    scope = _scope(_marked(tmp_path, monkeypatch, capsys, _shifted(twice), [(4, MARKUP_WORDS[0])], [_gap_at(1, 4)]))
    assert scope["pending"] is True and scope["fresh"] == ["SREQ-0001"]  # the line is not told from its copy: doubt goes to the stop


def test_a_retold_requirement_finds_no_place_and_the_search_costs_no_more_than_a_pass_over_the_document() -> None:
    lines = [f"FR-{n:05d}. Операция номер {n} обрабатывает запрос и отвечает по документу." for n in range(30000)]
    requirements = [{"source_requirement_id": f"SREQ-{n:04d}", "text": f"Пересказ {n}: слова, которых в документе нет", "provenance": [f"docs/big.md:{n * 15 + 1}"]} for n in range(2000)]
    began = time.process_time()
    places = scope_pause._places(requirements, {"docs/big.md": "\n".join(lines)}, moved=True)
    assert time.process_time() - began < 5 and set(places.values()) == {None}
