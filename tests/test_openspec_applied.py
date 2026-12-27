"""q8: a change of OpenSpec that the specification already has written is no stop; a real difference stops the scan before any run, with its own fix."""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from tests.helpers import literal_start
from tests.test_openspec_selection import _entries, _scan
from tests.test_task_docs_context import _write
from tools import api, ready, run_pipeline, stage_steps
from tools.build_context import RequirementConflict, build_context, openspec_applied
from tools.carry import requirement_blocks
from tools.fixes import OPENSPEC_REASONS, REASONS, fix_for, human_for

BASE, DELTA, DOCS = "openspec/specs/owners/spec.md", "openspec/changes/add-search/specs/owners/spec.md", ["openspec/specs/owners/spec.md", "openspec/changes/add-search"]
CREATE = "### Requirement: Create\nCreate an owner.\n#### Scenario: Ok\n- WHEN saved\n- THEN stored\n"
SEARCH = "### Requirement: Search\nFind an owner.\n#### Scenario: Ok\n- WHEN typed\n- THEN listed\n"
ADD, MODIFY, REMOVE = "## ADDED Requirements\n", "## MODIFIED Requirements\n", "## REMOVED Requirements\n### Requirement: Search\n"
RENAME = "## RENAMED Requirements\n- FROM: `### Requirement: Lookup`\n- TO: `### Requirement: Search`\n"
CONFLICT = "OPENSPEC_SOURCE_CONFLICT"


def _project(tmp_path: Path, spec: str, delta: str) -> Path:
    project = tmp_path / "project"
    _write(project, BASE, "## Requirements\n" + spec)
    _write(project, DELTA, delta)
    return project


def _applied(project: Path) -> dict[str, int]:
    return openspec_applied(_entries(project, [BASE, DELTA]))[0]


def test_an_added_requirement_the_specification_already_has_is_taken_from_the_change(tmp_path: Path) -> None:
    project = _project(tmp_path, CREATE + SEARCH, ADD + SEARCH)
    rows = build_context(project, docs_snapshot=_entries(project, [BASE, DELTA]))["artifacts"]["analytics_documentation"]["requirements"]
    [search] = [row for row in rows if "Find an owner" in row["text"]]
    assert len(rows) == 2 and any(DELTA in mark for mark in search["provenance"])


def test_the_same_text_with_other_line_ends_spaces_and_breaks_is_the_same(tmp_path: Path) -> None:
    delta = ADD + "### Requirement: Search\r\nFind  an\r\n owner.   \r\n#### Scenario: Ok\r\n- WHEN typed\r\n\r\n- THEN listed\r\n"
    assert _applied(_project(tmp_path, CREATE + SEARCH, delta)) == {"add-search": 1}


def test_a_modified_requirement_that_already_has_the_new_text_is_counted(tmp_path: Path) -> None:
    assert _applied(_project(tmp_path, CREATE + SEARCH, MODIFY + SEARCH)) == {"add-search": 1}


def test_a_removed_name_the_specification_lacks_is_not_counted_as_written(tmp_path: Path) -> None:
    assert _applied(_project(tmp_path, CREATE, REMOVE)) == {}


def test_a_renamed_requirement_the_specification_already_has_under_the_new_name_is_counted(tmp_path: Path) -> None:
    assert _applied(_project(tmp_path, CREATE + SEARCH, RENAME)) == {"add-search": 1}


def test_a_requirement_the_change_really_adds_is_not_counted(tmp_path: Path) -> None:
    assert _applied(_project(tmp_path, CREATE, ADD + SEARCH)) == {}


OTHER = SEARCH.replace("Find an owner.", "Find an owner by name.")


@pytest.mark.parametrize(("spec", "delta", "said", "phrase"), [
    (CREATE + SEARCH, ADD + OTHER, "ADDED has another text", "Требование из раздела ADDED"),
    (CREATE, MODIFY + SEARCH, "MODIFIED is not in the baseline", "Изменение правит требование"),
    (CREATE, RENAME, "rename does not match baseline", "Переименование в изменении"),
    (CREATE, ADD + SEARCH + SEARCH, "repeats a requirement", "В файле изменения или спецификации"),
], ids=["added-other-text", "modified-absent", "rename-neither", "repeated"])
def test_a_real_difference_stops_the_scan_before_any_run_with_its_phrase(tmp_path: Path, capsys: pytest.CaptureFixture[str], spec: str, delta: str, said: str, phrase: str) -> None:
    project = _project(tmp_path, spec, delta)
    assert run_pipeline.main(["scan", "--project", str(project), "--docs", DOCS[0], "--docs", DOCS[1], "--profile", "cases-only-v1"]) == 2
    stop = json.JSONDecoder().raw_decode(capsys.readouterr().out)[0]
    assert stop["reason"] == CONFLICT and said in stop["detail"] and stop["human"].startswith(phrase), stop
    assert "run_id" not in stop and "attempt_id" not in stop and not (project / ".pilot-runs").exists() and stop["fix"] != fix_for(CONFLICT)  # the plan refuses: no run, no attempt, the model was not asked


