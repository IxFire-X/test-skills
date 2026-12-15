"""v0.10, C3: what goes on from the cases — to the model, to the folder of the run, to a CSV — is read by one reader of passwords."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_secret_replace import V
from tests.test_secret_replace_review import _documents
from tests.test_zephyr_template import TEMPLATE_ROW, _cases_only_run, _published, _rows, _template_bytes

CSV_LINE = "— (разметка сослалась на строку CSV с кейсами, её текст здесь не показываем)"
SAID = f"password: {V}"
HIDDEN = "password: <пароль>"  # the value is replaced, the key stays: what the package does with a cell of a CSV


def test_a_password_in_a_template_value_is_hidden_in_the_import_csv(tmp_path: Path) -> None:
    from tools.zephyr_template_export import build_import_csv, read_template

    document, bundle_csv = _published(tmp_path)
    (tmp_path / "stubs.csv").write_bytes(_template_bytes(row=[*TEMPLATE_ROW[:-1], SAID]))
    data = build_import_csv(bundle_csv.read_bytes(), document, read_template(tmp_path, "stubs.csv"), automated_case_ids=set())
    _delimiter, rows = _rows(data)
    assert V.encode() not in data and dict(zip(rows[0], rows[1]))["Story Points"] == HIDDEN


def test_a_password_in_a_template_column_name_is_hidden_in_the_import_csv(tmp_path: Path) -> None:
    from tools.zephyr_template_export import build_import_csv, read_template

    document, bundle_csv = _published(tmp_path)
    (tmp_path / "stubs.csv").write_bytes(_template_bytes().replace(b"Story Points", SAID.encode()))
    data = build_import_csv(bundle_csv.read_bytes(), document, read_template(tmp_path, "stubs.csv"), automated_case_ids=set())
    _delimiter, rows = _rows(data)
    assert V.encode() not in data and rows[0][-1] == HIDDEN


def test_a_password_in_a_template_column_name_is_not_printed_or_recorded(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools.zephyr_template_export import export_import_csv

    project, run_root, bundle_csv = _cases_only_run(tmp_path, capsys)
    (project / "zephyr" / "stubs.csv").write_bytes(_template_bytes().replace(b"Story Points", SAID.encode()))
    result = export_import_csv(project, run_root.name, bundle_csv)
    assert V not in json.dumps(result, ensure_ascii=False) and V not in (run_root / "zephyr-import.json").read_text(encoding="utf-8")
    assert result["columns_added"] == [HIDDEN]


def test_a_csv_line_mark_shows_its_own_phrase_in_the_requirements_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.requirement_lines import requirement_source
    from tools.requirements_file import _cell

    source = requirement_source({"provenance": ["cases/zephyr.csv:2"]}, _documents(tmp_path, monkeypatch))
    assert _cell(source) == CSV_LINE


def test_a_record_of_the_csv_is_still_quoted_from_its_cells_beside_a_line_mark(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.requirement_lines import requirement_source

    source = requirement_source({"provenance": ["cases/zephyr.csv:2", "cases/zephyr.csv#строка 2"]}, _documents(tmp_path, monkeypatch))
    assert source["record"] == 2 and source["missing"] is None and V not in source["text"]


# ---- the declaration with a type: one rule for the form «name — type — a value in quotes», not one for each language ----

S = "Abcdefgh1x"  # invented: eight signs and more


def _rule(rel: str, text: str) -> str | None:
    from tools.secret_rules import secret_rule

    found = secret_rule(Path(rel), text.encode("utf-8"), rel)
    return found and found[0]


@pytest.mark.parametrize(("rel", "line"), [
    ("src/A.kt", f'val password: String = "{S}"'),
    ("src/A.kt", f'var apiKey: String? = "{S}"'),
    ("src/a.ts", f"const password: string = '{S}';"),
    ("src/a.ts", f"private token: string = '{S}';"),
    ("src/a.go", f'password := "{S}"'),
    ("src/a.go", f'var password string = "{S}"'),
    ("src/a.swift", f'let secret: String = "{S}"'),
    ("src/a.py", f'password: str = "{S}"'),
    ("src/A.kt", f'val dbPassword: String = "{S}"'),
])
def test_a_declaration_with_a_type_and_a_literal_leaves_the_file_out(rel: str, line: str) -> None:
    assert _rule(rel, f"class A {{\n  {line}\n}}\n") == "token-assignment-v1"


@pytest.mark.parametrize("line", [
    "fun login(user: String, password: String) {",  # a parameter with no value
    "val password: String = read()",  # a value of a call
    'val password: String = env("DB_PASSWORD")',
    f'val password: String = "{S[:4]}"',  # shorter than eight signs
    f'if (password == "{S}") {{',
    f'if password != "{S}" {{',
    'val message: String = "password: String = expected"',  # a text that speaks of a declaration
    'throw IllegalStateException("password: String required")',
    f'<Link to="/recover-password" className="{S}">',  # a quote after the key, then a word and «=»: an attribute, no type
    f"""(b'<property name="password" value="{S}"/>', False)""",
    f'val tokenType: String = "{S}"',  # the key is the end of the name, not its beginning
    f'if not password:\n    error = "{S}"',  # the type stands on the line of the key
    'val token: String = "java.net.socks.password"',  # a dotted name of a property, as before
])
def test_a_declaration_with_a_type_and_no_literal_stays_in_the_inventory(line: str) -> None:
    assert _rule("src/A.kt", f"class A {{\n  {line}\n}}\n") is None


def test_the_readme_opening_names_the_declaration_with_a_type_and_the_value_of_a_call() -> None:
    """The README of 0.9.1 promised the rule for the declaration with a type and kept the promise in no test (the delivery text is a part of the delivery)."""
    root = Path(__file__).resolve().parents[1]
    section = (root / "README.md").read_text(encoding="utf-8").split("\n## Пароли в документах и кейсах\n", 1)[1].split("\n## ", 1)[0]
    flat = " ".join(section.split())
    assert ('В исходном коде он читает и строку с типом между именем и значением: Kotlin `val password: String = "…"`, TypeScript `const password: string = "…"`, '
            'Go `password := "…"`, `var password string = "…"`; значение — в кавычках, от 8 знаков.') in flat
    assert "значение из вызова: `val password: String = read()`" in flat
