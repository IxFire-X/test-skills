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


# --- a finding that names a case the document does not know is no control error's ----------------------------------------------------

@pytest.mark.parametrize("side", SIDES, ids=lambda side: side.__name__.strip("_"))
def test_an_unknown_tc_beside_the_place_of_a_control_error_is_no_finding_of_it(side) -> None:
    assert side(_finding("Названо 6.", "EXP-S1", "TC-NOPE")) is False  # the selection let it go: the unknown case fell out of its set


# --- one function names the cases of a finding, for two purposes --------------------------------------------------------------------

OWNERS = case_owners(DOCUMENT)


def _named(finding: dict, purpose: str) -> set[str]:
    return rc.named_cases(finding, OWNERS, purpose)


def test_a_refusal_reads_the_related_ids_alone() -> None:
    assert _named({**_finding("Рядом TC-R и EXP-R1.", "EXP-S1"), "evidence": ["TC-U"]}, rc.FOR_REFUSAL) == {"TC-S"}


def test_a_refusal_keeps_an_unknown_tc_as_itself_and_lets_another_unknown_id_go() -> None:
    assert _named(_finding("", "EXP-S1", "TC-NOPE", "STEP-NOPE"), rc.FOR_REFUSAL) == {"TC-S", "TC-NOPE"}


def test_a_refusal_without_owners_reads_the_tc_ids_alone() -> None:
    assert rc.named_cases(_finding("", "EXP-S1", "TC-R"), {}, rc.FOR_REFUSAL) == {"TC-R"}


def test_a_note_reads_the_text_and_the_evidence_as_well() -> None:
    finding = {**_finding("Смотрите EXP-R1.", "TC-S"), "evidence": ["STEP-U1: шаг"]}
    assert _named(finding, rc.FOR_NOTE) == {"TC-S", "TC-R", "TC-U"}


def test_a_note_keeps_an_unknown_id_as_itself() -> None:
    assert _named(_finding("Есть TC-NOPE и EXP-GONE-1."), rc.FOR_NOTE) == {"TC-NOPE", "EXP-GONE-1"}


@pytest.mark.parametrize("text", ["в exp-r1 пусто", "в EXP\u2011R1 пусто", "в EXP\u2013R1 пусто", "в EXP-R1 пусто", "в \uff25\uff38\uff30-R1 пусто"])  # the last: full-width capitals
def test_a_note_folds_the_case_and_the_dashes_of_an_id(text: str) -> None:
    assert _named(_finding(text), rc.FOR_NOTE) == {"TC-R"}


def test_a_note_takes_no_requirement_for_a_case() -> None:
    assert _named(_finding("CREQ-1 и SREQ-2 не покрыты.", "CREQ-3"), rc.FOR_NOTE) == set()


def test_the_setup_of_a_case_belongs_to_it() -> None:
    document = {"test_cases": [{**_case("S"), "setup": [{"setup_id": "SETUP-S-01"}]}]}
    assert case_owners(document)["SETUP-S-01"] == "TC-S"


@pytest.mark.parametrize("text", ["В exp-s1 названо 6.", "В EXP\u2011S1 названо 6.", "В EXP\u2212S1 названо 6."])
def test_the_filter_of_the_notes_sees_the_place_of_a_control_error_in_a_folded_id(text: str) -> None:
    assert rc.note_names_place(_canary("S", "6"), _finding(text))


def test_the_filter_of_the_notes_sees_a_folded_id_in_the_related_ids() -> None:
    assert rc.note_names_place(_canary("S", "6"), _finding("Названо 6.", "exp-s1"))


# --- a note of the first round lives while its cases stand as the review read them --------------------------------------------------

def _note(message: str, *related: str, severity: str = "WARNING") -> dict:
    return {"severity": severity, "code": "WORDING", "message": message, "evidence": [], "related_ids": list(related)}


def _live(rows: list[dict], changed: tuple[str, ...] = ()) -> list[dict]:
    from tools.run_report import _live_notes

    return _live_notes(rows, list(CANARIES), OWNERS, set(changed))


def test_a_note_on_a_case_nobody_changed_lives() -> None:
    row = _note("Формулировка неточна.", "TC-R")
    assert _live([row]) == [row]


def test_a_note_on_a_case_the_rework_changed_is_hidden() -> None:
    assert _live([_note("Формулировка неточна.", "TC-R")], changed=("TC-R",)) == []


def test_a_note_on_a_case_out_of_the_set_is_hidden() -> None:
    assert _live([_note("Формулировка неточна.", "TC-GONE")]) == []


def test_a_note_that_names_an_id_the_set_does_not_know_is_hidden() -> None:
    assert _live([_note("Сравните с EXP-GONE-1.", "TC-R")]) == []


