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
    assert V.encode() not in data and rows[0][-1] == HIDDEN and rows[1][-1] == TEMPLATE_ROW[-1]  # the value of the column is still its own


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
    ("src/A.kt", f'val password: kotlin.String = "{S}"'),  # a type with the name of its package
    ("src/A.kt", f'val password: String = "{S[:8]}"'),  # eight signs: the shortest
])
def test_a_declaration_with_a_type_and_a_literal_leaves_the_file_out(rel: str, line: str) -> None:
    assert _rule(rel, f"class A {{\n  {line}\n}}\n") == "token-assignment-v1"


@pytest.mark.parametrize("line", [
    "fun login(user: String, password: String) {",  # a parameter with no value
    "val password: String = read()",  # a value of a call
    'val password: String = env("DB_PASSWORD")',
    f'val password: String = "{S[:4]}"',  # shorter than eight signs
    f'val password: String = "{S[:7]}"',  # seven
    f'if (password == "{S}") {{',
    f'if password != "{S}" {{',
    'val message: String = "password: String = expected"',  # a text that speaks of a declaration
    'throw IllegalStateException("password: String required")',
    f'<Link to="/recover-password" className="{S}">',  # a quote after the key, then a word and «=»: an attribute, no type
    f"""(b'<property name="password" value="{S}"/>', False)""",
    f'val tokenType: String = "{S}"',  # the key is the end of the name, not its beginning
    f'if not password:\n    error = "{S}"',  # the type stands on the line of the key
    f'x = {{password: flag == "{S}"}}',  # a comparison, no declaration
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


# ---- a Key or a link of a tracker the generator made up: the answer may name none the CSV does not hold ----

PLAIN = {
    "key": {"external_keys": {"zephyr_scale": "PC-T7"}},
    "issue": {"external_links": {"issues": ["ABC-1"], "pages": []}},
    "page": {"external_links": {"issues": [], "pages": ["P-1"]}},
}


def _batch(patch: dict | None) -> tuple[dict, dict, dict, dict]:
    from tests.helpers_canon import batch_fragment, batch_header, batch_plan, context_receipt, refresh_digest

    context = context_receipt()
    header = batch_header()
    plan = batch_plan(header, context)
    fragment = batch_fragment(plan, context, 0)
    fragment["test_cases"][0]["management"].update(patch or {})
    refresh_digest(fragment)
    return fragment, plan, header, context


@pytest.mark.parametrize("name", PLAIN)
def test_a_key_or_a_link_of_a_tracker_in_the_first_answer_of_a_run_without_cases_is_refused(name: str) -> None:
    from tools.batch_assembly import BatchAssemblyError, validate_fragment

    with pytest.raises(BatchAssemblyError) as refused:
        validate_fragment(*_batch(PLAIN[name]))
    row = refused.value.diagnostics[0]
    assert refused.value.code == "BATCH_SEMANTIC_CONFLICT" and row["path"] == "/test_cases/0/management" and "оставь" in row["fix"], row


def test_a_case_with_no_key_and_no_link_passes_in_a_run_without_cases() -> None:
    from tools.batch_assembly import validate_fragment

    validate_fragment(*_batch(None))


def test_the_assembly_of_a_candidate_keeps_the_key_of_an_imported_case() -> None:
    """The assembly checks each accepted fragment again with no CSV at hand: the Key of a case of the human stands there, the answer was judged when it was given."""
    from tests.helpers_canon import batch_fragment, batch_header, batch_plan, context_receipt, refresh_digest
    from tools.batch_assembly import assemble_candidate

    context = context_receipt()
    header = batch_header()
    plan = batch_plan(header, context)
    fragments = [batch_fragment(plan, context, 0), batch_fragment(plan, context, 1)]
    fragments[0]["test_cases"][0]["management"].update(PLAIN["key"])
    refresh_digest(fragments[0])
    document, _receipt = assemble_candidate(header, plan, fragments)
    assert document["test_cases"][0]["management"]["external_keys"] == {"zephyr_scale": "PC-T7"}


def _rework_of(candidate_patch: dict | None, answer_patch: dict) -> dict:
    import copy

    from tests.helpers_canon import batch_fragment, batch_header, batch_plan, context_receipt
    from tools.batch_assembly import assemble_candidate
    from tools.revision_selection import check_rework

    context = context_receipt()
    header = batch_header()
    plan = batch_plan(header, context)
    document, _receipt = assemble_candidate(header, plan, [batch_fragment(plan, context, 0), batch_fragment(plan, context, 1)])
    document["test_cases"][1]["management"].update(candidate_patch or {})
    case_id = document["test_cases"][1]["case_id"]
    effective = {**document, "test_cases": [case for case in document["test_cases"] if case["case_id"] != case_id], "revision": 1}
    case = copy.deepcopy(document["test_cases"][1])
    case["management"].update(answer_patch)
    answer = {"schema_version": "1.0.0", "status": "COMPLETE", "batch_id": "rework-1", "test_cases": [case]}
    return check_rework(document, {"effective": effective, "rejected": [case_id]}, answer)


@pytest.mark.parametrize("name", PLAIN)
def test_a_key_or_a_link_the_rework_adds_to_a_case_is_refused(name: str) -> None:
    from tools.revision_selection import SelectionError

    with pytest.raises(SelectionError) as refused:
        _rework_of(None, PLAIN[name])
    assert refused.value.diagnostics[0]["code"] == "REWORK_CASE_IDENTITY"


def test_the_rework_keeps_the_key_of_a_case_as_the_reviewer_saw_it() -> None:
    assert _rework_of(PLAIN["key"], PLAIN["key"])["revision"] == 2


def test_a_new_case_of_a_cases_run_with_a_link_of_a_tracker_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_cases_import_docs import _changed, _fragment
    from tests.test_cases_import_new import NEW, _submit
    from tests.helpers_run import shared_docs_to_plan

    def link(value: dict) -> None:
        value["test_cases"][NEW]["management"]["external_links"] = {"issues": ["ABC-1"], "pages": []}

    run = shared_docs_to_plan(tmp_path, monkeypatch)
    code, refused = _submit(run, _changed(_fragment(run), link))
    assert code == 2 and refused["code"] == "IMPORT_HUMAN_FIELD_CHANGED" and f"/test_cases/{NEW}/management" in refused["message"], refused


def test_a_rework_of_a_new_case_of_a_cases_run_may_not_name_a_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.test_cases_import_new import NEW, _rework

    code, refused = _rework(tmp_path, monkeypatch, capsys, NEW + 1, edit=lambda case: case["management"].update(external_keys={"zephyr_scale": "TC-99"}))
    assert code == 2 and refused["code"] == "REWORK_CASE_IDENTITY", refused


# ---- the delivery text: what the README says of the import, of what the package does not see and of the folder of a run (a promise of the README held by no test fell behind the code in 0.9.1) ----

def _readme() -> str:
    return " ".join((Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8").split())


def test_the_readme_names_the_profiles_v5_and_v6_for_the_import_of_cases() -> None:
    assert "или CSV Камертона профилей v5 и v6 (выгрузку профиля v4 пакет не принимает). CSV без единого кейса пакет не примет" in _readme()


def test_the_readme_lists_what_of_the_cases_the_package_does_not_check() -> None:
    flat = _readme()
    for words in ("- значение короче 6 знаков в колонке Key и токен в имени файла CSV или документа;",
                  "- секрет, который модель записала на месте номера кейса или требования: в сообщении пакета он останется как есть;",
                  "(«password: string», «password: required»)"):
        assert words in flat, words


def test_the_readme_says_what_the_folder_of_a_run_holds_whose_it_is_how_long_it_lives_and_what_goes_with_it() -> None:
    flat = _readme()
    assert "## Папка прогона" in flat and flat.index("## Пароли в документах и кейсах") < flat.index("## Папка прогона") < flat.index("## Ревью без отдельной сессии")
    for words in ("лежит в `.pilot-runs/<run_id>` внутри проекта: формулировки требований, ответы модели, кейсы и ревью (`published/`), отчёт и журнал прогона",
                  "Пароли, которые пакет умеет находить, туда не попадают; чего он не видит, перечислено в разделе «Пароли в документах и кейсах»",
                  "Папка ваша: она лежит на диске того, кто запускал прогон",
                  "В git она не попадёт, если дописать `.pilot-runs/` в `.gitignore` (HOW-TO-USE, раздел 2), — сам пакет этот файл не правит",
                  "Срока хранения нет: пакет папку не удаляет, удалите её сами, когда она больше не нужна",
                  "Вместе с ней пропадут кейсы, отчёт и журнал этого прогона, и следующий прогон не сможет перенести из неё готовые кейсы"):
        assert words in flat, words
