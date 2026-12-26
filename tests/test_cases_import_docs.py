"""FaT-IMP3 (import, stage 2): ``scan --cases`` with ``--docs`` — the model links the ready cases of the CSV to the source
requirements of the documents on the requirements step; the trace goes through the documents, the human fields and the
Zephyr management of a case stay byte for byte; a document requirement no case links is a gap for the analyst, a case
linked to none gets a requirement from code («вне документов»)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Callable

import pytest

from tests.journal_helpers import assert_refused_in_order

from tests.helpers import prepare_stage, submit_stage
from tests.test_cases_import import CSV, _scan
from tests.test_requirement_traceability import canonical_fixture
from tests.test_review_requested import _journal
from tests.helpers_cli import ROOT as PACK_ROOT
from tests.helpers_run import DOC, docs_csv_project as _docs_project, LINKS, links_answer as _answer
from tests.helpers_run import scanned_docs as _scanned, request_requirements as _request_requirements, docs_to_plan as _to_plan
from tests.helpers_run import imported_fragment as _fragment, changed_fragment as _changed
from tests.helpers_run import shared_docs_to_plan
from tools import pilot_state, stage_steps, step_size
from tools.batch_assembly import _imported_groups
from tools.cases_import import CasesImportError
from tools.fixes import FIXES
from tools.review_view import render
from tools.run_report import write_report
from tools.step_size import journal_files


def _responses(root: Path) -> list[str]:
    from tools.pilot_state import derive_state

    return [str(event.get("stage_instance_id")) for event in derive_state(root)["events"] if event["event_type"] == "MODEL_RESPONSE_RECEIVED"]


def test_scan_cases_with_docs_makes_a_run_whose_requirements_step_reads_the_documents_and_the_csv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, root, _attempt = _scanned(tmp_path, monkeypatch)
    files = journal_files(project, root.name, "context-marker:requirements", None)
    assert "cases/zephyr.csv" in [path.relative_to(project).as_posix() for path in files]


@pytest.mark.parametrize(("links", "named"), [
    (None, "нет analytics_documentation.case_links"),
    ([LINKS[0]], "строка 3: нет связи"),
    ([LINKS[0], {"row": 3, "source_requirement_ids": ["SREQ-0009"]}], "SREQ-0009 не SREQ ответа"),
    ([LINKS[0], {"row": 3, "source_requirement_ids": []}], "строка 3: пусто без reason"),
    ([*LINKS, {"row": 4, "source_requirement_ids": ["SREQ-0002"]}], "строка 4: не строка кейса CSV"),
])
def test_wrong_case_links_are_refused_before_the_write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, links, named: str) -> None:
    _project_dir, root, attempt_id = _scanned(tmp_path, monkeypatch)
    _request_requirements(root, attempt_id)
    with pytest.raises(CasesImportError, match="IMPORT_CASE_LINKS") as refused:
        pilot_state.publish_model_stage_artifact(root, attempt_id, "context-marker:requirements", _answer(links))
    assert named in str(refused.value) and "--transport-attempts 2" in refused.value.fix
    assert _responses(root) == []


def test_the_merged_marker_keeps_every_requirement_and_adds_one_for_a_case_outside_the_documents(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_docs_to_plan(tmp_path, monkeypatch)
    csv_digest = "sha256:" + hashlib.sha256(CSV.encode("utf-8")).hexdigest()
    assert [(row["source_requirement_id"], row["provenance"]) for row in run["requirements"]] == [
        ("SREQ-0001", ["docs/req.md:3"]), ("SREQ-0002", ["docs/req.md:4"]), ("SREQ-0003", ["docs/req.md:5"]),
        ("SREQ-CSV-3", ["cases/zephyr.csv#строка 3"])]
    assert [row["display_order"] for row in run["requirements"]] == [1, 2, 3, 4]
    assert run["requirements"][3]["text"] == "Проверить склейку с пустой правой частью" and run["requirements"][3]["digest"] == csv_digest
    imported = run["imported"]
    assert [case["source_requirement_ids"] for case in imported["cases"]] == [["SREQ-0001", "SREQ-0003"], ["SREQ-CSV-3"]]
    assert imported["gaps"] == [{"source_requirement_id": "SREQ-0002", "text": "combine отказывает на None."}]
    [batch] = run["plan"]["batches"]
    assert batch["owned_source_requirement_ids"] == ["SREQ-0001", "SREQ-0002", "SREQ-0003", "SREQ-CSV-3"]


def test_the_cases_of_a_shared_requirement_and_its_requirements_are_one_group() -> None:
    source = [{"source_requirement_id": item} for item in ("SREQ-1", "SREQ-2", "SREQ-3", "SREQ-4")]
    imported = {"cases": [{"source_requirement_ids": ["SREQ-1", "SREQ-3"]}, {"source_requirement_ids": ["SREQ-3"]},
                          {"source_requirement_ids": ["SREQ-2"]}, {"source_requirement_ids": ["SREQ-4"]}]}
    groups = _imported_groups(source, imported)
    assert groups["SREQ-1"] == groups["SREQ-3"] and len({groups["SREQ-1"], groups["SREQ-2"], groups["SREQ-4"]}) == 3


def _folder(value: dict) -> None:
    value["test_cases"][0]["management"]["folder"] = "/Другая папка"


def _trace(value: dict) -> None:
    value["test_cases"][0]["requirement_ids"] = value["test_cases"][0]["requirement_ids"][:1]  # SREQ-0003 dropped


@pytest.mark.parametrize(("change", "refusal", "place"), [(_folder, "IMPORT_HUMAN_FIELD_CHANGED", "/test_cases/0/management"),
                                                         (_trace, "IMPORT_TRACE_CHANGED", "SREQ-0001, SREQ-0003")], ids=["management", "trace"])
def test_the_trace_goes_through_the_documents_and_the_management_stays_byte_for_byte(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                                    change: Callable[[dict], None], refusal: str, place: str) -> None:
    run = shared_docs_to_plan(tmp_path, monkeypatch)
    [batch] = run["plan"]["batches"]
    stage = f"tc-generator:{batch['batch_id']}"
    code, prepared = prepare_stage(run["root"], stage)
    assert code == 0, prepared
    good = _fragment(run)
    before = _journal(run["root"])
    code, refused = submit_stage(run["root"], stage, _changed(good, change))
    assert code == 2 and refused["code"] == refusal and place in refused["message"], refused
    assert _journal(run["root"]) == before
    assert_refused_in_order(run["root"], before, ("submit", refusal))  # J1: the refusal of the test
    code, answered = submit_stage(run["root"], stage, good, "--transport-attempts", "2")  # the one retry of the stage
    assert code == 0, answered


def test_the_report_and_the_analyst_name_the_gap_and_the_case_outside_the_documents(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_docs_to_plan(tmp_path, monkeypatch)
    write_report(run["project"], run["root"].name)
    report = json.loads((run["root"] / "report.json").read_text(encoding="utf-8"))
    assert report["import"]["gaps"] == [{"source_requirement_id": "SREQ-0002"}]  # v0.6 fix6: the text of the requirement is not in the report
    assert report["import"]["outside"] == [3] and report["import"]["new"] == ["SREQ-0002"]
    assert ("кейсов из CSV: 2, судилось: 2; без изменений: 1 (строки 2); проверить вручную: 0; переписаны: 0; устарели: 0; вне документов: 1 (строки 3); "  # every row is judged in a plain document
            "требований без кейса в CSV (новые кейсы под них пишет генератор): 1 (SREQ-0002)") in (run["root"] / "report.md").read_text(encoding="utf-8")
    questions = (run["root"] / "questions-for-analyst.md").read_text(encoding="utf-8")
    assert "## Требования без кейса в CSV" in questions and "SREQ-0002: combine отказывает на None. — в CSV нет кейса; генератор пишет под него новый кейс" in questions
    assert "## Кейсы CSV вне документов" in questions and "строка 3" in questions


def test_the_review_view_names_the_gaps_of_an_import_with_documents() -> None:
    text = render(canonical_fixture(), imported=True, import_gaps=(["SREQ-0002"], ["строка 3"])).decode("utf-8")
    assert "требований без кейса в CSV (для них написаны новые кейсы) — SREQ-0002; кейсов вне документов (SREQ-CSV-) — строка 3" in text
    assert "Импорт с документами" not in render(canonical_fixture(), imported=True).decode("utf-8")  # stage 1 keeps its bytes


SPEC = ("## Requirements\n### Requirement: Join\ncombine joins two strings.\n#### Scenario: Joined\n- WHEN combine\n- THEN a:b\n"
        "### Requirement: Refuse\ncombine refuses None.\n#### Scenario: Refused\n- WHEN None\n- THEN error\n")


def _openspec_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str, list[dict], dict]:
    """A ``--cases`` + ``--docs`` run on a project with OpenSpec whose spec has two requirements, the requirements step asked: ``(root, attempt, rows, answer)``."""
    from tools.build_context import build_context
    from tools.context_marker_merge import REQUIREMENTS_PLACEHOLDER

    project = _docs_project(tmp_path)
    (project / "openspec" / "specs" / "catalog").mkdir(parents=True)
    (project / "openspec" / "specs" / "catalog" / "spec.md").write_bytes(SPEC.encode("utf-8"))
    code, scan = _scan(project, monkeypatch, docs=["docs/req.md", "openspec/specs/catalog/spec.md"])  # os2: the spec is a requirement of the run when --docs names it
    assert code == 0, scan
    root, attempt_id = Path(scan["run_root"]), scan["attempt_id"]
    entry = {"path": "openspec/specs/catalog/spec.md", "content": SPEC, "sha256": "sha256:" + hashlib.sha256(SPEC.encode("utf-8")).hexdigest()}
    rows = build_context(PACK_ROOT, docs_snapshot=[entry])["artifacts"]["analytics_documentation"]["requirements"]
    assert len(rows) == 2
    links = [{"row": 2, "source_requirement_ids": [rows[0]["source_requirement_id"]], "verdict": "fits"},
             {"row": 3, "source_requirement_ids": [], "reason": "нет в спеке", "verdict": "fits"}]
    _request_requirements(root, attempt_id)
    answer = {"schema_version": "5.0.0", "stage": "context-marker", "warnings": [],
              "artifacts": {"analytics_documentation": {"requirements": rows, "case_links": links}, "source_code_and_diff": {"sources": [REQUIREMENTS_PLACEHOLDER]}}}
    return root, attempt_id, rows, answer


def test_a_requirement_the_model_lost_from_openspec_is_still_refused_before_the_write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, attempt_id, rows, answer = _openspec_run(tmp_path, monkeypatch)
    lost = {**answer, "artifacts": {**answer["artifacts"], "analytics_documentation": {
        "requirements": rows[:1], "case_links": [{"row": 2, "source_requirement_ids": [rows[0]["source_requirement_id"]], "verdict": "fits"}, answer["artifacts"]["analytics_documentation"]["case_links"][1]]}}}
    with pytest.raises(ValueError, match="OPENSPEC_MISSING"):
        pilot_state.publish_model_stage_artifact(root, attempt_id, "context-marker:requirements", lost)
    assert _responses(root) == []


def test_an_openspec_requirement_without_a_case_stays_in_the_marker_and_the_composition_check_passes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, attempt_id, rows, answer = _openspec_run(tmp_path, monkeypatch)
    answer = pilot_state.publish_model_stage_artifact(root, attempt_id, "context-marker:requirements", answer)
    pilot_state.publish_imported_cases(root, attempt_id)  # the skeleton: the first act of `submit --stage plan`
    value = pilot_state.read_model_stage_artifact(root, attempt_id, "context-marker:requirements", answer["content_digest"])["artifact"]
    for part in [row for row in step_size.plan(root)["parts"] if row["stage"].startswith("context-marker:batch-")]:
        pilot_state.publish_model_request(root, attempt_id, part["stage"], model_id="model-context", invocation_id=part["stage"][-3:],
                                          input_digests=part["input_digests"])
        pilot_state.publish_model_stage_artifact(root, attempt_id, part["stage"], {
            **value, "artifacts": {**value["artifacts"], "source_code_and_diff": {"sources": ["src/sample.py — combine"]}}})
    merged = stage_steps.merge_parts(root)  # SREQ «Refuse» of OpenSpec: no case of the CSV links it, it stays and gets new cases
    ids = [row["source_requirement_id"] for row in merged["artifact"]["artifacts"]["analytics_documentation"]["requirements"]]
    assert ids == [rows[0]["source_requirement_id"], rows[1]["source_requirement_id"], "SREQ-CSV-3"]


def test_the_role_and_the_fix_count_the_row_of_a_case_from_the_header_as_one() -> None:
    role = (PACK_ROOT / "skills" / "context-marker" / "SKILL.md").read_text(encoding="utf-8")
    assert "the header being 1, the first case 2" in role and "шапка — 1, первый кейс — 2" in FIXES["IMPORT_CASE_LINKS"]


def test_a_case_of_a_requirement_the_human_left_out_is_taken_with_its_other_requirement(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = shared_docs_to_plan(tmp_path, monkeypatch, exclude=("SREQ-0003",))  # line 2 of the CSV links SREQ-0001 and SREQ-0003
    [batch] = run["plan"]["batches"]
    fragment = _fragment({**run, "imported": _without(run["imported"], "SREQ-0003")})
    stage = f"tc-generator:{batch['batch_id']}"
    assert prepare_stage(run["root"], stage)[0] == 0
    code, answered = submit_stage(run["root"], stage, fragment)
    assert code == 0, answered


def _without(imported: dict, left_out: str) -> dict:
    return {**imported, "cases": [{**case, "source_requirement_ids": [item for item in case["source_requirement_ids"] if item != left_out]} for case in imported["cases"]]}
