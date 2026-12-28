"""C12 step 1: one reading of the notes of the context marker (``tools.marker_notes``) — a gap of four fields, a question of three, a pair «по документу / по коду»,
any other sentence — and the places that read the notes (``scope_pause``, ``run_report.analyst_questions``) take it from there."""
from __future__ import annotations

import pytest

from tools import scope_pause
from tools.marker_notes import marker_notes, parse_note
from tools.run_report import analyst_questions

PAIR = ("SREQ-0024: смена даты рождения питомца — по документу: новая дата сохраняется; по коду: остаётся прежняя дата "
        "(почему: birthDate не копируется; src/Pet.java:55, src/PetController.java:120-130)")
GAP = "REQ-1 сценарий (docs/feature.md#pay) — нет наблюдаемого канала — блокирует проверку оплаты — как проверить оплату?"
ASK = "SREQ-0007 вопрос (docs/feature.md:3) — не сказано, какой код вернёт отказ — какой код ответа должен вернуть отказ?"
OLD = "SREQ-0003: код отвечает 200 — требование ждёт 201"


def _marker(warnings: list[str]) -> dict:
    return {"artifacts": {"analytics_documentation": {"requirements": []}}, "warnings": warnings}


def test_pair_is_read_by_labels() -> None:
    note = parse_note(PAIR)
    assert (note["kind"], note["number"], note["topic"]) == ("pair", "SREQ-0024", "смена даты рождения питомца")
    assert (note["doc"], note["code"], note["why"]) == ("новая дата сохраняется", "остаётся прежняя дата", "birthDate не копируется")
    assert note["places"] == ["src/Pet.java:55", "src/PetController.java:120-130"] and note["ask"] == ""


def test_pair_without_a_reason_has_none() -> None:
    note = parse_note("SREQ-0001: вход — по документу: отказ; по коду: вход открыт")
    assert (note["kind"], note["why"], note["places"]) == ("pair", "", [])


def test_pair_without_a_place_keeps_its_reason() -> None:
    note = parse_note("SREQ-0001: вход — по документу: отказ; по коду: вход открыт (почему: проверка снята)")
    assert (note["kind"], note["why"], note["places"]) == ("pair", "проверка снята", [])


def test_stray_dash_keeps_a_pair_a_pair() -> None:
    line = "SREQ-0002: вход — неверный пароль — по документу: ответ 400 — с текстом; по коду: ответ 401 — без текста (почему: общий обработчик — один на всё; a/B.java:10-12)"
    assert len(line.split(" — ")) == 6  # the four-field rule would make a gap of it and stop the run
    note = parse_note(line)
    assert (note["kind"], note["topic"], note["doc"], note["code"]) == ("pair", "вход — неверный пароль", "ответ 400 — с текстом", "ответ 401 — без текста")
    assert (note["why"], note["places"]) == ("общий обработчик — один на всё", ["a/B.java:10-12"])
    assert scope_pause.gap_rows(_marker([line])) == []


def test_a_pair_that_splits_into_four_parts_is_no_gap_and_no_block() -> None:
    line = "SREQ-0002: вход — неверный — по документу: ответ 400 — с текстом; по коду: ответ 401"
    assert len(line.split(" — ")) == 4 and parse_note(line)["kind"] == "pair"
    assert scope_pause.gap_rows(_marker([line])) == []
    text = analyst_questions([line])
    assert "## SREQ-0002" not in text and "## Расхождения кода и требований" in text


def test_a_pair_with_an_empty_half_is_shown_as_it_is() -> None:
    note = parse_note("SREQ-0001: вход — по документу: ; по коду: вход открыт")
    assert (note["kind"], note["doc"], note["code"]) == ("sentence", "", "")
    assert note["text"] == "SREQ-0001: вход — по документу: ; по коду: вход открыт"


def test_one_label_is_no_pair() -> None:
    assert parse_note("SREQ-0001: вход — по коду: вход открыт")["kind"] == "sentence"
    assert parse_note("SREQ-0001: вход — по документу: отказ")["kind"] == "sentence"


