"""A quoted password whose quote the file format writes another way (``""`` in CSV, ``\\"`` in JSON and YAML, an entity in markup)
is a secret all the same."""
from __future__ import annotations

import csv
import io
import os
from pathlib import Path

import pytest

from tools import cases_import, project_inventory

VALUE = "S3cretPass99"  # invented
SEEN = f'password = "{VALUE}"'  # what a reader of the file sees
ENTITY = SEEN.replace('"', "&quot;")
ENTITIES = ("&quot;", "&apos;", "&#34;", "&#39;", "&#034;", "&#039;", "&#x22;", "&#x27;", "&#X22;", "&#X27;")  # &#x27; is how html.escape writes '
ESCAPED = SEEN.replace('"', '\\"')
BS = chr(92)  # a backslash by its code: no editor turns the escape after it into the character
BY_CODE = {code: SEEN.replace('"', BS + code) for code in ("u0022", "u0027", "x22")}  # a quote written by its number in a JSON or YAML string


def _cases_csv(column: str, said: str = SEEN) -> bytes:
    header = ["Name", "Objective", "Labels", "Test Script (Step-by-Step) - Step", "Test Script (Step-by-Step) - Expected Result"]
    row = {"Name": "Вход", "Test Script (Step-by-Step) - Step": "Открыть форму", "Test Script (Step-by-Step) - Expected Result": "Форма открыта", column: said}
    stream = io.StringIO(newline="")
    csv.writer(stream).writerows([header, [row.get(name, "") for name in header]])
    return stream.getvalue().encode("utf-8")


FILES = {
    "csv": ("docs/req.csv", _cases_csv("Objective")),
    "json": ("docs/req.json", ('{"note": "Войти с %s"}' % ESCAPED).encode("utf-8")),
    "yaml": ("docs/req.yaml", ('note: "Войти с %s"\n' % ESCAPED).encode("utf-8")),
    **{f"xml {entity}": ("docs/req.xml", f"<note>{SEEN.replace(chr(34), entity)}</note>\n".encode("utf-8")) for entity in ENTITIES},
    **{f"json {code}": ("docs/req.json", ('{"note": "Войти с %s"}' % BY_CODE[code]).encode("utf-8")) for code in ("u0022", "u0027")},
    **{f"yaml {code}": ("docs/req.yaml", ('note: "Войти с %s"\n' % BY_CODE[code]).encode("utf-8")) for code in ("u0022", "x22")},
    "yaml doubled": ("docs/req.yaml", ("note: 'Войти с %s'\n" % SEEN.replace('"', "''")).encode("utf-8")),  # ' inside a string in '
    **{f"xml {name}": ("docs/req.xml", f"<note>{SEEN.replace(chr(34), entity)}</note>\n".encode("utf-8"))  # capitals, and no «;» at the end
       for name, entity in (("capitals", "&QUOT;"), ("name bare", "&quot"), ("number bare", "&#34"), ("hex bare", "&#x27"))},
    **{f"{suffix} {opening}{closing}": (f"docs/req.{suffix}", f"Войти с password = {opening}{VALUE}{closing}".encode("utf-8"))
       for suffix, opening, closing in (("md", "«", "»"), ("md", "“", "”"), ("txt", "„", "“"))},
    "md": ("docs/req.md", f"Войти с {ENTITY}\n".encode("utf-8")),
    "html": ("docs/req.html", f"<p>{ENTITY}</p>\n".encode("utf-8")),
}


@pytest.mark.parametrize("kind", list(FILES))
def test_a_quoted_password_hidden_by_the_format_leaves_the_file_out(tmp_path: Path, kind: str) -> None:
    rel, data = FILES[kind]
    assert project_inventory._secret_rule(tmp_path / rel, data, rel) == ("token-assignment-v1", "token-signature")


# a key in quotes the format hides, and the forms of a document the signature of tokens does not read: one row per form
KEYED = f'{{"password": "{VALUE}"}}'
DOCUMENTS = {
    "json key": ("docs/a.json", ('{"example": "{~"password~": ~"%s~"}"}' % VALUE).replace("~", BS)),
    "json api_key": ("docs/a.json", ('{"example": "{~"api_key~": ~"%s~"}"}' % VALUE).replace("~", BS)),
    "md key": ("docs/a.md", KEYED.replace("password", "token").replace('"', "&quot;")),
    "html key": ("docs/a.html", "<p>%s</p>" % KEYED.replace('"', "&quot;")),
    "csv key": ("docs/a.csv", 'name,note\nвход,"%s"\n' % KEYED.replace('"', '""')),
    "special characters": ("docs/a.md", 'password = "P@ssw0rd!2024"'),
    "special characters in single quotes": ("docs/a.txt", "secret: 'P@ssw0rd!2024'"),
    "special characters in guillemets": ("docs/a.md", "password = «P@ssw0rd!2024»"),
    "russian key": ("docs/a.md", "пароль: S3cretPass99"),
    "russian key in capitals, quoted": ("docs/a.md", 'Пароль = "S3cret!Pass"'),
    "pwd": ("docs/a.md", "pwd=S3cretPass99"),
}
NO_SECRETS = {
    "placeholder in angles": 'password = "<your-password>"',
    "placeholder of a variable": 'token: "${ACCESS_TOKEN}"',
    "placeholder of the russian key": "пароль: <ваш-пароль>",
    "variable of pwd": 'pwd = "${DATABASE_PWD}"',
    "a placeholder between dollars": 'token="$next-version$"',  # gson/pom.xml
    "a word of the text": "пароль: обязательное поле",
    "a short value": 'password = "Ab1!x"',  # the residual risk of the note
    "an example of a requirement beside guillemets": '«Вход»: {"password": "jakejake"}',  # a key in the plain quotes of a document
}


