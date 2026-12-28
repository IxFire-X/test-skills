"""The lines of a document are the ones an editor numbers: only LF ends one.  U+2028, U+2029, NEL, VT, FF and a lone CR stay inside their line, so the number under a quote,
the section of a heading and the line of a requirement are the ones the person sees."""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import assemble_sections, doc_sections, requirement_lines, scope_pause
from tools.pause_text import answer_head

BREAKS = pytest.mark.parametrize("mark", ["\u2028", "\u2029", "\x85", "\x0b", "\x0c", "\r"], ids=["U+2028", "U+2029", "NEL", "VT", "FF", "CR"])


def _text(mark: str) -> str:
    """Seven lines: the heading of the section on line 5, FR-2 on line 6, FR-3 on line 7."""
    return f"# Возвраты\n\nпервая{mark}вторая\n\n## Деньги\nFR-2. Срок возврата — TBD.\nFR-3. Возврат черновика запрещён.\n"


def _rows() -> list[dict]:
    return [{"source_requirement_id": "SREQ-0002", "text": "Срок возврата", "provenance": ["docs/a.md:6"]},
            {"source_requirement_id": "SREQ-0003", "text": "Возврат черновика запрещён.", "provenance": ["docs/a.md:7"]}]


@BREAKS
def test_the_lines_of_a_document_are_those_of_its_editor(mark: str) -> None:
    lines = requirement_lines.document_lines(_text(mark).encode("utf-8"))
    assert len(lines) == 7 and lines[5].startswith("FR-2") and lines[6].startswith("FR-3")


@BREAKS
def test_a_heading_keeps_its_line(mark: str) -> None:
    assert doc_sections.headings(_text(mark)) == [(1, 1, "Возвраты"), (5, 2, "Деньги")]


@BREAKS
def test_a_view_of_a_section_keeps_the_lines_of_the_file(mark: str) -> None:
    text = _text(mark)
    shown = doc_sections.view(text, doc_sections.find_section(text, "Деньги"), "docs/a.md").split("\n")
    assert len(shown) == 8 and shown[5].startswith("FR-2")


@BREAKS
def test_the_mark_of_an_unset_result_stays_on_its_requirement(mark: str) -> None:
    assert set(scope_pause.unset_marks(_rows(), {"docs/a.md": _text(mark)})) == {"SREQ-0002"}