def test_the_places_are_taken_when_no_blank_stands_before_them() -> None:
    note = parse_note("SREQ-0009: файл — по документу: остаётся; по коду: удаляется (почему: уборка идёт без вопроса;src/init.ts:712-718, src/cleanup.ts:65)")
    assert (note["why"], note["places"]) == ("уборка идёт без вопроса", ["src/init.ts:712-718", "src/cleanup.ts:65"])


def test_more_places_than_the_limit_stay_in_the_reason() -> None:
    places = ", ".join(f"a/B{n}.java:{n}" for n in range(1, 30))
    note = parse_note(f"SREQ-0001: вход — по документу: отказ; по коду: открыт (почему: причина; {places})")
    assert note["kind"] == "pair" and note["places"] == [] and "a/B1.java:1" in note["why"]


def test_four_fields_stay_a_gap() -> None:
    note = parse_note(GAP)
    assert (note["kind"], note["number"], note["source"]) == ("gap", "REQ-1", "REQ-1 сценарий (docs/feature.md#pay)")
    assert (note["topic"], note["blocks"], note["ask"]) == ("нет наблюдаемого канала", "блокирует проверку оплаты", "как проверить оплату?")


def test_four_fields_are_a_gap_without_a_question_mark_as_before() -> None:
    assert parse_note("REQ-1 сценарий — чего нет — что блокирует — вопрос")["kind"] == "gap"


def test_three_fields_with_question_mark_stay_a_question() -> None:
    note = parse_note(ASK, {"SREQ-0007"})
    assert (note["kind"], note["number"], note["source"]) == ("question", "SREQ-0007", "SREQ-0007 (docs/feature.md:3)")
    assert (note["topic"], note["ask"], note["theme"]) == ("не сказано, какой код вернёт отказ", "какой код ответа должен вернуть отказ?", "")


@pytest.mark.parametrize("unclear", ["в списке пишут общее число, а в ленте — число на странице", "порядок Home — tag — Your Feed не сказан", "поле кто-то заполняет - или нет"],
                         ids=["a-dash", "two-dashes", "hyphens"])
def test_every_dash_inside_what_is_unclear_is_the_models_own(unclear: str) -> None:
    """A live run (28.12): the end of the question's first half went to «Блокирует», and the question stood as a gap."""
    note = parse_note(f"SREQ-0007 вопрос (docs/feature.md:3) — {unclear} — что считать?", {"SREQ-0007"})
    assert (note["kind"], note["source"], note["topic"], note["ask"], note["blocks"]) == ("question", "SREQ-0007 (docs/feature.md:3)", unclear, "что считать?", "")


@pytest.mark.parametrize(("line", "kind"), [
    ("SREQ-0007 вопрос (docs/feature.md:3) — в ленте — другое число — что считать?", "sentence"),
    ("SREQ-0007 сценарий (docs/feature.md:3) — нет канала — блокирует проверку — как проверить?", "gap"),
    ("SREQ-0007 вопросы (docs/feature.md:3) — нет канала — блокирует проверку — как проверить?", "gap"),
    ("SREQ-0007 вопрос (docs/feature.md:3) — нет канала — блокирует проверку — проверить нечем", "gap"),
    ("REQ-1 вопрос (docs/feature.md:3) — нет канала — блокирует проверку — как проверить?", "gap"),
], ids=["a-question-nobody-is-known-for", "a-scenario", "another-word", "no-question-mark", "no-record-of-the-marking"])
def test_a_line_that_asks_a_question_of_a_record_is_no_gap(line: str, kind: str) -> None:
    assert parse_note(line)["kind"] == kind


def test_a_question_needs_its_number_among_the_known_ones() -> None:
    assert parse_note(ASK)["kind"] == "sentence"
    assert parse_note(ASK, {"SREQ-0001"})["kind"] == "sentence"


def test_three_fields_without_a_question_mark_are_no_question() -> None:
    assert parse_note(ASK.rstrip("?") + ".", {"SREQ-0007"})["kind"] == "sentence"


def test_theme_word_after_question() -> None:
    note = parse_note(ASK.replace("вопрос (", "вопрос статус ("), {"SREQ-0007"})
    assert (note["kind"], note["theme"], note["source"]) == ("question", "статус", "SREQ-0007 (docs/feature.md:3)")