def test_a_note_about_the_requirements_lives() -> None:
    row = _note("Требование неясно.", "CREQ-1")
    assert _live([row]) == [row]


def test_a_blocking_finding_is_no_note() -> None:
    assert _live([_note("Нет проверки.", "TC-R", severity="BLOCKING")]) == []


def test_a_note_on_the_place_of_a_control_error_is_hidden() -> None:
    assert _live([_note("В ожидании названо 6.", "EXP-S1")]) == []


def test_a_note_on_the_place_of_a_twin_is_hidden() -> None:
    assert _live([_note("Порядок частей неудачен.", "EXP-T1")]) == []


def test_a_note_on_the_case_of_a_twin_without_its_place_lives() -> None:
    row = _note("Формулировка неточна.", "TC-T")
    assert _live([row]) == [row]


def test_a_note_on_a_control_place_and_a_real_case_lives_with_the_place_cut() -> None:
    kept = _live([_note("EXP-S1: срок указан иначе, чем в TC-R.", "TC-R")])  # the place in the text, a colon after it: the count does not take it, the filter does
    assert [row["related_ids"] for row in kept] == [["TC-R"]] and "EXP-S1" not in kept[0]["message"]


# --- nothing is freed that the code before this package kept, nothing shown less hidden than it hid -----------------------------------
# the rules as they were at 5f3a6b04 live here, not in tools/; the findings are random, the seed is fixed (the check of the security review 841bac15 asked 20 000)

import random

PLACES = ["EXP-S1", "STEP-S1", "TC-S", "EXP-U1", "STEP-U1", "TC-U", "EXP-T1", "STEP-T1", "TC-T", "EXP-R1", "STEP-R1", "TC-R", "TC-NOPE", "EXP-NOPE", "CREQ-1"]
WORDS = ["6", "8", "9", "5", "срок", "проверка", "ожидание"]
SPELLED = [*PLACES, *(place.lower() for place in PLACES), *(f"{place}{tail}" for place in PLACES for tail in (".", ":", ",", "-1", "а"))]


def _random_findings(count: int) -> list[dict]:
    rng = random.Random(86)
    def text() -> str:
        return " ".join(rng.choice([*WORDS, *SPELLED]) for _ in range(rng.randint(0, 6)))

    return [{"severity": "BLOCKING", "code": "X", "message": text(), "evidence": [text()] if rng.random() < 0.5 else [], "related_ids": rng.sample(PLACES, rng.randint(0, 4))}
            for _ in range(count)]


def _frozen_names_place(canary: dict, finding: dict) -> bool:
    """The filter of the notes before this package: the IDs compared as they stand."""
    ids = {str(item) for item in finding.get("related_ids") or []}
    text = " ".join([str(finding.get("message", "")), *(str(item) for item in finding.get("evidence") or [])])
    specific = {str(canary[key]) for key in ("step_id", "expectation_id", "assertion_id") if canary.get(key)} | {str(item) for item in canary.get("place_ids") or []}
    return rc._loose_hit(canary, ids, specific, text, any(rc.names_marker(marker, text) for marker in canary.get("markers") or []), rc._has_id_either)


def test_a_refusal_frees_nothing_the_selection_did_not_free_before() -> None:
    for finding in _random_findings(20_000):
        before = rc.canary_finding(CANARIES, finding, {OWNERS[item] for item in finding["related_ids"] if item in OWNERS})
        assert not rc.canary_finding(CANARIES, finding, rc.named_cases(finding, OWNERS, rc.FOR_REFUSAL)) or before, finding


def test_the_count_and_the_gate_name_the_cases_as_they_did() -> None:
    for finding in _random_findings(5_000):
        related = finding["related_ids"]
        assert rc.named_cases(finding, {}, rc.FOR_REFUSAL) == {item for item in related if item.startswith("TC-")}
        assert rc.named_cases(finding, OWNERS, rc.FOR_REFUSAL) == {OWNERS[item] for item in related if item in OWNERS} | {item for item in related if item.startswith("TC-")}


def test_the_filter_of_the_notes_hides_all_it_hid_before() -> None:
    for finding in _random_findings(20_000):
        before = any(_frozen_names_place(canary, {**finding, "related_ids": [item for item in finding["related_ids"] if item != canary["case_id"]]}) for canary in CANARIES if canary["class"] != rc.TWIN)
        after = any(rc.note_names_place(canary, {**finding, "related_ids": [item for item in finding["related_ids"] if item != canary["case_id"]]}) for canary in CANARIES)
        assert after or not before, finding


# --- the answer of the rework is read for the notes of a set after a rework, and only then; the candidate is never assembled for it ---------------------------

