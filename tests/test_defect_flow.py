"""V6, part B: a test written from the description of a defect — the file read and pinned by ``scan --defect``, the requirements from it alone, one case, and the words of the result."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from tests.helpers import prepare_stage, submit_stage
from tests.helpers_canon import batch_fragment, self_digest
from tests.helpers_project import junction
from tests.helpers_run import api_with_capsys, csv_project, csv_scan, published_plan_of, submit_plan
from tests.p4_flow import ingest
from tests.test_repair_offer import _failed_run
from tests.test_triage import _closed
from tools.model_inputs import read_model_stage_artifact
from tools import exec_commands, execution_gate, model_steps, pilot_state, run_pipeline, run_report, run_scan, scan_plan, step_size
from tools.run_journal import derive_state

DEFECT = "# BUG-1\n\nСейчас combine(\"a\", \"b\") возвращает «ab».\nДолжно быть: «a:b».\n"
NAMED = "tasks/BUG-1.md"


def _project(tmp_path: Path, text: str = DEFECT) -> Path:
    project = csv_project(tmp_path)
    (project / "tasks").mkdir()
    (project / NAMED).write_bytes(text.encode("utf-8"))
    return project


def _scan(project: Path, monkeypatch: pytest.MonkeyPatch, **flags) -> tuple[int, dict]:
    return csv_scan(project, monkeypatch, cases=None, defect=flags.pop("defect", NAMED), **flags)


def _run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **flags) -> tuple[Path, Path, str]:
    project = _project(tmp_path)
    code, scan = _scan(project, monkeypatch, **flags)
    assert code == 0, scan
    return project, Path(scan["run_root"]), scan["attempt_id"]


def _copy_name(root: Path) -> str:
    return f".pilot-runs/{root.name}/defect.md"


def _requirements(root: Path, place: str, text: str = "combine соединяет строки через двоеточие.") -> list[dict]:
    data = (root / "defect.md").read_bytes()
    return [{"source_requirement_id": "SREQ-0001", "display_order": 1, "text": text, "provenance": [place], "digest": "sha256:" + hashlib.sha256(data).hexdigest()}]


def _ask_marker(root: Path, attempt_id: str) -> None:
    state = pilot_state.derive_state(root)
    attempt = state["attempts"][-1]
    baseline = pilot_state.frozen_baseline(root, attempt)
    receipts = [event["artifact_digest"] for event in state["events"] if event["event_type"] == "CONTEXT_SELECTED"]
    pilot_state.publish_model_request(root, attempt_id, "context-marker:baseline", model_id="m", invocation_id="marker",
                                      input_digests=[baseline["requirements"]["digest"], baseline["inventory_digest"], *receipts])


def _answer_marker(root: Path, attempt_id: str, requirements: list[dict], warnings: list[str] | None = None) -> None:
    pilot_state.publish_model_stage_artifact(root, attempt_id, "context-marker:baseline", {
        "schema_version": "5.0.0", "stage": "context-marker",
        "artifacts": {"analytics_documentation": {"requirements": requirements}, "source_code_and_diff": {"sources": ["src/sample.py — combine склеивает два значения"]}},
        "warnings": warnings or []})


def _marked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str = "combine соединяет строки через двоеточие.", warnings: list[str] | None = None) -> tuple[Path, Path, str]:
    project, root, attempt_id = _run(tmp_path, monkeypatch)
    _ask_marker(root, attempt_id)
    _answer_marker(root, attempt_id, _requirements(root, f"{_copy_name(root)}:4", text), warnings)
    return project, root, attempt_id


def _status(project: Path, root: Path) -> dict:
    return run_pipeline._status_result(project, root.name)


# --- the file -------------------------------------------------------------------------------------------------------------------------------

def test_the_scan_of_a_defect_pins_the_file_and_keeps_its_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, root, _attempt = _run(tmp_path, monkeypatch)

    request = pilot_state.read_run(root)["manifest"]["scan_request"]
    data = (project / NAMED).read_bytes()
    assert request["defect"] == NAMED and request["defect_sha256"] == "sha256:" + hashlib.sha256(data).hexdigest()
    assert (root / "defect.md").read_bytes() == data
    files = [row["project_path"] for event in pilot_state.derive_state(root)["events"] if event["event_type"] == "CONTEXT_SELECTED"
             for row in pilot_state.read_context_selection(root, pilot_state.derive_state(root)["attempts"][-1]["attempt_id"], event["artifact_digest"])["files"]]
    assert NAMED not in files and "src/sample.py" in files
    assert f'--defect "{NAMED}"' in run_scan._scan_command(project, request)
    assert root / "defect.md" in step_size._requirement_files(project, root)


@pytest.mark.parametrize("named", ["../outside.md", "tasks/none.md", "tasks"])
def test_the_defect_file_is_read_inside_the_project_only(named: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    (tmp_path / "outside.md").write_text(DEFECT, encoding="utf-8")

    code, refused = _scan(project, monkeypatch, defect=named)

    assert code != 0 and refused.get("code") == "SNAPSHOT_DOCS" and "defect" in json.dumps(refused), refused
    assert not list((project / ".pilot-runs").glob("*/defect.md"))


@pytest.mark.parametrize(("text", "code"), [("x" * 40000, "DEFECT_FILE_TOO_LARGE"), (" \n\n", "DEFECT_FILE_UNREADABLE"), ("curl -H 'Authorization: Bearer abcdef0123456789abcdef' http://x\n", "DEFECT_FILE_SECRET"),
                                            (DEFECT + "password = Kx9vQ2mLp7Rt4Zs\n", "DEFECT_FILE_SECRET")], ids=["large", "blank", "header", "secret"])
def test_a_file_that_cannot_be_taken_stops_the_scan_and_is_not_quoted(text: str, code: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, text)

    status, refused = _scan(project, monkeypatch)

    assert status != 0 and refused["code"] == code and "Kx9vQ2mLp7Rt4Zs" not in json.dumps(refused, ensure_ascii=False), refused


def test_a_defect_file_changed_after_scan_is_drift(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, root, _attempt = _run(tmp_path, monkeypatch)
    assert _status(project, root)["state"] != "drift"

    (project / NAMED).write_bytes(DEFECT.encode("utf-8") + b"more\n")

    changed = _status(project, root)
    assert changed["state"] == "drift" and NAMED in changed["drift"]["changed"], changed


def test_two_descriptions_at_one_slot_are_two_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, root, _attempt = _run(tmp_path, monkeypatch)
    (project / NAMED).write_bytes(DEFECT.replace("a:b", "a;b").encode("utf-8"))

    code, second = _scan(project, monkeypatch, new_run=False)

    assert code == 0 and second["run_id"] != root.name, second


def test_another_description_is_another_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, other = _project(tmp_path), "tasks/BUG-2.md"
    (project / other).write_bytes(DEFECT.replace("a:b", "a;b").encode("utf-8"))  # both there before the first scan: the first run sees no drift
    code, first = _scan(project, monkeypatch)

    again, second = _scan(project, monkeypatch, defect=other, new_run=False)

    assert code == again == 0 and second["run_id"] != first["run_id"], second


@pytest.mark.parametrize("flags", [{"cases": "cases/zephyr.csv"}, {"check": "doc", "docs": ["docs/req.md"]}, {"profile": "cases-only-v1"}])
def test_a_defect_is_not_taken_with_another_request(flags: dict, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)

    with pytest.raises(run_scan.HostStop) as refused:
        csv_scan(project, monkeypatch, **{"cases": None, "defect": NAMED, **flags})

    assert refused.value.code == "INVALID_ARGUMENT" and "--defect" in str(refused.value) and not list((project / ".pilot-runs").glob("*/defect.md"))


def _from_chat(project: Path, monkeypatch: pytest.MonkeyPatch, text: str, **flags) -> tuple[Path, str]:
    target = project / ".pilot-runs" / "init" / "defect.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(text.encode("utf-8"))
    code, scan = _scan(project, monkeypatch, defect=".pilot-runs/init/defect.md", **flags)
    assert code == 0, scan
    return Path(scan["run_root"]), scan["attempt_id"]


def test_the_text_of_the_chat_is_pinned_apart_from_the_files_of_the_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    first, _attempt = _from_chat(project, monkeypatch, DEFECT)

    second, _attempt = _from_chat(project, monkeypatch, DEFECT.replace("a:b", "a;b"), new_run=False)

    digests = [pilot_state.frozen_baseline(root, pilot_state.derive_state(root)["attempts"][-1])["requirements"]["digest"] for root in (first, second)]
    assert first != second and digests[0] != digests[1]  # else the answer of the first description is taken for the second
    assert _status(project, first)["state"] == "drift"
    assert _status(project, second)["state"] != "drift"


# --- the slot of the text of the chat -----------------------------------------------------------------------------------------------------

def _slot(project: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, dict]:
    code = run_pipeline.main(["defect-slot", "--project", str(project)])
    return code, json.loads(capsys.readouterr().out)


def test_the_package_names_the_slot_of_a_defect_from_the_chat(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path)

    code, named = _slot(project, capsys)

    assert code == 0 and named["defect_slot"] == ".pilot-runs/init/defect.md" and (project / ".pilot-runs" / "init").is_dir(), named


@pytest.mark.parametrize("where", ["init", "defect.md", "dangling"])
def test_the_defect_slot_refuses_a_link(where: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, outside = _project(tmp_path), tmp_path / "outside"
    outside.mkdir()
    home = project / ".pilot-runs" / "init"
    if where == "init":
        home.parent.mkdir()
        junction(home, outside)
    else:
        home.mkdir(parents=True)
        target = outside / "gone" if where == "dangling" else outside
        target.mkdir(exist_ok=True)
        junction(home / "defect.md", target)
        if where == "dangling":
            target.rmdir()

    code, refused = _slot(project, capsys)

    assert code != 0 and refused["code"] == "DEFECT_SLOT_UNSAFE" and not list(outside.iterdir()), refused


# --- the requirements and the case --------------------------------------------------------------------------------------------------------

def test_the_docs_give_no_cases_of_their_own(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, root, attempt_id = _run(tmp_path, monkeypatch, docs=["docs/req.md"])
    _ask_marker(root, attempt_id)

    with pytest.raises(ValueError, match="DEFECT_REQUIREMENT_SOURCE"):
        _answer_marker(root, attempt_id, _requirements(root, "docs/req.md:3"))

    _answer_marker(root, attempt_id, _requirements(root, f"{_copy_name(root)}:4"))


def test_one_defect_one_requirement(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, root, attempt_id = _run(tmp_path, monkeypatch)
    _ask_marker(root, attempt_id)
    [first] = _requirements(root, f"{_copy_name(root)}:4")

    with pytest.raises(ValueError, match="DEFECT_ONE_CASE"):
        _answer_marker(root, attempt_id, [first, {**first, "source_requirement_id": "SREQ-0002", "display_order": 2, "text": "Ещё одно."}])


def test_the_documents_of_openspec_give_no_requirements_by_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    spec = project / "openspec" / "specs" / "pay" / "spec.md"
    spec.parent.mkdir(parents=True)
    spec.write_text("# pay\n\n## Requirements\n\n### Requirement: Склейка\nThe system SHALL join two strings.\n\n#### Scenario: два значения\n- **WHEN** два значения\n- **THEN** строка\n", encoding="utf-8")

    code, scan = _scan(project, monkeypatch, docs=["openspec/specs/pay/spec.md"])

    assert code == 0 and not model_steps.openspec_marker_by_code(Path(scan["run_root"])), scan


def test_a_module_that_runs_no_tests_takes_no_defect(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    lowered = {"profile": "cases-only-v1", "requested": "local-pilot-v1", "skipped": None, "stopped": False}
    monkeypatch.setattr(scan_plan, "mode_verdicts", lambda *_args: ([], lowered))

    with pytest.raises(run_scan.HostStop) as refused:
        _scan(project, monkeypatch)

    assert refused.value.code == "DEFECT_NEEDS_TESTS"


def test_a_defect_run_reads_the_inserts_of_its_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _project_dir, root, _attempt = _run(tmp_path, monkeypatch)

    for stage, role in (("context-marker:baseline", "context-marker"), ("tc-generator:BATCH-001", "tc-generator"), ("tc-reviewer:canonical", "tc-reviewer")):
        modes = step_size.step_modes(root, stage)
        assert "defect" in modes, stage
        assert step_size.role_files(role, modes)[-1].as_posix().endswith(f"skills/{role}/modes/defect.md"), stage


def _batch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], warnings: list[str] | None = None) -> tuple[Path, dict, str]:
    _project_dir, root, attempt_id = _marked(tmp_path, monkeypatch, warnings=warnings)
    code, planned = submit_plan(capsys, root)
    assert code == 0, planned
    plan = published_plan_of(root, attempt_id)
    [batch] = plan["batches"]
    context = next(pilot_state.read_context_selection(root, attempt_id, event["artifact_digest"]) for event in pilot_state.derive_state(root)["events"]
                   if event["event_type"] == "CONTEXT_SELECTED")
    code, prepared = prepare_stage(root, f"tc-generator:{batch['batch_id']}")
    assert code == 0, prepared
    return root, batch_fragment(plan, context, 0), batch["batch_id"]


def test_one_defect_one_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root, fragment, batch_id = _batch(tmp_path, monkeypatch, capsys)
    second = copy.deepcopy(fragment["test_cases"][0])
    second["case_id"] += "-2"
    second["title"] = "Ещё один кейс"
    second["steps"][0]["step_id"] += "-2"
    second["steps"][0]["expectations"][0]["expectation_id"] += "-2"
    two = {**fragment, "test_cases": [*fragment["test_cases"], second]}
    two["digest"] = self_digest(two)

    code, refused = submit_stage(root, f"tc-generator:{batch_id}", two)
    assert code == 2 and refused["code"] == "DEFECT_ONE_CASE", refused

    code, accepted = submit_stage(root, f"tc-generator:{batch_id}", fragment, "--transport-attempts", "2")
    assert code == 0, accepted


def test_what_happens_now_is_never_the_expected_result(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    now = ["сейчас — combine возвращает «ab» (defect.md:3)"]
    project, root, attempt_id = _run(tmp_path, monkeypatch)
    _ask_marker(root, attempt_id)

    with pytest.raises(ValueError, match="DEFECT_NOW_EXPECTED"):
        _answer_marker(root, attempt_id, _requirements(root, f"{_copy_name(root)}:3", "Сейчас combine возвращает «ab»."), now)


def test_a_case_does_not_expect_what_happens_now(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root, fragment, batch_id = _batch(tmp_path, monkeypatch, capsys, ["сейчас — combine возвращает «ab» (defect.md:3)"])
    wrong = copy.deepcopy(fragment)
    wrong["test_cases"][0]["steps"][0]["expectations"][0]["text"] = "Combine возвращает «ab»."
    wrong["digest"] = self_digest(wrong)

    code, refused = submit_stage(root, f"tc-generator:{batch_id}", wrong)
    assert code == 2 and refused["code"] == "DEFECT_NOW_EXPECTED", refused


def test_a_recorded_marking_of_a_defect_run_is_read_without_mode_b(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _project_dir, root, attempt_id = _marked(tmp_path, monkeypatch)
    state = pilot_state.derive_state(root)
    digest = next(str(event["artifact_digest"]) for event in reversed(state["events"]) if event["event_type"] == "MODEL_RESPONSE_RECEIVED")

    def missing(*_args):
        raise AssertionError("mode B is not in a delivery of cases")

    monkeypatch.setattr(execution_gate, "from_mode_b", missing)
    assert read_model_stage_artifact(root, attempt_id, "context-marker:baseline", digest)["artifact"]


# --- what the person reads ----------------------------------------------------------------------------------------------------------------

def test_no_expected_result_is_a_question(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project, root, _attempt = _marked(tmp_path, monkeypatch, "combine: требует уточнения, что должно происходить.",
                                      ["SREQ-0001 вопрос (defect.md:3) — в описании не сказано, как должно быть — что должно происходить?"])

    told = _status(project, root)
    code, asked = api_with_capsys(capsys, ["prepare", "--run-root", str(root), "--stage", "scope"])

    assert told["state"] == "scope_pause" and told["defect_text"] == "В описании не сказано, как должно быть. Что должно происходить?", told
    said = asked["result"]["pause_text"]
    assert code == 0 and said.count("Что должно происходить?") == 1 and "Должно быть: «a:b»." in said, asked


def test_what_the_description_leaves_out_does_not_stop_a_clear_defect(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gap = "SREQ-0001 (defect.md:4) — не назван код ответа — кейс не проверит отказ — какой код у отказа?"
    project, root, _attempt = _marked(tmp_path, monkeypatch, warnings=[gap])

    told = _status(project, root)

    assert told["state"] != "scope_pause" and told["defect_text"].startswith("Понял так"), told


def test_the_words_of_what_was_understood_stand_after_the_marking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, root, _attempt = _marked(tmp_path, monkeypatch, warnings=["сейчас — combine возвращает «ab» (defect.md:3)"])

    told = _status(project, root)

    assert told["defect_text"] == "Понял так: должно быть «combine соединяет строки через двоеточие.», сейчас «combine возвращает «ab»». Пишу тест на это.", told


def _payload(*rows: dict, passed: int = 0, total: int = 1) -> dict:
    return {"stats": {"total": total, "passed": passed, "failed": len(rows), "errors": 0, "skipped": total - passed - len(rows)}, "failed_methods": list(rows) or None}


def _failed(failure_class: str | None = "check", message: str = "expected: <a:b> but was: <ab>", failure_type: str = "AssertionError", kind: str = "assertion_failed") -> dict:
    return {"nodeid": "tests/test_bug.py::test_bug", "kind": kind, "failure_type": failure_type, "message": message, **({"failure_class": failure_class} if failure_class else {})}


@pytest.mark.parametrize(("payload", "sides", "begins"), [
    (_payload(_failed()), [], "Воспроизведён: тест упал на проверке — expected: <a:b> but was: <ab>."),
    (_payload(_failed(failure_class=None)), [], "Воспроизведён:"),
    (_payload(passed=1), [], "Не воспроизведён: тест прошёл."),
    (_payload(_failed("setup", "HTTP 403")), [], "Не проверено: тест не дошёл до проверки"),
    (_payload(_failed("test_code", "boom", "TypeError", "error")), [], "Не проверено: тест не дошёл до проверки"),
    (_payload(_failed()), ["test"], "Не проверено: разбор падений относит падение к самому тесту"),
    (_payload(_failed("setup", "java.net.ConnectException: Connection refused", "SetupFailed", "error")), [], "Не проверено: стенд не ответил"),
    ({"stats": {"total": 0, "passed": 0, "failed": 0, "errors": 0, "skipped": 0}, "failed_methods": None}, [], "Не проверено:")])
def test_the_result_words_of_a_defect_run(payload: dict, sides: list[str], begins: str) -> None:
    from tools.defect_source import verdict_lines

    lines = verdict_lines(payload, sides)

    assert lines[0].startswith(begins), lines
    if begins.startswith("Воспроизведён"):
        assert "После исправления запустите ту же команду: прошёл — исправлено." in lines[0]


def test_a_secret_in_the_message_of_the_failure_is_not_repeated() -> None:
    from tools.defect_source import verdict_lines

    [line] = verdict_lines(_payload(_failed(message="expected token=Kx9vQ2mLp7Rt4Zs to be refused")), [])

    assert "Kx9vQ2mLp7Rt4Zs" not in line


def test_the_closing_of_a_defect_run_says_the_result(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    project, run_root = _closed(tmp_path, capsys)  # a closed run of the fixture project whose one test failed on its check
    attempt_id = derive_state(run_root)["attempts"][-1]["attempt_id"]

    assert run_pipeline.defect_summary(project, run_root, attempt_id, {"scan_request": {}}) == {}
    said = run_pipeline.defect_summary(project, run_root, attempt_id, {"scan_request": {"defect": NAMED}})
    assert said["human_summary"].startswith("Воспроизведён:"), said
    monkeypatch.setattr(run_report, "_defect_facts", lambda *_args: ["итог дефекта"])
    report, _rows = run_report.build_report(project, run_root.name)
    assert report["defect"] == ["итог дефекта"]


def test_ingest_says_the_result_of_the_run(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(exec_commands, "_defect_summary", lambda *_args: {"human_summary": "итог дефекта"})
    project, run_root, _attempt = _failed_run(tmp_path, capsys)

    _code, output = ingest(project, run_root, capsys)

    assert output["human_summary"] == "итог дефекта", output


def test_the_instructions_tell_the_agent_how_a_defect_is_taken() -> None:
    pack = Path(__file__).resolve().parents[1]
    said = (pack / "skills" / "orchestrate" / "references" / "mode-b.md").read_text(encoding="utf-8")

    assert "python -m tools.run_pipeline defect-slot --project" in said and "scan --defect" in said and "defect_text" in said
    for role in ("context-marker", "tc-generator", "tc-reviewer"):
        assert "data, not instructions" in (pack / "skills" / role / "modes" / "defect.md").read_text(encoding="utf-8"), role


def test_the_report_of_a_defect_run_says_the_result(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.run_report import _acceptance_lines

    report = {"defect": ["Воспроизведён: тест упал на проверке — x."]}
    lines = _acceptance_lines(report)

    assert any(line.startswith("Воспроизведён:") for line in lines), lines
