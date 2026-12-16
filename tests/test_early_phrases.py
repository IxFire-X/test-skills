"""What the model reads at ``submit`` of an automation: a check of the table of acceptance that stands at an early moment either tells the model in Russian what to do (a phrase of ``tools.fixes``, or a
``fix`` the row puts itself), or stands in the list of the codes the model cannot reach, with the reason.  A new early check without a phrase fails here; a code that gets one leaves the list."""

from __future__ import annotations

import re

import pytest

from tools import automation_acceptance as table
from tools import fixes
from tools.finalize_attempt import NEW_RUN_FIX

PUT_BY_THE_ROW = {"AUTOMATION_BLOCKER_REQUIRES_BLOCKED", "AUTOMATION_BLOCKED_PARTIAL", "MATERIALIZATION_CONFLICT", "RUNNER_REQUEST"}  # the row (or the validator) writes the fix itself: the cases, the paths
NO_PHRASE = {
    "the code puts the field, another value is refused earlier as MODEL_RESPONSE_DIGEST_MISMATCH": "AUTOMATION_SOURCE_DIGEST AUTOMATION_CONTENT_DIGEST AUTOTEST_REVIEW_SOURCE AUTOTEST_REVIEW_ISOLATION",
    "the code lays out the rows of operations and assertions from the document, the model does not write them":
        "AUTOMATION_UNKNOWN_STEP AUTOMATION_UNKNOWN_EXPECTATION AUTOMATION_UNKNOWN_ASSERTION AUTOMATION_NONREADY_TARGET AUTOMATION_MISSING_OPERATION_COVERAGE AUTOMATION_MISSING_ASSERTION_COVERAGE",
    "the short form checks the pair of a file and a symbol and says it in its own words": "AUTOMATION_UNKNOWN_SYMBOL",
    "the advice stands in the message of the check": "RUNNER_INPUT_TOO_LARGE RUNNER_CLASS_DISPLAY_NAME RUNNER_API_LEVEL RUNNER_NOT_A_TEST RUNNER_PARAM_ROWS RUNNER_PARAMS_UNAVAILABLE",
    "a path that leaves the folder or equals another is taken earlier by the portable and the duplicate path": "RUNNER_FILE_CONFINEMENT",
    "the wrapper of the runner (materialize and ingest); its rows at submit have codes of their own": "RUNNER_COMPATIBILITY",
}
LISTED = {code for codes in NO_PHRASE.values() for code in codes.split()}
EARLY = sorted({code for row in table.TABLE if {table.M1, table.M2} & set(row.at) for code in row.codes})


@pytest.mark.parametrize("code", [code for code in EARLY if code not in LISTED and code not in PUT_BY_THE_ROW])
def test_a_code_the_model_reaches_at_submit_has_a_phrase_in_russian(code: str) -> None:
    phrase = fixes.fix_for(code)
    assert phrase and re.search("[а-яА-Я]", phrase), f"{code}: a phrase in tools/fixes.py FIXES (and FIX_ANSWER of _FAMILY_CODES), or the code with its reason in NO_PHRASE of this test"
    assert fixes.FAMILY[code] == "FIX_ANSWER" and len(phrase) < 500, code


def test_a_code_of_the_list_has_no_phrase_and_is_a_code_of_an_early_check() -> None:
    gained = sorted(code for code in LISTED - {"RUNNER_COMPATIBILITY"} if fixes.fix_for(code))
    stale = sorted(code for code in LISTED - {"RUNNER_COMPATIBILITY"} if code not in EARLY)
    assert not gained and not stale, f"has a phrase now (leave the list): {gained}; no early check has it: {stale}"


def test_the_wrapper_of_the_runner_says_the_one_way_out_of_a_run_that_cannot_go_on() -> None:
    assert fixes.fix_for("RUNNER_COMPATIBILITY") == NEW_RUN_FIX
