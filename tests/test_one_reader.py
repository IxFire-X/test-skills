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

    source = requirement_source({"provenance": ["cases/zephyr.csv:2"]}, _documents(tmp_path, monkeypatch), csv="cases/zephyr.csv")
    assert _cell(source) == CSV_LINE


def test_a_record_of_the_csv_is_still_quoted_from_its_cells_beside_a_line_mark(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.requirement_lines import requirement_source

    source = requirement_source({"provenance": ["cases/zephyr.csv:2", "cases/zephyr.csv#строка 2"]}, _documents(tmp_path, monkeypatch), csv="cases/zephyr.csv")
    assert source["record"] == 2 and source["missing"] is None and V not in source["text"]


# ---- the declaration with a type: one rule for the form «name — type — a value in quotes», not one for each language ----

S = "Abcdefgh1x"  # invented: eight signs and more


def _rule(rel: str, text: str) -> str | None:
    from tools.secret_rules import secret_rule

    found = secret_rule(Path(rel), text.encode("utf-8"), rel)
    return found and found[0]


def test_a_csv_document_of_the_docs_is_quoted_by_its_line_like_any_document() -> None:
    from tools.requirement_lines import requirement_source

    documents = {"docs/table.csv": "a;b\nFR-01. Phone has 10 digits;x\n".encode(), "cases/zephyr.csv": b"Name\nx\n"}
    source = requirement_source({"provenance": ["docs/table.csv:2"]}, documents, csv="cases/zephyr.csv")
    assert source["missing"] is None and source["lines"] == (2, 2) and "10 digits" in source["text"], source


def test_the_requirements_file_of_a_cases_run_names_its_csv_for_the_quoting(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tests import test_requirements_file as listed
    from tools import requirements_file

    seen, real = [], requirements_file.requirement_source
    monkeypatch.setattr(requirements_file, "requirement_source", lambda *args, **named: (seen.append(args[4] if len(args) > 4 else named.get("csv")), real(*args, **named))[1])
    listed.test_a_csv_row(tmp_path, monkeypatch, capsys)
    assert seen and set(seen) == {"cases/zephyr.csv"}


def test_the_role_of_the_generator_says_a_new_case_has_no_key_and_no_link() -> None:
    text = (Path(__file__).resolve().parents[1] / "skills" / "tc-generator" / "modes" / "import.md").read_text(encoding="utf-8")
    assert "write new cases of your own — empty Key and external_links, tracing only to `write`" in text


def test_the_wording_of_the_markup_is_checked_against_a_csv_document_of_the_docs() -> None:
    from tools.requirement_lines import requirement_source
    from tools.requirements_file import _as_recorded

    documents = {"docs/table.csv": "a;b\nFR-01. Phone has 40 digits;x\n".encode()}
    source = requirement_source({"provenance": ["docs/table.csv:2"]}, documents, csv="cases/zephyr.csv")
    assert source["text"] is not None and _as_recorded("FR-01. Phone has 40 digits", source, documents)
    assert not _as_recorded("FR-01. Phone has 30 digits", source, documents)  # the markup wrote another number: «Сверьте» names it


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
    'if not password: error = "Password is required"',  # a message on the line of the key: the value has blanks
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
            'Go `password := "…"`, `var password string = "…"`; значение — в кавычках (в Go, TypeScript и JavaScript — и в обратных), от 8 знаков.') in flat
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


def test_a_recorded_rework_answer_is_not_judged_by_the_rule_of_the_tracker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """A run begun on v0.9.2: the answer of the rework was recorded when no code looked at the Key; the new rule judges an answer when it is given, never again."""
    from tests.test_review_canaries import _ids
    from tests.test_rework_stage import STAGE, _prepared_rework, _reworked
    from tests.test_stage_steps import _call, _put
    from tools import orchestrate_test_case_revision as orchestrate

    run, root = _prepared_rework(tmp_path, monkeypatch, capsys)
    case = _ids(run)[0]
    monkeypatch.setattr(orchestrate, "check_rework_answer", lambda *_args: {})  # the check of the answer knew no Key then
    _put(root, STAGE, _reworked(run, management={**case["management"], **PLAIN["key"]}))
    assert _call(capsys, "submit", root, STAGE)[0] == 0
    kept = orchestrate.rework_round_data(root, run["attempt_id"])["r3"]["test_cases"]
    assert PLAIN["key"]["external_keys"] in [case["management"]["external_keys"] for case in kept]


def test_a_recorded_rework_answer_with_a_key_is_accepted_whole_by_the_second_round(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.test_review_canaries import _ids
    from tests.test_rework_review import REVIEW, _answer, _open
    from tests.test_rework_stage import STAGE, _prepared_rework, _reworked
    from tests.test_stage_steps import _call, _put
    from tools import orchestrate_test_case_revision as orchestrate

    run, root = _prepared_rework(tmp_path, monkeypatch, capsys)
    monkeypatch.setattr(orchestrate, "check_rework_answer", lambda *_args: {})  # the answer was recorded before the check knew a Key
    _put(root, STAGE, _reworked(run, management={**_ids(run)[0]["management"], **PLAIN["key"]}))
    assert _call(capsys, "submit", root, STAGE)[0] == 0
    assert _open(run, capsys)[0] == 0
    _put(root, REVIEW, _answer(run))
    code, out = _call(capsys, "submit", root, REVIEW)
    assert code == 0 and out["result"]["outcome"] == "ACCEPTED_WHOLE", out


@pytest.mark.parametrize("change", [lambda case: {"management": "нет"}, lambda case: {"management": {**case["management"], "external_keys": ["PC-T1"]}}],
                         ids=["management is a word", "keys are a list"])
def test_a_rework_with_a_field_of_the_wrong_type_is_refused_as_invalid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], change) -> None:
    from tests.test_review_canaries import _ids
    from tests.test_rework_stage import STAGE, _prepared_rework, _reworked
    from tests.test_stage_steps import _call, _events, _put

    run, root = _prepared_rework(tmp_path, monkeypatch, capsys)
    _put(root, STAGE, _reworked(run, **change(_ids(run)[0])))
    before = _events(root)
    refused, out = _call(capsys, "submit", root, STAGE)
    assert refused == 2 and out["code"] == "REWORK_INVALID" and _events(root) == before, out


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