@pytest.mark.parametrize("answer, unset", [("Ответ к FR-2 (docs/a.md, строка 6): 14 дней.\n", set()), ("Ответ к FR-2 (docs/a.md, строка 6): уточнить у аналитика.\n", {"SREQ-0002"}),
                                            ("Ответ к FR-2 (docs/a.md, строка 9): 14 дней.\n", set()), ("Ответ (docs/a.md, строка 6): 14 дней.\n", set()),
                                            ("Ответ к FR-3 (docs/a.md, строка 7): 14 дней.\n", {"SREQ-0002"}), ("Срок — 14 дней.\n", {"SREQ-0002"}),
                                            ("Ответ к FR-3 (docs/a.md, строка 6): 14 дней.\n", {"SREQ-0002"}), ("Ответ к FR-2 (docs/a.md, строка 6):\n", {"SREQ-0002"}),
                                            ("Ответ к FR-2 (docs/a.md, строка 6): не знаю.\n", {"SREQ-0002"}), ("Ответ к FR-2 (docs/a.md, строка 6): срок — пока не знаю\n", {"SREQ-0002"}),
                                            ("Ответ к FR-2 (docs/a.md, строка 6): нет ответа от сервиса 30 секунд — ошибка.\n", set()),
                                            ("FR-2: 14 дней.\n", set()), ("- **FR-2** — 14 дней.\n", set()), ("FR-2 (docs/a.md, строка 6): 14 дней.\n", set()),
                                            ("Ответ к FR-2 (docs/a.md, строка 6):\n14 дней.\n", set()), ("Ответ к FR-2 (docs/a.md, строка 6): 14 дней; кто решил — не знаю.\n", set()),
                                            ("FR-3: 14 дней.\n", {"SREQ-0002"}), ("Ответ к FR-2 (docs/a.md, строка 6):\nОтвет к FR-3 (docs/a.md, строка 7): 14 дней.\n", {"SREQ-0002"}),
                                            ("Ответ к FR-2 (docs/a.md, строка 6): 14 дней, но точно не знаю\n", {"SREQ-0002"}),
                                            ("FR-2: какой срок возврата? Не знаю.\n", {"SREQ-0002"}), ("FR-2: какой срок возврата? 14 дней.\n", set()),
                                            ("FR-2: какой срок возврата?\n14 дней.\n", set()), ("FR-2: какой срок возврата?\n", {"SREQ-0002"}),
                                            ("Ответ к FR-2 (docs/a.md, строка 6): **не знаю**\n", {"SREQ-0002"}), ("FR-2: _не знаю_\n", {"SREQ-0002"}), ("FR-2: «не знаю»\n", {"SREQ-0002"}),
                                            ("| FR-2 | не знаю |\n", {"SREQ-0002"}), ("| FR-2 | 14 дней |\n", set()), ("| FR-2 | |\n", {"SREQ-0002"}),
                                            ("## FR-2 Срок возврата\nне знаю\n", {"SREQ-0002"}), ("## FR-2 Срок возврата\n\n14 дней.\n", set()),
                                            ("## FR-2 Срок возврата\n## FR-3 Имя\n14 дней.\n", {"SREQ-0002"}),
                                            ("FR-2: Срок возврата\n", {"SREQ-0002"}), ("FR-2. **Срок** возврата\n14 дней.\n", set()), ("FR-2: Срок возврата — 14 дней\n", set())])
def test_an_answer_of_the_file_of_answers_stands_for_the_line_it_answers(answer: str, unset: set[str]) -> None:
    """The document keeps its «TBD», the person answered beside it: the requirement gets its cases.  An answer that is itself unclear,
    one to another requirement and «не знаю» change nothing: the model names the lines, and only the head of the answer says what it answers."""
    rows = _rows()
    rows[0] = {**rows[0], "text": "Срок возврата — 14 дней", "provenance": ["docs/a.md:6", "docs/otvety.md:1"]}
    assert set(scope_pause.unset_marks(rows, {"docs/a.md": _text(" "), "docs/otvety.md": answer})) == unset


@BREAKS
def test_a_requirement_of_an_edited_document_is_found_on_its_line(mark: str) -> None:
    assert scope_pause._places(_rows(), {"docs/a.md": _text(mark)}, moved=True)["SREQ-0003"] == ("docs/a.md", 7)


@BREAKS
def test_the_last_section_ends_on_the_last_line(mark: str) -> None:
    assert doc_sections.find_section(_text(mark), "Деньги")[2:] == (5, 7)


@BREAKS
def test_the_intro_a_view_hides_is_counted_in_the_same_lines(mark: str) -> None:
    text = _text(mark)
    assert doc_sections.left_out_parts(text, [doc_sections.find_section(text, "Деньги")])[0] == (3, 3)


@BREAKS
def test_a_requirement_found_without_its_markup_is_on_its_line(mark: str) -> None:
    text = _text(mark).replace("Возврат черновика", "**Возврат** черновика")
    assert scope_pause._places(_rows(), {"docs/a.md": text}, moved=True)["SREQ-0003"] == ("docs/a.md", 7)


@BREAKS
def test_a_run_that_named_the_whole_file_covers_all_its_lines(mark: str, tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "a.md").write_bytes(_text(mark).encode("utf-8"))
    assert assemble_sections._covers(tmp_path, {"csv": None, "docs": ["docs/a.md"]}, "docs/a.md", _text(mark), 1, 7)


