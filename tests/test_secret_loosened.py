"""Four forms that are no password, each where the user said it: a field type with its size in a document, a route in code and documents, a Russian phrase in
code, «{{ name }}» in code and settings.  Each ends exactly there; none of them reaches a CSV of cases or a text for outside."""
from __future__ import annotations

from pathlib import Path

import pytest

from tools.secret_rules import assigned_spans, quoted_line_rule, secret_rule

PASSED = {
    "type-table": ("docs/t.md", "| password | VARCHAR(255) |"),
    "type-colon": ("docs/t.md", "secret: NVARCHAR(50)"),
    "type-number": ("docs/t.md", "token: varchar2(100), обязательное"),
    "type-scale": ("docs/t.txt", "password: DECIMAL(10, 2)."),
    "type-russian": ("docs/t.md", "пароль: Строка(255)"),
    "type-specification": ("api/openapi.yaml", "openapi: 3.0.0\nfields:\n  password: VARCHAR(255)\n"),
    "route-document": ("docs/t.md", "password: /auth/reset-password"),
    "route-code": ("src/A.java", 'String token = "/api/v1/token";'),
    "route-call": ("src/A.java", 'props.put("password", "/account/reset");'),
    "phrase-code": ("src/A.java", 'String password = "Введите пароль ещё раз";'),
    "phrase-numbers": ("src/a.ts", 'const secret = "Пароль: от 8 до 2048 знаков (ASCII).";'),
    "braces-yaml": ("app.yml", 'password: "{{ vault_db_password }}"\n'),
    "braces-json": ("app.json", '{"password": "{{ env.password }}"}'),
    "braces-code": ("src/a.py", 'password = "{{ db_password }}"'),
}
_TAIL = "9f8e" + "7d6c" + "5b4a"  # invented
STAYED = {
    "type-unclosed": ("docs/t.md", "password: Winter(2024"),
    "type-six-digits": ("docs/t.md", "password: VARCHAR(123456)"),
    "type-tail": ("docs/t.md", "password: VARCHAR(255)Qw3rtyZx"),
    "type-no-type": ("docs/t.md", "password: Winter(2024)"),
    "type-in-code": ("src/A.java", 'String password = "VARCHAR(255)";'),
    "type-in-settings": ("app.yml", "password: VARCHAR(255)\n"),
    "route-in-settings": ("app.yml", "token: /api/v1/token\n"),
    "route-with-digits": ("src/A.java", 'String token = "/api/V9xQ2abc/key";'),
    "route-with-query": ("docs/t.md", "password: /api/token?key=Qw3rtyZx9"),
    "route-one-slash": ("src/A.java", 'String password = "/qwertyzx";'),
    "phrase-long-number": ("src/A.java", 'String password = "пароль для входа 48151623";'),
    "phrase-latin-word": ("src/A.java", 'String password = "вход для admin Qwertyuiop";'),
    "phrase-one-russian": ("src/A.java", 'String password = "Пароль qwert yuiop";'),
    "phrase-in-settings": ("app.yml", "password: Введите пароль ещё раз\n"),
    "braces-filter": ("app.yml", "password: \"{{ x | default('Qw3rtyZx9') }}\"\n"),
    "braces-tail": ("app.yml", 'password: "{{ x }}Qw3rtyZx9"\n'),
    "braces-code-tail": ("src/a.py", 'password = "{{ x }}-Qw3rtyZx9"'),
    # a tail of digits or capitals is no address of lower case letters (security review of wave 1, H1)
    "route-hex-after-dash": ("src/A.java", 'String token = "/hooks/deploy-' + _TAIL + '";'),
    "route-hex-after-underscore": ("docs/t.md", "password: /hooks/a_" + _TAIL),
    "route-capitals-in-name": ("src/A.java", 'String token = "/x/:Sup3r' + 'S3cret";'),
    "route-digits-in-braces": ("src/A.java", 'String token = "/x/{Id' + _TAIL + '}";'),
    "route-long-version": ("src/A.java", 'String token = "/x/v48151' + '62342";'),
    "route-uuid": ("src/A.java", 'String token = "/abcdefab-1234-4abc-8def-' + _TAIL + '/in";'),
}


def _rule(name: str, text: str) -> str | None:
    found = secret_rule(Path(name), text.encode("utf-8"), name)
    return found[0] if found else None


@pytest.mark.parametrize("name, text", PASSED.values(), ids=PASSED)
def test_each_loosened_form_is_no_secret(name: str, text: str) -> None:
    assert _rule(name, text) is None


