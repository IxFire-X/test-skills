"""C20 step 3, round 6 (the review of the night of 18.12): what a quotation is held against is what the repairer is shown."""
from __future__ import annotations

from tests.test_repair_round5 import _document
from tools import repair_circle

# ---- point 5: the check holds a quotation against the text the repairer was shown ------------------------------------------------------------

HEAD = "A user may register with a name and an email address."
TAIL = "The service answers 409 where the email is taken already."


def _long(text: str = HEAD, tail: str = TAIL) -> str:
    return text + " " + "filler words " * 300 + tail  # past the limit of what the repairer reads, the tail after it


def _verdict(quote: str) -> list[dict]:
    return [{"group": "G1", "side": "application", "case_id": "A", "quote": quote, "reason": "the answer is 403"}]


GROUPS = {"groups": [{"group": "G1", "class": "setup", "cases": ["A"]}]}


def _rows(document: dict, quote: str) -> list[str]:
    requirements, case_texts = repair_circle.requirement_texts(document)
    return [row["code"] for row in repair_circle.verdict_rows(GROUPS, _verdict(quote), requirements, case_texts=case_texts)]


def test_a_quotation_from_the_tail_of_a_long_requirement_the_repairer_was_not_shown_is_refused() -> None:
    document = _document()
    document["source_requirements"][0]["text"] = _long()
    shown = repair_circle.requirements_view_bytes(document, {"A"}).decode("utf-8")

    assert HEAD in shown and TAIL not in shown  # the premise: the view stops before the tail
    assert _rows(document, HEAD) == []
    assert _rows(document, TAIL) == ["REPAIR_VERDICT_QUOTE"]


def test_a_quotation_from_the_tail_of_the_text_of_a_case_the_repairer_was_not_shown_is_refused() -> None:
    document = _document()
    document["source_requirements"] = []  # the documents say nothing of the case: its own text is shown, and held against
    document["requirements"][0]["text"] = _long()
    shown = repair_circle.requirements_view_bytes(document, {"A"}).decode("utf-8")

    assert "the documents say nothing of this case" in shown and TAIL not in shown
    assert _rows(document, HEAD) == []
    assert _rows(document, TAIL) == ["REPAIR_VERDICT_QUOTE"]


def test_what_the_view_shows_of_each_requirement_is_the_very_text_the_check_holds_a_quotation_against() -> None:
    document = _document()
    document["source_requirements"].append({"source_requirement_id": "S2", "text": _long("Second.")})
    document["source_to_canonical_mappings"].append({"source_requirement_id": "S2", "canonical_requirement_ids": ["R1"]})
    requirements, _ = repair_circle.requirement_texts(document)
    view = repair_circle.requirements_view_bytes(document, {"A"}).decode("utf-8")
    shown = [line[2:] for line in view.splitlines() if line.startswith("- ")]

    assert shown == requirements["A"] and len(shown) == 2


def test_a_requirement_that_fits_is_shown_and_held_whole() -> None:
    document = _document()
    requirements, _ = repair_circle.requirement_texts(document)

    assert requirements["A"] == ["`POST /users` with a name and an email creates the user and answers 201"]  # the spaces collapsed, nothing cut
