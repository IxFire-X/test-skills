"""Every line of the file of answers has an outcome the person sees before the plan: taken, left without an answer, or not taken and why.  A run without the file says not a word more."""
from __future__ import annotations

import re
import contextlib
from pathlib import Path

import pytest

from tests import test_c12_pause as pause
from tests.test_answers_file import ANSWERS, _scan
from tests.test_c12_pause import DOC, STATUS_1, TEXT, TEXT_3, _mark, _scope
from tools import pause_text, scope_pause

LINES = "FR-1. Срок — TBD.\nFR-2. Лимит — TBD.\nFR-3. Отмена заказа.\n"
HEAD = "Ответ к FR-1 (docs/a.md, строка 1): "


def _rows(*cites: tuple[int, int]) -> list[dict]:
    """The requirements of the three lines; *cites*: (requirement, the line of the file of answers its marking cites)."""
    return [{"source_requirement_id": f"SREQ-{n}", "text": f"Требование {n}", "provenance": [f"docs/a.md:{n}", *(f"{ANSWERS}:{at}" for sid, at in cites if sid == n)]} for n in (1, 2, 3)]


def _plain(said: str | None) -> str:
    """The report without the first words of the requirements taken: how they are named is told in ``test_answers_questions``."""
    return re.sub(r" \(«[^»]*»\)(?= —)", "", said or "")


def _said(answers: str, *cites: tuple[int, int], document: str = LINES) -> str:
    return _plain(scope_pause.answers_text(_rows(*cites), {"docs/a.md": document, ANSWERS: answers}))


def test_the_lines_taken_left_and_refused_are_told_apart() -> None:
    assert _said(f"# Ответы\n\n{HEAD}30 дней.\nFR-2: не знаю\nвезде код 400\nспасибо!\n", (1, 3), (2, 4)).split("\n") == [
        f"Ваши ответы из {ANSWERS}:", "Засчитано: FR-1 — «30 дней».", "Без ответа: FR-2.", f"Не засчитано: строка 5 «везде код 400» — {scope_pause.WHOSE}.", pause_text.ANSWERS_AGAIN]


@pytest.mark.parametrize(("answer", "why"), [
    ("TBD → 30 дней", scope_pause.MARKED.format("TBD")), ("TBD, спросим завтра", scope_pause.MARKED.format("TBD")), ("как в коде", scope_pause.AS_CODE), ("Как в коде, 409", scope_pause.AS_CODE),
    ("", scope_pause.NO_WORDS), ("не знаю точно, наверное 30 дней", scope_pause.DOUBT.format("не знаю"))])
def test_an_answer_that_is_none_is_refused_with_its_reason(answer: str, why: str) -> None:
    said = _said(f"{HEAD}{answer}\n", (1, 1))
    assert "Засчитано" not in said.replace("Не засчитано", "") and why in said
    assert "SREQ-1" in scope_pause.unset_marks(_rows((1, 1)), {"docs/a.md": LINES, ANSWERS: f"{HEAD}{answer}\n"})


@pytest.mark.parametrize("answer", ["пропуск", "Пропуск.", "не знаю", "неизвестно"])
def test_the_words_of_a_skip_are_no_answer(answer: str) -> None:
    assert "Без ответа: FR-1." in _said(f"{HEAD}{answer}\n", (1, 1))


@pytest.mark.parametrize("answer", ["спрошу у Ивана", "показываем «Неизвестно»", "пропуск оформляет охрана", "нет", "30"])
def test_any_other_words_are_taken_and_shown(answer: str) -> None:
    assert f"Засчитано: FR-1 — «{answer}»." in _said(f"{HEAD}{answer}\n", (1, 1))


def test_the_question_written_again_does_not_hide_the_answer() -> None:
    assert "Засчитано: FR-1 — «30 дней»." in _said(f"{HEAD}Сколько дней хранится заказ после того, как покупатель его оплатил и получил письмо? 30 дней\n", (1, 1))


