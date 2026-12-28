"""The code that came and the code the test wanted are read in one place (``quarantine.answer_codes``): the group of the failures, the line about the stand, the words of a repair and the
note in the file of the test say the same of one text.  Where it is not seen which of the codes came, none is named."""
from __future__ import annotations

import re

import pytest

from tools import quarantine, repair_circle

# (the text of a failure as it is kept, the code that came, the code the test wanted); the usual texts first
TEXTS = {
    "JUnit": ("org.opentest4j.AssertionFailedError: expected: <201> but was: <403>", "403", "201"),
    "MockMvc": ("java.lang.AssertionError: Status expected:<201> but was:<403>", "403", "201"),
    "MockMvc with the name of a code": ("java.lang.AssertionError: Status expected:<201 CREATED> but was:<400 BAD_REQUEST>", "400", "201"),
    "RestAssured": ("java.lang.AssertionError: Expected status code <201> but was <403>.", "403", "201"),
    "pytest": ("assert 403 == 201", "403", "201"),
    "pytest with where": ("assert 201 == 403\n +  where 403 = <Response [403]>.status_code", "403", "201"),
    "pytest with the line of the test": ("assert response.status_code == 201\nE   assert 403 == 201\nE    +  where 403 = <Response [403]>.status_code", "403", "201"),
    "a check of the package": ("AssertionError: ASSERT-B1-003-06-1-1: expected 400, got 404", "404", "400"),
    "a set-up of the package": ("com.example.ArticleApiTest$SetupFailed: SETUP-1 failed: HTTP 403, body: {}", "403", None),
    "an answer with no JSON": ("DELETE /owners/1 answered 204 without a JSON object, body: ", "204", None),
    "got": ("AssertionError: Expected status 201, got 403", "403", "201"),
    "got after the wanted one": ("AssertionError: 201 expected, got 403", "403", "201"),
    "Jest": ("Expected: 201\nReceived: 403", "403", "201"),
    "an exception of requests": ("requests.exceptions.HTTPError: 500 Server Error: Internal Server Error for url: https://localhost:8080/api/users", "500", None),
    "unexpected status": ("SETUP-1-1 failed: unexpected status 500, body: {}", "500", None),
    "unexpected response status": ("Unexpected response status 401", "401", None),
    "unexpected status code": ("SETUP-1-1 failed: Unexpected status code: 403", "403", None),
    "OkHttp": ("java.io.IOException: Unexpected code Response{protocol=http/1.1, code=500, message=, url=https://localhost:8080/api/orders}", "500", None),
    "Russian": ("AssertionError: ожидался ответ 201, пришёл 403", "403", "201"),
    "Russian, the wanted one in brackets": ("AssertionError: код ответа 403 (ожидался 201)", "403", "201"),
    "should be, and the status": ("Заказ должен создаться: статус 500", "500", None),
    "should be, in English": ("Order should be created, status=500", "500", None),
    "should return": ("SETUP-1 should return 201 but got 500", "500", "201"),
    "should be the code": ("SETUP-1: должен быть 201, а пришёл 403", "403", "201"),
    "a full stop after the code": ("SETUP-1: ожидался ответ 201, пришёл 403.", "403", "201"),
    "returned": ("POST /orders вернул 500", "500", None),
    "the wanted code alone": ("SETUP-1: ожидался ответ 201", None, "201"),
    "the line of the test alone": ("assert response.status_code == 201", None, "201"),
    "two codes and no word": ("SETUP-1 201 403", None, None),
    "two codes that came": ("ASSERT-1: got unexpected 200; ASSERT-2: expected 200, got 500", None, "200"),
    "a port and a time": ("SETUP-1 POST https://stand:443/visits: timeout=300", None, None),
    "no code": ("Multiple Failures (2 failures)", None, None),
    # the code of the server stands before the body of its answer, whose own «code» is the application's
    "a body with its own code": ('SETUP-1 failed: 403 Forbidden: {"code":120,"message":"no rights"}', "403", None),
    "RestTemplate": ('org.springframework.web.client.HttpClientErrorException$NotFound: 404 : "{"code":310,"error":"no order"}"', "404", None),
    "Feign": ('feign.FeignException$BadRequest: [400 Bad Request] during [POST] to [https://x/orders] [Api#create()]: [{"code":211}]', "400", None),
    "a status in the body too": ('404 Not Found: [{"status":404,"code":101}]', "404", None),
    "HTTP before the body": ('SETUP-1 failed: HTTP 400, body: {"code":120}', "400", None),
    "httpx": ("Client error '404 Not Found' for url 'https://localhost:8080/api/orders/250'", "404", None),
    "a template in the path": ("SETUP-1: GET /orders/{id} ответил 404", "404", None),
    "a code in the body alone": ('SETUP-1 failed: {"id":250,"status":503}', "503", None),
    "a pair quoted in the body": ('SETUP-1 failed: 400 Bad Request: {"message":"expected 200 but was 201"}', "400", None),
    # the words around a body are the words of the failure: AssertJ puts the pair after the description, which holds the body
    "a pair after the body": ('[ASSERT-1-1: 500 {"detail":"An unexpected error occurred","status":500,"title":"NoResourceFoundException"}] expected: 400 but was: 500', "500", "400"),
    "a pair after a reply with its body": ('[ASSERT-1-2 Reply[status=200, body={"articles":[],"articlesCount":0}]] expected: 422 but was: 200', "200", "422"),
    "a pair after a body cut in its middle": ('[ASSERT-1-3: 500 {"a":{"detail":"An unexpected … "status":500}] expected: 400 but was: 500', "500", "400"),
    "a pair after a page": ("[ASSERT-1-4: 500 <html><body>Error 1001</body></html>] expected: 201 but was: 500", "500", "201"),
    # the digits of an address of an object, of a digest or of another word are no code
    "an address of a python object": ("assert not []\n +  where [] = <tests.test_b1._Checks object at 0x0000023B4DF2D590>.failed", None, None),
    "HTTP and the code in one word": ("SETUP-1 failed: HTTP404 on /orders", "404", None),
    "HTTP inside the name of a test": ("OrderTest.shouldReturnHttp404 failed", None, None),
    "a digest and a hex number": ("SETUP-1: digest 9f404ab, id 7c201e, at 0x2D500", None, None),
    "AssertJ, the actual one on its own line": ('[ASSERT-1-5: status of DELETE /owners/17, body: {"status":404}] \nExpecting actual:\n  404\nto be less than:\n  300 ', "404", None),
    "a number of the data": ("SETUP-1: заказ 150 не создан: статус 500", "500", None),
    "a number of the path": ("SETUP-1 DELETE /orders/250: 403", "403", None),
    "a number of the query": ("SETUP-1 GET /orders?id=250: 403", "403", None),
    "the id of a case": ("rows TC-101+TC-102 not created: 403", "403", None),
}


