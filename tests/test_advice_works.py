"""The advice of a refusal, taken literally: the refusal is met, the one thing it says is done, the refusal is gone — and nothing that was done is thrown away."""

from __future__ import annotations

import contextlib
import copy
import io
import json
import re
import shlex
from pathlib import Path

import pytest

from tests.helpers_project import python_project
from tests.helpers_review import candidate_file, open_review, review_events, select_verdict
from tests.helpers_run import generated_run, generator_run, paused_run, put_json, write_review_answer, write_slot
from tests.test_abandon_closure import _scan_not_blocked
from tests.test_partial_acceptance_run import _fixture_run
from tests.test_p4_ingest import REPORT, _human_run, _junit, _materialize, _word, _project as _build_project
from tests.test_rework_stage import STAGE as REWORK, _prepared_rework, _reviewed, _reworked
from tools import api, run_pipeline


def _cli(module, *argv: str) -> tuple[int, dict]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = module.main([str(part) for part in argv])
    printed, decoder, found = out.getvalue(), json.JSONDecoder(), None
    at = printed.find("{")
    while at >= 0:  # the last object a command prints is its answer
        found, end = decoder.raw_decode(printed, at)
        at = printed.find("{", end)
    return code, found


def _finish(run: dict) -> tuple[int, dict]:
    return _cli(run_pipeline, "finish", "--project", run["project"], "--run", run["run_root"].name)


def _commands(text: str) -> list[str]:
    """The commands a text prints: from the quoted interpreter to the next ``;``."""
    parts = text.split(" -m tools.")
    return [f'"{before.rsplit(chr(34), 2)[1]}" -m tools.{after.split(";")[0].strip()}' for before, after in zip(parts, parts[1:])]


def _do(command: str) -> tuple[int, dict]:
    """A printed command, run as it is: the same parser, no shell."""
    parts = [part.strip('"') for part in shlex.split(command, posix=False)]
    at = parts.index("-m")
    return _cli({"tools.api": api, "tools.run_pipeline": run_pipeline}[parts[at + 1]], *parts[at + 2:])


def _refused_review(tmp_path: Path, times: int = 1) -> dict:
    """A run whose review was asked and whose answer was refused *times*: an answer that does not list every case."""
    run = generated_run(tmp_path)
    code, opened = open_review(run, "--model-id", "model-v1")
    assert code == 0, opened
    candidate_file(run)
    answer = json.loads(Path(write_review_answer(run, "ПРИНЯТО")).read_bytes())
    every = answer["artifacts"]["validation_report"]["reviewed_case_ids"]
    for call in range(times):  # another file each time: the very same bytes spend no retry
        answer["artifacts"]["validation_report"]["reviewed_case_ids"] = every[call:call + 1]
        wrong = put_json(run["tmp"] / f"wrong-{call}.json", answer)
        assert select_verdict(run, wrong, *(("--transport-attempts", "2") if call else ()))[0] == 2
    return run


@pytest.mark.slow
def test_finish_during_a_review_that_can_still_answer_names_the_retry_and_no_abort(tmp_path: Path) -> None:
    run = _refused_review(tmp_path)

    code, refused = _finish(run)

    assert (code, refused["code"]) == (2, "FINISH_FACT_UNDETERMINED"), refused
    (command,) = _commands(refused["fix"])  # one command, and no abort: it throws the review away while its one retry is left
    assert "--abort" not in command and command.endswith("--transport-attempts 2"), refused["fix"]
    from tools import stage_steps

    stage_steps.slot(run["run_root"], "tc-reviewer:canonical").write_bytes(Path(write_review_answer(run, "ПРИНЯТО")).read_bytes())  # the reviewer mends its answer
    code, done = _do(command)
    assert code == 0, done
    code, closed = _finish(run)
    assert closed["status"] == "ok" and closed["reason_code"] is None, closed
    assert not any(row["event_type"] == "REVIEW_SESSION_ABORTED" for row in review_events(run["run_root"]))


