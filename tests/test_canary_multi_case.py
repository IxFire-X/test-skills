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


def _map(canaries: list[dict], version: str):
    from tools.review_canaries import Seeded

    rows = Seeded(canaries)
    rows.map_version = version
    return rows


def test_a_run_with_an_older_map_keeps_the_old_decision() -> None:
    document = r1_document()
    canaries, finding = _two(document)
    outcome = _outcome(document, [finding, *_real(document, 1)], _map(canaries, "1.1.0"))
    assert outcome["rejected"] == ["TC-B1-001", "TC-B1-004", "TC-B1-038"]


def test_the_binding_of_the_effective_document_follows_the_version_of_the_map() -> None:
    from tools.revision_selection import partial_is_bound, subtract
    from tests.test_partial_acceptance import _report

    document = r1_document()
    canaries, finding = _two(document)
    report = _report(document, finding, *_real(document, 1))
    new, old = subtract(document, ["TC-B1-001"]), subtract(document, ["TC-B1-001", "TC-B1-004", "TC-B1-038"])
    assert [partial_is_bound(document, report, _map(canaries, "1.2.0"), item) for item in (new, old)] == [True, False]
    assert [partial_is_bound(document, report, _map(canaries, "1.1.0"), item) for item in (new, old)] == [False, True]


def test_the_report_counts_a_finding_on_two_canaries_as_one_that_rejects_no_case() -> None:
    from tools.review_canaries import outcome

    document = r1_document()
    canaries, finding = _two(document)
    answer = {"artifacts": {"validation_report": {"findings": [finding, *_real(document, 1)]}}}
    assert outcome(canaries, answer)["blocking"] == 1


def test_the_report_of_a_run_with_an_older_map_counts_by_the_old_rule() -> None:
    from tools.review_canaries import outcome

    document = r1_document()
    canaries, finding = _two(document)
    result = outcome(_map(canaries, "1.1.0"), {"artifacts": {"validation_report": {"findings": [finding]}}})
    assert (result["blocking"], result.get("doubtful")) == (0, 1)


def test_a_finding_that_may_be_about_a_canary_and_rejects_a_case_is_told_in_one_line() -> None:
    from tools.review_canaries import outcome
    from tools.run_report import _canary_lines

    document = r1_document()
    finding = _finding("BLOCKING", [_ids(document, 4)["exp"], _ids(document, 9)["exp"]], "Названо 7771.")
    result = outcome([_canary(document, 4, "7771")], {"artifacts": {"validation_report": {"findings": [finding]}}})
    line = "- кейс отправлен в доработку по замечанию, которое могло относиться к контрольной ошибке: замечаний 1"
    report = {"review_canaries": {"status": "ALL_CAUGHT", "seeded": 1, "caught": 1, "note": "n", **result}, "acceptance": {"rework": {"state": "reviewed"}}}
    assert result["doubtful"] == 1 and line in _canary_lines(report)


def test_the_rows_of_a_read_map_carry_its_version() -> None:
    from tools.review_canaries import map_rows

    row = _canary(r1_document(), 4, "7771")
    assert [map_rows({"schema_version": version, "canaries": [row]}).map_version for version in ("1.1.0", "1.2.0")] == ["1.1.0", "1.2.0"]


def _answer(*findings: dict) -> dict:
    return {"artifacts": {"validation_report": {"findings": list(findings)}}}


def test_a_finding_on_a_canary_and_the_place_of_a_twin_rejects_both_cases() -> None:
    from tools.revision_selection import review_outcome
    from tests.test_partial_acceptance import _report

    document = r1_document()
    twin = {**_canary(document, 26, "x"), "class": "twin", "canary_id": "TW-1"}
    finding = _finding("BLOCKING", [_ids(document, 4)["exp"], _ids(document, 26)["exp"]], "Названо 7771.")
    outcome = review_outcome(document, _report(document, finding), [_canary(document, 4, "7771"), twin], 100)
    assert outcome["rejected"] == ["TC-B1-004", "TC-B1-026"]


def test_an_id_of_a_real_expectation_in_a_finding_on_two_canaries_keeps_it_from_the_canaries() -> None:
    from tools.review_canaries import outcome

    document = r1_document()
    canaries, _ = _two(document)
    finding = _finding("BLOCKING", [_ids(document, 4)["exp"], _ids(document, 38)["exp"], _ids(document, 9)["exp"]], "Названо 7771 и 8882.")
    result = outcome(canaries, _answer(finding))
    assert (result["blocking"], result.get("doubtful")) == (0, 1)


def test_a_real_case_named_by_its_bare_id_beside_two_canaries_is_rejected_with_them() -> None:
    document = r1_document()
    canaries, _ = _two(document)
    ids = [_ids(document, 4)["case"], _ids(document, 4)["exp"], _ids(document, 38)["case"], _ids(document, 38)["exp"], _ids(document, 9)["case"]]
    finding = _finding("BLOCKING", ids, "Названо 7771 и 8882.")
    assert _outcome(document, [finding], canaries, share=100)["rejected"] == ["TC-B1-004", "TC-B1-009", "TC-B1-038"]


def test_a_finding_on_a_real_case_alone_is_no_doubt_about_a_canary() -> None:
    from tools.review_canaries import outcome

    document = r1_document()
    canaries, _ = _two(document)
    assert "doubtful" not in outcome(canaries, _answer(_finding("BLOCKING", [_ids(document, 9)["case"]], "Настоящее.")))


def test_the_notes_read_a_finding_on_two_canaries_and_a_real_case_named_by_its_bare_id_as_a_real_one() -> None:
    """The gate of the notes knows the cases of the effective document only: a rejected case is gone from it (or there is no document yet)."""
    from tools.run_report import _own_by_canaries

    document = r1_document()
    canaries, _ = _two(document)
    finding = _finding("BLOCKING", [_ids(document, 4)["case"], _ids(document, 4)["exp"], _ids(document, 38)["case"], _ids(document, 38)["exp"], _ids(document, 9)["case"]],
                       "Названо 7771 и 8882.")
    assert _own_by_canaries(canaries, [finding], {}) == {id(finding): False}
    assert _own_by_canaries(canaries, [_finding("BLOCKING", [_ids(document, 4)["exp"], _ids(document, 38)["exp"]], "Названо 7771 и 8882.")], {}) != {}


def _doubt_lines(rework: dict | None) -> str:
    from tools.run_report import _canary_lines

    base = {"status": "ALL_CAUGHT", "seeded": 1, "caught": 1, "note": "n", "doubtful": 2}
    return "\n".join(_canary_lines({"review_canaries": base, "acceptance": {"rework": rework}}))


def test_a_doubtful_rejection_says_the_case_went_to_the_rework_only_when_it_did() -> None:
    sent = "- кейс отправлен в доработку по замечанию, которое могло относиться к контрольной ошибке: замечаний 2"
    removed = "- кейс убран из набора по замечанию, которое могло относиться к контрольной ошибке: замечаний 2"
    assert (sent in _doubt_lines({"state": "reviewed"}), removed in _doubt_lines({"state": "reviewed"})) == (True, False)
    for rework in (None, {"state": "not_started"}):
        assert (sent in _doubt_lines(rework), removed in _doubt_lines(rework)) == (False, True)
