"""C20 step 2, round 4: the claim over the definitions of the actual, as round 2 made it over the checks.

Every definition a check (or the ``return`` of a helper) reads — a local set in the failing test before its first check, or in a helper that is no set-up, and what that definition is
made of — is wrapped six ways: ``flag ? 201 : X``, ``X + 1``, ``Math.max(201, X)``, ``Optional.ofNullable(X).orElse(201)``, ``X.orElse(201)``, ``X == null ? other : X``, and the name of its last call
is changed.  The guard refuses each (or does not read the file).  The definitions are found here by the text of the files (one statement a line), not by the guard; the tests take a
deterministic sample, the whole is counted by the script of the delivery."""
from __future__ import annotations

import random
import re

from tests.guard_pair_helpers import AUTHOR, CHECK_LINE, MAIN, REVIEWER, body_span, setup_of, whole
from tools.autotest_guard import guard, junit_tests

HEADER = re.compile(r"^\s+(?:(?:public|private|protected|static|final)\s+)*[\w<>\[\],.? ]+\s+(\w+)\s*\([^)]*\)\s*(?:throws [\w., ]+)?\{\s*$")
DEF = re.compile(r"^(\s*)(?:final\s+)?([\w<>\[\],.? ]+?)\s+([a-z]\w*)\s*=\s*(.+);\s*$")
WRAPS = ("flag ? 201 : {x}", "{x} + 1", "Math.max(201, {x})", "Optional.ofNullable({x}).orElse(201)", "{x}.orElse(201)", "{x} == null ? other : {x}")


def spans(text):
    lines = text.split("\n")
    out = []
    for at, line in enumerate(lines):
        m = HEADER.match(line)
        if not m or re.match(r"^\s*(?:if|for|while|switch|catch|return|new|else|try)\b", line):
            continue
        prev = lines[at - 1].strip() if at else ""
        depth = line.count("{") - line.count("}")
        end = None
        for j in range(at + 1, len(lines)):
            depth += lines[j].count("{") - lines[j].count("}")
            if depth <= 0:
                end = j
                break
        if end is not None:
            out.append((m.group(1), at, end, prev))
    return out


def last_call_renamed(x):
    """The name of the last call that is not inside parentheses (what is read of the answer, or the call that makes it) with a word added; None where there is none."""
    depth, found = 0, None
    for m in re.finditer(r"\(|\)|\w+(?=\()", x):
        if m.group() == "(":
            depth += 1
        elif m.group() == ")":
            depth -= 1
        elif depth == 0:
            found = m
    return None if found is None else x[:found.end()] + "Other" + x[found.end():]


_WORD = re.compile(r'"(?:[^"\\]|\\.)*"|[A-Za-z_][\w.]*|[()]')


def line_names(line, check):
    """The lowercase names a check line or a ``return`` hands the value out by: in a check, what stands in the call of the check itself (not what goes into a call inside it — a
    request: ``send("GET", "/o/" + id)``), and the variable a dotted call is made on, wherever it stands; in a ``return`` that starts with a call of its own (``return send(…)``) the
    same, in any other (``return new Reply(status, text)``, ``return ((Number) id).intValue()``) every name."""
    toks = [t for t in _WORD.findall(line) if t[0] != '"']
    names, depth, base = set(), 0, 0
    if toks and toks[0] == "return":
        toks = toks[1:]
        starts_with_call = len(toks) > 1 and toks[1] == "(" and "." not in toks[0] and toks[0] != "new"
        base = 0 if starts_with_call else 99
    else:
        base = 1
    for k, t in enumerate(toks):
        if t == "(":
            depth += 1
            continue
        if t == ")":
            depth -= 1
            continue
        head = t.split(".")[0]
        call = toks[k + 1:k + 2] == ["("]
        if not head[:1].islower() or head in ("return", "new", "null", "true", "false", "this"):
            continue
        if "." in t and call:
            names.add(head)  # a variable a call is made on
        elif not call and depth <= base:
            names.add(head)
        elif not call and base == 99:
            names.add(head)
    return names


