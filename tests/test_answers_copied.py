"""The file of questions copied into the file of answers: what the package wrote in it is no answer and no complaint, and a line under a question is the answer to that requirement."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from tools import pause_text, run_report, scope_pause
from tools.pause_text import answer_head

DOC, ANSWERS = "docs/x.md", "docs/otvety.md"
LINES = ["# Блог", "A01 Статью меняет любой вошедший.", "A02 Избранное несуществующей статьи даёт ошибку.", "A03 Теги принимаются списком."]
ROWS: list[dict[str, Any]] = [{"source_requirement_id": f"SREQ-{at:04d}", "text": line, "provenance": [f"{DOC}:{at}"]} for at, line in enumerate(LINES, 1) if not line.startswith("#")]
H1, H2, H3 = (answer_head(DOC, at, LINES[at - 1]) for at in (2, 3, 4))


def _asked(first: str = f"  - {H1}", second: str = f"  - {H2}", pair: str = f"  - {H3}", after: str = "", title: bool = True) -> str:
    """The file of questions as the package writes it, with what the analyst put under each question."""
    top = ["# Вопросы аналитику", "", pause_text.ANSWER_HERE, ""] if title else []
    return "\n".join([
        *top, "## Расхождения кода и требований", "", "- A03: теги", "  - По документу: список", "  - По коду: строка", "  - Почему: документ старее", "  - Места: src/a.ts:1", pair, "",
        "## Главные вопросы — по требованиям A01, A02", "", f"### A01 — {DOC}, строка 2", "- Что неясно: изменить чужую статью может любой.", "  - Вопрос: должен ли это мочь только автор?", first, "",
        f"### A02 — {DOC}, строка 3", "- Что неясно: даёт 500.", "  - Вопрос: какой ответ должен быть?", second, "",
        "## Замечания ревью", "", "Ревью приняло кейсы; это мелочи, кейсы код не менял.", "", "- ТК-1, ТК-2: Шаг 1 проверяется только на ленте.", after])


def _read(answers: str) -> tuple[list[tuple[str, str]], str]:
    """``[(the line of an answer, the number of the requirement it is to)]`` as the pause reads *answers*, and what the person is told where the marking cites every answer."""
    split = {DOC: LINES, ANSWERS: answers.split("\n")}
    found = scope_pause.answers_of(ROWS, split)
    goes = [(split[ANSWERS][first - 1].strip(" \t>*-"), LINES[at - 1].split()[0]) for _path, first, _last, places in found for _doc, at in places]
    rows = [{**row, "provenance": [*row["provenance"], *(f"{ANSWERS}:{first}" for _path, first, _last, places in found if (DOC, int(row["provenance"][0].rpartition(":")[2])) in places)]} for row in ROWS]
    return goes, scope_pause.answers_text(rows, {DOC: "\n".join(LINES), ANSWERS: answers}) or ""


def _taken(answers: str) -> list[tuple[str, str]]:
    goes, said = _read(answers)
    assert "Не засчитано" not in said and "ответами не считаю" not in said and "оставьте один" not in said, said
    return goes


@pytest.mark.parametrize(("answers", "goes"), [
    (_asked(first=f"  - {H1}только автор"), [("только автор", "A01")]),
    (_asked(first=f"  - {H1}\nтолько автор"), [("только автор", "A01")]),
    (_asked(first=f"  - {H1}только автор", second=f"  - {H2}404"), [("только автор", "A01"), ("404", "A02")]),
    (f"### A01 — {DOC}, строка 2\n  - Вопрос: должен ли это мочь только автор?\n  - {H1}только автор\n", [("только автор", "A01")]),
    (_asked(first=f"  - Ответ: только автор\n  - {H1}"), [("только автор", "A01")]),
    (_asked(first=f"  - {H1}\n**только автор**"), [("только автор", "A01")]),
    (_asked(first=f"  - {H1}\n> только автор"), [("только автор", "A01")]),
    (_asked(pair=f"  - {H3}только список"), [("только список", "A03")]),
    (_asked(first="  - Ответ: только автор", second="    404", pair=f"  - {H3}"), [("только автор", "A01"), ("404", "A02")]),
    (_asked(first="", second="", pair="").replace("какой ответ должен быть?\n", "какой ответ должен быть?\n404\n"), [("404", "A02")]),
    (_asked(first=f"  - {H1}только автор\nи администратор"), [("только автор", "A01")]),
], ids=["after the colon", "under the ready line", "two answers", "one block copied", "a line of one's own above the ready line", "in bold", "quoted", "under a disagreement with the code",
        "a file of before, with no ready lines", "a file of before, a bare line", "an answer of two lines"])
def test_an_answer_in_the_copied_file_goes_to_the_requirement_of_its_question(answers: str, goes: list[tuple[str, str]]) -> None:
    found = _taken(answers)
    assert [(words.removeprefix("Ответ: ") if words.startswith("Ответ: ") else words.rpartition("): ")[2] or words, label) for words, label in found] == goes, found


def test_a_file_returned_with_no_answer_says_one_thing_and_not_that_a_line_of_the_package_was_not_taken() -> None:
    goes, said = _read(_asked())  # no project: the copy is read by look
    assert goes == [] and said.split("\n")[1:-1] == _only_no_answer(False), said


def test_dont_know_under_a_ready_line_is_no_answer_as_before() -> None:
    goes, said = _read(_asked(first=f"  - {H1}не знаю"))
    assert "Без ответа: A01." in said and "Не засчитано" not in said, said


def test_an_answers_file_written_by_hand_is_read_as_before() -> None:
    goes, said = _read("# Ответы аналитика\n\nA01: только автор\n")
    assert goes == [("A01: только автор", "A01")] and "Не засчитано" not in said and pause_text.NO_ANSWERS_HERE not in said, said


def test_every_line_the_package_writes_into_its_file_of_questions_reads_as_its_own() -> None:
    """The guard of the whole table: a new line of the file of questions is either told apart here or red."""
    pair = "SREQ-0004: теги — по документу: список; по коду: строка (почему: документ старее; src/a.ts:1)"
    unclear = [{"source_requirement_id": "SREQ-0003", "source": f"№ 3 ({DOC}:3)", "unclear": "даёт 500", "question": "какой ответ должен быть?"},
               {"source_requirement_id": "SREQ-0002", "source": "SREQ-0002", "mark": "TBD", "text": "Статью меняет любой — TBD.", "origin": "document"}]
    facts = {"summary": {"questions": {"top": ["A01"], "names": "A01", "tail": "(всего вопросов 3)"}}, "said": {"SREQ-": {f"SREQ-{at:04d}": f"A0{at - 1}" for at in (2, 3, 4)}, "head": {"SREQ-0002": H1, "SREQ-0003": H2, "SREQ-0004": H3}, "rows": {"A01": ["SREQ-0002"]}},
             "data": {"requirements": [{"code": "A01", "doc": DOC, "line": 2, "ask": [{"what": "изменить статью может любой", "ask": "должен ли только автор?"}]}]}}
    notes = [{"related_ids": ["TC-B1-001"], "severity": "WARNING", "message": "Шаг 1 проверяется только на ленте."}]
    text = run_report._with_main_questions(run_report.analyst_questions([pair, "SREQ-0003: поле — не названо"], notes, unclear=unclear, generated=[{"requirement_ids": ["SREQ-0003"], "question": "какой лимит?"}],
                                                                       heads=facts["said"]["head"], topped={"SREQ-0002"}), facts)
    assert H1 in text and H2 in text and H3 in text, text
    goes, said = _read(text)
    assert goes == [] and "Не засчитано" not in said and "ответами не считаю" not in said, (text, said)


def test_a_line_of_the_package_the_marking_cites_is_no_answer_not_understood() -> None:
    """The marking may cite the question beside the requirement: with no answer under it nothing is said to have been answered."""
    text = _asked()
    at = text.split("\n").index("  - Вопрос: должен ли это мочь только автор?") + 1
    rows = [{**row, "provenance": [*row["provenance"], f"{ANSWERS}:{at}"]} for row in ROWS]
    assert scope_pause.unheard_answers(rows, {DOC: "\n".join(LINES), ANSWERS: text}) == {}


@pytest.mark.parametrize("answers", [
    "# Вопросы аналитику\n\nA01: только автор\n",
    f"# Вопросы аналитику\n\n## Расхождения кода и требований\n\n- A03: теги\n  - По документу: список\n  - По коду: строка\nПо коду: верно\n",
    f"# Вопросы аналитику\n\n## Вопросы генератора\n\n- A02: какой лимит?\n  - двадцать\n",
], ids=["no section under the title", "words of a label without its list mark", "an indented item under a question of the generator"])
def test_what_a_person_wrote_is_never_dropped_in_silence(answers: str) -> None:
    goes, said = _read(answers)
    assert goes or "Не засчитано" in said, said


def _project(root: Path, *asked: str) -> Any:
    """The commands of *root* read its files of questions: the lines written there are the package's own."""
    for number, text in enumerate(asked):
        target = root / ".pilot-runs" / f"r{number}" / "questions-for-analyst.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))
    return scope_pause.reading_for(root)


