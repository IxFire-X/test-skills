"""os1: the files named in --docs select one OpenSpec change; the other live changes and the archive stay out of the model context
(not out of the inventory), the composition check is as strict as before, and two named changes stop the scan before any run exists."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from tests.test_task_docs_context import _context_paths, _write
from tests.helpers_project import BASE, ADD, DROP, ARCHIVE, PROPOSAL, SPEC, ADDED, REMOVED, openspec_project as _project
from tests.helpers_run import openspec_scan as _scan
from tests.helpers_project import openspec_entries as _entries
from tools import api, run_scan
from tools.build_context import build_context
from tools.pilot_state import read_run


NOTE = "docs/note.md"  # a plain document with no requirement in it, named beside the OpenSpec files


def _model_scan(project: Path, monkeypatch: pytest.MonkeyPatch, docs: list[str]) -> dict:
    """A scan whose marker the model answers: a run of OpenSpec files alone is answered by code (q11), a mixed one is not — the check of its rows is what the tests below are about."""
    _write(project, NOTE, "A note about the owners page.\n")
    return _scan(project, monkeypatch, [*docs, NOTE])


def _answer(project: Path, scan: dict, rows_of: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, dict]:
    """The marker step by its public commands, the answer being the requirements of ``rows_of`` composed by ``build_context``."""
    run_root = str(scan["run_root"])
    assert api.main(["prepare", "--run-root", run_root, "--stage", "context-marker:baseline"]) == 0
    slot = Path(json.loads(capsys.readouterr().out)["result"]["answer_slot"])
    rows = build_context(project, docs_snapshot=_entries(project, rows_of))["artifacts"]["analytics_documentation"]["requirements"]
    slot.write_text(json.dumps({"schema_version": "5.0.0", "stage": "context-marker", "warnings": [],
                                "artifacts": {"analytics_documentation": {"requirements": rows}, "source_code_and_diff": {"sources": [BASE + " — spec"]}}}), encoding="utf-8")
    code = api.main(["submit", "--run-root", run_root, "--stage", "context-marker:baseline"])
    return code, json.loads(capsys.readouterr().out)


def test_the_whole_specification_is_accepted_beside_live_changes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path)
    scan = _model_scan(project, monkeypatch, [BASE])
    code, out = _answer(project, scan, [BASE], capsys)
    assert code == 0, out


def test_a_selected_change_is_accepted_beside_another_live_change(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path)
    scan = _model_scan(project, monkeypatch, [BASE, ADD])
    code, out = _answer(project, scan, [BASE, ADD], capsys)
    assert code == 0, out


def test_the_other_changes_and_the_archive_leave_the_context_but_not_the_inventory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scan = _scan(_project(tmp_path), monkeypatch, [BASE, ADD])
    context = _context_paths(scan)
    assert {BASE, ADD, PROPOSAL} <= context  # the selected change keeps its proposal as context
    assert not {DROP, ARCHIVE, "openspec/changes/drop-fax/proposal.md"} & context
    inventory = json.loads(next((Path(scan["run_root"]) / "inventories").glob("*.json")).read_text(encoding="utf-8"))
    assert {DROP, ARCHIVE} <= {item["project_path"] for item in inventory["files"]}


def test_scan_names_what_it_does_not_apply_in_one_warning(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scan = _scan(_project(tmp_path), monkeypatch, [BASE, ADD])
    [line] = [item for item in scan["warnings"] if "OpenSpec" in item]
    assert "drop-fax" in line and "архив" in line and "add-search" not in line


def test_two_named_changes_stop_the_scan_before_a_run_exists(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    scan = _scan(project, monkeypatch, [BASE, ADD, DROP], expect=2)
    assert scan["reason"] == "OPENSPEC_SOURCE_CONFLICT" and scan["fix"]
    assert not (project / ".pilot-runs").exists()


def test_a_file_of_a_change_in_docs_selects_the_change(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    context = _context_paths(_scan(_project(tmp_path), monkeypatch, [BASE, PROPOSAL]))
    assert PROPOSAL in context and "openspec/changes/drop-fax/proposal.md" not in context


CASES = "cases/owners.csv"  # the cases of the tester: a scan with them and no --docs asks no document, the live changes of the project are what it looks at


def _cases_project(tmp_path: Path) -> Path:
    from tests.helpers_project import CSV

    project = _project(tmp_path)
    _write(project, CASES, CSV)
    return project


def test_a_named_archive_file_stays_as_data_and_selects_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _cases_project(tmp_path)  # an archive goes with the CSV of its cases (OPENSPEC_SOURCE_CONFLICT, archive-without-cases)
    other = "openspec/changes/archive/2026-10-02-other/specs/owners/spec.md"
    _write(project, other, ADDED)
    context = _context_paths(_scan(project, monkeypatch, [BASE, ADD, ARCHIVE], cases=CASES))  # two changes named would refuse: the archive is no change
    assert ARCHIVE in context and other not in context
    rows = lambda docs: build_context(project, docs_snapshot=_entries(project, docs))["artifacts"]["analytics_documentation"]["requirements"]
    assert rows([BASE, ARCHIVE]) == rows([BASE])


def test_a_proposal_in_docs_gives_no_requirement_rows(tmp_path: Path) -> None:
    project = _project(tmp_path)
    envelope = build_context(project, docs_snapshot=_entries(project, [PROPOSAL]))
    assert envelope["artifacts"]["analytics_documentation"]["requirements"] == []
    assert any(PROPOSAL in item and "контекст" in item for item in envelope["warnings"])


def test_without_docs_the_scan_is_refused_and_two_named_live_changes_stop_it_and_the_next_scan_goes_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    assert _scan(project, monkeypatch, [], expect=2)["reason"] == "DOCS_REQUIRED"  # no live change is picked by itself any more: the document is named
    stop = _scan(project, monkeypatch, [ADD, DROP], expect=2)
    assert stop["reason"] == "OPENSPEC_SOURCE_CONFLICT" and "--docs" in stop["fix"]
    _scan(project, monkeypatch, [BASE, ADD], new_run=False)  # the refusals made no run: the corrected scan goes on


def test_with_cases_and_no_docs_two_live_changes_stop_the_scan_and_the_next_scan_goes_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _cases_project(tmp_path)
    stop = _scan(project, monkeypatch, [], expect=2, cases=CASES)
    assert stop["reason"] == "OPENSPEC_SOURCE_CONFLICT" and "--docs" in stop["fix"]
    _scan(project, monkeypatch, [BASE, ADD], new_run=False, cases=CASES)  # the refusal made no run: the corrected scan goes on


@pytest.mark.parametrize("glob", ["openspec/changes/drop-fax/**", "./OpenSpec/changes/drop-fax/**"])
def test_an_excluded_change_is_no_live_change_with_cases_and_no_docs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, glob: str) -> None:
    from tools.init_skillsrc import _payload
    from tools.skillsrc_manifest import load_skillsrc

    project = _cases_project(tmp_path)
    _scan(project, monkeypatch, [BASE, ADD], cases=CASES)  # writes the .skillsrc
    document = load_skillsrc(project / ".skillsrc")
    document["modules"][0].setdefault("paths", {})["exclude"] = [glob]
    (project / ".skillsrc").write_bytes(_payload(document))
    _scan(project, monkeypatch, [], cases=CASES)  # the model would get one change: add-search


def test_a_row_of_an_unselected_change_is_still_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path)
    scan = _model_scan(project, monkeypatch, [BASE])
    code, out = _answer(project, scan, [BASE, ADD], capsys)
    assert code == 2 and "OPENSPEC_EXTRA" in out["message"], out


def test_a_lost_requirement_of_the_baseline_is_still_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path)
    scan = _model_scan(project, monkeypatch, [BASE, ADD])
    code, out = _answer(project, scan, [ADD], capsys)  # the answer composes the delta without the baseline: Create and Fax are lost
    assert code == 2 and "OPENSPEC_MISSING" in out["message"], out


VISITS = "openspec/specs/visits/spec.md"
ARCHIVE_VISITS = "openspec/changes/archive/2026-10-01-init/specs/visits/spec.md"


def _docs_of(scan: dict) -> list[str]:
    return list(read_run(Path(scan["run_root"]))["manifest"]["scan_request"]["docs"])


def test_a_folder_in_docs_is_the_spec_files_under_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    _write(project, VISITS, SPEC)
    assert _docs_of(_scan(project, monkeypatch, ["openspec/specs"])) == [BASE, VISITS]
    assert _docs_of(_scan(project, monkeypatch, ["openspec/specs/visits"])) == [VISITS]


def test_a_change_folder_is_its_deltas_and_its_proposal_and_selects_the_change(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scan = _scan(_project(tmp_path), monkeypatch, [BASE, "openspec/changes/add-search"])
    assert _docs_of(scan) == [BASE, PROPOSAL, ADD]
    assert DROP not in _context_paths(scan)


def test_the_folder_of_an_archived_change_is_all_its_deltas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _cases_project(tmp_path)
    created = "## ADDED Requirements\n### Requirement: Create\nCreate an owner.\n#### Scenario: Ok\n- WHEN saved\n- THEN stored\n"  # a name the specification holds: with a CSV the names of a delta are judged
    _write(project, ARCHIVE, created)
    _write(project, ARCHIVE_VISITS, created)
    _write(project, "openspec/changes/archive/2026-10-01-init/proposal.md", "# Proposal\n")
    scan = _scan(project, monkeypatch, [BASE, "openspec/changes/archive/2026-10-01-init"], cases=CASES)
    assert _docs_of(scan) == [BASE, ARCHIVE, ARCHIVE_VISITS]


@pytest.mark.parametrize("folder", ["openspec", "openspec/changes", "openspec/changes/archive", "docs", "openspec/changes/empty"])
def test_a_folder_the_code_does_not_open_stops_the_scan_with_a_fix(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, folder: str) -> None:
    project = _project(tmp_path)
    _write(project, "docs/a.md", "text\n")
    (project / "openspec" / "changes" / "empty").mkdir()
    stop = _scan(project, monkeypatch, [folder], expect=2)
    assert stop["reason"] == "SNAPSHOT_DOCS" and stop["fix"] and not (project / ".pilot-runs").exists()


def test_a_path_that_is_not_there_is_named_missing_with_the_nearest_names(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    stop = _scan(project, monkeypatch, ["openspec/specs/ownerz"], expect=2)
    assert stop["reason"] == "SNAPSHOT_DOCS" and "не найден" in stop["detail"]
    assert "ближайшие: openspec/specs/owners" in stop["fix"] and "openspec/changes/<имя>" in stop["fix"] and "junction" not in stop["fix"]


def test_a_link_given_as_a_file_keeps_the_fix_about_links(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    monkeypatch.setattr(run_scan, "_is_reparse", lambda path: path.name == "spec.md")
    stop = _scan(project, monkeypatch, [BASE], expect=2)
    assert stop["reason"] == "SNAPSHOT_DOCS" and "reparse point" in stop["detail"] and "junction" in stop["fix"]


@pytest.mark.parametrize("kind", ["junction", "symlink"])
def test_a_link_inside_a_folder_is_not_followed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    project = _project(tmp_path)
    _write(tmp_path, "outside/spec.md", SPEC)
    link = project / "openspec" / "specs" / "linked"
    if kind == "junction" and os.name == "nt":  # no rights needed
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(tmp_path / "outside")], capture_output=True, check=True)
    else:
        try:
            link.symlink_to(tmp_path / "outside", target_is_directory=True)
        except OSError:
            pytest.skip("no symbolic links here")
    assert _docs_of(_scan(project, monkeypatch, ["openspec/specs"])) == [BASE]


@pytest.mark.parametrize("kind", ["junction", "symlink"])
def test_a_missing_path_under_a_link_out_of_the_project_shows_no_names_of_the_outside(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    project = _project(tmp_path)
    _write(tmp_path, "outside/foreign-name.md", SPEC)
    link = project / "openspec" / "specs" / "linked"
    if kind == "junction" and os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(tmp_path / "outside")], capture_output=True, check=True)
    else:
        try:
            link.symlink_to(tmp_path / "outside", target_is_directory=True)
        except OSError:
            pytest.skip("no symbolic links here")
    stop = _scan(project, monkeypatch, ["openspec/specs/linked/foreign-nam.md"], expect=2)
    assert stop["reason"] == "SNAPSHOT_DOCS" and "вне проекта" in stop["detail"] and "foreign-name" not in stop["detail"] + stop["fix"]  # refused before the names are looked at


def test_a_folder_over_the_documents_limit_stops_the_scan_before_a_run_exists(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    for area in "abcde":
        _write(project, f"openspec/specs/{area}/spec.md", SPEC + "x" * 230_000)
    stop = _scan(project, monkeypatch, ["openspec/specs"], expect=2)
    assert stop["reason"] == "NEED_DOCS_LIMIT" and stop["fix"] and not (project / ".pilot-runs").exists()


def test_the_areas_not_named_are_context_and_leave_the_composition(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path)
    _write(project, VISITS, SPEC)
    code, out = _answer(project, _model_scan(project, monkeypatch, [BASE]), [BASE], capsys)
    assert code == 0, out


def test_a_row_of_an_area_not_named_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path)
    _write(project, VISITS, SPEC)
    code, out = _answer(project, _model_scan(project, monkeypatch, [BASE]), [BASE, VISITS], capsys)
    assert code == 2 and "OPENSPEC_EXTRA" in out["message"], out


def test_a_change_beside_a_plain_document_still_needs_the_spec_of_its_area(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    _write(project, NOTE, "A note about the owners page.\n")  # the model writes the requirements: no change only (decision of 26.11)
    stop = _scan(project, monkeypatch, ["openspec/changes/add-search", NOTE], expect=2)
    assert stop["reason"] == "OPENSPEC_SOURCE_CONFLICT" and BASE in stop["fix"]


def test_a_delta_of_a_second_area_of_the_selected_change_stops_the_scan_before_the_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    _write(project, VISITS, SPEC)
    _write(project, "openspec/changes/add-search/specs/visits/spec.md", REMOVED)
    stop = _scan(project, monkeypatch, [BASE, ADD], expect=2)  # one delta named, the change touches visits too
    assert stop["reason"] == "OPENSPEC_SOURCE_CONFLICT" and "openspec/changes/add-search\"; " in stop["fix"] and VISITS not in stop["fix"]


SECOND = "openspec/changes/add-search/specs/visits/spec.md"


@pytest.mark.parametrize("base", [True, False], ids=["an area of the specification", "a new area"])
@pytest.mark.parametrize("more", [[], [VISITS]], ids=["the delta alone", "with the spec.md of the other area"])
def test_a_part_of_the_deltas_of_a_change_stops_and_names_the_rest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, base: bool, more: list[str]) -> None:
    project = _project(tmp_path)
    if base or more:
        _write(project, VISITS, SPEC)
    _write(project, SECOND, REMOVED if base else ADDED)
    stop = _scan(project, monkeypatch, [ADD, *more], expect=2)
    assert stop["reason"] == "OPENSPEC_SOURCE_CONFLICT" and SECOND in stop["message"] and "--docs \"openspec/changes/add-search\"" in stop["fix"]
    assert not (project / ".pilot-runs").exists()


def test_a_proposal_named_without_its_deltas_says_they_are_not_taken(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scan = _scan(_project(tmp_path), monkeypatch, [BASE, PROPOSAL])
    assert any("требования изменения не взяты" in line and ADD in line for line in scan["warnings"])


def test_a_change_of_a_nested_openspec_is_said_not_applied(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    nested = "services/a/" + ADD
    _write(project, nested, ADDED)
    assert any(line.startswith("services/a/openspec — ") and "не применено" in line for line in _scan(project, monkeypatch, [nested])["warnings"])


def test_a_folder_of_a_nested_openspec_names_the_project_to_start_from(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    _write(project, "services/a/" + ADD, ADDED)
    stop = _scan(project, monkeypatch, ["services/a/openspec/changes/add-search"], expect=2)
    assert "services/a (--project)" in stop["fix"] and stop["fix"].endswith("openspec/changes/add-search")


def test_the_folders_of_docs_are_over_the_limit_together(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    for area in "ab":
        for part in "xyz":
            _write(project, f"openspec/specs/{area}/{part}/spec.md", SPEC + "x" * 200_000)  # 600 KB a folder: each is under 1 MiB, both are not
    stop = _scan(project, monkeypatch, ["openspec/specs/a", "openspec/specs/b"], expect=2)
    assert stop["reason"] == "NEED_DOCS_LIMIT" and not (project / ".pilot-runs").exists()


def test_the_named_files_count_in_the_total_beside_a_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    for part in "xyz":
        _write(project, f"openspec/specs/a/{part}/spec.md", SPEC + "x" * 230_000)
    for name in ("one", "two"):
        _write(project, f"docs/{name}.md", "REQ-1 SHALL work.\n" + "x" * 230_000)
    stop = _scan(project, monkeypatch, ["openspec/specs/a", "docs/one.md", "docs/two.md"], expect=2)
    assert stop["reason"] == "NEED_DOCS_LIMIT"


def test_the_root_of_the_project_as_a_folder_is_refused_without_a_walk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    monkeypatch.setattr(run_scan.os, "walk", lambda *_args, **_kw: pytest.fail("the project is walked"))
    stop = _scan(project, monkeypatch, ["."], expect=2)
    assert stop["reason"] == "SNAPSHOT_DOCS"


def test_a_file_of_a_folder_out_of_the_inventory_names_the_way_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    _write(project, VISITS, "## Requirements\n### Requirement: Login\npassword = 'hunter2hunter2'\n")  # a suspected secret: not a file of the inventory
    stop = _scan(project, monkeypatch, ["openspec/specs"], expect=2)
    assert stop["reason"] == "TASK_DOC_OUTSIDE_CONTEXT" and "файлами" in stop["fix"], stop


def test_ready_stops_on_a_file_of_a_folder_out_of_the_inventory_as_scan_does(tmp_path: Path) -> None:
    from tools import ready

    project = _project(tmp_path)
    _write(project, VISITS, "## Requirements\n### Requirement: Login\npassword = 'hunter2hunter2'\n")  # a suspected secret: not a file of the inventory
    report = ready.check(project, ["openspec/specs"], "cases-only-v1", None)
    assert [row["message"] for row in report["checks"] if row["level"] == "STOP" and row["id"].startswith("docs") and VISITS in row["message"]], report


def test_ready_stops_with_the_exact_fix_where_scan_stops_on_an_area_not_named(tmp_path: Path) -> None:
    from tools import ready

    project = _project(tmp_path)
    _write(project, NOTE, "A note about the owners page.\n")  # with a plain document beside it: no change only
    report = ready.check(project, ["openspec/changes/add-search", NOTE], "cases-only-v1", None)
    [row] = [row for row in report["checks"] if row["id"].startswith("context") and row["level"] == "STOP"]  # was a WARN «контекст не посчитан»: the report said READY
    assert report["status"] == "BLOCKED" and "OPENSPEC_SOURCE_CONFLICT" in row["message"] and BASE in row["fix"], row


def test_a_change_of_a_new_area_needs_no_baseline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    _write(project, "openspec/changes/add-pets/specs/pets/spec.md", ADDED)
    _scan(project, monkeypatch, ["openspec/changes/add-pets"])


def test_openspec_files_are_no_files_of_other_tasks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _scan(_project(tmp_path), monkeypatch, [BASE, ADD])["context_summary"]["other_tasks_skipped"] == 0


def test_scan_says_that_a_named_proposal_is_context_not_requirements(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scan = _scan(_project(tmp_path), monkeypatch, [BASE, PROPOSAL])
    assert any(PROPOSAL in item and "не требования" in item for item in scan["warnings"])


def test_a_file_under_openspec_that_is_no_proposal_is_an_ordinary_document(tmp_path: Path) -> None:
    project = _project(tmp_path)
    notes = "openspec/specs/owners/notes.md"
    _write(project, notes, "REQ-7 Owners SHALL be listed.\n")
    envelope = build_context(project, docs_snapshot=_entries(project, [notes]))
    assert envelope["artifacts"]["analytics_documentation"]["requirements"]


def test_ready_takes_a_folder_in_docs(tmp_path: Path) -> None:
    from tools import ready

    project = _project(tmp_path)
    report = ready.check(project, ["openspec/specs"], "cases-only-v1", None)
    assert not [row for row in report["checks"] if row["id"].startswith("docs") and row["level"] == "STOP"], report


def test_docs_with_commas_are_refused_with_the_way_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import build_context

    project = _project(tmp_path)
    monkeypatch.setattr("sys.argv", ["build_context", "--project", str(project), "--docs", f"{BASE},{ADD}"])
    assert build_context.main() == 2
    assert "один файл или одна папка OpenSpec на каждый --docs" in capsys.readouterr().out


def _build_context_out(project: Path, docs: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> tuple[int, dict]:
    from tools import build_context as module

    monkeypatch.setattr("sys.argv", ["build_context", "--project", str(project)] + [item for doc in docs for item in ("--docs", doc)])
    code = module.main()
    return code, json.loads(capsys.readouterr().out)


def test_build_context_takes_a_folder_of_openspec_as_scan_does(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path)
    _write(project, VISITS, SPEC)
    code, out = _build_context_out(project, ["openspec/specs"], monkeypatch, capsys)
    assert code == 0 and len(out["artifacts"]["analytics_documentation"]["requirements"]) == 4


def test_build_context_says_which_folders_the_code_opens(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path)
    _write(project, "docs/a.md", "text\n")
    code, out = _build_context_out(project, ["docs"], monkeypatch, capsys)
    assert code == 2 and out["errors"][0]["message"].startswith("SNAPSHOT_DOCS: ") and "fix: папкой в --docs можно назвать openspec/specs" in out["errors"][0]["message"]


def test_build_context_refuses_a_folder_outside_the_project_as_before(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path)
    _write(tmp_path, "outside/openspec/specs/a/spec.md", SPEC)
    code, out = _build_context_out(project, [str(tmp_path / "outside" / "openspec" / "specs")], monkeypatch, capsys)
    assert code == 2 and "must stay inside the project" in out["errors"][0]["message"]


def test_build_context_does_not_walk_a_linked_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path)
    _write(tmp_path, "outside/a/spec.md", SPEC)
    link = project / "openspec" / "linked"
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(tmp_path / "outside")], capture_output=True, check=True)
    else:
        link.symlink_to(tmp_path / "outside", target_is_directory=True)
    code, out = _build_context_out(project, ["openspec/linked"], monkeypatch, capsys)
    assert code == 2 and "requirements" not in json.dumps(out)