def test_a_bare_number_may_be_of_an_item_and_is_asked_about() -> None:
    document = "1. Срок — TBD.\n2. Лимит — TBD.\n3. Отмена.\n"
    assert scope_pause.BARE_NUMBER in _said("1. да, можно\n", (1, 1), document=document)
    assert set(scope_pause.unset_marks(_rows((1, 1)), {"docs/a.md": document, ANSWERS: "1. да, можно\n"})) == {"SREQ-1", "SREQ-2"}


def test_a_number_beside_the_words_of_the_requirement_is_its_number() -> None:
    assert "Засчитано: 1 — «30 дней»." in _said("1. Срок хранения заказа — TBD.\n30 дней\n", (1, 1), document="1. Срок хранения заказа — TBD.\n2. Лимит.\n3. Отмена.\n")


@pytest.mark.parametrize("line", ["FR-1 и FR-2: 30 дней", f"{HEAD}30 дней. FR-2: 5 попыток"])
def test_two_answers_in_a_line_are_the_first_and_a_word_about_the_second(line: str) -> None:
    said = _said(line, (1, 1), (2, 1))
    assert "Засчитано: FR-1 — «30 дней»." in said and scope_pause.BESIDE.format("FR-2") in said
    assert scope_pause.unheard_answers(_rows((1, 1), (2, 1)), {"docs/a.md": LINES, ANSWERS: line})["SREQ-2"][2] == scope_pause.BESIDE.format("FR-2")


def test_two_answers_to_one_requirement_are_both_taken_and_named() -> None:
    said = _said(f"{HEAD}409\n{HEAD}Занято\n", (1, 1), (1, 2))
    assert "Засчитано: FR-1 — «409»; FR-1 — «Занято».\nНа FR-1 два ответа (строки 1 и 2): если они об одном и том же, оставьте один." in said and "Не засчитано" not in said


def test_three_answers_are_counted_and_the_same_twice_is_one() -> None:
    assert "На FR-1 ответов: 3 (строки 1, 2 и 3): " in _said(f"{HEAD}409\n{HEAD}Занято\n{HEAD}30 дней\n", (1, 1), (1, 2), (1, 3))
    assert "На FR-1" not in _said(f"{HEAD}30 дней\n{HEAD}30 дней.\n", (1, 1), (1, 2))


def test_two_answers_to_a_line_with_no_number_name_the_line() -> None:
    answers = "Ответ (docs/a.md, строка 1, «Срок хранения»): 30 дней\nОтвет (docs/a.md, строка 1, «Срок хранения»): по звонку\n"
    assert "На строку 1 два ответа (строки 1 и 2): " in _said(answers, (1, 1), (1, 2), document="Срок хранения — TBD.\nЛимит — TBD.\nОтмена заказа.\n")


def test_the_answers_to_the_status_and_to_the_text_of_one_requirement_do_not_stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """The pause asks both of one requirement; both answers are written by the head it gives."""
    from tests import test_c12_pause as pause
    from tests.test_c12_pause_text import _prepare
    from tools.run_status import durable_status

    document = TEXT.replace("10 цифр.", "10 цифр. Отказ — TBD.")
    asked = [STATUS_1, pause._ask(1, "не назван текст ответа при отказе", "какой текст сообщения вернуть?")]
    first = Path(_scan(tmp_path, monkeypatch, capsys, files={DOC: document})[1]["run_root"])
    _mark(capsys, first, document, asked)
    stop = _prepare(capsys, first)
    [head] = {item["answer_head"] for item in stop["pause_items"]}
    assert "Какой статус вернуть" in stop["pause_text"] and "Какой текст сообщения" in stop["pause_text"]
    second = Path(_scan(tmp_path, monkeypatch, capsys, (DOC, ANSWERS), {DOC: document, ANSWERS: f"{head}409\n{head}Занято\n"})[1]["run_root"])
    rows = pause._rows(document)
    rows[0]["provenance"] += [f"{ANSWERS}:1", f"{ANSWERS}:2"]
    monkeypatch.setattr(pause, "_rows", lambda _text: rows)
    _mark(capsys, second, document, [])
    assert _scope(second)["pending"] is False, _scope(second)
    assert "На FR-01 два ответа (строки 1 и 2)" in durable_status(tmp_path, second, stage="status")["differences_text"]