def test_a_word_that_is_no_theme_stays_in_the_source_as_before() -> None:
    note = parse_note(ASK.replace("вопрос (", "вопрос странность ("), {"SREQ-0007"})
    assert (note["theme"], note["source"]) == ("", "SREQ-0007 странность (docs/feature.md:3)")


def test_old_sentence_gives_code_and_doc() -> None:
    note = parse_note(OLD)
    assert (note["kind"], note["number"], note["code"], note["doc"]) == ("sentence", "SREQ-0003", "отвечает 200", "201")
    assert (note["why"], note["places"], note["text"]) == ("", [], OLD)


def test_other_shape_is_shown_as_it_is() -> None:
    note = parse_note("src/a.py — нет проверки")
    assert note["kind"] == "sentence" and note["text"] == "src/a.py — нет проверки"
    assert (note["number"], note["doc"], note["code"], note["topic"], note["ask"]) == ("", "", "", "", "")


def test_a_sentence_of_a_requirement_names_its_number() -> None:
    assert parse_note("SREQ-0010: код отвечает 500 (a/B.java:20)")["number"] == "SREQ-0010"


def test_whitespace_is_folded_and_the_text_is_the_line_read() -> None:
    assert parse_note("SREQ-0003:  код\nотвечает 200  —  требование ждёт 201")["text"] == OLD


def test_notes_keep_the_order_of_the_lines_and_skip_the_empty_ones() -> None:
    notes = marker_notes([GAP, "", "   ", PAIR, OLD, ASK], {"SREQ-0007"})
    assert [note["kind"] for note in notes] == ["gap", "pair", "sentence", "question"]


def test_a_line_over_the_limit_is_a_sentence_as_it_is() -> None:
    line = "SREQ-0001: вход — по документу: " + "а" * 50_000 + "; по коду: б"
    note = parse_note(line)
    assert note["kind"] == "sentence" and note["text"] == line


def test_scope_pause_reads_the_same_notes() -> None:
    marker = _marker([GAP, PAIR, OLD])
    assert [row["requirement"] for row in scope_pause.gap_rows(marker)] == ["REQ-1"]
    assert scope_pause.question_row(ASK, {"SREQ-0007"})["source"] == "SREQ-0007 (docs/feature.md:3)"
    assert scope_pause.question_row(PAIR, {"SREQ-0024"}) is None


def test_pairs_have_their_own_section_of_the_questions_file() -> None:
    text = analyst_questions([PAIR, OLD])
    assert "## Расхождения кода и требований" in text
    section = text.split("## Расхождения кода и требований")[1].split("## ")[0]
    assert "SREQ-0024: смена даты рождения питомца" in section
    assert "  - По документу: новая дата сохраняется" in section and "  - По коду: остаётся прежняя дата" in section
    assert "  - Почему: birthDate не копируется" in section and "src/Pet.java:55, src/PetController.java:120-130" in section
    assert OLD in text.split("## Прочее")[1] and PAIR not in text.split("## Прочее")[1]


def test_an_old_note_makes_no_section_of_pairs() -> None:
    assert "Расхождения кода" not in analyst_questions([OLD, GAP])


def test_a_pair_alone_is_a_question_file_with_one_section() -> None:
    assert analyst_questions([PAIR]).startswith("# Вопросы аналитику\n\n## Расхождения кода и требований\n")


# ---- a note about several requirements («SREQ-0013, SREQ-0021 и SREQ-0030: …») ---------------------------------------------------------------------

MANY = "SREQ-0013, SREQ-0021 и SREQ-0030: вход с неверным паролем — по документу: отказ; по коду: вход открыт (почему: проверка снята; a/B.java:7)"


def test_a_pair_of_several_requirements_is_a_pair_with_all_their_numbers() -> None:
    note = parse_note(MANY)
    assert (note["kind"], note["number"], note["numbers"]) == ("pair", "SREQ-0013", ["SREQ-0013", "SREQ-0021", "SREQ-0030"])
    assert (note["topic"], note["doc"], note["code"], note["places"]) == ("вход с неверным паролем", "отказ", "вход открыт", ["a/B.java:7"])