@pytest.mark.parametrize("form", list(DOCUMENTS))
def test_a_password_written_in_a_document_leaves_it_out(tmp_path: Path, form: str) -> None:
    rel, text = DOCUMENTS[form]
    assert project_inventory._secret_rule(tmp_path / rel, text.encode("utf-8"), rel) == ("token-assignment-v1", "token-signature")


@pytest.mark.parametrize("form", list(NO_SECRETS))
def test_a_document_that_only_speaks_of_a_password_stays(tmp_path: Path, form: str) -> None:
    assert project_inventory._secret_rule(tmp_path / "docs/a.md", NO_SECRETS[form].encode("utf-8"), "docs/a.md") is None


def test_a_quoted_line_is_judged_as_the_inventory_judges_its_document(tmp_path: Path) -> None:
    assert project_inventory.quoted_line_rule(".json", KEYED) == "token-assignment-v1"
    assert project_inventory.quoted_line_rule(".md", KEYED) is None  # a key in the plain quotes of a document: the example of a requirement
    assert project_inventory._secret_rule(tmp_path / "docs/a.md", KEYED.encode("utf-8"), "docs/a.md") is None


@pytest.mark.parametrize("column", ["Name", "Objective", "Labels"])
def test_a_quoted_password_in_a_text_column_of_cases_is_refused_by_row_and_column(tmp_path: Path, column: str) -> None:
    data = _cases_csv(column)
    with pytest.raises(cases_import.CasesImportError) as refused:
        cases_import.refuse_secrets(tmp_path, "cases.csv", data, cases_import.read_cases(data))
    said = str(refused.value)
    assert refused.value.code == "IMPORT_CSV_SECRET" and f"строка 2, колонка {column}:" in said and VALUE not in said, said


# what the narrow signature of tokens lets through in a cell outside the script: the text of the cell, the value it holds
CELLS = {
    "special characters": ('password = "P@ssw0rd!2024"', "P@ssw0rd!2024"),
    "no quotes": ("password: P@ssw0rd!2024", "P@ssw0rd!2024"),
    "curly quotes": ("password = “P@ssw0rd!2024”", "P@ssw0rd!2024"),
    "guillemets": ("password = «P@ssw0rd!2024»", "P@ssw0rd!2024"),
    "russian key": ("пароль: S3cretPass99", "S3cretPass99"),
    "pwd": ("pwd=S3cretPass99", "S3cretPass99"),
    "short": ("password: Ab1!x", "Ab1!x"),
    "quoted russian word": ("password = «Тайна»", "Тайна"),
    "russian letters and digits": ("password: Тайна77", "Тайна77"),
    "russian letters and a sign": ("password: Тайна!Дом", "Тайна!Дом"),
}


@pytest.mark.parametrize("form", list(CELLS))
def test_a_password_in_the_objective_of_cases_is_refused(tmp_path: Path, form: str) -> None:
    text, value = CELLS[form]
    data = _cases_csv("Objective", text)
    with pytest.raises(cases_import.CasesImportError) as refused:
        cases_import.refuse_secrets(tmp_path, "cases.csv", data, cases_import.read_cases(data))
    said = str(refused.value)
    assert "строка 2, колонка Objective: похоже на пароль" in said and value not in said, said


def test_a_title_that_speaks_of_a_password_holds_no_secret(tmp_path: Path) -> None:
    data = _cases_csv("Name", "Вход без password: отказ")
    cases_import.refuse_secrets(tmp_path, "cases.csv", data, cases_import.read_cases(data))


@pytest.mark.parametrize("own", ["labels", "custom_fields"])  # no CSV of today names a custom field so: its columns are six fixed names
def test_a_custom_field_named_like_another_column_hides_no_cell(own: str) -> None:
    managed, mine = (SEEN, "обычный") if own == "labels" else ("обычный", SEEN)
    case = {"row": 2, "key": "", "title": "Вход", "objective": "", "preconditions": "", "steps": [],
            "management": {"labels": [managed], "custom_fields": {own: mine}}}
    assert cases_import.secret_cell([case], "token-assignment-v1") == f"строка 2, колонка {'Labels' if own == 'labels' else own}"


def test_the_second_pass_leaves_out_no_document_of_the_package(monkeypatch: pytest.MonkeyPatch) -> None:
    documents = []
    for folder, below, names in os.walk(Path(__file__).resolve().parents[1]):
        below[:] = [name for name in below if not name.startswith(".") and name not in {"live", "__pycache__"}]
        documents += [Path(folder) / name for name in names if Path(name).suffix.casefold() in {".csv", ".json", ".yaml", ".yml", ".xml", ".html", ".htm", ".md", ".txt"}]
    shown = [path for path in documents if project_inventory.token_signature_rule(project_inventory.shown_quotes(path.suffix, path.read_bytes()))]
    monkeypatch.setattr(project_inventory, "shown_quotes", lambda *_args: b"")  # the rules without the second pass
    assert [path.name for path in shown if project_inventory._secret_rule(path, path.read_bytes()) is None] == []