def test_a_section_counts_the_numbers_of_its_own_lines() -> None:
    text = "вводная\u2028ещё\u2028ещё\n## A\nFR-1. x\n## B\nFR-2. y\n"
    assert doc_sections.split_sections(text, [3, 5], 1) == [("A", 1), ("B", 1)]


def test_the_whole_document_of_the_assembly_has_the_lines_of_the_editor(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "a.md").write_bytes(_text("\u2028").encode("utf-8"))
    rel, leaves = assemble_sections._leaves(tmp_path, "docs/a.md")
    assert rel == "docs/a.md" and [(first, last) for _title, first, last, _number in leaves] == [(1, 7)]


def test_windows_line_ends_end_a_line_as_before() -> None:
    assert requirement_lines.document_lines(b"\xef\xbb\xbfa\r\n\r\nb\r\n") == ["a", "", "b"]


def test_a_file_with_no_lf_at_all_ends_its_lines_at_cr() -> None:
    text = _text("").replace("\n", "\r")
    lines = requirement_lines.document_lines(text.encode("utf-8"))
    assert len(lines) == 7 and lines[5].startswith("FR-2")
    assert doc_sections.find_section(text, "Деньги")[2:] == (5, 7)


PHONE, TERM = "FR-1. Телефон владельца хранится. Срок хранения — TBD.", "FR-1. Срок хранения — 30 дней или 60 — TBD."


@pytest.mark.parametrize(("document", "answer", "at", "heard"), [
    (PHONE, "## FR-1\nТелефон владельца хранится.", 1, False), (PHONE, "## FR-1\nТелефон владельца хранится.", 2, False), (PHONE, "Ответ к FR-1 (docs/a.md, строка 1): телефон владельца хранится.", 1, False),
    (PHONE, "Ответ (docs/a.md, строка 1): Телефон владельца хранится. Срок хранения", 1, False), (PHONE, "| FR-1 | Телефон владельца хранится | |", 1, False), (PHONE, "FR-1: Срок хранения", 1, False),
    (PHONE, "FR-1: телефон владельца", 1, False), (PHONE, "FR-1. Телефон владельца хранится. Срок хранения — 30 дней.", 1, True), (PHONE, "## FR-1\nТелефон владельца хранится.\n30 дней.", 1, True),
    (TERM, "FR-1: 30 дней", 1, True), (TERM, "FR-1: 60", 1, True), (TERM, "Ответ к FR-1 (docs/a.md, строка 1): 30 дней или 60", 1, True), (TERM, "FR-1: Срок хранения — 30 дней или 60", 1, False),
    ("FR-1. Срок хранения — TBD.", "FR-1: 30-дневный срок хранения", 1, True), ("FR-1. Срок хранения — TBD.", "Ответ к FR-1 (docs/a.md, строка 1): 30-дневный срок хранения", 1, True),
    ("FR-1. Срок хранения — TBD.", "Ответ к FR-1 (docs/a.md, строка 1): FR-1. Срок хранения", 1, False),
    ("FR-1. Удаление разрешено? TBD", "Ответ к FR-1 (docs/a.md, строка 1): удаление разрешено", 1, True), ("FR-1. Удаление разрешено? TBD", "Ответ к FR-1 (docs/a.md, строка 1): удаление разрешено?", 1, False),
    ("FR-1. Какой срок хранения? TBD", "FR-1: какой срок хранения", 1, False),
    ("FR-1. Срок — 30 дней — TBD", "Ответ к FR-1 (docs/a.md, строка 1): Срок — 30 дней", 1, False), ("FR-1. Срок — 30 дней — TBD", "Ответ к FR-1 (docs/a.md, строка 1): да, срок — 30 дней", 1, True),
    ("FR-1. Статус 409 или 400 — TBD.", "FR-1: Статус 409", 1, True), ("FR-1. 50 попыток или меньше — TBD.", "FR-1: 5", 1, True),
    ("FR-1. Оплата: банковская карта; наличный расчёт — TBD.", "Ответ к FR-1 (docs/a.md, строка 1): банковская карта", 1, True)])