@pytest.mark.parametrize(("cites", "why"), [((), "агент не взял его ни в одно требование"), (((2, 1),), "агент отнёс его к другому требованию")], ids=["of nobody", "of another"])
def test_an_answer_the_marking_did_not_take_says_where_it_went(cites: tuple[tuple[int, int], ...], why: str) -> None:
    answers = "FR-1: через поддержку\n"
    assert f"Не засчитано: строка 1 «через поддержку» — {why}." in _said(answers, *cites)
    assert scope_pause.unheard_answers(_rows(*cites), {"docs/a.md": LINES, ANSWERS: answers})["SREQ-1"] == (ANSWERS, 1, why, "")


def test_the_second_of_two_answers_the_marking_left_out_is_of_nobody() -> None:
    said = _said(f"{HEAD}409\n{HEAD}Занято\n", (1, 1))
    assert "Засчитано: FR-1 — «409»." in said and "Не засчитано: строка 2 «Занято» — агент не взял его ни в одно требование." in said


def test_an_answer_under_its_head_is_cited_by_either_line() -> None:
    assert "агент отнёс его к другому требованию" in _said(f"{HEAD}\nчерез поддержку\n", (2, 2))


def test_a_line_that_looks_like_a_secret_is_not_shown() -> None:
    said = _said(f"{HEAD}password=Qwerty123!\n", (1, 1))
    assert "Qwerty123" not in said and pause_text.SECRET_LINE in said


def test_a_run_without_the_file_says_nothing() -> None:
    assert scope_pause.answers_text(_rows(), {"docs/a.md": LINES}) is None


@pytest.mark.parametrize("warnings", [[], [STATUS_1, TEXT_3]], ids=["no stop", "a stop"])
@pytest.mark.parametrize("named", [True, False], ids=["with the file", "without it"])
def test_the_person_reads_it_once_before_the_plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], warnings: list[str], named: bool) -> None:
    from tools.run_status import durable_status
    from tests.test_c12_pause_text import _prepare

    files = {DOC: TEXT, **({ANSWERS: "везде код 400\n"} if named else {})}
    root = Path(_scan(tmp_path, monkeypatch, capsys, tuple(files), files)[1]["run_root"])
    _mark(capsys, root, TEXT, warnings)
    apart = durable_status(tmp_path, root, stage="status").get("differences_text") or ""
    stop = _prepare(capsys, root)["pause_text"] if _scope(root)["pending"] else ""
    assert _scope(root)["pending"] is bool(warnings)
    assert (apart + stop).count(f"Ваши ответы из {ANSWERS}:") == int(named) and (f"Ваши ответы из {ANSWERS}:" in stop) is (named and bool(warnings))


@pytest.mark.parametrize("line", [f"- {HEAD}30 дней", f"**{HEAD.strip()}** 30 дней", f"> {HEAD}30 дней", f"1. {HEAD}30 дней", f"## {HEAD}\n30 дней", "Ответ к FR-1: 30 дней", "Ответ на FR-1 — 30 дней",
                                  HEAD.replace("): ", ") — ") + "30 дней"])
def test_a_head_in_the_markup_of_a_list_or_without_its_place_is_a_head(line: str) -> None:
    assert "Засчитано: FR-1 — «30 дней»." in _said(line + "\n", (1, 1)), line


def test_the_advice_for_a_bare_number_works() -> None:
    document = "1. Срок — TBD.\n2. Лимит — TBD.\n3. Отмена.\n"
    assert "Засчитано: 1 — «да, можно»." in _said("Ответ к 1: да, можно\n", (1, 1), document=document)


@pytest.mark.parametrize("line", ["Ответ: 30 дней", "Ответ к FR-1 и FR-2: 30 дней", "Ответ сервера: 409"])
def test_a_head_that_names_no_requirement_is_still_asked_about(line: str) -> None:
    assert scope_pause.WHOSE in _said(line + "\n", (1, 1))


