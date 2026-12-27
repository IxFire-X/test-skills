"""A code of an answer in the text of a failure is told from a port and from a time: a silent https stand is not called one that answered."""
from __future__ import annotations

import pytest

from tools import quarantine, repair_circle

SETUP = "com.x.OwnersTest$SetupFailed"
SILENT = "нет соединения"


@pytest.mark.parametrize("message", [
    "SETUP-S1 failed: java.net.ConnectException: Connection refused: stand.local/10.0.0.5:443",
    "SETUP-S1 POST https://stand:443/visits: java.net.ConnectException: Connection refused",
    "HttpHostConnectException: Connect to stand:443 [stand/10.0.0.5] failed: Connection refused",
    "ConnectException: Failed to connect to localhost:443",
    "ConnectException: Failed to connect to /[0:0:0:0:0:0:0:1]:443",
    "SETUP-S1 HTTPSConnectionPool(host='stand', port=443): Max retries exceeded (Caused by ConnectTimeoutError(ConnectException, timeout=300))",
    "HTTPSConnectionPool(host='stand', port=443): SocketTimeoutException: Read timed out. (read timeout=300)",
    "ConnectException: порт 443 закрыт", "ConnectException: ('10.0.0.5', 443)",
    "SocketTimeoutException: 300 millis", "HttpTimeoutException: request timed out after 300ms", "HttpTimeoutException: timeout of 300 exceeded",
    "SocketTimeoutException: connectTimeoutMs: 500", "SocketTimeoutException: timed out after 300",
    "ConnectException: Connection refused: api:443", "ConnectException: Connection refused: no further information: backend:500",
    "ConnectException: connect timed out: api:443",
])
def test_a_port_and_a_time_are_no_answer_of_the_stand(message: str) -> None:
    assert quarantine.stand_is_silent(SETUP, message) and quarantine.stand_key(SETUP, message) == SILENT
    assert repair_circle.answer_of_stand(SETUP, message) == SILENT


@pytest.mark.parametrize("message, code", [
    ("SETUP-1: POST /visits ответил 404", "404"), ("SETUP-batch-a-001-01 POST /products answered 500", "500"), ("SETUP-1 ответ 500", "500"),
    ("SETUP-1 status 404", "404"), ("SETUP-1 <503>", "503"), ("SETUP-1 status:404", "404"), ('SETUP-1 {"status":503}', "503"), ("SETUP-1 code=500", "500"),
    ("SETUP-1 POST /visits:404", "404"), ("SETUP-1 HTTP 403, body: {}", "403"), ("SETUP-1 HTTP 443", "443"),
    ("SETUP-1 HTTP 504 Gateway Timeout", "504"), ("SETUP-1 Gateway Timeout: 504", "504"), ("SETUP-1 Request Timeout 408", "408"),
    ("SETUP-1 POST /owners: a.b.HttpServerErrorException$GatewayTimeout: 504 Gateway Timeout: [no body]", "504"),
    ("SETUP-1 a.b.HttpClientErrorException$RequestTimeout: 408 Request Timeout: [no body]", "408"), ("SETUP-1 GatewayTimeout: 504", "504"),
    ("SETUP-1 ответил 500 с телом ошибки", "500"), ("SETUP-1 POST https://stand:443/visits ответил 404 за 300 ms", "404"),
])
@pytest.mark.parametrize("body", ["", " body: java.net.ConnectException: db down"])
def test_the_answer_of_the_application_is_read_as_before(message: str, code: str, body: str) -> None:
    assert not quarantine.stand_is_silent(SETUP, message + body) and quarantine.stand_key(SETUP, message + body) == f"ответ {code}"


@pytest.mark.parametrize("message", [
    "SETUP-1: на запрос подготовки ожидался ответ 201, пришёл 403 Forbidden", "SETUP-1: ожидался статус 201, получен 403", "SETUP-1: должен быть 201, а пришёл 403", "SETUP-1: код ответа 403 (ожидался 201)",
    "SETUP-1: ожидали 201, получили 403", "SETUP-1 expected 201 but was 403", "SETUP-1 expected: <201> but was: <403>", "SETUP-1 status 403, expected 201", "SETUP-1 got 403, want 201",
    "SETUP-1 was 201 expected, got 403", "SETUP-1: вместо 201 вернулся 403", "SETUP-1: 403 вместо 201", "SETUP-1: ожидалось, что сервер вернёт 201, ответ 403", "SETUP-1: должен вернуть 201, вернул 403",
    "SETUP-1 POST /owners returned 403 instead of 201", "SETUP-1: сервер ответил 403, ожидался ответ 201",
    "SETUP-1: ответ 403, ожидалось, что сервер вернёт 201", "SETUP-1 201 expected but 403", "SETUP-1 HTTP 403 {\"error\": \"code 201 is not allowed\"}"])
def test_the_code_the_test_wanted_is_not_told_as_the_answer(message: str) -> None:
    """Live (№ 257, story 9): the person and the model that mends were told «сервер ответил 201» of a stand that answered 403."""
    assert repair_circle.answer_of_stand(SETUP, message) == quarantine.stand_key(SETUP, message) == "ответ 403"


@pytest.mark.parametrize("message", ["SETUP-1: ожидался ответ 201", "SETUP-1 expected status 201"])
def test_a_text_that_names_the_wanted_code_alone_says_nothing_of_the_answer(message: str) -> None:
    assert repair_circle.answer_of_stand(SETUP, message) is quarantine.stand_key(SETUP, message) is None


def test_a_refused_connection_beside_the_wanted_code_is_a_silent_stand() -> None:
    assert quarantine.stand_key(SETUP, "SETUP-1: ожидался ответ 201: java.net.ConnectException: Connection refused") == "нет соединения"


def test_a_text_with_a_port_alone_says_nothing_of_the_answer() -> None:
    assert quarantine.stand_key(SETUP, "SETUP-S1 failed: https://stand:443/visits") is None
