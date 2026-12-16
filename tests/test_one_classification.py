"""C7: which cases a finding names is one question — the selection of the rejected cases, the count of the report and the gate of the notes answer it the same way.

Each finding below is read by the three sides; they must say the same (a control error's finding, or not)."""
from __future__ import annotations

import pytest

from tools import review_canaries as rc
from tools.revision_selection import _rejection, case_owners
from tools.run_report import _own_by_canaries


def _case(name: str) -> dict:
    return {"case_id": f"TC-{name}", "steps": [{"step_id": f"STEP-{name}1", "expectations": [{"expectation_id": f"EXP-{name}1", "assertions": []}]}]}


def _canary(name: str, value: str, **change) -> dict:
    return {"canary_id": f"CAN-{name}", "class": "boundary", "case_id": f"TC-{name}", "step_id": f"STEP-{name}1", "expectation_id": f"EXP-{name}1", "assertion_id": None,
            "field": "expectation", "original": "x", "mutated": "y", "markers": [value], **change}


DOCUMENT = {"test_cases": [_case(name) for name in "SURT"]}
CANARIES = rc.Seeded([_canary("S", "6"), _canary("U", "8"), _canary("T", "9", **{"class": rc.TWIN, "markers": []})])
CANARIES.map_version = "1.2.0"


def _finding(message: str, *related: str) -> dict:
    return {"severity": "BLOCKING", "code": "X", "message": message, "evidence": [], "related_ids": list(related)}


def _selection(finding: dict) -> bool:
    reason, rejected, _dragged, _said = _rejection(DOCUMENT, {"findings": [finding]}, CANARIES)
    return reason is None and not rejected


def _count(finding: dict) -> bool:
    return rc.outcome(CANARIES, {"artifacts": {"validation_report": {"findings": [finding]}}})["blocking"] == 1


def _gate(finding: dict) -> bool:
    return _own_by_canaries(CANARIES, [finding], case_owners(DOCUMENT))[id(finding)]


SIDES = (_selection, _count, _gate)
FORMS = {
    "the place of a control error and its value": (_finding("В ожидании названо 6.", "EXP-S1"), True),
    "two control errors, each with its value": (_finding("Названы 6 и 8.", "EXP-S1", "EXP-U1"), True),
    "the place of a control error beside a real case": (_finding("В ожидании названо 6.", "EXP-S1", "TC-R"), False),
    "a real case alone": (_finding("Нет проверки.", "TC-R"), False),
    "the place of a control error without its value": (_finding("Нет проверки.", "EXP-S1"), False),
    "the case of a control error and its value, no place": (_finding("Названо 6.", "TC-S"), False),
    "the place of a twin": (_finding("Порядок частей.", "EXP-T1"), False),
    "no case at all": (_finding("Набор неполон."), False),
}


@pytest.mark.parametrize("side", SIDES, ids=lambda side: side.__name__.strip("_"))
@pytest.mark.parametrize("form", FORMS)
def test_the_three_sides_read_a_finding_alike(form: str, side) -> None:
    finding, canary = FORMS[form]
    assert side(finding) is canary
