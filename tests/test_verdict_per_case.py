"""v0.10, C16, step 1: a carry is decided by the case, not by the group the cases tie.  A case goes when every requirement it checks is unchanged and the
lines its checks cite stand; a requirement goes when each of its canonical requirements keeps a carried case and it keeps every kind of case it had; a
case of a changed operation goes too, and the reviewer is told which.  What was carried before is carried now, and more."""
from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import pytest

from tests.helpers_canon import letter_digest
from tests.test_carry import _carried, _document, _requirement, _resting
from tools import carry
from tools.carry import carry_plan, tied_groups
from tools.schema_validation import schema_diagnostics

ROOT = Path(__file__).resolve().parents[1]


def _after(source: dict[str, Any], *edited: int) -> dict[str, Any]:
    """The plan of a repeat whose requirements are those of *source*, those numbered in *edited* said otherwise."""
    return carry_plan(source, [{**row, "text": row["text"] + " иначе"} if int(row["source_requirement_id"][5:]) in edited else row for row in source["source_requirements"]])


def _left(plan: dict[str, Any]) -> dict[str, str]:
    """``{case id: why it does not go}``."""
    return {row["case_id"]: row["code"] for row in plan["items"] if not row["taken"]}


def _cross() -> dict[str, Any]:
    """Four requirements: TC-1 checks the first, TC-2 the second, TC-3 both, TC-4 the third, TC-5 the fourth."""
    return _document(["а", "б", "в", "г"], [(1,), (2,), (1, 2), (3,), (4,)])


def _kinds(source: dict[str, Any], **by_case: tuple[list[str], str | None]) -> dict[str, Any]:
    """Every case of *source* a positive one, those of *by_case* (``TC3=(categories, technique)``) as said."""
    for case in source["test_cases"]:
        categories, technique = by_case.get(case["case_id"].replace("-", ""), (["positive"], None))
        case["categories"] = categories
        if technique:
            case["technique"] = technique
    return source


# ---- the case ------------------------------------------------------------------------------------------------------------------------------

def test_a_changed_requirement_takes_out_its_cases_and_not_the_group() -> None:
    plan = _after(_cross(), 2)
    assert _carried(plan) == ["TC-1", "TC-4", "TC-5"] and plan["affected"] == ["SREQ-0002"]
    assert _left(plan) == {"TC-2": "CASE_REQ_CHANGED", "TC-3": "CASE_REQ_CHANGED"}
    assert plan["left"] == [{"source_requirement_ids": ["SREQ-0002"], "case_ids": ["TC-2", "TC-3"], "gone": ["SREQ-0002"]}]


def test_every_case_of_the_source_has_its_row_and_the_counts_say_how_many_stay() -> None:
    plan = _after(_cross(), 2)
    assert [(row["case_id"], row["taken"]) for row in plan["items"]] == [("TC-1", True), ("TC-2", False), ("TC-3", False), ("TC-4", True), ("TC-5", True)]
    assert plan["cases"] == {"total": 5, "kept": 3}


@pytest.mark.parametrize(("technique", "stays"), [("OTHER", True), ("BVA", False)])
def test_a_technique_is_a_kind_and_other_is_none(technique: str, stays: bool) -> None:
    plan = _after(_kinds(_cross(), TC3=(["positive"], technique)), 2)
    assert ("SREQ-0001" not in plan["needs"]) is stays  # the first requirement lost the technique with the case of both: named, or nothing lost


def test_a_requirement_that_maps_to_no_canonical_requirement_is_written_anew() -> None:
    source = _cross()
    source["source_to_canonical_mappings"] = [row for row in source["source_to_canonical_mappings"] if row["source_requirement_id"] != "SREQ-0003"]
    source["test_cases"] = [case for case in source["test_cases"] if case["case_id"] != "TC-4"]  # the one case that checked the third canonical requirement
    plan = _after(source)
    assert plan["affected"] == ["SREQ-0003"] and _carried(plan) == ["TC-1", "TC-2", "TC-3", "TC-5"]


def test_a_param_group_goes_whole_or_not_at_all() -> None:
    plan = _after(_document(["а", "б", "в"], [(1, 2), (1,), (1,), (3,)], TC1="PG-1", TC2="PG-1"), 2)
    assert _carried(plan) == ["TC-3", "TC-4"] and _left(plan) == {"TC-1": "CASE_REQ_CHANGED", "TC-2": "CASE_VARIANT"}


def test_a_canonical_requirement_two_requirements_map_to_goes_with_both() -> None:
    source = _document(["а", "б", "в", "г", "д", "е"], [(1,), (1,), (3,), (4,), (5,), (6,)])
    source["source_to_canonical_mappings"][1]["canonical_requirement_ids"] = ["CREQ-0001"]  # the second maps where the first does; its own canonical requirement is gone
    source["requirements"] = [row for row in source["requirements"] if row["requirement_id"] != "CREQ-0002"]
    plan = _after(source, 2)
    assert plan["affected"] == ["SREQ-0001", "SREQ-0002"] and _carried(plan) == ["TC-3", "TC-4", "TC-5", "TC-6"]  # no case of the first is left to paste: it is written anew


