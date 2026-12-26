"""The words of the human with which he leaves a requirement out (``reason`` of ``submit --stage scope``) leave the package by the one rule of the secrets that every other word of the
marking leaves by (``secret_rules.shown_words``): recorded once, so that the decision, the plan, the view of the review and the report all hold them as they may be shown."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.helpers_run import published_plan_of, shared_paused_run, submit_plan, submit_scope
from tools import scope_pause, secret_rules

SECRET = "Zq7!mK2pXw"
REASON = f"дубль; пароль: {SECRET} не менять"


def _excluded(tmp_path: Path, capsys: pytest.CaptureFixture[str], reason: str) -> tuple[Path, str, dict]:
    root, attempt_id, _baseline, _receipts = shared_paused_run(tmp_path)
    code, payload = submit_scope(capsys, root, {"decision": "exclude", "excluded": ["SREQ-batch-a-001"], "reason": reason})
    assert code == 0, payload
    return root, attempt_id, payload


def test_the_decision_holds_the_words_that_read_as_a_secret_as_hidden(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, attempt_id, payload = _excluded(tmp_path, capsys, REASON)
    recorded = (root / "artifacts" / attempt_id / scope_pause.DECISION_NAME).read_text(encoding="utf-8")
    assert SECRET not in recorded and SECRET not in json.dumps(payload, ensure_ascii=False)
    assert scope_pause.read_decision(root, attempt_id)["excluded"] == [{"source_requirement_id": "SREQ-batch-a-001", "reason": secret_rules.SECRET_WORDS}]


def test_the_plan_and_the_report_do_not_carry_the_words(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools.run_report import build_report, render_markdown

    root, attempt_id, _payload = _excluded(tmp_path, capsys, REASON)
    code, planned = submit_plan(capsys, root)
    assert code == 0, planned
    assert published_plan_of(root, attempt_id)["out_of_scope"] == [{"source_requirement_id": "SREQ-batch-a-001", "reason": secret_rules.SECRET_WORDS}]
    report, _warnings = build_report(root.parent.parent, root.name)
    assert SECRET not in json.dumps(report, ensure_ascii=False) and SECRET not in render_markdown(report)
    assert secret_rules.SECRET_WORDS in render_markdown(report)


def test_the_words_that_are_no_secret_stay_as_they_were_said(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, attempt_id, _payload = _excluded(tmp_path, capsys, "дубль   требования\n  FR-01")
    assert scope_pause.read_decision(root, attempt_id)["excluded"][0]["reason"] == "дубль требования FR-01"


def test_a_secret_after_the_two_hundredth_character_is_read_before_the_cut(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, attempt_id, _payload = _excluded(tmp_path, capsys, "дубль " * 40 + REASON)
    assert scope_pause.read_decision(root, attempt_id)["excluded"][0]["reason"] == secret_rules.SECRET_WORDS


def test_the_answer_again_is_the_same_decision(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, _attempt_id, _payload = _excluded(tmp_path, capsys, REASON)
    code, payload = submit_scope(capsys, root, {"decision": "exclude", "excluded": ["SREQ-batch-a-001"], "reason": REASON})
    assert code == 0, payload  # not a conflict with the record: the same words are hidden the same way


def test_the_hidden_words_are_no_secret_to_the_rule_again() -> None:
    assert secret_rules.shown_words(secret_rules.SECRET_WORDS) == secret_rules.SECRET_WORDS