_AFTER_THE_QUESTION = _asked().replace("только автор?", "только автор? В письме не решено, задумано ли это.")
_SCENARIOS = _asked(after="\n## Требования без кейса в CSV\n\n- A03: ### Requirement: Теги\n#### Scenario: пустой список\n- **WHEN** список пуст\n- **THEN** ответ 400 — в CSV нет кейса\n")
_PICTURES = _asked(after="\n## Картинки в требованиях\n\n- docs/x.md, строка 3: картинку пакет не читает. Есть ли на ней то, чего нет в тексте: обязательные поля, границы?\n")
_BEFORE = _asked().replace(pause_text.ANSWER_HERE, "Отвечайте прямо в документе, в строке требования. Файл ответов otvety.md тоже подойдёт, но тогда все кейсы напишутся заново.")


@pytest.mark.parametrize("indent", [lambda row: "    " + row.strip(), lambda row: row.strip()], ids=["deeper", "at the margin"])
def test_a_file_whose_lists_an_editor_indented_anew_says_only_that_no_answer_was_found(tmp_path: Path, indent: Any) -> None:
    asked = _asked()
    copy = "\n".join(indent(row) if row.lstrip().startswith("- ") else row for row in asked.split("\n"))
    with _project(tmp_path, asked):
        goes, said = _read(copy)
    assert goes == [] and said.split("\n")[1:-1] == [pause_text.NO_ANSWERS_HERE], said


