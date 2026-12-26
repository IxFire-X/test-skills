"""A document taken by a section (``--docs file#Section``): the step that reads the documents reads the whole file beside the view of the section, so it does not ask the
analyst about what the next section says.  The requirements stay those of the section; a file the step cannot hold leaves the section alone, and the run says so."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tests.helpers_run import api_with_capsys, openspec_scan, published_plan_of, record_scope, submit_plan
from tests.test_section_place import DOC, LINES, SECTION, TEXT
from tests.test_task_docs_context import _write
from tools import pilot_state, step_limits, step_size
from tools.step_size import plan

READS_DOCUMENTS = ("context-marker:baseline", "context-marker:requirements")
NEIGHBOUR = TEXT.replace("LIST-1. Список отдаёт страницы по 20 записей.\n", "LIST-1. Список отдаёт страницы по 20 записей.\n" + "Про соседа.\n" * 2000)  # the section beside weighs the file down


def _scan(project: Path, monkeypatch: pytest.MonkeyPatch, *, text: str = NEIGHBOUR, parts: bool = False, budget: int | None = None) -> Path:
    """A scan of the section ``Вход`` of *text*; ``parts``: more context than one batch holds, the marker goes in parts; ``budget``: the input of a step."""
    _write(project, DOC, text)
    if budget is not None:
        _write(project, ".skillsrc", json.dumps({"project": {"name": "p", "language": "python"}, "limits": {"step_input_bytes": budget}}))
    if parts:
        monkeypatch.setattr(step_limits, "_SCAN_CONTEXT_BYTE_BUDGET", 4000)
        for index in range(4):
            _write(project, f"openspec/specs/a{index}/spec.md", "## Requirements\n### Requirement: R\nText.\n#### Scenario: S\n- WHEN a\n- THEN b\n" + "x " * 1500)
    return Path(openspec_scan(project, monkeypatch, [f"{DOC}#{SECTION}"])["run_root"])


def _prepared(capsys: pytest.CaptureFixture[str], root: Path, stage: str) -> tuple[dict[str, Any], list[Path]]:
    """``read`` of the answer of ``prepare`` and the files of its list."""
    capsys.readouterr()
    code, out = api_with_capsys(capsys, ["prepare", "--run-root", str(root), "--stage", stage])
    assert code == 0, out
    read = out["result"]["read"]
    return read, [Path(row["path"]) for row in json.loads(Path(read["list_path"]).read_text(encoding="utf-8"))["files"]]


def _view(root: Path) -> Path:
    return next((root / "doc-sections").glob("*.md"))


@pytest.mark.parametrize("stage", READS_DOCUMENTS)
def test_the_marker_reads_the_whole_file_beside_the_view_of_the_section(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], stage: str) -> None:
    parts = stage.endswith("requirements")
    root = _scan(tmp_path, monkeypatch, text=TEXT, parts=parts)
    read, files = _prepared(capsys, root, stage)
    assert files.index(tmp_path / DOC) == files.index(_view(root)) + 1
    assert "note" not in read


def test_the_step_size_of_the_marker_counts_the_whole_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _scan(tmp_path, monkeypatch)
    read, _files = _prepared(capsys, root, "context-marker:baseline")
    size = (tmp_path / DOC).stat().st_size
    assert read["bytes"] > size  # the answer of prepare
    assert tmp_path / DOC in step_size.journal_files(tmp_path, root.name, "context-marker", None)  # the journal before the call
    assert plan(root)["parts"][0]["bytes"]["requirements"] > size  # the step as status and the parts plan it


def test_a_file_the_step_cannot_hold_stays_the_section_and_is_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _scan(tmp_path, monkeypatch, budget=55_000)  # the file of some 46 KB alone would fit; with the role, the inventory and the view it does not
    size = (tmp_path / DOC).stat().st_size
    read, files = _prepared(capsys, root, "context-marker:baseline")
    assert _view(root) in files and tmp_path / DOC not in files
    assert read["note"] == (f"Документ {DOC} целиком ({round(size / 1024)} КБ) в шаг разметки не помещается: она читает только названный раздел "
                            "и может спросить о том, что написано в соседнем.")


def _marked(capsys: pytest.CaptureFixture[str], root: Path, marks: list[str], first: int | None = None) -> tuple[int, dict]:
    """The marker of the section: requirement N cites ``marks[N]``; *first* — the line whose words the first one has, where they are not of its own."""
    lines = TEXT.splitlines()
    rows = [{"source_requirement_id": f"SREQ-{n:04d}", "display_order": n, "text": lines[(first if first and n == 1 else at) - 1], "provenance": [mark], "digest": "sha256:" + "0" * 64}
            for (n, at), mark in zip(LINES.items(), marks)]
    _prepared(capsys, root, "context-marker:baseline")
    (root / "incoming" / "context-marker-baseline.json").write_text(json.dumps({"schema_version": "5.0.0", "stage": "context-marker", "warnings": [], "artifacts": {
        "analytics_documentation": {"requirements": rows}, "source_code_and_diff": {"sources": ["(none) — no authorized source files"]}}}, ensure_ascii=False), encoding="utf-8")
    return api_with_capsys(capsys, ["submit", "--run-root", str(root), "--stage", "context-marker:baseline"])


def _view_of(root: Path) -> str:
    return _view(root).relative_to(root.parents[1]).as_posix()


@pytest.mark.parametrize("cited", ["view", "view with backslashes", "file with backslashes"])
def test_a_view_cite_is_recorded_as_the_cite_of_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], cited: str) -> None:
    root = _scan(tmp_path, monkeypatch, text=TEXT)
    path = DOC if cited.startswith("file") else _view_of(root)
    code, out = _marked(capsys, root, [f"{path.replace('/', chr(92)) if cited.endswith('backslashes') else path}:{at}" for at in LINES.values()])
    assert code == 0, out
    attempt_id = str(pilot_state.derive_state(root)["attempts"][-1]["attempt_id"])
    recorded = pilot_state.read_model_stage_artifact(root, attempt_id, "context-marker:baseline", out["result"]["content_digest"])["artifact"]
    want = [[f"{DOC}:{at}"] for at in LINES.values()]
    assert [row["provenance"] for row in recorded["artifacts"]["analytics_documentation"]["requirements"]] == want
    assert "doc-sections" not in json.dumps(recorded)
    record_scope(root, attempt_id, excluded=[], reason=None, proceed=True)
    assert submit_plan(capsys, root)[0] == 0
    taken = [row["provenance"] for row in published_plan_of(root, attempt_id)["source_requirements"]]  # the set takes its rows from the plan (line 10 holds TBD: not among them)
    assert taken == [want[0], want[2]]


@pytest.mark.parametrize("cited", ["view", "file with backslashes"])
def test_a_line_outside_the_section_cited_by_the_view_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], cited: str) -> None:
    root = _scan(tmp_path, monkeypatch, text=TEXT)
    path = _view_of(root) if cited == "view" else DOC.replace("/", chr(92))
    code, out = _marked(capsys, root, [f"{path}:5", f"{DOC}:10", f"{DOC}:11"], first=5)  # line 5 is of the section beside, its words too
    assert code == 2 and out["code"] == "CONTEXT_MARKER_REQUIREMENT_OUTSIDE_SECTION", out


def test_a_requirement_of_the_section_with_a_number_of_the_section_beside_gets_its_own_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _scan(tmp_path, monkeypatch, text=TEXT)
    code, out = _marked(capsys, root, [f"{DOC}:5", f"{DOC}:10", f"{DOC}:11"])
    assert code == 0, out
    attempt_id = str(pilot_state.derive_state(root)["attempts"][-1]["attempt_id"])
    recorded = pilot_state.read_model_stage_artifact(root, attempt_id, "context-marker:baseline", out["result"]["content_digest"])["artifact"]
    assert recorded["artifacts"]["analytics_documentation"]["requirements"][0]["provenance"] == [f"{DOC}:{LINES[1]}"]


def test_an_answer_of_a_wrong_shape_is_refused_as_before(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _scan(tmp_path, monkeypatch, text=TEXT)
    _prepared(capsys, root, "context-marker:baseline")
    answer = {"schema_version": "5.0.0", "stage": "context-marker", "warnings": [], "artifacts": {"analytics_documentation": {"requirements": ["a row that is no object"]}, "source_code_and_diff": {"sources": ["x"]}}}
    (root / "incoming" / "context-marker-baseline.json").write_text(json.dumps(answer), encoding="utf-8")
    code, out = api_with_capsys(capsys, ["submit", "--run-root", str(root), "--stage", "context-marker:baseline"])
    assert code == 2 and out["code"] == "MODEL_STAGE_ARTIFACT_INVALID", out  # the translation takes what is a row and leaves the rest to the schema


def test_the_orchestrator_passes_the_note_of_the_file_left_out_to_the_human() -> None:
    skill = (Path(__file__).resolve().parents[1] / "skills" / "orchestrate" / "SKILL.md").read_text(encoding="utf-8")
    step = skill[skill.index("1. **Marking.**"):skill.index("Parts by subagents")]
    assert "A `read.note` in the answer of `prepare` — pass it to the human word for word." in step


def test_a_code_part_of_the_marker_reads_no_document(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _scan(tmp_path, monkeypatch, text=TEXT, parts=True)
    _prepared(capsys, root, "context-marker:requirements")
    line = TEXT.splitlines()[8]
    answer = {"schema_version": "5.0.0", "stage": "context-marker", "warnings": [], "artifacts": {
        "analytics_documentation": {"requirements": [{"source_requirement_id": "SREQ-0001", "display_order": 1, "text": line, "provenance": [f"{DOC}:9"], "digest": "sha256:" + "0" * 64}]},
        "source_code_and_diff": {"sources": ["(none) — no authorized source files"]}}}
    (root / "incoming" / "context-marker-requirements.json").write_text(json.dumps(answer, ensure_ascii=False), encoding="utf-8")
    code, out = api_with_capsys(capsys, ["submit", "--run-root", str(root), "--stage", "context-marker:requirements"])
    assert code == 0, out
    _read, files = _prepared(capsys, root, "context-marker:batch-001")
    assert tmp_path / DOC not in files and not any(path.parent.name == "doc-sections" for path in files)
