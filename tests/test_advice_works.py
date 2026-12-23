"""The advice of a refusal, taken literally: the refusal is met, the one thing it says is done, the refusal is gone — and nothing that was done is thrown away."""

from __future__ import annotations

import contextlib
import io
import json
import re
import shlex
from pathlib import Path

import pytest

from tests.helpers_project import python_project
from tests.helpers_review import candidate_file, open_review, review_events, select_verdict
from tests.helpers_run import generated_run, generator_run, paused_run, put_json, write_review_answer, write_slot
from tests.test_p4_ingest import _human_run, _materialize, _project as _build_project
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
def test_finish_after_materialize_sends_to_the_build_and_ingest_not_to_materialize_again(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, _attempt_id = _build_project(tmp_path)
    printed = _materialize(project, run_root, capsys)

    code, refused = _finish({"project": project, "run_root": run_root})

    assert (code, refused["code"]) == (2, "FINISH_FACT_UNDETERMINED"), refused
    (command,) = _commands(refused["fix"])
    assert " ingest " in command and "command_text" in refused["fix"], refused["fix"]  # the tests lie in the project: run them, then take the reports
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