@pytest.mark.parametrize("package", [True, False], ids=["the file is in the project", "brought from outside"])
@pytest.mark.parametrize("asked", [_asked(), _AFTER_THE_QUESTION, _SCENARIOS, _PICTURES, _BEFORE], ids=["as written", "words after the question mark", "a text of OpenSpec", "pictures", "a file of a former version"])
def test_an_untouched_file_says_only_that_no_answer_was_found(tmp_path: Path, asked: str, package: bool) -> None:
    with _project(tmp_path, *([asked] if package else [])):
        goes, said = _read(asked)
    assert goes == [] and said.split("\n")[1:-1] == _only_no_answer(package), said


@pytest.mark.parametrize(("line", "added"), [("только автор?", " да, только автор"), ("даёт 500.", " Должно быть 404")], ids=["after the question", "after what is unclear"])
def test_words_added_to_a_line_of_the_package_are_the_answer_to_its_requirement(tmp_path: Path, line: str, added: str) -> None:
    asked = _asked(first=f"  - {H1}так и есть")
    with _project(tmp_path, asked):
        goes, said = _read(asked.replace(line, line + added))
    assert added.strip() in said and {label for _words, label in goes} == ({"A01"} if "автор" in added else {"A01", "A02"}), (goes, said)


def test_a_line_of_one_s_own_in_a_section_with_no_ready_line_is_told_beside_the_taken_answer(tmp_path: Path) -> None:
    asked = _asked(first=f"  - {H1}так и есть", after="\n## Вопросы генератора\n\n- A02: какой лимит?\n")
    with _project(tmp_path, asked):
        goes, said = _read(asked + "- двадцать символов\n")
    assert [label for _words, label in goes] == ["A01"] and "Не засчитано" in said and "двадцать символов" in said, said


def test_a_file_with_no_ready_line_is_not_told_to_write_after_one(tmp_path: Path) -> None:
    asked = _asked(first="", second="", pair="")
    with _project(tmp_path, asked):
        _goes, said = _read(asked)
    assert said.split("\n")[1:-1] == [pause_text.NO_ANSWERS], said


def test_many_headings_of_a_file_written_by_hand_are_named_and_the_words_of_the_reading_stay() -> None:
    said = pause_text.answers_said("docs/otvety.md", [("A01", "30 дней")], [], [], (), [f"Раздел {at}" for at in range(23)], (), [pause_text.NO_ANSWERS_HERE]).split("\n")
    assert said[2].endswith("ещё 3.") and said[3] == pause_text.NO_ANSWERS_HERE and all(len(line) > 1 for line in said), said


