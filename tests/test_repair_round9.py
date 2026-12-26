"""C20 switch-on, the two findings of the live run on a real record: the quotation of a model is in the report only where a second model confirmed it, the warnings of the repairer are for the person."""
from __future__ import annotations

import pytest

from tools import model_records, repair_circle as rc, run_journal
from tools.run_report import _repair_lines

QUOTE = "a quotation of the requirement"


def _found(**over) -> dict:
    verdict = {"group": "G1", "side": "application", "case_id": "TC-1", "quote": QUOTE, "count": 3, "class": "setup", "answer_code": 403, "of": "requirement", "unchanged": True,
               "reviewer": None}
    return {"state": {"generator": "ответил", "reviewer": "не просили", "files": 0, "verdict": None, "disagree": []}, "verdicts": [verdict], "files": [], "shared": [], "self": None, **over}


def _text(found: dict) -> str:
    return "\n".join(_repair_lines({"repair": found}))


def _with_reviewer(agree: bool | None) -> dict:
    found = _found()
    found["verdicts"][0]["reviewer"] = {"agree": agree, "reason": "the second model's reason"}
    found["state"] = {**found["state"], "reviewer": "ответил", "verdict": "ПРИНЯТЬ" if agree else "ОТКЛОНИТЬ"}
    return found


def test_the_quotation_is_not_in_the_report_where_no_second_model_saw_it() -> None:
    text = _text(_found())

    assert QUOTE not in text and "Вторая модель: не проверяла" in text


def test_the_quotation_is_not_in_the_report_where_the_second_model_was_asked_and_did_not_answer() -> None:
    asked = _found()
    asked["state"] = {**asked["state"], "reviewer": "спросили"}

    assert QUOTE not in _text(asked) and "Вторая модель: ответа нет" in _text(asked)


def test_the_quotation_is_in_the_report_where_the_second_model_agreed() -> None:
    text = _text(_with_reviewer(True))

    assert QUOTE in text and "Вторая модель: согласна" in text


def test_the_quotation_is_not_in_the_report_where_the_second_model_did_not_agree() -> None:
    text = _text(_with_reviewer(False))

    assert QUOTE not in text and "Вторая модель: не согласна: the second model's reason" in text


def test_the_warnings_of_the_repairer_are_in_the_report() -> None:
    text = _text(_found(warnings=["решение за человеком: подтвердить `/api` как контракт", "второе замечание"]))

    assert "замечание правщика (слова модели): решение за человеком: подтвердить `/api` как контракт" in text and "замечание правщика (слова модели): второе замечание" in text


def test_the_report_names_only_three_warnings_and_counts_the_rest() -> None:
    text = _text(_found(warnings=[f"w{number}" for number in range(5)]))

    assert "замечание правщика (слова модели): w2" in text and "w3" not in text and "ещё замечаний правщика: 2" in text


def test_a_long_warning_is_cut_and_a_marked_one_is_plain_text() -> None:
    marked = "[a](http" + "://b)"  # split: the package keeps no plain address (test_build_style)
    text = _text(_found(warnings=["x" * 900, marked]))

    assert "x" * 900 not in text and "x" * 400 in text and marked not in text


def _journal(monkeypatch: pytest.MonkeyPatch, answer: dict, warnings: list) -> None:
    events = [{"attempt_id": "A", "stage_instance_id": rc.GENERATOR_STAGE, "event_type": "MODEL_RESPONSE_RECEIVED", "artifact_digest": "sha256:" + "a" * 64}]
    monkeypatch.setattr(run_journal, "derive_state", lambda root: {"events": events})
    monkeypatch.setattr(model_records, "read_model_stage_artifact", lambda root, attempt, stage, digest: {"artifact": {"artifacts": answer, "warnings": warnings}})
    monkeypatch.setattr(rc, "_self_review", lambda root, attempt: None)


def test_the_facts_of_the_report_hold_the_warnings_of_the_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    _journal(monkeypatch, {"verdicts": [], "files": []}, ["w1", "w2"])
    monkeypatch.setattr(rc, "_read_context", lambda project, root, attempt: {"document": {"groups": [], "groups_omitted": 0, "selected_count": 0}, "rows": [], "requirements": {}, "before": {}, "tables": {"names": {}}, "groups": [], "language": "java"})
    monkeypatch.setattr(rc, "_shared_helpers", lambda context, answer, given: [])

    assert rc.report_facts("project", "root", "A")["warnings"] == ["w1", "w2"]


def test_the_facts_of_the_report_hold_the_warnings_where_the_context_does_not_read(monkeypatch: pytest.MonkeyPatch) -> None:
    _journal(monkeypatch, {"verdicts": [], "files": []}, ["w1"])

    def unreadable(project, root, attempt):
        raise OSError("gone")

    monkeypatch.setattr(rc, "_read_context", unreadable)

    assert rc.report_facts("project", "root", "A")["warnings"] == ["w1"]
