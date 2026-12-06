"""A CSV of cases the inventory leaves out (its text reads as «key — value») still reaches the requirements step: ``run_csv`` reads its bytes once by the
reader of the project, compares their sha256 with the one the manifest of the run pins (``scan_request.cases_sha256``, bound by the first event of the
journal) and hides the values; the raw text never enters the inventory, the tree of the run or the input of a model."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tests.helpers_forge import write_sealed
from tests.helpers_project import csv_project, csv_row
from tests.helpers_run import csv_scan
from tests.test_secret_replace import V, _holders
from tools import api
from tools.project_inventory import read_inventory_receipt
from tools.run_report import write_report

BODY = f"password: {V}"  # the rule of the file reads «key — value» in a cell, so the inventory leaves the CSV out


def _scanned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, data: str = BODY) -> tuple[Path, Path]:
    project = csv_project(tmp_path, csv_row(data=data))
    code, scan = csv_scan(project, monkeypatch)
    assert code == 0, scan
    return project, Path(scan["run_root"])


def _prepare(root: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    capsys.readouterr()
    code = api.main(["prepare", "--run-root", str(root), "--stage", "context-marker:requirements"])
    return code, capsys.readouterr().out


def _manifest(root: Path) -> dict:
    return json.loads((root / "run-manifest.json").read_text(encoding="utf-8"))


def test_the_inventory_leaves_the_csv_out_and_the_step_still_answers_with_the_value_hidden(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project, root = _scanned(tmp_path, monkeypatch)
    [inventory] = [read_inventory_receipt(project, root, path) for path in (root / "inventories").glob("*.json")]
    assert not any(row["project_path"] == "cases/zephyr.csv" for row in inventory["files"])
    assert [row["reason_code"] for row in inventory["exclusions"] if row["project_path"] == "cases/zephyr.csv"] == ["SECRET_SUSPECTED"]
    code, said = _prepare(root, capsys)
    assert code == 0, said
    assert _holders(root) == [] and V not in said


def test_the_report_says_where_the_value_was_hidden_and_what_to_do_on_a_load_into_zephyr(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project, root = _scanned(tmp_path, monkeypatch)
    assert _prepare(root, capsys)[0] == 0
    write_report(project, root.name)
    text = (root / "report.md").read_text(encoding="utf-8")
    assert "Скрыто значений, похожих на пароль: 1 (строка 2, колонка Test Data)" in text and "верните эти значения" in text and V not in text


def test_the_manifest_pins_the_digest_of_the_bytes_only_when_the_csv_was_left_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, root = _scanned(tmp_path, monkeypatch)
    assert _manifest(root)["scan_request"]["cases_sha256"] == "sha256:" + hashlib.sha256((project / "cases" / "zephyr.csv").read_bytes()).hexdigest()
    (tmp_path / "plain").mkdir()
    _project, plain = _scanned(tmp_path / "plain", monkeypatch, data="—")
    assert "cases_sha256" not in _manifest(plain)["scan_request"]


def test_a_run_with_the_pin_of_the_csv_and_a_run_without_it_are_both_read_in_the_format_the_stack_holds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The key is optional in the manifest (``required`` of ``scan_request`` does not name it), so the format of the run folder stays: a run of an
    earlier build of the format has no key and the plain run here has none; a run with a password in the CSV has it, and an earlier build never made
    one (it refused that CSV at the scan)."""
    from tools import run_store

    schema = json.loads((Path(run_store.__file__).resolve().parents[1] / "schemas" / "run-manifest.schema.json").read_text(encoding="utf-8"))
    assert "cases_sha256" not in schema["properties"]["scan_request"]["required"]
    (tmp_path / "plain").mkdir()
    _project, pinned = _scanned(tmp_path, monkeypatch)
    _project, plain = _scanned(tmp_path / "plain", monkeypatch, data="—")
    for root, has_the_key in ((pinned, True), (plain, False)):
        manifest = run_store.read_run(root)["manifest"]
        assert manifest["run_format"] == run_store.RUN_FORMAT == 2 and ("cases_sha256" in manifest["scan_request"]) is has_the_key
    manifest = _manifest(plain)
    run_store._validate_schema("run-manifest.schema.json", manifest)
    run_store._validate_schema("run-manifest.schema.json", {**manifest, "scan_request": {**manifest["scan_request"], "cases_sha256": "sha256:" + "a" * 64}})
    with pytest.raises(ValueError, match="schema validation failed"):
        run_store._validate_schema("run-manifest.schema.json", {**manifest, "scan_request": {**manifest["scan_request"], "cases_sha256": "abc"}})