@pytest.mark.parametrize(("tail", "goes"), [(" Кейс на это требование не написан.", []), (" Кейс на это требование не написан. 404", [("404", "A02")])], ids=["the words of the package alone", "with an answer after them"])
def test_words_the_package_itself_adds_to_a_line_are_no_words_of_the_person(tmp_path: Path, tail: str, goes: list[tuple[str, str]]) -> None:
    asked = _asked()
    with _project(tmp_path, asked):  # the file of this run holds the line without them: the copy was made of another one
        found, said = _read(asked.replace("какой ответ должен быть?", "какой ответ должен быть?" + tail))
    assert [label for _words, label in found] == [label for _words, label in goes] and all(f"«{words}»" in said for words, _label in goes) and "не написан" not in said, (found, said)  # the reader gives the raw line


def test_a_copy_whose_file_is_gone_is_not_read_by_the_files_of_other_runs(tmp_path: Path) -> None:
    other = "# Вопросы аналитику\n\n## Неясности в требованиях\n\n- Требование и источник: A09 (docs/z.md:2)\n  - Что неясно: другое.\n  - Вопрос: другой вопрос?\n  - Места: src/a.ts:1\n"
    with _project(tmp_path, other):  # a list of that file begins as a list of this one: nothing of a copy of another file is said to be added
        goes, said = _read(_asked(first=f"  - {H1}только автор").replace("Места: src/a.ts:1", "Места: src/a.ts:1, src/b.ts:2"))
    assert [(words.rpartition("): ")[2], label) for words, label in goes] == [("только автор", "A01")] and "Не засчитано" not in said, (goes, said)


def test_words_added_to_a_line_of_a_copy_of_the_project_are_of_its_block_though_another_line_was_edited(tmp_path: Path) -> None:
    asked = _asked(first=f"  - {H1}так и есть")
    with _project(tmp_path, asked):  # a line edited in the middle: the copy stays one of a file of the project
        goes, said = _read(asked.replace("даёт 500.", "даёт 500. Должно быть 404").replace("может любой.", "может кто угодно."))
    assert [label for _words, label in goes] == ["A01", "A02"] and "«Должно быть 404»" in said and "строка пакета изменена" in said, (goes, said)


# a line that names its requirement itself goes to it wherever it stands: the block above gives it nothing.  A section of lines of the package ends at a heading it does not write and at such a
# line; what follows is the person's words
_BLOCKS = _asked(first=f"  - {H1}только автор").partition("\n## Замечания ревью")[0]  # the last lines of the file are the block of A02
_REVIEWED = _asked(first=f"  - {H1}только автор")
_CHECKED = "\n## Проверьте: кейсы после обновления\n\n- строка 2 — переписан: «Статью меняет автор» → «Статью меняет владелец»\n- без изменений: 3 — строки 3–5; вне документов: 1 — см. раздел ниже\n"
_NO_CASE = "\n## Требования без кейса в CSV\n\n- A03: Теги принимаются списком. — в CSV нет кейса; генератор пишет под него новый кейс — проверьте его\n"
_OUTSIDE = "\n## Кейсы CSV вне документов\n\n- строка 5 — кейс не проверяет ни одно требование документов; оставить его?\n"
_GENERATOR = "\n## Вопросы генератора\n\n- A02 (строка 3): какой лимит?\n"
_NUMBERED = _BLOCKS.replace("### A01 —", "### № 1 —").replace("### A02 —", "### № 2 —")
_BOTH = {"A01": "только автор", "A03": "только список"}
_KNOWN = pytest.mark.parametrize("package", [True, False], ids=["the file is in the project", "brought from outside"])


def _heard(said: str) -> dict[str, str]:
    """``{number of a requirement: words}`` of what the person is told was taken."""
    return dict(re.findall(r"(A0\d) \(«[^»]*»\) — «([^»]*)»", "".join(line for line in said.split("\n") if line.startswith("Засчитано: "))))


def _only_no_answer(package: bool) -> list[str]:
    """What is said of a copy with no answer: that there is none — and of a copy of a file the project has not, the contract of such a copy and how many were counted."""
    return [pause_text.NO_ANSWERS_HERE] if package else [pause_text.FOREIGN_COPY, pause_text.NONE_COUNTED]