@pytest.mark.parametrize("name, text", STAYED.values(), ids=STAYED)
def test_each_loosened_form_ends_where_the_user_said(name: str, text: str) -> None:
    assert _rule(name, text) is not None


@pytest.mark.parametrize("text", ["secret: NVARCHAR(50)", "password: /auth/reset-password", "пароль: Строка(255)"])
def test_the_loosened_forms_reach_neither_a_csv_nor_a_text_for_outside(text: str) -> None:
    assert quoted_line_rule("", text) and quoted_line_rule(".md", text)
    assert assigned_spans(text) and _rule("cases/c.csv", f"Name,Step\nВход,{text}\n")


def test_a_route_of_a_line_of_settings_is_still_hidden_when_shown() -> None:
    assert quoted_line_rule(".yml", 'password: "{{ vault_db_password }}"') and quoted_line_rule(".java", 'String token = "/api/v1/token";')


WORDS = ("required", "optional", "mandatory", "undefined", "nullable", "character", "timestamp", "datetime", "smallint", "varbinary")  # the whole list: a word more is a decision


@pytest.mark.parametrize("name", ["docs/t.md", "docs/t.txt", "docs/t.adoc", "docs/t.rst"])
@pytest.mark.parametrize("word", WORDS)
def test_a_word_that_is_never_a_value_is_no_secret_in_a_document(word: str, name: str) -> None:
    for said in (word, word.capitalize(), word.upper()):
        assert _rule(name, f"password: {said}\nThe end.\n") is None


@pytest.mark.parametrize("text", [
    "token: required", "| password: required |", "`password: required`", "**password: required**", "password: required.\n", "(password: required)", "- `password`: required", "pwd: required",
    "пароль: required; optional", 'say "password: required"', "password: required, optional", "password: required (обязательное поле)", "password: required | пароль пользователя |",
    "password: required, пароль для входа, до 64 знаков", "password: required\r\nlogin: optional\r\n",
    "/auth/token → access_token и refresh_token в ответе.", "Поле token: refresh_token.", "token: access_token", "token: id_token, token_type, expires_in"])
def test_the_word_with_words_of_a_text_behind_it_is_no_secret(text: str) -> None:
    assert _rule("docs/t.md", text) is None


VALUE = "Qw3rty" + "Zx9!"  # invented


@pytest.mark.parametrize("name, text", [
    *(("docs/t.md", f"password: {value}") for value in (
        "required1", "Requ1red!", "required!", "requiredpass", "required_1", "required-Qw3rty", "required.Qw3rty", "required/Qw3rty", "required=Qw3rty", "required,Qw3rty", "required;Qw3rty",
        "required)Qw3rty", "required.)Qw3rty", "required`Qw3rty", "required*Qw3rty", "required|Qw3rty", "required:Qw3rty", "rEquired", "1required", "'required'", '"required"', "sunshine", "requisite",
        f"required, {VALUE}", f"required ({VALUE})", f"required / {VALUE}", f"required {VALUE}", f"required | {VALUE} |", f"required — {VALUE}", f"required, например {VALUE}", f"required, пароль для входа {VALUE}",
        f"required.\t{VALUE}", "required, sunshine", "required, up to 64", "required, admin", "required, 1234", "required (secretpass)", f"required, optional, {VALUE}", f"required `{VALUE}`",
        "required" + " " * 500 + VALUE, "required, обязательно sunshine",
        "super_secret_pass", "correct_horse_battery", "min_length=8", "access_token1", "Access_token", "my_access_token", f"access_token {VALUE}", "string_value")),
    ("docs/t.md", "token: my_admin_token"),
    ("docs/t.md", "/auth/token → my_admin_token"),
    ("docs/t.md", f"/auth/token → access_token {VALUE}"),
    ("docs/t.md", f"password: required\npassword: {VALUE}"),
    ("docs/t.md", f"пароль: required, {VALUE}"),
    ("docs/t.markdown", "password: required"),
    ("docs/t.bru", "password: required"),
    ("docs/t.html", "password: required"),
    ("docs/t.csv", "password: required"),
    ("docs/t.md.csv", "token: access_token"),
    ("app.properties", "password=required"),
    ("app.yml", "password: required\n"),
    ("app.json", '{"password": "required"}'),
    ("src/a.py", 'password = "required"'),
    ("README", "password: required"),
])
def test_a_value_like_the_word_or_behind_it_and_a_file_that_is_no_document_stay_a_secret(name: str, text: str) -> None:
    assert _rule(name, text) is not None


def test_the_word_reaches_neither_a_csv_nor_a_text_for_outside() -> None:
    assert assigned_spans("password: required") and quoted_line_rule(".md", "password: required") is not None