def test_a_csv_changed_after_the_scan_is_refused_and_not_read_into_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project, root = _scanned(tmp_path, monkeypatch)
    (project / "cases" / "zephyr.csv").write_bytes(csv_row(data=BODY.replace(V, V + "9")).encode("utf-8"))
    code, said = _prepare(root, capsys)
    assert code != 0 and "IMPORT_CSV_CHANGED" in said and _holders(root) == []


def test_a_digest_swapped_in_the_manifest_is_refused_the_journal_binds_the_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project, root = _scanned(tmp_path, monkeypatch)
    changed = csv_row(data=BODY.replace(V, V + "9")).encode("utf-8")
    (project / "cases" / "zephyr.csv").write_bytes(changed)
    manifest = _manifest(root)
    write_sealed(root / "run-manifest.json", manifest, scan_request={**manifest["scan_request"], "cases_sha256": "sha256:" + hashlib.sha256(changed).hexdigest()})
    code, said = _prepare(root, capsys)
    assert code != 0 and "IMPORT_CSV_CHANGED" not in said and V not in said and _holders(root) == []


def _with_docs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, data: str) -> tuple[Path, Path]:
    project = csv_project(tmp_path, csv_row(data=data))
    code, scan = csv_scan(project, monkeypatch, docs=["docs/req.md"])
    assert code == 0, scan
    return project, Path(scan["run_root"])


def test_a_run_with_documents_gives_the_model_a_view_of_the_cases_where_a_value_is_hidden(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tools.step_size import journal_files, stage_inputs

    project, root = _with_docs(tmp_path, monkeypatch, BODY)
    assert _prepare(root, capsys)[0] == 0  # the request makes the view, once, from the bytes the run binds
    files = journal_files(project, root.name, "context-marker:requirements", None)
    assert [path.relative_to(project).as_posix() for path in files if path.suffix == ".csv"] == []  # the file of the user is no file of the step
    [view] = [path for path in files if path.parent.name == "doc-sections"]
    text = view.read_text(encoding="utf-8")
    assert V not in text and "<пароль>" in text and '"row":2' in text and V not in view.name
    found = stage_inputs(root, "context-marker:requirements")
    assert view in [Path(row["path"]) for row in found["files"]] and not any(Path(row["path"]).suffix == ".csv" for row in found["files"]), found
    assert _holders(root) == []


def test_without_a_hidden_value_the_step_reads_the_documents_and_the_csv_as_it_did(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.step_size import journal_files

    project, root = _with_docs(tmp_path, monkeypatch, "—")
    assert journal_files(project, root.name, "context-marker:requirements", None) == [project / "docs" / "req.md", project / "cases" / "zephyr.csv"]
    assert not (root / "doc-sections").exists()


def test_a_view_an_agent_changed_is_written_again_from_the_csv_at_the_next_request(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project, root = _with_docs(tmp_path, monkeypatch, BODY)
    assert _prepare(root, capsys)[0] == 0
    [view] = list((root / "doc-sections").iterdir())
    view.write_text("changed by an agent", encoding="utf-8")
    assert _prepare(root, capsys)[0] == 0
    assert "changed by an agent" not in view.read_text(encoding="utf-8") and V not in view.read_text(encoding="utf-8")
