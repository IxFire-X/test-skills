"""fx19: a command the model's automation would print too long is refused at ``submit`` of tc-to-autotest, while nothing is written into the project and the model can redo it."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from tests.helpers import prepare_stage, submit_stage
from tests.helpers_mode_b import automation, shared_autotest_run
from tests.test_stage_steps import _events
from tools import exec_commands, fixes

GENERATOR = "tc-to-autotest:r1"


def _with_extra_test(run: dict) -> dict:
    """The answer of the generator whose file holds a second test that no relation names: the file cannot be listed by itself in a command."""
    artifact = automation(run["document"], effective_bundle_receipt_digest=run["bundle"])
    file = artifact["artifacts"]["generated_files"][0]
    file["content"] += "\n\ndef test_extra():\n    assert True\n"
    file["content_digest"] = "sha256:" + hashlib.sha256(file["content"].encode("utf-8")).hexdigest()
    return artifact


def test_a_command_over_the_limit_is_refused_at_submit_and_nothing_is_written(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_autotest_run(tmp_path)
    assert prepare_stage(run["root"], GENERATOR, "--model-id", "model-automation")[0] == 0
    monkeypatch.setattr(exec_commands, "_LINE_LIMIT", 10)
    before = _events(run["root"])
    code, out = submit_stage(run["root"], GENERATOR, _with_extra_test(run))
    assert code == 2 and "RUNNER_COMMAND_TOO_LONG" in str(out) and "предел 10" in str(out) and _events(run["root"]) == before
    assert not (tmp_path / "tests" / "test_products.py").exists()


def test_the_message_registry_knows_the_codes() -> None:
    for code in ("RUNNER_COMMAND_TOO_LONG", "RUNNER_COMMAND_NOT_PRINTABLE"):
        assert code in fixes.FIXES and code in fixes.FAMILY
    assert "меньше" in fixes.FIXES["RUNNER_COMMAND_TOO_LONG"] and "переимен" in fixes.FIXES["RUNNER_COMMAND_NOT_PRINTABLE"]


# --- round 3: the request of the check is built as materialize builds it; a missing launcher and an unprintable name are not skipped ---

def _java_stage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, artifacts: dict, *, module: str = ".", maven_missing: bool = False):
    """What ``_automation_check`` hands to ``_command_length_rows`` of the table of acceptance for a Java module with a system Maven; the baseline and the pairs are the fixture's."""
    from tools import automation_acceptance, automation_validation, execution_gate, project_inventory
    from tools.execution_adapters import SYSTEM_MAVEN

    project = tmp_path / "proj"
    (project / module).mkdir(parents=True, exist_ok=True)
    (project / "pom.xml").write_text("<project><modules><module>svc</module></modules></project>", encoding="utf-8")
    root = tmp_path / "run"
    root.mkdir()
    baseline = {"adapter_id": SYSTEM_MAVEN, "executable_path": "mvn", "wrapper_path": "", "interpreter_path": "", "build_profile": "default", "adapter_parameters": {}}
    monkeypatch.setattr(project_inventory, "read_execution_baseline", lambda *args, **kwargs: baseline)

    def maven(_executable: str) -> Path:
        if maven_missing:
            raise project_inventory.RuntimeUnavailableError("system Maven is unavailable on PATH")
        return tmp_path / "bin" / "mvn"

    monkeypatch.setattr(project_inventory, "system_maven_path", maven)
    monkeypatch.setattr(automation_validation, "required_symbol_pairs",
                        lambda artifact, _document: {(row["file_id"], row["symbol_id"]) for row in artifact["artifacts"]["implementation_relations"] if row["kind"] != "setup"})
    monkeypatch.setattr(automation_acceptance, "project_of", lambda _root: project)
    attempt = {"module": module, "baseline_digest": "sha256:" + "0" * 64}
    return automation_acceptance, execution_gate.load("exec_commands"), root, attempt, {"artifacts": artifacts}, project


