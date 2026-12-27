"""One command after an answer and after a refusal: ``next`` is a line run here as it is printed, and where there is none the person is told the one thing to do."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from tests.helpers_mode_b import autotest_run, run_generator
from tests.helpers_project import python_project
from tests.helpers_review import candidate_file, open_review, select_verdict, verdict_file
from tests.helpers_run import generated_run, shared_generator_run, stage_call as call, write_review_answer, write_slot as put
from tests.test_advice_works import _do
from tests.test_p4_ingest import _project as _build_project
from tools import run_pipeline

REVIEW = "tc-reviewer:canonical"


def _command(verb: str, root: Path, stage: str) -> str:
    return f'"{sys.executable}" -m tools.api {verb} --run-root "{root}" --stage "{stage}"' + (" --follow" if verb == "submit" else "")


def _pipeline(capsys: pytest.CaptureFixture[str], *argv: object) -> tuple[int, dict]:
    capsys.readouterr()
    code = run_pipeline.main([str(part) for part in argv])
    printed, decoder, found = capsys.readouterr().out, json.JSONDecoder(), None
    at = printed.find("{")
    while at >= 0:  # the last object a command prints is its answer
        found, end = decoder.raw_decode(printed, at)
        at = printed.find("{", end)
    return code, found


def test_a_refused_answer_names_its_retry(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    root, stage = run["root"], run["stages"][0]
    call(capsys, "prepare", root, stage)
    put(root, stage, {"status": "COMPLETE"})

    code, refused = call(capsys, "submit", root, stage)

    assert code == 2 and refused["next"] == _command("submit", root, stage) + " --transport-attempts 2", refused
    assert "answer_slot" in refused["next_command_add"], refused  # the file first: the same bytes would be refused again
    assert _do(refused["next"])[0] == 2  # run before the answer is mended: the same file is refused again and spends nothing
    put(root, stage, run["values"][0])
    assert _do(refused["next"])[0] == 0


def test_a_refused_review_names_its_retry_for_the_reviewer(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = generated_run(tmp_path)
    root = run["run_root"]
    assert open_review(run, "--model-id", "m1")[0] == 0
    put(root, REVIEW, {})

    code, refused = call(capsys, "submit", root, REVIEW)

    assert code == 2 and refused["next"] == _command("submit", root, REVIEW) + " --transport-attempts 2", refused
    assert "ревьюер" in refused["next_command_add"], refused  # the session of the writer does not mend the words of the reviewer
    candidate_file(run)
    put(root, REVIEW, json.loads(Path(write_review_answer(run, "ПРИНЯТО")).read_bytes()))
    assert _do(refused["next"])[0] == 0


def test_a_review_without_a_label_names_its_prepare_and_the_flags(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = generated_run(tmp_path)["run_root"]

    code, refused = call(capsys, "prepare", root, REVIEW, "--fresh-context", "yes")

    assert (code, refused["code"]) == (2, "REVIEW_INVOCATION_REQUIRED"), refused
    assert refused["next"] == _command("prepare", root, REVIEW), refused
    assert "--invocation-id" in refused["next_command_add"] and "--model-id" in refused["next_command_add"], refused
    assert "--fresh-context yes|no" in refused["next_command_add"], refused  # whether the session is fresh is the host's own statement
    code, opened = _do(refused["next"] + " --fresh-context yes --invocation-id reviewer-1 --model-id m1")
    assert code == 0, opened


def test_a_wrong_call_without_a_command_promises_none(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, refused = call(capsys, "prepare", tmp_path / "no-such-run", REVIEW)

    assert (code, refused["family"], refused["next"]) == (2, "FOLLOW_NEXT", None), refused
    assert "назвал" not in refused["human"], refused["human"]


def test_a_run_in_progress_names_the_status_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project = python_project(tmp_path, runtime=False)
    scan = ("scan", "--project", project, "--profile", "cases-only-v1", "--module", "services/api", "--docs", "services/api/docs/feature.md")
    code, first = _pipeline(capsys, *scan)
    assert code == 0, first

    code, again = _pipeline(capsys, *scan)

    assert (code, again["reason"]) == (2, "SCAN_RUN_IN_PROGRESS"), again
    assert isinstance(again["next"], str) and " status " in again["next"], again["next"]
    code, status = _do(again["next"])
    assert code == 0 and status["run_id"] == first["run_id"] and status["next_command"], status


def test_ingest_before_materialize_names_materialize(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, _attempt_id = _build_project(tmp_path)

    code, refused = _pipeline(capsys, "ingest", "--project", project, "--run", run_root.name)

    assert (code, refused["reason"]) == (2, "INGEST_WITHOUT_MATERIALIZE"), refused
    assert refused["next"] in refused["fix"], refused
    code, laid = _do(refused["next"])
    assert code == 0 and laid["stage"] == "materialize", laid


def test_materialize_before_the_review_names_the_review(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = autotest_run(tmp_path)
    assert run_generator(run)[0] == 0

    code, refused = _pipeline(capsys, "materialize", "--project", tmp_path, "--run", run["root"].name)

    assert (code, refused["reason"]) == (2, "EXECUTION_NOT_PREPARED"), refused
    assert refused["next"] == _command("prepare", run["root"], "autotest-reviewer:r1"), refused
    assert "--invocation-id" in refused["next_command_add"], refused
    code, opened = _do(refused["next"] + " --fresh-context yes --invocation-id autotest-reviewer-1 --model-id m1")
    assert code == 0, opened


def test_materialize_asks_the_person_to_run_the_tests(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, _attempt_id = _build_project(tmp_path)

    code, laid = _pipeline(capsys, "materialize", "--project", project, "--run", run_root.name)

    assert code == 0 and laid["ask"].startswith("Запустите именно эту команду") and " ingest " in laid["next"], laid  # the person runs the tests first


def _reported(tmp_path: Path, capsys: pytest.CaptureFixture[str], verdict: str = "ПРИНЯТО") -> tuple[Path, str, dict]:
    run = generated_run(tmp_path)
    assert open_review(run, "--model-id", "m1")[0] == 0
    assert select_verdict(run, verdict_file(run, verdict))[0] == 0
    project, run_id = run["project"], run["run_root"].name
    assert _pipeline(capsys, "finish", "--project", project, "--run", run_id)[1]["status"] == "ok"
    code, report = _pipeline(capsys, "report", "--project", project, "--run", run_id)
    assert code == 0, report
    return project, run_id, report


def test_after_the_report_the_person_opens_it_and_status_names_no_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_id, report = _reported(tmp_path, capsys)

    status = run_pipeline.status_result(project, run_id)

    assert report["report_md"] in report["ask"], report
    assert status["next"]["verb"] is None and "next_command" not in status and report["report_md"] in status["ask"], status
    assert status["waiting_for"] == "human", status


def test_a_run_whose_review_took_a_part_of_the_cases_is_not_said_to_be_done(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_id, report = _reported(tmp_path, capsys, "ТРЕБУЕТ ДОРАБОТКИ")

    status = run_pipeline.status_result(project, run_id)

    assert report["ask"] == status["ask"] and report["ask"].startswith(f"Набор принят частично: 1 из 2 кейсов. Отчёт: {report['report_md']}."), (report, status)
    assert "ПРИНЯТ ЧАСТИЧНО: 1 из 2" in Path(report["report_md"]).read_text(encoding="utf-8")


def test_a_report_older_than_the_run_is_written_again(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_id, report = _reported(tmp_path, capsys)
    old = os.stat(report["report_md"]).st_mtime - 100
    os.utime(report["report_md"], (old, old))

    status = run_pipeline.status_result(project, run_id)

    assert status["next"]["verb"] == "report" and "ask" not in status, status
    assert _do(status["next_command"])[0] == 0 and run_pipeline.status_result(project, run_id)["next"]["verb"] is None