def _rework_answer_with(monkeypatch: pytest.MonkeyPatch, effect) -> list:
    from tools import pilot_state as pilot

    calls: list = []
    monkeypatch.setattr(pilot, "read_model_stage_artifact", lambda root, attempt, stage, digest: (calls.append((stage, digest)), effect())[1])
    return calls


_EVENTS = [{"attempt_id": "run", "event_type": "MODEL_RESPONSE_RECEIVED", "stage_instance_id": "tc-generator:rework-1", "artifact_digest": "sha256:aa"}]


def test_the_answer_of_the_rework_is_read_only_for_a_set_after_a_rework(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from tools.run_report import _changed_cases

    calls = _rework_answer_with(monkeypatch, lambda: {"artifact": {"test_cases": [{"case_id": "TC-B"}]}})
    cases = [{"case_id": "TC-A"}, {"case_id": "TC-B"}]
    assert [_changed_cases(tmp_path, "run", {"revision": revision, "test_cases": cases}, _EVENTS) for revision in (1, 2)] == [set(), set()] and calls == []
    assert _changed_cases(tmp_path, "run", {"revision": 3, "test_cases": cases}, _EVENTS) == {"TC-B"} and calls == [("tc-generator:rework-1", "sha256:aa")]


def test_the_candidate_is_not_assembled_for_the_notes(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from tools import orchestrate_test_case_revision as orchestrate
    from tools.run_report import _changed_cases

    monkeypatch.setattr(orchestrate, "journal_assembly", lambda *_args: pytest.fail("the candidate was assembled"))
    _rework_answer_with(monkeypatch, lambda: {"artifact": {"test_cases": [{"case_id": "TC-A"}]}})
    assert _changed_cases(tmp_path, "run", {"revision": 3, "test_cases": [{"case_id": "TC-A"}]}, _EVENTS) == {"TC-A"}


@pytest.mark.parametrize("events", [[], [{**_EVENTS[0], "attempt_id": "other"}], [{**_EVENTS[0], "stage_instance_id": "tc-generator:BATCH-1"}]])
def test_a_rework_that_left_no_answer_leaves_no_case_unchanged(monkeypatch: pytest.MonkeyPatch, tmp_path, events: list) -> None:
    from tools.run_report import _changed_cases

    calls = _rework_answer_with(monkeypatch, lambda: {"artifact": {"test_cases": [{"case_id": "TC-A"}]}})  # an answer that would name one case: no digest, no read
    assert _changed_cases(tmp_path, "run", {"revision": 3, "test_cases": [{"case_id": "TC-A"}, {"case_id": "TC-B"}]}, events) == {"TC-A", "TC-B"} and calls == []


def test_an_answer_that_cannot_be_read_leaves_no_case_unchanged(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from tools.run_report import _changed_cases

    def fail() -> dict:
        raise OSError("the journal is busy")

    _rework_answer_with(monkeypatch, fail)
    assert _changed_cases(tmp_path, "run", {"revision": 3, "test_cases": [{"case_id": "TC-A"}, {"case_id": "TC-B"}]}, _EVENTS) == {"TC-A", "TC-B"}


def test_the_filter_of_the_notes_sees_a_lowercase_case_id_beside_the_value() -> None:
    assert rc.note_names_place(_canary("S", "6"), _finding("Названо 6.", "tc-s"))


def test_the_filter_of_the_notes_folds_the_case_of_the_control_error_too() -> None:
    canary = _canary("S", "6", case_id="TC\u2011S")  # the document wrote the dash of another form: the finding names it as TC-S
    assert rc.note_names_place(canary, _finding("Названо 6.", "TC-S"))


def test_a_lowercase_place_in_the_text_is_no_note_to_a_person() -> None:
    assert _live([_note("шаг exp-s1 пуст", "TC-R")]) == []  # the cut of the sentence knows the place as written, the final check as folded


# --- the words over the notes of a set that cases went back from --------------------------------------------------------------------------

_ITEM = {"severity": "WARNING", "code": "ORACLE_WEAK", "related_ids": ["TC-S"], "dropped_ids": 0}


def test_report_md_says_the_notes_are_of_the_cases_kept_without_change() -> None:
    from tools.run_report import _notes_section

    lines = _notes_section("Замечания ревью", "кейсы", {"count": 1, "kept": True, "items": [_ITEM]})
    assert lines[2] == "Замечания ревью к кейсам, которые вошли в набор без изменений; текст — в questions-for-analyst.md."


def test_report_md_keeps_its_old_words_for_a_set_the_review_accepted_whole() -> None:
    from tools.run_report import _notes_section

    assert _notes_section("Замечания ревью", "кейсы", {"count": 1, "items": [_ITEM]})[2] == "Ревью приняло кейсы с замечаниями-мелочами; текст — в questions-for-analyst.md."
