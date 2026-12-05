"""The numbers of the review in the summary of the sections are recomputed from the journal of the run: its report file is no source."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.helpers_mode_b import finish_run
from tests.helpers_review import canary_answer, open_with_canaries, submit_review
from tests.test_review_requested import _generated_run
from tools.assemble_sections import assemble
from tools.run_report import build_report

PLANTED = {"acceptance": {"outcome": "REWORK", "generated": 99, "accepted": 0}, "review_canaries": {"seeded": 9, "caught": 9, "missed_classes": []}}


def test_the_numbers_of_the_summary_are_the_report_s_own_and_not_those_of_a_report_file(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    run = _generated_run(tmp_path)
    open_with_canaries(run, monkeypatch)
    submit_review(run, canary_answer(run))
    finish_run(run["project"], run["run_root"], capsys)
    report = build_report(run["project"], run["run_root"].name)[0]
    (run["run_root"] / "report.json").write_text(json.dumps(PLANTED), encoding="utf-8")
    row = json.loads(Path(assemble(run["project"], [run["run_root"].name])["summary"]).read_bytes())["runs"][0]
    assert {key: row[key] for key in ("outcome", "generated", "accepted")} == {key: report["acceptance"][key] for key in ("outcome", "generated", "accepted")}
    assert row["canaries"] == {key: report["review_canaries"][key] for key in ("seeded", "caught", "missed_classes")}