@pytest.mark.parametrize("cites", [((1, 1),), ((1, 2),), ((1, 1), (1, 2))], ids=["the first line", "the second", "both"])
def test_an_answer_of_several_lines_is_one(cites: tuple[tuple[int, int], ...]) -> None:
    said = _said(f"{HEAD}30 дней для частных лиц,\n- 60 для юридических\n\nВезде код 400\nСпасибо!\n", *cites)
    assert "Засчитано: FR-1 — «30 дней для частных лиц, 60 для юридических»." in said and "строка 2" not in said and "строка 4 «Везде код 400»" in said and "Спасибо" not in said, said


@pytest.mark.parametrize("line", ["Лимит попыток — 5", "По FR-2: 5"])
def test_a_line_about_another_requirement_is_no_part_of_the_answer_above(line: str) -> None:
    assert f"Не засчитано: строка 2 «{line}» — {scope_pause.WHOSE}." in _said(f"{HEAD}30 дней\n{line}\n", (1, 1), document=LINES.replace("Лимит", "Лимит попыток"))


def test_an_unset_word_in_the_next_line_of_an_answer_is_seen() -> None:
    assert scope_pause.MARKED.format("TBD") in _said(f"{HEAD}30 дней для частных лиц\nдля юридических — TBD\n", (1, 1))


def test_a_secret_in_the_next_line_of_an_answer_is_not_shown() -> None:
    said = _said(f"{HEAD}вход по паролю\npassword=Qwerty123!\n", (1, 1))
    assert "Qwerty123" not in said and pause_text.SECRET_LINE in said


def test_a_later_word_that_it_is_not_known_is_said_beside_the_answer_taken() -> None:
    assert "На FR-1 два ответа (строки 1 и 2): " in _said(f"{HEAD}30 дней\n{HEAD}уже не знаю\n", (1, 1))
    assert "На FR-1" not in _said(f"{HEAD}не знаю\n{HEAD}30 дней\n", (1, 2))


def test_a_mark_that_stands_twice_on_a_line_is_not_lost_with_the_second_requirement() -> None:
    texts = {"docs/a.md": "Срок хранения — TBD, лимит попыток — TBD.\n"}
    rows = [{"source_requirement_id": f"SREQ-{n}", "text": text, "provenance": ["docs/a.md:1"]} for n, text in enumerate(("Срок хранения — TBD", "Лимит попыток"), 1)]
    assert set(scope_pause.unset_marks(rows, texts)) == {"SREQ-1", "SREQ-2"}
    once = {"docs/a.md": "Срок хранения — TBD (уточнить у юристов), лимит попыток 5.\n"}
    assert set(scope_pause.unset_marks(rows, once)) == {"SREQ-1"}


def test_an_answer_whose_words_of_the_product_hold_a_mark_is_told_the_way_out() -> None:
    """«Уточните у администратора» may be the text the product shows: the decision ``keep`` takes it, and the person is told to say so."""
    assert "скажите, что это слова продукта" in _said(f"{HEAD}«Можно уточнить у администратора»\n", (1, 1))


SHARED = "Заказ хранится 30 дней, отмена через поддержку — TBD."
ABOUT_DAYS = "SREQ-0001 вопрос (docs/a.md:1) — рабочие или календарные дни — какие дни считать?"
ABOUT_CANCEL = "SREQ-0002 вопрос (docs/a.md:1) — порядок отмены не задан — как отменить?"


def _of_one_line(warnings: list[str], *cites: int) -> set[str]:
    """The stopped of two requirements of one line; *cites*: those whose marking took the answer to the line."""
    rows = [{"source_requirement_id": f"SREQ-000{n}", "text": f"Требование {n}", "provenance": ["docs/a.md:1", *([f"{ANSWERS}:1"] if n in cites else [])]} for n in (1, 2)]
    texts = {"docs/a.md": SHARED + "\n", ANSWERS: "Ответ (docs/a.md, строка 1): рабочие\n"}
    return set(scope_pause.unset_marks(rows, texts, warnings))


