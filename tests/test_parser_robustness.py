"""Parser robustness (external audit 9b3d1d20, verdict handoff/external/01-redos): the linear forms give what the old patterns gave — word for
word on every input tried, not «on the usual files» — and the three bugs of the lexers are gone.  The times are in test_parser_robustness_time.py."""
from __future__ import annotations

import itertools
import random
import re

from tools import secret_rules
from tools.autotest_hints import _ZERO, _helper_ge_zero_calls, _strip_python_comment
from tools.code_skeleton import skeleton
from tools.existing_tests import _PY_CLASS, _PY_TEST, _PY_IMPORT, _python_owners
from tools.step_limits import looks_truncated


def _old_secret_value(raw: bytes) -> bool:  # as the package read a value at 7c1bf4e3, now secret_rules.secret_value
    value = raw.strip()
    if len(value) >= 2 and value[:1] == value[-1:] and value[:1] in (b"'", b'"'):
        value = value[1:-1].strip()
    if not value or value.lower() in secret_rules._FLAG_VALUES:
        return False
    placeholders = list(secret_rules._PLACEHOLDER.finditer(value))
    if placeholders and not secret_rules._PLACEHOLDER.sub(b"", value).strip():
        return any((match.group("default") or b"").strip() for match in placeholders)
    return True


def test_a_value_is_a_secret_or_a_placeholder_as_before() -> None:  # R1: every text of up to six of these chars, and the living forms
    texts = [bytes(chars) for length in range(7) for chars in itertools.product(b"${}: a", repeat=length)]
    texts += [b"${A:${B}}", b"${{ secrets.X }}", b"${DB_PASS}", b"${DB_PASS:}", b"${DB_PASS:secret}", b"${A}${B}", b"pre${A}", b"${A} ${B:x}",
              b"'${A}'", b"${A:${B:c}}", b"${${${x}", b"${" * 50, b"${A}" + b"${" * 50, b"secret"]
    assert [secret_rules.secret_value(text) for text in texts] == [_old_secret_value(text) for text in texts]


def _old_helper_calls(plain: str, names: list[str]) -> list[int]:  # autotest_hints._java of 7c1bf4e3, the calls of a helper
    return [match.start() for name in names for match in re.finditer(rf"\b{re.escape(name)}\s*\([^;{{}}]*?,\s*{_ZERO}\s*\)\s*;", plain)]


def test_the_helper_calls_are_found_as_before() -> None:  # R2
    fillers, tails = ["foo(x)", "x", ",", " ", "{", "}", ";", ")", "(", "\n", ", 0", "0"], [", 0);", ", 0L) ;", ", 0)", ", 1);", ";", "", ",0 );"]
    rng = random.Random(29)  # 1 822 of the 4 000 texts hold a call the old pattern finds (2 432 calls)
    call = lambda: rng.choice(["check(", "helper(", "check (", "xcheck(", "helper  ("]) + "".join(rng.choice(fillers) for _ in range(rng.randint(0, 5))) + rng.choice(tails)  # noqa: E731
    texts = ["".join(call() for _ in range(rng.randint(1, 5))) for _ in range(4000)]
    texts += ["helper(foo(x), 0);", "check(a, 0); check(b, 1); check(c, 0L);", "helper(x, 0) ;"]
    for text in texts:
        assert _helper_ge_zero_calls(text, ["check", "helper"]) == _old_helper_calls(text, ["check", "helper"]), text


def test_a_helper_with_a_nested_call_is_still_found() -> None:
    assert _helper_ge_zero_calls("void t() { helper(foo(x), 0); }", ["helper"]) == [11]


def _old_owner(text: str, match: re.Match[str]) -> str | None:  # the owner of a Python test as it was found at 7c1bf4e3
    classes = [found for found in _PY_CLASS.finditer(text, 0, match.start()) if len(found.group(1)) < len(match.group(1))]
    if not classes:
        return None
    closing = re.compile(rf"^[ \t]{{0,{len(classes[-1].group(1))}}}[^ \t\r\n#]", re.MULTILINE)
    return None if closing.search(text, classes[-1].end(), match.start()) else classes[-1].group(2)


def test_the_owners_of_test_methods_are_as_before() -> None:  # R3
    lines = ["class A:", "  class B:", "    class C:", "\tclass T:", "def test_a():", "  def test_b(self):", "    def test_c(self):", "\tdef test_d(self):",
             "  x = 1", "x = 1", "  # note", "", "    pass", "  async def test_e(self):", "def (", "        def test_f(self):"]
    rng = random.Random(1)
    for _ in range(3000):
        text = "\n".join(rng.choice(lines) for _ in range(rng.randint(1, 14))) + rng.choice(["", "\n"])
        marks = [match for match in _PY_TEST.finditer(text) if match.group(1)]
        assert _python_owners(text, marks) == [_old_owner(text, match) for match in marks], text


def test_an_import_list_is_read_as_before() -> None:  # R5b
    assert _PY_IMPORT.findall("from a.b import (c,\n    d)\nimport e\n") == [("a.b", "(c,\n    d)", ""), ("", "", "e")]


def test_a_json_nested_past_the_recursion_limit_is_cut_not_a_crash() -> None:  # B1
    assert looks_truncated("[" * 5000) is True


def test_a_quote_after_a_backslash_does_not_close_the_string() -> None:  # B2
    assert _strip_python_comment('assert x == "hello \\" # not a comment"  # real comment') == 'assert x == "hello \\" # not a comment"  '


def test_a_class_in_a_block_comment_is_not_in_the_code_map() -> None:  # B3
    text = "/*\npublic class FakeInComment {\n*/\npublic class Real {} // tail\nclass Next {\n  void run() {}\n}\n"
    assert skeleton(text, ".java") == [(4, "public class Real {} // tail"), (5, "class Next {"), (6, "void run() {}")]
