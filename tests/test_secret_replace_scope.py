"""The replacement of a password in a CSV of cases changes the password and nothing else: a structure of data (a JSON array or object) after the key
``password`` is the message of a field's check, no value, and is not looked for in the other cells."""
from __future__ import annotations

import csv
import io

from tools.cases_import import read_cases

STEP, DATA, EXPECTED = (f"Test Script (Step-by-Step) - {name}" for name in ("Step", "Test Data", "Expected Result"))
HEADER = ["Key", "Name", "Objective", "Labels", STEP, DATA, EXPECTED]


def _steps(data: str, expected: str) -> tuple[str, str]:
    stream = io.StringIO(newline="")
    csv.writer(stream).writerows([HEADER, ["", "Поле", "", "", "Отправить", data, expected]])
    step = read_cases(stream.getvalue().encode("utf-8"))[0]["steps"][0]
    return step["test_data"], step["expected"]


def test_an_array_of_messages_under_password_is_no_value_and_not_looked_for_elsewhere() -> None:
    data, expected = '{"password": ["Unknown field."]}', '{"extra": ["Unknown field."]}'
    assert _steps(data, expected) == (data, expected)


def test_an_object_under_password_is_no_value() -> None:
    data, expected = '{"password": {"error": "Too short"}}', 'error: "Too short" for the field'
    assert _steps(data, expected) == (data, expected)


def test_a_plain_array_after_the_key_is_no_value() -> None:
    data, expected = 'password: ["Unknown field."]', 'extra: ["Unknown field."]'
    assert _steps(data, expected) == (data, expected)


def test_a_string_value_and_the_same_value_elsewhere_are_both_replaced() -> None:
    assert _steps('{"password": "s3cr3t!"}', "Ответ содержит s3cr3t! в тексте") == ('{"password": "<пароль>"}', "Ответ содержит <пароль> в тексте")


def test_a_password_in_brackets_that_is_no_structure_is_replaced_too() -> None:
    assert _steps("password: [abc123XY]", "в ответе [abc123XY] виден") == ("password: <пароль>", "в ответе <пароль> виден")


def test_a_string_without_blanks_in_an_array_under_password_is_the_value_and_is_looked_for_elsewhere() -> None:
    assert _steps('{"password": ["abc123XY"]}', "Ответ содержит abc123XY в тексте") == ('{"password": ["<пароль>"]}', "Ответ содержит <пароль> в тексте")


def test_the_same_in_an_array_after_a_plain_key() -> None:
    assert _steps('password: ["abc123XY"]', "в ответе abc123XY виден") == ('password: ["<пароль>"]', "в ответе <пароль> виден")


def test_a_message_with_a_blank_in_an_array_stays_and_so_does_a_second_message_after_a_value() -> None:
    data, expected = '{"password": ["Unknown field.", "Too short"]}', 'extra: ["Unknown field."]'
    assert _steps(data, expected) == (data, expected)


def test_a_short_value_in_brackets_that_only_the_cell_rule_reads_is_replaced() -> None:
    assert _steps("pwd=[abc]", "Форма принята") == ("pwd=<пароль>", "Форма принята")


def test_a_code_in_an_array_is_replaced_in_its_cell_only_and_not_looked_for_elsewhere() -> None:
    assert _steps('{"password": ["Required"]}', "Required field is empty") == ('{"password": ["<пароль>"]}', "Required field is empty")


def test_a_code_in_an_array_does_not_reach_the_name_of_a_case() -> None:
    stream = io.StringIO(newline="")
    csv.writer(stream).writerows([HEADER, ["", "Required fields", "", "", "Отправить", '{"password": ["Required"]}', "Форма принята"]])
    assert read_cases(stream.getvalue().encode("utf-8"))[0]["title"] == "Required fields"


def test_a_quote_inside_the_string_of_an_array_is_part_of_the_value() -> None:
    assert _steps('{"password": ["Pa\'ss123"]}', "Форма принята")[0] == '{"password": ["<пароль>"]}'
    assert _steps('{"password": ["ab\\"c123XY"]}', "Форма принята")[0] == '{"password": ["<пароль>"]}'


def test_a_string_that_starts_with_signs_of_a_structure_is_a_value() -> None:
    assert _steps('{"password": "[]Qw1!"}', "Форма принята")[0] == '{"password": "<пароль>"}'
    assert _steps('{"password": "{}Qw1!"}', "Форма принята")[0] == '{"password": "<пароль>"}'
    assert _steps("pwd=[]Qw1!", "Форма принята")[0] == "pwd=<пароль>"


def test_single_quotes_of_an_array_hold_a_value_found_elsewhere() -> None:
    assert _steps("password: ['abc123XY']", "в ответе abc123XY виден") == ("password: ['<пароль>']", "в ответе <пароль> виден")
    assert _steps("{'password': ['abc123XY']}", "Форма принята")[0] == "{'password': ['<пароль>']}"


def test_a_blank_after_the_bracket_of_an_array_does_not_hide_its_value() -> None:
    assert _steps('{"password": [ "abc123XY" ]}', "Форма принята")[0] == '{"password": [ "<пароль>" ]}'


def test_empty_brackets_and_braces_under_password_are_no_value() -> None:
    for data in ('{"password": []}', '{"password": {}}'):
        assert _steps(data, "Форма принята")[0] == data


def test_a_quoted_string_that_opens_like_a_structure_is_a_value() -> None:
    assert _steps('{"password": "[{Qw1!"}', "Форма принята")[0] == '{"password": "<пароль>"}'