def test_a_question_about_something_else_on_the_line_does_not_take_its_mark() -> None:
    assert _of_one_line([ABOUT_DAYS]) == {"SREQ-0001", "SREQ-0002"}
    assert _of_one_line([ABOUT_DAYS, ABOUT_CANCEL.replace("не задан", "TBD")]) == {"SREQ-0002"}


def test_an_answer_to_one_of_two_questions_of_a_line_leaves_the_other_standing() -> None:
    assert _of_one_line([ABOUT_DAYS, ABOUT_CANCEL], 1) == {"SREQ-0002"}
    assert _of_one_line([ABOUT_DAYS], 1) == set()


@pytest.mark.parametrize("answer", ["см. FR-2: там же", "так же, как FR-2 — 5 попыток", "считать по FR-2: одинаково"])
def test_a_requirement_the_answer_refers_to_does_not_cut_it(answer: str) -> None:
    said = _said(f"{HEAD}{answer}\n", (1, 1))
    assert f"Засчитано: FR-1 — «{answer}»." in said and "Не засчитано" not in said


def test_another_answer_that_begins_with_a_preposition_is_still_apart() -> None:
    assert scope_pause.BESIDE.format("FR-2") in _said(f"{HEAD}30 дней, по FR-2: 5 попыток\n", (1, 1))


@pytest.mark.parametrize("answer", ["если срок не знаем, храним вечно", "Неизвестно почему, но пишем «Ошибка входа»"])
def test_words_after_the_comma_of_an_unknown_are_asked_about(answer: str) -> None:
    assert scope_pause.DOUBT.split("«")[0] in _said(f"{HEAD}{answer}\n", (1, 1))


@pytest.mark.parametrize("answer", ["не знаю, спрошу у Ивана", "пока не знаю, узнаю в понедельник"])
def test_a_plain_unknown_with_a_promise_is_no_answer(answer: str) -> None:
    assert "Без ответа: FR-1." in _said(f"{HEAD}{answer}\n", (1, 1))


def test_the_head_of_a_table_of_answers_is_not_told_as_a_line_not_understood() -> None:
    table = "| № | Вопрос | Ответ |\n|---|:---:|---|\n| FR-1 | Срок? | 30 дней |\n"
    said = _said(table, (1, 3))
    assert "Засчитано: FR-1" in said and "Не засчитано" not in said
    assert "строка 1 «| Прочее | да |»" in _said(table.replace("| № | Вопрос | Ответ |\n|---|:---:|---|", "| Прочее | да |"), (1, 2))


@pytest.mark.parametrize("line", ["Ответ к FR-1 (docs/other.md, строка 7): 30 дней", "Ответ (docs/other.md, строка 1): 30 дней"])
def test_an_answer_about_a_document_that_is_not_in_the_run_is_taken_for_none(line: str) -> None:
    said = _said(line + "\n", (1, 1))
    assert "Засчитано: " not in said and scope_pause.OTHER_DOCUMENT.format("docs/other.md") in said, said
    assert "SREQ-1" in scope_pause.unset_marks(_rows((1, 1)), {"docs/a.md": LINES, ANSWERS: line})


@pytest.mark.parametrize("path", ["a.md", "./docs/a.md", "docs\\a.md"])
def test_a_document_of_the_run_is_known_by_its_short_name_too(path: str) -> None:
    assert "Засчитано: FR-1 — «30 дней»." in _said(f"Ответ к FR-1 ({path}, строка 1): 30 дней\n", (1, 1))


@pytest.mark.parametrize("answer", ["Если время создания неизвестно — вернуть пустую строку", "Если срок неизвестен: 30, неизвестно — вернуть 404", "неизвестно — показываем прочерк"])
def test_what_to_do_where_a_value_is_unknown_is_never_taken_for_no_answer(answer: str) -> None:
    assert "Без ответа" not in _said(f"{HEAD}{answer}\n", (1, 1))