def test_an_answer_says_what_the_requirement_does_not_or_one_value_of_it(document: str, answer: str, at: int, heard: bool) -> None:
    """The requirement copied under its heading, after the head of an answer or into a table lifted its «TBD»; «30 дней» out of «30 дней или 60» did not."""
    rows = [{"source_requirement_id": "SREQ-0001", "text": "Телефон владельца хранится.", "provenance": ["docs/a.md:1", f"docs/otvety.md:{at}"]}]
    texts = {"docs/a.md": document + "\n", "docs/otvety.md": answer + "\n"}
    assert (scope_pause.unset_marks(rows, texts) == {}) is heard


@pytest.mark.parametrize("answer, why", [
    ("Срок — 14 дней.\n", scope_pause.WHOSE), ("30 дней.\n", scope_pause.WHOSE), ("Ответ к FR-9 (docs/a.md, строка 6): 14 дней.\n", scope_pause.WHOSE),
    ("Ответ к FR-2 (docs/a.md, строка 6):\n", scope_pause.NO_WORDS), ("Ответ к FR-2 (docs/a.md, строка 6): 14 дней, но точно не знаю\n", scope_pause.DOUBT.format("не знаю")),
    ("Ответ к FR-2 (docs/a.md, строка 6): Не знаю точно, наверное 30 дней\n", scope_pause.DOUBT.format("не знаю")), ("Ответ к FR-2 (docs/a.md, строка 6): не знаю.\n", None), ("Ответ к FR-2 (docs/a.md, строка 6): срок — пока не знаю\n", None), ("Ответ к FR-3 (docs/a.md, строка 7): 14 дней.\n", None),
    ("FR-2: 14 дней.\n", None)])
def test_an_answer_the_code_did_not_understand_is_told_and_no_other(answer: str, why: str | None) -> None:
    rows = _rows()
    rows[0] = {**rows[0], "provenance": ["docs/a.md:6", "docs/otvety.md:1"]}
    found = scope_pause.unheard_answers(rows, {"docs/a.md": _text(" "), "docs/otvety.md": answer})
    found.pop("SREQ-0003", None)  # the answer to FR-3 was cited for FR-2: that is said of FR-3
    assert found == ({} if why is None else {"SREQ-0002": ("docs/otvety.md", 1, why, "Ответ к FR-2 (docs/a.md, строка 6, «Срок возврата — TBD.»): …")})


def test_the_words_of_an_answer_named_without_its_head_are_of_the_head_above() -> None:
    rows = _rows()
    rows[0] = {**rows[0], "text": "Срок возврата — 14 дней", "provenance": ["docs/a.md:6", "docs/otvety.md:2"]}
    texts = {"docs/a.md": _text(" "), "docs/otvety.md": "Ответ к FR-2 (docs/a.md, строка 6):\n14 дней.\n"}
    assert scope_pause.unset_marks(rows, texts) == {} == scope_pause.unheard_answers(rows, texts)


@pytest.mark.parametrize("head", ["## FR-2 Срок возврата", "FR-2:", "FR-2: какой срок возврата?"])
def test_the_words_of_an_answer_are_of_the_heading_the_number_or_the_question_above(head: str) -> None:
    rows = _rows()
    rows[0] = {**rows[0], "text": "Срок возврата — 14 дней", "provenance": ["docs/a.md:6", "docs/otvety.md:2"]}
    texts = {"docs/a.md": _text(" "), "docs/otvety.md": f"{head}\n14 дней.\n"}
    assert scope_pause.unset_marks(rows, texts) == {} == scope_pause.unheard_answers(rows, texts)


