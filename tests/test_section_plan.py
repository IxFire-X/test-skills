"""A document taken by sections: the marker records a cite of the view as the cite of its file, and what the plan decides of a requirement — the cut of a mark of the line, the files the
generator reads, the lines a carried case rests on — reads a cite of a view as the cite of its file, as the stop and the page do (a run of an earlier version keeps its view cites)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.helpers_run import api_with_capsys, published_plan_of, record_scope, submit_plan
from tests.test_carry import _carried, _resting
from tests.test_section_place import DOC, VIEW, VIEWS, _run
from tools import carry, pilot_state, requirement_lines, scope_pause


def _plan(project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], *, view: bool) -> tuple[Path, str, dict[str, Any]]:
    """The run of the section cited by the view or by the file, the human letting it go on, the plan published."""
    root = _run(project, monkeypatch, capsys, view=view, worded=True)  # the line of the requirement 2 holds TBD, its words do not
    attempt_id = str(pilot_state.derive_state(root)["attempts"][-1]["attempt_id"])
    record_scope(root, attempt_id, excluded=[], reason=None, proceed=True)
    code, out = submit_plan(capsys, root)
    assert code == 0, out
    return root, attempt_id, published_plan_of(root, attempt_id)


def _pair(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> tuple[dict[str, Any], dict[str, Any]]:
    return _plan(tmp_path / "file", monkeypatch, capsys, view=False)[2], _plan(tmp_path / "view", monkeypatch, capsys, view=True)[2]


def test_a_view_cite_leaves_out_of_the_plan_the_requirement_a_file_cite_leaves_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    by_file, by_view = _pair(tmp_path, monkeypatch, capsys)
    assert by_file["out_of_scope"] == [{"source_requirement_id": "SREQ-0002", "reason": scope_pause.UNCLEAR_REASON}]
    assert by_view["out_of_scope"] == by_file["out_of_scope"]


def test_a_view_cite_gives_the_generator_the_files_a_file_cite_gives(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    by_file, by_view = _pair(tmp_path, monkeypatch, capsys)
    assert DOC in by_file["context_files"]
    assert by_view["context_files"] == by_file["context_files"]


def test_the_rows_of_the_plan_name_the_file_of_a_view_cite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    by_file, by_view = _pair(tmp_path, monkeypatch, capsys)
    for plan in (by_file, by_view):  # the marker records the cite of the file, so the set the plan feeds holds no path of the run
        assert {row["provenance"][0].rpartition(":")[0] for row in plan["source_requirements"]} == {DOC}


def test_a_plan_of_a_run_of_0_10_0_is_read_as_it_stood(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    with monkeypatch.context() as old:
        old.setattr(requirement_lines, "placed_answer", lambda _root, value, *_rest: value)  # 0.10.0 recorded the answer as the model wrote it
        root = _run(tmp_path, monkeypatch, capsys, view=True, worded=True)
    attempt_id = str(pilot_state.derive_state(root)["attempts"][-1]["attempt_id"])
    record_scope(root, attempt_id, excluded=[], reason=None, proceed=True)
    with monkeypatch.context() as old:
        old.setattr(requirement_lines, "run_views", lambda _root: {})  # the plan as 0.10.0 built it: the cites of the answer as they stand
        assert submit_plan(capsys, root)[0] == 0
    plan = published_plan_of(root, attempt_id)
    assert "out_of_scope" not in plan
    scope_pause.check_plan(root, attempt_id, plan)  # the requirement the code would cut now was not cut then: no refusal
    code, out = api_with_capsys(capsys, ["prepare", "--run-root", str(root), "--stage", "plan"])
    assert code == 0 and out["result"]["answered"] is True


def test_the_requirements_of_a_view_stand_on_the_lines_of_their_file_in_the_estimate_of_the_plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import build_context

    asked: list[Any] = []
    real = build_context.large_document
    monkeypatch.setattr(build_context, "large_document", lambda *args, **kwargs: asked.append(args[7] if len(args) > 7 else kwargs.get("requirement_lines")) or real(*args, **kwargs))
    _plan(tmp_path, monkeypatch, capsys, view=True)  # the scan asks for the estimate too, without the lines of the marker: the plan is the last to ask
    assert asked[-1] == {DOC: [9, 10, 11]}


# ---- the lines a carried case rests on ----------------------------------------------------------------------------------------------------

FOREIGN = ".pilot-runs/other/doc-sections/fedcba9876543210.md"


def _after_edit(source: dict[str, Any], views: Any) -> dict[str, Any]:
    """The plan of a carry where the third requirement (lines 5-6) was edited."""
    rows = [{**row, "text": row["text"] + " иначе"} if row["source_requirement_id"] == "SREQ-0003" else row for row in source["source_requirements"]]
    return carry.carry_plan(source, rows, views=views)


def test_a_case_that_rests_on_a_line_of_the_file_is_written_again_where_the_requirement_cites_the_view() -> None:
    source = _resting(types=f"{DOC}:5 — x", doc=VIEW)  # the requirements cite the view the model read, the type the file
    assert _carried(_after_edit(source, (VIEWS, VIEWS))) == ["TC-2", "TC-4", "TC-5"]


def test_a_case_that_rests_on_a_line_of_the_view_is_written_again_where_the_requirement_cites_the_file() -> None:
    source = _resting(types=f"{VIEW}:5 — x", doc=DOC)
    assert _carried(_after_edit(source, (VIEWS, VIEWS))) == ["TC-2", "TC-4", "TC-5"]


def test_a_mark_of_a_view_of_no_run_of_the_source_is_no_place() -> None:
    places = carry._lean_places(_resting(doc=DOC), VIEWS)
    assert places([f"{FOREIGN}:5"]) == set() and places([f"{VIEW}:5", f"{FOREIGN}:9"]) == {"SREQ-0003"}


def test_the_marks_are_read_as_before_where_the_run_took_no_section() -> None:
    assert _carried(_after_edit(_resting(types=f"{DOC}:5 — x", doc=DOC), None)) == ["TC-2", "TC-4", "TC-5"]
    assert carry._lean_places(_resting(doc=DOC))([f"{DOC}:5"]) == {"SREQ-0003"}


def test_the_plan_of_a_carry_asks_for_the_documents_of_the_affected_requirements_by_the_views_of_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import batch_assembly

    rows = [{"source_requirement_id": f"SREQ-{n:04}", "display_order": n, "text": f"т{n}", "provenance": [f"{VIEW}:{n}"], "digest": "sha256:" + "0" * 64} for n in (1, 2)]
    asked: list[Any] = []

    class Stop(Exception):
        pass

    def spy(*args: Any, **kwargs: Any) -> Any:
        asked.append(kwargs.get("views"))
        raise Stop

    monkeypatch.setattr(batch_assembly, "plan_batches_for_project", spy)
    build = carry._plan_builder({"choice": {"affected": ["SREQ-0001"]}}, [])
    with pytest.raises(Stop):
        build(rows, {"header_digest": "sha256:" + "1" * 64, "context_receipt_digest": "sha256:" + "2" * 64}, Path("."), [], [], None, None, [], views=VIEWS)
    assert asked == [VIEWS]
