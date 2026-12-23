"""The forms of a password the package did not read before v0.11: a call that sets one, the name «pass», the line of a build, of a Dockerfile and of SQL, a
key of a kubeconfig, the files of ``.netrc`` and ``.pgpass`` — and what is none of them."""
from __future__ import annotations

from pathlib import Path

import pytest

from tools.secret_rules import quoted_line_rule, secret_rule

TOKEN, PASSWORD, KEY, PRIVATE = "token-assignment-v1", "password-assignment-v1", "private-key-pem-v1", "private-extension-v1"
V = "Qw3rty" + "Zx9"  # invented
SHORT = "Zx9" + "q"
FORMS = {
    "set-call": ("src/Cfg.java", f'ds.setPassword("{V}");', TOKEN),
    "builder-call": ("src/Cfg.java", f'User.builder().password("{V}")', TOKEN),
    "connection": ("src/Cfg.java", f'DriverManager.getConnection(url, "app", "{V}")', TOKEN),
    "put": ("src/Cfg.java", f'props.put("password", "{V}")', TOKEN),
    "pass-variable": ("src/Cfg.java", f'String dbPass = "{V}";', TOKEN),
    "pass-yaml": ("src/main/resources/application.yml", f"db:\n  pass: {V}\n", PASSWORD),
    "pass-environment": ("docker-compose.yml", f"services:\n  db:\n    environment:\n      DB_PASS: {V}\n", PASSWORD),
    "gradle": ("build.gradle", f"credentials {{ username 'ci'; password '{V}' }}", PASSWORD),
    "dockerfile": ("Dockerfile", f"ENV DB_PASSWORD {V}", PASSWORD),
    "netrc": (".netrc", f"machine nexus login ci password {V}", PRIVATE),
    "pgpass": (".pgpass", f"db:5432:app:app:{V}", PRIVATE),
    "sql-identified": ("init.sql", f"CREATE USER app IDENTIFIED BY '{V}';", PASSWORD),
    "sql-password": ("init.sql", f"CREATE ROLE app LOGIN PASSWORD '{V}';", PASSWORD),
    "kubeconfig": ("kube/config.yaml", "users:\n- user:\n    client-key-data: " + "LS0tLS1CRUdJTiBS" * 4 + "\n", KEY),
    "backticks": ("src/api.ts", f"const password = `{V}`;", TOKEN),
    "backticks-go-short": ("src/a.go", f"password := `{V}`", TOKEN),
    "backticks-go-typed": ("src/a.go", f"var password string = `{V}`", TOKEN),
    "backticks-ts-typed": ("src/api.ts", f"const password: string = `{V}`;", TOKEN),
}
SHOWN = {name: form for name, form in FORMS.items() if name not in {"netrc", "pgpass"}}  # those two fall out by the name of the file


def _rule(name: str, text: str) -> str | None:
    found = secret_rule(Path(name), text.encode("utf-8"), name)
    return found[0] if found else None


@pytest.mark.parametrize("name, text, rule", FORMS.values(), ids=FORMS)
def test_each_new_form_of_a_password_leaves_its_file_out(name: str, text: str, rule: str) -> None:
    assert _rule(name, text) == rule


@pytest.mark.parametrize("name, text, rule", SHOWN.values(), ids=SHOWN)
def test_a_new_form_is_hidden_from_a_text_for_a_person(name: str, text: str, rule: str) -> None:
    line = next(line for line in reversed(text.splitlines()) if line.strip())
    assert quoted_line_rule(Path(name).suffix, line) is not None, line


@pytest.mark.parametrize("name, text", [
    ("build.gradle", f"password '{SHORT}'"), ("build.gradle", f'password = "{SHORT}"'), ("init.sql", f"IDENTIFIED BY '{SHORT}';"),
    ("app.yml", f"db_pass: {SHORT}\n"), ("app.json", f'{{"dbPass": "{SHORT}"}}'), ("Dockerfile", f"ARG DB_PASSWORD={SHORT}"),
    ("api.dockerfile", f"ENV API_TOKEN {SHORT}"),
])
def test_a_short_password_of_a_build_or_a_setting_is_read(name: str, text: str) -> None:
    assert _rule(name, text) == PASSWORD


@pytest.mark.parametrize("text", ['user.setPassword("password");', 'User.builder().password("secret")', 'props.put("password", "changeme")'])
def test_the_word_of_an_example_in_a_new_call_is_no_secret(text: str) -> None:
    assert _rule("src/Cfg.java", text) is None


@pytest.mark.parametrize("line", [f"password := `two words {V}`", "password := `${DB_PASSWORD}`", "var password string = `********`"])
def test_a_sentence_or_a_stub_in_backticks_after_a_type_is_no_password(line: str) -> None:
    assert _rule("src/a.go", line) is None


