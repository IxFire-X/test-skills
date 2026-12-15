"""The record of the ruff debt (``tests/ruff_debt.json``) is not raised by one hand.

The gate takes the record as the truth, so a number in it can be raised as easily as it was lowered.  Two numbers stand here beside it: the
sum may not pass ``DEBT_CEILING`` (to raise the record a commit must change this file too, where a reviewer sees it), and the rule that says
a second test with the name of a first one silently kills the first (F811) stands at zero.  When the record falls, lower the ceiling."""
from __future__ import annotations

import json
from pathlib import Path

RECORD = Path(__file__).resolve().parent / "ruff_debt.json"
DEBT_CEILING = 59


def _record() -> dict[str, dict[str, int]]:
    return json.loads(RECORD.read_text(encoding="utf-8"))


def test_the_recorded_debt_is_not_larger_than_the_ceiling() -> None:
    assert sum(count for codes in _record().values() for count in codes.values()) <= DEBT_CEILING


def test_no_file_is_recorded_with_a_redefinition() -> None:
    assert [name for name, codes in _record().items() if "F811" in codes] == []