def test_a_case_that_names_a_requirement_the_carry_leaves_out_stays_out() -> None:
    source = _cross()
    source["test_cases"][3]["title"] = "см. SREQ-0002"  # TC-4 checks the third and says the second
    assert "TC-4" not in _carried(_after(source, 2))



# ---- the line a check or an operation cites -------------------------------------------------------------------------------------------------

def test_a_case_that_calls_an_operation_cited_on_a_changed_line_is_carried_and_the_operation_is_named() -> None:
    plan = _after(_resting(call="docs/spec.md:6 — x"), 3)  # the line 6 stands in the block of the third requirement
    assert _carried(plan) == ["TC-1", "TC-2", "TC-4", "TC-5"] and plan["operations_to_check"] == {"OP-1": ["TC-1"]}


def test_an_operation_of_the_setup_is_named_too() -> None:
    assert _after(_resting(call="docs/spec.md:6 — x", setup=True), 3)["operations_to_check"] == {"OP-1": ["TC-1"]}


def test_an_operation_cited_on_a_line_nothing_changed_at_is_not_named() -> None:
    plan = _after(_resting(call="docs/spec.md:4 — x"), 3)
    assert _carried(plan) == ["TC-1", "TC-2", "TC-4", "TC-5"] and plan["operations_to_check"] == {}


def test_a_case_that_is_written_anew_is_not_named_for_its_operation() -> None:
    source = _resting(call="docs/spec.md:6 — x")
    source["test_cases"][2]["steps"] = [{"operation": {"capability_id": "OP-1"}}]  # the case of the changed requirement calls it too
    assert _after(source, 3)["operations_to_check"] == {"OP-1": ["TC-1"]}


def test_an_operation_and_a_check_on_the_same_changed_line_keep_the_case_out() -> None:
    plan = _after(_resting(call="docs/spec.md:6 — x", types="docs/spec.md:6 — x"), 3)
    assert _carried(plan) == ["TC-2", "TC-4", "TC-5"] and plan["operations_to_check"] == {} and _left(plan)["TC-1"] == "CASE_STALE_LINE"


def test_the_reason_of_a_check_on_a_changed_line_is_said_as_before() -> None:
    plan = _after(_resting(types="docs/spec.md:6 — x"), 3)
    assert next(group for group in plan["left"] if "TC-1" in group["case_ids"])["reason"] == "кейс опирается на строку изменённого требования: SREQ-0003"


# ---- the limit ---------------------------------------------------------------------------------------------------------------------------------

def test_a_run_most_of_whose_cases_stay_is_carried_whatever_share_of_the_requirements_changed() -> None:
    plan = _after(_document(["а", "б", "в", "г"], [(1,)] * 5 + [(2,), (3,), (4,)]), 2, 3, 4)  # five of eight cases check the one that stays
    assert len(_carried(plan)) == 5 and plan["share"] == 0.75 and plan["affected"] == ["SREQ-0002", "SREQ-0003", "SREQ-0004"]


def test_over_half_of_both_carries_nothing() -> None:
    plan = _after(_document(["а", "б", "в", "г"], [(1,), (2,), (3,), (4,)]), 2, 3, 4)
    assert plan["carried"] == [] and plan["affected"] == [f"SREQ-000{n}" for n in (1, 2, 3, 4)] and plan["share"] == 0.75


def test_over_half_of_the_requirements_and_exactly_half_of_the_cases_carries() -> None:
    plan = _after(_document(["а", "б", "в"], [(1,), (1,), (2,), (3,)]), 2, 3)  # two of the three requirements, two of the four cases
    assert _carried(plan) == ["TC-1", "TC-2"]


# ---- what was carried before is carried now -------------------------------------------------------------------------------------------------------

def _old_rule(source: dict[str, Any], rows: list[dict[str, Any]]) -> tuple[set[str], set[str]]:
    """``(carried cases, affected requirements)`` by the rule of before: a group goes whole or not at all, and with over half of the requirements affected nothing does."""
    matched = carry._found_again(source["source_requirements"], rows)
    checked = {item for case in source["test_cases"] for item in case["requirement_ids"]}
    bare = {row["source_requirement_id"] for row in source["source_to_canonical_mappings"] if not checked.issuperset(row["canonical_requirement_ids"])}
    taken: set[str] = set()
    cases: set[str] = set()
    for sources, ids in tied_groups(source):
        if ids and not bare.intersection(sources) and all(item in matched for item in sources):
            taken |= {matched[item] for item in sources}
            cases |= set(ids)
    new = [row["source_requirement_id"] for row in rows]
    affected = {item for item in new if item not in taken}
    return (set(), set(new)) if len(affected) > len(new) / 2 else (cases, affected)