def test_the_answer_to_another_requirement_under_an_empty_head_is_of_that_other() -> None:
    rows = _rows()
    rows[0] = {**rows[0], "provenance": ["docs/a.md:6", "docs/otvety.md:2"]}
    texts = {"docs/a.md": _text(" "), "docs/otvety.md": "Ответ к FR-2 (docs/a.md, строка 6):\nFR-3: 14 дней.\n"}
    assert set(scope_pause.unset_marks(rows, texts)) == {"SREQ-0002"}


@pytest.mark.parametrize(("answer", "unset"), [("Ответ к R05 (docs/a.md, строка 1): 30 дней.\n", {"SREQ-0002"}), ("Ответ к R05 (docs/b.md, строка 1): 30 дней.\n", {"SREQ-0001"}),
                                               ("R05: 30 дней.\n", {"SREQ-0001", "SREQ-0002"})])
def test_two_documents_with_one_number_are_told_apart_by_the_file(answer: str, unset: set[str]) -> None:
    rows = [{"source_requirement_id": f"SREQ-000{n}", "text": f"Срок {name}", "provenance": [f"docs/{name}.md:1", "docs/otvety.md:1"]} for n, name in enumerate("ab", 1)]
    texts = {"docs/a.md": "R05. Срок a — TBD.\n", "docs/b.md": "R05. Срок b — TBD.\n", "docs/otvety.md": answer}
    assert set(scope_pause.unset_marks(rows, texts)) == unset


@pytest.mark.parametrize(("answer", "unset"), [
    ("Ответ (docs/a.md, строка 1, «Срок действия промокода — TBD.»): 30 дней.\n", set()), ("Ответ (docs/a.md, строка 3, «Срок действия промокода»): 30 дней.\n", set()),
    ("Ответ (docs/a.md, строка 3, «Скидка для партнёров»): 5 %.\n", {"SREQ-0001"}), ("Ответ (docs/a.md, строка 3): 30 дней.\n", set())])
def test_a_requirement_with_no_number_is_known_by_its_first_words(answer: str, unset: set[str]) -> None:
    """The line of the head moves with every edit of the document; without the words an answer to one requirement was taken for the next one."""
    rows = [{"source_requirement_id": "SREQ-0001", "text": "Срок действия промокода", "provenance": ["docs/a.md:3", "docs/otvety.md:1"]}]
    texts = {"docs/a.md": "# Скидки\n\n- **Срок** действия промокода — TBD.\n", "docs/otvety.md": answer}
    assert set(scope_pause.unset_marks(rows, texts)) == unset


def test_the_head_of_an_answer_carries_no_hidden_sign_and_is_still_found() -> None:
    line = "Срок\u202e возврата\u200b — TBD"
    head = answer_head("docs/a.md", 1, line)
    assert head.isprintable() and "Срок возврата" in head
    rows = [{"source_requirement_id": "SREQ-0001", "text": "Срок", "provenance": ["docs/a.md:1", "docs/otvety.md:1"]}, {"source_requirement_id": "SREQ-0002", "text": "Имя", "provenance": ["docs/a.md:2"]}]
    assert scope_pause.unset_marks(rows, {"docs/a.md": f"{line}\nИмя\n", "docs/otvety.md": f"{head}14 дней.\n"}) == {}


def test_the_head_of_an_answer_names_the_requirement() -> None:
    assert answer_head("docs/a.md", 6, "FR-2. Срок возврата — TBD.") == "Ответ к FR-2 (docs/a.md, строка 6, «Срок возврата — TBD.»): "
    assert answer_head("docs/a.md", 3, "- **Срок** действия «летнего» промокода для новых клиентов — TBD.") == "Ответ (docs/a.md, строка 3, «Срок действия летнего промокода для»): "


TWICE = {"docs/a.md": "## А\n1. Срок купона — TBD.\n## Б\n1. Срок возврата — TBD.\n"}
ALIKE = {"docs/a.md": "Заказ интернет-магазина для юридических лиц оплачивается в срок TBD.\n\nЗаказ интернет-магазина для юридических лиц хранится TBD.\n\n"}


