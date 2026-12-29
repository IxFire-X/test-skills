"""A number is a code of an answer only where it stands by a word of an answer: no other number between them (the codes of one list are read as one), and after the
number neither a unit of measure nor a counted thing.  ``tools.marker_notes``: ``says_5xx`` (one such question stops a run) and the number of ``question_theme``."""
import pytest

from tools import marker_notes, scope_pause

CODES = [
    "возвращает 500",
    "статус 503",
    "ответ 5xx",
    "код ошибки 500",
    "отвечает 502 при пустой корзине",
    "код отвечает 500, документ молчит",
    "HTTP 500 вместо 400",
    "HTTP/1.1 503 приходит без тела",
    "приложение отвечает ошибкой сервера 500",
    "отвечает 500 с сообщением «нет»",
    "отвечает 500 с телом ошибки",
    "отдаёт 502 без тела",
    "документ ждёт 409, а отдаётся 500",
    "при limit=0 отвечает 500",
    "the code answers with status 500",
    "отвечает 404 или 500",
    "ответ 502/503 на запрос",
    "возвращает 400, 500 или 503",
]

NOT_CODES = [
    "лимит 500 символов",
    "порт 587 включён",
    "строки 565, 574",
    "статус 400 вместо 404",
    "ответ 512 байт",
    "ожидается 500 записей",
    "даёт 500 мс",
    "от 100 до 500",
    "ответ от 100 до 500",
    "ошибка у 500 пользователей",
    "тайм-аут 5 с, а не 500 мс",
    "отвечает за 500 заказов",
    "в ответе не более 500 записей",
]

NOT_CODES_NOW = [  # read as a code before
    "'.7' даёт 7 мс, а не 500",
    "даёт 100 строк, а не 500",
    "отвечает 200, а не 500",
    "отвечает 201 вместо 500",
    "даёт 500 с.",
    "отдаёт 500 миллисекунд",
    "даёт 500 минут",
    "даёт 500 часов",
    "выдаёт 500 значений",
    "отдаёт 500 знаков",
    "возвращает 500 МБ",
    "ожидается 500 000 записей",
    "возвращает 500,5 рубля",
    "status 500 ms",
]


@pytest.mark.parametrize("text", CODES)
def test_a_code_of_an_answer_is_read(text: str) -> None:
    assert marker_notes.says_5xx(text) is True


@pytest.mark.parametrize("text", NOT_CODES + NOT_CODES_NOW)
def test_a_number_that_is_no_code_is_not_read(text: str) -> None:
    assert marker_notes.says_5xx(text) is False


def _marker(ask: str) -> dict:
    rows = [{"source_requirement_id": "SREQ-0001", "display_order": 1, "text": "требование", "provenance": ["docs/r.md:3"], "digest": "sha256:0"}]
    return {"artifacts": {"analytics_documentation": {"requirements": rows}}, "warnings": [f"SREQ-0001 вопрос границы (docs/r.md:3) — {ask} — закреплять ли это?"]}


def test_a_question_about_a_duration_stops_nothing() -> None:
    assert scope_pause.theme_rows(_marker("дробь секунд читается как миллисекунды ('.7' даёт 7 мс, а не 500)")) == []


def test_a_question_about_a_code_of_an_answer_stops() -> None:
    assert [row["requirement"] for row in scope_pause.theme_rows(_marker("приложение отвечает ошибкой сервера 500"))] == ["SREQ-0001"]