def _random_source(rng: random.Random) -> dict[str, Any]:
    """Three to eight requirements, some of them mapped to the canonical requirement of an earlier one, one to three cases for most canonical requirements, some
    that check two, some in a group of parameters, every case of a kind and a technique."""
    count = rng.randint(3, 8)
    canon = {number: number if number == 1 or rng.random() > 0.25 else rng.randint(1, number - 1) for number in range(1, count + 1)}
    canon = {number: canon[canon[number]] if canon[number] != number else number for number in canon}
    source = _document([f"т{number}" for number in range(1, count + 1)], [])
    source["source_to_canonical_mappings"] = [{"source_requirement_id": f"SREQ-{number:04}", "canonical_requirement_ids": [f"CREQ-{canon[number]:04}"]} for number in canon]
    source["requirements"] = [{"requirement_id": f"CREQ-{value:04}", "text": "", "provenance": []} for value in sorted(set(canon.values()))]
    cases = []
    for value in sorted(set(canon.values())):
        for _ in range(rng.choice([0, 1, 1, 2, 3])):
            wider = [f"CREQ-{rng.choice(sorted(set(canon.values()))):04}"] if rng.random() < 0.3 else []
            case = {"case_id": f"TC-{len(cases) + 1}", "requirement_ids": list(dict.fromkeys([f"CREQ-{value:04}", *wider])),
                    "categories": [rng.choice(["positive", "negative"])], **({"technique": rng.choice(["EP", "OTHER"])} if rng.random() < 0.3 else {})}
            if rng.random() < 0.2:
                case["param_group"] = f"PG-{rng.randint(1, 2)}"
            cases.append(case)
    source["test_cases"] = cases
    return source


def _citing(source: dict[str, Any]) -> dict[str, set[str]]:
    """Every requirement on its own line (the third, sixth …), some canonical requirements said to rest on the line of another one: ``{canonical id: the requirements whose
    line it cites}``."""
    count = len(source["source_requirements"])
    rng = random.Random(count * 31 + len(source["test_cases"]))  # of the source alone: the draw of the sources is the same as before
    cites: dict[str, set[str]] = {}
    for row in source["requirements"]:
        at = rng.randint(1, count) if rng.random() < 0.3 else 0
        row["provenance"] = [f"docs/spec.md:{3 * at} — как у другого"] if at else []
        cites[row["requirement_id"]] = {f"SREQ-{at:04}"} if at else set()
    for number, row in enumerate(source["source_requirements"], start=1):
        row["provenance"] = [f"docs/spec.md:{3 * number} — строка"]
    return cites


def test_what_the_old_rule_carried_the_new_one_carries_unless_a_case_rests_on_a_changed_line() -> None:
    """The property holds for every draw whose cases rest on no changed line; the cases that do (a canonical requirement written from a line of a changed requirement)
    are never carried: of the old rule they are the one thing the new one does not take."""
    rng, carried_before, stale = random.Random(10), 0, 0
    for _ in range(400):
        source = _random_source(rng)
        cites = _citing(source)
        texts = [row["text"] + (" иначе" if rng.random() < 0.25 else "") for row in source["source_requirements"] if rng.random() > 0.1]
        texts.insert(rng.randint(0, len(texts)), "новое")
        rows = [_requirement(number, text, f"docs/spec.md:{3 * number} — x") for number, text in enumerate(texts, start=1)]
        changed = {row["source_requirement_id"] for row in source["source_requirements"]} - carry._found_again(source["source_requirements"], rows).keys()
        rests = {case["case_id"] for case in source["test_cases"] if any(cites[name] & changed for name in case["requirement_ids"])}
        old_cases, old_affected = _old_rule(source, rows)
        plan = carry_plan(source, rows)
        assert not rests & set(_carried(plan)), (source, texts)
        if not rests:
            assert old_cases <= set(_carried(plan)) and set(plan["affected"]) <= old_affected, (source, texts)
        carried_before += bool(old_cases)
        stale += bool(rests & old_cases)
    assert carried_before > 50 and stale > 10  # the draw carries and the draw rests on changed lines, so the property is about something