@pytest.mark.parametrize(("document", "answer", "unset"), [
    (TWICE, "Ответ к 1 (docs/a.md, строка 2): 30 дней.\n", {"SREQ-0004"}), (TWICE, "Ответ к 1 (docs/a.md, строка 9, «Срок возврата — TBD.»): 30 дней.\n", {"SREQ-0002"}),
    (TWICE, "Ответ к 1 (docs/a.md, строка 9): 30 дней.\n", {"SREQ-0002", "SREQ-0004"}), (TWICE, "1: 30 дней.\n", {"SREQ-0002", "SREQ-0004"}),
    (ALIKE, "Ответ (docs/a.md, строка 1, «Заказ интернет-магазина для юридических»): 30 дней.\n", {"SREQ-0003"}),
    (ALIKE, "Ответ (docs/a.md, строка 8, «Заказ интернет-магазина для юридических»): 30 дней.\n", {"SREQ-0001", "SREQ-0003"})])
def test_an_answer_is_to_one_requirement_whoever_cites_it(document: dict[str, str], answer: str, unset: set[str]) -> None:
    """The model gave one answer to both: a number that begins anew in every section, the first words alike.  Where the head does not tell which, nothing is guessed."""
    at = [2, 4] if document is TWICE else [1, 3]
    rows = [{"source_requirement_id": f"SREQ-000{line}", "text": f"Срок {line}", "provenance": [f"docs/a.md:{line}", "docs/otvety.md:1"]} for line in at]
    assert set(scope_pause.unset_marks(rows, {**document, "docs/otvety.md": answer})) == unset


def test_words_that_begin_another_requirement_are_of_the_one_they_are_whole_of() -> None:
    rows = [{"source_requirement_id": f"SREQ-000{line}", "text": "Срок", "provenance": [f"docs/a.md:{line}", "docs/otvety.md:1"]} for line in (1, 3)]
    texts = {"docs/a.md": "Срок купона TBD\n\nСрок купона TBD для партнёров\n", "docs/otvety.md": "Ответ (docs/a.md, строка 9, «Срок купона TBD»): 30 дней.\n"}
    assert set(scope_pause.unset_marks(rows, texts)) == {"SREQ-0003"}


def test_a_repeated_number_brings_the_first_words_into_the_head_and_a_number_of_the_text_is_no_mark() -> None:
    from tools.pause_text import label_of

    lines = TWICE["docs/a.md"].splitlines()
    assert answer_head("docs/a.md", 4, lines[3]) == "Ответ к 1 (docs/a.md, строка 4, «Срок возврата — TBD.»): "
    assert (label_of("5 % скидки"), label_of("| 1000 | рублей |"), label_of("5. Скидка"), label_of("5) Скидка")) == ("", "", "5", "5")
    assert "order_id" in answer_head("docs/a.md", 1, "Поле _order_id_ обязательно — TBD.")


def test_an_answer_the_marking_gave_to_another_requirement_is_said_not_lost() -> None:
    rows = _rows()
    rows[1] = {**rows[1], "provenance": ["docs/a.md:7", "docs/otvety.md:1"]}  # the answer to FR-2, cited for FR-3
    texts = {"docs/a.md": _text(" "), "docs/otvety.md": "Ответ к FR-2 (docs/a.md, строка 6): 14 дней.\n"}
    assert scope_pause.unheard_answers(rows, texts) == {"SREQ-0002": ("docs/otvety.md", 1, scope_pause.NOT_TAKEN, "")}
    assert set(scope_pause.unset_marks(rows, texts)) == {"SREQ-0002"}


def test_the_head_of_an_answer_quotes_no_line_that_looks_like_a_secret() -> None:
    assert answer_head("docs/a.md", 3, "R05. password=Qwerty123! — TBD.") == "Ответ (docs/a.md, строка 3): "
