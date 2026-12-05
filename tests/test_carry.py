"""v0.9, B5/П1: the print of a requirement, the groups the cases tie, which of them are carried — pure functions, no run."""
from __future__ import annotations

from typing import Any

from tools.carry import carry_plan, requirement_print, tied_groups


def _requirement(number: int, text: str, mark: str = "docs/spec.md:7 — строка") -> dict[str, Any]:
    return {"source_requirement_id": f"SREQ-{number:04}", "text": text, "provenance": [mark]}


def _document(texts: list[str], cases: list[tuple[int, ...]], **groups: str) -> dict[str, Any]:
    """A canonical document of one canonical requirement per source one; case ``TC-k`` checks the requirements of ``cases[k-1]``;
    ``TC2="PG-1"`` puts a case into a group of parameters."""
    return {
        "source_requirements": [_requirement(number, text) for number, text in enumerate(texts, start=1)],
        "source_to_canonical_mappings": [{"source_requirement_id": f"SREQ-{n:04}", "canonical_requirement_ids": [f"CREQ-{n:04}"]}
                                         for n in range(1, len(texts) + 1)],
        "test_cases": [{"case_id": f"TC-{k}", "requirement_ids": [f"CREQ-{n:04}" for n in numbers],
                        **({"param_group": groups[f"TC{k}"]} if f"TC{k}" in groups else {})}
                       for k, numbers in enumerate(cases, start=1)],
    }


def _carried(plan: dict[str, Any]) -> list[str]:
    return [case for group in plan["carried"] for case in group["case_ids"]]


def test_the_number_and_the_line_are_no_part_of_the_print() -> None:
    assert requirement_print(_requirement(1, "а", "docs/spec.md:7 — x")) == requirement_print(_requirement(9, "а", "docs/spec.md:40-42, 51 — y"))
    assert requirement_print(_requirement(1, "а", "docs/spec.md:7")) != requirement_print(_requirement(1, "а", "docs/other.md:7"))


def test_a_chain_of_cases_is_one_group() -> None:
    assert tied_groups(_document(["а", "б", "в", "г"], [(1, 2), (2, 3), (4,)])) == [
        (["SREQ-0001", "SREQ-0002", "SREQ-0003"], ["TC-1", "TC-2"]), (["SREQ-0004"], ["TC-3"])]


def test_the_cases_of_one_param_group_are_one_group() -> None:
    assert tied_groups(_document(["а", "б"], [(1,), (2,)], TC1="PG-1", TC2="PG-1")) == [(["SREQ-0001", "SREQ-0002"], ["TC-1", "TC-2"])]


def test_a_requirement_put_in_before_moves_the_numbers_and_nothing_else() -> None:
    source = _document(["а", "б"], [(1,), (2,)])
    plan = carry_plan(source, [_requirement(1, "новое"), _requirement(2, "а"), _requirement(3, "б")])
    assert [group["requirements"] for group in plan["carried"]] == [{"SREQ-0001": "SREQ-0002"}, {"SREQ-0002": "SREQ-0003"}]
    assert plan["affected"] == ["SREQ-0001"] and plan["left"] == []


def test_a_changed_requirement_leaves_its_whole_group() -> None:
    source = _document(["а", "б", "в", "г", "д"], [(1, 2), (3,), (4,), (5,)])
    plan = carry_plan(source, [_requirement(1, "а"), _requirement(2, "б иначе"), _requirement(3, "в"), _requirement(4, "г"), _requirement(5, "д")])
    assert _carried(plan) == ["TC-2", "TC-3", "TC-4"] and plan["affected"] == ["SREQ-0001", "SREQ-0002"]
    assert plan["left"] == [{"source_requirement_ids": ["SREQ-0001", "SREQ-0002"], "case_ids": ["TC-1"], "gone": ["SREQ-0002"]}]


def test_a_requirement_named_twice_is_doubt() -> None:
    source = _document(["а", "б", "в"], [(1,), (2,), (3,)])
    plan = carry_plan(source, [_requirement(1, "а"), _requirement(2, "б"), _requirement(3, "в"), _requirement(4, "в")])
    assert _carried(plan) == ["TC-1", "TC-2"] and plan["affected"] == ["SREQ-0003", "SREQ-0004"]


def test_a_requirement_no_case_checks_is_written_again() -> None:
    plan = carry_plan(_document(["а", "б", "в"], [(1,), (2,)]), [_requirement(1, "а"), _requirement(2, "б"), _requirement(3, "в")])
    assert plan["affected"] == ["SREQ-0003"]


def test_with_over_half_affected_nothing_is_carried() -> None:
    plan = carry_plan(_document(["а", "б", "в"], [(1,), (2,), (3,)]), [_requirement(1, "а"), _requirement(2, "x"), _requirement(3, "y")])
    assert plan["carried"] == [] and plan["affected"] == ["SREQ-0001", "SREQ-0002", "SREQ-0003"] and plan["share"] == 0.667