def _as_the_person_reads(root: Path, asked: str, answers: str, package: bool) -> tuple[list[tuple[str, str]], str]:
    with _project(root, *([asked] if package else [])):
        return _read(answers)


@_KNOWN
@pytest.mark.parametrize(("asked", "answers"), [
    (_BLOCKS, _BLOCKS + "\nA03: только список\n"),
    (_BLOCKS, _BLOCKS.replace("### A02 —", "A03: только список\n\n### A02 —")),
    (_BLOCKS, _BLOCKS + "\n## Мои ответы\n\nA03: только список\n"),
    (_BLOCKS, _BLOCKS + "\nпо A03: только список\n"),
    (_BLOCKS, _BLOCKS + "\nОтвет A03 — только список\n"),
    (_BLOCKS, _BLOCKS + "\n**A03**: только список\n"),
    (_BLOCKS, _BLOCKS + "\n[A03]: только список\n"),
    (_BLOCKS, _BLOCKS + "\n\u041003: только список\n"),  # the letter typed in the Russian layout
    (_BLOCKS, _BLOCKS + "\nОтвет к A03 (docs/x.md, строка 4): только список\n"),
    (_REVIEWED, _REVIEWED + "\nA03: только список\n"),
    (_REVIEWED, _REVIEWED + "\n## Ответы\n\nA03: только список\n"),
    (_REVIEWED + _CHECKED, _REVIEWED + _CHECKED + "\nA03: только список\n"),
    (_REVIEWED + _NO_CASE, _REVIEWED + _NO_CASE + "\nA03: только список\n"),
    (_REVIEWED + _OUTSIDE, _REVIEWED + _OUTSIDE + "\nA03: только список\n"),
    (_REVIEWED + _GENERATOR, _REVIEWED + _GENERATOR + "\n- A03: только список\n"),
], ids=["at the end", "between two blocks", "under a heading of one's own", "led by «по»", "led by «Ответ»", "the number in bold", "the number in brackets", "the number in Russian letters",
        "a head written by hand", "after the notes of the review", "under a heading after the notes", "after the checked cases", "after the requirements with no case", "after the rows outside",
        "a list of one's own after the questions of the generator"])
def test_a_line_that_names_its_requirement_goes_to_it_wherever_it_stands(tmp_path: Path, asked: str, answers: str, package: bool) -> None:
    _goes, said = _as_the_person_reads(tmp_path, asked, answers, package)
    assert _heard(said) == _BOTH and "Не засчитано" not in said, said


@_KNOWN
@pytest.mark.parametrize(("line", "heard"), [
    ("№ 1: и администратор", {"A01": "только автор"}),
    ("№ 1 — и администратор", {"A01": "только автор"}),
], ids=["a colon", "a dash"])
def test_a_line_that_names_the_number_of_the_package_goes_to_the_block_of_that_number(tmp_path: Path, line: str, heard: dict[str, str], package: bool) -> None:
    goes, said = _as_the_person_reads(tmp_path, _NUMBERED, f"{_NUMBERED}\n{line}\n", package)
    assert [label for _words, label in goes] == ["A01", "A01"] and "и администратор" in said and "оставьте один" in said, (goes, said)


@_KNOWN
@pytest.mark.parametrize(("asked", "line"), [
    (_NUMBERED, "№ 9: пятьсот"),
    (_BLOCKS, "A09: пятьсот"),
    (_BLOCKS, "строка 4: пятьсот"),
    (_BLOCKS, "A03, A09: пятьсот"),
    (_NUMBERED, "1: пятьсот"),
    (_NUMBERED, "#1 — пятьсот"),
    (_BLOCKS, "SREQ-0003: пятьсот"),
    (_BLOCKS, "> SREQ-0001: пятьсот"),
    (_BLOCKS, "- CREQ-B1-004: пятьсот"),
    (_BLOCKS, "\nОстальное обсудим, пятьсот."),
], ids=["a number of the package with no block", "a number the run has not", "a line of a requirement", "two numbers with a comma", "a number of a block with no sign", "a number of a block with a hash",
        "a number of the package's own record", "the same quoted", "the same as an item", "a phrase after a blank line at the end"])
def test_a_line_that_names_what_cannot_be_placed_is_told_and_given_to_nobody(tmp_path: Path, asked: str, line: str, package: bool) -> None:
    goes, said = _as_the_person_reads(tmp_path, asked, f"{asked}\n{line}\n", package)
    assert [label for _words, label in goes] == ["A01"] and "Не засчитано" in said and "пятьсот" in said, (goes, said)


