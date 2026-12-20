"""Names that more than one module of ``tools/`` spells: the two execution profiles and the two verdicts of a review.

A leaf: it imports nothing from ``tools/``.  A module writes the name, not the string; ``tests/test_names_owner.py`` keeps it so."""
from __future__ import annotations

PROFILE_CASES_ONLY = "cases-only-v1"
PROFILE_LOCAL_PILOT = "local-pilot-v1"

VERDICT_ACCEPTED = "ACCEPTED"
VERDICT_REJECTED = "REJECTED"
