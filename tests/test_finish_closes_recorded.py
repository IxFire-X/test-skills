"""C20 step 3a: ``finish_closes`` knows an attempt whose result is recorded and not closed.

An ``ingest`` that was cut after the receipt of the result (or, from step 3b, one that leaves the attempt open for the repair) leaves an attempt that ``finish`` closes by the
recorded result; ``finish_closes`` — the word of the hint of ``scan`` (``SCAN_RUN_IN_PROGRESS``) — used to say no, because it read the state of the automation, which says
«the tests are put by materialize, the attempt is closed by ingest»."""
from __future__ import annotations

import pytest

from tests.test_run_scoped_authorization import _the_flow_up_to_the_report
from tools import exec_commands, finalize_attempt


def _cut_after_the_receipt(tmp_path, monkeypatch, capsys):
    from tests.p4_flow import flow_args

    project, run_root, attempt_id, _printed = _the_flow_up_to_the_report(tmp_path, capsys)
    real_finish = exec_commands._finish_ingest
    monkeypatch.setattr(exec_commands, "_finish_ingest", lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("cut after the receipt")))
    with pytest.raises(RuntimeError, match="cut after the receipt"):
        exec_commands.cmd_ingest(flow_args(project, run_root))
    capsys.readouterr()
    monkeypatch.setattr(exec_commands, "_finish_ingest", real_finish)
    return project, run_root, attempt_id


def test_an_attempt_without_a_recorded_result_is_not_one_that_finish_closes(tmp_path, capsys) -> None:
    _project, run_root, attempt_id, _printed = _the_flow_up_to_the_report(tmp_path, capsys)

    assert finalize_attempt.finish_closes(run_root, attempt_id) is False


def test_an_attempt_whose_result_is_recorded_and_not_closed_is_closed_by_finish(tmp_path, monkeypatch, capsys) -> None:
    _project, run_root, attempt_id = _cut_after_the_receipt(tmp_path, monkeypatch, capsys)

    assert finalize_attempt.finish_closes(run_root, attempt_id) is True


def test_a_closed_attempt_is_not_one_that_finish_closes_again(tmp_path, monkeypatch, capsys) -> None:
    from tests.p4_flow import ingest

    project, run_root, attempt_id = _cut_after_the_receipt(tmp_path, monkeypatch, capsys)
    code, _output = ingest(project, run_root, capsys)
    assert code == 0

    assert finalize_attempt._result_recorded(run_root, attempt_id) is False