@_KNOWN
@pytest.mark.parametrize("line", ["403: чужой комментарий не виден", "1. только автор", "как в A01", "по A01 вопросов нет", "строка 9: пустая", "UTF-8, не иначе", "10:00 по Москве"],
                         ids=["a status with a colon", "an item of a list", "another one referred to", "another one named in passing", "a line of an answer", "a word with a digit", "a time"])
def test_an_ordinary_line_under_a_question_is_the_answer_to_it(tmp_path: Path, line: str, package: bool) -> None:
    goes, said = _as_the_person_reads(tmp_path, _BLOCKS, f"{_BLOCKS}{line}\n", package)
    assert [label for _words, label in goes] == ["A01", "A02"] and "Не засчитано" not in said, (goes, said)


@_KNOWN
def test_a_phrase_set_apart_at_the_end_is_no_part_of_the_answer_above_it(tmp_path: Path, package: bool) -> None:
    goes, said = _as_the_person_reads(tmp_path, _BLOCKS, _BLOCKS.replace(H2, H2 + "в архив") + "\nОстальное обсудим, пятьсот.\n", package)
    assert _heard(said) == {"A01": "только автор", "A02": "в архив"} and "Не засчитано" in said and "пятьсот" in said, (goes, said)


@_KNOWN
def test_words_after_a_blank_line_between_blocks_are_of_the_block_above(tmp_path: Path, package: bool) -> None:
    answers = _asked(first="\nтолько автор\n", second=f"  - {H2}в архив")
    goes, said = _as_the_person_reads(tmp_path, _asked(), answers, package)
    assert [label for _words, label in goes] == ["A01", "A02"] and "Не засчитано" not in said, (goes, said)


@pytest.mark.parametrize("answers", [
    _REVIEWED + _GENERATOR + "- хоть одна\n",
    (_REVIEWED + _GENERATOR).replace("какой лимит?", "какой лимит? Хоть одна"),
    _REVIEWED.replace("только на ленте.", "только на ленте.\n  Хоть одна, проверьте."),
    _REVIEWED + "\n## Ответы\n\n- хоть одна\n",
    _REVIEWED + _CHECKED + "\nХоть одна.\n",
    _BLOCKS + "\n## Ещё от меня\n\nХоть одна.\n",
    _REVIEWED + _GENERATOR + "- A03: хоть одна\n",
    _REVIEWED.replace("какой ответ должен быть?", "какой ответ должен быть? Хоть одна"),
    _REVIEWED + "\n## Прочее\n\n- docs/x.rst:19: декораторы не описаны\n- хоть одна, не больше\n",
    _REVIEWED.replace("какой ответ должен быть?", "вчера, сегодня, завтра Хоть одна"),
    _REVIEWED + "\n- SREQ-0008: хоть одна\n",
    _REVIEWED + "\n- хоть одна, не больше\n",
    _REVIEWED + "\n## Прочее\n\n- SREQ-0001: код отвечает иначе\n\n- SREQ-0008: хоть одна\n",
], ids=["an item under the questions of the generator", "in the line of a question of the generator", "a reply under a note of the review", "an item under a heading of one's own",
        "a line after the checked cases", "a line under a heading after the blocks", "an item with a number right under a question of the generator",
        "at the end of the line of a question of a block", "an item under «Прочее»",
        "after a question that ends with no sign",
        "an item of one's own after a blank line under the notes", "the same with no number", "an item of one's own after a blank line under «Прочее»"])
def test_words_of_a_copy_brought_from_outside_are_never_dropped_in_silence(tmp_path: Path, answers: str) -> None:
    goes, said = _as_the_person_reads(tmp_path, "", answers, False)
    assert [label for _words, label in goes] == ["A01"] and "оть одна" in said and pause_text.NO_ANSWERS not in said and pause_text.NO_ANSWERS_HERE not in said, (goes, said)


