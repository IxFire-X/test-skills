"""The advice to repeat an earlier run stands beside each row of ``ready``: the earlier runs are searched once for the command."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.helpers_run import shared_parts_run
from tests.test_marker_parts import _publish_requirements
from tools import carry, carry_records, run_pipeline, step_limits


def test_status_searches_the_earlier_runs_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(step_limits, "DEFAULT_WINDOW", 0)  # one receipt a part: three parts ready
    root, attempt_id, baseline, _receipts = shared_parts_run(tmp_path)
    _publish_requirements(root, attempt_id, baseline)
    searches, real = [], carry.earlier_runs
    for module in (carry_records, carry):  # the pause and the choice ask the first, the carry the second
        monkeypatch.setattr(module, "earlier_runs", lambda *args, **kwargs: searches.append(1) or real(*args, **kwargs))

    assert run_pipeline.main(["status", "--project", str(root.parent.parent), "--run", root.name]) == 0

    said = json.loads(capsys.readouterr().out)
    assert len([row for row in said["ready"] if row["verb"] == "prepare"]) > 1 and len(searches) == 1, said
