"""С19: the table of acceptance (``tools/automation_acceptance.py``) read as a whole — every row has its fixer and, when it is not at ``submit``, its reason; every code of the files that refuse an answer
has a row; every check that stands at ``submit`` has a witness: an answer that the table refuses there for the reason of the row."""
from __future__ import annotations

import ast
import copy
import hashlib
import re
from pathlib import Path
from typing import Callable

import pytest

from tests.helpers import prepare_stage, submit_stage
from tests.helpers_mode_b import INDEPENDENT, add_second_file, autotest_run, automation, boundary_of, review, shared_autotest_run
from tests.helpers_short import generated, shaped_document
from tools import automation_acceptance as table
from tools import execution_gate

TOOLS = Path(__file__).resolve().parents[1] / "tools"
FILES = ("automation_validation", "run_tests", "generated_delta", "exec_commands", "exec_runner", "automation_acceptance")  # the table too: a code only it makes is a literal of it
FAMILIES = re.compile(r"^(AUTOMATION_|AUTOTEST_REVIEW_|RUNNER_|MATERIALIZATION_|INGEST_)[A-Z0-9_]+$")
GENERATOR, REVIEWER = "tc-to-autotest:r1", "autotest-reviewer:r1"
EARLY = (table.M1, table.M2)
SHARED = {"MATERIALIZATION_CONFLICT": ("paths", "components"), "RUNNER_REQUEST": ("command", "run_state")}  # one code of ``materialize``, more than one check: the row of the answer says which (its path and its fix)


def _early(row: table.Row) -> bool:
    return any(moment in EARLY for moment in row.at)


def test_every_row_has_a_fixer_a_name_once_and_codes_of_its_own() -> None:
    names = [row.name for row in table.TABLE]
    assert len(names) == len(set(names)) and all(row.fixer in table.FIXERS and row.codes for row in table.TABLE)
    codes = [code for row in table.TABLE for code in row.codes if code not in SHARED]
    assert len(codes) == len(set(codes)), sorted({code for code in codes if codes.count(code) > 1})
    assert {code: tuple(row.name for row in table.TABLE if code in row.codes) for code in SHARED} == SHARED


def test_a_row_that_is_not_at_submit_names_why_and_a_row_at_submit_is_run_by_the_table() -> None:
    for row in table.TABLE:
        assert (row.late in table.LATE) is (not _early(row)), f"row {row.name}: «late» is a reason of a row that is not at submit, and only of it (one of {table.LATE})"
        assert (row.run is not None or row.via is not None) is _early(row) and not (row.run and row.via), f"row {row.name}: a check at submit is run by the table or says by ``via`` which function of the core does it; a check at materialize or ingest only is its owner's own function"


def test_every_moment_the_table_names_has_a_row_and_the_moments_with_a_builder_are_the_ones_of_submit() -> None:
    assert {moment for row in table.TABLE for moment in row.at} == set(table.MOMENTS)
    assert {moment for moment, build in table.MOMENTS.items() if build is not None} == set(EARLY)


def test_nothing_that_is_judged_in_the_answer_stands_at_ingest_alone() -> None:
    for row in table.TABLE:
        assert table.M4 not in row.at or row.fixer != "model" or table.M3 in row.at, f"row {row.name}: a check of the answer of the generator that is at ingest is at materialize too"


