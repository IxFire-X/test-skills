"""A spoilt file of the run is said as it is: not as a wrong step of the agent."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests import test_profile_flows as flows
from tests.helpers_project import csv_project
from tests.helpers_run import csv_scan
from tests.test_carry_flow import pack  # noqa: F401 — a fixture, taken by its name
from tools import run_pipeline


def _asked(project: Path, run: str, verb: str, capsys: pytest.CaptureFixture[str]) -> dict:
    capsys.readouterr()
    run_pipeline.main([verb, "--project", str(project), "--run", run])
    return json.loads(capsys.readouterr().out)


@pytest.fixture()
def scanned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str]:
    project = csv_project(tmp_path)
    _code, scan = csv_scan(project, monkeypatch)
    monkeypatch.undo()  # the scan takes the printing: the commands below print as they do
    return project, scan["run_id"]


@pytest.mark.parametrize(("spoilt", "verb"), [("attempts/*.json", "report"), ("run-manifest.json", "status"), ("run-manifest.json", "finish")],
                         ids=["the attempt at report", "the manifest at status", "the manifest at finish"])
def test_a_spoilt_file_of_the_run_ends_it_in_words(scanned: tuple[Path, str], capsys: pytest.CaptureFixture[str], spoilt: str, verb: str) -> None:
    project, run = scanned
    next((project / ".pilot-runs" / run).glob(spoilt)).write_bytes(b"{")
    refused = _asked(project, run, verb, capsys)
    assert refused["family"] == "STOP_NEW_RUN" and "не читается" in refused["human"] and "--new-run" in refused["fix"], refused


def test_a_run_that_is_not_there_is_a_wrong_name_as_before(scanned: tuple[Path, str], capsys: pytest.CaptureFixture[str]) -> None:
    project, _run = scanned
    refused = _asked(project, "0" * 32, "status", capsys)
    assert refused["code"] == "EXECUTION_COORDINATES" and refused["family"] == "FOLLOW_NEXT" and "не читается" not in refused["human"], refused


def test_a_spoilt_file_of_a_closed_run_is_said_by_report_and_status(pack, tmp_path_factory: pytest.TempPathFactory, capsys: pytest.CaptureFixture[str]) -> None:  # noqa: F811 — the fixture imported above
    run = flows._front(pack, tmp_path_factory.mktemp("record"), "cases-only-v1", requirements=1, tail="")
    flows._cases_to_effective(pack, run)
    project, root = run["project"], run["run_root"]
    _asked(project, root.name, "finish", capsys)
    for spoilt, verb in (("closure/*/terminal.json", "status"), ("baselines/*.json", "report")):
        next(root.glob(spoilt)).write_bytes(b"{")
        refused = _asked(project, root.name, verb, capsys)
        assert refused["code"] == "INPUT_INVALID" and refused["family"] == "STOP_NEW_RUN" and "не читается" in refused["human"], (verb, refused)
