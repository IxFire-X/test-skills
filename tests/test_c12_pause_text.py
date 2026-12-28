"""C12 step 3: what the human is shown when the run stops — ``pause_text`` of ``prepare --stage scope``.  The questions of the document as items, each with the line, what is unclear, the
question of the marking and the place and the phrase to put into the document; no word of ours in the first line, no code numbers, seven items at once, twenty for «покажи все»."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest

from tests.helpers_run import api_with_capsys
from tests.test_c12_pause import DOC, GAP, STATUS_1, TBD, TEXT_3, _ask, _run, _scan
from tools import pause_text, scope_pause

FIRST = "Прежде чем писать кейсы, есть вопросы к документу."
TAIL_FLAT = "Ответьте на то, что знаете, — парой слов. «Не знаю» — пропуск: кейс проверит только то, что документ называет."
BY_NUMBERS = "Можно по номерам: „1 — 409, 2 — не знаю“."


def _prepare(capsys: pytest.CaptureFixture[str], root: Path) -> dict:
    code, out = api_with_capsys(capsys, ["prepare", "--run-root", str(root), "--stage", "scope"])
    assert code == 0, out
    return out["result"]


def _text(capsys: pytest.CaptureFixture[str], root: Path) -> str:
    return _prepare(capsys, root)["pause_text"]


def _many(project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], lines: list[str], warnings: list[str], *, pause: bool = False, worded_away: str = "") -> Path:
    """A run on a document of ``lines`` (the first is on line 3) with the marking of one requirement a line; *worded_away*: the words of the lines the text of a requirement of the marking lacks."""
    text = "# Требования\n\n" + "\n".join(lines) + "\n"
    root = _scan(project, monkeypatch, capsys, text, pause=pause)
    digest = "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
    heads = [at for at, line in enumerate(lines) if line.startswith("FR-")]  # a requirement a line that starts with FR-: the lines after it are its own
    rows = [{"source_requirement_id": f"SREQ-{n:04d}", "display_order": n, "text": lines[at].replace(worded_away, "") if worded_away else lines[at], "provenance": [f"{DOC}:{at + 3}"], "digest": digest} for n, at in enumerate(heads, 1)]
    code, out = api_with_capsys(capsys, ["prepare", "--run-root", str(root), "--stage", "context-marker:baseline"])
    assert code == 0, out
    Path(out["result"]["answer_slot"]).write_text(json.dumps({"schema_version": "5.0.0", "stage": "context-marker", "warnings": warnings, "artifacts": {
        "analytics_documentation": {"requirements": rows}, "source_code_and_diff": {"sources": ["(none) — no authorized source files"]}}}, ensure_ascii=False), encoding="utf-8")
    code, out = api_with_capsys(capsys, ["submit", "--run-root", str(root), "--stage", "context-marker:baseline"])
    assert code == 0, out
    return root


def _lines(count: int) -> list[str]:
    return [f"FR-{n:02d}. Операция номер {n} обрабатывает запрос и отвечает по документу." for n in range(1, count + 1)]


def _status(n: int, ask: str = "какой статус вернуть при отказе?") -> str:
    return _ask(n, "документ не называет статус отказа", ask)


def _numbered(text: str) -> int:
    return len(re.findall(r"(?m)^\d+\. ", text))


# ---- the text ---------------------------------------------------------------------------------------------------------------------------------

def test_the_first_line_has_no_word_of_ours(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    text = _text(capsys, _run(tmp_path, monkeypatch, capsys, [STATUS_1, TEXT_3]))
    assert text.splitlines()[0] == FIRST
    assert "разметк" not in FIRST and "SREQ" not in FIRST


def test_the_text_names_the_reason_the_file_of_the_requirements_and_how_to_answer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _run(tmp_path, monkeypatch, capsys, [STATUS_1, TEXT_3])
    head = _text(capsys, root).splitlines()
    assert head[1] == "Остановка: документ не говорит, каким статусом или текстом отвечать."
    assert head[2] == f"Что взято в требования — {root.resolve().relative_to(tmp_path.resolve()).as_posix()}/requirements.md." and head[3] == TAIL_FLAT and head[4] == BY_NUMBERS  # from the root of the project, no path of the machine


def test_an_item_is_two_lines_the_place_with_the_quote_and_the_question(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    text = _text(capsys, _run(tmp_path, monkeypatch, capsys, [STATUS_1, TEXT_3]))
    assert ("Каким статусом отвечать\n"
            "1. Строка 3, docs/requirements.md: «FR-01. Телефон владельца — 10 цифр.»\n"
            "   Документ не называет статус отказа. Какой статус вернуть при отказе?\n"
            "\nКаким текстом отвечать\n"
            "2. Строка 5, docs/requirements.md: «FR-03. Список визитов — по 5 на странице.»\n") in text
    assert "Вставить" not in text and "{…}" not in text  # the place and the phrase are the agent's: they are in the items


def test_the_phrase_of_a_status_names_the_status_of_the_response_and_of_a_text_its_text(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    items = _prepare(capsys, _run(tmp_path, monkeypatch, capsys, [STATUS_1, TEXT_3]))["pause_items"]
    assert items[0]["phrase"] == "Статус ответа — {…}." and items[1]["phrase"] == "Текст ответа — «{…}»."  # not «отказа»: the question may be of a repeated call, and its answer 200
    assert items[1]["insert_after"] == "FR-03. Список визитов — по 5 на странице."


def test_the_phrase_follows_the_language_of_the_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _many(tmp_path, monkeypatch, capsys, ["FR-01. The owner phone has ten digits.", "FR-02. Search by surname."], [_status(1), _ask(2, "не назван текст ответа", "какой текст вернуть?")])
    items = _prepare(capsys, root)["pause_items"]
    assert [item["phrase"] for item in items] == ["The response status is {…}.", "The response text is “{…}”."]


def test_no_default_answer_is_given(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    text = _text(capsys, _run(tmp_path, monkeypatch, capsys, [STATUS_1, TEXT_3]))
    assert "по умолчанию" not in text and "как в коде" not in text.split("Ответ «как в коде»")[0] and not re.search(r"\b400\b", text)  # a word: the text names the run, and its number may hold «400» inside
    assert "Ответ «как в коде» не принимаем" in text


def test_the_groups_come_in_the_order_status_text_the_rest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    other = _ask(4, "не сказано, какие поля нужны", "какие поля обязательны?", "поле")
    text = _text(capsys, _run(tmp_path, monkeypatch, capsys, [other, TEXT_3, STATUS_1]))
    assert text.index("Каким статусом отвечать\n") < text.index("Каким текстом отвечать\n") < text.index("Другое\n")


def test_the_numbers_of_the_items_run_through_the_groups(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    text = _text(capsys, _run(tmp_path, monkeypatch, capsys, [TEXT_3, STATUS_1]))
    assert "\n1. Строка 3," in text and "\n2. Строка 5," in text and text.index("\n1. Строка 3,") < text.index("\n2. Строка 5,")


def test_a_gap_and_a_mark_of_unset_come_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    text = _text(capsys, _run(tmp_path, monkeypatch, capsys, [GAP.replace("SREQ-0003", "SREQ-0004").replace("requirements.md:5", "requirements.md:6"), STATUS_1, TEXT_3], TBD))
    assert text.index("Помечено как неясное") < text.index("Каким статусом отвечать\n")
    assert "Строка 4, docs/requirements.md: «FR-02. Поиск по фамилии, TBD.»" in text and "Так и оставить, уточнить в документе" in text
    assert text.index("Нет результата, который можно проверить") < text.index("Помечено как неясное")


def test_a_gap_a_mark_and_a_question_of_the_rest_have_no_ready_phrase(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    other = _ask(4, "не сказано, какие поля нужны", "какие поля обязательны?", "поле")
    items = _prepare(capsys, _run(tmp_path, monkeypatch, capsys, [GAP, other, STATUS_1], TBD))["pause_items"]
    assert {item["group"]: item["phrase"] for item in items} == {"gap": "", "tbd": "", "статус": "Статус ответа — {…}.", "другое": ""}  # an answer «да» would be put into the document as the word «да.»
    assert all(item["insert_after"] for item in items if item["group"] != "tbd" or item["line"] is not None)


def test_a_pair_is_no_item(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    pair = "SREQ-0004: вход с неверным паролем — по документу: отказ; по коду: вход открыт (почему: проверка снята; a/B.java:7)"
    text = _text(capsys, _run(tmp_path, monkeypatch, capsys, [STATUS_1, TEXT_3, pair]))
    assert "вход открыт" not in text and "FR-04" not in text


def test_a_question_about_the_environment_stays_in_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    env = _ask(4, "не назван адрес сервера приёма", "какой адрес сервера использовать?", "поле")
    mail = _ask(2, "не назван текст письма об отказе, оно уходит через адрес сервера почты", "какой текст письма отправить?")
    text = _text(capsys, _run(tmp_path, monkeypatch, capsys, [STATUS_1, TEXT_3, env, mail]))
    assert "приёма" not in text and "использовать" not in text and "текст письма об отказе" in text  # the behaviour — a status or a text — is no environment, even a mail one


def test_a_question_names_the_environment_by_whole_words() -> None:
    def said(topic: str) -> dict[str, str]:
        return {"topic": topic, "ask": "какой?"}

    assert all(pause_text.environment(said(topic)) for topic in ("не назван адрес сервера", "не названа учётная запись", "какой порт", "не назван хост", "неясно окружение", "куда ходит стенд"))
    assert not any(pause_text.environment(said(topic)) for topic in ("не задана длина пароля", "адрес владельца не назван", "экспорт данных не описан", "портал не описан", "не назван транспорт", "не названа запись о визите", "какой сервис вызывается", "не назван хостинг"))


def test_the_text_has_no_code_numbers_even_where_the_model_wrote_them(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    said = _ask(1, "SREQ-0001 не называет статус, как и SREQ-0003 и CREQ-9", "какой статус вернуть, как в TC-B-12?")
    text = _text(capsys, _run(tmp_path, monkeypatch, capsys, [said, TEXT_3]))
    assert "SREQ" not in text and "CREQ" not in text and "TC-B" not in text and "это требование" in text.lower()
    assert "FR-03 (строка 5)" in text and "другое требование" in text  # the other requirement is named by the mark of the document and its line; one the marking does not know stays «другое требование»


def test_the_mark_of_a_requirement_is_the_first_word_of_its_line() -> None:
    marks = {"O07. Карточка владельца": "O07", "FR-02: поиск": "FR-02", "2.2.4. Два запроса": "2.2.4", "- **U05.** Профиль": "U05", "| O07 | текст |": "O07", "Поиск по фамилии": "",
             "Требует уточнения": "", "ОченьДлинноеСлово12345 поиск": "", "": "", "   ": ""}
    assert {line: pause_text.label_of(line) for line in marks} == marks


def test_a_place_is_named_by_the_mark_and_the_line_and_by_the_path_where_the_document_is_another() -> None:
    assert pause_text.place_words("O07", 25, "docs/a.md", "docs/a.md") == "O07 (строка 25)"
    assert pause_text.place_words("", 25, "docs/a.md", "docs/a.md") == "строка 25"
    assert pause_text.place_words("O07", 25, "docs/b.md", "docs/a.md") == "O07 (docs/b.md, строка 25)"
    assert pause_text.place_words("", 25, "docs/b.md", "docs/a.md") == "docs/b.md, строка 25"


def test_the_line_of_another_requirement_that_looks_like_a_secret_gives_its_place_without_a_mark() -> None:
    text = "# Требования\n\nFR-01. Телефон владельца — 10 цифр.\nSK9. Вход: password=Sup3rS3cretValue9\n"
    digest = "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
    rows = [{"source_requirement_id": f"SREQ-000{n}", "display_order": n, "text": line, "provenance": [f"{DOC}:{n + 2}"], "digest": digest} for n, line in enumerate(text.splitlines()[2:], 1)]
    marker = {"artifacts": {"analytics_documentation": {"requirements": rows}}, "warnings": [_ask(1, "противоречит SREQ-0002", "какое верно?")]}
    view = scope_pause.compose(marker, ["причина"], [], {DOC: text.encode("utf-8")}, [], None, ".pilot-runs/x/requirements.md")
    assert "Противоречит строка 4." in view["pause_text"] and "SK9" not in view["pause_text"] and "Sup3rS3cret" not in view["pause_text"]


def test_a_line_that_looks_like_a_secret_is_not_quoted() -> None:
    assert pause_text.shown_line("docs/a.md", "FR-01. Вход: password=Sup3rS3cretValue9") is None
    assert pause_text.shown_line("docs/a.md", "FR-01. Телефон владельца — 10 цифр.") == "FR-01. Телефон владельца — 10 цифр."


def test_an_item_without_a_quote_names_the_place_only() -> None:
    item = {"n": 1, "kind": "question", "group": "статус", "requirement": "SREQ-0001", "path": DOC, "line": 3, "last_line": 3, "quote": None, "unclear": "не назван статус", "ask": "какой статус?",
            "insert_after": None, "phrase": "Статус ответа — {…}."}
    text = pause_text.render([item], ["причина"], None, 1)
    assert "1. Строка 3, docs/requirements.md: (строка не показана: в ней похоже на секрет)" in text and "Вставить" not in text


def test_a_requirement_of_several_lines_takes_the_last_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _many(tmp_path, monkeypatch, capsys, ["FR-01. Телефон владельца", "принимается из десяти цифр.", "", "FR-02. Поиск по фамилии."], [_status(1), _ask(2, "не назван текст ответа", "какой текст вернуть?")])
    text = _text(capsys, root)
    item = _prepare(capsys, root)["pause_items"][0]
    assert "1. Строка 3, docs/requirements.md: «FR-01. Телефон владельца»" in text and (item["line"], item["last_line"], item["insert_after"]) == (3, 4, "принимается из десяти цифр.")


def test_a_long_line_is_cut_at_the_end_by_words(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    long = "FR-01. " + "Система принимает номер телефона владельца и проверяет его длину до сохранения " * 3 + "по правилам."
    root = _many(tmp_path, monkeypatch, capsys, [long, "FR-02. Поиск по фамилии."], [_status(1), _ask(2, "не назван текст ответа", "какой текст вернуть?")])
    result = _prepare(capsys, root)
    item = result["pause_text"].split("1. Строка 3, ")[1].split("\n\n")[0].splitlines()
    assert item[0].startswith("docs/requirements.md: «FR-01. Система принимает") and item[0].endswith("…»") and len(item[0]) < 140
    after = result["pause_items"][0]["insert_after"]
    assert after.startswith("…") and after.endswith("по правилам.") and len(after) <= 62 and not after[1:].startswith(" ")


# ---- the caps ---------------------------------------------------------------------------------------------------------------------------------

def test_seven_items_at_once_and_the_rest_by_the_word(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _many(tmp_path, monkeypatch, capsys, _lines(12), [_status(n) for n in range(1, 13)])
    result = _prepare(capsys, root)
    text = result["pause_text"]
    assert _numbered(text) == 7 and "7. Строка 9," in text and "8. Строка" not in text
    assert "Ещё 5 требований с вопросами: скажите «покажи все» или откройте questions-for-analyst.md." in text
    assert _numbered(result["pause_text_all"]) == 12 and "Ещё" not in result["pause_text_all"].split("Ответ «как в коде»")[0]


def test_twenty_items_for_show_all_and_the_rest_in_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _many(tmp_path, monkeypatch, capsys, _lines(25), [_status(n) for n in range(1, 26)])
    result = _prepare(capsys, root)
    assert _numbered(result["pause_text_all"]) == 20 and "Ещё 5 требований с вопросами: откройте questions-for-analyst.md." in result["pause_text_all"]
    assert len(result["pause_items"]) == 20


def test_the_file_is_named_only_where_it_holds_the_rest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    lines = [f"FR-{n:02d}. Операция номер {n} — TBD." for n in range(1, 10)] + ["FR-10. Операция номер 10 возвращает список."]  # a mark the marking worded away is the code's own finding: the file of the questions has no line of it
    result = _prepare(capsys, _many(tmp_path, monkeypatch, capsys, lines, [], worded_away=" — TBD"))
    assert _numbered(result["pause_text"]) == 7 and "Ещё 2 требования с вопросами: скажите «покажи все»." in result["pause_text"] and "questions-for-analyst" not in result["pause_text"]


def test_the_count_of_the_rest_is_said_in_the_right_case() -> None:
    said = {1: "1 требование с вопросами", 2: "2 требования с вопросами", 4: "4 требования с вопросами", 5: "5 требований с вопросами", 11: "11 требований с вопросами", 12: "12 требований с вопросами",
            14: "14 требований с вопросами", 21: "21 требование с вопросами", 22: "22 требования с вопросами", 25: "25 требований с вопросами"}
    assert {count: pause_text.requirements_count(count) for count in said} == said


def test_no_second_text_where_seven_are_all(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    result = _prepare(capsys, _run(tmp_path, monkeypatch, capsys, [STATUS_1, TEXT_3]))
    assert "pause_text_all" not in result and "Ещё" not in result["pause_text"]


def test_the_first_seven_are_the_gaps_and_the_marks_then_5xx_then_the_order_of_the_document(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    lines = _lines(10)
    lines[8] = "FR-09. Операция номер 9 — TBD."
    five = _ask(10, "код отвечает 500, документ молчит", "чем нужно отвечать?")
    gap = "SREQ-0008 сценарий (docs/requirements.md:10) — нет наблюдаемого канала — блокирует проверку — как проверить?"  # a gap that names a requirement the marking also asks about is a question
    root = _many(tmp_path, monkeypatch, capsys, lines, [_status(n) for n in range(1, 8)] + [five, gap])
    items = _prepare(capsys, root)["pause_items"]
    shown = [item["line"] for item in items[:7]]
    assert sorted(shown) == [3, 4, 5, 6, 10, 11, 12] and {item["kind"] for item in items[:7]} == {"gap", "tbd", "question"}
    text = _prepare(capsys, root)["pause_text"]
    assert "Строка 12," in text and "Строка 11," in text and "Строка 10," in text and "Строка 9," not in text


# ---- the items for the agent --------------------------------------------------------------------------------------------------------------------

def test_the_items_for_the_agent_hold_the_requirement_the_place_and_the_phrase(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    item = _prepare(capsys, _run(tmp_path, monkeypatch, capsys, [STATUS_1, TEXT_3]))["pause_items"][0]
    assert item == {"n": 1, "kind": "question", "group": "статус", "requirement": "SREQ-0001", "path": DOC, "line": 3, "last_line": 3, "quote": "FR-01. Телефон владельца — 10 цифр.",
                    "unclear": "документ не называет статус отказа", "ask": "какой статус вернуть при отказе?", "also": [], "insert_after": "FR-01. Телефон владельца — 10 цифр.", "after_block": False, "phrase": "Статус ответа — {…}.", "answer_head": f"Ответ к FR-01 ({DOC}, строка 3, «Телефон владельца — 10 цифр.»): "}


# ---- a request alone, and the other stops -------------------------------------------------------------------------------------------------------------

def test_a_request_without_questions_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _run(tmp_path, monkeypatch, capsys, [], pause=True)
    result = _prepare(capsys, root)
    assert result["pause_items"] == [] and result["pause_text"].splitlines()[0] == "Разметка готова: посмотрите, что взято в требования."  # no question: the first line does not say there are
    assert "Остановка: вы попросили сначала показать разметку." in result["pause_text"] and "Вопросов к документу нет" in result["pause_text"]
    assert f"Что взято в требования — {root.resolve().relative_to(tmp_path.resolve()).as_posix()}/requirements.md." in result["pause_text"]


def test_a_request_shows_the_questions_of_the_marking_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    text = _text(capsys, _run(tmp_path, monkeypatch, capsys, [_ask(1, "не сказано, сколько цифр", "сколько цифр нужно?", "границы")], pause=True))
    assert "Остановка: вы попросили сначала показать разметку." in text and "Сколько цифр нужно?" in text and "Другое\n" in text


def test_the_draft_of_the_questions_is_written_for_a_stop_by_the_request(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _run(tmp_path, monkeypatch, capsys, [_ask(1, "не сказано, сколько цифр", "сколько цифр нужно?", "границы")], pause=True)
    assert _prepare(capsys, root)["questions_draft"] == str(root / "questions-for-analyst.md") and (root / "questions-for-analyst.md").is_file()


def test_a_gap_stop_shows_its_gap_as_an_item(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    text = _text(capsys, _run(tmp_path, monkeypatch, capsys, [GAP]))
    assert "Остановка: в требованиях есть пробел: нет наблюдаемого результата." in text and "Нет результата, который можно проверить\n1. Строка 5," in text and "Как проверить?" in text


def test_the_text_is_one_for_the_whole_answer_and_the_answer_forms_stay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    result = _prepare(capsys, _run(tmp_path, monkeypatch, capsys, [STATUS_1, TEXT_3]))
    assert "answers" in result and "scope_gaps" in result and result["pause_reasons"] == ["документ не говорит, каким статусом или текстом отвечать"]


def test_the_skill_tells_the_agent_what_to_write_where_there_is_no_phrase() -> None:
    skill = (Path(__file__).resolve().parents[1] / "skills" / "orchestrate" / "SKILL.md").read_text(encoding="utf-8")
    assert "`phrase` is empty" in skill and "one sentence" in skill and "`insert_after`" in skill


def test_the_language_of_a_line_is_told_by_its_letters() -> None:
    assert pause_text.is_russian("Поиск по фамилии") and pause_text.is_russian("search по id") and not pause_text.is_russian("Search by surname 12") and not pause_text.is_russian("")