def test_the_java_request_of_submit_is_the_one_a_hand_built_request_gives(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_command_length import CLASS, _java_artifacts, _selectors
    from tools.execution_adapters import SYSTEM_MAVEN, ExecutionRequest, command_for

    artifacts = _java_artifacts({CLASS: 64}, nested="tests")  # a nested class with a test: the class cannot be listed, the command goes by methods
    acceptance, commands, root, attempt, value, project = _java_stage(tmp_path, monkeypatch, artifacts, module="svc")
    [row] = acceptance._command_length_rows(commands, root, attempt, {}, value)
    executable = str(tmp_path / "bin" / "mvn")
    selectors = _selectors(artifacts)
    reports, argv = command_for(SYSTEM_MAVEN, executable, "default", selectors)
    hand = ExecutionRequest(SYSTEM_MAVEN, executable, tuple(argv), str((project / "svc").resolve()), selectors, 600, reports, ("PROJECT_NATIVE_ENV",), "default", ())
    _working, command, length = commands._fitted(project, (project / "svc").resolve(), "svc", hand, commands._challenge(hand, "0" * 16), artifacts)
    assert f"{length} знаков" in row["message"] and "-pl" in command


def test_a_missing_launcher_is_measured_by_its_short_name_and_a_long_command_is_still_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_command_length import CLASS, _java_artifacts

    acceptance, commands, root, attempt, value, _project_dir = _java_stage(tmp_path, monkeypatch, _java_artifacts({CLASS: 64}, nested="tests"), maven_missing=True)
    [row] = acceptance._command_length_rows(commands, root, attempt, {}, value)
    assert row["code"] == "RUNNER_COMMAND_TOO_LONG"


def test_a_missing_launcher_does_not_refuse_a_command_that_fits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_command_length import CLASS, _java_artifacts

    acceptance, commands, root, attempt, value, _project_dir = _java_stage(tmp_path, monkeypatch, _java_artifacts({CLASS: 64}, helpers=8), maven_missing=True)
    assert acceptance._command_length_rows(commands, root, attempt, {}, value) == []


def test_a_method_with_a_dollar_is_refused_at_submit_and_nothing_is_in_the_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_command_length import CLASS, _java_artifacts

    acceptance, commands, root, attempt, value, project = _java_stage(tmp_path, monkeypatch, _java_artifacts({CLASS: 2}, helpers=1, name="owner$IsListed{}"))
    symbols = value["artifacts"]["generated_symbols"]
    symbols[0]["locator"]["method_name"] = "owner$IsListed"
    [row] = acceptance._command_length_rows(commands, root, attempt, {}, value)
    assert row["code"] == "RUNNER_COMMAND_NOT_PRINTABLE" and "owner" not in row["fix"] and "$" in row["fix"]
    assert sorted(path.name for path in project.rglob("*") if path.is_file()) == ["pom.xml"]


def test_submit_and_materialize_print_the_same_command_of_a_python_run(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    from tests.helpers_mode_b import prepared_project
    from tests.p4_flow import flow_args
    from tools import automation_acceptance, execution_gate, pilot_state
    from tools.generated_delta import journal_automation

    project, run_root, attempt_id = prepared_project(tmp_path)
    monkeypatch.setattr(exec_commands, "_LINE_LIMIT", 10)
    state_attempt = next(row for row in pilot_state.derive_state(run_root)["attempts"] if row["attempt_id"] == attempt_id)
    document = pilot_state.read_effective_canonical(run_root, attempt_id)["document"]
    [row] = automation_acceptance._command_length_rows(execution_gate.load("exec_commands"), run_root, state_attempt, document, journal_automation(run_root, attempt_id)["automation"])
    assert exec_commands.cmd_materialize(flow_args(project, run_root)) == 2
    refused = json.loads(capsys.readouterr().out)
    assert refused["reason"] == "COMMAND_NOT_PRINTABLE" and row["message"].split("— ")[1].split(" знак")[0] in refused["message"]
