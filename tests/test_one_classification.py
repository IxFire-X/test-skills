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
    from tools import model_records

    calls: list = []
    monkeypatch.setattr(model_records, "read_model_stage_artifact", lambda root, attempt, stage, digest, state=None: (calls.append((stage, digest)), STATES.append(state), effect())[2])
    return calls


STATES: list = []  # the journal each read was handed (None: the reader derives it again)
_EVENTS = [{"attempt_id": "run", "event_type": "MODEL_RESPONSE_RECEIVED", "stage_instance_id": "tc-generator:rework-1", "artifact_digest": "sha256:aa"}]
_STATE = {"events": _EVENTS}


def test_the_answer_of_the_rework_is_read_only_for_a_set_after_a_rework(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from tools.run_report import _changed_cases

    calls = _rework_answer_with(monkeypatch, lambda: {"artifact": {"test_cases": [{"case_id": "TC-B"}]}})
    cases = [{"case_id": "TC-A"}, {"case_id": "TC-B"}]
    assert [_changed_cases(tmp_path, "run", {"revision": revision, "test_cases": cases}, _STATE) for revision in (1, 2)] == [set(), set()] and calls == []
    assert _changed_cases(tmp_path, "run", {"revision": 3, "test_cases": cases}, _STATE) == {"TC-B"} and calls == [("tc-generator:rework-1", "sha256:aa")]


def test_the_candidate_is_not_assembled_for_the_notes(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from tools import orchestrate_test_case_revision as orchestrate
    from tools.run_report import _changed_cases

    monkeypatch.setattr(orchestrate, "journal_assembly", lambda *_args: pytest.fail("the candidate was assembled"))
    _rework_answer_with(monkeypatch, lambda: {"artifact": {"test_cases": [{"case_id": "TC-A"}]}})
    assert _changed_cases(tmp_path, "run", {"revision": 3, "test_cases": [{"case_id": "TC-A"}]}, _STATE) == {"TC-A"}


@pytest.mark.parametrize("events", [[], [{**_EVENTS[0], "attempt_id": "other"}], [{**_EVENTS[0], "stage_instance_id": "tc-generator:BATCH-1"}]])
def test_a_rework_that_left_no_answer_leaves_no_case_unchanged(monkeypatch: pytest.MonkeyPatch, tmp_path, events: list) -> None:
    from tools.run_report import _changed_cases

    calls = _rework_answer_with(monkeypatch, lambda: {"artifact": {"test_cases": [{"case_id": "TC-A"}]}})  # an answer that would name one case: no digest, no read
    assert _changed_cases(tmp_path, "run", {"revision": 3, "test_cases": [{"case_id": "TC-A"}, {"case_id": "TC-B"}]}, {"events": events}) == {"TC-A", "TC-B"} and calls == []


def test_an_answer_that_cannot_be_read_leaves_no_case_unchanged(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from tools.run_report import _changed_cases

    def fail() -> dict:
        raise OSError("the journal is busy")

    _rework_answer_with(monkeypatch, fail)
    assert _changed_cases(tmp_path, "run", {"revision": 3, "test_cases": [{"case_id": "TC-A"}, {"case_id": "TC-B"}]}, _STATE) == {"TC-A", "TC-B"}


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

    lines = _notes_section("Замечания ревью", "кейсы", {"count": 1, "items": [{**_ITEM, "kept": True}]})
    assert lines[2] == "Замечания ревью к кейсам, которые вошли в набор без изменений; текст — в questions-for-analyst.md."


def test_report_md_gives_the_notes_after_a_rework_their_own_words_and_two_groups_one_section() -> None:
    from tools.run_report import _notes_section

    rework = {**_ITEM, "code": "LATER", "rework": True}
    assert _notes_section("Замечания ревью", "кейсы", {"count": 1, "items": [rework]})[2] == "Замечания ревью после доработки; текст — в questions-for-analyst.md."
    both = _notes_section("Замечания ревью", "кейсы", {"count": 2, "items": [rework, {**_ITEM, "kept": True}]})  # the first review's group comes first, whatever the order of the rows
    assert [line for line in both if line.startswith(("##", "Замечания", "- "))] == [
        "## Замечания ревью", "Замечания ревью к кейсам, которые вошли в набор без изменений; текст — в questions-for-analyst.md.", "- замечание: TC-S",
        "Замечания ревью после доработки; текст — в questions-for-analyst.md.", "- замечание: TC-S"]


def test_report_md_keeps_its_old_words_for_a_set_the_review_accepted_whole() -> None:
    from tools.run_report import _notes_section

    assert _notes_section("Замечания ревью", "кейсы", {"count": 1, "items": [_ITEM]})[2] == "Ревью приняло кейсы с замечаниями-мелочами; текст — в questions-for-analyst.md."


def test_the_answer_of_the_rework_is_read_with_the_journal_the_caller_has(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from tools.run_report import _changed_cases

    STATES.clear()
    _rework_answer_with(monkeypatch, lambda: {"artifact": {"test_cases": [{"case_id": "TC-A"}]}})
    _changed_cases(tmp_path, "run", {"revision": 3, "test_cases": [{"case_id": "TC-A"}]}, _STATE)
    assert STATES == [_STATE]  # the reader does not derive the journal again


# --- C7 round 2: SETUP- in the strict rule — a setup belongs to its case, an unknown one is a doubt as an unknown TC- is ----------------------------

SETUP_DOCUMENT = {"test_cases": [{**_case(name), "setup": [{"setup_id": f"SETUP-{name}-01"}]} for name in "SURT"]}
SETUP_INPUTS = {
    "the setup of a real case alone": (_finding("Подготовка неверна.", "SETUP-R-01"), {"rejected": ["TC-R"], "own": False}),
    "the place of a control error and the setup of a real case": (_finding("В ожидании названо 6.", "EXP-S1", "SETUP-R-01"), {"rejected": ["TC-S", "TC-R"], "own": False}),
    "the place of a control error and a setup the document does not know": (_finding("В ожидании названо 6.", "EXP-S1", "SETUP-NOPE-01"), {"rejected": ["TC-S"], "own": False}),
    "the place of a control error and the setup of its own case": (_finding("В ожидании названо 6.", "EXP-S1", "SETUP-S-01"), {"rejected": [], "own": True}),
}


@pytest.mark.parametrize("form", SETUP_INPUTS)
def test_a_setup_names_its_case_and_an_unknown_setup_is_a_doubt(form: str) -> None:
    finding, expected = SETUP_INPUTS[form]
    reason, rejected, _dragged, _said = _rejection(SETUP_DOCUMENT, {"findings": [finding]}, CANARIES)
    assert (reason, rejected) == (None, expected["rejected"])
    assert _own_by_canaries(CANARIES, [finding], case_owners(SETUP_DOCUMENT))[id(finding)] is expected["own"]


def test_a_setup_the_document_does_not_know_beside_the_place_of_a_control_error_is_no_catch_in_the_count() -> None:
    finding = _finding("В ожидании названо 6.", "EXP-S1", "SETUP-NOPE-01")
    assert rc.outcome(CANARIES, {"artifacts": {"validation_report": {"findings": [finding]}}})["blocking"] == 0


def test_an_unknown_setup_alone_names_no_case() -> None:
    reason, rejected, _dragged, _said = _rejection(SETUP_DOCUMENT, {"findings": [_finding("Нет.", "SETUP-NOPE-01")]}, CANARIES)
    assert (reason, rejected) == ("NO_CASES", [])  # as for an unknown TC-: the whole set goes back


def _frozen_outcome(monkeypatch: pytest.MonkeyPatch, document: dict, finding: dict) -> tuple:
    """The outcome of the selection by the rule of 5f3a6b04: the owners without the setups, only the known IDs named."""
    from tools import revision_selection

    def old_owners(value: dict) -> dict[str, str]:
        return {key: owner for key, owner in case_owners(value).items() if not key.startswith("SETUP-")}

    with monkeypatch.context() as patch:
        patch.setattr(revision_selection, "case_owners", old_owners)
        patch.setattr(rc, "named_cases", lambda row, owners, purpose: {owners[str(item)] for item in row.get("related_ids") or [] if str(item) in owners})
        reason, rejected, dragged, _said = _rejection(document, {"findings": [finding]}, CANARIES)
    return reason, rejected, dragged


def _setup_findings(count: int) -> list[dict]:
    rng = random.Random(86)
    ids = [*PLACES, "SETUP-S-01", "SETUP-U-01", "SETUP-R-01", "SETUP-T-01", "SETUP-NOPE-01"]
    return [_finding(" ".join(rng.choice(WORDS) for _ in range(rng.randint(0, 3))), *rng.sample(ids, rng.randint(0, 4))) for _ in range(count)]


def test_the_selection_of_a_document_with_setups_differs_from_the_frozen_rule_only_where_it_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    """The whole outcome, not only «freed or not»: what may differ, by name — (a) a setup of a real case names that case where the old rule named none (the whole set went back
    for a finding with no case, now the case alone: the one softer line); (b) a finding the old rule took for a catch of a control error and that now names a case it did not know
    (a setup of a real case, an unknown ID) rejects."""
    seen = {"a": 0, "b": 0}
    for finding in _setup_findings(20_000):
        new = _rejection(SETUP_DOCUMENT, {"findings": [finding]}, CANARIES)[:3]
        old = _frozen_outcome(monkeypatch, SETUP_DOCUMENT, finding)
        if new == old:
            continue
        related = finding["related_ids"]
        names_setup = any(item.startswith("SETUP-") for item in related)
        if old[0] == "NO_CASES" and new[0] is None and new[1] and names_setup:
            seen["a"] += 1  # (a) the whole set -> the named case
            assert set(new[1]) <= {OWNERS_SETUP[item] for item in related if item in OWNERS_SETUP}, finding
        elif old[0] is None and set(new[1]) > set(old[1]) and (names_setup or any(item == "TC-NOPE" for item in related)):
            seen["b"] += 1  # (b) more rejected, never fewer
        else:
            raise AssertionError(f"a difference the rule does not name: {finding['related_ids']} old {old} new {new}")
    assert seen["a"] and seen["b"], seen  # both named differences do occur in the sample


OWNERS_SETUP = case_owners(SETUP_DOCUMENT)


# --- C7 round 2: a shortened list and a range of cases are opened, not hidden ---------------------------------------------------------------

LISTED = {f"TC-B1-{number:03d}": f"TC-B1-{number:03d}" for number in (2, 4, 12, 13, 14, 36, 37, 38, 39)}


def _opened(text: str, read: tuple[str, ...] = ()) -> set[str]:
    return rc.named_cases(_finding(text), LISTED, rc.FOR_NOTE, read=set(read))


@pytest.mark.parametrize("text, cases", [
    ("TC-B1-002/-004: порядок шагов.", {"TC-B1-002", "TC-B1-004"}),
    ("В TC-B1-012, 013 и 014 нет данных.", {"TC-B1-012", "TC-B1-013", "TC-B1-014"}),
    ("В TC-B1-036..039 нет данных.", {"TC-B1-036", "TC-B1-037", "TC-B1-038", "TC-B1-039"}),
    ("В TC-B1-036...TC-B1-039 нет данных.", {"TC-B1-036", "TC-B1-037", "TC-B1-038", "TC-B1-039"}),
    ("В tc-b1-012, 013 и 014 нет данных.", {"TC-B1-012", "TC-B1-013", "TC-B1-014"}),
])
def test_a_shortened_list_and_a_range_name_the_cases_they_stand_for(text: str, cases: set[str]) -> None:
    assert _opened(text) == cases


def test_a_bare_number_that_is_no_case_is_no_id() -> None:
    assert _opened("TC-B1-002, 404 вместо 200.") == {"TC-B1-002"}
    assert _opened("TC-B1-002, 4 шага.") == {"TC-B1-002"}  # not the width of the number of a case


def test_a_bare_number_of_a_case_the_review_read_is_that_case() -> None:
    assert _opened("TC-B1-002, 099 тоже.", read=("TC-B1-099",)) == {"TC-B1-002", "TC-B1-099"}  # not in the released set: the note is hidden by it


@pytest.mark.parametrize("text, unknown", [
    ("В TC-B1-036..040 нет данных.", "TC-B1-036..040"),  # a range with a number that is no case
    ("TC-B1-002/-005: порядок.", "TC-B1-005"),  # an abbreviation of a case that is not there
    ("TC-B1-008-010 не покрыты.", "TC-B1-008-010"),  # the form with a hyphen
    ("TC-B1-012, 013-014.", "TC-B1-013-014"),
])
def test_a_list_or_a_range_with_a_number_that_is_no_case_is_a_doubt(text: str, unknown: str) -> None:
    assert unknown in _opened(text) and not _opened(text) <= set(LISTED.values())


def test_the_strict_purpose_does_not_open_lists() -> None:
    assert rc.named_cases(_finding("TC-B1-002/-004 и TC-B1-012, 013.", "TC-B1-002"), LISTED, rc.FOR_REFUSAL) == {"TC-B1-002"}


def test_a_note_on_a_range_of_cases_nobody_changed_lives_and_one_on_a_changed_case_of_it_does_not() -> None:
    from tools.run_report import _live_notes

    row = {"severity": "WARNING", "code": "X", "message": "В TC-B1-036..039 нет данных.", "evidence": [], "related_ids": []}
    assert _live_notes([row], [], LISTED, set()) == [row]
    assert _live_notes([row], [], LISTED, {"TC-B1-038"}) == []


def test_a_number_of_another_width_is_no_abbreviation_of_the_case_before_it() -> None:
    assert _opened("TC-B1-12, 013 и 014.") == {"TC-B1-12"}  # «TC-B1-12» is no case, and 013 is not its neighbour in a list


def test_an_id_too_long_to_be_one_is_not_opened_even_where_its_cases_exist() -> None:
    head = "TC-" + "A" * 50 + "-"
    owners = {f"{head}{number:03d}": f"{head}{number:03d}" for number in (36, 37)}
    token = f"{head}036..037"
    assert rc.named_cases(_finding(f"В {token} нет данных."), owners, rc.FOR_NOTE) == {token}  # as it stands: an ID of no case
    assert rc.named_cases(_finding(f"В {head}036..037 нет данных."), {}, rc.FOR_NOTE) == {token}


# --- C7b: the notes of the first review of the automation — the last review that read a place speaks of it ---------------------------------------------------------

def _autotest_note(message: str, *related: str, severity: str = "WARNING", evidence: tuple[str, ...] = ()) -> dict:
    return {"severity": severity, "code": "WEAK_NAME", "message": message, "evidence": list(evidence), "related_ids": list(related)}


def _unread(*notes: dict, move: bool = False) -> list[dict]:
    """The notes of the first review that the second did not read: r2 is r1 with FILE-2 changed, the first review's finding names TC-batch-a-002 (so r2 reads that case and its file)."""
    from tests.test_second_review_view import _pair, _review
    from tools.automation_text import unchanged_plan
    from tools.run_report import _unread_notes

    document, first, second = _pair()
    if move:  # the case 4 is tested by a method of FILE-3 too: r2 reads that file whole
        relations = second["artifacts"]["implementation_relations"]
        relations += [{**row, "file_id": "FILE-3", "symbol_id": "SYMBOL-003"} for row in relations if row["case_id"] == "TC-batch-a-004"]
    plan = unchanged_plan(second, first, _review(corrections=(["TC-batch-a-002"],)), document)
    assert plan is not None
    return _unread_notes(list(notes), case_owners(document), second, plan)


@pytest.mark.parametrize("related", [["TC-batch-a-003"], ["TC-batch-a-001", "TC-batch-a-003"], ["STEP-batch-a-003-01"], ["EXP-batch-a-003-01"], ["ASSERT-batch-a-003-01-1"],
                                     ["FILE-3"], ["SYMBOL-003"], ["FILE-1", "SYMBOL-004"]])
def test_a_note_of_the_first_review_on_what_the_second_did_not_read_lives(related: list[str]) -> None:
    note = _autotest_note("Имя теста не говорит о пустой части.", *related)
    assert _unread(note) == [note]


@pytest.mark.parametrize("related", [["TC-batch-a-002"], ["STEP-batch-a-002-01"], ["EXP-batch-a-002-01"], ["ASSERT-batch-a-002-01-1"], ["FILE-2"], ["SYMBOL-002"],
                                     ["TC-batch-a-003", "TC-batch-a-002"], ["FILE-3", "FILE-2"], [], ["FILE-9"], ["TC-batch-a-099"], ["SYMBOL-099"], ["TC-batch-a-003", "FILE-9"]])
def test_a_note_that_touches_what_the_second_read_or_names_nothing_or_an_unknown_id_is_hidden(related: list[str]) -> None:
    assert _unread(_autotest_note("Имя теста не говорит о пустой части.", *related)) == []


@pytest.mark.parametrize("message, evidence", [
    ("Как в TC-batch-a-002, имя неясно.", ()),
    ("Имя в FILE-2 неясно.", ()),
    ("Имя в SYMBOL-002 неясно.", ()),
    ("Имя неясно.", ("tests/test_2.py",)),  # the path of a file the second read
    ("TC-batch-a-003/-002: имена неясны.", ()),  # a shortened list opens to the cases it stands for
    ("TC-batch-a-099: имя неясно.", ()),  # a case the document does not know
])
def test_a_note_that_names_a_read_or_an_unknown_place_in_its_text_is_hidden(message: str, evidence: tuple[str, ...]) -> None:
    assert _unread(_autotest_note(message, "TC-batch-a-003", evidence=evidence)) == []


def test_a_note_names_its_place_in_the_text_too() -> None:
    note = _autotest_note("В TC-batch-a-004 имя неясно.", "TC-batch-a-003", evidence=("tests/test_3.py",))
    assert _unread(note) == [note]  # the unread cases and files, named by id and by path, are as the ids of the note


def test_only_a_warning_or_an_info_is_a_note() -> None:
    assert _unread(_autotest_note("Слабо.", "TC-batch-a-003", severity="BLOCKING")) == []
    assert _unread(_autotest_note("Слабо.", "TC-batch-a-003", severity="INFO"))


def test_a_case_whose_file_the_second_read_is_read_though_it_was_not_shown() -> None:
    assert _unread(_autotest_note("Слабо.", "TC-batch-a-003"), move=True) == []  # FILE-3 was read whole for the case 4: its code was in front of the second review
    note = _autotest_note("Слабо.", "TC-batch-a-001")
    assert _unread(note, move=True) == [note]


def test_the_plan_of_the_second_review_is_public_and_one() -> None:
    from tools import automation_text

    assert callable(automation_text.unchanged_plan) and not hasattr(automation_text, "_unchanged_plan")  # the report asks the one source what the second review read


def test_the_second_review_reads_it_all_where_two_files_would_be_one_on_a_case_blind_disk() -> None:
    from tests.helpers_short import full_rows, generated, shaped_document
    from tools.automation_text import render, unchanged_plan

    document = shaped_document({"steps": [1]}, {"steps": [1]}, {"steps": [1]})
    methods = {"TC-batch-a-001": ("FILE-a", "SYMBOL-001"), "TC-batch-a-002": ("FILE-A", "SYMBOL-002"), "TC-batch-a-003": ("FILE-c", "SYMBOL-003")}
    first = generated(document, {"FILE-a": "def test_a(): pass\n", "FILE-A": "def test_b(): pass\n", "FILE-c": "def test_c(): pass\n"}, methods)
    first["artifacts"]["implementation_relations"] = full_rows(document, methods)
    second = {**first, "artifacts": {**first["artifacts"], "automation_revision": 2, "generated_files": [
        {**row, "content": row["content"] + "# x\n", "content_digest": "sha256:" + "1" * 64} if row["file_id"] == "FILE-A" else row for row in first["artifacts"]["generated_files"]]}}
    review = {"artifacts": {"autotest_review": {"findings": [{"severity": "BLOCKING", "related_ids": ["TC-batch-a-002"]}], "corrections": []}}}
    assert render(second, "sha256:" + "0" * 64, document, first, review) is None  # the reviewer reads the JSON whole
    assert unchanged_plan(second, first, review, document) is None  # and the report does not say it read less


KEPT_AUTOTESTS = "Замечания первого ревью автотестов к местам, которых второе ревью не читало (с тех пор они не менялись). Это мелочи; автотесты код не менял."
REWORK_AUTOTESTS = "Замечания ревью автотестов после доработки. Это мелочи; автотесты код не менял."


def _rows(*groups: str) -> list[dict]:
    return [{"severity": "WARNING", "code": f"N{number}", "related_ids": ["TC-S"], "dropped_ids": 0, "message": f"Текст {number}.", **({group: True} if group else {})}
            for number, group in enumerate(groups, 1)]


def test_report_md_gives_the_notes_of_the_automation_their_own_words_and_two_groups_one_section() -> None:
    from tools.run_report import _notes_section

    lines = _notes_section("Замечания ревью автотестов", "автотесты", {"count": 3, "items": _rows("rework", "kept", "")})
    assert [line for line in lines if line.startswith(("##", "Замечания", "Ревью", "- "))] == [
        "## Замечания ревью автотестов", "Замечания первого ревью автотестов к местам, которых второе ревью не читало; текст — в questions-for-analyst.md.", "- замечание: TC-S",
        "Замечания ревью автотестов после доработки; текст — в questions-for-analyst.md.", "- замечание: TC-S",
        "Ревью приняло автотесты с замечаниями-мелочами; текст — в questions-for-analyst.md.", "- замечание: TC-S"]


def test_the_questions_give_the_notes_of_the_automation_their_own_words_and_the_first_review_first() -> None:
    from tools.run_report import analyst_questions

    text = analyst_questions([], autotest_notes=_rows("rework", "kept"))
    assert text.index(KEPT_AUTOTESTS) < text.index("Текст 2.") < text.index(REWORK_AUTOTESTS) < text.index("Текст 1.")
    assert "кейсы код не менял" not in text and "к кейсам" not in text  # the words of the cases are for the cases


def test_the_words_of_the_cases_stay_for_the_cases() -> None:
    from tools.run_report import analyst_questions

    text = analyst_questions([], notes=_rows("kept"), autotest_notes=_rows("kept"))
    assert text.count("Замечания ревью к кейсам, которые вошли в набор без изменений") == 1 and text.count(KEPT_AUTOTESTS) == 1


def test_the_role_and_the_orchestrator_tell_what_the_reviewer_may_not_see_and_where_both_answers_are() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    contract = (root / "skills/autotest-reviewer/references/autotest-review-contract.md").read_text(encoding="utf-8")
    assert "A file the tables list under «не менялись с r1» is not missing declared content" in contract
    assert "their number in one line, no path of `incoming/`" in (root / "skills/orchestrate/SKILL.md").read_text(encoding="utf-8") and "`paths` — оба ответа" in (root / "USAGE.md").read_text(encoding="utf-8")


def test_an_id_that_only_begins_like_a_read_one_is_no_mention_of_it() -> None:
    note = _autotest_note("Имя неясно, см. FILE-20 и SYMBOL-0021.", "TC-batch-a-003")
    assert _unread(note) == [note]  # FILE-20 is not FILE-2, SYMBOL-0021 is not SYMBOL-002


def test_an_id_the_document_knows_but_which_is_no_place_does_not_hide_a_note_that_names_a_place_and_an_id_nobody_knows_does() -> None:
    from tests.test_second_review_view import _pair, _review
    from tools.automation_text import unchanged_plan
    from tools.run_report import _unread_notes

    document, first, second = _pair()
    plan = unchanged_plan(second, first, _review(corrections=(["TC-batch-a-002"],)), document)
    note = _autotest_note("Слабо.", "TC-batch-a-003", "CREQ-7")
    assert _unread_notes([note], case_owners(document), second, plan) == []  # nobody knows CREQ-7
    assert _unread_notes([note], case_owners(document), second, plan, {"CREQ-7"}) == [note]  # the document does
    assert _unread_notes([_autotest_note("Слабо.", "CREQ-7")], case_owners(document), second, plan, {"CREQ-7"}) == []  # no place named


def test_a_case_the_second_review_read_that_no_file_holds_any_more_is_read() -> None:
    from tests.test_second_review_view import _pair, _review
    from tools.automation_text import unchanged_plan
    from tools.run_report import _unread_notes

    document, first, second = _pair()
    second["artifacts"]["implementation_relations"] = [row for row in second["artifacts"]["implementation_relations"] if row["case_id"] != "TC-batch-a-003"]  # no method tests it now
    plan = unchanged_plan(second, first, _review(corrections=(["TC-batch-a-002"],)), document)
    assert plan is not None and "TC-batch-a-003" in plan[1]  # the case did not stay: the second review reads it
    assert _unread_notes([_autotest_note("Слабо.", "TC-batch-a-003")], case_owners(document), second, plan) == []
