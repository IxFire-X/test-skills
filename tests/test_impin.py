"""impin: the generator reads no CSV of cases and no copy of the markup rows in the plan view; the over-budget hint says what to do."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.helpers_project import junction, nested_project
from tests.helpers_run import csv_scan
from tests.test_cases_import import CSV, _project, _scan

CSV_PATH = "cases/zephyr.csv"


def _context_paths(root: Path, attempt_id: str) -> set[str]:
    from tools import pilot_state

    return {row["project_path"] for event in pilot_state.derive_state(root)["events"] if event["event_type"] == "CONTEXT_SELECTED"
            for row in pilot_state.read_context_selection(root, attempt_id, event["artifact_digest"])["files"]}


@pytest.mark.parametrize("docs", [None, ["docs/req.md"]])
def test_the_csv_of_cases_is_no_context_of_a_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, docs: list[str] | None) -> None:
    code, scan = _scan(_project(tmp_path), monkeypatch, docs=docs)
    assert code == 0, scan
    paths = _context_paths(Path(scan["run_root"]), scan["attempt_id"])
    assert CSV_PATH not in paths and "src/sample.py" in paths, paths


def test_the_csv_stays_in_the_inventory_and_the_run_reads_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import pilot_state
    from tools.cases_import import run_csv

    code, scan = _scan(_project(tmp_path), monkeypatch)
    assert code == 0, scan
    root = Path(scan["run_root"])
    found = run_csv(root, pilot_state.derive_state(root)["attempts"][-1])
    assert found is not None and found[0] == CSV_PATH and found[1] == CSV.encode("utf-8")


def test_the_csv_behind_a_link_set_after_the_scan_is_not_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import pilot_state
    from tools.cases_import import run_csv
    from tools.output_guard import OutputRefused

    project = _project(tmp_path)
    code, scan = _scan(project, monkeypatch)
    assert code == 0, scan
    root = Path(scan["run_root"])
    attempt = pilot_state.derive_state(root)["attempts"][-1]
    (project / "cases").rename(tmp_path / "moved")
    junction(project / "cases", tmp_path / "moved")  # the same bytes, reached out of the project
    with pytest.raises(OutputRefused, match="link or junction"):
        run_csv(root, attempt)


def test_a_csv_the_inventory_has_no_row_of_is_refused_unread(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import pilot_state, project_inventory
    from tools.cases_import import CasesImportError, run_csv

    project = _project(tmp_path)
    code, scan = _scan(project, monkeypatch)
    assert code == 0, scan
    root = Path(scan["run_root"])
    attempt = pilot_state.derive_state(root)["attempts"][-1]
    read = project_inventory.read_inventory_receipt
    monkeypatch.setattr(project_inventory, "read_inventory_receipt", lambda *args: {**read(*args), "files": []})
    (project / CSV_PATH).unlink()  # a read would fail on the missing file before the refusal
    with pytest.raises(CasesImportError) as refused:
        run_csv(root, attempt)
    assert refused.value.code == "IMPORT_CSV_CHANGED"


def test_the_requirements_step_of_an_import_with_documents_reads_the_view_of_the_cases_never_the_csv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import api, cases_import
    from tools.step_size import stage_inputs

    code, scan = _scan(_project(tmp_path), monkeypatch, docs=["docs/req.md"])
    assert code == 0, scan
    run_root = Path(scan["run_root"])
    assert api.main(["prepare", "--run-root", str(run_root), "--stage", "context-marker:requirements"]) == 0
    capsys.readouterr()
    paths = [Path(row["path"]).relative_to(run_root.parents[1]).as_posix() for row in stage_inputs(run_root, "context-marker:requirements", write_views=False)["files"]]
    view = cases_import.cases_view(run_root).relative_to(run_root.parents[1]).as_posix()
    assert [path for path in paths if not path.startswith(".pilot-runs/")] == ["docs/req.md"] and view in paths  # the documents of the run; the CSV is read through the view of its cases, written for it whether it hides a value or not


def test_ready_leaves_the_csv_of_cases_out_of_the_context_as_scan_does(tmp_path: Path) -> None:
    from tools.project_inventory import build_inventory
    from tools.run_scan import context_preview

    project = _project(tmp_path)
    inventory = build_inventory(project, project)
    by_id = {str(row["opaque_id"]): row["project_path"] for row in inventory["files"]}
    kept, skipped, _budget, _templates = context_preview(inventory, project, project, None, None, CSV_PATH)
    assert CSV_PATH in by_id.values() and CSV_PATH not in [by_id[opaque] for opaque in kept] and CSV_PATH not in [row["project_path"] for row in skipped]


def test_a_scan_without_cases_keeps_the_csv_of_the_project_in_its_context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, scan = _scan(_project(tmp_path), monkeypatch, cases=None, docs=["docs/req.md"])
    assert code == 0, scan
    assert CSV_PATH in _context_paths(Path(scan["run_root"]), scan["attempt_id"])


def test_the_plan_view_row_is_the_id_and_the_order() -> None:
    from tools.step_size import plan_view_bytes

    row = {"source_requirement_id": "SREQ-0001", "display_order": 1, "text": "t", "provenance": ["p"], "digest": "sha256:" + "0" * 64}
    view = json.loads(plan_view_bytes({"batches": [], "source_requirements": [row]}))
    assert view["source_requirements"] == [{"source_requirement_id": "SREQ-0001", "display_order": 1}]
    assert "provenance" in view["texts"] and "digest" in view["texts"]


def test_the_over_budget_hint_names_the_target_and_the_exclude() -> None:
    from tools.step_size import measure

    hint = measure(Path("."), [], "tc-generator", budget=1)["hint"]
    assert "--target" in hint and "paths.exclude" in hint and hint.count("\n") <= 2


def _context_cases_of_ready(project: Path, monkeypatch: pytest.MonkeyPatch, typed: str) -> list:
    from tools import ready, scan_plan

    seen: list = []
    real = scan_plan.check_context
    monkeypatch.setattr(scan_plan, "check_context", lambda *args, **kwargs: (seen.append(args[-1]), real(*args, **kwargs))[1])
    ready.check(project, ["docs/req.md"], "cases-only-v1", None, None, typed)
    return seen


def test_ready_gives_the_context_the_path_of_the_cases_that_the_check_of_the_csv_returned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _context_cases_of_ready(_project(tmp_path), monkeypatch, "./cases/../cases/zephyr.csv") == [CSV_PATH]


def test_ready_has_no_cases_in_the_context_when_the_check_of_the_csv_stops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _context_cases_of_ready(_project(tmp_path), monkeypatch, "cases/missing.csv") == [None]


def _nested_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """A nested module, the CSV of cases in ``cases/`` of the project root, outside the module."""
    from tests.test_scan_exclusions import _write

    project, module = nested_project(tmp_path)
    _write(module, "src/app.py", "X = 1\n")
    (project / "cases").mkdir()
    (project / CSV_PATH).write_bytes(CSV.encode("utf-8"))
    code, scan = csv_scan(project, monkeypatch, module="nested")
    assert code == 0, scan
    return project, Path(scan["run_root"])


def test_a_csv_outside_a_nested_module_is_read_by_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import pilot_state
    from tools.cases_import import run_csv

    _project_root, root = _nested_scan(tmp_path, monkeypatch)
    found = run_csv(root, pilot_state.derive_state(root)["attempts"][-1])
    assert found is not None and found[0] == CSV_PATH and found[1] == CSV.encode("utf-8")


def test_a_csv_outside_a_nested_module_changed_after_the_scan_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import pilot_state
    from tools.cases_import import CasesImportError, run_csv

    project, root = _nested_scan(tmp_path, monkeypatch)
    attempt = pilot_state.derive_state(root)["attempts"][-1]
    assert run_csv(root, attempt) is not None  # the refusal below is of the change, not of the place
    (project / CSV_PATH).write_bytes((CSV + "\n").encode("utf-8"))
    with pytest.raises(CasesImportError) as refused:
        run_csv(root, attempt)
    assert refused.value.code == "IMPORT_CSV_CHANGED"


def test_a_csv_outside_a_nested_module_is_no_context_of_a_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _project_root, root = _nested_scan(tmp_path, monkeypatch)
    from tools import pilot_state

    attempt_id = str(pilot_state.derive_state(root)["attempts"][-1]["attempt_id"])
    assert CSV_PATH not in _context_paths(root, attempt_id)


def test_a_csv_outside_a_nested_module_with_a_value_like_a_password_still_passes_the_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.helpers_project import csv_row
    from tests.test_scan_exclusions import _write
    from tests.test_secret_replace import V

    project, module = nested_project(tmp_path)
    _write(module, "src/app.py", "X = 1\n")
    (project / "cases").mkdir()
    (project / CSV_PATH).write_bytes(csv_row(data=f"password: {V}").encode("utf-8"))  # the rule of the file says «key — value»: the inventory leaves such a CSV out, as in a module
    code, scan = csv_scan(project, monkeypatch, module="nested")
    assert code == 0, scan.get("detail")