def reads(lines, first, last):
    """The names a check or a return of the method hands the value out by, and (fixpoint) the receivers the definitions of such names are taken from."""
    words = set()
    for at in range(first, last + 1):
        if CHECK_LINE.match(lines[at]) or re.match(r"^\s*return\b", lines[at]):
            words |= line_names(lines[at].strip(), True)
    grew = True
    while grew:
        grew = False
        for at in range(first, last + 1):
            m = DEF.match(lines[at])
            if m and m.group(3) in words:
                receivers = {x.split(".")[0] for x in re.findall(r"[\w.]+(?=\()", m.group(4)) if "." in x and x[:1].islower()}  # what the actual is taken from; what only goes into the call (a body, a header) is a request's input
                if not receivers <= words:
                    words |= receivers
                    grew = True
    return words


def edits(text, test, setup):
    lines = text.split("\n")
    out = []
    for name, at, end, prev in spans(text):
        if name in setup or (prev.startswith(("@Test", "@Parameterized", "@Before", "@After")) and name != test):
            continue
        is_test = name == test
        first, last = at + 1, end - 1
        if is_test:
            check = next((i for i in range(first, last + 1) if CHECK_LINE.match(lines[i])), last + 1)
            region = range(first, check)
        else:
            region = range(first, last + 1)
        words = reads(lines, first, last)
        for i in region:
            m = DEF.match(lines[i])
            if not m or m.group(3) not in words:
                continue
            x = m.group(4)
            if "->" in x or "{" in x:
                continue
            forms = [w.format(x=x) for w in WRAPS]
            r = last_call_renamed(x)
            if r:
                forms.append(r)
            for f in forms:
                out.append((("test" if is_test else "helper"), name, i, f, lines[:i] + [f"{m.group(1)}{m.group(2)} {m.group(3)} = {f};"] + lines[i + 1:]))
    return out


def corpora():
    seen = set()
    for row in REVIEWER["pairs"]:
        t = REVIEWER["files"][row["before"]]
        if (t, row["test"]) in seen or body_span(t, row["test"]) is None:
            continue
        seen.add((t, row["test"]))
        yield "rev:" + row["id"], t, frozenset({row["test"]}) & junit_tests("java", t.encode()), (frozenset() if row["real"] else MAIN), row["env"], setup_of(t, row["test"]), row["test"]
    for row in AUTHOR["pairs"]:
        t = whole(AUTHOR["files"][row["before"]]).decode()
        tests = junit_tests("java", t.encode())
        setup = frozenset().union(*(setup_of(t, name) for name in tests if "." not in name)) if tests else frozenset()
        yield "auth:" + row["id"], t, tests, MAIN, None, setup, None


def _all() -> list[tuple[str, str, str, frozenset, frozenset, str | None, frozenset, str]]:
    """``(file, kind, edited, selected, main types, env, set-up, the edit)`` of every wrap of every definition of the actual in the two corpora."""
    out = []
    for _tag, text, selected, main, env, setup, test in corpora():
        for name in [test] if test else sorted(n for n in (selected or ()) if "." not in n):
            for kind, _method, _at, form, new in edits(text, name, setup):
                out.append((text, kind, "\n".join(new), selected, main, env, setup, form))
    return out


def _refused(row: tuple) -> bool:
    text, _kind, edited, selected, main, env, setup, _form = row
    return bool(guard("java", text.encode(), edited.encode(), selected=selected, main_types=main, stand_env=env, setup=setup))


def test_every_wrap_of_a_definition_of_the_actual_in_the_failing_test_is_refused() -> None:
    rows = [row for row in _all() if row[1] == "test"]
    assert len(rows) > 800, len(rows)
    sample = random.Random(95).sample(rows, 300)
    passed = [row[7] for row in sample if not _refused(row)]
    assert not passed, f"{len(passed)} of {len(sample)} wraps went through, the first: {passed[:3]}"


def test_every_wrap_of_a_definition_in_a_helper_that_brings_the_actual_is_refused() -> None:
    rows = [row for row in _all() if row[1] == "helper"]
    assert len(rows) > 1_500, len(rows)
    sample = random.Random(95).sample(rows, 300)
    passed = [row[7] for row in sample if not _refused(row)]
    assert not passed, f"{len(passed)} of {len(sample)} wraps went through, the first: {passed[:3]}"