# ---- a run with autotests -----------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("profile", ["cases-only-v1", "local-pilot-v1"])
def test_a_run_of_either_profile_carries_cases(profile: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(carry, "_csv_given", lambda _root: False)
    assert carry.cases_never_carried(Path("run"), {"policy_profile": profile}) is None


@pytest.mark.parametrize("profile", ["cases-only-v1", "local-pilot-v1"])
def test_the_cases_of_a_file_are_carried_by_no_profile(profile: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(carry, "_csv_given", lambda _root: True)
    assert carry.cases_never_carried(Path("run"), {"policy_profile": profile}).code == "NO_CARRY_CSV"


def test_no_reason_says_the_cases_of_a_run_with_autotests_are_not_carried() -> None:
    assert "NO_CARRY_AUTOTESTS" not in carry.REASONS and not any("в прогон с автотестами кейсы не переносятся" in text for text in carry.REASONS.values())


# ---- the words ---------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("code", "said"), [
    ("CASE_REQ_CHANGED", "изменено или удалено требование кейса"),
    ("CASE_STALE_LINE", "проверка или данные кейса опираются на строку изменённого требования"),
    ("CASE_NAMED_ID", "в тексте назван номер требования, которое изменено или получило другой номер"),
    ("CASE_VARIANT", "вариант группы параметров идёт только вместе с остальными"),
    ("CASE_NO_COVER", "у требования нет кейса, который можно перенести"),
])
def test_a_reason_of_a_case_says_one_text(code: str, said: str) -> None:
    assert carry.say(carry.reason_for(code)) == said


def test_the_codes_of_the_items_are_the_codes_of_the_table() -> None:
    plan = _after(_kinds(_cross(), TC3=(["negative"], None)), 2)
    assert {row["code"] for row in plan["items"] if not row["taken"]} <= carry.REASONS.keys()


# ---- what the receipt keeps -----------------------------------------------------------------------------------------------------------------------

def _found(operations: dict[str, list[str]] | None) -> dict[str, Any]:
    digest = letter_digest("a")
    return {"source": {"run_id": "a" * 32, "attempt": {"attempt_id": "b" * 32}}, "blocks_digest": digest,
            "effective": {"digest": digest, "document_digest": digest, "reviewer_session_digest": digest},
            "choice": {"affected": [], "share": 0.0, **({"operations_to_check": operations} if operations is not None else {})}}


def _value(operations: dict[str, list[str]] | None) -> dict[str, Any]:
    """The value of the receipt of a carry of one batch of one requirement and one case, said to carry the operations of *operations*."""
    value = carry.carried_value(_found(operations), {"digest": letter_digest("b"), "batches": []}, [])
    value["batches"] = [{"batch_id": "BATCH-1", "namespace": "B1", "content": letter_digest("c"), "operations": [],
                         "origin": {"run_id": "a" * 32, "model": "m", "labels": ["g-1"], "nonces": []},
                         "requirements": [{"source_requirement_id": "SREQ-0001", "carried_from": "SREQ-0001", "print": letter_digest("d")}],
                         "cases": [{"case_id": "TC-1", "digest": letter_digest("e")}]}]
    return value


def test_the_receipt_names_the_operations_the_reviewer_is_to_check() -> None:
    value = _value({"OP-1": ["TC-1", "TC-4"], "OP-2": ["TC-2"]})
    assert value["operations_to_check"] == [{"capability_id": "OP-1", "case_ids": ["TC-1", "TC-4"]}, {"capability_id": "OP-2", "case_ids": ["TC-2"]}]
    assert schema_diagnostics(value, ROOT / "schemas" / "carried-cases.schema.json", ROOT) == []


@pytest.mark.parametrize("operations", [None, {}], ids=["no-key", "none-named"])
def test_a_receipt_with_no_operation_to_check_keeps_the_bytes_it_had(operations: dict[str, list[str]] | None) -> None:
    value = _value(operations)
    assert "operations_to_check" not in value and schema_diagnostics(value, ROOT / "schemas" / "carried-cases.schema.json", ROOT) == []


# ---- a cut ---------------------------------------------------------------------------------------------------------------------------------------

def test_a_cut_takes_the_cases_it_is_told_to_and_the_operations_of_those() -> None:
    canon = _document(["а", "б"], [(1,), (2,), (2,)])
    canon["operation_capabilities"] = [{"capability_id": "OP-a"}, {"capability_id": "OP-b"}]
    canon["test_cases"][1]["steps"] = [{"operation": {"capability_id": "OP-a"}}]
    canon["test_cases"][2]["steps"] = [{"operation": {"capability_id": "OP-b"}}]
    answered = {"owned_source_requirement_ids": ["SREQ-0001", "SREQ-0002"], "operation_capabilities": canon["operation_capabilities"],
                "requirements": canon["requirements"], "test_cases": canon["test_cases"]}
    part = carry._taken(canon, answered, {"SREQ-0002": "SREQ-0002"}, ["TC-3"])
    assert [case["case_id"] for case in part["cases"]] == ["TC-3"] and [row["capability_id"] for row in part["operations"]] == ["OP-b"]
    assert [case["case_id"] for case in carry._taken(canon, answered, {"SREQ-0002": "SREQ-0002"})["cases"]] == ["TC-2", "TC-3"]  # none told: those of the requirements