@_KNOWN
def test_an_untouched_file_with_every_section_says_only_that_no_answer_was_found(tmp_path: Path, package: bool) -> None:
    notes = "Замечания ревью после доработки. Это мелочи; кейсы код не менял.\n\n- A01 (к сведению): проверено только раз.\n- A01, ТК-2: шаг один.\n- 4.2.4, ТК-13: текст отказа не назван.\n- [WARNING X] A01: не проверено.\n"
    asked = _asked() + "\n" + notes + _CHECKED + _NO_CASE + _OUTSIDE + _GENERATOR + "- № 1, № 2: какой из двух?\n- A02 (строка 3): что тогда?\n- CREQ-B1-004: документ этого не говорит.\n"
    asked += "\n## Прочее\n\n- SREQ-0001: код отвечает иначе\n- docs/x.rst:19: декораторы не описаны\n- план нагрузки (строка 100): проверок нет\n- модуль-ядро (ChargeTimeType) — коды нигде не названы\n"
    asked += "\n## Требования без кейса в CSV\n\n- A03: ### Requirement: Теги\n    - Вопрос: вчера, сегодня, завтра\n- код не анализировался: карта кода даёт только пути — sources пуст\n"
    goes, said = _as_the_person_reads(tmp_path, asked, asked, package)
    assert goes == [] and said.split("\n")[1:-1] == _only_no_answer(package), said


@_KNOWN
def test_a_number_of_the_block_it_stands_under_is_an_answer_to_it(tmp_path: Path, package: bool) -> None:
    goes, said = _as_the_person_reads(tmp_path, _NUMBERED, f"{_NUMBERED}2: пятьсот\n", package)
    assert [label for _words, label in goes] == ["A01", "A02"] and "Не засчитано" not in said, (goes, said)


@_KNOWN
def test_a_line_of_another_requirement_above_a_ready_line_leaves_the_answer_under_it_where_it_was(tmp_path: Path, package: bool) -> None:
    answers = _asked(first=f"  A03: только список\n  - {H1}\n\nтолько автор")
    _goes, said = _as_the_person_reads(tmp_path, _asked(), answers, package)
    assert _heard(said) == _BOTH and "Не засчитано" not in said, said


@_KNOWN
@pytest.mark.parametrize("mark", ["* ", "• ", "+ "], ids=["a star", "a bullet", "a plus"])
def test_a_copy_whose_list_marks_an_editor_changed_reads_as_the_copy(tmp_path: Path, mark: str, package: bool) -> None:
    asked = _asked()
    copy = re.sub(r"(?m)^(\s*)- ", rf"\g<1>{mark}", _asked(first=f"  - {H1}только автор"))
    goes, said = _as_the_person_reads(tmp_path, asked, copy, package)
    assert [label for _words, label in goes] == ["A01"] and _heard(said) == {"A01": "только автор"} and "Не засчитано" not in said, (goes, said)


_CONTRACT = "Это копия файла вопросов, которого в проекте нет"


@pytest.mark.parametrize(("answers", "package", "said_once"), [
    (_BLOCKS, False, 1),
    (_BLOCKS + "\nA03: только список\n", False, 1),
    (_BLOCKS.replace("даёт 500.", "даёт всегда 500."), True, 0),
    (_BLOCKS, True, 0),
    ("A01: только автор\n", False, 0),
    ("A01: только автор\n", True, 0),
], ids=["a copy of a file the project has not", "with answers of one's own", "a word of a line of the package edited", "a copy of a file of the project", "a file written by hand, no file of questions", "written by hand beside one"])
def test_the_contract_of_a_copy_of_a_file_the_project_has_not_is_said_once_and_of_no_other(tmp_path: Path, answers: str, package: bool, said_once: int) -> None:
    _goes, said = _as_the_person_reads(tmp_path, _BLOCKS, answers, package)
    assert said.count(_CONTRACT) == said_once, said


def test_two_copies_of_files_the_project_has_not_say_the_contract_once(tmp_path: Path) -> None:
    with _project(tmp_path):
        split = {DOC: "\n".join(LINES), ANSWERS: _BLOCKS, "docs/more/otvety.md": _BLOCKS}
        said = scope_pause.answers_text(ROWS, split) or ""
    assert said.count(_CONTRACT) == 1, said


_FULL = (_asked(first=f"  - {H1}только автор") + "\n" + _CHECKED + _NO_CASE + _OUTSIDE + _GENERATOR + "\n## Прочее\n\n- SREQ-0001: код отвечает иначе\n")


def _with(after: str, line: str) -> str:
    """The file of questions with *line* under the line that begins with *after*."""
    rows = _FULL.split("\n")
    at = next(number for number, row in enumerate(rows) if row.startswith(after))
    return "\n".join([*rows[:at + 1], line, *rows[at + 1:]])