def _run_with_issues(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    """A CSV whose first case has a task in the column Coverage (Issues)."""
    from tests import helpers_run

    lines = helpers_run.CSV.split("\r\n")
    lines[0] += ",Coverage (Issues)"
    lines[1] += ",ABC-1"
    lines[2] += ","
    lines[3] += ","
    monkeypatch.setattr(helpers_run, "CSV", "\r\n".join(lines))
    return helpers_run.docs_to_plan(tmp_path, monkeypatch)


def test_an_imported_case_passes_with_the_tasks_of_its_row(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_cases_import_docs import _fragment
    from tests.test_cases_import_new import _submit

    run = _run_with_issues(tmp_path, monkeypatch)
    code, answered = _submit(run, _fragment(run))
    assert code == 0, answered


def test_a_new_case_with_a_task_is_refused_with_a_phrase_that_says_what_to_do_with_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_cases_import_docs import _changed, _fragment
    from tests.test_cases_import_new import NEW, _submit

    def link(value: dict) -> None:
        value["test_cases"][NEW]["management"]["external_links"] = {"issues": ["ABC-1"], "pages": []}

    run = _run_with_issues(tmp_path, monkeypatch)
    code, refused = _submit(run, _changed(_fragment(run), link))
    row = refused["diagnostics"][0]
    assert code == 2 and refused["code"] == "IMPORT_HUMAN_FIELD_CHANGED" and f"/test_cases/{NEW}/management" in refused["message"], refused
    assert "оставь" in row["fix"] and "external_links" in row["fix"] and "байт в байт" not in refused["message"] + row["fix"], row


def test_a_rework_of_a_new_case_of_a_cases_run_may_not_name_a_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.test_cases_import_new import NEW, _rework

    code, refused = _rework(tmp_path, monkeypatch, capsys, NEW + 1, edit=lambda case: case["management"].update(external_keys={"zephyr_scale": "TC-99"}))
    assert code == 2 and refused["code"] == "REWORK_CASE_IDENTITY", refused


# ---- the delivery text: what the README says of the import, of what the package does not see and of the folder of a run (a promise of the README held by no test fell behind the code in 0.9.1) ----

def _readme() -> str:
    return " ".join((Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8").split())


def test_the_readme_names_the_profiles_v5_to_v7_for_the_import_of_cases() -> None:
    assert "или CSV Камертона профилей v5–v7 (выгрузку профиля v4 пакет не принимает). CSV без единого кейса пакет не примет" in _readme()


def test_the_readme_lists_what_of_the_cases_the_package_does_not_check() -> None:
    flat = _readme()
    assert "- объявление с составным типом, с необязательным полем (`password?: string`), а с типом или с `:=` — и со значением на следующей строке или в обратных кавычках с пробелом;" in flat
    for words in ("- значение короче 6 знаков в колонке Key и токен в имени файла CSV или документа;",
                  "- секрет, который модель записала на месте номера кейса или требования: в сообщении пакета он останется как есть;",
                  "(«password: string», «password: required»)"):
        assert words in flat, words


def test_the_readme_says_what_the_folder_of_a_run_holds_whose_it_is_how_long_it_lives_and_what_goes_with_it() -> None:
    flat = " ".join(_readme().split())
    assert "## Папка прогона" in flat and flat.index("## Пароли в документах и кейсах") < flat.index("## Папка прогона") < flat.index("## Ревью без отдельной сессии")
    for words in ("Формулировки требований, ответы модели, кейсы и ревью (`published/`), отчёт и журнал прогона лежат в `.pilot-runs/<run_id>` внутри проекта. "
                  "Вне этой папки Камертон пишет только настройку `.skillsrc` и автотесты — в папку тестов модуля; "
                  "ещё агент с вашего согласия вписывает ответы на вопросы паузы в ваш документ требований или в файл ответов рядом с ним. "
                  "Пароли из ваших файлов, которые пакет умеет находить, в папку прогона не попадают; чего он не видит, перечислено в разделе «Пароли в документах и кейсах»",
                  "Папка ваша: она лежит на диске того, кто запускал прогон",
                  "В git она не попадёт, если дописать `.pilot-runs/` в `.gitignore` (HOW-TO-USE, раздел 2), — сам пакет этот файл не правит",
                  "Срока хранения нет: пакет папку не удаляет, удалите её сами, когда она больше не нужна",
                  "Вместе с ней пропадут кейсы, отчёт и журнал этого прогона, и следующий прогон не сможет перенести из неё готовые кейсы"):
        assert words in flat, words


# ---- the view of the cases always: the role of the requirements never opens the CSV of the user ----

def _step_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], csv_text: str) -> tuple[Path, list[Path]]:
    from tests.helpers_project import csv_project
    from tests.helpers_run import csv_scan
    from tests.test_secret_replace_review import _prepare
    from tools.step_size import journal_files

    code, scan = csv_scan(csv_project(tmp_path, csv_text), monkeypatch, docs=["docs/req.md"])
    assert code == 0, scan
    project, root = tmp_path / "project", Path(scan["run_root"])
    assert _prepare(root, capsys)[0] == 0
    return root, journal_files(project, root.name, "context-marker:requirements", None)


def test_a_cases_view_is_written_when_nothing_is_hidden(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.helpers_project import csv_row
    from tools import cases_import

    root, files = _step_files(tmp_path, monkeypatch, capsys, csv_row(data="—"))
    view = cases_import.cases_view(root)
    assert view.is_file() and view in files and not any(path.suffix == ".csv" for path in files)


def test_a_value_of_a_column_the_package_does_not_read_is_not_in_the_view_of_the_cases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.helpers_project import HEADER, csv_row
    from tools import cases_import

    short = "Ab1!x7"  # invented: shorter than eight signs, so the file is taken, and in a column the reader takes no cell of
    text = HEADER + ",Test Script (Plain Text)\r\n" + csv_row(data="—").split("\r\n", 1)[1].rstrip("\r\n") + f",password={short}\r\n"
    root, files = _step_files(tmp_path, monkeypatch, capsys, text)
    view = cases_import.cases_view(root)
    assert view.is_file() and short.encode() not in view.read_bytes() and not any(path.suffix == ".csv" for path in files)