@pytest.mark.slow
def test_finish_where_status_cannot_be_read_still_names_no_abort(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = _refused_review(tmp_path)

    def unreadable(*_args: object, **_kwargs: object) -> dict:
        raise OSError("unreadable")

    monkeypatch.setattr(run_pipeline, "_status_result", unreadable)

    code, refused = _finish(run)

    assert (code, refused["code"]) == (2, "FINISH_FACT_UNDETERMINED"), refused
    assert "--abort REVIEW" not in refused["fix"] and "run_pipeline status" in refused["fix"], refused["fix"]


@pytest.mark.slow
def test_finish_after_the_retry_of_the_review_is_spent_names_the_one_abort(tmp_path: Path) -> None:
    run = _refused_review(tmp_path, times=2)

    code, refused = _finish(run)

    assert (code, refused["code"]) == (2, "FINISH_FACT_UNDETERMINED"), refused
    (command,) = _commands(refused["fix"])
    assert command.endswith("--abort REVIEW_UNUSABLE"), command
    code, done = _do(command)
    assert code == 0, done
    code, closed = _finish(run)
    assert closed["status"] == "ok" and closed["reason_code"] == "REVIEW_UNUSABLE", closed


@pytest.mark.slow
def test_finish_during_the_review_of_a_rework_of_a_build_run_names_the_next_step_and_no_abort(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _fixture_run(monkeypatch)
    run = _reviewed(tmp_path, monkeypatch, answered=capsys)[0]
    assert _api("prepare", run["run_root"], "tc-reviewer:rework-1", "--invocation-id", "reviewer-2", "--fresh-context", "yes")[0] == 0

    code, refused = _finish(run)

    assert (code, refused["code"]) == (2, "FINISH_FACT_UNDETERMINED"), refused
    (command,) = _commands(refused["fix"])
    assert "tc-reviewer:rework-1" in command and "--abort" not in command, refused["fix"]


@pytest.mark.slow
def test_an_abandon_of_a_cases_only_run_in_the_second_review_is_told_to_finish_without_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = _reviewed(tmp_path, monkeypatch, answered=capsys)[0]
    assert _api("prepare", run["run_root"], "tc-reviewer:rework-1", "--invocation-id", "reviewer-2", "--fresh-context", "yes")[0] == 0
    finish = ("finish", "--project", run["project"], "--run", run["run_root"].name)

    code, refused = _cli(run_pipeline, *finish, "--abandon", "STAGE_RETRY_EXHAUSTED")

    assert (code, refused["code"]) == (2, "ABANDON_NOT_NEEDED"), refused
    (command,) = _commands(refused["fix"])
    assert " finish " in command and "--abandon" not in command, refused["fix"]
    closed = _do(command)[1]
    assert closed["status"] == "ok" and closed["reason_code"] == "PARTIAL_ACCEPTED", closed  # exit 1: part of the cases is not in the file


@pytest.mark.slow
def test_finish_after_materialize_sends_to_the_build_and_ingest_not_to_materialize_again(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, _attempt_id = _build_project(tmp_path)
    printed = _materialize(project, run_root, capsys)

    code, refused = _finish({"project": project, "run_root": run_root})

    assert (code, refused["code"]) == (2, "FINISH_FACT_UNDETERMINED"), refused
    (command,) = _commands(refused["fix"])
    assert " ingest " in command and "command_text" in refused["fix"], refused["fix"]  # the tests lie in the project: run them, then take the reports
    assert "покажи человеку" in refused["fix"] and "не агент" in refused["fix"], refused["fix"]  # the agent never runs the command of materialize (references/mode-b.md)
    assert _human_run(project, printed).returncode == 0  # the build of command_text, as the person runs it
    code, taken = _do(command)
    assert taken["status"] == "ok", taken
    code, closed = _finish({"project": project, "run_root": run_root})
    assert closed["status"] == "ok", closed


def _api(command: str, root: Path, stage: str, *flags: str) -> tuple[int, dict]:
    return _cli(api, command, "--run-root", root, "--stage", stage, *flags)


@pytest.mark.slow
def test_a_second_decision_about_the_scope_does_not_end_the_run(tmp_path: Path) -> None:
    root, _attempt_id, _baseline, _receipts = paused_run(tmp_path)
    ids = sorted(set(re.findall(r"SREQ-[A-Za-z0-9._-]+", json.dumps(_api("prepare", root, "scope")[1], ensure_ascii=False))))
    write_slot(root, "scope", {"decision": "continue"})
    assert _api("submit", root, "scope")[0] == 0
    write_slot(root, "scope", {"decision": "exclude", "excluded": ids[:1], "reason": "r"})

    code, refused = _api("submit", root, "scope")

    assert (code, refused["code"], refused["family"]) == (2, "SCOPE_DECISION_CONFLICT", "FOLLOW_NEXT"), refused
    assert "прогон идёт" in refused["human"], refused["human"]
    code, done = _do(refused["next"])
    assert code == 0, done


@pytest.mark.slow
def test_an_unknown_step_is_named_no_other_than_the_one_next_runs(tmp_path: Path) -> None:
    run = generator_run(tmp_path)

    code, refused = _api("prepare", run["root"], "context-marker:nothing")

    assert (code, refused["code"]) == (2, "STAGE_UNKNOWN"), refused
    assert "context-marker:baseline" not in refused["message"] and "next.verb" not in refused["message"], refused["message"]  # a step the run does not wait for
    code, done = _do(refused["next"])
    assert code == 0, done


@pytest.mark.slow
def test_a_left_run_names_the_scan_that_starts_anew(tmp_path: Path) -> None:
    project = python_project(tmp_path, runtime=False)
    code, scanned = _cli(run_pipeline, "scan", "--project", project, "--profile", "cases-only-v1", "--module", "services/api", "--docs", "services/api/docs/feature.md")
    assert code == 0 and scanned.get("state") == "marker", scanned
    root = Path(scanned["run_root"])
    code, left = _cli(run_pipeline, "finish", "--project", project, "--run", root.name, "--abandon", "LEFT_BEFORE_REVIEW")
    assert code == 0, left

    code, refused = _api("prepare", root, "context-marker:baseline")

    assert (code, refused["code"]) == (2, "RUN_LEFT"), refused
    assert "уже закрыт" in refused["human"] and " scan " in str(refused["next"]), refused
    code, anew = _do(refused["next"])
    assert code == 0 and anew["run_root"] != str(root), anew


@pytest.mark.slow
def test_a_review_under_the_label_of_the_writer_opens_under_another(tmp_path: Path) -> None:
    run = generator_run(tmp_path)
    for stage, value in zip(run["stages"], run["values"]):
        assert _api("prepare", run["root"], stage, "--model-id", "m-1", "--invocation-id", "gen-1")[0] == 0
        write_slot(run["root"], stage, {key: item for key, item in value.items() if key != "digest"})
        assert _api("submit", run["root"], stage)[0] == 0
    review = ("--model-id", "m-1", "--fresh-context", "yes", "--invocation-id")

    code, refused = _api("prepare", run["root"], "tc-reviewer:canonical", *review, "gen-1")

    assert (code, refused["code"]) == (2, "INDEPENDENCE_UNVERIFIED"), refused
    assert "--invocation-id" in refused["fix"], refused["fix"]
    code, opened = _api("prepare", run["root"], "tc-reviewer:canonical", *review, "reviewer-1")  # «отдельной сессией», под своим именем
    assert code == 0, opened


# the rows of the table of frequent refusals whose advice no probe had followed yet


def _again(run_root: Path, stage: str, value: object) -> tuple[int, dict]:
    """The mended answer, as the fix of a refused one says: into the slot and ``submit --transport-attempts 2``."""
    write_slot(run_root, stage, value)
    return _api("submit", run_root, stage, "--transport-attempts", "2")


@pytest.mark.slow
def test_a_fragment_with_a_broken_rule_is_mended_by_its_diagnostics(tmp_path: Path) -> None:
    run = generator_run(tmp_path)
    stage, value = run["stages"][0], {key: item for key, item in run["values"][0].items() if key != "digest"}
    assert _api("prepare", run["root"], stage)[0] == 0
    broken = copy.deepcopy(value)
    broken["source_to_canonical_mappings"][0]["canonical_requirement_ids"] = ["CREQ-NOWHERE-001"]
    write_slot(run["root"], stage, broken)

    code, refused = _api("submit", run["root"], stage)

    assert (code, refused["code"]) == (2, "BATCH_SEMANTIC_CONFLICT"), refused
    assert "--transport-attempts 2" in refused["fix"] and all(row["fix"] and row["path"] for row in refused["diagnostics"]), refused
    code, done = _again(run["root"], stage, value)
    assert code == 0, done


@pytest.mark.slow
def test_a_file_of_the_run_in_the_evidence_of_the_reviewer_is_left_out(tmp_path: Path) -> None:
    run = generated_run(tmp_path)
    assert open_review(run, "--model-id", "model-v1")[0] == 0
    candidate_file(run)
    good = json.loads(Path(write_review_answer(run, "ПРИНЯТО")).read_bytes())
    wrong = put_json(run["tmp"] / "wrong.json", {**good, "evidence": ["model-stage-artifacts/answer.json"]})

    code, refused = select_verdict(run, wrong)

    assert (code, refused["code"]) == (2, "REVIEWER_EVIDENCE_PATH_UNKNOWN"), refused
    assert "убери ключ" in refused["fix"], refused["fix"]  # the list is empty without the file of the run: no key
    code, done = select_verdict(run, put_json(run["tmp"] / "mended.json", good), "--transport-attempts", "2")
    assert code == 0, done


@pytest.mark.slow
def test_a_file_of_the_package_in_the_evidence_of_the_reviewer_is_left_out(tmp_path: Path) -> None:
    run = generated_run(tmp_path)
    assert open_review(run, "--model-id", "model-v1")[0] == 0
    candidate_file(run)
    role = str(Path(api.__file__).resolve().parents[1] / "skills" / "tc-reviewer" / "SKILL.md")  # the reviewer reads it, and it is no file of the project
    good = json.loads(Path(write_review_answer(run, "ПРИНЯТО")).read_bytes())

    code, refused = select_verdict(run, put_json(run["tmp"] / "wrong.json", {**good, "evidence": [role]}))

    assert (code, refused["code"]) == (2, "REVIEWER_EVIDENCE_PATH_UNKNOWN"), refused
    assert "самого пакета" in refused["fix"], refused["fix"]  # «a read file stays in the list» alone kept it there, and the review was lost
    code, done = select_verdict(run, put_json(run["tmp"] / "mended.json", good), "--transport-attempts", "2")
    assert code == 0, done


@pytest.mark.slow
def test_a_rework_of_a_wrong_shape_is_mended_and_given_once_more(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run, root = _prepared_rework(tmp_path, monkeypatch, capsys)
    good = _reworked(run)
    steps = good["test_cases"][0]["steps"]
    write_slot(root, REWORK, _reworked(run, steps=steps + steps))  # every step twice

    code, refused = _api("submit", root, REWORK)

    assert (code, refused["code"]) == (2, "REWORK_INVALID"), refused
    code, done = _again(root, REWORK, good)
    assert code == 0, done


@pytest.mark.slow
def test_reports_of_other_tests_go_after_the_whole_command_of_materialize(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, _attempt_id = _build_project(tmp_path)
    printed = _materialize(project, run_root, capsys)
    report = project / REPORT
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(_junit([("other.module.tests", "test_x")], suite=_word(printed)), encoding="utf-8")
    ingest = ("ingest", "--project", project, "--run", run_root.name)

    code, refused = _cli(run_pipeline, *ingest)

    assert (code, refused["code"]) == (2, "INGEST_REPORT_MISMATCH"), refused
    assert "запустите команду из materialize" in refused["fix"], refused["fix"]
    assert _human_run(project, printed).returncode == 0  # «целиком»: it writes its own report over the other one
    code, taken = _cli(run_pipeline, *ingest)
    assert taken["status"] == "ok", taken


@pytest.mark.slow
def test_a_close_cut_in_ingest_is_done_by_ingest_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import finalize_attempt

    project, run_root, _attempt_id = _build_project(tmp_path)
    printed = _materialize(project, run_root, capsys)
    assert _human_run(project, printed).returncode == 0
    ingest = ("ingest", "--project", project, "--run", run_root.name)

    def cut(*_args: object) -> None:
        raise OSError("cut")

    with monkeypatch.context() as patched:
        patched.setattr(finalize_attempt, "finalize_durable_execution_attempt", cut)
        code, refused = _cli(run_pipeline, *ingest)

    assert (code, refused["code"]) == (2, "FINALIZATION"), refused
    assert "повторите ingest" in refused["fix"], refused["fix"]
    code, taken = _cli(run_pipeline, *ingest)
    assert taken["status"] == "ok", taken


@pytest.mark.slow
def test_a_project_changed_after_scan_closes_the_run_and_a_new_one_is_not_blocked(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, _attempt_id = _build_project(tmp_path)
    source = next(path for path in sorted(project.rglob("*.py")) if ".pilot-runs" not in path.parts and ".venv" not in path.parts)
    before = source.read_bytes()
    source.write_bytes(before + b"\n# changed\n")
    materialize = ("materialize", "--project", project, "--run", run_root.name)

    code, refused = _cli(run_pipeline, *materialize)

    assert (code, refused["code"]) == (2, "BASELINE_DRIFT"), refused
    assert source.name in refused["message"] and "новый прогон" in refused["message"] and "--new-run" in refused["message"], refused["message"]
    source.write_bytes(before)
    assert _cli(run_pipeline, *materialize)[0] == 2  # putting the file back does not reopen the run: a new one is the whole way on
    _scan_not_blocked(run_root)


@pytest.mark.slow
def test_a_document_with_a_secret_word_in_its_name_is_taken_under_another(tmp_path: Path) -> None:
    project = python_project(tmp_path, runtime=False)
    document = project / "services" / "api" / "docs" / "feature.md"
    named = document.rename(document.with_name("token.md"))
    scan = ("scan", "--project", project, "--profile", "cases-only-v1", "--module", "services/api", "--docs")

    code, refused = _cli(run_pipeline, *scan, "services/api/docs/token.md")

    assert (code, refused["code"]) == (2, "TASK_DOC_OUTSIDE_CONTEXT"), refused
    assert "переименуйте" in refused["fix"], refused["fix"]
    named.rename(document)
    code, scanned = _cli(run_pipeline, *scan, "services/api/docs/feature.md")
    assert code == 0 and scanned["state"] == "marker", scanned