_WRITTEN = pytest.mark.parametrize("answers", [
    _with("- ТК-1, ТК-2:", "- согласна, пятьсот"),
    _with("- SREQ-0001:", "- это уже исправили в api.py, пятьсот"),
    _with("- A03: Теги", "эти два сняты с релиза, пятьсот"),
    _FULL.replace("какой ответ должен быть?", "какой ответ должен быть? Пятьсот пятьсот."),
], ids=["an item under the notes of review", "an item under «Прочее» with a file", "a line under «Требования без кейса»", "after the question, with a period"])


@_WRITTEN
def test_a_copy_of_a_file_the_project_has_not_never_says_that_there_is_no_answer(tmp_path: Path, answers: str) -> None:
    _goes, said = _as_the_person_reads(tmp_path, _FULL, answers, False)
    assert said.count(_CONTRACT) == 1 and "Ответов в файле нет" not in said, said


@pytest.mark.parametrize("answers", [
    _with("- ТК-1, ТК-2:", "- согласна, пятьсот"),
    _with("- SREQ-0001:", "- это уже исправили в api.py, пятьсот"),
    _with("- A03: Теги", "эти два сняты с релиза, пятьсот"),
], ids=["an item under the notes of review", "an item under «Прочее» with a file", "a line under «Требования без кейса»"])
def test_a_copy_of_a_file_of_the_project_stays_one_after_a_word_of_a_line_of_the_package_is_edited(tmp_path: Path, answers: str) -> None:
    goes, said = _as_the_person_reads(tmp_path, _FULL, answers.replace("даёт 500.", "даёт всегда 500."), True)
    edited = [row for row in said.split("\n") if "даёт всегда 500" in row]
    assert "пятьсот" in said and _CONTRACT not in said and len(edited) == 1 and "строка пакета изменена" in edited[0], (goes, said)
    assert [label for _words, label in goes] == ["A01"], (goes, said)


@_KNOWN
def test_a_block_whose_heading_the_person_edited_still_takes_the_answer_under_it(tmp_path: Path, package: bool) -> None:
    answers = _BLOCKS.replace(f"### A02 — {DOC}, строка 3", f"### A02 (срочно) — {DOC}, строка 3") + "пятьсот\n"
    goes, said = _as_the_person_reads(tmp_path, _BLOCKS, answers, package)
    assert [label for _words, label in goes] == ["A01", "A02"], (goes, said)


@_KNOWN
@pytest.mark.parametrize("line", ["- SREQ-0016: пятьсот", "> SREQ-0066: пятьсот", "SREQ-0009: пятьсот", "Ответ к SREQ-0009: пятьсот"], ids=["as an item", "quoted", "as a line", "under a head"])
def test_a_line_that_names_a_record_of_the_package_is_told_why_it_goes_to_nobody(tmp_path: Path, line: str, package: bool) -> None:
    goes, said = _as_the_person_reads(tmp_path, _BLOCKS, f"{_BLOCKS}\n{line}\n", package)
    told = [row for row in said.split("\n") if "пятьсот" in row]
    assert [label for _words, label in goes] == ["A01"] and len(told) == 1 and "номер записи пакета меняется от прогона к прогону" in told[0], (goes, said)


@pytest.mark.parametrize("line", ["- SREQ-0016: пятьсот", "CREQ-B1-004: пятьсот"], ids=["a record of the marking", "a record of the plan"])
def test_the_same_in_a_file_written_by_hand(tmp_path: Path, line: str) -> None:
    _goes, said = _as_the_person_reads(tmp_path, _BLOCKS, f"A01: только автор\n{line}\n", False)
    assert "номер записи пакета меняется от прогона к прогону" in said, said


def test_any_other_number_that_cannot_be_placed_keeps_its_reason(tmp_path: Path) -> None:
    _goes, said = _as_the_person_reads(tmp_path, _BLOCKS, f"{_BLOCKS}\nR09: пятьсот\n", True)
    assert "не видно, на какое требование он отвечает" in said and "номер записи" not in said, said


def test_a_copy_that_differs_in_two_labelled_lines_is_of_a_file_the_project_has_not(tmp_path: Path) -> None:
    answers = _BLOCKS.replace("даёт 500.", "даёт всегда 500.").replace("может любой.", "может кто угодно.")
    goes, said = _as_the_person_reads(tmp_path, _BLOCKS, answers, True)
    assert said.count(_CONTRACT) == 1 and [label for _words, label in goes] == ["A01"], (goes, said)