def _said(project: Path) -> str:
    with pytest.raises(RequirementConflict) as stop:
        _applied(project)
    return str(stop.value)


def _named(*names: str) -> str:
    return "".join(f"### Requirement: {name}\nText.\n#### Scenario: Ok\n- WHEN a\n- THEN b\n" for name in names)


NEAR = "ближайшие имена в spec.md области: "


def test_an_added_text_that_differs_names_the_place_in_the_specification_too(tmp_path: Path) -> None:
    said = _said(_project(tmp_path, _named("Search"), ADD + OTHER))
    assert said.startswith("ADDED has another text in the baseline: ") and f"{DELTA}:2" in said and f"; в spec.md: {BASE}:2" in said


def test_a_modified_name_the_specification_lacks_names_the_three_nearest(tmp_path: Path) -> None:
    spec = _named("Search owners", "Search owner list", "Search owner by name", "Search owner by city", "Visits")
    near = _said(_project(tmp_path, spec, MODIFY + _named("Search owner"))).split(NEAR)[1].split(", ")
    assert len(near) == 3 and "Search owners (openspec/specs/owners/spec.md:2)" in near and not any(item.startswith("Visits") for item in near)


def test_a_rename_that_fits_nothing_names_the_nearest_old_name(tmp_path: Path) -> None:
    assert NEAR + "Lookups" in _said(_project(tmp_path, _named("Lookups", "Create"), RENAME))


def test_a_name_with_nothing_near_it_adds_no_names(tmp_path: Path) -> None:
    assert NEAR not in _said(_project(tmp_path, _named("Create"), MODIFY + SEARCH))


def test_a_removed_name_the_specification_lacks_gets_a_line_with_the_place_and_the_nearest_names(tmp_path: Path) -> None:
    project = _project(tmp_path, _named("Search owners"), REMOVE)  # REMOVE names Search: gone already, or a name that does not match
    [line] = openspec_applied(_entries(project, [BASE, DELTA]))[1]
    assert line.startswith(f"{DELTA}:2 — REMOVED: требования Search в spec.md области нет") and NEAR + "Search owners" in line


def test_the_line_of_a_removed_name_is_one_warning_of_the_marker(tmp_path: Path) -> None:
    project = _project(tmp_path, _named("Search owners"), REMOVE)
    warnings = build_context(project, docs_snapshot=_entries(project, [BASE, DELTA]))["warnings"]
    assert len([warning for warning in warnings if " — REMOVED: " in warning]) == 1