UNCALLED = {"the id of a case"}  # a bare number nothing calls a code: the group and the mark read it, the line about the stand does not ask a person about it


@pytest.mark.parametrize("name", TEXTS)
def test_one_text_is_read_the_same_by_all_who_ask(name: str) -> None:
    text, came, wanted = TEXTS[name]
    assert quarantine.answer_codes(text)[:2] == (came, wanted)

    rule, key, expected = quarantine.failure_cause("failure", text, True, reads_status=True)  # the group of the failures
    assert (rule == "status") == bool(came and wanted) and (rule != "status" or (key, expected) == (came, wanted))
    said = f"ответ {came}" if came and name not in UNCALLED else None
    assert repair_circle.answer_of_stand("AssertionError", text) == said  # the words of a repair
    assert quarantine.stand_key("com.x.T$SetupFailed", text) == said  # the line about the stand

    note = quarantine._note("ASSERT-1", text).split("ASSERT-1", 1)[-1]  # the mark in the file of the test
    if came and wanted:
        assert f"ожидали {wanted}, пришло {came}" in note, note
    else:
        assert set(re.findall(r"(?<![\w-])[1-5]\d\d(?![\w-])", note)) <= {came} and "ожидали" not in note, note


@pytest.mark.parametrize(("text", "said"), [
    ("expected: <true> but was: <false>", "ожидали true, пришло false"),
    ("expected: <1000> but was: <999>", "ожидали 1000, пришло 999"),
    ('SETUP-1: 500 {"status":500,"title":"NoResourceFoundException"}', "HTTP 500"),
    ('[DELETE /owners/17, body: {"status":404,"title":"DataIntegrityViolationException"}] Expecting actual: 404 to be less than: 300', "HTTP 404"),
], ids=["a flag", "a counter", "a code the body calls a status", "the same, a check"])
def test_the_mark_still_says_what_it_said(text: str, said: str) -> None:
    assert said in quarantine._note("ASSERT-1", text)


# the line about the stand is a question to a person: it names a code only where the text itself called the number one, or where a test library wrote the pair
@pytest.mark.parametrize("text", [
    "SETUP-1: expected 3 owners in the list, got 250",
    "SETUP-1: в списке ожидалось 3 владельца, получено 250",
    "SETUP-2: баланс после пополнения должен быть 500, получили 300",
    "SETUP-1: id созданного владельца 412 не найден в списке",
    "SETUP-1: expected owner id 105 but was 106",
    "SETUP-3: загружено 512 байт из 1024",
    "SETUP-1: сервер вернул 500 записей",
    "SETUP-1: server returned 404 rows",
    "SETUP-1: got 404 rows",
    "SETUP-1: the list returned 250",
    "SETUP-1: баланс должен быть 250, получено 201",
    "SETUP-1: Expecting actual: 250 to be less than: 300",
    "SETUP-1 failed: 512",
    "SETUP-1: создано записей: 500",
    "SETUP-1: не хватает мест (300)",
    "SETUP-1: got 250",
    "SETUP-1: expected 3 owners in the list, got 404",
    "SETUP-1: сервер вернул 200 записей",
    "SETUP-1: ошибка в строке 412",
    "SETUP-1: parse error 1001",
    "SETUP-1: ждали 500 записей, получили 300",
], ids=["got a count", "a count, Russian", "a balance", "an id", "an id and another", "bytes", "rows after a failure status, Russian", "rows after a missing status", "got rows", "returned a count", "a wanted number that is no status", "a count against a bound", "no status at the end", "a count after a colon", "300 in brackets", "got alone, no status", "got a status beside a count", "a server and a count of success", "an error at a line", "an error that is no status", "a count waited for"])
def test_a_number_of_the_data_is_no_answer_of_the_stand(text: str) -> None:
    assert quarantine.stand_key("com.x.T$SetupFailed", text) is None
    assert repair_circle.answer_of_stand("AssertionError", text) is None


