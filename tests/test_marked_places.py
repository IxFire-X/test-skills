"""The place a requirement was taken from is read one way: a path with backslashes, a document saved with a BOM and a wrong number of a line do not hide the «TBD» of the line nor the answer to it."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests import test_c12_pause as pause
from tests.helpers_run import api_with_capsys
from tests.test_answers_file import ANSWERS, _scan
from tests.test_c12_pause import DOC, TBD, _mark, _scope
from tools import scope_pause
from tools.pilot_state import derive_state
from tools.requirement_lines import cited_right

ANSWER = f"Ответ к FR-02 ({DOC}, строка 4): 400\n"


def _run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], place: str, *, answers: str | None = None, document: str = TBD) -> Path:
    """A marked run whose marking wrote the «TBD» of the second requirement away and cites *place* for it (and the first line of *answers*)."""
    files = {DOC: document, **({ANSWERS: answers} if answers is not None else {})}
    root = Path(_scan(tmp_path, monkeypatch, capsys, tuple(files), files)[1]["run_root"])
    rows = pause._rows(document)
    if document.startswith("\ufeff"):
        rows = [{**rows[1], "source_requirement_id": "SREQ-0001", "display_order": 1}] * 2
    rows[1].update(text="Поиск по фамилии.", provenance=[place, *([f"{ANSWERS}:1"] if answers is not None else [])])
    monkeypatch.setattr(pause, "_rows", lambda _text: rows[:1] if rows[0] is rows[1] else rows)
    _mark(capsys, root, document, [])
    return root


def _told(root: Path) -> str:
    return re.sub(r" \(«[^»]*»\)(?= —)", "", scope_pause.answers_read(root, str(derive_state(root)["attempts"][-1]["attempt_id"]), derive_state(root)) or "")  # without the first words of the requirement


@pytest.mark.parametrize("place", ["docs\\requirements.md:4", f"{DOC}:5"], ids=["backslashes", "the line below"])
def test_the_mark_of_the_line_is_seen_whatever_the_marking_wrote_of_its_place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], place: str) -> None:
    root = _run(tmp_path, monkeypatch, capsys, place)
    [gap] = _scope(root)["gaps"]
    assert gap["source_requirement_ids"] == ["SREQ-0002"] and "TBD" in gap["missing"], gap


@pytest.mark.parametrize("place", ["docs\\requirements.md:4", f"{DOC}:5"], ids=["backslashes", "the line below"])
def test_the_answer_is_taken_whatever_the_marking_wrote_of_the_place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], place: str) -> None:
    assert "Засчитано: FR-02 — «400»." in _told(_run(tmp_path, monkeypatch, capsys, place, answers=ANSWER))


@pytest.mark.parametrize("saved", ["answers", "document"])
def test_a_file_saved_with_a_bom_reads_as_without_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], saved: str) -> None:
    document, answers, place = TBD, ANSWER, f"{DOC}:4"
    if saved == "document":  # the requirement stands on the first line, right after the sign
        document, answers, place = "\ufeff" + "\n".join(TBD.splitlines()[3:4] + TBD.splitlines()[:3] + TBD.splitlines()[4:]) + "\n", ANSWER.replace("строка 4", "строка 1"), f"{DOC}:1"
    assert "Засчитано: FR-02 — «400»." in _told(_run(tmp_path, monkeypatch, capsys, place, answers=("\ufeff" if saved == "answers" else "") + answers, document=document))


def test_the_same_answer_of_the_marking_is_taken_twice(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _run(tmp_path, monkeypatch, capsys, "docs\\requirements.md:5")
    code, said = api_with_capsys(capsys, ["submit", "--run-root", str(root), "--stage", "context-marker:baseline"])
    assert code == 0, said


def test_a_number_put_right_against_the_order_of_the_requirements_costs_no_retry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = Path(_scan(tmp_path, monkeypatch, capsys, files={DOC: TBD})[1]["run_root"])
    rows = pause._rows(TBD)
    rows[0].update(text=rows[3]["text"])  # the words of the fourth line, cited by the first
    monkeypatch.setattr(pause, "_rows", lambda _text: rows)
    _mark(capsys, root, TBD, [])  # taken


LINES = {"docs/a.md": ["# Т", "FR-1. Срок хранения заказа — TBD.", "FR-2. Лимит попыток входа.", "FR-3. Отмена заказа", "после оплаты запрещена.", "FR-4. Лимит попыток входа."]}


@pytest.mark.parametrize(("text", "cited", "right"), [
    ("Срок хранения заказа.", "docs/a.md:3", "docs/a.md:2"), ("Срок хранения заказа.", "docs/a.md:3 — слова", "docs/a.md:2 — слова"),
    ("Срок хранения заказа.", "docs/a.md:2", "docs/a.md:2"), ("Заказ хранится, срока нет.", "docs/a.md:3", "docs/a.md:3"), ("Лимит попыток входа.", "docs/a.md:2", "docs/a.md:2"),
    ("Отмена заказа после оплаты запрещена.", "docs/a.md:4", "docs/a.md:4"), ("Срок хранения заказа.", "docs/a.md:3-4", "docs/a.md:3-4"), ("Срок хранения заказа.", "docs/a.md:1", "docs/a.md:2"),
    ("Срок хранения заказа.", "docs/b.md:3", "docs/b.md:3")],
    ids=["one line has the words", "the words after the place stay", "right already", "said in other words", "two lines have the words", "a statement of two lines", "a range", "a heading over the words", "another file"])
def test_only_a_place_without_the_words_gives_way_to_the_one_line_that_has_them(text: str, cited: str, right: str) -> None:
    [row] = cited_right([{"text": text, "provenance": [cited]}], LINES)
    assert row["provenance"] == [right]


NEAR = {"docs/a.md": ["# Т", "", "FR-1. Срок хранения заказа — TBD.", "## Раздел про заказы", "FR-2. Лимит попыток входа — TBD.", "### Requirement: Cancel", "The order may be cancelled.", "", "", "", ""]}


@pytest.mark.parametrize(("text", "cited", "right"), [
    ("Срок хранения заказа клиентом.", "docs/a.md:2", "docs/a.md:2"),  # as before: the words are nowhere
    ("Срок хранения заказа.", "docs/a.md:2", "docs/a.md:3"),  # the empty line above the statement
    ("Лимит попыток входа.", "docs/a.md:4", "docs/a.md:5"),  # the heading above it
    ("Раздел про заказы и их отмену.", "docs/a.md:4", "docs/a.md:4"),  # as before
    ("The order may be cancelled.", "docs/a.md:6", "docs/a.md:6"),  # as before: the heading of a requirement of OpenSpec is its place
    ("Срок хранения заказа.", "docs/a.md:10", "docs/a.md:10"),  # as before: an empty line far from the words
], ids=["no words", "an empty line beside", "a heading beside", "a heading of other words", "a heading of OpenSpec", "an empty line far off"])
def test_an_empty_line_or_a_heading_beside_the_words_gives_way_to_them(text: str, cited: str, right: str) -> None:
    [row] = cited_right([{"text": text, "provenance": [cited]}], NEAR)
    assert row["provenance"] == [right]
