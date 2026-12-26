"""Counter-examples of checks that no kept run had made fire and no test named (R&D note 34, § 6): the two checks of secrets and the
refusals of a changed or damaged run.  A test a check: something the check must refuse, and the refusal by its code."""
from __future__ import annotations

import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.helpers import prepare_stage
from tests.helpers_canon import automated_document, document_codes
from tests.helpers_mode_b import automation, has_receipt, prepared_project
from tests.helpers_project import CSV, csv_project
from tests.helpers_review import reviewer_protocol_inputs
from tests.helpers_run import csv_scan, self_review_run
from tests.helpers_short import shaped_document
from tests.p4_flow import flow_args
from tests.snapshots import tree
from tests.test_sections import _closed_run
from tools import exec_commands, execution_adapters, pilot_state, run_tests
from tools.assemble_sections import assemble
from tools.canonical_document import shown_setup_handles
from tools.orchestrate_test_case_revision import OrchestrationError
from tools.review_steps import orchestrate_revision
from tools.publish_test_case_bundle import publish_bundle

HANDLE = "vault://catalog/api-token"


# --- secrets --------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("path", "holder"), [
    ("/metadata/author", lambda document: document["metadata"]),
    ("/test_cases/0/title", lambda document: document["test_cases"][0]),
], ids=["in the metadata", "in a case"])
def test_a_secret_handle_in_a_text_a_human_reads_is_refused(path: str, holder: Callable[[dict], dict]) -> None:
    document = automated_document()
    document["test_cases"][0]["steps"][0]["inputs"] = [{
        "input_id": "INPUT-batch-a-001", "display_order": 1, "target": {"location": "header", "name": "X-Token", "sensitive": True},
        "source": {"kind": "secret_handle", "handle": HANDLE, "safe_label": "токен каталога"},
        "semantic_type": {"kind": "json", "type": "string"}, "type_provenance": ["test"]}]
    assert document_codes(document) == []  # in the source of an input the handle is where it belongs
    holder(document)[path.rsplit("/", 1)[1]] += f" {HANDLE}"
    assert document_codes(document) == [(path, "SEMANTIC_SECRET_HANDLE_IN_HUMAN_FIELD")]


def _with_a_setup_of_a_secret() -> dict:
    document = shaped_document({"steps": [1], "setups": 1}, {"steps": [1], "setups": 0})
    document["test_cases"][0]["setup"][0]["inputs"] = [{
        "input_id": "INPUT-setup-secret", "display_order": 1, "target": {"location": "header", "name": "X-Token", "sensitive": True},
        "source": {"kind": "secret_handle", "handle": HANDLE, "safe_label": "токен каталога"},
        "semantic_type": {"kind": "json", "type": "string"}, "type_provenance": ["test"]}]
    return document


def test_a_secret_handle_of_a_setup_in_a_text_of_a_new_case_is_refused_and_a_set_accepted_before_is_read() -> None:
    cases = _with_a_setup_of_a_secret()["test_cases"]
    written = [case["case_id"] for case in cases]
    assert shown_setup_handles(cases, written) == []
    cases[1]["steps"][0]["action"] += f" {HANDLE}"  # the handle of the setup of one case in the text of another
    assert [path for path, _message in shown_setup_handles(cases, written)] == ["/test_cases/1/steps/0/action"]
    assert shown_setup_handles(cases, written[:1]) == []  # a case taken over is no answer of the model