@pytest.mark.parametrize("answer", ["срок — пока не знаю", "не знаю — спрошу у Ивана", "срок пока не знаем точно"])
def test_a_person_who_does_not_know_gives_no_answer(answer: str) -> None:
    assert "Без ответа: FR-1." in _said(f"{HEAD}{answer}\n", (1, 1))


@pytest.mark.parametrize("answers", ["FR-1:\nFR-9: 45 дней\n", "FR-1: 30 дней\nFR-9: 45 дней\n"], ids=["under an empty one", "under an answer"])
def test_the_line_of_a_number_the_marking_has_not_is_of_nobody(answers: str) -> None:
    said = _said(answers, (1, 1))
    assert "45" not in said.split("Не засчитано")[0] and f"строка 2 «FR-9: 45 дней» — {scope_pause.WHOSE}." in said, said


@pytest.mark.parametrize("answer", ["Текст ответа — «Удалить заказ?».", "«Удалить заказ?»", "\"Вы уверены?\""])
def test_a_text_that_asks_is_an_answer(answer: str) -> None:
    said = _said(f"{HEAD}{answer}\n", (1, 1))
    assert "Засчитано: FR-1 — «" in said and "?" in said.split("Засчитано")[1].split("\n")[0], said


def test_the_question_written_again_alone_is_still_no_answer() -> None:
    assert scope_pause.NO_WORDS in _said(f"{HEAD}какой срок хранения?\n", (1, 1))


@pytest.mark.parametrize("text", ["Срок — TBD", "Срок — TBD. Ответ: 30 дней"])
def test_an_answer_taken_lifts_the_mark_of_the_document_the_marking_kept(text: str) -> None:
    rows = _rows((1, 1))
    rows[0]["text"] = text
    texts = {"docs/a.md": LINES, ANSWERS: f"{HEAD}30 дней\n"}
    assert "Засчитано: FR-1 — «30 дней»." in _plain(scope_pause.answers_text(rows, texts))
    assert "SREQ-1" not in scope_pause.unset_marks(rows, texts)
    marker = {"warnings": [], "artifacts": {"analytics_documentation": {"requirements": rows}}}
    assert "SREQ-1" not in [row["source_requirement_id"] for row in scope_pause.unclear_of(marker, texts)]


def test_a_doubt_of_the_marking_beside_an_answer_stays() -> None:
    rows = _rows((1, 1))
    rows[0]["text"] = "Срок — 30 дней, требует уточнения"  # the line of the document says «TBD» alone
    assert scope_pause.unset_marks(rows, {"docs/a.md": LINES, ANSWERS: f"{HEAD}30 дней\n"})["SREQ-1"] == "требует уточнения"


@pytest.mark.parametrize("answer", ["Если время создания неизвестно — вернуть пустую строку", "если время неизвестно, показываем прочерк", "Когда срок неизвестно — 404", "При входе неизвестно кто: отказать"])
def test_a_rule_for_an_unknown_value_is_an_answer(answer: str) -> None:
    assert f"Засчитано: FR-1 — «{answer}»." in _said(f"{HEAD}{answer}\n", (1, 1))


@pytest.mark.parametrize("answer", ["пока неизвестно, спрошу", "если честно, не знаю", "если время неизвестно, то не знаю", "Если время неизвестно"])
def test_an_unknown_that_leads_to_nothing_is_no_answer(answer: str) -> None:
    assert "Засчитано: " not in _said(f"{HEAD}{answer}\n", (1, 1)).replace("Не засчитано: ", "")


@pytest.mark.parametrize(("answer", "word"), [("неизвестно — показываем прочерк", "неизвестно"), ("если срок не знаем, храним вечно", "не знаем"), ("не знаю точно, наверное 30 дней", "не знаю")])
def test_the_refusal_names_the_word_the_answer_has(answer: str, word: str) -> None:
    assert f"— в нём есть «{word}», " in _said(f"{HEAD}{answer}\n", (1, 1))


