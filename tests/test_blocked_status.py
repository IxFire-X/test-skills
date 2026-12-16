"""С19: ``BLOCKED`` is the answer only when nothing can be automated; a refusal names the cases that can be, and its advice is an answer that is taken."""
from __future__ import annotations

from tests.helpers_short import full_rows, generated, shaped_document
from tools import automation_acceptance
from tools.automation_validation import validate_automation_artifact

BLOCKER, MANUAL, READY = {"blocked": [1]}, {"manual": [1]}, {"steps": [1]}
NOTE = {"path": "/artifacts", "code": "AUTOMATION_BLOCKED", "message": "Шаг заблокирован."}


def _rows(artifact: dict, document: dict) -> list[dict]:
    """What is refused at submit for the document: the checks of the validator and the row of the table that judges a new answer only."""
    return validate_automation_artifact(artifact, document) + automation_acceptance._blocked({"value": artifact, "document": document})


def _blocked(document: dict) -> dict:
    answer = generated(document)
    answer["artifacts"].update(automation_status="BLOCKED", generated_files=[], generated_symbols=[], diagnostics=[NOTE])
    return answer


def _generated(document: dict, ready: tuple[str, ...], excluded: list[str] | None = None) -> dict:
    """GENERATED over the ``ready`` cases (one test each); ``excluded`` None leaves ``excluded_cases`` out, as an answer made before the field."""
    methods = {case_id: ("FILE-1", f"SYMBOL-{case_id[-3:]}") for case_id in ready}
    answer = generated(document, {"FILE-1": "".join(f"def test_{case_id[-3:]}():\n    assert True\n\n\n" for case_id in ready)}, methods)
    answer["artifacts"]["implementation_relations"] = full_rows(document, methods)
    if excluded is not None:
        answer["artifacts"]["excluded_cases"] = [{"case_id": case_id} for case_id in excluded]
    return answer


def _fix(rows: list[dict], code: str) -> str:
    return next((row.get("fix", "") for row in rows if row["code"] == code), "")


def test_a_blocker_beside_cases_that_are_all_manual_is_blocked_as_before() -> None:
    document = shaped_document(BLOCKER, MANUAL, MANUAL)
    assert _rows(_blocked(document), document) == []


def test_a_blocker_at_every_case_is_blocked_as_before() -> None:
    document = shaped_document(BLOCKER, BLOCKER)
    assert _rows(_blocked(document), document) == []


def test_blocked_beside_a_case_with_a_step_to_automate_is_refused_and_names_only_such_a_case() -> None:
    document = shaped_document(BLOCKER, MANUAL, READY)
    rows = _rows(_blocked(document), document)
    assert [(row["path"], row["code"]) for row in rows] == [("/artifacts/automation_status", "AUTOMATION_BLOCKED_PARTIAL")]
    fix = _fix(rows, "AUTOMATION_BLOCKED_PARTIAL")
    assert "TC-batch-a-003" in fix and "TC-batch-a-002" not in fix and "TC-batch-a-001" not in fix, fix


def test_the_cases_a_refusal_names_stop_at_twelve() -> None:
    document = shaped_document(BLOCKER, *[READY] * 14)
    fix = _fix(_rows(_blocked(document), document), "AUTOMATION_BLOCKED_PARTIAL")
    assert "TC-batch-a-013" in fix and "TC-batch-a-014" not in fix and "и ещё 2" in fix, fix


def test_the_advice_over_cases_to_automate_is_an_answer_the_next_check_takes() -> None:
    document = shaped_document(BLOCKER, READY, READY)
    ready = ("TC-batch-a-002", "TC-batch-a-003")
    rows = _rows(_generated(document, ready), document)
    fix = _fix(rows, "AUTOMATION_BLOCKER_REQUIRES_BLOCKED")
    assert "GENERATED" in fix and "excluded_cases" in fix and "TC-batch-a-002" in fix, fix
    assert _rows(_generated(document, ready, ["TC-batch-a-001"]), document) == []  # what the fix asks, done


