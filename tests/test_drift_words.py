"""A file of the project changed after ``scan``: one code and one set of words, in ``status`` and in every command that refuses over it (v0.11, В14 step 2a)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.helpers import prepare_stage
from tests.helpers_mode_b import autotest_run, finish_project
from tests.helpers_project import CSV, csv_project, python_project
from tests.helpers_review import open_review
from tests.helpers_run import csv_scan, generated_run, shared_generator_run, stage_call as call, write_slot as put
from tests.test_advice_works import _do
from tests.test_one_command import _pipeline
from tools import run_pipeline

REVIEW = "tc-reviewer:canonical"
CLOSED_HUMAN = "Файлы проекта изменились после начала прогона, прогон закрыт. Начните новый."  # the lead's words (v0.11)


def _status(project: Path, root: Path) -> dict:
    return run_pipeline.status_result(project, root.name)


def _change(path: Path) -> bytes:
    kept = path.read_bytes()
    path.write_bytes(kept + b"# changed\n")
    return kept


def _evidence(project: Path) -> Path:
    return project / "src" / "evidence.py"  # the file of the context of the cases-only runs


def test_status_names_the_code_and_the_words_prepare_refuses_with(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    root, project = run["root"], run["project"]
    _change(_evidence(project))

    drift = _status(project, root)["drift"]
    code, refused = call(capsys, "prepare", root, run["stages"][0])

    assert (code, refused["code"], drift["code"]) == (2, "CONTEXT_DRIFTED", "CONTEXT_DRIFTED"), (refused, drift)
    assert refused["fix"] == drift["fix"] and refused["drift"] == drift, (refused, drift)


def test_the_command_of_a_drift_starts_the_new_run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project = python_project(tmp_path, runtime=False)
    code, scanned = _pipeline(capsys, "scan", "--project", project, "--profile", "cases-only-v1", "--module", "services/api", "--docs", "services/api/docs/feature.md")
    assert code == 0, scanned
    _change(project / "services" / "api" / "docs" / "feature.md")

    code, refused = call(capsys, "prepare", Path(scanned["run_root"]), "context-marker:baseline")

    assert (code, refused["code"]) == (2, "CONTEXT_DRIFTED"), refused
    code, new = _do(refused["drift"]["command"])
    assert code == 0 and new["run_id"] != scanned["run_id"], new


def test_an_abort_of_the_review_over_a_changed_file_says_the_drift(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = generated_run(tmp_path)
    root, project = run["run_root"], run["project"]
    assert open_review(run, "--model-id", "m1")[0] == 0
    capsys.readouterr()
    _change(_evidence(project))

    code, refused = call(capsys, "submit", root, REVIEW, "--abort", "REVIEW_UNUSABLE")

    assert (code, refused["code"]) == (2, "CONTEXT_DRIFTED"), refused
    assert refused["fix"] == _status(project, root)["drift"]["fix"], refused


def test_finish_over_a_changed_context_file_says_the_drift_not_a_missing_step(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    root, project = run["root"], run["project"]
    kept = _change(_evidence(project))

    code, refused = _pipeline(capsys, "finish", "--project", project, "--run", root.name)

    assert (code, refused["code"]) == (2, "CONTEXT_DRIFTED"), refused
    assert refused["fix"] == _status(project, root)["drift"]["fix"], refused
    _evidence(project).write_bytes(kept)  # the advice: put the file back and the run goes on
    assert call(capsys, "prepare", root, run["stages"][0])[0] == 0


def test_finish_of_mode_b_over_a_changed_file_says_the_code_of_materialize(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = autotest_run(tmp_path)
    (tmp_path / "late.txt").write_text("late\n", encoding="utf-8")

    code, refused = _pipeline(capsys, "finish", "--project", tmp_path, "--run", run["root"].name)

    drift = _status(tmp_path, run["root"])["drift"]
    assert (code, refused["code"], drift["code"]) == (2, "BASELINE_DRIFT", "BASELINE_DRIFT"), (refused, drift)
    assert refused["fix"] == drift["fix"], refused


def test_a_note_of_a_changed_file_leaves_finish_as_it_was(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    root, project = run["root"], run["project"]
    (project / "src" / "extra.py").write_text("extra = 3\n", encoding="utf-8")  # not a file of the context: the run goes on by the snapshot

    code, refused = _pipeline(capsys, "finish", "--project", project, "--run", root.name)

    assert (code, refused["code"]) == (2, "FINISH_FACT_UNDETERMINED"), refused


def test_materialize_over_a_changed_project_says_the_run_is_closed_and_names_the_report(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, root, _attempt, _values = finish_project(tmp_path)
    _change(next((project / "src").rglob("*.py")))

    code, refused = _pipeline(capsys, "materialize", "--project", project, "--run", root.name)

    assert (code, refused["code"], refused["human"]) == (2, "BASELINE_DRIFT", CLOSED_HUMAN), refused
    assert refused["fix"].startswith("прогон закрыт") and "--new-run" in refused["fix"], refused
    assert _do(refused["next"])[0] == 0  # the one command left: the report of the closed run


def _imported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:
    project = csv_project(tmp_path, CSV)
    _code, scan = csv_scan(project, monkeypatch)
    monkeypatch.undo()
    return project, Path(scan["run_root"]), project / "cases" / "zephyr.csv"


def test_a_deleted_csv_is_refused_with_the_code_and_the_words_of_the_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, root, source = _imported(tmp_path, monkeypatch)
    source.unlink()

    code, refused = prepare_stage(root, "context-marker:requirements")

    drift = _status(project, root)["drift"]
    assert (code, refused["code"], drift["code"]) == (2, "IMPORT_CSV_CHANGED", "IMPORT_CSV_CHANGED"), (refused, drift)
    assert refused["fix"] == drift["fix"], refused


def test_a_csv_put_back_lets_the_run_go_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _project, root, source = _imported(tmp_path, monkeypatch)
    kept = _change(source)

    code, refused = prepare_stage(root, "context-marker:requirements")

    assert (code, refused["code"]) == (2, "IMPORT_CSV_CHANGED"), refused
    assert "дальше не пойдёт" not in refused["human"] and "Верните его" in refused["human"], refused["human"]
    source.write_bytes(kept)
    assert prepare_stage(root, "context-marker:requirements")[0] == 0