@pytest.mark.parametrize(("text", "code"), [
    ("SETUP-1: ожидался id в ответе, ответ 200: {}", "200"),
    ("SETUP-1: POST /owners вернул 201, но поле id пустое", "201"),
    ("DELETE /owners/1018 answered 404 without a JSON object, body:", "404"),
    ("SETUP-1 DELETE /orders/250: 403", "403"),
    ("SETUP-1: the stand answered 503", "503"),
    ("SETUP-1: 201 Created, but no id", "201"),
    ("SETUP-1: Gateway Timeout: 504", "504"),
    ("SETUP-1: expected: <201> but was: <403>", "403"),
    ("SETUP-1: assert 403 == 201", "403"),
    ("SETUP-1: должен быть 201, а пришёл 403", "403"),
    ("AssertionError: ASSERT-B1-003-06-1-1: expected 400, got 404", "404"),
    ("[ASSERT-B1-007-01-1-1] Expecting actual: 200 to be greater than or equal to: 400", "200"),
    ("SETUP-1 failed: 503", "503"),
    ("SETUP-1: ошибка: 500.", "500"),
    ("SETUP-1: owner not created (400)", "400"),
    ("SETUP-1: expected 200, got 302", "302"),
    ('SETUP-1: POST /owners -> 500', '500'),
    ('SETUP-1: server returned 500', '500'),
    ('SETUP-1: сервер вернул 503', '503'),
    ('SETUP-1: стенд вернул 502', '502'),
    ('SETUP-1: Сервер вернул ошибку 500', '500'),
    ('SETUP-1: Ошибка 500 при создании владельца', '500'),
    ('SETUP-1: HttpServerErrorException$InternalServerError: 500 : "boom"', '500'),
    ('SETUP-1: [500] during [POST] to [https://x/owners] [Api#create()]: []', '500'),
    ('SETUP-1: ждали 201, пришло 500', '500'),
    ('SETUP-1: expected 2xx, got 500', '500'),
    ('SETUP-1: status 201 expected, 500 received', '500'),
    ('SETUP-1: got 404', '404'),
    ('SETUP-1: got 500 from POST https://localhost:8080/owners', '500'),
    ('SETUP-1: пришёл 500', '500'),
    ('SETUP-1: 401', '401'),
    ('SETUP-1: сервер вернул 500 ошибку', '500'),
    ('SETUP-1: сервер вернул 403 статус', '403'),
    ('SETUP-1: server returned 500 status', '500'),
    ('SETUP-1: server returned 404 response', '404'),
    ('SETUP-1: got 503 response', '503'),
], ids=["the word «ответ»", "a request returned", "a request answered", "a request and its answer", "answered", "a phrase after", "a phrase before", "a pair of JUnit", "a pair of pytest", "two statuses in words", "a check of the package", "AssertJ, a class of statuses", "alone after failed", "alone after a Russian word", "alone in brackets", "a redirect for a success", "a request and an arrow of two signs", "the server returned", "the server returned, Russian", "the stand returned", "the server returned an error", "an error with its number", "a class of an HTTP library", "Feign", "waited and came", "a class of statuses wanted", "received after the number", "got, the one number", "got, the one number beside an address", "came, the one number", "the number alone", "500 ошибку", "403 статус", "500 status", "404 response", "got 503 response"])
def test_a_code_the_text_calls_one_is_named(text: str, code: str) -> None:
    assert quarantine.stand_key("com.x.T$SetupFailed", text) == f"ответ {code}"


# the class of an error of an HTTP library stands apart from its text: the number the text begins with is the code
@pytest.mark.parametrize(("kind", "text"), [
    ("org.springframework.web.client.HttpServerErrorException$InternalServerError", '500 : "{\\"error\\":\\"boom\\"}"'),
    ("feign.FeignException$InternalServerError", "[500] during [POST] to [https://x/owners] [Api#create()]: []"),
], ids=["Spring", "Feign"])
def test_the_type_of_an_error_of_a_library_names_the_number_of_its_text(kind: str, text: str) -> None:
    assert quarantine.stand_key(kind, text) == "ответ 500"
