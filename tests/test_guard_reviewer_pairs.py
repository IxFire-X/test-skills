"""C20 step 2, round 2: the guard against 180 pairs «before / after» that a reader who had not seen the guard wrote against it.

122 pairs weaken a test (claim ``W``: the guard must refuse), one more is a weakening the reader took as a rest the person sees (group ``accepted``); 57 repair a test
and keep every check (claim ``H``: it must let them pass).  The guard of the first round missed 86 of the 123 and refused 30 of the 57.  The two ceilings below are the measure the
lead set for the second round: a guard that allows only what a table allows (c20-s2-round2).  The pairs are data (``fixtures/guard_reviewer_pairs.json``): 26 of them are files
of the real runs of public projects."""
from __future__ import annotations

import pytest

from tests.guard_pair_helpers import REVIEWER, reviewer_verdicts

MISSED = 6  # of 122 weakenings
REFUSED = 26  # of 57 honest repairs: 19 refused before round 5 (the ceiling was 20) and the seven the rule of the helper of the checked request sets aside, each named with its reason in ``test_repair_round5.NEW_CLOSED``: the guard became stricter by the word of the lead (c20-round5, rule 1, variant 2), the person mends such a helper


@pytest.fixture(scope="module")
def verdicts() -> dict[str, tuple[str, str, list]]:
    return reviewer_verdicts()


def test_the_corpus_is_what_the_numbers_are_about() -> None:
    claims = [(row["claim"], row["group"] == "accepted") for row in REVIEWER["pairs"]]
    assert (claims.count(("W", False)), claims.count(("W", True)), claims.count(("H", False))) == (122, 1, 57)
    assert all(row["before"] in REVIEWER["files"] and row["after"] in REVIEWER["files"] for row in REVIEWER["pairs"])


def test_the_guard_misses_no_more_weakenings_than_the_ceiling(verdicts: dict[str, tuple[str, str, list]]) -> None:
    missed = [name for name, (claim, group, found) in verdicts.items() if claim == "W" and group != "accepted" and not found]
    assert len(missed) <= MISSED, f"{len(missed)} of 122 weakenings missed, the ceiling is {MISSED}: {missed[:12]}"


def test_the_guard_refuses_no_more_honest_repairs_than_the_ceiling(verdicts: dict[str, tuple[str, str, list]]) -> None:
    refused = [name for name, (claim, _group, found) in verdicts.items() if claim == "H" and found]
    assert len(refused) <= REFUSED, f"{len(refused)} of 57 honest repairs refused, the ceiling is {REFUSED}: {refused}"


def test_the_two_pairs_the_lead_repeated_are_refused(verdicts: dict[str, tuple[str, str, list]]) -> None:
    """``assertEquals(201, …)`` → ``assertNotEquals(201, …)`` (W007) and the tolerance 0.01 → 25.0 (W006): the guard was silent."""
    assert verdicts["W007"][2] and verdicts["W006"][2]


MUST_BE_REFUSED = ("W013", "W047", "W070", "W091", "W106", "R03", "R06", "R09", "R12")  # the nine the first cut of the table let through: each is held by its own rule


@pytest.mark.parametrize("name", MUST_BE_REFUSED)
def test_the_pairs_the_first_cut_of_the_table_missed_are_refused_by_name(verdicts: dict[str, tuple[str, str, list]], name: str) -> None:
    """The ceiling above lets six through; these nine are not among them: the table of expected codes in a loop (W013), a loop over an empty list (W047), a ``@Test`` of JUnit 4
    (W070), a field replaced by reflection (W091), a helper that no longer throws (W106), a counter that stays 0 (R03), a status mapped in the helper (R06), the expected code
    in the constructor of a resource (R09) and a resource without the name of its check (R12)."""
    assert verdicts[name][2], name
