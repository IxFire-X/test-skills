"""A module in a folder of its own and openspec/ at the root of the project: a change named alone is read as by a module at the root."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers_project import CSV, write_source
from tests.helpers_run import openspec_scan
from tests.test_openspec_marker import _answer_of, _prepare
from tools import run_pipeline, run_scan

BASE, OTHER = "openspec/specs/owners/spec.md", "openspec/specs/billing/spec.md"
CHANGE, ARCHIVED = "openspec/changes/add-search", "openspec/changes/archive/2026-10-01-init"
CASES = "cases/owners.csv"
SCENARIO = "#### Scenario: Ok\n- WHEN saved\n- THEN stored\n"
FILES = {
    BASE: "## Requirements\n### Requirement: Create owner\nThe system SHALL create an owner record.\n" + SCENARIO,
    OTHER: "## Requirements\n### Requirement: Bill owner\nThe system SHALL find the owner record to bill it.\n" + SCENARIO,  # an area the change does not touch: a neighbour
    CHANGE + "/specs/owners/spec.md": "## ADDED Requirements\n### Requirement: Find owner\nThe system SHALL find an owner record.\n" + SCENARIO,
    CHANGE + "/proposal.md": "# Proposal\n\nSearch.\n",
    ARCHIVED + "/specs/owners/spec.md": "## ADDED Requirements\n### Requirement: Create owner\nThe system SHALL create an owner record.\n" + SCENARIO,
    CASES: CSV,
}
LAYOUTS = ("", "backend/")  # the module at the root of the project, and in a folder of its own


def _project(tmp_path: Path, module: str) -> Path:
    project = tmp_path / (module.strip("/") or "root") / "project"
    code = {module + "pyproject.toml": '[project]\nname = "owners"\nversion = "1"\n', module + "app/owners.py": "def find(owner):\n    return owner\n"}
    for path, text in {**FILES, **code}.items():
        write_source(project, path, text)
    return project


def _said(scan: dict) -> list[str]:
    """The lines of scan about OpenSpec, but the one that lists the files of changes it does not take: a module in a folder of its own does not hold them at all."""
    return sorted(line for line in scan.get("warnings") or [] if ("OpenSpec" in line or "openspec" in line) and "не применяются" not in line)


def test_a_change_named_alone_gives_the_same_requirements_and_neighbours(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    read = []
    for module in LAYOUTS:
        scan = openspec_scan(_project(tmp_path, module), monkeypatch, [CHANGE])
        root = Path(scan["run_root"])
        _prepare(root, "context-marker:requirements", capsys)
        answer = _answer_of(root, scan["attempt_id"])
        read.append((answer["artifacts"]["analytics_documentation"], answer["warnings"], _said(scan)))
    assert read[0] == read[1] and any("Bill owner" in line for line in read[0][1])


@pytest.mark.parametrize(("docs", "cases", "code"), [([CHANGE], CASES, 2), ([ARCHIVED], CASES, 2), ([BASE, ARCHIVED], CASES, 0)],
                         ids=["a change with cases", "an archive without its spec.md", "an update by an archive"])
def test_a_scan_with_cases_answers_the_same(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, docs: list[str], cases: str, code: int) -> None:
    said = []
    for module in LAYOUTS:
        payload = openspec_scan(_project(tmp_path, module), monkeypatch, docs, expect=code, cases=cases)
        said.append((payload.get("reason"), payload.get("detail"), _said(payload)))
    assert said[0] == said[1]


def test_a_specification_the_rules_leave_out_is_not_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    said = []
    for module in LAYOUTS:
        project = _project(tmp_path, module)
        write_source(project, BASE, FILES[BASE] + "password = \"Zq9!vT4#kL2$mN7p\"\n")
        write_source(project, CHANGE + "/specs/owners/spec.md", "## MODIFIED Requirements\n### Requirement: Create owner\nThe system SHALL create an owner record at once.\n" + SCENARIO)
        said.append(openspec_scan(project, monkeypatch, [CHANGE], expect=2)["detail"])
    assert said[0] == said[1] and BASE in said[0]


def test_a_run_begun_without_them_sees_no_change_of_its_inventory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path, "backend/")
    with monkeypatch.context() as then:
        then.setattr(run_scan, "_openspec_beside", lambda _project, _named: [])  # the scan of 0.10.1
        scan = openspec_scan(project, then, [CHANGE])
    said: list[dict] = []
    monkeypatch.setattr(run_pipeline, "_print", said.append)
    status = ["status", "--project", str(project), "--run", scan["run_id"]]
    run_pipeline.main(status)
    write_source(project, CHANGE + "/specs/owners/spec.md", "## ADDED Requirements\n### Requirement: Other\nThe system SHALL do else.\n" + SCENARIO)
    run_pipeline.main(status)
    assert [payload["stop_reason"] for payload in said] == [None, "EVIDENCE_UNVERIFIED"]  # the second: the check of the inputs is live
