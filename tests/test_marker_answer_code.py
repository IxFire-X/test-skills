"""A number is a code of an answer where it stands by a word of an answer (not more than four words between), alone or in a list of codes (a comma, «/», «или», «и», «либо»).  It is none where
it is denied: the number right after «не» or «вместо», the end of its range («500-599») and the numbers tied to it by «/», «или», «и», «либо» (a comma ties only in a list that ends with such a word), nor where a unit of measure or a counted thing follows it; another number between the word and the code takes nothing away.  ``tools.marker_notes``: ``says_5xx`` (one such question stops a run) and the number of ``question_theme``."""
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
    "коды ответа 502 и 504",
    "отвечает 400 либо 503",
    "ответ на GET /users/1 500",
    "отвечает на /orders?page=2 500",
    "ответ не 200, а 500",  # another number between the word and the code
    "возвращает не 404, а 500",
    "статус не 201, а 503",
    "отвечает не 500, а 503",
    "возвращает 200 при успехе и 500 при ошибке",
    "ожидается 400, приходит 500",
    "отвечает 201, при дубле — 500",
    "статус 200 → 500 после правки",
    "ответ вместо 200 — 500",
    "ответ на шаге 3 — 500",
    "ответ на 2-й запрос — 500",
    "ответ через 30 секунд — 504",
    "коды ответа 500-599",
    "статус 500-504",
    "status 404 or 500",
    "HTTP 400 or 500",
    "коды ответа 500 503 504",
    "ответ на стороне 500",
    "возвращает 400, 401, 403, 404 или 500",  # a list longer than the words between
    "возвращает 400, 401, 403, 404 и 500",
    "ответы: 200, 201, 204, 400, 401, 403, 404, 500",
    "ответ вместо 201, 500",  # a comma after a denied number goes on with the denial only in a list that ends with a conjunction
    "отвечает вместо 201, 500",
    "ответ не 404, 500",
    "статус не 200, 500",
    "ответ не 400/404, 500",
    "ответ не 400 или 404, 500",
    "ответ не 400, 404 или 422, 500",
    "отвечает 200, а не 404, 500",  # doubtful: it stops
    "ответ не 200 - 500",  # a dash with blanks sets against, it is no range
    "ответ не 404 или 500, а 503",  # the denied list is one word, the code after it stays near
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
    "в ответе не более 500",
    "статус не 404 или 500",  # the whole list is denied
    "статус не 404 и 500",
    "статус не 200 или 500",
    "статус не 4xx или 5xx",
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
    "возвращает 500 рублей",
    "даёт 500 мкс",
    "даёт 500 нс",
    "даёт 500 суток",
    "даёт 500 дней",
    "даёт 500 лет",
    "выдаёт 500 слов",
    "выдаёт 500 чисел",
    "выдаёт 500 цифр",
    "выдаёт 500 задач",
    "выдаёт 500 сообщений",
    "выдаёт 500 запросов",
    "выдаёт 500 файлов",
    "выдаёт 500 попыток",
    "status 500 ms",
    "статус не 500",
    "отдаёт не 500",
    "ответ вместо 500 приходит пустым",
]


DENIED = [
    "ответ не 400, 404 или 500",
    "ответ не 400, 404 и 500",
    "отвечает не 400, 404",
    "отвечает 200, а не 404, 500 или 503",
    "статус не 404/500",
    "статус не 404 либо 500",
    "ответ не 500-599",  # a denied range
    "статус не 500–599",
    "коды ответа не 500-599, а 400-499",
    "ответ не 400-499 или 500-599",
    "ответ не 404. Лимит очереди задач 500",  # a denied number stays a word: no code from afar is drawn in
    "ответ НЕ 500",
    "ответ Вместо 500 пуст",
    "ответ не  500",
    "ответ не\t500",
    "ответ не\n500",
]


@pytest.mark.parametrize("text", CODES)
def test_a_code_of_an_answer_is_read(text: str) -> None:
    assert marker_notes.says_5xx(text) is True


@pytest.mark.parametrize("text", NOT_CODES + NOT_CODES_NOW + DENIED)
def test_a_number_that_is_no_code_is_not_read(text: str) -> None:
    assert marker_notes.says_5xx(text) is False


def _marker(ask: str) -> dict:
    rows = [{"source_requirement_id": "SREQ-0001", "display_order": 1, "text": "требование", "provenance": ["docs/r.md:3"], "digest": "sha256:0"}]
    return {"artifacts": {"analytics_documentation": {"requirements": rows}}, "warnings": [f"SREQ-0001 вопрос границы (docs/r.md:3) — {ask} — закреплять ли это?"]}


def test_a_question_about_a_duration_stops_nothing() -> None:
    assert scope_pause.theme_rows(_marker("дробь секунд читается как миллисекунды ('.7' даёт 7 мс, а не 500)")) == []


def test_a_question_about_a_code_of_an_answer_stops() -> None:
    assert [row["requirement"] for row in scope_pause.theme_rows(_marker("приложение отвечает ошибкой сервера 500"))] == ["SREQ-0001"]
