"""The text of a failure keeps its label and its end: the rules of secrets read the whole line, then it is cut in characters (J1)."""
from __future__ import annotations

import json
from xml.sax.saxutils import quoteattr

import pytest

from tools.execution_journal import canonical_runner_output
from tools.quarantine import failure_groups, failure_note
from tools.run_tests import parse_junit_bytes
from tools.secret_rules import worded_password

EN = ["must not be empty, please fill the field in"] * 5
RU = ["Поле «Номер договора» обязательно для заполнения", "Поле «Дата начала» не может быть раньше сегодняшней", "Поле «ИНН» должно содержать 10 или 12 цифр",
      "Поле «Сумма» должно быть больше нуля", "Поле «Телефон» заполнено неверно"]


def _answer(ref: str, texts: list[str]) -> str:
    """A failure of AssertJ ``as(…)`` with the body of the answer in its label, as the autotests of the package write it."""
    body = json.dumps({"errors": [{"field": f"f{index}", "message": text} for index, text in enumerate(texts)]}, ensure_ascii=False)
    return f"[{ref} HTTP status; POST /contracts -> HTTP 400 {body}] \nexpected: 201\n but was: 400"


def _recorded(message: str) -> str:
    """What the reading of a JUnit report keeps of a failure with *message*."""
    xml = f'<testsuite tests="1"><testcase classname="a.T" name="m"><failure type="org.opentest4j.AssertionFailedError" message={quoteattr(message)}>x</failure></testcase></testsuite>'
    return parse_junit_bytes(xml.encode("utf-8")).cases[0].message


@pytest.mark.parametrize("texts", [EN, RU], ids=["english", "russian"])
def test_five_failures_with_a_body_keep_their_checks_and_are_one_cause(texts: list[str]) -> None:
    rows, by, checks = [], {}, {}
    for index in range(5):
        ref = f"ASSERT-B1-00{index}-01-1-1"
        text = _recorded(_answer(ref, texts[index:] + texts[:index]))
        mark, note = failure_note(text)
        assert mark == ref
        rows.append({"file": "T.java", "method": f"m{index}", "ref": mark, "kind": "failure", "message": note})
        by["T.java", f"m{index}"], checks[ref] = text, True
    assert [(group["rule"], group["count"]) for group in failure_groups(rows, by, checks)] == [("status", 5)]


def test_a_long_text_keeps_its_label_and_what_was_expected() -> None:
    text = _recorded(_answer("ASSERT-B1-001-01-1-1", RU * 5))
    assert len(text) <= 500 and text.startswith("[ASSERT-B1-001-01-1-1 HTTP status; POST /contracts -> HTTP 400") and text.endswith("expected: 201 but was: 400")


@pytest.mark.parametrize("label", ["ASSERT-B1-001-01-1-1", "SETUP-B1-0001-01"])
def test_a_hidden_text_keeps_the_label_in_brackets(label: str) -> None:
    assert _recorded(f"[{label}] login failed for pwd=Qx7vRt9pLm2") == f"[{label}] <redacted>"
    assert failure_note(_recorded(f"[{label} HTTP status; pwd=Qx7vRt9pLm2] expected: 201"))[0] == label


@pytest.mark.parametrize("message", ["login failed for pwd=Qx7vRt9pLm2", "пароль: Qx7vRt9pLm2", "expected {'pwd': 'Qx7vRt9pLm2'}"])
def test_a_password_under_pwd_or_a_russian_key_is_hidden(message: str) -> None:
    assert _recorded(message) == "<redacted>"


@pytest.mark.parametrize("message", ["Дата начала 31.12.2025 раньше сегодняшней", "версия 1.2.3 не найдена", "31.12.2025"])
def test_a_date_and_a_version_of_digits_hide_nothing(message: str) -> None:  # the user's word of 23.12.2026: three parts of digits alone, in the text of a failure alone
    assert _recorded(message) == message


@pytest.mark.parametrize("word", ["api.company.example", "1.2.3b", "Ab1.Cd2.Ef3", "31.12.20251231235959", "пароль: 31.12.2025"])
def test_any_other_word_of_three_parts_is_hidden_as_before(word: str) -> None:
    assert _recorded(f"отказ {word} конец") == "<redacted>"


def test_a_word_after_the_russian_key_is_a_text() -> None:
    assert _recorded("пароль: неверный") == "пароль: неверный"


def test_the_new_rule_reads_pwd_and_the_russian_key_alone() -> None:
    assert worded_password("pwd: Qx7vRt9pLm2") and not worded_password('token: "Qx7vRt9pLm2"')


def test_a_record_of_before_is_checked_by_the_rules_it_was_written_by() -> None:
    assert canonical_runner_output("pwd=Qx7vRt9pLm2") == b"pwd=Qx7vRt9pLm2"


def test_a_secret_in_the_cut_middle_of_a_line_hides_the_line() -> None:
    token = "ghp_" + "a1B2c3D4" * 5  # invented
    assert _recorded("expected 200 " + "x " * 400 + f"token {token} " + "y " * 400) == "<redacted>"


@pytest.mark.parametrize("name", ["java.net.ConnectException", "java.io.IOException", "java.lang.OutOfMemoryError"])
def test_the_name_of_an_error_of_java_is_no_token(name: str) -> None:
    from tools.quarantine import stand_is_silent

    said = _recorded(f"SETUP-1 GET https://stand/visits: {name}")
    assert said == f"SETUP-1 GET https://stand/visits: {name}" and _recorded(name) == name
    assert stand_is_silent("com.x.OwnerTest$SetupFailed", said) is (name == "java.net.ConnectException")


@pytest.mark.parametrize("word", ["my.secret.Exception", "java.net.CredentialException", "app.auth.TokenError", "abc.def.ghi", "kjhsd.qweoiu.Zxcvbn", "java.net.ConnectException1", "Java.net.ConnectException",
                                  "java.n3t.ConnectException", "java.net.connectException", "java.net.Connect_Exception", "java.net.Exceptional", "eyJhbGciOi.eyJzdWIi.abcException", "sk-java.net.IOException"])
def test_a_word_of_three_parts_that_is_no_such_name_stays_hidden(word: str) -> None:
    assert _recorded(f"отказ {word} конец") == "<redacted>"
