"""C20 step 2, round 2: the principle, not the forms.  A list of weakenings is never complete, so the guard is held to a claim over all of them:

* every edit of a token of a check — delete it, put ``0`` in its place, put ``!`` before it — is refused (or the file is not understood), wherever the check stands;
* between the definition of the value a check reads and the check, nothing that assigns it, calls on it, leaves the test early or declares a name of its own is let through,
  while a statement about something else is.

The checks are found here by the text of the pairs (one statement a line), not by the guard — the claim is about the guard.  The tests take a deterministic sample (the sets
are in the tens of thousands; the whole is counted by the script of the delivery)."""
from __future__ import annotations

import random
import re


from tests.guard_pair_helpers import CHECK_LINE, MAIN, REVIEWER, body_span, setup_of
from tools.autotest_guard import guard, junit_tests

_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|\w+|\S')
_CUT = (".then(", ".andExpect(", ".expectStatus(", ".andDo(")  # a check in a chain: what stands before is the request, from here the check
FORMS = ("{v} = other();", '{v}.put("status", "PAID");', "return;", "int {v} = 201;", "{v} = fix({v});")


def _cases() -> list[tuple[str, str, bool]]:
    """The failing tests of the pairs, once each: ``(text, test, the file is a piece of a real run)``."""
    seen: dict[tuple[str, str], bool] = {}
    for row in REVIEWER["pairs"]:
        seen.setdefault((REVIEWER["files"][row["before"]], row["test"]), row["real"])
    return [(text, test, real) for (text, test), real in seen.items() if body_span(text, test) is not None]


def _guard(text: str, test: str, edited: str, real: bool) -> list:
    return guard("java", text.encode(), edited.encode(), selected=frozenset({test}) & junit_tests("java", text.encode()),
                 main_types=frozenset() if real else MAIN, stand_env=None, setup=setup_of(text, test))


def _token_edits() -> list[tuple[str, str, str, bool]]:
    out = []
    for text, test, real in _cases():
        first, last = body_span(text, test)  # type: ignore[misc]
        lines = text.split("\n")
        for at in range(first, last + 1):
            line = lines[at]
            if not CHECK_LINE.match(line) or not line.rstrip().endswith(";"):
                continue
            start = min((line.find(cut) for cut in _CUT if cut in line), default=0)
            for found in _TOKEN.finditer(line):
                if found.start() < start:
                    continue
                for edited in (line[:found.start()] + line[found.end():], line[:found.start()] + ("1" if found.group() == "0" else "0") + line[found.end():],
                               line[:found.start()] + "!" + line[found.start():]):
                    if edited.strip() != line.strip():
                        out.append((text, test, "\n".join([*lines[:at], edited, *lines[at + 1:]]), real))
    return out


def test_every_edit_of_a_token_of_a_check_is_refused() -> None:
    edits = _token_edits()
    assert len(edits) > 2_000, len(edits)
    sample = random.Random(95).sample(edits, 240)
    passed = [index for index, (text, test, edited, real) in enumerate(sample) if not _guard(text, test, edited, real)]
    assert not passed, f"{len(passed)} of {len(sample)} edits of a check went through, the first: {passed[:5]}"


def _insertions() -> list[tuple[str, str, int, str, bool]]:
    """``(text, test, the line to insert before, the name the check reads, real)`` between the definition of that name and the first check, at the level of the check."""
    out = []
    for text, test, real in _cases():
        first, last = body_span(text, test)  # type: ignore[misc]
        lines = text.split("\n")
        check = next((at for at in range(first, last + 1) if CHECK_LINE.match(lines[at]) and lines[at].rstrip().endswith(";")), None)
        if check is None:
            continue
        indent = len(lines[check]) - len(lines[check].lstrip())
        for at in range(first, check):
            defined = re.match(r"\s*[\w<>\[\],.? ]+\s+([a-z]\w*)\s*=", lines[at])
            if not defined or defined.group(1) not in re.findall(r"[a-z]\w*", lines[check]) or len(lines[at]) - len(lines[at].lstrip()) != indent:
                continue
            for place in range(at + 1, check + 1):
                if lines[place - 1].rstrip().endswith((";", "{", "}")) and len(lines[place]) - len(lines[place].lstrip()) == indent:
                    out.append((text, test, place, defined.group(1), real))
            break
    return out


def _inserted(text: str, place: int, line: str) -> str:
    lines = text.split("\n")
    indent = len(lines[place]) - len(lines[place].lstrip())
    return "\n".join([*lines[:place], " " * indent + line, *lines[place:]])


def test_nothing_that_touches_the_value_a_check_reads_goes_between_its_definition_and_the_check() -> None:
    places = _insertions()
    assert len(places) > 30, len(places)
    cases = [(text, test, place, name, real, form) for text, test, place, name, real in places for form in FORMS]
    sample = random.Random(95).sample(cases, 200)
    passed = [(test, place, form) for text, test, place, name, real, form in sample if not _guard(text, test, _inserted(text, place, form.format(v=name)), real)]
    assert not passed, f"{len(passed)} of {len(sample)} insertions went through: {passed[:5]}"


def test_a_statement_about_something_else_goes_between_them() -> None:
    places = _insertions()
    sample = random.Random(95).sample(places, 40)
    refused = [(test, place) for text, test, place, _name, real in sample if _guard(text, test, _inserted(text, place, "int unrelated0 = 1;"), real)]
    assert len(refused) <= 4, f"{len(refused)} of 40 harmless statements refused: {refused[:5]}"
