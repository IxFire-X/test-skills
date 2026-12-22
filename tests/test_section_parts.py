"""A marker in parts of a document taken by sections: a cite of the view is put to the file only in a new answer of the model.  A part and the merge made by code, and a recorded
answer read once more, stay as they were recorded — so a run that an earlier version began (it recorded the cites as the model wrote them) finishes after the update."""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from tests.helpers_run import api_with_capsys, crash_once, openspec_scan, published_plan_of, record_scope, submit_plan
from tests.test_section_place import DOC, LINES, SECTION, TEXT
from tools import context_marker_parts, pilot_state, requirement_lines
from tools.context_marker_merge import REQUIREMENTS_PLACEHOLDER

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "projects" / "python-pytest"
REQUIREMENTS, BASELINE = "context-marker:requirements", "context-marker:baseline"


def _project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> tuple[Path, Path]:
    """A scan of one section with sources over one context batch: the marker goes in parts."""
    project = tmp_path / "project"
    (project / "docs").mkdir(parents=True)
    (project / "src").mkdir()
    for name in ("pyproject.toml", ".skillsrc"):
        shutil.copy(FIXTURE / name, project / name)
    (project / DOC).write_bytes(TEXT.encode("utf-8"))
    for index in range(4):
        (project / "src" / f"part{index}.py").write_text(f"# part {index}\n" + "X = 1\n" * 16000, encoding="utf-8")
    root = Path(openspec_scan(project, monkeypatch, [f"{DOC}#{SECTION}"])["run_root"])
    capsys.readouterr()
    assert context_marker_parts.plan(root)["mode"] == "parts"
    return project, root


def _old(monkeypatch: pytest.MonkeyPatch) -> None:
    """An earlier version recorded every answer as the model wrote it."""
    monkeypatch.setattr(requirement_lines, "placed_answer", lambda _root, value: value)


def _answer(capsys: pytest.CaptureFixture[str], root: Path, stage: str, artifacts: dict[str, Any]) -> tuple[int, dict]:
    code, out = api_with_capsys(capsys, ["prepare", "--run-root", str(root), "--stage", stage])
    assert code == 0, out
    Path(out["result"]["answer_slot"]).write_text(json.dumps({"schema_version": "5.0.0", "stage": "context-marker", "warnings": [], "artifacts": artifacts}, ensure_ascii=False), encoding="utf-8")
    return api_with_capsys(capsys, ["submit", "--run-root", str(root), "--stage", stage])


def _requirements(capsys: pytest.CaptureFixture[str], project: Path, root: Path) -> None:
    """The answer of the requirements: the model cites the view of the section."""
    name = next((root / "doc-sections").glob("*.md")).name
    where = f"{root.relative_to(project).as_posix()}/doc-sections/{name}"
    lines = TEXT.splitlines()
    rows = [{"source_requirement_id": f"SREQ-{n:04d}", "display_order": n, "text": lines[at - 1], "provenance": [f"{where}:{at}"],
             "digest": "sha256:" + hashlib.sha256(lines[at - 1].encode("utf-8")).hexdigest()} for n, at in LINES.items()]
    code, out = _answer(capsys, root, REQUIREMENTS, {"analytics_documentation": {"requirements": rows}, "source_code_and_diff": {"sources": [REQUIREMENTS_PLACEHOLDER]}})
    assert code == 0, out


def _parts(root: Path) -> list[str]:
    """The parts after the answer of the requirements: its size is what groups the context batches."""
    return [part["stage"] for part in context_marker_parts.plan(root)["parts"] if part["stage"] != REQUIREMENTS]


def _answer_parts(capsys: pytest.CaptureFixture[str], root: Path) -> tuple[int, dict]:
    """Every part in order, to the first refusal; the answer of the last submit."""
    stages = _parts(root)
    assert stages
    for stage in stages:
        code, out = _answer(capsys, root, stage, {"source_code_and_diff": {"sources": ["src/part0.py — наблюдение"]}})
        if code != 0:
            break
    return code, out


def _cites(root: Path, stage: str) -> set[str]:
    attempt_id = str(pilot_state.derive_state(root)["attempts"][-1]["attempt_id"])
    digest = next(event["artifact_digest"] for event in pilot_state.derive_state(root)["events"] if event["event_type"] == "MODEL_RESPONSE_RECEIVED" and event.get("stage_instance_id") == stage)
    rows = pilot_state.read_model_stage_artifact(root, attempt_id, stage, digest)["artifact"]["artifacts"]["analytics_documentation"]["requirements"]
    return {mark.rpartition(":")[0] for row in rows for mark in row["provenance"]}


def _plan(capsys: pytest.CaptureFixture[str], root: Path) -> None:
    attempt_id = str(pilot_state.derive_state(root)["attempts"][-1]["attempt_id"])
    record_scope(root, attempt_id, excluded=[], reason=None, proceed=True)
    code, out = submit_plan(capsys, root)
    assert code == 0, out
    assert published_plan_of(root, attempt_id)["source_requirements"]


def test_a_new_answer_in_parts_is_recorded_with_the_cites_of_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project, root = _project(tmp_path, monkeypatch, capsys)
    _requirements(capsys, project, root)
    code, out = _answer_parts(capsys, root)
    assert code == 0 and "merged" in out["result"], out
    assert _cites(root, REQUIREMENTS) == _cites(root, BASELINE) == {DOC}


def test_a_part_after_requirements_an_earlier_version_recorded_goes_on_to_the_merge_and_the_plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project, root = _project(tmp_path, monkeypatch, capsys)
    with monkeypatch.context() as old:
        _old(old)
        _requirements(capsys, project, root)
    code, out = _answer_parts(capsys, root)
    assert code == 0 and "merged" in out["result"], out
    assert _cites(root, BASELINE) == _cites(root, REQUIREMENTS) != {DOC}  # as recorded: the readers put the view to its file
    _plan(capsys, root)


def test_a_merge_cut_after_the_parts_of_an_earlier_version_is_finished_by_the_repeat_of_submit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project, root = _project(tmp_path, monkeypatch, capsys)
    with monkeypatch.context() as old:
        _old(old)
        _requirements(capsys, project, root)
        crash_once(old, context_marker_parts, "merge_parts")
        assert _answer_parts(capsys, root)[0] != 0  # the last answer is recorded, the merge is not made
    code, out = api_with_capsys(capsys, ["submit", "--run-root", str(root), "--stage", _parts(root)[-1]])
    assert code == 0 and "merged" in out["result"], out
    _plan(capsys, root)


def test_a_recorded_answer_of_an_earlier_version_read_once_more_is_the_same_answer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project, root = _project(tmp_path, monkeypatch, capsys)
    with monkeypatch.context() as old:
        _old(old)
        _requirements(capsys, project, root)
    state = pilot_state.derive_state(root)
    response = next(event for event in state["events"] if event["event_type"] == "MODEL_RESPONSE_RECEIVED" and event.get("stage_instance_id") == REQUIREMENTS)
    published = pilot_state.publish_recorded_answer(root, str(state["attempts"][-1]["attempt_id"]), response)
    assert published["content_digest"] == response["artifact_digest"]