def test_the_scan_names_the_requirements_already_written_in_one_line_per_change(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    warnings = _scan(_project(tmp_path, CREATE + SEARCH, ADD + SEARCH), monkeypatch, DOCS)["warnings"]
    [line] = [warning for warning in warnings if "уже вписано" in warning]
    assert "add-search" in line and "1" in line and "Find an owner" not in line


def test_a_refusal_of_the_composition_carries_the_fix_of_its_cause_and_its_phrase(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    def refuse(*_args, **_kwargs):
        raise RequirementConflict(CONFLICT, "any words: x/spec.md:3 — Search", "modified-missing")  # the fix is of the key, whatever the message says

    monkeypatch.setattr(stage_steps, "prepare", refuse)
    assert api.main(["prepare", "--run-root", "x", "--stage", "tc-generator:b1"]) == 2
    out = json.loads(capsys.readouterr().out)
    assert out["fix"] == fix_for(CONFLICT, "modified-missing") != fix_for(CONFLICT) and out["human"] == human_for(CONFLICT, "modified-missing")


def test_ready_says_the_phrase_first_and_the_old_text_in_brackets(tmp_path: Path) -> None:
    report = ready.check(_project(tmp_path, CREATE + SEARCH, ADD + OTHER), DOCS, "cases-only-v1", None)
    [row] = [row for row in report["checks"] if row["id"] == "context:openspec"]
    assert row["level"] == "STOP" and row["message"].startswith("Требование из раздела ADDED") and f"({CONFLICT}: ADDED has another text" in row["message"], row


def test_every_cause_of_the_table_is_named_by_a_raise_site_of_the_package() -> None:
    tools = Path(__file__).resolve().parents[1] / "tools"
    others = "\n".join(path.read_text(encoding="utf-8") for path in tools.glob("*.py") if path.name != "fixes.py")
    assert [cause for cause, _fix, _human in OPENSPEC_REASONS if f'"{cause}"' not in others] == []


def test_every_cause_of_the_composition_has_a_fix_of_its_own() -> None:
    composition = (Path(__file__).resolve().parents[1] / "tools" / "build_context.py").read_text(encoding="utf-8")
    fixes = [fix for cause, fix, _human in OPENSPEC_REASONS if f'"{cause}")' in composition]
    assert len(fixes) > 8 and all(fixes) and len(set(fixes)) == len(fixes)


def test_a_raise_of_a_code_with_several_causes_names_its_cause_or_brings_its_own_fix() -> None:
    """A site that forgets the cause answers the general fix of its code without a word: only the ones listed here are meant to.  The code of the coordinates and the one of an earlier run
    have a cause for one thing alone, a file of the run that is spoilt and a project that was moved: the reader of the files names it, the other refusals say the general fix as before."""
    cause_at, fix_at = {"RequirementConflict": 2, "CasesImportError": 2, "ZephyrCsvError": 2, "HostStop": 3}, {"HostStop": 2}  # their places among the arguments
    seen, general = 0, []
    for path in sorted((Path(__file__).resolve().parents[1] / "tools").glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and node.args and literal_start(node.args[0]).split(":", 1)[0] in REASONS):
                continue
            seen += 1
            func = getattr(node.func, "id", getattr(node.func, "attr", ""))
            if func == "_process_row":  # a row of the execution evidence that carries the code, not a refusal of it
                continue
            keywords = {item.arg for item in node.keywords}
            named = "cause" in keywords or len(node.args) > cause_at.get(func, len(node.args))
            own = "fix" in keywords or len(node.args) > fix_at.get(func, len(node.args)) or "; fix: " in ast.unparse(node)
            if not (named or own):
                general.append((path.name, literal_start(node.args[1]) if len(node.args) > 1 else ""))
    one_cause = [(name, start) for name, start in general if name in ("exec_commands.py", "open_runs.py", "model_inputs.py", "reuse_evidence.py")]
    assert seen > 20 and [row for row in general if row not in one_cause] == [("build_context.py", "no requirement of the change applies: "), ("cases_import.py", ""), ("run_scan.py", "")], general
    assert len(one_cause) == 8, one_cause  # a new one: does its refusal come from a file of the run?  (the two of an earlier run are made in ``ReuseSourceInvalid.of``)


def test_a_nearest_name_carries_its_place_in_the_specification(tmp_path: Path) -> None:  # S3 of 27.11, the text of п. 16
    said = _said(_project(tmp_path, _named("Create", "Search owners"), MODIFY + _named("Search owner")))
    assert said.endswith(NEAR + f"Search owners ({BASE}:7)"), said


def _verbatim(project: Path, rows: list[dict]) -> dict[str, bool]:
    found = requirement_blocks(rows, {path: (project / path).read_bytes() for path in (BASE, DELTA)})["requirements"]
    return {row["text"].splitlines()[0].removeprefix("### Requirement: "): one["verbatim"] for row, one in zip(rows, found)}


def test_a_renamed_requirement_stands_in_the_specification_under_its_old_name(tmp_path: Path) -> None:
    """The code writes the new name into the heading and then found it on no line: an edit of another requirement had every case written anew."""
    project = _project(tmp_path, CREATE + SEARCH.replace("Search", "Lookup"), RENAME)
    rows = build_context(project, docs_snapshot=_entries(project, [BASE, DELTA]))["artifacts"]["analytics_documentation"]["requirements"]
    assert _verbatim(project, rows) == {"Create": True, "Search": True}
    retold = [{**row, "text": row["text"].replace("Find an owner.", "Look an owner up.")} for row in rows]
    assert _verbatim(project, retold)["Search"] is False  # the words of the body are still held by the specification
    (project / DELTA).write_text(ADD + SEARCH.replace("Search", "Other"), encoding="utf-8")
    assert _verbatim(project, rows)["Search"] is False  # and a rename no delta holds is none


@pytest.mark.parametrize("base", [True, False], ids=["change-only", "base-named"])
def test_a_modified_under_the_name_before_the_rename_says_so(base: bool) -> None:
    from tests.test_openspec_change_only import _entry

    entries = [_entry(BASE, "## Requirements\n" + CREATE + SEARCH.replace("Search", "Lookup"), **({"base": True} if base else {})),
               _entry(DELTA, RENAME + MODIFY + SEARCH.replace("Search", "Lookup").replace("Find", "Seek"))]
    if base:
        [said] = [line for line in openspec_applied(entries)[1] if line.startswith("Не применено:")]
    else:
        with pytest.raises(RequirementConflict) as stop:
            openspec_applied(entries)
        assert stop.value.cause == "modified-renamed"
        said = str(stop.value)
    assert "переименовало требование в «Search»" in said and "нет требования с таким именем" not in said
