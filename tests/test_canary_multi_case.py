"""fx21: a finding that stands only on seeded control errors sends no ordinary case back, even when it names several of them.

The choice is by case: every case the finding names must stand on the place of its own canary by the strict rule (``finding_hits(strict=True)``);
else all the named cases are rejected, as before.  The rule is bound to the map of the canaries 1.2.0 — a recorded run with an older map is read by the old rule."""
from __future__ import annotations

from tests.test_partial_acceptance import _canary, _finding, _ids, _outcome, _real, r1_document


def _two(document: dict, named_38: bool = True) -> tuple[list[dict], dict]:
    canaries = [_canary(document, 4, "7771"), _canary(document, 38, "8882")]
    message = "Названо 7771 и " + ("8882." if named_38 else "ничего больше.")
    return canaries, _finding("BLOCKING", [_ids(document, 4)["exp"], _ids(document, 38)["exp"]], message)


def test_a_finding_on_two_canaries_in_two_ordinary_cases_rejects_neither() -> None:
    document = r1_document()
    canaries, finding = _two(document)
    assert _outcome(document, [finding, *_real(document, 1)], canaries)["rejected"] == ["TC-B1-001"]


def test_a_finding_on_a_canary_and_a_real_gap_rejects_both() -> None:
    document = r1_document()
    canaries = [_canary(document, 4, "7771")]
    finding = _finding("BLOCKING", [_ids(document, 4)["exp"], _ids(document, 9)["exp"]], "Названо 7771.")
    assert _outcome(document, [finding], canaries)["rejected"] == ["TC-B1-004", "TC-B1-009"]


def test_a_finding_that_does_not_name_the_marker_of_one_of_its_canaries_rejects_both() -> None:
    document = r1_document()
    canaries, finding = _two(document, named_38=False)
    assert _outcome(document, [finding], canaries)["rejected"] == ["TC-B1-004", "TC-B1-038"]