def test_the_word_of_an_example_set_to_a_key_is_a_secret_as_before() -> None:
    assert _rule("src/Cfg.java", 'String password = "password";') == TOKEN


@pytest.mark.parametrize("name, text", [
    ("src/Cfg.java", f'// user.setPassword("{V}");'), ("src/Cfg.java", f' * ds.setPassword("{V}")'), ("src/cfg.py", f'# user.set_password("{V}")'),
])
def test_a_new_call_in_a_line_of_a_comment_is_no_secret(name: str, text: str) -> None:
    assert _rule(name, text) is None


@pytest.mark.parametrize("name, text", [
    ("app.yml", "pass: true\n"), ("app.yml", "pass: false\n"), ("app.yml", "pass: 98%\n"), ("app.yml", "pass: 1200\n"), ("app.yml", "pass: null\n"),
    ("report.json", '{"pass": 120}'), ("report.json", '{"pass": "100%"}'), ("report.json", '{"pass": "12 of 14"}'), ("run.sh", "PASS=1000\n"),
])
def test_a_pass_that_is_no_string_is_no_password(name: str, text: str) -> None:
    assert _rule(name, text) is None


@pytest.mark.parametrize("name, text", [
    ("src/Cfg.java", 'user.setPassword("<password>");'), ("src/Cfg.java", 'user.setPassword("${DB_PASSWORD}");'),
    ("src/Cfg.java", 'user.setPassword("xxxxxxxxxxx");'), ("src/Cfg.java", 'user.setPassword("************");'),
    ("src/Cfg.java", 'config.getPassword("db.main.password");'), ("build.gradle", "password '$nexusPassword'"),
    ("build.gradle", 'password System.getenv("NEXUS_PASSWORD")'), ("Dockerfile", "ENV DB_PASSWORD $DB_PASSWORD"),
    ("Dockerfile", "ENV PASSWORD_FILE /run/secrets/db"), ("Dockerfile", "ENV ALLOW_EMPTY_PASSWORD true"), ("init.sql", "IDENTIFIED BY '<пароль>';"),
    ("app.yml", "pass: ${DB_PASS}\n"), ("app.yml", "pass: '{{ vault_pass }}'\n"), ("app.yml", "pass: <пароль>\n"),
])
def test_a_placeholder_of_a_new_form_is_no_secret(name: str, text: str) -> None:
    assert _rule(name, text) is None


@pytest.mark.parametrize("name, text", [
    ("app.yml", f"compass: {V}\n"), ("src/Cfg.java", f'String bypass = "{V}";'), ("app.yml", f"pass_policy: {V}\n"), ("src/Cfg.java", f'String passed = "{V}";'),
])
def test_a_word_that_only_holds_pass_is_no_password(name: str, text: str) -> None:
    assert _rule(name, text) is None


@pytest.mark.parametrize("name", ["docs/api.md", "docs/api.txt", "docs/api.adoc"])
def test_a_new_form_in_a_document_stays_in_the_inventory(name: str) -> None:
    assert _rule(name, f'user.setPassword("{V}")\npass: {V}\nDB_PASS: {V}\n') is None


def test_a_pass_of_a_specification_stays_in_the_inventory() -> None:
    assert _rule("api/openapi.yaml", f"openapi: 3.0.0\nexample:\n  pass: {V}\n") is None


@pytest.mark.parametrize("name", ["src/a.py", "src/Cfg.java"])
def test_a_backtick_is_no_string_of_python_or_java(name: str) -> None:
    assert _rule(name, f'HELP = "set password: `{V}`";') is None


def test_a_pass_under_four_signs_is_no_password() -> None:
    assert _rule("app.yml", "db:\n  pass: Zx9\n") is None


def test_a_comment_after_a_pass_of_a_setting_does_not_hide_it() -> None:
    assert _rule("app.yml", f"db:\n  pass: {V} # of the stand\n") == PASSWORD


def test_a_form_under_a_comment_with_its_word_is_still_read() -> None:
    text = f'// setPassword("x") of a test\nint passes = 1;\nds.setPassword("{V}");\n'
    assert secret_rule(Path("src/Cfg.java"), text.encode(), "src/Cfg.java")[0] == TOKEN


@pytest.mark.parametrize("name", ["src/Cfg.java", "deploy/app.yml"], ids=["source", "settings"])
def test_a_token_of_a_service_is_found_in_code_and_in_settings(name: str) -> None:
    text = 'key: "' + "ghp_" + "Zk3q9Lm2" * 3 + '"\n'
    assert secret_rule(Path(name), text.encode(), name)[0] == "github-token-v1"