def test_the_numbers_may_be_told_by_commas_or_by_and() -> None:
    assert parse_note(MANY.replace(", SREQ-0021 и ", ", SREQ-0021, "))["numbers"] == ["SREQ-0013", "SREQ-0021", "SREQ-0030"]
    assert parse_note(MANY.replace("SREQ-0013, SREQ-0021 и SREQ-0030", "SREQ-0013 и SREQ-0021"))["numbers"] == ["SREQ-0013", "SREQ-0021"]


def test_the_old_sentence_of_several_requirements_gives_code_and_doc() -> None:
    note = parse_note("SREQ-0003 и SREQ-0006: код отвечает 200 — требование ждёт 201")
    assert (note["kind"], note["number"], note["numbers"], note["code"], note["doc"]) == ("sentence", "SREQ-0003", ["SREQ-0003", "SREQ-0006"], "отвечает 200", "201")


def test_any_other_sentence_of_several_requirements_names_them_and_is_shown_as_it_is() -> None:
    line = "SREQ-0001, SREQ-0008: путь сохранения не прослежен — реализаций нет"
    note = parse_note(line)
    assert (note["kind"], note["numbers"], note["text"], note["code"], note["doc"]) == ("sentence", ["SREQ-0001", "SREQ-0008"], line, "", "")


def test_the_other_kinds_name_one_requirement_or_none() -> None:
    assert parse_note(GAP)["numbers"] == ["REQ-1"] and parse_note(ASK, {"SREQ-0007"})["numbers"] == ["SREQ-0007"]
    assert parse_note(OLD)["numbers"] == ["SREQ-0003"] and parse_note("src/a.py — нет проверки")["numbers"] == []
    assert parse_note(PAIR)["numbers"] == ["SREQ-0024"]


def test_words_before_the_colon_are_no_numbers() -> None:
    note = parse_note("вход, выход: тема — по документу: отказ; по коду: открыт")
    assert (note["kind"], note["numbers"]) == ("sentence", [])
    assert parse_note("Объём OpenSpec: только изменение — контекст")["numbers"] == []


def test_more_numbers_than_the_limit_are_no_list_of_requirements() -> None:
    head = ", ".join(f"SREQ-{n:04d}" for n in range(1, 60))
    assert parse_note(f"{head}: вход — по документу: отказ; по коду: открыт")["kind"] == "sentence"


def test_the_questions_file_names_every_requirement_of_a_pair() -> None:
    text = analyst_questions([MANY])
    assert "- SREQ-0013, SREQ-0021, SREQ-0030: вход с неверным паролем" in text


@pytest.mark.parametrize("line", [
    "SREQ-0001: показ списка — по документу: список значений, по коду: пустой список (почему: не читает; src/a.py:1)",
    "SREQ-0001: показ списка - по документу: список значений; по коду: пустой список (почему: не читает; src/a.py:1)",
    "SREQ-0001: показ списка – по документу: список значений; по коду: пустой список (почему: не читает; src/a.py:1)",
    "SREQ-0001 (docs/r.md:3): показ списка — по документу: список значений; по коду: пустой список (почему: не читает; src/a.py:1)",
], ids=["a comma before the code", "a hyphen", "a short dash", "the place of the requirement before the colon"])
def test_a_pair_written_a_little_off_the_form_is_read(line: str) -> None:
    note = parse_note(line)
    assert (note["kind"], note["number"], note["topic"], note["doc"], note["code"], note["why"]) == ("pair", "SREQ-0001", "показ списка", "список значений", "пустой список", "не читает"), note


@pytest.mark.parametrize("line, doc, code", [
    ("SREQ-0001: вход — по документу: отказ, по коду: так в регламенте; по коду: вход открыт", "отказ, по коду: так в регламенте", "вход открыт"),
    ("SREQ-0001: вход - быстрый — по документу: отказ; по коду: вход открыт", "отказ", "вход открыт"),
], ids=["the labels of the form come first", "a hyphen in the topic"])
def test_a_pair_of_the_form_is_split_as_before(line: str, doc: str, code: str) -> None:
    note = parse_note(line)
    assert (note["kind"], note["doc"], note["code"]) == ("pair", doc, code), note
