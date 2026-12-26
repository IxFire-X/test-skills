"""В11 Ш2: a requirement the generator asks the analyst about needs no case — the code decides it, within three limits, and says it everywhere the set is told."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.helpers_canon import batch_fragment, batch_header, batch_plan, context_receipt, letter_digest, refresh_digest
from tools.batch_assembly import BatchAssemblyError, assemble_candidate, validate_fragment
from tools.canonical_document import validate_canonical_document

WHY = "Какой код ответа при повторном запросе?"

ROOT = Path(__file__).resolve().parents[1]


def _plan(sources: int = 10):
    header, context = batch_header(), context_receipt()
    rows = [{"source_requirement_id": f"SREQ-r{i}", "display_order": i, "text": f"{i}.1 Правило {i}", "provenance": [f"source:r{i}"], "digest": letter_digest("a")}
            for i in range(1, sources + 1)]
    return header, context, batch_plan(header, context, rows)


def _batch(plan, context, index: int, canon: int = 1, cased=None, asked=(), question: str = WHY) -> dict:
    """One batch: *canon* canonical requirements of its one source requirement; *cased* (from 1; all by default) have a case; each tuple of *asked* is a question on those."""
    fragment = batch_fragment(plan, context, index)
    base, case = fragment["requirements"][0], fragment["test_cases"][0]
    ids = [f"{base['requirement_id']}-{number}" for number in range(1, canon + 1)]
    fragment["requirements"] = [{**base, "requirement_id": item} for item in ids]
    fragment["source_to_canonical_mappings"][0]["canonical_requirement_ids"] = ids
    text, mark = json.dumps(case, ensure_ascii=False), case["case_id"].removeprefix("TC-")
    fragment["test_cases"] = [{**json.loads(text.replace(mark, f"{mark}-{number}")), "requirement_ids": [ids[number - 1]]} for number in (range(1, canon + 1) if cased is None else cased)]
    if asked:
        fragment["analyst_questions"] = [{"question": question, "requirement_ids": [ids[number - 1] for number in row]} for row in asked]
    refresh_digest(fragment)
    return fragment


def _id(plan, index: int, number: int) -> str:
    return f"{_batch(plan, context_receipt(), index, canon=number)['requirements'][-1]['requirement_id']}"


def _checked(plan, header, context, fragment, earlier=()) -> None:
    validate_fragment(fragment, plan, header, context, list(earlier))


def _refused(plan, header, context, fragment, earlier=()) -> str:
    with pytest.raises(BatchAssemblyError) as caught:
        _checked(plan, header, context, fragment, earlier)
    return f"{caught.value.code} {caught.value.detail}"


def test_a_requirement_named_in_a_question_needs_no_case() -> None:
    header, context, plan = _plan()
    _checked(plan, header, context, _batch(plan, context, 0, canon=3, cased=[1, 3], asked=[(2,)]))


def test_a_question_about_two_requirements_releases_neither() -> None:
    header, context, plan = _plan()
    said = _refused(plan, header, context, _batch(plan, context, 0, canon=3, cased=[1], asked=[(2, 3)]))
    assert "BATCH_UNCOVERED_REQUIREMENT" in said and _id(plan, 0, 2) in said and _id(plan, 0, 3) in said


@pytest.mark.parametrize("question", ["?", "   ", "Уточнить"])
def test_a_question_that_does_not_say_what_is_missing_releases_nothing(question: str) -> None:
    header, context, plan = _plan()
    assert "BATCH_UNCOVERED_REQUIREMENT" in _refused(plan, header, context, _batch(plan, context, 0, canon=2, cased=[1], asked=[(2,)], question=question))


def test_a_batch_keeps_at_least_one_case() -> None:
    header, context, plan = _plan(20)
    assert "BATCH_UNCOVERED_REQUIREMENT" in _refused(plan, header, context, _batch(plan, context, 0, canon=2, cased=[], asked=[(1,), (2,)]))


def test_over_the_limit_of_a_batch_is_refused() -> None:
    header, context, plan = _plan(20)  # the set allows 4, the batch of 4 requirements allows max(2, 0)
    said = _refused(plan, header, context, _batch(plan, context, 0, canon=4, cased=[1], asked=[(2,), (3,), (4,)]))
    assert "BATCH_UNCOVERED_REQUIREMENT" in said and "2" in said


def test_a_big_batch_may_ask_a_fifth() -> None:
    header, context, plan = _plan(20)
    _checked(plan, header, context, _batch(plan, context, 0, canon=15, cased=range(4, 16), asked=[(1,), (2,), (3,)]))


def test_over_the_limit_of_the_set_is_refused_with_the_batch_that_crosses_it() -> None:
    header, context, plan = _plan(5)  # a fifth of five requirements is one
    first = _batch(plan, context, 0, canon=2, cased=[1], asked=[(2,)])
    _checked(plan, header, context, first)
    assert "BATCH_UNCOVERED_REQUIREMENT" in _refused(plan, header, context, _batch(plan, context, 1, canon=2, cased=[1], asked=[(2,)]), [first])
    _checked(plan, header, context, _batch(plan, context, 1, canon=2), [first])  # a batch that asks nothing passes: the earlier one is not its to mend


def _built(sources: int = 10, **first):
    header, context, plan = _plan(sources)
    fragments = [_batch(plan, context, index, **(first if index == 0 else {})) for index in range(sources)]
    return assemble_candidate(header, plan, fragments)[0]


def test_the_document_lists_the_requirements_without_a_case() -> None:
    document = _built(canon=3, cased=[1, 3], asked=[(2,)])
    assert document["requirements_without_case"] == [_id(_plan()[2], 0, 2)]
    assert validate_canonical_document(document) == []


def test_a_document_that_asks_nothing_has_no_list() -> None:
    assert "requirements_without_case" not in _built()


def test_a_question_about_a_requirement_with_a_case_lists_nothing() -> None:
    assert "requirements_without_case" not in _built(canon=2, asked=[(1,)])


def test_a_listed_requirement_that_has_a_case_is_refused() -> None:
    document = _built(canon=3, cased=[1, 3], asked=[(2,)])
    document["requirements_without_case"].append(document["test_cases"][0]["requirement_ids"][0])  # beside the one that really has none
    assert "SEMANTIC_UNCOVERED_REQUIREMENT" in {row["code"] for row in validate_canonical_document(document)}


def test_a_list_longer_than_a_fifth_of_the_document_is_refused() -> None:
    document = _built(5, canon=2, cased=[1], asked=[(2,)])
    second = document["requirements"][-1]["requirement_id"]
    document["test_cases"] = [case for case in document["test_cases"] if second not in case["requirement_ids"]]
    for order, case in enumerate(document["test_cases"], 1):
        case["display_order"] = order
    document["requirements_without_case"] = [*document["requirements_without_case"], second]
    assert {row["code"] for row in validate_canonical_document(document)} == {"SEMANTIC_WITHOUT_CASE_SHARE"}


def test_a_gap_the_review_leaves_is_not_the_one_asked() -> None:
    from tools.revision_selection import coverage_gaps

    document = _built(canon=3, cased=[1, 3], asked=[(2,)])
    gone = document["test_cases"].pop()["requirement_ids"]  # a case the review took out: its requirement is a gap, the one asked about is not
    assert coverage_gaps(document) == gone


def test_a_generator_told_to_write_a_case_may_ask_instead() -> None:
    from tools.carry import unmet_fresh, unmet_needs

    _header, context, plan = _plan()
    fragment = _batch(plan, context, 0, canon=2, cased=[1], asked=[(2,)])
    second = fragment["requirements"][1]["requirement_id"]
    assert unmet_needs([{"creq": second}], fragment) == []
    only = _batch(plan, context, 0, cased=[], asked=[(1,)])
    assert unmet_fresh({"fresh": only["owned_source_requirement_ids"]}, only) == []
    assert unmet_fresh({"fresh": only["owned_source_requirement_ids"]}, _batch(plan, context, 0, cased=[])) == only["owned_source_requirement_ids"]


def test_a_requirement_asked_about_stays_said_in_the_built_document() -> None:
    from tools.carry import unmet_needs

    document = _built(canon=3, cased=[1, 3], asked=[(2,)])
    assert unmet_needs([{"creq": document["requirements_without_case"][0]}], document) == []


def test_the_report_names_the_requirements_by_their_numbers() -> None:
    from tools.canonical_document import awaiting_rows

    document = _built(canon=3, cased=[1, 3], asked=[(2,)])
    assert awaiting_rows(document) == [{"requirement": document["requirements_without_case"][0], "source": "SREQ-r1", "number": "1.1"}]
    assert awaiting_rows(_built()) == []


def test_the_assembly_of_sections_names_the_requirements_that_wait() -> None:
    from tools.assemble_sections import _uncovered, _without_case
    from tools.canonical_document import awaiting_rows

    document = _built(canon=2, cased=[1], asked=[(2,)])
    assert _uncovered(document) == {"awaiting": awaiting_rows(document), "without_words": {document["requirements_without_case"][0]: "п. 1.1"}}
    kept = document["requirements"][0]["requirement_id"]  # the review takes its one case out: the line lacks a case and waits for an answer, both are said
    document["test_cases"] = [case for case in document["test_cases"] if kept not in case["requirement_ids"]]
    found = _uncovered(document)
    assert [row["requirement"] for row in found["uncovered"]] == ["SREQ-r1"] and found["awaiting"]
    second = found["awaiting"][0]["requirement"]
    assert _without_case([found]) == {"without_case": "без кейса: п. 1.1 (прогон 1 — нет принятого кейса); п. 1.1 (прогон 1 — ждёт ответа аналитика)"}
    assert _without_case([{}]) == {}
    disputed = _uncovered(document, {second})
    assert [row["disputed"] for row in disputed["awaiting"]] == [True] and "ждёт ответа аналитика, ревьюер спорит" in _without_case([disputed])["without_case"]


def test_a_listed_requirement_that_is_not_of_the_document_is_refused() -> None:
    document = _built()
    document["requirements_without_case"] = ["CREQ-none"]
    assert "SEMANTIC_UNCOVERED_REQUIREMENT" in {row["code"] for row in validate_canonical_document(document)}


def _blocking(*related: str, message: str = "Исход в документе задан.") -> dict:
    return {"severity": "BLOCKING", "code": "OUTCOME_IS_SET", "message": message, "evidence": ["requirements"], "related_ids": list(related)}


def _reviewed(*findings: dict) -> tuple[dict, str]:
    from tools.revision_selection import review_outcome

    document = _built(canon=3, cased=[1, 3], asked=[(2,)])
    asked = document["requirements_without_case"][0]
    said = [{**row, "related_ids": [asked if item == "ASKED" else document["test_cases"][-1]["case_id"] if item == "CASE" else
                                    document["requirements"][0]["requirement_id"] if item == "OTHER" else item for item in row["related_ids"]]} for row in findings]
    return review_outcome(document, {"findings": said}), asked


def test_a_dispute_of_a_requirement_without_a_case_takes_nothing_out() -> None:
    outcome, _asked = _reviewed(_blocking("ASKED"))
    assert outcome["kind"] == "ACCEPTED_WHOLE" and not outcome["rejected"]


@pytest.mark.parametrize("finding, kind", [(_blocking("ASKED", "CASE"), "PARTIAL"), (_blocking("ASKED", "OTHER"), "REWORK"), (_blocking("OTHER"), "REWORK"),
                                           (_blocking("ASKED", message="TC-B1-0001 проверяет это иначе."), "REWORK")],
                         ids=["a-case-too", "another-requirement-too", "a-covered-requirement", "a-case-in-its-words"])
def test_anything_more_than_the_listed_requirements_is_judged_as_before(finding: dict, kind: str) -> None:
    assert _reviewed(finding)[0]["kind"] == kind


def test_a_dispute_does_not_make_the_reviewer_be_asked_about_a_finding_without_a_case() -> None:
    from tools.revision_selection import blocking_without_case

    document = _built(canon=3, cased=[1, 3], asked=[(2,)])
    report = {"findings": [_blocking(document["requirements_without_case"][0]), _blocking(document["test_cases"][0]["case_id"])]}
    assert blocking_without_case(document, report) == []


def test_the_second_review_rejects_nothing_for_a_dispute() -> None:
    from tools.revision_selection import _second_round

    document = _built(canon=3, cased=[1, 3], asked=[(2,)])
    case = document["test_cases"][0]["case_id"]
    report = {"verdict": "ТРЕБУЕТ ДОРАБОТКИ", "findings": [_blocking(document["requirements_without_case"][0])]}
    assert _second_round(report, document, {case})[0] == set()


def test_the_words_of_a_dispute_are_one_clean_line() -> None:
    from tools.canonical_document import dispute_words

    said = dispute_words([_blocking("x", message="Задано:\n200 | ![img](https://x)\u202e"), _blocking("x", message="второе")])
    assert "\n" not in said and "\u202e" not in said and said.startswith("Задано: 200") and "второе" in said
    assert len(dispute_words([_blocking("x", message="слово " * 200)])) <= 302
    assert "секрет" in dispute_words([_blocking("x", message="password=Zx9!kQ2#vB7pLm4 в примере")])


def test_every_requirement_without_a_case_is_named() -> None:
    from tools.canonical_document import awaiting_said
    from tools.run_report import _names_said

    names = [f"REQ-{number}" for number in range(1, 13)]
    assert awaiting_said([{"requirement": name, "number": None, "name": name} for name in names]) == ", ".join(names)
    assert awaiting_said([{"requirement": "CREQ-B2-033", "number": None, "line": 246, "file": "spec.md"}]) == "строка 246 (spec.md)"  # a tester has no CREQ
    assert _names_said(names, [], every=True) == ", ".join(names)


def test_the_generator_is_told_that_only_an_undefined_outcome_takes_a_case_away() -> None:
    contract = (ROOT / "skills" / "tc-generator" / "references" / "case-generation-contract.md").read_text(encoding="utf-8")
    assert "is the only reason for no case" in contract and "any other doubt gets the case and the question both" in contract


def test_the_headline_of_the_report_names_every_requirement_that_waits() -> None:
    from tools.run_report import _scope_headline

    ids = [f"SREQ-{number}" for number in range(1, 13)]
    names = {sid: f"п. 1.{number}" for number, sid in enumerate(ids, 1)}
    report = {"acceptance": {"awaiting": [{"requirement": f"C{sid}", "source": sid, "number": None} for sid in ids]},
              "page": {"facts": {"said": {"SREQ-": names}, "summary": {"scope": {"requirements": 20, "without": list(names.values()), "part": []}}}}}
    said = _scope_headline(report)[0]
    assert all(name in said for name in names.values()) and "ещё" not in said


def test_a_dispute_of_the_second_review_is_told_too(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import orchestrate_test_case_revision as orchestrate, pilot_state, review_canaries
    from tools.revision_selection import review_outcome, rework_final

    document = _built(canon=3, cased=[1, 3], asked=[(2,)])
    asked = document["requirements_without_case"][0]
    case = document["test_cases"][0]["case_id"]  # sent back, reworked, passed; the second review disputes the question
    report = {"verdict": "ТРЕБУЕТ ДОРАБОТКИ", "findings": [_blocking(case)]}
    answer = {"schema_version": "1.0.0", "status": "COMPLETE", "batch_id": "rework-1", "test_cases": [{**document["test_cases"][0], "title": "Доработан"}]}
    final = rework_final(document, review_outcome(document, report), answer, {"verdict": "ТРЕБУЕТ ДОРАБОТКИ", "findings": [_blocking(asked)]})
    monkeypatch.setattr(pilot_state, "terminal_reviewer_evidence", lambda *_: {"session_complete": True, "authoritative_verdict_count": 1, "authoritative_verdict": "ACCEPTED"})
    monkeypatch.setattr(pilot_state, "read_effective_canonical_if_present", lambda *_: {"document": document})
    monkeypatch.setattr(review_canaries, "verify", lambda *_: ())
    for name, value in (("journal_assembly", (document, None, None)), ("reject_share", 50), ("configured_share", 20), ("rework_independent", True), ("_partial_of", ("reviewed", final, {"revision": 2}))):
        monkeypatch.setattr(orchestrate, name, lambda *_, value=value: value)
    summary = orchestrate.acceptance_summary("run", "attempt", {"artifacts": {"validation_report": report}})
    assert summary["disputes"] == 1 and summary["awaiting"][0]["disputed"]

