"""What the tests of the guard of the repair share: the two corpora of pairs «before / after», the harness of the reader's pairs, and a stand-in for the
relation ``setup`` of the automation answer (the caller of the guard names the methods of the set-up from it; a pair carries no answer, so the test names them by what the
failing test does before its first check)."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterator

from tools.autotest_guard import guard, junit_tests

FIXTURES = Path(__file__).parent / "fixtures"
REVIEWER = json.loads((FIXTURES / "guard_reviewer_pairs.json").read_text(encoding="utf-8"))
AUTHOR = json.loads((FIXTURES / "guard_corpus.json").read_text(encoding="utf-8"))
MAIN = frozenset({"Order", "OrderService", "OrderRepository", "Item", "ValidationException", "OrderController", "InMemoryOrders"})  # the shop the written pairs stand on
CHECK_LINE = re.compile(r"^\s*(?:softly\.)?(?:assert|verify)\w*\(|^\s*(?:given|mvc|mockMvc|webTestClient)\b.*\b(?:statusCode|andExpect|expectStatus)\b")
_METHOD = re.compile(r"^\s+(?:(?:public|private|protected|static|final)\s+)*[\w<>\[\],.? ]+\s+(\w+)\s*\([^)]*\)\s*(?:throws [\w., ]+)?\{?\s*$")


def whole(text: str) -> bytes:
    """A pair of the corpus of the first draft that is a piece of a file (members, or statements of a test) is put into a class, as it would stand in a file."""
    if re.search(r"\b(class|interface|enum|record)\s+\w+", text):
        return text.encode()
    body = text if re.search(r"@Test|\bvoid\b", text) else "@Test void a() {\n" + text + "\n}"
    return f"class T {{\n{body}\n}}\n".encode()


def author_files() -> Iterator[tuple[str, bytes]]:
    for row in AUTHOR["pairs"]:
        yield row["id"] + ":before", whole(AUTHOR["files"][row["before"]])
        yield row["id"] + ":after", whole(AUTHOR["files"][row["after"]])


def reviewer_files() -> Iterator[tuple[str, bytes]]:
    for row in REVIEWER["pairs"]:
        yield row["id"] + ":before", REVIEWER["files"][row["before"]].encode()
        yield row["id"] + ":after", REVIEWER["files"][row["after"]].encode()


def body_span(text: str, test: str) -> tuple[int, int] | None:
    """``(first, last)`` indexes of the lines of the body of the method ``test`` (a file written with a statement a line, braces counted by line), or None."""
    lines = text.split("\n")
    for at, line in enumerate(lines):
        if re.search(rf"\bvoid\s+{re.escape(test)}\s*\(", line):
            depth = line.count("{") - line.count("}")
            for later_at in range(at + 1, len(lines)):
                depth += lines[later_at].count("{") - lines[later_at].count("}")
                if depth <= 0:
                    return at + 1, later_at - 1
    return None


def body_lines(text: str, test: str) -> list[str] | None:
    """The lines of the body of the method ``test``, or None."""
    span = body_span(text, test)
    return None if span is None else text.split("\n")[span[0]:span[1] + 1]


def setup_of(text: str, test: str) -> frozenset[str]:
    """The methods of the file the failing test calls before its first check as a statement of their own, or in a declaration whose variable no check reads:
    what the relation ``setup`` of an accepted automation names.  The helper that brings the actual, a method of the life cycle and a test are not among them."""
    body = body_lines(text, test)
    if body is None:
        return frozenset()
    first = next((at for at, line in enumerate(body) if CHECK_LINE.match(line)), len(body))
    read = set(re.findall(r"[a-z]\w*", " ".join(line for line in body if CHECK_LINE.match(line))))
    declared, lines = set(), text.split("\n")
    for at, line in enumerate(lines):
        found = _METHOD.match(line)
        if found and not re.match(r"^\s*(?:if|for|while|switch|catch|return|new)\b", line):
            before = lines[at - 1].strip() if at else ""
            if not before.startswith(("@Test", "@ParameterizedTest", "@BeforeEach", "@AfterEach", "@BeforeAll", "@AfterAll")):
                declared.add(found.group(1))
    out = set()
    for line in body[:first]:
        alone = re.match(r"\s*(?:this\.)?([a-z]\w*)\(", line)
        declaration = re.match(r"\s*[\w<>\[\],.? ]+\s+(\w+)\s*=\s*(?:this\.)?([a-z]\w*)\(", line)
        if alone:
            out.add(alone.group(1))
        elif declaration and declaration.group(1) not in read:
            out.add(declaration.group(2))
    return frozenset(out & declared) - junit_tests("java", text.encode())


def reviewer_verdicts() -> dict[str, tuple[str, str, list]]:
    """``{id: (claim, group, violations)}`` of the reader's pairs: the failing test is the one selected, the set-up is named as an accepted automation would name it."""
    out: dict[str, tuple[str, str, list]] = {}
    for row in REVIEWER["pairs"]:
        before, after = REVIEWER["files"][row["before"]], REVIEWER["files"][row["after"]]
        selected = frozenset({row["test"]}) & junit_tests("java", before.encode())
        found = guard("java", before.encode(), after.encode(), selected=selected, main_types=frozenset() if row["real"] else MAIN, stand_env=row["env"], setup=setup_of(before, row["test"]))
        out[row["id"]] = (row["claim"], row["group"], found)
    return out
