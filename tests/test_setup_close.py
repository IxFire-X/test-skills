"""fx15: a run whose setup failed closes.  One principle: every record the code writes passes its own schema, and a schema error is named as one."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tests.helpers_mode_b import THREE_FUNCTIONS, fail_execution
from tools.finalize_attempt import FinalizationError, decide_dispositions
from tools.pilot_state import closure_cache
from tools.run_report import build_report, render_markdown

SCHEMAS = Path(__file__).resolve().parent.parent / "schemas"
SETUP_FAILURE = "SetupFailed: SETUP-batch-a-001-01 POST /products answered 500"


def _ref_pattern(name: str) -> re.Pattern[str]:
    found: list[str] = []

    def walk(node: object) -> None:
        if isinstance(node, dict):
            found.extend(value for key, value in node.items() if key == "pattern" and isinstance(value, str) and value.startswith("^(FAIL|"))
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(json.loads((SCHEMAS / name).read_text(encoding="utf-8")))
    assert len(found) == 1
    return re.compile(found[0])


@pytest.mark.parametrize("name", ["disposition-receipt.schema.json", "pre-finalization-trace.schema.json"])
def test_the_schema_takes_the_ref_of_a_setup_and_no_wider_form(name: str) -> None:
    pattern = _ref_pattern(name)
    assert all(pattern.fullmatch(ref) for ref in ("FAIL", "ASSERT-a.b:1", "SETUP-batch-a-001-01", "SETUP-a.b:c_1"))
    assert not any(pattern.fullmatch(ref) for ref in ("SETUP-", "SETUP", "SETUP-a b", "XSETUP-a", "setup-a", "SETUP-a\n", "SETUPS-a-1"))


def _engine_takes(name: str, ref: str) -> bool:
    """The verdict of the engine of the schemas (not Python re) on the ref in the pattern of the schema."""
    from tools.schema_engine import Draft202012Validator

    pattern = _ref_pattern(name).pattern
    return not list(Draft202012Validator({"type": "string", "pattern": pattern}).iter_errors(ref))


@pytest.mark.parametrize("name", ["disposition-receipt.schema.json", "pre-finalization-trace.schema.json"])
@pytest.mark.parametrize("ref", ["SETUP-a/b", "SETUP-ä", "SETUP-", "SETUP-a:", "SETUP-:", "SETUP-a.", "ASSERT-1:", "ASSERT-", "SETUP-a-"])
def test_the_engine_of_the_schemas_refuses_a_ref_that_is_not_a_form_of_the_code(name: str, ref: str) -> None:
    assert not _engine_takes(name, ref)


@pytest.mark.parametrize("name", ["disposition-receipt.schema.json", "pre-finalization-trace.schema.json"])
def test_the_engine_of_the_schemas_takes_the_refs_of_the_code(name: str) -> None:
    assert all(_engine_takes(name, ref) for ref in ("FAIL", "SETUP-batch-a-001-01", "SETUP-a.b:c_1", "ASSERT-B1-1-1", "ASSERT-a_"))


@pytest.mark.parametrize("name", ["disposition-receipt.schema.json", "pre-finalization-trace.schema.json"])
def test_the_ref_of_the_schema_is_the_form_of_the_code(name: str) -> None:
    from tools.quarantine import _ASSERT_REF, SETUP_REF

    def form(compiled: re.Pattern[str]) -> str:
        return compiled.pattern.removeprefix("\\b")  # the schema pattern is anchored: no boundary

    assert _ref_pattern(name).pattern == f"^(FAIL|{form(_ASSERT_REF)}|{form(SETUP_REF)})$"


@pytest.mark.parametrize("text", ["SetupFailed: SETUP-batch-a-001-01: POST /products answered 500", "SetupFailed: SETUP-batch-a-001-01. POST /products answered 500"])
def test_a_punctuation_after_the_id_is_not_a_part_of_the_ref(text: str) -> None:
    from tools.quarantine import failure_note

    assert failure_note(text)[0] == "SETUP-batch-a-001-01"
    assert failure_note("ASSERT-B1-1-1: expected: 201 but was: 403") == ("ASSERT-B1-1-1", "expected: 201 but was: 403")
    assert failure_note("SetupFailed: SETUP-:")[0] == "FAIL"


def test_a_run_whose_setup_failed_with_a_colon_after_the_id_names_the_cause_of_the_setup(tmp_path: Path) -> None:
    from tests.test_setup_mode_b import setup_document
    from tools.quarantine import failure_groups, setup_lines

    run_root, attempt_id, delta = fail_execution(tmp_path, content=THREE_FUNCTIONS, message="SetupFailed: SETUP-batch-a-001-01: POST /products answered 500", kind="error")
    with closure_cache():
        decide_dispositions(tmp_path, delta, "FAIL", pre_trace_valid=True, run_root=run_root, attempt_id=attempt_id)
        report = build_report(tmp_path, run_root.name)[0]
    groups = failure_groups(report["quarantine"], setups=setup_lines(setup_document()))
    assert [row["ref"] for row in report["quarantine"]] == ["SETUP-batch-a-001-01"]
    assert [group["cause"].split(":")[0] for group in groups] == ["Подготовка не удалась"]


def test_a_run_whose_test_failed_in_the_setup_closes_and_the_report_names_the_setup(tmp_path: Path) -> None:
    run_root, attempt_id, delta = fail_execution(tmp_path, content=THREE_FUNCTIONS, message=SETUP_FAILURE, kind="error")
    with closure_cache():
        decide_dispositions(tmp_path, delta, "FAIL", pre_trace_valid=True, run_root=run_root, attempt_id=attempt_id)
        report = build_report(tmp_path, run_root.name)[0]
        text = render_markdown(report)
    assert [row["ref"] for row in report["quarantine"]] == ["SETUP-batch-a-001-01"]
    assert "(SETUP-batch-a-001-01, error)" in text

def test_a_run_whose_setup_failed_is_closed_whole_by_the_finalization(tmp_path: Path) -> None:
    from tools.finalize_attempt import finalize_durable_execution_attempt

    run_root, attempt_id, _delta = fail_execution(tmp_path, content=THREE_FUNCTIONS, message=SETUP_FAILURE, kind="error")
    closed = finalize_durable_execution_attempt(run_root, attempt_id)
    assert closed["result"]["verification"] == "FAIL"
    assert [row["ref"] for row in build_report(tmp_path, run_root.name)[0]["quarantine"]] == ["SETUP-batch-a-001-01"]


def test_a_record_that_breaks_its_schema_is_not_called_an_uncertain_publication(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import tools.quarantine as quarantine

    monkeypatch.setattr(quarantine, "failure_note", lambda _message: ("NOT A REF", "boom"))
    run_root, attempt_id, delta = fail_execution(tmp_path, content=THREE_FUNCTIONS, message="boom")
    with pytest.raises(FinalizationError) as error:
        decide_dispositions(tmp_path, delta, "FAIL", pre_trace_valid=True, run_root=run_root, attempt_id=attempt_id)
    assert "uncertain" not in str(error.value) and "schema" in str(error.value)


def test_the_mark_in_the_test_file_keeps_the_ref_of_the_setup() -> None:
    from tools.quarantine import failure_note, quarantine

    ref, message = failure_note(SETUP_FAILURE)
    source = "def test_a():\n    assert True\n"
    marked = quarantine("tests/test_x.py", source, [({"kind": "python_module_function", "function_name": "test_a"}, ref, message)])
    assert f"  # test-skills finding: {message}" in marked and ref == "SETUP-batch-a-001-01" and marked.count(ref) == 1  # the words hold the ref: said once
