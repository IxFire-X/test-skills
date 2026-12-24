"""Names that more than one module of ``tools/`` spells: the two execution profiles and the two verdicts of a review.

A leaf: it imports nothing from ``tools/``.  A module writes the name, not the string; ``tests/test_names_owner.py`` keeps it so."""
from __future__ import annotations

from pathlib import Path

PROFILE_CASES_ONLY = "cases-only-v1"
PROFILE_LOCAL_PILOT = "local-pilot-v1"
DEFECT_COPY = "defect.md"  # the run's copy of the description of ``scan --defect``
DEFECT_SLOT = ".pilot-runs/init/" + DEFECT_COPY  # the one place of a description taken from the chat

VERDICT_ACCEPTED = "ACCEPTED"
VERDICT_REJECTED = "REJECTED"


def new_session(words: str) -> str:
    """What the person types in a new session: a program that has read nothing does not know «test-skills», so the file of the lead is named."""
    return f"«Выполни {(Path(__file__).resolve().parents[1] / 'skills' / 'orchestrate' / 'SKILL.md').as_posix()}. {words}»"