def test_a_report_with_a_token_in_a_test_name_is_not_published(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    token = "ghp_" + "Zk" * 12  # made up, in the shape of a token, and put together here: this file holds none
    report = f'<testsuite tests="1"><testcase classname="tests.test_sample" name="test_login[{token}]"/></testsuite>'.encode()
    published: list[Any] = []
    monkeypatch.setattr("tools.execution_journal.publish_run_artifact_bytes", lambda *args: published.append(args))
    with pytest.raises(run_tests.DurableNativeReportError, match="RUNNER_NATIVE_REPORT_SECRET"):
        run_tests._durable_execution_artifacts({tmp_path / "test-results" / "pytest.xml": report}, tmp_path, {"delta": {"files": []}},
                                               run_tests.ProcessOutcome(0, "", ""), tmp_path / "run", "a" * 32)
    assert published == []


# --- the review and its publication -------------------------------------------------------------------------------------------------

def _reviewed(tmp_path: Path) -> tuple[Path, str, dict, Callable[..., Any]]:
    """A cases-only run with a canonical review answered, and the selection of it as a call."""
    run_root, attempt_id = self_review_run(tmp_path, "cases-only-v1", flag=False)
    document, bundle = automated_document(), run_root / "bundle"
    session, package, review, receipt = reviewer_protocol_inputs(document, run_root, attempt_id, bundle_root=bundle)

    def select(candidate: dict = document, **options: Any) -> Any:
        return orchestrate_revision(candidate, receipt, package, session, review, bundle, run_root=run_root, attempt_id=attempt_id, **options)

    return run_root, attempt_id, document, select


def test_a_changed_candidate_is_refused_before_anything_is_written(tmp_path: Path) -> None:
    run_root, _attempt, document, select = _reviewed(tmp_path)
    changed = copy.deepcopy(document)
    del changed["test_cases"][0]["objective"]
    before = tree(run_root)
    with pytest.raises(OrchestrationError) as refused:
        select(changed)
    assert refused.value.code == "ORCHESTRATION_INPUT" and tree(run_root) == before


def test_a_published_set_that_does_not_read_back_is_not_selected(tmp_path: Path) -> None:
    run_root, attempt_id, _document, select = _reviewed(tmp_path)

    def torn(*args: Any, **options: Any) -> Any:
        receipt = publish_bundle(*args, **options)
        Path(receipt.csv_path).write_bytes(b"torn\r\n")
        return receipt

    with pytest.raises(OrchestrationError) as refused:
        select(publisher=torn)
    assert refused.value.code == "ORCHESTRATION_VERIFICATION"
    assert pilot_state.read_effective_canonical_if_present(run_root, attempt_id) is None


def test_a_review_of_no_digest_is_not_requested(tmp_path: Path) -> None:
    run_root, attempt_id = self_review_run(tmp_path, "cases-only-v1", flag=False)
    before = tree(run_root)
    with pytest.raises(ValueError, match="REVIEW_DIGEST_INVALID"):
        pilot_state.request_review(run_root, attempt_id, "tc-reviewer:canonical", "sha256:" + "9" * 63)
    assert tree(run_root) == before


# --- files changed after the run read them ------------------------------------------------------------------------------------------

def test_a_csv_changed_after_the_scan_is_not_imported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = csv_project(tmp_path, CSV)
    _code, scan = csv_scan(project, monkeypatch)
    source = project / "cases" / "zephyr.csv"
    source.write_bytes(source.read_bytes().replace("Склейка".encode(), "Сшивка".encode(), 1))
    code, refused = prepare_stage(Path(scan["run_root"]), "context-marker:requirements")
    assert code == 2 and refused["code"] == "IMPORT_CSV_CHANGED", refused
    assert not has_receipt(Path(scan["run_root"]), scan["attempt_id"], "imported-cases")


def test_a_run_whose_accepted_set_was_changed_is_damaged_to_the_assembly(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    damaged, whole = _closed_run(tmp_path, capsys), _closed_run(tmp_path, capsys)
    next((damaged / "receipts").glob("*.effective-canonical.json")).write_bytes(b"{}\n")
    summary = assemble(tmp_path, [damaged.name, whole.name])
    assert [row["code"] for row in summary["runs"]] == ["RUN_DAMAGED", None]


def test_code_other_than_the_reviewed_one_gets_no_execution_request(tmp_path: Path) -> None:
    document = automated_document()
    artifact = automation(document)
    generated = artifact["artifacts"]["generated_files"][0]
    target = tmp_path / generated["path"]
    target.parent.mkdir(parents=True)
    target.write_bytes(generated["content"].encode())
    assert run_tests.validate_artifact_runner_compatibility(tmp_path, "python", document, artifact).status == "READY"
    target.write_bytes(target.read_bytes() + b"# by hand\n")
    with pytest.raises(run_tests.RunnerInputError) as refused:
        run_tests.build_closed_execution_request(tmp_path, "python", {"test": {"adapter_id": execution_adapters.PYTEST}}, document, artifact)
    assert refused.value.code == "RUNNER_COMPATIBILITY"


# --- a failure without a code of its own, in materialize ----------------------------------------------------------------------------

def _disk(*_args: Any) -> Any:
    raise OSError("the disk")


@pytest.mark.parametrize(("seam", "reason"), [("_durable_carriers", "RUNNER_INPUT"), ("_publish_bound", "MATERIALIZATION_COMMAND_UNBOUND")],
                         ids=["the carriers are not read", "the command is not recorded"])
def test_a_failure_of_materialize_without_a_code_gets_the_code_of_its_step_and_no_command(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], seam: str, reason: str) -> None:
    project, run_root, attempt_id = prepared_project(tmp_path)
    monkeypatch.setattr(exec_commands, seam, _disk)
    code = exec_commands.cmd_materialize(flow_args(project, run_root))
    refused = json.loads(capsys.readouterr().out)
    assert code == 2 and refused["reason"] == reason and "command" not in refused, refused
    assert not has_receipt(run_root, attempt_id, "materialization-command")
