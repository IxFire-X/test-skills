"""RV: `published/` holds only the outcome of the review — the import CSV exists for an accepted set alone; a rejected set
and a run closed without a verdict leave a status file (REJECTED / UNREVIEWED) with a header, never a CSV."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tests.test_closure_deadlocks import _run
from tests.test_review_requested import _generated_run
from tests.test_review_two_commands import _bundles, _cycle, _open, _select_verdict, _verdict
from tools import orchestrate_test_case_revision as orchestrate, pilot_state, publish_test_case_bundle as bundle, review_steps


@pytest.fixture(autouse=True)
def _no_rework(monkeypatch: pytest.MonkeyPatch) -> None:
    """The set a review rejects whole is what these tests look at; with the rework on, one case of two sent back goes to the rework (test_rework_stage)."""
    monkeypatch.setattr(orchestrate, "rework_rounds", lambda *_args: 0)
    monkeypatch.setattr(review_steps, "rework_rounds", lambda *_args: 0)


def _files(run: dict, pattern: str) -> list[Path]:
    return sorted(Path(_bundles(run)).glob(pattern))


def _rejected_run(tmp_path: Path, message: str | None = None) -> dict:
    run = _generated_run(tmp_path)
    assert _open(run)[0] == 0
    answer = Path(_verdict(run, "ТРЕБУЕТ ДОРАБОТКИ"))
    if message is not None:
        answer.write_text(answer.read_text(encoding="utf-8").replace("Нужна доработка.", message), encoding="utf-8")
    code, selected = _select_verdict(run, str(answer))
    assert code == 0, selected
    return run


def test_prepare_writes_no_import_csv_before_the_verdict(tmp_path: Path) -> None:
    run = _generated_run(tmp_path)
    assert _open(run)[0] == 0
    assert _files(run, "*.csv") == [] and _files(run, "*.json") == []


def test_an_accepted_set_has_the_import_csv(tmp_path: Path) -> None:
    run = _generated_run(tmp_path)
    assert _open(run)[0] == 0
    assert _select_verdict(run, _verdict(run))[0] == 0
    assert len(_files(run, "*.zephyr-scale.csv")) == 1 and len(_files(run, "*.json")) == 1


def test_a_rejected_set_has_no_csv_and_a_rejected_file_with_the_blocking_finding(tmp_path: Path) -> None:
    run = _rejected_run(tmp_path)
    assert _files(run, "*.csv") == []
    markdown, html = _files(run, "*.REJECTED.md"), _files(run, "*.REJECTED.html")
    assert len(markdown) == len(html) == 1
    text = markdown[0].read_text(encoding="utf-8")
    assert text.startswith("> **ОТКЛОНЁН РЕВЬЮЕРОМ") and "REVIEW_REJECTED" in text and "Нужна доработка." in text
    page = html[0].read_text(encoding="utf-8")
    assert "<body><div" in page and "ОТКЛОНЁН РЕВЬЮЕРОМ" in page and "REVIEW_REJECTED" in page


def test_the_outcome_of_a_rejected_set_names_the_file_that_lies_there(tmp_path: Path) -> None:
    """The person was told «файл для Zephyr не создан» and nothing of the file with the words of the reviewer."""
    from tools.review_canaries import recorded_answer

    run = _rejected_run(tmp_path)
    root, attempt_id = Path(run["run_root"]), run["attempt_id"]
    named = orchestrate.acceptance_summary(root, attempt_id, recorded_answer(root, attempt_id))["files"]["rejected"].partition(",")[0]
    assert (root / named).is_file() and named.endswith(".REJECTED.html")


def test_the_reviewer_text_is_escaped_in_both_files(tmp_path: Path) -> None:
    run = _rejected_run(tmp_path, "<script>alert(1)</script></body> **x**")
    html = _files(run, "*.REJECTED.html")[0].read_text(encoding="utf-8")
    markdown = _files(run, "*.REJECTED.md")[0].read_text(encoding="utf-8")
    assert "<script>alert(1)" not in html and "&lt;script&gt;alert(1)" in html and html.count("</body>") == 1
    assert not re.search(r"(?<!\\)<script>", markdown) and "\\</body>" in markdown and "&lt;" not in markdown


def test_a_run_closed_without_a_verdict_leaves_an_unreviewed_file_and_no_csv(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = _generated_run(tmp_path)
    assert _open(run)[0] == 0
    code, aborted = _cycle("submit", run, "--abort", "REVIEW_UNUSABLE")
    assert code == 0, aborted
    capsys.readouterr()
    _code, closed = _run(capsys, "finish", run["project"], run["run_root"])
    assert len(closed["unreviewed_files"]) == 2, closed  # the closure itself is negative (exit 1): nothing was reviewed
    assert _files(run, "*.csv") == [] and len(_files(run, "*.UNREVIEWED.html")) == 1
    assert _files(run, "*.UNREVIEWED.md")[0].read_text(encoding="utf-8").startswith("> **НЕ ПРОВЕРЕН РЕВЬЮЕРОМ")
    assert "<body><div" in _files(run, "*.UNREVIEWED.html")[0].read_text(encoding="utf-8")


def test_a_repeated_finish_keeps_the_unreviewed_file_another_version_wrote(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = _generated_run(tmp_path)
    assert _open(run)[0] == 0 and _cycle("submit", run, "--abort", "REVIEW_UNUSABLE")[0] == 0
    capsys.readouterr()
    _code, first = _run(capsys, "finish", run["project"], run["run_root"])
    [markdown] = _files(run, "*.UNREVIEWED.md")
    markdown.write_bytes(markdown.read_bytes() + b"\n")
    former = markdown.read_bytes()
    _code, again = _run(capsys, "finish", run["project"], run["run_root"])
    assert again["status"] == "ok" and again["unreviewed_files"] == first["unreviewed_files"], again
    assert markdown.read_bytes() == former


def test_submit_again_after_the_set_was_written_but_not_journaled_finishes_the_job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = _generated_run(tmp_path)
    assert _open(run)[0] == 0
    answer = _verdict(run)
    with monkeypatch.context() as patch:
        patch.setattr(pilot_state, "publish_effective_canonical", lambda *a, **k: (_ for _ in ()).throw(ValueError("crash")))
        assert _select_verdict(run, answer)[0] == 2
    written = {path.name: path.read_bytes() for path in _files(run, "*.*")}
    assert any(name.endswith(".zephyr-scale.csv") for name in written)
    code, again = _select_verdict(run, answer)
    assert code == 0 and again["result"]["status"] == "EFFECTIVE_SELECTED", again
    assert {path.name: path.read_bytes() for path in _files(run, "*.*") if path.name in written} == written
    from tools.pilot_state import read_effective_canonical

    assert read_effective_canonical(run["run_root"], run["attempt_id"])["document_digest"]


def test_a_file_that_is_not_the_set_blocks_the_publication_of_the_accepted_set(tmp_path: Path) -> None:
    run = _generated_run(tmp_path)
    assert _open(run)[0] == 0
    answer = _verdict(run)
    (Path(_bundles(run))).mkdir(exist_ok=True)
    (Path(_bundles(run)) / "TCDOC-pilot.r1.json").write_bytes(b"{}")
    code, refused = _select_verdict(run, answer)
    assert code == 2 and refused["code"] == "ORCHESTRATION_PUBLICATION", refused
    assert _files(run, "*.csv") == []


def _report(run: dict) -> tuple[dict, str]:
    from tools.run_report import write_report

    write_report(run["project"], run["run_root"].name)
    return json.loads((run["run_root"] / "report.json").read_text(encoding="utf-8")), (run["run_root"] / "report.md").read_text(encoding="utf-8")


def test_a_report_of_a_run_without_a_terminal_result_does_not_call_an_independent_review_self(tmp_path: Path) -> None:
    run = _generated_run(tmp_path)
    assert _open(run)[0] == 0 and _select_verdict(run, _verdict(run, "ПРИНЯТО"))[0] == 0
    assert not list(run["run_root"].glob("closure/*/terminal.json"))  # an ingest that refused leaves no finish
    report, markdown = _report(run)
    assert report["reviewer_isolation_state"] == "verified" and "SELF" not in markdown


def test_status_report_and_the_reviewer_step_work_before_the_verdict_with_no_set_on_disk(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = _generated_run(tmp_path)
    assert _open(run)[0] == 0
    assert _files(run, "*.json") == []
    code, status = _run(capsys, "status", run["project"], run["run_root"])
    assert code == 0 and status["status"] == "ok", status
    from tools.step_size import request_files

    inputs = request_files(run["run_root"], "tc-reviewer:canonical")  # the list of reading of the reviewer's step: every input found
    assert not inputs.get("unresolved"), inputs
    report, markdown = _report(run)
    reviewer = next(call for call in report["model_calls"] if call["stage"] == "tc-reviewer:canonical")
    assert reviewer["size_complete"] and report["canon"]["cases"] > 0 and "кандидат" in markdown and "канона нет" not in markdown


def test_finish_and_report_after_a_rejection_count_the_cases_of_the_candidate(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools.orchestrate_test_case_revision import journal_assembly

    run = _rejected_run(tmp_path)
    cases = len(journal_assembly(run["run_root"], run["attempt_id"])[0]["test_cases"])
    _code, closed = _run(capsys, "finish", run["project"], run["run_root"])
    assert closed["status"] == "ok" and "unreviewed_files" not in closed, closed
    report, _markdown = _report(run)
    assert report["canon"]["cases"] == cases and report["counts"]["cases"] == cases
    assert _files(run, "*.csv") == [] and len(_files(run, "*.UNREVIEWED.*")) == 0


def test_a_preview_without_the_body_tag_is_refused_not_published_without_the_header(monkeypatch: pytest.MonkeyPatch) -> None:
    document = json.loads((Path(__file__).resolve().parents[1] / "docs" / "examples" / "petclinic-owner-lifecycle" / "cases.json").read_text(encoding="utf-8"))
    real = bundle._render_html_preview_validated
    monkeypatch.setattr(bundle, "_render_html_preview_validated",
                        lambda *args: type("Page", (), {"payload": real(*args).payload.replace(b"<body>", b'<body class="x">')})())
    with pytest.raises(ValueError, match="STATUS_HEADER_NOT_PLACED"):
        bundle.status_payloads(document, bundle._PROFILE, "REJECTED")


def test_the_notes_of_a_rejected_set_hold_no_control_error_and_name_the_case_by_its_number(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Four of ten notes were of the errors the package had put in for the reviewer: the person looked for them in cases that have none."""
    from tools import review_canaries

    run = _rejected_run(tmp_path)
    root, attempt_id = Path(run["run_root"]), run["attempt_id"]
    document = orchestrate.journal_assembly(root, attempt_id)[0]
    case = str(document["test_cases"][0]["case_id"])
    document = {**document, "test_cases": [*document["test_cases"], {**document["test_cases"][0], "case_id": "TC-OTHER"}]}
    report = {"findings": [{"severity": "BLOCKING", "code": "REAL", "related_ids": [case], "message": "a"}, {"severity": "BLOCKING", "code": "PLANTED", "related_ids": [case], "message": "b"}]}
    monkeypatch.setattr(review_canaries, "canary_finding", lambda _canaries, row, named: row["code"] == "PLANTED" and named == {case})  # asked of the cases the finding names, not of the whole set
    [note] = orchestrate._blocking_notes(report, root, attempt_id, document)
    assert note.startswith("REAL (ТК-1 «Проверка»)")


def test_a_file_of_the_project_edited_after_the_scan_takes_no_case_from_the_person(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = _generated_run(tmp_path)
    assert _open(run)[0] == 0 and _cycle("submit", run, "--abort", "REVIEW_UNUSABLE")[0] == 0
    read = {row["project_path"] for path in Path(run["run_root"]).rglob("*.json") for row in _context_rows(path)}
    assert read
    for name in read:
        (Path(run["project"]) / name).write_bytes((Path(run["project"]) / name).read_bytes() + b"\n")
    capsys.readouterr()
    _code, closed = _run(capsys, "finish", run["project"], run["run_root"])
    assert len(closed.get("unreviewed_files") or []) == 2, closed


def _context_rows(path: Path) -> list[dict]:
    value = json.loads(path.read_text(encoding="utf-8"))
    rows = value.get("files") if isinstance(value, dict) else None
    return [row for row in rows if isinstance(row, dict) and "project_path" in row] if isinstance(rows, list) else []