def _literals() -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for name in FILES:
        for node in ast.walk(ast.parse((TOOLS / f"{name}.py").read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and FAMILIES.match(node.value):
                found.setdefault(node.value, set()).add(f"tools/{name}.py")
    return found


def test_every_code_of_the_files_that_refuse_an_answer_has_a_row_or_is_the_mechanics_of_a_step() -> None:
    known = {code for row in table.TABLE for code in row.codes} | set(table.MECHANICS)
    lost = {code: sorted(files) for code, files in _literals().items() if code not in known}
    assert not lost, (f"a code without a row: {lost}. Add each to ``codes`` of the row of the check that refuses it (a new check: a new row of TABLE in tools/automation_acceptance.py, "
                      "with its moments, its fixer and a witness in tests/test_acceptance_table.py), or to MECHANICS when the code is a digest, the revision or an outcome of the flow")


def test_a_code_the_table_names_is_still_in_the_files() -> None:
    gone = sorted({code for row in table.TABLE for code in row.codes} - set(_literals()))
    assert not gone, f"a code of a row that no file has any more: {gone} — take it out of ``codes``"


# --- a witness for each check at submit ---------------------------------------------------------------------------------------

def _generated(tmp_path: Path) -> tuple[dict, dict]:
    run = shared_autotest_run(tmp_path)
    return run, automation(run["document"], effective_bundle_receipt_digest=run["bundle"])


def _content(artifact: dict, text: str) -> None:
    file = artifact["artifacts"]["generated_files"][0]
    file.update(content=text, content_digest="sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest())


def _relations(tmp_path: Path, _patch: pytest.MonkeyPatch) -> tuple[str, dict, dict]:
    run, artifact = _generated(tmp_path)
    artifact["artifacts"]["implementation_relations"][0]["case_id"] = "TC-unknown"
    return table.M1, run, artifact


def _token(tmp_path: Path, _patch: pytest.MonkeyPatch) -> tuple[str, dict, dict]:
    run, artifact = _generated(tmp_path)
    _content(artifact, artifact["artifacts"]["generated_files"][0]["content"] + "# <метка прогона>\n")
    return table.M1, run, artifact


def _runner(tmp_path: Path, _patch: pytest.MonkeyPatch) -> tuple[str, dict, dict]:
    run, artifact = _generated(tmp_path)
    _content(artifact, "def helper():\n    assert True\n\n\ndef test_other():\n    assert True\n")
    artifact["artifacts"]["generated_symbols"][0]["locator"] = {"kind": "python_module_function", "function_name": "helper"}
    return table.M1, run, artifact


def _command(tmp_path: Path, patch: pytest.MonkeyPatch) -> tuple[str, dict, dict]:
    from tools import exec_commands

    run, artifact = _generated(tmp_path)
    _content(artifact, artifact["artifacts"]["generated_files"][0]["content"] + "\n\ndef test_extra():\n    assert True\n")  # a test no relation names: the file cannot be listed by itself
    patch.setattr(exec_commands, "_LINE_LIMIT", 10)
    return table.M1, run, artifact


def _paths(tmp_path: Path, _patch: pytest.MonkeyPatch) -> tuple[str, dict, dict]:
    run, artifact = _generated(tmp_path)
    artifact["artifacts"]["generated_files"][0]["path"] = "other/test_products.py"
    return table.M1, run, artifact


def _components(tmp_path: Path, _patch: pytest.MonkeyPatch) -> tuple[str, dict, dict]:
    run, artifact = _generated(tmp_path)
    add_second_file(artifact)
    artifact["artifacts"]["generated_files"][1]["path"] = "tests/test_products.py/test_second.py"
    return table.M1, run, artifact


def _blocked(tmp_path: Path, patch: pytest.MonkeyPatch) -> tuple[str, dict, dict]:
    document = shaped_document({"blocked": [1]}, {"steps": [1]})  # a blocker at one case, a step to automate at the other
    patch.setattr("tests.helpers_canon.automated_document", lambda: copy.deepcopy(document))
    run = autotest_run(tmp_path)  # not the shared one: the document is its own
    answer = generated(run["document"], bundle=run["bundle"])
    answer["artifacts"].update(automation_status="BLOCKED", generated_files=[], generated_symbols=[], diagnostics=[{"path": "/artifacts", "code": "AUTOMATION_BLOCKED", "message": "Шаг заблокирован."}])
    return table.M1, run, answer


def _review_lists(tmp_path: Path, _patch: pytest.MonkeyPatch) -> tuple[str, dict, dict]:
    run, artifact = _generated(tmp_path)
    assert prepare_stage(run["root"], GENERATOR, "--model-id", "model-automation")[0] == 0 and submit_stage(run["root"], GENERATOR, artifact)[0] == 0
    assert prepare_stage(run["root"], REVIEWER, *INDEPENDENT)[0] == 0
    record = boundary_of(run)
    answer = review(run["document"], artifact, record, "ПРИНЯТО", session_id=record["reviewer_session_id"])
    answer["artifacts"]["autotest_review"]["reviewed_symbol_pairs"] = []
    return table.M2, run, answer


WITNESS: dict[str, Callable[[Path, pytest.MonkeyPatch], tuple[str, dict, dict]]] = {
    "relations": _relations, "token": _token, "runner": _runner, "command": _command, "blocked": _blocked, "paths": _paths, "components": _components, "review_lists": _review_lists}


def test_every_check_at_submit_has_a_witness() -> None:
    assert sorted(row.name for row in table.TABLE if row.run is not None) == sorted(WITNESS), "a row at submit without a witness (or a witness of no row): WITNESS of tests/test_acceptance_table.py"


@pytest.mark.parametrize("name", sorted(WITNESS))
def test_the_witness_of_a_row_is_refused_at_submit_by_a_code_of_that_row(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    moment, run, answer = WITNESS[name](tmp_path, monkeypatch)
    row = next(row for row in table.TABLE if row.name == name)
    got = {item["code"] for item in execution_gate.acceptance_rows(moment, run["root"], GENERATOR if moment == table.M1 else REVIEWER, answer)}
    assert got and got <= set(row.codes), (name, got)


# --- Java first: the language of the runner row is the one of the adapter the baseline froze --------------------------------------------

JAVA_ADAPTERS = ("MAVEN", "SYSTEM_MAVEN", "GRADLE")


@pytest.mark.parametrize(("adapter", "language"), [(name, "java") for name in JAVA_ADAPTERS] + [("PYTEST", "python")])
def test_the_runner_row_takes_its_language_from_the_adapter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, adapter: str, language: str) -> None:
    from tools import execution_adapters, run_journal

    run = shared_autotest_run(tmp_path)
    monkeypatch.setattr(run_journal, "frozen_baseline", lambda *args, **kwargs: {"adapter_id": getattr(execution_adapters, adapter)})
    assert table._generator(run["root"], GENERATOR, {})["language"] == language


@pytest.mark.parametrize("adapter", JAVA_ADAPTERS)
def test_a_java_method_that_is_no_test_is_refused_by_the_runner_row_on_each_java_adapter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, adapter: str) -> None:
    from tests.helpers_canon import automated_document
    from tests.test_runner_test_pairs import _java, _method
    from tools import execution_adapters, run_journal

    run = shared_autotest_run(tmp_path)
    monkeypatch.setattr(run_journal, "frozen_baseline", lambda *args, **kwargs: {"adapter_id": getattr(execution_adapters, adapter)})
    context = table._generator(run["root"], GENERATOR, {})
    document, artifact = automated_document(), automation(automated_document())
    java = _java("  @Test void t() { count(); }\n  private static int count() { return 1; }")
    artifact["artifacts"]["generated_files"][0].update(path="src/test/java/sample/ProductsTest.java", language="java", framework="junit5", content=java,
                                                      content_digest="sha256:" + hashlib.sha256(java.encode()).hexdigest())
    artifact["artifacts"]["generated_symbols"] = [{"file_id": "FILE-products", "symbol_id": "SYMBOL-products", "locator": _method("count")}]
    assert [row["code"] for row in table._runner({**context, "project": tmp_path, "attempt": {"module": "."}, "document": document, "value": artifact})] == ["RUNNER_NOT_A_TEST"]


def test_a_check_at_submit_that_the_core_does_is_named_by_a_function_that_is_there() -> None:
    import importlib

    for row in (row for row in table.TABLE if row.via):
        module, _, name = row.via.rpartition(".")
        assert hasattr(importlib.import_module(module), name), f"row {row.name}: {row.via} is not there"


# --- the rows of a new answer -----------------------------------------------------------------------------------------------------

FRESH = ("blocked", "components")  # the checks that are new in this version judge a new answer only: a record made by an older version stays as it was taken


def test_the_checks_of_a_new_answer_are_the_two_that_are_new() -> None:
    assert tuple(row.name for row in table.TABLE if row.fresh) == FRESH


@pytest.mark.parametrize("name", FRESH)
def test_a_row_of_a_new_answer_does_not_judge_a_recorded_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    moment, run, answer = WITNESS[name](tmp_path, monkeypatch)
    judged = [item["code"] for item in execution_gate.acceptance_rows(moment, run["root"], GENERATOR, answer)]
    recorded = [item["code"] for item in execution_gate.acceptance_rows(moment, run["root"], GENERATOR, answer, fresh=False)]
    assert judged == list(next(row for row in table.TABLE if row.name == name).codes) and recorded == []


@pytest.mark.parametrize(("paths", "pairs"), [
    (["tests/a.py", "tests/a.py/b.py"], [(0, 1)]), (["tests/a.py/b.py", "tests/a.py"], [(1, 0)]), (["tests/A.py", "tests/a.py/b.py"], [(0, 1)]),
    (["tests/a.py", "tests/A.py"], []), (["tests/a.py", "tests/b.py", "tests/b/c.py"], []), (["tests/x", "tests/x/y", "tests/x/y/z.py"], [(0, 1), (0, 2), (1, 2)])],
    ids=["file-first", "folder-first", "case-of-folder", "the-same-path-is-its-own-refusal", "a-name-that-only-begins-alike", "a-chain"])
def test_the_pairs_of_paths_where_a_file_stands_in_the_place_of_a_folder(paths: list[str], pairs: list[tuple[int, int]]) -> None:
    assert execution_gate.load_mode_b("generated_delta").component_collisions(paths) == pairs


def test_the_checks_that_do_not_need_each_other_are_not_chained() -> None:
    assert {row.name: row.needs for row in table.TABLE if row.needs} == {"runner": "relations", "command": "runner"}  # a path, a token, a status, a pair of paths: each seen beside the rest
