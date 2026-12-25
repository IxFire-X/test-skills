"""Names that more than one module of ``tools/`` spells: the two execution profiles, the two verdicts of a review and the reasons of a stop on the scope.

A leaf: it imports nothing from ``tools/``.  A module writes the name, not the string; ``tests/test_names_owner.py`` keeps it so."""
from __future__ import annotations

from argparse import ArgumentTypeError
from pathlib import Path

PROFILE_CASES_ONLY = "cases-only-v1"
PROFILE_LOCAL_PILOT = "local-pilot-v1"
# What the person types after ``--profile`` and reads in the command the package prints; the files of a run keep the names above.
PROFILE_WORDS = {PROFILE_CASES_ONLY: "cases-only", PROFILE_LOCAL_PILOT: "cases-and-autotests"}
DEFECT_COPY = "defect.md"  # the run's copy of the description of ``scan --defect``
DEFECT_SLOT = ".pilot-runs/init/" + DEFECT_COPY  # the one place of a description taken from the chat

VERDICT_ACCEPTED = "ACCEPTED"
VERDICT_REJECTED = "REJECTED"


def profile_word(name: str) -> str:
    """The word of a command for the profile *name* of a run; a name this package does not know is printed as it is."""
    return PROFILE_WORDS.get(name, name)


def profile_named(word: str) -> str:
    """``type=`` of ``--profile``: the word of the person, new or old, as the name the files of a run keep."""
    for name, shown in PROFILE_WORDS.items():
        if word in (name, shown):
            return name
    raise ArgumentTypeError("нет такого режима; назовите " + " или ".join(PROFILE_WORDS.values()))


def new_session(words: str) -> str:
    """What the person types in a new session: a program that has read nothing does not know «test-skills», so the file of the lead is named."""
    return f"«Выполни {(Path(__file__).resolve().parents[1] / 'skills' / 'orchestrate' / 'SKILL.md').as_posix()}. {words}»"


# why a run stops on its scope: the codes and their words, for the stop (``scope_pause``) and for the phrase of its refusal (``fixes``)
SCOPE_REASONS = (("gap", "в требованиях есть пробел: нет наблюдаемого результата"), ("tbd", "часть требований помечена как неясные — в самом документе или моделью; чья пометка, сказано у каждого"),
           ("theme", "документ не говорит, каким статусом или текстом отвечать"), ("named", "из названного раздела не взято ни одного требования"),
           ("request", "вы попросили сначала показать разметку"))  # the four reasons, in this order
