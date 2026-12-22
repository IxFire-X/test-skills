"""A source larger than one batch does not stop a run of cases only: it is left out and named, in the answer of ``scan``, in ``ready`` and in the report.  The file the person
names in ``--target`` stops as before, and so does a run with autotests."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.helpers_project import python_project
from tests.test_f3_scan_finish import _cut_scan, _pipeline, _scan_argv
from tests.test_scan_plan_table import _scan
from tools import ready, run_report

DOCS = ["services/api/docs/feature.md"]
BIG = "services/api/src/big.py"
TEXT = "X = 1\n" * 60_000  # 360 000 B, over the 256 KiB of a batch


def _project(tmp_path: Path) -> Path:
    project = python_project(tmp_path, runtime=True)
    (project / BIG).write_text(TEXT, encoding="utf-8")
    return project


def _said(answer: dict) -> list[str]:
    return [line for line in answer.get("warnings", []) if BIG in line and "limits.context_batch_bytes" in line]


@pytest.mark.parametrize("target", [None, "src"], ids=["no target", "a folder of the target"])
def test_a_run_of_cases_only_leaves_a_large_source_out_and_names_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: str | None) -> None:
    code, answer = _scan(_project(tmp_path), monkeypatch, docs=DOCS, module="nested", target=target)
    assert code == 0 and answer["context_skipped"]["by_reason"]["CONTEXT_TOO_LARGE"]["files"] == 1 and _said(answer), answer


def test_the_file_named_in_target_stops_as_before(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, answer = _scan(_project(tmp_path), monkeypatch, docs=DOCS, module="nested", target="src/big.py")
    assert code == 2 and answer["code"] == "CONTEXT_FILE_TOO_LARGE", answer


@pytest.mark.parametrize("profile, status, level", [("cases-only-v1", "READY", "WARN"), ("local-pilot-v1", "BLOCKED", "STOP")])
def test_ready_names_it_and_stops_only_a_run_with_autotests(tmp_path: Path, profile: str, status: str, level: str) -> None:
    report = ready.check(_project(tmp_path), DOCS, profile, "nested")
    rows = [row for row in report["checks"] if BIG in row["message"]]
    assert report["status"] == status and [row["level"] for row in rows] == [level], report["checks"]


def test_the_report_names_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    _code, answer = _scan(project, monkeypatch, docs=DOCS, module="nested")
    report, _warnings = run_report.build_report(project, answer["run_id"])
    assert [line for line in run_report.render_markdown(report).splitlines() if "src/big.py" in line.replace("\\", "") and "limits.context_batch_bytes" in line.replace("\\", "")]


def test_when_nothing_else_is_left_the_advice_is_the_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    (project / "services/api/src/app.py").unlink()
    code, answer = _scan(project, monkeypatch, docs=DOCS, module="nested")
    assert code == 2 and answer["code"] == "CONTEXT_ALL_SKIPPED" and "limits.context_batch_bytes" in answer["fix"], answer


def test_a_cut_scan_is_finished_with_the_same_large_source_left_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tests import test_f3_scan_finish

    made = test_f3_scan_finish._two_batch_project
    monkeypatch.setattr(test_f3_scan_finish, "_two_batch_project", lambda root: _with_big(made(root)))
    project, _expected, _cut = _cut_scan(tmp_path, monkeypatch, capsys, 2)
    code, answer = _pipeline(capsys, _scan_argv(project))
    assert code == 0 and answer.get("resumed") is True and _said(answer), answer


def _with_big(project: Path) -> Path:
    (project / BIG).write_text("X = 1\n" * 300, encoding="utf-8")  # over the 1024 B of a batch of this project
    return project