def test_the_advice_with_nothing_to_automate_is_blocked_and_that_answer_is_taken() -> None:
    document = shaped_document(BLOCKER, MANUAL, MANUAL)
    rows = _rows(_generated(document, ()), document)
    fix = _fix(rows, "AUTOMATION_BLOCKER_REQUIRES_BLOCKED")
    assert "автоматизировать нечего" in fix and "BLOCKED" in fix and "excluded_cases не нужен" in fix, fix
    assert _rows(_blocked(document), document) == []


# --- круг 2: one refusal advises one status ---------------------------------------------------------------------------------------

import itertools  # noqa: E402

import pytest  # noqa: E402

from tools import stage_steps  # noqa: E402
from tools.canonical_document import automatable_cases, blocked_cases  # noqa: E402
from tools.pilot_state import ModelStageArtifactInvalid  # noqa: E402

ADVISES = {  # the status a row asks for (a row that only describes a content, or the order of a list, asks for none)
    "AUTOMATION_BLOCKED_CONTENT": "BLOCKED", "AUTOMATION_NOTHING_TO_AUTOMATE": "BLOCKED",
    "AUTOMATION_BLOCKED_PARTIAL": "GENERATED", "AUTOMATION_BLOCKED_WITHOUT_BLOCKER": "GENERATED", "AUTOMATION_EXCLUSION_MISSING": "GENERATED",
}
SHAPES = {"blocker+ready": (BLOCKER, READY), "blocker+manual": (BLOCKER, MANUAL), "blocker+blocker": (BLOCKER, BLOCKER), "ready+manual": (READY, MANUAL),
          "blocker+manual+ready": (BLOCKER, MANUAL, READY)}


def _answer(document: dict, status: str, filled: bool, note: bool, excluded: list[str] | None) -> dict:
    ready = tuple(automatable_cases(document)) if filled else ()
    answer = _generated(document, ready, excluded) if ready else _blocked(document)
    answer["artifacts"].update(automation_status=status, diagnostics=[NOTE] if note else [])
    if not ready and excluded is not None:
        answer["artifacts"]["excluded_cases"] = [{"case_id": case_id} for case_id in excluded]
    return answer


def _asked(rows: list[dict]) -> set[str]:
    return {ADVISES[row["code"]] for row in rows if row["code"] in ADVISES} | {
        ("BLOCKED" if row["fix"].startswith("автоматизировать нечего") else "GENERATED") for row in rows if row["code"] == "AUTOMATION_BLOCKER_REQUIRES_BLOCKED"}


@pytest.mark.parametrize("shape", SHAPES.values(), ids=SHAPES)
def test_no_answer_is_refused_with_advice_for_two_statuses(shape: tuple) -> None:
    document = shaped_document(*shape)
    ids, blocked = [case["case_id"] for case in document["test_cases"]], [row["case_id"] for row in blocked_cases(document)]
    ready = [case_id for case_id in ids if case_id not in blocked]
    muddled = []
    for status, filled, note, excluded in itertools.product(("GENERATED", "BLOCKED"), (True, False), (True, False), (None, blocked, ids, ready[:1])):
        rows = _rows(_answer(document, status, filled, note, excluded), document)
        if len(_asked(rows)) > 1:
            muddled.append((status, "filled" if filled else "empty", "diagnostics" if note else "no diagnostics", excluded, sorted(row["code"] for row in rows)))
    assert not muddled, muddled


def test_a_refusal_for_a_blocker_does_not_say_that_excluded_cases_is_not_written_when_the_advice_is_to_write_it() -> None:
    document = shaped_document(BLOCKER, READY)
    rows = _rows(_generated(document, ("TC-batch-a-002",)), document)
    with pytest.raises(ModelStageArtifactInvalid) as refused:
        stage_steps._refuse_rows("tc-to-autotest:r1", rows)
    text = str(refused.value)
    assert "внеси в artifacts.excluded_cases" in text and "excluded_cases не пишется" not in text, text