@pytest.mark.parametrize("answer", ["30 дней", "v1: вернуть 200", "UTF-8: разрешено", "TLS1.2: обязательно", "HTTP-404: не найдено", "Вернуть пустую строку, если время создания неизвестно",
                                    "Вернуть «—», если время неизвестно", "Если время неизвестно — «—»", "Если время создания неизвестно — вернуть пустую строку"])
def test_an_ordinary_answer_is_taken_in_the_line_and_under_the_head(answer: str) -> None:
    for answers, at in ((f"{HEAD}{answer}\n", 1), (f"Ответ к FR-1 (docs/a.md, строка 1):\n{answer}\n", 2)):
        said = _said(answers, (1, at))
        assert "Засчитано: FR-1 — «" in said, said


@pytest.mark.parametrize("answer", ["Статус «неизвестно» — пока не знаю", "30 дней, а что при возврате неизвестно", "не знаю, что будет, если время неизвестно", "Срок хранения, если честно, неизвестно"])
def test_a_person_who_does_not_know_is_not_taken_for_a_rule(answer: str) -> None:
    said = _said(f"{HEAD}{answer}\n", (1, 1))
    assert "Засчитано" not in said, said


@pytest.mark.parametrize(("answers", "taken"), [
    (f"Ответ к FR-1 (docs/a.md, строка 1):\nv1: вернуть 200\nv2: вернуть 204\n", "v1: вернуть 200; v2: вернуть 204"),
    (f"{HEAD}30 дней.\nv1: прежний срок.\n", "30 дней. v1: прежний срок"),
    (f"{HEAD}30 дней.\nFR-9: 45 дней.\n", "30 дней"),  # a number of the shape of the document is another requirement
], ids=["a list under the head", "a mark of its own under the words", "a number of the document under the words"])
def test_a_word_with_a_digit_is_another_number_only_in_the_shape_of_the_document(answers: str, taken: str) -> None:
    said = _said(answers, (1, 1))
    assert f"Засчитано: FR-1 — «{taken}»" in said, said


def test_a_citation_of_a_line_that_says_nothing_is_read_in_place() -> None:  # no line of the table: it is read where it stands
    assert scope_pause.OF_NOBODY in _said(f"# Ответы\n\n{HEAD}30 дней\n", (1, 1))  # the heading is cited, the answer stands under it


@pytest.mark.parametrize(("answers", "named", "edited"), [("FR-02: как в коде.\n", True, False), ("Ответ к FR-02: статус 400.\n", False, False), ("Ответ к FR-02: статус 400.\n", False, True),
                                                        ("FR-02: как в коде.\n", False, True)],
                         ids=["a line not taken", "every line taken", "taken, the document edited since", "not taken, the document edited since"])
def test_the_report_keeps_the_lines_of_answers_that_were_not_taken(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], answers: str, named: bool, edited: bool) -> None:
    """A closed run is read as it was recorded, and its report built anew after an edit checks no answer anew: without the document every line would read as of nobody."""
    from tests.helpers_run import submit_plan
    from tools.model_records import as_recorded
    from tools.run_report import build_report, render_markdown

    root = Path(_scan(tmp_path, monkeypatch, capsys, (DOC, ANSWERS), {DOC: TEXT, ANSWERS: answers})[1]["run_root"])
    cites = [] if named else [f"{ANSWERS}:1"]
    monkeypatch.setattr(pause, "_rows", lambda text, rows=pause._rows: [dict(row, provenance=[*row["provenance"], *(cites if row["display_order"] == 2 else [])]) for row in rows(text)])
    _mark(capsys, root, TEXT, [])
    monkeypatch.undo()
    assert submit_plan(capsys, root)[0] == 0
    if edited:
        (tmp_path / DOC).write_text(TEXT + "\nЕщё одно правило.\n", encoding="utf-8")
    with as_recorded(root) if edited else contextlib.nullcontext():  # as ``report`` reads a closed run
        said = render_markdown(build_report(tmp_path, root.name)[0])
    assert ("docs/otvety.md: Не засчитано: строка 1 «как в коде»" in said) is named and ("## Ответы аналитика, которые не засчитаны" in said) is named, said
