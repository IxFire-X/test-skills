"""Names that more than one module of ``tools/`` spells: the two execution profiles, the two verdicts of a review and the reasons of a stop on the scope;
and the form in which a name or a number stands in a line for a person (``shown``, ``one_line``, ``plural``).

A leaf: it imports nothing from ``tools/``.  A module writes the name, not the string; ``tests/test_names_owner.py`` keeps it so."""
from __future__ import annotations

import unicodedata
from argparse import ArgumentTypeError
from pathlib import Path
from typing import Any, Mapping, Sequence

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


def typed_path(word: str) -> str:
    """A path as it is typed: the separator a completion by Tab leaves at its end is no part of the name."""
    return word.rstrip("/\\") or word


def profile_named(word: str) -> str:
    """``type=`` of ``--profile``: the word of the person, new or old, as the name the files of a run keep."""
    for name, shown in PROFILE_WORDS.items():
        if word in (name, shown):
            return name
    raise ArgumentTypeError("нет такого режима; назовите " + " или ".join(PROFILE_WORDS.values()))


def new_session(words: str) -> str:
    """What the person types in a new session: a program that has read nothing does not know «test-skills», so the file of the lead is named."""
    return f"«Выполни {(Path(__file__).resolve().parents[1] / 'skills' / 'orchestrate' / 'SKILL.md').as_posix()}. {words}»"


# what the first request for autotests may write into a module of ``.skillsrc`` beside its ``test`` (``init_skillsrc.with_tests``), and a repeat of a run of cases only sets aside (``carry_records``)
ADDED_FOR_TESTS = (("stack", "build_tool"), ("paths", "context"), ("paths", "source"), ("service_url_env",))


# why a run stops on its scope: the codes and their words, for the stop (``scope_pause``) and for the phrase of its refusal (``fixes``)
SCOPE_REASONS = (("gap", "в требованиях есть пробел: нет наблюдаемого результата"), ("tbd", "часть требований помечена как неясные — в самом документе или моделью; чья пометка, сказано у каждого"),
           ("theme", "документ не говорит, каким статусом или текстом отвечать"), ("named", "из названного раздела не взято ни одного требования"),
           ("again", "в прошлый раз вы исключали требования"), ("request", "вы попросили сначала показать разметку"))  # the four reasons, in this order


TITLE = 80  # characters of a title or a number of a requirement in the words


GAP_WORDS = 60  # the first signs of a requirement the document gives no number, where it is named among those without a case


OWN_ERRORS = "это проверка самого ревьюера: ошибки были только в его копии, в ваш файл они не попали"  # beside every count of the planted errors a person is told


def shown(text: object, limit: int = TITLE) -> str:
    """A title or a number as the words say it: one line, no mark that turns the text or hides in it, cut at *limit*."""
    seen = "".join("" if unicodedata.category(sign) == "Cf" else " " if unicodedata.category(sign).startswith("C") else sign for sign in str(text))
    line = " ".join(seen.split())
    return line if len(line) <= limit else line[:limit - 1] + "…"


TITLED = 12  # so many cases of a list are named with their titles: a number is another case in the next run, and the CSV and Zephyr know none


def titles_by_number(document: Mapping[str, Any], numbers: Mapping[str, int]) -> dict[str, str]:
    """``{«ТК-n»: the title}`` of the cases of *document*; of a group shown under one number, the title of its first case."""
    found: dict[str, str] = {}
    for case in document["test_cases"]:
        if case["case_id"] in numbers:
            found.setdefault(f"ТК-{numbers[case['case_id']]}", str(case["title"]))
    return found


def with_titles(labels: Sequence[str], titles: Mapping[str, str] | None) -> list[str]:
    """The numbers of cases («ТК-n»), each of the first ``TITLED`` — those a line names one by one — with the title of the case beside it."""
    return [f"{label} «{shown(titles[label])}»" if titles and at < TITLED and titles.get(label) else label for at, label in enumerate(labels)]


NO_CASE_NAMED = "номер кейса не назван: "  # a note of the review on a set that names no case: it is about a requirement, or about what the set lacks


def one_line(text: Any) -> str:
    """*text* as it may stand in a line: no mark that turns the text over or hides in it, no control sign, the blanks folded."""
    return shown(text, len(str(text)) + 1)


def disagreements_said(disagreements: int, held: int, of: int) -> str:
    """The one phrase of the count of a run (``requirement_lines.counted_pairs``): the disagreements, the requirements of the document they stand on, the requirements of the document."""
    return (f"{disagreements} {plural(disagreements, 'расхождение', 'расхождения', 'расхождений')} в {held} {plural(held, 'требовании', 'требованиях', 'требованиях')} из {of}")


def plural(number: int, one: str, few: str, many: str) -> str:
    return one if number % 10 == 1 and number % 100 != 11 else few if number % 10 in (2, 3, 4) and number % 100 not in (12, 13, 14) else many


def repeats_taken(doubles: int, total: int) -> str:
    """How many cases left a file as repeats — one wording for the report and for the assembly of runs.  The package knows no pairs: that one was taken out does not say that all were."""
    return (f"снято как повтор {doubles} из {total} {plural(total, 'кейса', 'кейсов', 'кейсов')}; "
            "все ли повторы прежнего набора сняты, пакет не проверяет — остались, будут копии")
