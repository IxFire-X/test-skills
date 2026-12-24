"""«Продолжай»: ``status`` with no ``--run`` finds the run itself; it never hands the agent a new run as the next command (v0.11, В14 step 3)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers_project import python_project
from tests.helpers_review import open_review, select_verdict, verdict_file
from tests.helpers_run import generated_run
from tests.test_advice_works import _do
from tests.test_one_command import _pipeline
from tools import open_runs, run_pipeline

DOC = "services/api/docs/feature.md"
ASK_NEW = f"Незаконченных прогонов нет. Начать новый по тем же документам: {DOC}, режим «Только кейсы»?"  # the lead's words (v0.11)
ASK_SEVERAL = "Незаконченных прогонов несколько. Назовите, какой продолжить."
ASK_NOTHING = "Назовите документ с требованиями — начнём новый прогон."


def _scan(capsys: pytest.CaptureFixture[str], project: Path, *flags: str) -> str:
    code, out = _pipeline(capsys, "scan", "--project", project, "--profile", "cases-only-v1", "--module", "services/api", "--docs", DOC, *flags)
    assert code == 0, out
    return out["run_id"]


def _continue(capsys: pytest.CaptureFixture[str], project: Path) -> dict:
    code, out = _pipeline(capsys, "status", "--project", project)
    assert code == 0, out
    return out


def _leave(capsys: pytest.CaptureFixture[str], project: Path, run_id: str) -> None:
    code, out = _pipeline(capsys, "finish", "--project", project, "--run", run_id, "--abandon", "LEFT_BEFORE_REVIEW")
    assert code == 0, out


def _project(tmp_path: Path) -> Path:
    return python_project(tmp_path, runtime=False)


def test_the_one_unfinished_run_is_answered_as_its_status(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path)
    run_id = _scan(capsys, project)

    assert _continue(capsys, project) == run_pipeline.status_result(project.resolve(), run_id)


def test_a_left_run_is_not_continued(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path)
    first = _scan(capsys, project)
    second = _scan(capsys, project, "--new-run")
    _leave(capsys, project, second)

    assert _continue(capsys, project)["run_id"] == first


def test_two_unfinished_runs_are_named_and_the_human_chooses(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path)
    ids = {_scan(capsys, project), _scan(capsys, project, "--new-run")}

    out = _continue(capsys, project)

    assert (out["ask"], out["waiting_for"], out["next"]["verb"]) == (ASK_SEVERAL, "human", None), out
    assert "next_command" not in out and {row["run_id"] for row in out["runs"]} == ids, out
    assert [(row["docs"], row["mode"]) for row in out["runs"]] == [([DOC], "Только кейсы")] * 2, out


def test_with_more_runs_than_are_read_the_person_chooses(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    _scan(capsys, project)
    newest = _scan(capsys, project, "--new-run")
    monkeypatch.setattr(open_runs, "RUNS_SHOWN", 1)

    out = _continue(capsys, project)

    assert out["ask"] == ASK_SEVERAL and [row["run_id"] for row in out["runs"]] == [newest], out


def test_the_command_of_a_named_run_is_its_status(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path)
    _scan(capsys, project)
    _scan(capsys, project, "--new-run")
    row = _continue(capsys, project)["runs"][1]

    code, out = _do(row["command"])

    assert code == 0 and out["run_id"] == row["run_id"], out


def test_no_unfinished_run_offers_the_new_scan_only_after_a_yes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path)
    _leave(capsys, project, _scan(capsys, project))

    out = _continue(capsys, project)

    assert (out["ask"], out["waiting_for"], out["next"]["verb"]) == (ASK_NEW, "human", None), out
    assert "next_command" not in out and "after_yes" in out, out


def test_the_offered_scan_starts_a_new_run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path)
    old = _scan(capsys, project)
    _leave(capsys, project, old)

    code, new = _do(_continue(capsys, project)["after_yes"])

    assert code == 0 and new["run_id"] != old, new


def test_the_offered_scan_carries_no_consent_of_the_old_run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path)
    _leave(capsys, project, _scan(capsys, project, "--accept-self-review", "--no-pause"))

    offered = _continue(capsys, project)["after_yes"]

    assert "--accept-self-review" not in offered and "--no-pause" not in offered, offered


def test_a_run_that_cannot_be_read_does_not_block_the_only_one_that_can(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project = _project(tmp_path)
    good = _scan(capsys, project)
    bad = _scan(capsys, project, "--new-run")
    (project / ".pilot-runs" / bad / "events.jsonl").write_bytes(b"not a journal\n")

    out = _continue(capsys, project)

    assert out["run_id"] == good, out
    assert f"Не читаются, пропущены прогоны: {bad}." in out["warnings"], out


def test_a_project_with_no_run_asks_for_the_document(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = _continue(capsys, _project(tmp_path))

    assert (out["ask"], out["waiting_for"]) == (ASK_NOTHING, "human"), out
    assert "after_yes" not in out and "next_command" not in out, out


def test_a_closed_run_without_its_report_is_continued_by_the_report(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = generated_run(tmp_path)
    assert open_review(run)[0] == 0
    code, reviewed = select_verdict(run, verdict_file(run, "ПРИНЯТО"))
    assert code == 0, reviewed
    _code, closed = _pipeline(capsys, "finish", "--project", run["project"], "--run", run["run_root"].name)
    assert closed["status"] == "ok", closed

    out = _continue(capsys, run["project"])

    assert out["run_id"] == run["run_root"].name and " report " in out["next_command"], out


def test_a_name_of_a_document_is_shown_without_hidden_signs_and_passwords() -> None:
    token = "gh" + "p_" + "A1b2C3d4E5f6G7h8J9k0L1m2"

    assert open_runs.shown_name("docs/a\u202eb\u200b\nc.md") == "docs/ab c.md"
    assert token not in open_runs.shown_name(f"docs/{token}.md")


def test_a_delivery_of_cases_offers_no_run_with_autotests(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    full, cases = ({"profile": profile, "docs": [DOC], **more} for profile, more in (("local-pilot-v1", {"defect": "docs/bug.md"}), ("cases-only-v1", {})))
    runs = [SimpleNamespace(request=request, full=request is full, unfinished=False, closed=False, root=tmp_path) for request in (full, cases)]
    monkeypatch.setattr(open_runs, "found", lambda _project: (runs, []))
    asked = {}
    for whole in (True, False):
        monkeypatch.setattr(run_pipeline.execution_gate, "mode_b_available", lambda whole=whole: whole)
        asked[whole] = run_pipeline._continue_result(tmp_path)
    assert "--defect" in asked[True]["after_yes"] and "--defect" not in asked[False]["after_yes"] and "«Только кейсы»" in asked[False]["ask"], asked


def test_a_request_without_a_document_asks_for_one() -> None:
    from tools import fixes, open_runs

    said = open_runs.no_open({"profile": "cases-only-v1", "docs": []}, "scan")
    assert said["ask"] == fixes.CONTINUE_NOTHING and "after_yes" not in said


def test_the_offer_names_the_description_of_a_defect() -> None:
    said = open_runs.no_open({"profile": "local-pilot-v1", "docs": [], "defect": "docs/bug.md"}, "scan")
    assert "docs/bug.md, режим «Кейсы и автотесты»" in said["ask"] and said["after_yes"] == "scan"


@pytest.mark.parametrize(("other", "said"), [("docs/a.md#Два", True), ("docs/a.md#Один", False), ("docs/b.md#Два", False), ("docs/a.md", False)])
def test_the_end_of_a_run_of_a_section_knows_the_runs_of_the_others(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, other: str, said: bool) -> None:
    from types import SimpleNamespace

    mine = {"run_id": "mine", "scan_request": {"docs": ["docs/a.md#Один"]}}
    runs = [SimpleNamespace(root=tmp_path / name, request={"docs": [doc]}, closed=True, full=False) for name, doc in (("mine", "docs/a.md#Один"), ("theirs", other))]
    monkeypatch.setattr(open_runs, "found", lambda _project: (runs, []))
    assert open_runs.sections_beside(tmp_path, mine) is said


def test_a_neighbour_that_cannot_be_read_now_does_not_refuse_the_end_of_a_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def busy(_project: Path) -> None:
        raise open_runs.JournalRefusal("CONCURRENT_WRITER", "занят")

    monkeypatch.setattr(open_runs, "found", busy)
    assert open_runs.sections_beside(tmp_path, {"run_id": "mine", "scan_request": {"docs": ["docs/a.md#Один"]}}) is False


def test_a_run_of_a_whole_document_looks_at_no_other_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(open_runs, "found", lambda _project: pytest.fail("the other runs are read"))
    assert open_runs.sections_beside(tmp_path, {"run_id": "mine", "scan_request": {"docs": ["docs/a.md"]}}) is False
