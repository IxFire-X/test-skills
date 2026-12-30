"""Parser robustness (external audit 9b3d1d20): the n-squared inputs of the audit, 100–190 KB each, through the production calls in a child
interpreter (the frame of test_hunt8_d6_regex_time: the budget is many times a linear pass, a child past HARD_LIMIT is killed).  At 7c1bf4e3,
on these inputs R1 did not finish in 8 s, R2 and R3 took 3–6 s, R4 (190 KB) 1.6 s, R5b (190 KB) 0.8 s; the fixes 0.003–0.06 s for R4 and R5b.
The budgets follow the pace of the machine (the frame), as the gate runs these tests side by side."""
from __future__ import annotations

import os
import subprocess
import sys

import pytest

from tests.test_hunt8_d6_regex_time import HARD_LIMIT, ROOT, _time


def test_r1_an_unclosed_placeholder_of_a_password() -> None:
    _time(r"""
from pathlib import Path
from tools.secret_rules import _has_password
def run():
    assert _has_password(Path("app.properties"), b"password=" + b"${" * 50_000)
""", 2.0)


def test_r2_calls_of_a_helper_left_open() -> None:
    _time(r"""
from tools.autotest_hints import _java
text = "class T {\n  void helper(int a, int b) { assertThat(a).isGreaterThanOrEqualTo(b); }\n  @Test void t() {\n" + "helper(" * 14_000 + "\n}}\n"
def run():
    list(_java(text))
""", 2.0)


def test_r3_the_test_methods_of_a_python_file_that_does_not_parse() -> None:
    _time(r"""
from tools.existing_tests import _python_tests
text = "class C:\n" + "    def test_a(self): pass\n" * 4_000 + "def (\n"
def run():
    assert len(list(_python_tests(text))) == 4_000
""", 2.0)


def test_r4_class_heads_without_a_brace() -> None:
    _time(r"""
from pathlib import Path
from tools.run_tests import _java_class
text = "class T { " + "class A " * 24_000 + "}"
def run():
    _java_class(Path("T.java"), text)
""", 0.5)


def test_r5b_import_lists_left_open() -> None:
    _time(r"""
from tools.existing_tests import _PY_IMPORT
text = "from a import (\n" * 12_000
def run():
    _PY_IMPORT.findall(text)
""", 0.25)


def test_r6_an_id_that_ends_in_a_long_run_of_digits_and_then_a_letter() -> None:
    _time(r"""
from tools.carry import id_ranges
def run():
    id_ranges(["TC-" + "1" * 100_000 + "a"] * 3)
""", 0.25)


def test_r7_the_numbers_of_a_cut_whose_ids_are_long() -> None:
    _time(r"""
from tools.carry import next_numbers
cut = {"test_cases": [{"case_id": "TC-B1-" + "9" * 100_000 + "x"}] * 5 + [{"case_id": "TC-B1-0007"}], "requirements": [{"requirement_id": "CREQ-B1-" + "7" * 100_000}]}
def run():
    assert next_numbers(cut, "B1") == {"case": 8, "requirement": 1}
""", 0.25)


def test_the_number_of_a_requirement_looked_for_as_a_word_over_long_lines() -> None:  # covers: requirement_lines.held_by_place (the number as a word)
    _time(r"""
from tools.requirement_lines import held_by_place
document = ("FR-" * 40_000 + "\n" + "a.-" * 40_000 + "\n" + "| FR-600 | FR-6.1 |\n" * 2_000).encode("utf-8")
sought = {("d.md", "FR-6"): "FR-6 text"}
def run():
    assert held_by_place(sought, [], [], {"d.md": document}, {}, {}) == set()
""", 1.0)


def test_the_numbers_the_marker_did_not_take_among_thousands_of_numbers_and_long_words() -> None:  # covers: requirement_lines._WRITTEN
    _time(r"""
from tools.requirement_lines import missing_numbers, words_about
text = "".join(f"D{n}. x\n" for n in range(1, 5_001))
places = {"d.md": [(n, f"D{n}") for n in range(1, 5_001)]}
rows = [{"text": "a-" * 50_000 + "1.2" * 20_000, "provenance": ["d.md:1"]}] + [{"text": f"D{n}.", "provenance": [f"d.md:{n}"]} for n in range(2, 4_000)]
def run():
    found = missing_numbers(rows, places, {"d.md": text})
    assert len(found) == 1_001 and len(words_about(["_a" * 100_000 + " D4000"], found)) == 1
""", 1.0)


_CELL = """
from tools.cases_import import password_cells
case = {"row": 2, "key": "", "title": "t", "objective": %s, "preconditions": "", "steps": [], "management": {"custom_fields": {}}}
def run(): password_cells([case])
"""


def test_a_cell_of_a_long_word_with_no_key() -> None:  # the widest cell a CSV holds: a prefix of a key was tried from every letter of it
    _time(_CELL % '"a" * 131_072', 2.0)


def test_a_cell_of_one_word_full_of_keys() -> None:
    _time(_CELL % '"pwd" * 43_690', 2.0)


_HIDE = """
from tools.cases_import import hide_passwords
case = {"row": 2, "key": "", "title": "t", "objective": %s, "preconditions": "", "steps": [], "management": {"custom_fields": {}}}
def run(): hide_passwords([case])
"""


def test_the_replacement_on_a_megabyte_cell_with_one_value_in_every_line() -> None:  # covers: _ASSIGNED, _PARAMETER, _whole; one finding, the second pass takes 45 000 of the same
    _time(_HIDE % '"password: Qwerty123 " + "и Qwerty123 в ответе. " * 45_000', 3.0)


def test_the_replacement_on_a_megabyte_cell_of_a_hundred_values() -> None:  # covers: hide_passwords (the one expression of the second pass over a hundred values)
    _time(_HIDE % '"".join(f"password: Qwerty{n:04d} " for n in range(100)) + "Qwerty0042 и Qwerty0099 в ответе. " * 30_000', 3.0)


def test_the_replacement_on_a_cell_of_findings_with_a_quote_that_never_closes() -> None:  # covers: _whole, _hide_cell; 70 000 findings that do not merge: the replacement cut the whole text for each (8 s and more)
    _time(_HIDE % '"password = “x " * 70_000', 3.0)


def test_the_replacement_on_a_cell_of_findings_in_one_word_with_no_blank() -> None:  # covers: _whole; each finding looked for the next blank to the end of the cell
    _time(_HIDE % '"password:" * 100_000', 3.0)


def test_a_key_of_a_reference_case_that_is_one_long_word() -> None:  # covers: _ZEPHYR_KEY
    _time("""
from tools.reference_match import reference_label
case = {"key": "A" * 131_072 + "-T", "row": 2}
def run(): reference_label(case)
""", 0.25)


def test_the_cells_the_reader_takes_put_as_the_package_passes_them_on() -> None:  # covers: _masked, _spans, _decode, _rebuilt, _FIELDS, _QUOTED, _PARAMETER; a megabyte of 8-column rows, a value and a parameter in each
    _time(r"""
import csv, io
from tools.cases_import import _masked, hide_passwords, read_cases
step = "Test Script (Step-by-Step) - "
rows = [["Name", "Objective", "Labels", step + "Step", step + "Test Data", step + "Expected Result", "Test Script (Plain Text)", "Test Script (BDD)"]]
for n in range(5_000):
    rows.append([f"Кейс {n}", "цель {name}", "a, b, c", "Открыть", f"логин u{n} password: Qwerty{n}x {{name}}", "Готово", "строка " * 8, "дано " * 8])
stream = io.StringIO(newline="")
csv.writer(stream).writerows(rows)
data = stream.getvalue().encode("utf-8")
assert len(data) > 900_000
cases = read_cases(data, hide=False)
hidden = hide_passwords(cases)[0]
def run(): _masked(data, cases, hidden)
""", 3.0)


def test_the_cut_of_a_file_into_cells_in_one_pass() -> None:  # covers: _spans, _decode, _FIELDS, _QUOTED; 250 KB of quotes, of pairs of quotes, of delimiters, of line breaks, of an open quote
    _time(r"""
from tools.cases_import import _decode, _spans
texts = ['"' * 250_000, '""' * 125_000, '"' + 'a"",' * 62_500, "," * 250_000, chr(13) * 250_000, (chr(13) + chr(10)) * 125_000, ';"' * 125_000, '"x' * 125_000]
def run():
    for delimiter in ",;":
        for text in texts:
            for cut in _spans(text, delimiter):
                if cut:
                    _decode(text[cut[0][0]:cut[0][1]])
""", 6.0)


def test_the_check_of_a_file_with_thousands_of_different_values() -> None:  # covers: hide_passwords, _masked, _alternation; each value was a branch of the one expression: 1.5 MB took 4 s, 3 MB 13 s
    _time(r"""
import csv, io, random, string
from pathlib import Path
from tools.cases_import import read_cases, refuse_secrets
step = "Test Script (Step-by-Step) - "
rnd = random.Random(1)
rows = [["Name", step + "Step", step + "Test Data", step + "Expected Result"]]
for n in range(10_000):
    value = "".join(rnd.choice(string.ascii_letters + string.digits) for _ in range(10)) + "A1"
    rows.append([f"Кейс {n}", "Открыть", f"логин u{n} password: {value}", f"Вошёл {value}"])
stream = io.StringIO(newline="")
csv.writer(stream).writerows(rows)
data = stream.getvalue().encode("utf-8")
cases = read_cases(data, hide=False)
def run():
    refuse_secrets(Path("."), "c.csv", data, cases)
""", 8.0)


def test_the_lines_of_a_file_with_thousands_of_different_values() -> None:  # covers: hidden_bytes, _quoted, _alternation; the output step looks for each value hidden in a cell in the whole text: thousands of them are one tree, not a branch each
    _time(r"""
import csv, io, random, string
from pathlib import Path
from tools.cases_import import hidden_bytes
step = "Test Script (Step-by-Step) - "
rnd = random.Random(1)
rows = [["Name", step + "Step", step + "Test Data", step + "Expected Result"]]
for n in range(8_000):
    value = "".join(rnd.choice(string.ascii_letters + string.digits) for _ in range(10)) + "A1"
    rows.append([f"Кейс {n}", "Открыть", f"логин u{n} password: {value}", f"Вошёл {value}"])
stream = io.StringIO(newline="")
csv.writer(stream).writerows(rows)
data = stream.getvalue().encode("utf-8")
def run():
    hidden_bytes(data)
""", 6.0)


def test_the_output_step_on_the_text_of_a_file_with_thousands_of_hidden_values() -> None:  # covers: _quoted, _alternation, _spans, _decode; the text and the values by hand: a row of 20 000 values as a flat row of branches took 5 s, the tree 0.5 s
    _time(r"""
import csv, io, random, string
from tools.cases_import import _quoted
step = "Test Script (Step-by-Step) - "
rnd = random.Random(1)
rows = [["Name", step + "Step", step + "Test Data", step + "Expected Result"]]
values = []
for n in range(20_000):
    value = "".join(rnd.choice(string.ascii_letters + string.digits) for _ in range(10)) + "A1"
    values.append(value)
    rows.append([f"Кейс {n}", "Открыть", f"логин u{n} password: {value}", f"Вошёл {value}"])
stream = io.StringIO(newline="")
csv.writer(stream).writerows(rows)
text = stream.getvalue()
def run():
    assert _quoted(text, values).count("<пароль>") == 40_000
""", 4.0)


def test_the_output_step_with_a_chain_of_values_nested_in_each_other_among_thousands() -> None:  # covers: _alternation, _quoted; 24 000 values and a chain of 45, each the head of the next (the length of a password at its edge): the whole set fell to a flat row, 7 s against 0.6 s
    _time(r"""
import csv, io, random, string
from tools.cases_import import _quoted
step = "Test Script (Step-by-Step) - "
rnd = random.Random(1)
rows = [["Name", step + "Step", step + "Test Data", step + "Expected Result"]]
values = []
for n in range(24_000):
    value = "".join(rnd.choice(string.ascii_letters + string.digits) for _ in range(10)) + "A1"
    values.append(value)
    rows.append([f"Кейс {n}", "Открыть", f"логин u{n} password: {value}", f"Вошёл {value}"])
stream = io.StringIO(newline="")
csv.writer(stream).writerows(rows)
text = stream.getvalue()
chain = ["Qwerty" + "x" * size for size in range(45)]
def run():
    assert _quoted(text, values + chain).count("<пароль>") == 48_000
""", 4.0)


def test_the_denial_of_a_mark_of_an_unset_requirement_over_a_long_line() -> None:
    _time(r"""
from tools.scope_pause import _cuts
text = "не " * 40_000 + "открытых вопросов нет. " * 20_000 + " " * 60_000 + "требует уточнения"
def run():
    assert _cuts(text)
""", 2.0)


def test_the_replacement_on_a_cell_of_arrays_under_password() -> None:  # covers: _ARRAY_STRING, _STRUCTURE, _CODE, _ARRAY_OPEN; 60 000 arrays, a string with escapes and a code in each
    _time(_HIDE % '\'{"password": ["ab\\\\"c1", "x"], "password": ["required"], "password": [ "\\\\\\\\ " \' * 20_000', 3.0)


def test_the_declaration_with_a_type_over_long_runs_of_a_key_a_type_and_blanks() -> None:  # covers: _SOURCE_TYPED_LITERAL and _TYPE, the piece of it that takes a type; the runs a type and its blanks can split in many ways (60 KB each: linear 0.1 s, quadratic seconds)
    _time(r"""
from tools.secret_rules import token_signature_rule
n = 60_000
text = (b"password " + b"a" * n + b"\npassword:" + b" " * n + b"x\n" + b"password a " * (n // 10) + b"\npassword: a<" + b"[" * n
        + b"\ntoken :=" + b" " * n + b"x\npassword: String" + b" " * n)
def run():
    token_signature_rule(text, source=True)
""", 0.5)


def test_c7_the_ids_in_the_text_of_a_note() -> None:
    _time(r"""
from tools.review_canaries import FOR_NOTE, named_cases
dashes = {"message": "TC-" + "-" * 190_000, "evidence": [("EXP-" + "-" * 20 + " ") * 8_000, "ЕXP-" * 40_000], "related_ids": []}
def run():
    named_cases(dashes, {"TC-S": "TC-S"}, FOR_NOTE)
""", 0.5)


def test_c7_the_lists_and_ranges_of_cases_in_the_text_of_a_note() -> None:
    _time(r"""
from tools.review_canaries import FOR_NOTE, named_cases
texts = ["TC-" + "1" * 190_000, "TC-" + "1-" * 95_000 + "1", "TC-1" + ".." * 90_000 + "1", "TC-001, 002 и 003; " * 9_000, "TC-001" + " " * 190_000 + "и", "TC-001/" + "-002/" * 40_000]
def run():
    for text in texts:
        named_cases({"message": text, "evidence": [], "related_ids": []}, {"TC-001": "TC-001", "TC-002": "TC-002"}, FOR_NOTE)
""", 0.5)


def test_the_template_of_the_name_over_long_runs_of_braces() -> None:  # covers: _BRACED, _FIELD_WORD; a template of 100 KB of open and of closed braces (the schema stops it at 120 signs, the check does not rely on it)
    _time(r"""
from tools.skillsrc_manifest import name_template_problem
text = "{" * 100_000 + "}" * 100_000 + "{a" * 50_000
def run():
    assert name_template_problem(text, "")
""", 2.0)


def test_the_unread_notes_of_the_first_review_of_the_automation_over_long_texts_and_many_files() -> None:
    _time(r"""
from tools.run_report import _unread_notes
files = [{"file_id": f"FILE-{n}", "path": f"tests/test_{n}.py"} for n in range(300)]
symbols = [{"file_id": f"FILE-{n}", "symbol_id": f"SYMBOL-{n}"} for n in range(300)]
automation = {"artifacts": {"generated_files": files, "generated_symbols": symbols, "implementation_relations": [{"case_id": f"TC-{n}", "file_id": f"FILE-{n}"} for n in range(300)]}}
owners = {f"TC-{n}": f"TC-{n}" for n in range(300)}
rows = [{"severity": "WARNING", "message": text, "evidence": [text], "related_ids": ["TC-299"]} for text in ("FILE-1" * 30_000, "FILE-" * 40_000 + "1", "tests/test_" * 20_000, "a" * 190_000)]
def run():
    _unread_notes(rows, owners, automation, ({"FILE-0"}, {"TC-0"}))
""", 2.0)


def test_the_expressions_of_the_collection_over_long_texts() -> None:  # covers: _OPENING, _RESERVED, _SECRET_NAMES, _PATH_BAD, _PATH_PARAMETER, _ESCAPED, _CLASS, _STACKED, _REPEAT, build
    _time(r"""
from tools.collection_postman import _RESERVED, _SECRET_NAMES, _plain_path, literal, safe_pattern
texts = ["{" * 300_000, "{a" * 100_000 + "{" + "b" * 100_000, "api-" * 60_000, "x-auth" * 40_000, "/" + "{a" * 100_000, "/" + "a" * 300_000]
def run():
    for text in texts:
        literal(text), _plain_path(text, parameters=True), _SECRET_NAMES.search(text), _RESERVED.search(text)
    for pattern in ("[" * 200, "\\" * 100, "(" * 100 + ")" * 100, "{1," * 60, "x" * 300_000):
        safe_pattern(pattern)
""", 1.0)


def test_the_mark_of_a_setup_over_long_texts() -> None:  # covers: _PLAIN, _PLAIN_PAIR, _note
    _time(r"""
from tools.quarantine import _note
texts = ["expected: 1 " * 20_000, "expected" + " " * 200_000 + "1", "expected: " + "1" * 200_000, "status code" + " " * 200_000]
def run():
    for text in texts:
        _note("SETUP-1", text)
""", 1.0)


def test_the_mark_of_a_setup_over_long_rows_refs_and_bodies() -> None:  # covers: _ROWS, _note
    _time(r"""
from tools.quarantine import _note
texts = ["rows TC-a" + "+TC-a" * 50_000, "rows TC-" + "a." * 100_000 + "+", "SETUP-1 " + "_" * 300_000, "failed: HTTP " * 20_000, "failed: HTTP 500" + "0" * 300_000, "body" * 80_000, "SETUP-" * 50_000]
def run():
    for text in texts:
        _note("SETUP-1", text)
""", 1.0)


def test_the_frames_of_a_trace_of_slashes_prefixes_and_open_causes() -> None:  # covers: _TRACE_FRAME, _CAUSE_HEAD, _SUPPRESSED_HEAD; a line of 60 000 module prefixes, of 20 000 versions, a dotted word with no bracket, 10 000 heads of a cause
    _time(r"""
from tools.run_tests import trace_frames
text = ("x: y\n\tat " + "a/" * 30_000 + "b.c(D.java:1)\n\tat " + "m@1/" * 20_000 + "\n\tat " + "a.b." * 30_000 + "\n" + "\n  Caused by:" * 10_000
        + "\n\tat " + "/" * 100_000 + "\n" + "\n \tSuppressed:" * 10_000)
def run():
    trace_frames(text)
""", 0.5)


def test_the_class_of_a_failure_with_a_type_of_a_hundred_thousand_characters() -> None:  # covers: _TYPE_NAME, failure_class
    _time(r"""
from tools.run_tests import failure_class
def run():
    for type_ in ("a." * 50_000, "a" * 100_000, "a.b$" * 25_000):
        assert failure_class(type_, "x\n" * 50_000, frozenset({"p.A"}), {})[0] == "unclear"
""", 0.25)


def test_a_line_of_a_generated_test_that_is_one_long_word_after_a_check_word() -> None:  # covers: _CHECK_STATEMENT
    _time(r"""
from tools.run_tests import failure_class
lines = ["assert" + " " * 100_000, "expect" + "x" * 100_000, "assertassert" * 20_000, ("fail " + "verify" * 10) * 8_000]
frames = "\n".join(f"\tat p.G.m(G.java:{n})" for n in range(1, 5))
def run():
    assert failure_class("java.lang.IllegalStateException", "java.lang.IllegalStateException: x\n" + frames, frozenset(), {"p.G": lines})[0] in {"check", "test_code"}
""", 0.25)


def test_the_guard_reads_a_dotted_type_of_many_words_and_a_literal_of_many_spaces() -> None:  # covers: CHECK_TYPE, _ONE; a type of 15 000 words, a string of 60 000 signs of white space, 9 000 open calls
    _time(r"""
from tools.autotest_guard import guard
body = "x = " + "Aa." * 15_000 + "Check.b(); String s = \"" + "a b " * 15_000 + "\"; int y = " + "f(" * 9_000 + "1" + ")" * 9_000 + ";"
text = ("class T { @Test void a() { " + body + " } }").encode()
def run():
    guard("java", text, text + b" ", selected=frozenset({"a"}), main_types=frozenset(), stand_env=None)
""", 2.0)


def test_a_trace_of_many_causes_references_of_a_setup_and_names_of_a_test_helper() -> None:  # covers: _CAUSE_HEAD, _TRACE_FRAME, _TEST_NAME, SETUP_REF; 5 000 causes, 20 000 references with no end, a class name of 100 000 letters
    _time(r"""
from tools.run_tests import failure_class
head = "java.lang.IllegalStateException: x\n\tat com.acme.shop.support." + "A" * 100_000 + "TestUtils.go(" + "a" * 50_000 + ".java:1)\n"
text = head + "Caused by: a.B: c\n\tat com.acme.shop.support." + "B" * 100_000 + "IT.go(X.java:1)\n" * 4 + "Caused by: a.B: c\n" * 5_000 + "SETUP-" * 20_000 + "-"
def run():
    failure_class("java.lang.IllegalStateException", text, frozenset(), {}, namespaces=frozenset({"com.acme.shop"}))
""", 0.5)


_GUARD = """
from tools.autotest_guard import guard
def refuse(before, after, test="a", setup=frozenset()):
    return guard("java", before.encode(), after.encode(), selected=frozenset({test}), main_types=frozenset(), stand_env=None, setup=setup)
"""


def test_the_guard_traces_values_through_long_chains_and_names_set_one_by_another() -> None:  # covers: _asked, _answers, _issues, _by_address, _set_to, _filled, ADDRESS, _givens, _marks, _saves, the fixed point of _Cone
    _time(_GUARD + r"""
chain = "class T { @Test void a() { Reply v0 = send(\"/x\"); " + " ".join(f"Reply v{i} = v{i - 1}.next();" for i in range(1, 300)) + " assertEquals(v299.id(), r.id()); } }"
sets = "class T { @Test void a() { " + "v = v.next(\"a\"); " * 300 + "assertEquals(v.id(), r.id()); } }"
names = "class T { @Test void a() { String a0 = a1 + a1; " + " ".join(f"String a{i} = a{i + 1} + a{i + 1};" for i in range(1, 300)) + " Reply v = client.get(a0); assertEquals(v.id(), r.id()); } }"
helpers = "class T { " + " ".join(f"Reply h{i}() {{ h{i + 1}(); h{i + 1}(); return h{i + 1}(); }}" for i in range(60)) + " @Test void a() { Reply v = h0(); assertEquals(v.id(), r.id()); } }"
saves = "class T { @Autowired Repo owners; T(" + ",".join(f"Repo p{i}" for i in range(2_000)) + ") { " + " ".join(f"f{i} = p{i};" for i in range(2_000)) + " } @Test void a() { " + "var v = owners.save(1); " * 300 + "assertEquals(v.id(), r.id()); } }"
def run():
    for text in (chain, sets, names, helpers, saves):
        refuse(text, text.replace("assertEquals(", "assertEquals( "))
        refuse(text, text.replace("{ @Test", "{  @Test").replace("next(", "next(1"))
""", 3.0)


def test_the_guard_refuses_a_test_of_four_thousand_changed_checks_and_of_seven_thousand_variables_at_once() -> None:  # covers: _statements, _var_roles, _Cone; the bombs of the reader: 4 000 changed checks (36 s), 7 000 variables (more than a minute)
    _time(_GUARD + r"""
checks = "class T { @Test void a() { " + " ".join(f"assertEquals({i}, f({i}));" for i in range(4_000)) + " } }"
chain = "class T { @Test void a() { int v0 = f(); " + " ".join(f"int v{i} = f(v{i - 1});" for i in range(1, 7_000)) + " assertEquals(1, v6999); } }"
def run():
    assert refuse(checks, checks.replace("f(", "g("))[0].rule == "П10"
    assert refuse(chain, chain.replace("f(", "g("))[0].rule == "П10"
""", 2.0)


def test_the_guard_refuses_nine_thousand_blocks_one_in_another_at_once() -> None:  # covers: _statements, MAX_NESTING; the bomb of the reader: 9 000 nested ifs took 659 MB
    _time(_GUARD + r"""
text = "class T { @Test void a() { " + "if (c) { " * 9_000 + "assertEquals(1, f());" + " }" * 9_000 + " } }"
def run():
    assert refuse(text, text.replace("f()", "g()"))[0].rule == "П10"
""", 2.0)


def test_the_guard_closes_five_thousand_helpers_in_a_chain_and_six_thousand_methods_in_a_file() -> None:  # covers: _helpers, _cut, _methods
    _time(_GUARD + r"""
chain = "class T { @Test void a() { m0(); } " + " ".join(f"void m{i}() {{ m{i + 1}(); }}" for i in range(5_000)) + " void m5000() { assertEquals(1, 1); } }"
many = "class T { @Test void a() { assertEquals(1, h0()); } " + " ".join(f"int h{i}() {{ return h{i + 1}(); }}" for i in range(2_000)) + " int h2000() { return 1; } }"
def run():
    assert refuse(chain, chain.replace("m0(); }", "m0(); } int z;", 1))
    assert not refuse(many, many.replace("return 1;", "return 1; /* a comment */"))
""", 4.0)  # 0.013 s at a hundred methods, about 1 s here: the growth is nearly straight, the slow machine of GitHub took over two


def test_the_guard_compares_two_long_bodies_without_aligning_them() -> None:  # covers: _new_indexes, _body_rules; 480 equal statements of a helper changed one by one took 14 s with an alignment of the tokens (300 here: the helper is read like a test, whose limit is 400)
    _time(_GUARD + r"""
before = "class T { @Test void a() { h(); assertEquals(1, f()); } void h() { " + "x = f(); " * 300 + " } }"
def run():  # ``h`` is a set-up named by the automation: a helper the value of a check comes through is closed whole (П14) and would never be compared
    assert refuse(before, before.replace("x = f();", "y = g();"), setup=frozenset({"h"})) == []
    assert refuse(before, before.replace("x = f();", "x = f(); x = f();"), setup=frozenset({"h"}))[0].rule == "П10"
""", 0.5)


def test_the_guard_reads_a_text_of_many_escapes_and_invisible_signs() -> None:  # covers: _ESCAPE, _CONTROL, _NOT_ASCII, _BIDI, _EOL, _REST_OF_LINE of java_text; 100 000 backslashes and u's, 100 000 signs that are no ASCII
    _time(r"""
from tools.java_text import java_obscured
texts = ["\\" * 100_000 + "u0061", "\\u" * 50_000, "\\" + "u" * 100_000 + "0061", "\u00e9" * 100_000, "// " + "\u200b" * 100_000, '"' + "\u202e" * 100_000, "\r" * 100_000, "a\n" * 50_000 + "\x01"]
def run():
    for text in texts:
        java_obscured(text)
""", 2.0)


def test_notes_of_the_marker_a_line_of_labels_and_of_dashes_is_read_in_a_pass() -> None:  # covers: marker_notes.parse_note (no regular expression: the labels of a pair, the 4 parts of a gap, the places of a reason), 40 000 labels, 100 000 dashes
    _time(r"""
from tools.marker_notes import parse_note
pair = "SREQ-0001: t" + " — по документу: а; по коду: б (почему: в; a/B.java:1, " * 40_000
dashes = "SREQ-0001: t" + " — x" * 100_000
def run():
    parse_note(pair)
    parse_note(dashes)
    parse_note(dashes, {"SREQ-0001"})
""", 2.0)


def test_notes_of_the_marker_the_theme_and_the_5xx_of_a_question_are_read_in_a_pass() -> None:  # covers: marker_notes._STATUS, _TEXT, _FIVE and the pieces they are made of: _ANSWER, _BEFORE, _GAP, _LIST, _DENIED, _SPAN, _END, _THINGS (the words of a match are bounded, the line is cut at LINE_LIMIT), 400 000 characters of the shapes that make a word-chain regex quadratic
    _time(r"""
from tools.marker_notes import question_theme, says_5xx
words = ["отвеча" * 700, "статус " * 700, "ответ статус " * 700, "status 5 " * 700, "http " + "а " * 1500 + "500", "не более 500 " * 400, "5xx " * 900, "статус" + "а" * 3900, "точн" * 1000 + " ", "код" + "а" * 3900, "текст " * 700, "возвраща" * 500, "\n ".join(["—"] * 2000), "выда" + " " * 3900, "ответ a" * 500, "ответ " + "404 или " * 500, "ответ " + "500, " * 800, "даёт /1 " * 500, "даёт " + "a/" * 1900 + "500", "ответ 500 " * 400, "статус 500" + " " * 3900, "ответ 500 000 " * 300, "не 500 " * 600, "не" + " " * 3900, "не " + "404 или " * 480, "вместо 500, " * 320, "не 500-" * 500, "не 500" + ", 500" * 700, "не 500 или " * 350, "не 500" + "/500" * 900]
big = " ".join(words) * 100
note = {"kind": "question", "theme": "", "topic": big, "ask": big}
def run():
    for text in [*words, big]:
        says_5xx(text)
        question_theme({**note, "topic": text, "ask": text})
    question_theme(note)
""", 0.5)


def test_the_words_of_the_pause_are_cut_and_read_in_a_pass() -> None:  # covers: pause_text._block_end, shown_words, _words, _tail, _start, environment, is_russian, label_of, place_words, requirements_count, render (string operations, no expression of its own), 400 000 characters of a word, of a line and of the words of the marking
    _time(r"""
from tools.pause_text import _block_end, _start, _tail, _words, environment, is_russian, label_of, place_words, requirements_count, render, shown_words
words = "SREQ-0001 слово, " * 25_000
line = "я" * 400_000
item = {"n": 1, "group": "статус", "line": 3, "path": "a.md", "quote": _start(words), "unclear": words, "ask": words, "last_line": 3, "insert_after": _tail(words), "phrase": "x"}
def run():
    _words(words, "SREQ-0001", lambda code: "FR-01 (строка 3)")
    for text in (line, words):
        _start(text)
        _tail(text)
        is_russian(text)
    render([item] * 20, ["r"], None, 0)
    environment({"topic": words, "ask": words})
    label_of(line)
    label_of(" ".join(["-"] * 200_000) + words)
    place_words(line, 3, line, line)
    requirements_count(400_000)
    shown_words(words)
    _block_end(["```", "x"] * 50_000, 1, 99_999)
    _block_end(["| a |"] * 100_000, 5, 5)
    shown_words(line)
""", 4.0)


def test_the_named_sections_nothing_was_taken_from_are_found_in_a_pass() -> None:  # covers: scope_pause.named_empty, requirement_lines.mark_lines, requirement_lines.named_line
    _time(r"""
from pathlib import Path
from tools.scope_pause import named_empty
from tools.requirement_lines import named_line
text = "".join(f"## Раздел {n}\nFR-{n}. Требование номер {n}.\n\n" for n in range(20_000))
requirements = [{"source_requirement_id": f"SREQ-{n}", "display_order": n, "text": "x", "provenance": [f"a.md:{3 * n + 2}", f".pilot-runs/r/doc-sections/{n:016x}.md:{n}"]} for n in range(0, 20_000, 2)] * 5
marker = {"artifacts": {"analytics_documentation": {"requirements": requirements}}}
docs = [f"a.md#Раздел {n}" for n in range(0, 20_000, 100)]
def run():
    rows = named_empty(marker, {"a.md": text}, docs, Path("."))
    for row in rows:
        named_line(row)
""", 4.0)


def test_the_java_level_of_a_gradle_build_is_read_in_a_pass() -> None:  # covers: discover_project._GRADLE_LEVEL, GRADLE_TOOLCHAIN (release security review 1a36e718, N1: 40 000 spaces after jvmToolchain took 20-30 s)
    _time(r"""
import tempfile
from pathlib import Path
from tools.discover_project import java_api_level
root = Path(tempfile.mkdtemp())
(root / "build.gradle").write_text("jvmToolchain" + " " * 40_000 + "x", encoding="utf-8")
def run():
    assert java_api_level(root) is None
""", 2.0)


def test_the_jdk_of_a_gradle_build_is_read_in_a_pass() -> None:  # covers: ready.jdk_rows() (release security review 1a36e718, N1: 14 000 unclosed comments took 20-30 s)
    _time(r"""
import os, tempfile
from pathlib import Path
from tools.ready import jdk_rows
root = Path(tempfile.mkdtemp())
(root / "build.gradle").write_text("/* " * 14_000 + "\n", encoding="utf-8")
os.environ["JAVA_HOME"] = str(root / "jdk-21")
def run():
    assert jdk_rows(root, {"root": ".", "stack": {"language": "java", "build_tool": "gradle"}}) == []
""", 2.0)


# --------------------------------------------------------------------------------------------------------------------------------------------------------
# release 0.10.1, package I4: every expression of tools/ that is new or changed in v0.10 (62 had no line here: retro 19.12.2026, regex_time_check.py), one table:
# the expression (or the function whose call holds it) -> hostile strings, built to a size n.  A row is run at n = 20 000 and 40 000 through the call the code makes
# (search, match, fullmatch, sub, finditer, findall or the function): it fails when 40 000 take 1.0 s of the processor or more, or more than 2.5 times the time of
# 20 000 and 0.1 s over (a doubled text must take about twice as long).  Where the input is cut before the call, the row calls the function that cuts it.
# --------------------------------------------------------------------------------------------------------------------------------------------------------

_TABLE_HEAD = r"""
import sys, time, tempfile
from pathlib import Path
from tools import (automation_text as at, carry, case_projections as cp, design_hints as dh, doc_sections as ds, next_step as ns, project_inventory as pi,
                   java_text as jt, ready as rd, repair_circle as rc, review_canaries as rv, run_journal as rj, scope_pause as sp, step_size as ss)
ROWS = []
def row(covers, call, *builders):
    ROWS.append((covers, call, builders))
"""

_TABLE_TAIL = r"""
for covers, call, builders in ROWS:
    seen, crashed = [], "-"
    for n in (20_000, 40_000):
        items = [build(n) for build in builders]
        print("start", covers, n, flush=True)
        started = time.process_time()
        try:
            for item in items:
                call(item)
        except Exception as error:
            crashed = type(error).__name__
        seen.append(time.process_time() - started)
        if seen[0] >= 1.0 or crashed != "-":
            break
    print("row", covers, crashed, *("%.3f" % seconds for seconds in seen), sep="\t", flush=True)
"""

_TABLE = {
    "the cases": r"""
case_of = lambda text: {"steps": [{"step_id": "S", "expectations": [{"text": text}]}]}
row("escape_human: _BLOCK_START", cp.escape_human, lambda n: "- " * (n // 2) + "x", lambda n: "1. " * (n // 3) + "#", lambda n: "-" + " " * n + "x", lambda n: "-\t" * (n // 2) + "x")
row("escape_human: _CODE_SPAN", cp.escape_human, lambda n: "`" + "a" * n, lambda n: "`a" * (n // 2), lambda n: "``" * (n // 2), lambda n: "`a\n" * (n // 3))
row("escape_human: _LOOSE_UNDERSCORE", cp.escape_human, lambda n: "_" * n, lambda n: "a_" * (n // 2), lambda n: "a_a" * (n // 3), lambda n: "__a" * (n // 3))
row("escape_human: _TAG_START", cp.escape_human, lambda n: "<" * n, lambda n: "< " * (n // 2), lambda n: "<a" * (n // 2))
row("escape_human: _LINK_PARTS", cp.escape_human, lambda n: "]" * n, lambda n: "][" * (n // 2) + "(", lambda n: "]" + "a" * n, lambda n: "[a]:" * (n // 4))
row("_BODY_LABEL", lambda text: (cp._BODY_LABEL.search(text), cp._BODY_LABEL.sub("", text)), lambda n: "\n" * n, lambda n: "\n" + " " * n + "x", lambda n: "Пример тела:" + " " * n + "x", lambda n: ("Пример тела:" + " " * 40 + "x\n") * (n // 54), lambda n: "Ожидаемое тело:\n" * (n // 16))
row("_BODY_LABEL_NOW", lambda text: (cp._BODY_LABEL_NOW.search(text), cp._BODY_LABEL_NOW.sub("", text)), lambda n: "\n" * n, lambda n: "\n" + " " * n + "x", lambda n: "Пример тела:" + " " * n + "x", lambda n: ("Пример тела:" + " " * 40 + "x\n") * (n // 54), lambda n: "Часть ответа:\n" * (n // 14))
row("_MAY_OPEN_JSON _trailing_json", cp._trailing_json, lambda n: "{" + " " * n + "x", lambda n: "{x\n" * (n // 3) + "}", lambda n: ("[ x" + " " * 10 + "\n") * (n // 14) + "]", lambda n: "[\n" * 3_000 + "]", lambda n: '{"a": 1}\n' * (n // 9) + "{}")
row("_PLACEHOLDER", lambda text: cp._PLACEHOLDER.split(text), lambda n: "<" * n, lambda n: "<a" * (n // 2), lambda n: "<" + "a" * n, lambda n: "<a\n" * (n // 3), lambda n: "<>" * (n // 2))
row("_SECRET_HEADER", lambda text: cp._SECRET_HEADER.search(text), lambda n: "a" * n, lambda n: "api-" * (n // 4), lambda n: "token"[:4] * (n // 4), lambda n: "api_" + "-" * n)
row("_HTTP_TOKEN", lambda text: cp._HTTP_TOKEN.fullmatch(text), lambda n: "a" * n + " ", lambda n: "-" * n + "@", lambda n: "a!" * (n // 2) + "=")
row("_TEMPLATE", lambda text: cp._TEMPLATE.search(text), lambda n: "{" * n, lambda n: "{a" * (n // 2), lambda n: "{" + "a" * n, lambda n: "}" * n, lambda n: "{{" * (n // 2) + "a", lambda n: "{a}}" * (n // 3))
row("_TOKEN", lambda text: cp._TOKEN.findall(text), lambda n: "1." * (n // 2), lambda n: "1," * (n // 2), lambda n: "1" * n, lambda n: "a" * n, lambda n: "1.1." * (n // 4) + "x", lambda n: "\n" * n)
row("_human_action", lambda text: cp._human_action({"action": text, "operation": {"kind": "http", "method": "GET", "path": "/a"}, "inputs": [{"display_order": 1, "target": {"location": "query", "name": "q"}, "source": {"kind": "literal", "value": "v"}}]}),
    lambda n: "GET /a?" + "<a" * (n // 2), lambda n: "GET /a?" + "x" * n, lambda n: "GET /a" * (n // 6), lambda n: "GET /a?<" * (n // 8), lambda n: ("GET /a?" + "x" * 5 + " ") * (n // 13))
row("_BRACKETED", lambda text: cp._human_action({"action": "GET /a?" + text, "operation": {"kind": "http", "method": "GET", "path": "/a"}, "inputs": [{"display_order": 1, "target": {"location": "query", "name": "q"}, "source": {"kind": "literal", "value": "v"}}]}, whole=True),
    lambda n: "{" * n, lambda n: "{a" * (n // 2), lambda n: "{{a}" * (n // 4), lambda n: "<a" * (n // 2), lambda n: "«" * n, lambda n: "=(" * (n // 2), lambda n: "=[a" * (n // 3), lambda n: '="a' * (n // 3), lambda n: "='" * (n // 2), lambda n: "{a}" * (n // 3), lambda n: "{" + "a" * n)
row("_BY_NUMBER", lambda text: cp._BY_NUMBER.findall(text), lambda n: "предусловию " * (n // 12), lambda n: "предусловию " + "1" * n, lambda n: "предусловию 1" * (n // 13))
row("_NUMBERED", lambda text: cp._NUMBERED.match(text), lambda n: " " * n + "x", lambda n: "1" * n, lambda n: " " * (n // 2) + "1" * (n // 2))
row("_markdown_human_blocks", cp._markdown_human_blocks, lambda n: "{x\n" * (n // 3), lambda n: "[\n" * 3_000 + "]", lambda n: "`" * n, lambda n: "`" * 40 + "a" + ("\n" + "`" * 40) * (n // 41), lambda n: '{"a": 1}\n' * (n // 9) + "{}")
row("has_comparison: _LEADING_ID _COMPARISON _NUMBER", dh.has_comparison, lambda n: "1." * (n // 2) + "x", lambda n: " " * n + "x", lambda n: "от " + " " * n, lambda n: "от 1" + " " * n + "до", lambda n: "не более " * (n // 9), lambda n: "≤" + " " * n, lambda n: "от " + "1" * n,
    lambda n: "1" + ".1" * (n // 2) + "x", lambda n: "ab-" + "1" * n, lambda n: "до " + "1" * n + " символ")
row("_OUTCOME_FLAG", lambda text: dh._OUTCOME_FLAG.match(text), lambda n: "is_" * (n // 3), lambda n: "a" * n, lambda n: "error" * (n // 5), lambda n: "is_" + "e" * n)
row("_ERROR_NAME _STATE_NAME", lambda text: (dh._ERROR_NAME.search(text), dh._STATE_NAME.search(text)), lambda n: "erro" * (n // 4), lambda n: "afte" * (n // 4), lambda n: "unchange" * (n // 8), lambda n: "a" * n)
row("_writes _WORD", lambda text: dh._writes({"operation": {"kind": "cli", "capability_id": "CAP-A-" + text}}, {}), lambda n: "A" * n + "a", lambda n: "aA" * (n // 2), lambda n: "1a" * (n // 2), lambda n: "AAa" * (n // 3), lambda n: "a" * n)
row("_unseen_state _STATE_CLAIM", lambda text: dh._unseen_state(case_of(text)), lambda n: "остал" * (n // 5), lambda n: "остал" + "ь" * n, lambda n: "не" + " " * n, lambda n: "созданиеа" * (n // 9), lambda n: "не созданo " * (n // 11), lambda n: "остался " * (n // 8))
row("_unseen_state _VISIBLE", lambda text: dh._unseen_state(case_of(text)), lambda n: "не создан форма " + "запис" * (n // 5), lambda n: "не создан форма " + "запис" + "ь" * n, lambda n: "не создан форма " + "записей " * (n // 8), lambda n: "не создан форма " + "в " * (n // 2))
row("_vague_text _VAGUE", lambda text: dh._vague_text(case_of(text)), lambda n: "ошибк" * (n // 5), lambda n: "ошибк" + "а" * n, lambda n: "данные изменен" * (n // 14), lambda n: "данные изменен" + "о" * n, lambda n: "ошибка поля " * (n // 12))
row("_quotes _QUOTE", lambda text: list(dh._quotes(text)), lambda n: "«" * n, lambda n: "“" * n, lambda n: '"' * n, lambda n: "„" * n, lambda n: "«" + "a " * (n // 2), lambda n: '"a b' + " " * n,
    lambda n: '"a b" ' * (n // 6), lambda n: "«метк" * (n // 5))
row("left_behind braces of a path", lambda text: dh._resource({"kind": "http", "method": "GET", "path": text}), lambda n: "{" * n, lambda n: "{a" * (n // 2), lambda n: "}" * n, lambda n: "/{}" * (n // 3), lambda n: "/" * n + "x")
row("quoted_from_code _CODE_WORD", lambda text: list(dh._codes(text)), lambda n: "A" * n, lambda n: "AB-" * (n // 3), lambda n: "AB" + "-A" * (n // 2) + "}",
    lambda n: "AA1" + "A" * n + "}", lambda n: "AB " * (n // 3), lambda n: "UTF-" + "8" * n)
row("quoted_from_code _CODE_TAKEN", lambda text: dh._CODE_TAKEN.search(text), lambda n: "текущ" * (n // 5), lambda n: "текущ" + "ь" * n, lambda n: "текущий " * (n // 8), lambda n: "current" + " a" * (n // 2),
    lambda n: "из" + " " * n, lambda n: "по исходн" + "о" * n, lambda n: "в" + " " * n + "этом")
""",
    "the notes": r"""
ids = {"TC-001": "TC-001", "TC-002": "TC-002"}
note = lambda text: rv.named_cases({"message": text, "evidence": [], "related_ids": []}, ids, rv.FOR_NOTE)
row("_ID_IN_TEXT _RANGE _HEAD _NEXT _ODD named_cases", note, lambda n: "TC-" + "1" * n, lambda n: "TC-1" + ".." * (n // 2) + "1", lambda n: "TC-001" + " " * n + "и", lambda n: "TC-001" + ", 002" * (n // 5), lambda n: "TC-001/" + "-002/" * (n // 5),
    lambda n: "TC-001" + " и 1" * (n // 4), lambda n: "TC-001, 1-" * (n // 10), lambda n: "TC-001, " + "1" * n, lambda n: "TC-" + "9" * 40 + ".." + "9" * 40 + " " * n, lambda n: "TC-001, " + "1" * 3 + "-" * n)
row("_UUID _REF _NUMBER _SPACE group_key", lambda text: rc.group_key({"message": text, "failure_class": "test_code", "failure_type": "X"}), lambda n: "A-" * (n // 2), lambda n: "-A" * (n // 2) + "_", lambda n: "TC-" * (n // 3),
    lambda n: "A1-" * (n // 3), lambda n: "a" * 8 + ("-" + "a" * 4) * (n // 5), lambda n: ("a" * 8 + "-") * (n // 9), lambda n: " " * n + "x", lambda n: "1" * n, lambda n: "1a" * (n // 2), lambda n: "TC-1-" * (n // 5) + "_")
row("_WANTED_BEFORE _WANTED_AFTER _CAME_BEFORE answer_of_stand", lambda text: rc.answer_of_stand("X", text), lambda n: "ожидал" * (n // 6), lambda n: "ожидал" + "о" * n, lambda n: "expected" * (n // 8), lambda n: "201 " * (n // 4), lambda n: "ожидалось " * (n // 10), lambda n: "expected status code " * (n // 21), lambda n: "1" * n)
row("_ADDRESS mask_addresses", rc.mask_addresses, lambda n: "a-" * (n // 2), lambda n: "a." * (n // 2), lambda n: "a+" * (n // 2), lambda n: "a" * n, lambda n: "a-" * (n // 2) + "://", lambda n: "ws://" + "a" * n, lambda n: "a://" * (n // 4), lambda n: "a:/" * (n // 3))
row("_DIGEST", lambda text: rc._DIGEST.fullmatch(text), lambda n: "sha256:" + "a" * n, lambda n: "sha256:" * (n // 7), lambda n: "sha256:" + "0" * 63 + "g" + "0" * n)
row("_MODEL_STAGE_INSTANCE _REVIEW_STAGE", lambda text: (rj._MODEL_STAGE_INSTANCE.fullmatch(text), rj._REVIEW_STAGE.fullmatch(text)), lambda n: "tc-generator:BATCH-" + "a" * n + "!", lambda n: "context-marker:batch-" + "1" * n,
    lambda n: "tc-generator:" + "BATCH-a" * (n // 7), lambda n: "autotest-reviewer:r" + "1" * n, lambda n: "tc-reviewer:" + "canonical" * (n // 9))
row("_CODE_LABEL", lambda text: ns._CODE_LABEL.fullmatch(text), lambda n: "tc-generator-B" + "1" * n, lambda n: "tc-generator-rework-" + "9" * n + "x", lambda n: "openspec-" + "a" * n, lambda n: "autotest-review-self-r" + "1" * n + "x")
row("FOUND_MARKS COMMON_MARKS: _MARK mark_of", sp.mark_of, lambda n: "контракт" * (n // 8), lambda n: "документаци" * (n // 11), lambda n: "руководств" + "о" * n, lambda n: "спецификация " * (n // 13), lambda n: "документация" + " " * n + "x",
    lambda n: "неподтверждённое" + " " * n + "x", lambda n: "TBD" * (n // 3), lambda n: "открыт" * (n // 6), lambda n: "открытый " * (n // 9), lambda n: "под" + " " * n + "x")
row("_CUT _cuts", sp._cuts, lambda n: "открыт" * (n // 6), lambda n: "открыт" + "ы" * n, lambda n: "открытых вопросов нет. " * (n // 23), lambda n: "требует" + " " * n + "x", lambda n: "требует уточнения" + " " * n, lambda n: "нужно" + " " * n + "уточнить",
    lambda n: "TBD " * (n // 4), lambda n: "уточнить" + " " * n + "x")
row("read_decision", lambda text: sp.re.fullmatch(sp._number_pattern(), text), lambda n: "SREQ-" + "a" * n + "!", lambda n: "SREQ-" * (n // 5), lambda n: "SREQ-" + "-" * n + " ")
from tools import quarantine as qn
row("_SAFE failure_note", qn.failure_note, lambda n: "Договор не найден; " * (n // 19), lambda n: "«" * n, lambda n: "а" * n, lambda n: "boom (" * (n // 6))
""",
    "the files": r"""
from tools import build_context as bc
row("_MARKED", bc.marked_labels, lambda n: "|" + " " * n + "x", lambda n: "| " * (n // 2), lambda n: "**FR-1" + "1" * n, lambda n: " " * n + "x", lambda n: "\n" * n, lambda n: "| FR-1 |\n" * (n // 9), lambda n: "> " * (n // 2), lambda n: "1. " * (n // 3), lambda n: "- " + " " * n + "|")
named = lambda pair: at._names_by(*pair)
row("_DEF_NAME", lambda text: at._names({"path": "t.py", "content": text}), lambda n: " " * n + "x", lambda n: "\n" + " " * n, lambda n: "async " * (n // 6), lambda n: "def" + " " * n, lambda n: ("class" + " " * 40 + "\n") * (n // 46),
    lambda n: "class A" + "a" * n, lambda n: "\t" * n + "def")
row("_file_names", lambda files: at._file_names("s", files), lambda n: [{"file_id": "я" * n, "path": "a/b." + "ю" * n}], lambda n: [{"file_id": f"F{i}", "path": "t.py"} for i in range(n // 5)], lambda n: [{"file_id": "-" * n, "path": "a" + ".1" * (n // 2)}])
row("_named_in _IDENTIFIER", named, lambda n: ({"path": "a.py", "content": "".join(f"def f{i}(): pass\n" for i in range(n // 40))}, {"path": "b.py", "content": "x = 1\n" * (n // 6)}),
    lambda n: ({"path": "a.py", "content": "".join(f"def a{'b' * 20}{i}(): pass\n" for i in range(n // 40))}, {"path": "b.py", "content": ("a" + "b" * 20 + " ") * (n // 22)}),
    lambda n: ({"path": "A.java", "content": "".join(f"class C{i} {{}}\n" for i in range(n // 40))}, {"path": "B.java", "content": "$C1 C1$ " * (n // 8)}))
places = carry._lean_places({"source_requirements": [{"source_requirement_id": f"SREQ-{i}", "provenance": [f"a.md:{3 * i + 1}"]} for i in range(50)]})
row("_lean_places", lambda text: places([text]), lambda n: "a.md:" + "1," * (n // 2), lambda n: "a.md:" + " " * n + "x", lambda n: "a.md:1 " * (n // 7), lambda n: "./" * (n // 2) + "a.md:1", lambda n: "A.MD:" + "1-" * (n // 2), lambda n: "a.md" * (n // 4))
row("_WORD _SIGNS", lambda text: carry._says_more(text, text + " 1"), lambda n: "-" * n, lambda n: "<" * n, lambda n: "слово " * (n // 6), lambda n: "а" * n, lambda n: "- " * (n // 2), lambda n: "(-" * (n // 2) + "x")
row("_VALUE", lambda text: carry._VALUE.findall(text), lambda n: "1" * n, lambda n: "1." * (n // 2), lambda n: "1," * (n // 2), lambda n: "a-1" * (n // 3), lambda n: "a" + "1" * n)
row("above next_numbers", lambda cut: carry.next_numbers(cut, "B1"), lambda n: {"test_cases": [{"case_id": "TC-B1-" + "9" * n + "x"}] * 3, "requirements": [{"requirement_id": "CREQ-B1-" + "7" * n}]}, lambda n: {"test_cases": [{"case_id": "TC-B1-" + "9" * 9}] * (n // 12), "requirements": []})
row("_DEFINES", lambda text: ds.left_out_parts("# " + text, []), lambda n: "общие" + " " * n + "x", lambda n: "терм" * (n // 4), lambda n: "general" + " " * n, lambda n: "definition" * (n // 10), lambda n: "термин\n# термин" * (n // 14))
row("_JAVA_CLASS", lambda path: pi.java_classes({"files": [{"language": "java", "kind": "source", "project_path": path}]}), lambda n: "java/" * (n // 5), lambda n: "kotlin/" * (n // 7) + ".jav", lambda n: "java/" + "a/" * (n // 2) + ".java", lambda n: "src/" + "java/" * (n // 5) + "A.java")
row("_SHARED_LIBRARY_VERSIONED", lambda name: pi._SHARED_LIBRARY_VERSIONED.search(name), lambda n: ".so" + ".1" * (n // 2) + "x", lambda n: ".so.1" * (n // 5), lambda n: "x.so" + "." * n, lambda n: ".so" + ".1" * (n // 2))
row("_JDK_AFTER_WORD _JDK_IN_NAME", rd.jdk_major, lambda n: "jdk" * (n // 3), lambda n: "jdk-" + "1" * n, lambda n: "1." * (n // 2), lambda n: "java " * (n // 5) + "1", lambda n: "1" * n, lambda n: "jdk1." * (n // 5), lambda n: "zulu" + "_" * n)
row("_N_OPTION", lambda word: rd._N_OPTION.fullmatch(word), lambda n: "-n" + "x" * n, lambda n: "--numprocesses=" + "1" * n, lambda n: "-n=" * (n // 3), lambda n: "-n" * (n // 2))
def venv_of(text):
    root = Path(tempfile.mkdtemp())
    (root / "venv").mkdir()
    (root / "venv" / "pyvenv.cfg").write_text(text, encoding="utf-8")
    return root
row("_packages_visible", lambda root: rd._packages_visible(root / "venv", root), lambda n: venv_of("include-system-site-packages" + " " * n + "x"), lambda n: venv_of("include-system-site-packages = tru\n" * (n // 36)), lambda n: venv_of("include-system-site-packages\t" * (n // 29)),
    lambda n: venv_of("\n" * n))
row("_ESCAPE", jt.java_obscured, lambda n: "\\" * n, lambda n: "\\" * n + "x", lambda n: "\\" * n + "u" + "x", lambda n: "\\" * (n // 2) + "u" * (n // 2) + "x", lambda n: "\\u" * (n // 2) + "\\" * 3)
row("files_with_tests", lambda pair: ss.files_with_tests(*pair), lambda n: ([{"basis": "код", "path": "x/" + "я" * n}], "sha256:" + "a" * 64, ["я" * n]), lambda n: ([{"basis": "код", "path": f"x/{i}.txt"} for i in range(n // 8)], "sha256:" + "a" * 64, [f"FILE-{i}" for i in range(50)]))
""",
}


@pytest.mark.parametrize("group", sorted(_TABLE))
def test_the_expressions_new_in_v010_run_in_a_pass_on_hostile_strings_of_every_class(group: str) -> None:  # covers: the table above, one row for each of the 62 expressions of v0.10 that had no line here
    program = f"import sys\nsys.path.insert(0, {str(ROOT)!r})\n" + _TABLE_HEAD + _TABLE[group] + _TABLE_TAIL
    try:
        done = subprocess.run([sys.executable, "-c", program], capture_output=True, text=True, timeout=HARD_LIMIT * 4,
                              env={"PYTHONDONTWRITEBYTECODE": "1", "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""), "PATH": os.environ.get("PATH", "")})
    except subprocess.TimeoutExpired as stuck:
        said = stuck.stdout.decode("utf-8", "replace") if isinstance(stuck.stdout, bytes) else str(stuck.stdout or "")
        pytest.fail(f"did not finish in {HARD_LIMIT * 4:.0f} s; the last row it began: {[line for line in said.splitlines() if line.startswith('start')][-1:]}")
    assert done.returncode == 0, done.stderr[-800:]
    slow = []
    for line in done.stdout.splitlines():
        if line.startswith("row\t"):
            _, covers, crashed, *seconds = line.split("\t")
            first, last = float(seconds[0]), float(seconds[-1])
            if crashed != "-" or last >= 1.0 or (len(seconds) == 2 and last > 2.5 * first + 0.1):
                slow.append(f"{covers}: {crashed if crashed != '-' else ' -> '.join(seconds) + ' s'}")
    assert not slow, "a crash or a superlinear time on hostile strings (20 000 -> 40 000 signs): " + "; ".join(slow)


def test_the_text_of_a_pytest_failure_is_read_in_a_pass() -> None:  # covers: run_tests._PY_PATH, _PY_LAST, _PY_FRAME, _PY_CHAIN, _PY_LIBRARY (v0.10.1, I3: a text of 180 000 characters made of lines that look like frames and of chain heads)
    _time(r"""
from tools.run_tests import python_failure_class
line = "a:" * 199 + "1: X"
text = "\n".join([line] * 250 + ["\nDuring handling of the above exception, another exception occurred:\n"] * 100 + ["../" * 30 + "site-packages/" * 20 + "x.py:1: in f"] * 200 + ["tests/test_a.py:1: E"])  # under the limit of the trace: 200 000 characters
def run():
    assert python_failure_class("FAILED", "E", text, frozenset({"tests/test_a.py"}))[0] == "test_code"
""", 2.0)


def test_the_message_of_a_failure_is_read_for_the_network_in_a_pass() -> None:  # covers: quarantine.PYTHON_NETWORK_TYPES, _PYTHON_NETWORK_WORD, _OS_ERROR_NUMBER (v0.10.1, I3: the message of a set-up of 1 000 000 characters)
    _time(r"""
from tools.quarantine import stand_is_silent
message = "SETUP-u1 " + "ConnectionErro " * 30_000 + "[Errno " * 30_000 + "[WinError 1" * 30_000
def run():
    assert not stand_is_silent("tests.test_a.SetupFailed", message)
""", 2.0)


def test_a_line_of_the_selection_and_the_numbers_of_a_phrase() -> None:  # covers: _HEAD, _TAIL, _ITEM, _DROP, WHY
    _time(r"""
from tools.selection_line import SelectionRefused, parse_drop, parse_line
head = "Выбор кейсов be081fec-d2b2: снять "
def run():
    for text in (head + "ТК-1 (" * 3_000, head + "; всего 1; " * 1_500, head + "; всего 0; " * 1_500, head + "x" * 19_000 + "; всего 1; код 0000", "ТК-1:" + " " * 18_000, "1," * 9_000 + "x"):
        for read in (parse_line, parse_drop):
            try:
                read(text)
            except SelectionRefused:
                pass
""", 0.5)


def test_the_java_rules_of_the_submit_are_read_in_a_pass() -> None:  # covers: run_tests._GRADLE_RENAMING, _GRADLE_PARAMETERIZED, gradle_name_rows and the rule of Stream.toList() (v0.11, a file of 200 000 characters)
    _time(r"""
from tools.run_tests import _java_api_level_diagnostics, gradle_name_rows
text = "class T { void t() { " + "a.stream().map(x -> x)" * 8_000 + " x.stream()" + ".map(x -> x) " * 4_000 + "@ a . " * 8_000 + "toList() } }"
def run():
    gradle_name_rows([{"content": text}], {})
    _java_api_level_diagnostics("/f", text, {"level": 8, "evidence": ["pom.xml"]})
""", 2.0)


def test_a_document_of_picture_markup_left_open() -> None:  # covers: doc_pictures: _MARKDOWN, _SHORT, _EMBED, _OPEN_TAG, _whole_tags, _TAG, _ATTRIBUTE, _LINK_BEFORE, _HREF, _PICTURE_FILE, _badge, _DEFINITION, _CODE, _MENTION, _CAPTION, _closed
    _time(r"""
from tools.doc_pictures import look
lines = ["![" * 100_000, "![a](" * 40_000, "![a][" * 40_000, "![a](data:" * 20_000, "<img " * 40_000, "<a " * 40_000 + "<img src=" + chr(34), "![a](data:" * 20_000 + ")", "`" * 190_000, "рис." * 40_000, "[" * 100_000 + "]: ",
         "<img a\n" * 30_000, "<img " + "a\n" * 60_000, "<img a\nb>" * 20_000, "![a]" * 40_000 + "\n[a]: x", "![[a.png" * 20_000, "![[a.png|" * 20_000 + "]]", "![[" + "a" * 200_000 + ".png]]",
         "[![a](x)](" * 20_000, "<a href=" + " " * 100_000 + "><img src=x>", ("<a href=x" + " href=" * 80 + "><img src=y>") * 2_000]
def run():
    for line in lines:
        look("r.md", line)
""", 6.0)


def test_header_rule_is_linear_on_one_long_line() -> None:  # covers: _AUTHORIZATION, _API_KEY_HEADER, _COOKIE, _COOKIE_PAIR, _BEARER_LITERAL, _HEADER_GAP, _HEADER_VALUE, _HEADER_WORD, _QUOTE, _PLAIN_WORD (v0.11, В20-У6: 400 KB with no line break; a search of the quote before each finding was quadratic, 14 s)
    _time(r"""
from tools.secret_rules import _header_in, header_spans
n = 400_000
lines = [b'"' + b"Cookie: theme=dark; " * (n // 20), b'"Authorization:' + b" " * n, b'"Bearer ' * (n // 8), b"'Authorization: Bearer " * (n // 23),
         b'"' + b"Set-Cookie: a=" * (n // 14)]
def run():
    for line in lines:
        _header_in(line, code=True)
        list(header_spans(line.decode("latin-1")))
""", 2.0)


def test_the_new_forms_of_a_password_are_linear_on_one_long_line() -> None:  # covers: _PASSWORD_CALLS, _SET, _PASS_VARIABLE, _TICKS, _TYPED_TICKS, _FORM_WORD, _COMMENT_LINE, _BUILD_PASSWORD, _IMAGE_PASSWORD, _SQL_PASSWORD, _CLIENT_KEY, _PASS_SETTING, _PASS_MEMBER, _NUMBER (v0.11, В20: 200 KB with no line break)
    _time(r"""
from pathlib import Path
from tools.secret_rules import _new_form
n = 200_000
lines = [b"x.setPassword(" * (n // 14), b"setpasswor" * (n // 10), b'x.put("password' * (n // 15), b"getConnection(" * (n // 14), b"dbPass :" + b" " * n,
         b"password=`" * (n // 10), b"password=`" + b"password=" * (n // 9), b"ENV " + b"A" * n, b"password" + b" " * n, b"a_pass" * (n // 6) + b":",
         b'"a' * (n // 2), b"x_pass: " + b"1" * n + b"x", b"password '" * (n // 10), b"client-key-data: " * (n // 17), b"a-" * (n // 2) + b"Pass",
         b"password:=`" * (n // 11), b"password " + b"a" * n, b"password: a" + b" " * n + b"=`", b"password " * (n // 9) + b"`"]
def run():
    for line in lines:
        for name, place in (("a.ts", "shown"), ("a.yml", "settings"), ("a.json", "settings")):
            _new_form(Path(name), line, place)
""", 5.0)


def test_the_loosened_forms_are_linear_on_one_long_line() -> None:  # covers: _FIELD_TYPE, _SEGMENT, _ROUTE, _PHRASE_WORD, _CYRILLIC_WORD, _BRACED_NAME, _VALUE_END (v0.11, В20-У6: 400 KB with no line break)
    _time(r"""
from pathlib import Path
from tools.secret_rules import _has_password, _loosened_at, _loosened_value
n = 400_000
loose = frozenset({"type", "route", "phrase", "braces"})
texts = ["char(" * (n // 5), "VARCHAR(1" * (n // 9), "/a" * (n // 2), "/a-b" * (n // 4) + "?", "/aAa" * (n // 4), "/{a}" * (n // 4) + "(",
         "аб " * (n // 3) + "1234567", "а-" * (n // 2), "((((" * (n // 4) + "аб", "{{ " + "a." * (n // 2), "{{" + " " * n + "}}x"]
lines = [b"password: {{ " * (n // 13), b'password = "/a' * (n // 14), b'token = "' + "пароль вход ".encode() * (n // 23),
         b"secret: varchar(" * (n // 16), b"password='{{a}}" * (n // 14)]
def run():
    for text in texts:
        _loosened_at(text, 0, loose)
        _loosened_value(text.encode("utf-8"), loose)
    for line in lines:
        _has_password(Path("a.yml"), line, loose)
        _has_password(Path("a.java"), line, loose)
""", 1.5)


def test_the_words_that_are_never_a_value_are_linear_on_one_long_line() -> None:  # covers: _WORD, _WORDS, _CLOSED_WORDS, _FIELD_NAMES, _RUSSIAN_WORD, _JAVA_ERROR (400 KB with no line break: many keys on it, or a long tail behind one)
    _time(r"""
from pathlib import Path
from tools.execution_journal import _token_like
from tools.secret_rules import _plain_tail, secret_rule
n = 400_000
lines = [b"password: required " * (n // 19), b"password: required, " + "слово ".encode() * (n // 11), b"password: required" + b")" * n, b"token: access_token | " * (n // 22), b"password: required" + b" " * n]
def run():
    for line in lines:
        secret_rule(Path("docs/a.md"), line, "docs/a.md")
    _plain_tail("а-" * (n // 2), 0)
    for word in ("a." * (n // 2) + "Exception", "a" * n + "Exception", "a.A" + "a" * n + "1Error"):
        _token_like(word)
""", 1.5)


def test_a_name_of_a_file_is_judged_at_once() -> None:  # covers: _SECRET_WORDS_NAME, _COPY_MARK, _secret_word (a name is no longer than 255 signs)
    _time(r"""
from pathlib import Path
from tools.named_docs import _secret_word
from tools.secret_rules import secret_rule
names = ["(1)" * 83 + "x.txt", " (1)" * 60 + ".", " - copy" * 35 + "x", "token" * 50 + ".txt", "(" * 250, ".env" * 60]
def run():
    for name in names:
        secret_rule(Path(name), b"x", name)
        _secret_word(name)
""", 0.5)


def test_the_numbering_of_the_lines_is_linear_on_one_long_line() -> None:  # covers: secret_lines, header_lines (v0.11, В20: the places of every finding, each counted to its line once)
    _time(r"""
from pathlib import Path
from tools.secret_rules import header_lines, secret_lines
n = 400_000
texts = [("a.md", b"password " * (n // 9)), ("a.java", b'String password = "Qw3rtyZx9";\n' * (n // 30)), ("a.md", b"\n" * n + b'password="Qw3rtyZx9"'),
         ("a.yml", b"a: 1\n" * (n // 5) + b"Authorization: Bearer Zk3q9Lm2XvLm2XvLm2XvLm2XvLm2XvLm2Xv\n"), ("a.md", b"Authorization: " * (n // 15))]
def run():
    for name, text in texts:
        secret_lines(Path(name), text, name)
        header_lines(text.decode("latin-1"), text.decode("latin-1"))
""", 5.0)


def test_the_rules_of_a_file_and_the_words_of_a_left_out_document_are_linear_on_one_long_line() -> None:  # covers: _TOKEN_SIGNATURES, _QUOTED_ASSIGNMENT, _HIDDEN_KEY, _signatures, _outside_stop
    _time(r"""
from pathlib import Path
from tools.run_scan import _outside_stop
from tools.secret_rules import secret_rule
n = 400_000
texts = [("a.py", b"password = " * (n // 11)), ("a.yml", b"token: '" * (n // 8)), ("a.yml", b"${a" * (n // 3)), ("a.sh", b"${a:+" * (n // 5)),
         ("a.md", b"**password**: " * (n // 14)), ("a.java", b'"secret": ' * (n // 10))]
note = "правилом " * (n // 9)
def run():
    for name, text in texts:
        secret_rule(Path(name), text, name)
    _outside_stop(None, "docs/a.md", note, "документ")
""", 5.0)


def test_the_calls_of_a_python_test_and_the_annotations_of_a_method_over_long_runs() -> None:  # covers: _PY_HTTP_CALL, _PY_LITERAL, _ANNOTATION
    _time(r"""
from tools.existing_tests import _calls, _without_annotations
texts = ["get(" + " " * 100_000, 'get(f"{' + "a" * 100_000, 'get(f"' + "{" * 100_000, "post(f'{x}/" + "a" * 100_000, "get('/a'" + " + 'b'" * 20_000, "get(" * 25_000]
heads = ["@a(" * 50_000, "@" + " " * 100_000, "@a" + " " * 100_000, "@a " * 50_000]
def run():
    for text in texts:
        _calls(text, python=True)
    for head in heads:
        _without_annotations(head)
""", 1.0)


def test_the_references_to_a_version_catalog_over_long_runs_of_names_and_dots() -> None:  # covers: _CATALOG_REF, _catalog_libraries, accessor
    _time(r"""
import tempfile
from pathlib import Path
from tools.discover_project import _CATALOG_REF, _catalog_libraries
root = Path(tempfile.mkdtemp())
(root / "gradle").mkdir()
aliases = "".join("a" + "-_" * 10_000 + f'{i} = "g:a{i}"\n' for i in range(5))
(root / "gradle" / "libs.versions.toml").write_text("[libraries]\n" + aliases + '[bundles]\nb = ["' + "-_" * 50_000 + '"]\n', encoding="utf-8")
texts = ["libs." * 40_000, "libs.a" + ".a" * 100_000, "libs." + "a" * 200_000, "libs" + "." * 200_000]
def run():
    for text in texts:
        _CATALOG_REF.findall(text)
    assert len(_catalog_libraries(root, root)) == 6
""", 1.0)


def test_the_path_of_a_delta_is_matched_in_one_pass() -> None:  # covers: run_scan._OPENSPEC_DELTA
    _time(r"""
from tools.run_scan import _OPENSPEC_DELTA
n = 100_000
paths = ["openspec/changes/" + "a" * n, "openspec/changes/archive/" + "a/specs/" * (n // 8), "openspec/changes/c/specs/" + "a/" * (n // 2) + "spec.md x",
         "openspec/changes/c/specs/" + "spec.md" * (n // 7) + "x"]
def run():
    for path in paths:
        _OPENSPEC_DELTA.match(path)
""", 0.5)


def test_the_fences_and_the_headings_of_a_document_over_long_runs() -> None:  # covers: doc_sections._FENCE, _CLOSING, _FORMER_FENCE, opens_fence, closes_fence, code_blocks, commented_lines, doubted_blocks, hidden_headings, headings, twins; build_context._FLAGS_BEFORE, compile_id_pattern
    _time(r"""
from tools.build_context import _FLAGS_BEFORE, compile_id_pattern
from tools.doc_sections import headings, hidden_headings, twins
n = 100_000
texts = ["- " * (n // 2) + "```", "1." + " " * n + "```", "```x\n# a\n" * (n // 9) + "```", "```\n" * (n // 4) + "```x\n" * 3, "`" * n, "`" * n + " x `", "```" + " " * n + "x", "```" + " " * n + "`", " " * n + "```", "~" * n + " " * n + "x", "```a```\n" * (n // 8), "```\n" * (n // 4), "```\n```x\n" * (n // 9), "```\n" + ("`" * n + " x\n") * 2]
texts += ["<!--\n" * (n // 5), "<!-- a " * (n // 8) + "-->", "x <!--\n" * (n // 8) + "-->\n", "--> <!--\n" * (n // 10)]
def run():
    for text in texts:
        headings(text), headings(text, True), hidden_headings(text)
    _FLAGS_BEFORE.match("(?" + "i" * n), _FLAGS_BEFORE.match("(?i)" * n), compile_id_pattern("(?ix)" + "a" * 195)
    twins("# a\n" + "## b\n### c\n" * 10_000, "c"), twins("".join(f"## {n}\n### c\n" for n in range(10_000)), "c")
""", 4.0)


def test_the_headings_of_openspec_are_read_in_one_pass() -> None:  # covers: openspec_headings.headings, renames, left_out; _FENCE _CLOSING _SECTION _REQUIREMENT _SCENARIO _OTHER _BODY_END _SCENARIO_WORD _BULLET _PAIR _LEGACY _LEGACY_PAIR, _opens
    # covers: _BLANK _INDENT _ODD_OPERATION _ODD_REQUIREMENT _ODD_SCENARIO _ODD_OTHER _ODD_PAIR _NORM _REASON _WORDS
    _time(r"""
import hashlib
from tools.build_context import _openspec_rows
from tools.openspec_headings import headings, left_out, renames
n = 100_000
texts = ["```x\n" * (n // 5), "".join("`" * k + "x\n" for k in range(440, 2, -1)) + "~~~x\n" * 5_000,  # fences nothing closes: each searched for once
         "```\n" + "### Requirement: x\n" * (n // 20), "``` " + " " * n + "`", "`" * n + " x `", "~~~\n" * (n // 4), "```\n" + "`" * n + " x",
         "## a" + " " * n + "x", "## a " + "#" * n + "x", "###" + " " * n + "x", "#### Scenario:" + " " * n + "x", "#### a" + " #" * (n // 2), "#### Scenario:\n" * (n // 14),
         "## REMOVED Requirements\n- " + " " * n + "x", "## RENAMED Requirements\n- FROM:" + " " * n + "x", "## RENAMED Requirements\nFROM: `### Requirement: a" + " " * n + "x",
         "##REMOVED Requirements" + ": " * (n // 2) + "x", "##\u00a0Requirement" + " " * n, " ###" + "\u00a0" * n + "x", "## Scenario" + " " * n + "x", "<!--\n" * (n // 5), "<!--\n" * (n // 5) + "-->",
         "```\n### Requirement: a\n" * (n // 25) + "```x\n", "## REMOVED Requirements\n" + "_" * n + "a", "## RENAMED Requirements\n" + "*" * n + "x", "## Notes\n" + "дол" * (n // 3)]
def entry(path, text):
    return {"path": path, "sha256": "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest(), "content": text}
entries = [entry("openspec/specs/a/spec.md", "## Requirements\n###" + " " * n + "Requirement: A\nA.\n"),
           entry("openspec/changes/c/specs/a/spec.md", "## RENAMED Requirements\n- FROM: `### Requirement: A`\n- TO: `### Requirement: B`\n")]
def run():
    for text in texts:
        found = headings(text)
        left_out(text, found, True)
        left_out(text, found, False)
        for index, item in enumerate(found):
            if item.kind == "section":
                renames(text, found, index)
    blank = "## RENAMED Requirements" + "\n" * n + "x"  # what 0.10.1 read n squared
    renames(blank, headings(blank, True), 0, True)
    _openspec_rows(entries)
""", 4.0)


def test_the_places_like_a_requirement_are_found_in_one_pass() -> None:  # covers: openspec_headings.headings, renames, left_out on the shapes a rule of a place reads; _CALLS _CALLED_HEADING _CALLED_LINE _A_SCENARIO _ITEM _STRICT _SOUGHT
    _time(r"""
from tools.openspec_headings import headings, left_out, renames
n = 100_000
texts = ["#### Requirement" + " " * n + "x", "#### Requirement " + "1" * n + "x", "**Requirement " + " " * n + "x", "- " + " " * n + "Requirement" + " " * n + "x", "R" + "1" * n + "x", " " * n + "1. SHALL",
          "## Requirements\n" + "### Notes\n" * (n // 11), "## Notes\n" + "### x\n" * (n // 7) + "#### y\n", "## Requirements\n" + "SHALL\n" * (n // 6), "## Requirements\n" + "- SHALL\n\n" * (n // 10),
          "## Purpose\n" + "text\n\n" * (n // 7), "#### Scenario:\n- x\n" * (n // 20),
          "## Requirements\n" + "обязател" * (n // 8), "## Requirements\n" + "обязан" * (n // 6), "## Requirements\n" + "a) " * (n // 3), "## Requirements\n" + "a)\n" * (n // 3), "## Requirements\n" + "#### x\n" * (n // 7)]
def run():
    for text in texts:
        found = headings(text)
        left_out(text, found, True)
        left_out(text, found, False)
        for index, item in enumerate(found):
            if item.kind == "section":
                renames(text, found, index)
""", 4.0)


def test_the_number_of_a_section_is_read_in_one_pass() -> None:  # covers: canonical_document._SECTION_NUMBER
    _time(r"""
from tools.canonical_document import section_number
n = 100_000
texts = [" " * n + "x", "1" + ".1" * n + ".x", "1" * n + "x", "1." * n]
def run():
    for text in texts:
        section_number(text)
""", 0.5)


def test_the_label_of_a_failure_is_read_in_one_pass() -> None:  # covers: quarantine.masked_failure_text; a label that never ends, brackets nobody closes
    _time(r"""
from tools.quarantine import masked_failure_text
texts = ["[ASSERT-" + "1" * 100_000, "ASSERT-" + "-" * 100_000, "[" * 100_000, "[SETUP-1] " + "x" * 100_000]
def run():
    for text in texts:
        masked_failure_text(text)
""", 2.0)


def test_a_word_of_three_numbers_is_read_in_one_pass() -> None:  # covers: execution_journal._THREE_NUMBERS
    _time(r"""
from tools.execution_journal import _THREE_NUMBERS
texts = ["1" * 200_000, "1." * 100_000, "." * 200_000, "1.2." + "3" * 200_000]
def run():
    for text in texts:
        _THREE_NUMBERS.fullmatch(text)
""", 0.5)


def test_the_header_of_a_secret_and_an_opaque_value_over_long_texts() -> None:  # covers: SECRET_HEADER_LINE, _SECRET_HEADER_NAME, _HEADER_ALONE, _OPAQUE, _BASE64
    _time(r"""
from tools.secret_rules import SECRET_HEADER_LINE, header_alone, secret_header_name
from tools.failure_triage import _BASE64, _OPAQUE, _mixed, _opaque
texts = ["x-" * 150_000, "x-a-b-c-" * 40_000, "cookie " * 40_000, "authorization" + " " * 200_000, "a1_-" * 70_000, "auth" * 60_000, "-author" * 40_000]
def run():
    for text in texts:
        SECRET_HEADER_LINE.search(text), secret_header_name(text), header_alone(text), _OPAQUE.sub(_opaque, text), _BASE64.sub(_mixed, text)
""", 2.0)


def test_a_private_key_mark_and_the_lines_of_one_word() -> None:  # covers: _KEY_BLOCK, _KEY_SPAN, _KEY_CUT, _ONE_TOKEN; blank lines and blanks after a BEGIN mark, a long run of a key and no end, thousands of marks
    _time(r"""
from tools.cases_import import _KEY_BLOCK, _KEY_CUT, _KEY_SPAN, _ONE_TOKEN
mark = "-----BEGIN PRIVATE KEY-----"
texts = [mark + "\n" + "    \n" * 50_000 + "x", mark + "\n" + " \t" * 100_000 + "x", mark + "\n" + "A" * 200_000 + " x", (mark + "\n\n") * 5_000, mark * 7_000, mark + "\n" + "AAAA\n" * 40_000,
         "\n" * 100_000 + " " * 100_000 + "a b", ("a " * 100 + "\n") * 1_000, "x" * 200_000 + " y"]
def run():
    for text in texts:
        list(_KEY_BLOCK.finditer(text)), list(_KEY_SPAN.finditer(text)), list(_KEY_CUT.finditer(text))
        list(_ONE_TOKEN.finditer(text))
""", 1.0)


def test_the_places_of_the_code_in_the_words_of_an_action() -> None:  # covers: _CODE_FILE, _CODE_FILES, _REF_ASIDE, _REF_AHEAD, _REF_BEHIND, _NAMES_ONLY, _SAYS_REQUEST, _QUOTED_SPAN; words of a capability of 100 KB and more
    _time(r"""
from tools.case_projections import _SAYS_REQUEST, _cut, _without_code_refs
texts = ["a." * 100_000, "a/" * 100_000, "x.py:" + "1," * 100_000, "x.py, " * 30_000, "x.py и " * 30_000, "a, " * 60_000, "— " * 100_000,
         "( " * 100_000, "a.py — " * 30_000, "GET " * 60_000, " 'a" * 100_000, "\"" + "a" * 200_000, "'" * 200_000]
def run():
    for text in texts:
        _without_code_refs(text), _SAYS_REQUEST.search(text), _cut(text)
""", 2.5)


def test_a_word_of_letters_and_digits_beside_a_hidden_one() -> None:  # covers: case_projections._CODED; a word with no digit, one of digits alone, one that a sign after it refuses
    _time(r"""
from tools.case_projections import _CODED
texts = ["a" * 200_000, "1" * 200_000, "a" * 200_000 + "1/", "a1" * 100_000 + "(", "a1b2c3/" * 30_000, "a1b2c3-" * 30_000, "a1 " * 70_000, "é1" * 100_000 + ".x"]
def run():
    for text in texts:
        list(_CODED.finditer(text))
""", 1.0)


def test_the_page_of_a_check_is_sorted_in_one_pass() -> None:  # covers: case_audit.sort_out; _HEADING, _BULLET, _NOTHING, _QUOTE, _PLAIN, _GAP, _DIGITS; long runs of each mark of a remark and of a Key
    _time(r"""
from tools.case_audit import sort_out
n = 100_000
cases = [{"key": "KEY-T1", "title": "Склейка двух значений", "objective": "", "preconditions": "", "steps": []}, {"key": "1" * n + "x", "title": "Без цифр в конце", "objective": "",
         "preconditions": "", "steps": []}, *({"key": "", "title": f"Кейс номер {at}", "objective": "", "preconditions": "", "steps": []} for at in range(200))]
item = "## 3. Повторы\n- "
pages = ["## 1." + " " * n + "x", "#" * n, item + " " * n + "x", item + "«" * n, item + '"' * n + "x", item + "«" + "." * n + "»", item + "A" * n, item + "1" * n + "x",
         item + "KEY-T" + "1" * n + "x", "## 3. Повторы\n" + "- нет\n" * (n // 6), item + "AB_" * (n // 3) + "-T"]
def run():
    for page in pages:
        sort_out(page, cases, ["Требование."])
""", 2.0)


def test_the_numbers_of_a_complement_are_read_in_one_pass() -> None:  # covers: complement.beyond_base_rows (the case number), read_source (the run id)
    _time(r"""
from pathlib import Path
from tools.complement import ComplementRefused, beyond_base_rows, read_source
n = 100_000
entry = {"namespace": "B1", "next_numbers": {"case": 2}}
answer = {"status": "COMPLETE", "requirements": [], "test_cases": [{"case_id": "TC-B1-" + "1" * n}, {"case_id": "TC-B1-1" + "x" * n}, {"case_id": "TC-B1-" + "-1" * n}]}
def run():
    beyond_base_rows(entry, {}, answer)
    try:
        read_source(Path("."), "0" * n)
    except ComplementRefused:
        pass
""", 0.5)


def test_a_word_of_the_marking_of_a_check_is_numbered_in_one_pass() -> None:  # covers: doc_check: _IDS; long runs of the mark of a number of ours
    _time(r"""
from tools.doc_check import _IDS
n = 100_000
texts = ["SREQ-" * (n // 5), "SREQ-" + "a" * n, "SREQ-" + "-" * n + " x", "SREQ" * (n // 4)]
def run():
    for text in texts:
        _IDS.sub("x", text)
""", 1.0)


def test_the_host_of_a_triage_word_over_long_runs_of_labels_digits_and_hyphens() -> None:  # covers: _HOST
    _time(r"""
from tools.failure_triage import _HOST
lines = ["a." * 50_000 + ":1", "1." * 50_000, "a-" * 50_000 + ".b:12", "localhost:" * 10_000, "a" * 100_000 + ".zz"]
def run():
    for line in lines:
        _HOST.sub("x", line)
""", 0.5)


def test_the_name_of_a_log_over_long_runs_of_its_own_ending() -> None:  # covers: _LOG_NAME
    _time(r"""
from tools.scan_rules import is_log
names = [".log" * 50_000 + "!", ".log.1" * 30_000 + "!", "a.log." + "1" * 200_000 + "!"]
def run():
    for name in names:
        is_log(name)
""", 0.5)


def test_the_lines_of_a_defect_run_over_long_runs_of_blanks_and_brackets() -> None:  # covers: _NOW, _PLACE
    _time(r"""
from tools.defect_source import _now_of
lines = ["сейчас — x" + " " * 100_000 + "y", "сейчас — " + "(" * 100_000, "сейчас — " + "(a.md" * 20_000, "сейчас — " + "( " * 50_000 + ".md", "сейчас — " + "a " * 50_000]
def run():
    for line in lines:
        _now_of({"warnings": [line]})
""", 0.5)


def test_a_value_of_an_address_full_of_brackets_and_marks_is_read_in_a_pass() -> None:  # covers: case_projections._PLACEHOLDER_OR_MARK
    _time(r"""
from tools.case_projections import _readable_quote
texts = ["<" * 200_000, "<a" * 100_000, "\ue002" * 100_000, "u" * 100_000 + "<" + "u" * 100_000]
def run():
    for text in texts:
        _readable_quote(text, marked=True)
""", 1.0)


def test_the_own_number_of_a_case_in_a_long_text() -> None:  # covers: canonical_document.own_marked, _WORD_BEFORE (read over the 40 signs before a number)
    _time(r"""
from tools.canonical_document import own_marked
text = ("a" * 60 + " 021 ") * 3_000 + "u" * 200_000 + "021"
def run():
    assert own_marked(text, "021").endswith("u" * 200_000 + "\ue002")
""", 1.0)


def test_the_small_expressions_of_the_plan_the_openspec_and_the_marks_over_long_runs() -> None:  # covers: _MISSED, _HEADED, _NOTE_CODE, _archived, _uncovered, doc_lines, _document_place
    _time(r"""
import re
from pathlib import Path
from tools.carry_records import _MISSED
from tools.requirement_lines import _HEADED
from tools.run_scan import _archived
from tools.scan_plan import _NOTE_CODE
from tools.scope_pause import doc_lines
long = 100_000
lines = ["контекст: генератору не хватило места для " + "1" * long, "### Requirement: " + "a" * long, "A" * long, "A_" * long + ":", "a:" * long, ":1" * long]
def run():
    for line in lines:
        _MISSED.match(line), _HEADED.match(line), _NOTE_CODE.sub("", line)
        re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}", line)
        doc_lines([{"source_requirement_id": "S", "provenance": [line]}], {})
    root = Path(".").resolve()
    _archived(root, root / "openspec" / "changes" / ("a" * 200))
""", 1.0)


def test_many_columns_with_no_name_over_many_rows() -> None:  # a CSV of 80 KB took 8.5 s
    _time(r"""
from tools.cases_import import parse_zephyr_csv
from tools.zephyr_csv import ZephyrCsvError
data = ("Name" + "," * 2_000 + "\n" + ("a" + "\n") * 40_000).encode()
def run():
    try:
        parse_zephyr_csv(data)
    except ZephyrCsvError:
        pass
""", 1.0)


def test_the_head_of_an_answer_over_long_runs_of_brackets() -> None:  # covers: _ANSWER, _BEFORE_HEAD, _head, _JUST_UNKNOWN, _YET, _UNKNOWN_ALONE, _WHERE_UNKNOWN, _IN_A_CONDITION, _WHAT_THEN, _rule_for_unknown, _OTHER_NUMBER, _QUOTED, _NO_ANSWER, _IN_DOUBT, _NOT_KNOWN, _ASKED, _spoken, _PART_ENDS, _parts, _again, _reading, _answers_read, _own_text, pause_text.EMPHASIS
    _time(r"""
from tools.pause_text import EMPHASIS
from tools.scope_pause import _ANSWER, _ASKED, _head, _IN_DOUBT, _NO_ANSWER, doc_lines
runs = ["_" * 100_000, "x" + "_" * 100_000 + "a", "a_" * 50_000]
lines = ["Ответ к " + "a" * 100_000, "Ответ к " + "(" * 100_000, "Ответ (" + ", строка " * 20_000, "Ответ (a, строка 1):" + " " * 100_000, "пока " + "не " * 50_000, "FR-1: " + "а? " * 50_000, "FR-1: " + "а. " * 50_000 + "?", "FR-1: " + "а" + " " * 99_000 + "- б",
         "*" * 100_000, " - " * 30_000, "Ответ к а" + " - " * 30_000, "Ответ (" + "а, строка 1" * 9_000 + ")", "1. " * 30_000]
def run():
    for line in runs:
        EMPHASIS.sub("", line)
    for line in lines:
        _ANSWER.match(line), _head(line), _NO_ANSWER.match(line), _IN_DOUBT.search(line[:200]), _ASKED.match(line)
        doc_lines([{"source_requirement_id": "S", "provenance": ["docs/a.md:1", "docs/otvety.md:1"]}], {"docs/a.md": "FR-1. TBD", "docs/otvety.md": line})
""", 2.0)


def test_the_outcome_of_a_line_of_answers_over_long_runs() -> None:  # covers: _AS_IN_CODE, _VALUE_IN_QUOTES, _ENDS_IN_A_CONDITION, _LETTERS, _another_number, _shapes_of, _JUST_UNKNOWN, _YET, _UNKNOWN_ALONE, _WHERE_UNKNOWN, _IN_A_CONDITION, _WHAT_THEN, _rule_for_unknown, _OTHER_NUMBER, _QUOTED, _how, _apart, _answer_lines, _marks_of, _answer_alone, answers_text, _answers_read, _reading
    _time(r"""
from tools.scope_pause import _AS_IN_CODE, _ENDS_IN_A_CONDITION, _VALUE_IN_QUOTES, answers_text
lines = ["FR-1: " + "а, если " * 8_000 + "неизвестно", "FR-1: а" + " " * 50_000 + ", если " + "б " * 20_000, "FR-1: " + "FR-2: " * 10_000, "FR-1: неизвестно" + " — " * 20_000, "FR-1: " + "\"" * 50_001, "FR-1:\n" + "a1" * 50_000, "FR-1: " + "FR-2 — " * 10_000, "FR-1: " + "«" * 50_000, "FR-1: " + "« " * 25_000 + "неизвестно", "FR-1: " + "а? " * 25_000 + "30", "_" * 50_000 + "а", "FR-1: 30\n" + "и ещё\n" * 4_000]
rows = [{"source_requirement_id": f"S{n}", "provenance": [f"docs/a.md:{n}", "docs/otvety.md:1"]} for n in (1, 2)]
def run():
    for line in lines:
        _AS_IN_CODE.match(line), _VALUE_IN_QUOTES.sub("", line), _ENDS_IN_A_CONDITION.search(line[:200])
        answers_text(rows, {"docs/a.md": "FR-1. TBD\nFR-2. TBD\n", "docs/otvety.md": line})
""", 4.0)


def test_the_number_of_a_list_is_seen_in_a_pass() -> None:  # covers: _LISTED, _unlisted
    _time(r"""
from tools.scope_pause import _unlisted
long = [">" * 200_000 + "1. R01: 30", "1. " + " " * 200_000 + "R01: 30", "1" * 200_000 + ". R01", "1. " + "R" * 200_000]
def run():
    for line in long:
        _unlisted(line, {"R01"}, {"r"})
""", 4.0)


def test_the_lines_that_are_no_rules_of_a_document_are_found_in_a_pass() -> None:  # covers: _OF_VERSION, _OF_WRITER, _UNIT, _ENTRY, _property, _versions_head, _label, _card_line, _of_front_matter, _of_card, _log, _own_lines
    _time(r"""
from tools.carry import _ENTRY, _OF_VERSION, _OF_WRITER, _UNIT, _card_line, _own_lines, _property
long = ["Версия: " + "1." * 50_000, "Версия " + " " * 100_000 + "1", "Дата: " + "1 " * 50_000, "Автор: " + "А" * 100_000, "Автор: " + "А. " * 30_000, "| " * 30_000 + "|", "## 1." + "1." * 50_000 + " История",
        "- 1" + ".1" * 50_000, "- " + " " * 100_000 + "1", "а" * 100_000 + ":", "служб " * 30_000]
def run():
    for line in long:
        _property(line)
        _UNIT.search(line)
        _ENTRY.match(line)
        _card_line(line)
        _OF_VERSION.fullmatch(line[:200])
        _OF_WRITER.fullmatch(line[:200])
        _own_lines(["# T", line, "|---|", "REQ-1"], {4})
        _own_lines(["# T", "## История изменений", line, "## О документе", line], set())
        _own_lines(["---", line, "---", "# T"], set())
""", 4.0)


def test_the_number_of_a_heading_is_seen_in_a_pass() -> None:  # covers: _NUMBERING, _heading
    _time(r"""
from tools.scope_pause import _heading
long = ["# " + "1." * 100_000, "# " + "круг " * 40_000, "# этап " + "a" * 200_000, "# раздел" + " " * 200_000 + "4", "# часть " + "1" * 200_000]
def run():
    for line in long:
        _heading([line], 1)
""", 4.0)


def test_the_lines_that_answer_nothing_are_found_in_a_pass() -> None:  # covers: _SIGNED, _REGARDS, _NAMED, _DATED, _INITIAL, _STATED, _BLANK, _hailed, _posted, _titled, _wordless, no_answers
    _time(r"""
from tools.scope_pause import no_answers
long = ["А" * 50_000, "Аб " * 20_000, "С уважением, " + "Аб " * 20_000, "Аб, " + "а " * 30_000, "1." * 30_000, "ааа." + " " * 50_000, "# " + "ответы " * 8_000, "- " * 30_000, "спасибо " * 8_000]
many = ["А1: 30", "С уважением", "Анна Смирнова", "ведущий аналитик", "Кто?", ""] * 2_000
def run():
    for line in long:
        no_answers(["С уважением", line, "А1: 30", line])
    assert no_answers(many)
""", 4.0)


def test_the_shown_change_of_a_method_on_one_long_line_is_found_in_a_pass() -> None:  # the line was built anew for each of its tokens: 12 s
    _time(r"""
from tools.autotest_guard import new_surface
body = " ".join(f"f({i});" for i in range(10_000))
before, after = (f"class T {{ @Test void a() {{ {body}{more} }} }}".encode() for more in ("", " f(7);"))
def run():
    assert [row.kind for row in new_surface("java", before, after)] == ["call", "literal"]
""", 2.0)


def test_a_build_file_of_a_first_run_is_read_in_a_pass() -> None:  # covers: discover_project._CONFIG_NAME, _CONFLICT, _GRADLE_WORD, _TESTNG_MARKERS, _JUNIT5_SIGNS, _TEST_IMPORT, _why_unread; init_skillsrc._ensure_skillsrc (the key of an answer)
    _time(r"""
import re, tempfile
from pathlib import Path
from tools.discover_project import _CONFIG_NAME, _CONFLICT, _JUNIT5_SIGNS, _TESTNG_MARKERS, _TEST_IMPORT, _gradle_projects, _why_unread, _without_exclusions
n = 100_000
path = Path(tempfile.mkdtemp()) / "package.json"
path.write_text("<" * n + "\n" + "<<<<<<<\n" * (n // 8), encoding="utf-8")
def run():
    for text in ("a" * n, "." * n, "a.config" * (n // 8), "a.config." + "a" * n + "1"):
        _CONFIG_NAME.fullmatch(text)
    for text in ("<" * n, "\n" * n, "<<<<<<<\n" * (n // 8)):
        _CONFLICT.search(text)
    for text in ("include " * (n // 8), "include '" + "a" * n, "include " + "'" * n, "/" * n, "/*" * (n // 2), "include 'a'" + ", 'a:b'" * (n // 7), "include" + " " * n + "'a'"):
        _gradle_projects(text)
    for text in ("<artifactid>" * (n // 12), "<artifactid>" + " " * n, ("<artifactid>" + " " * 50) * (n // 62)):
        _TESTNG_MARKERS.search(text)
    for text in ("import " * (n // 7), "import" + " " * n, (" " * 50 + "import" + " " * 50 + "\n") * (n // 107), "import static" + "\t" * n, "import org.junit.\n" * (n // 18)):
        _TEST_IMPORT.search(text)
    for text in ("junit" * (n // 5), "spring-boot-starter-" * (n // 20)):
        _JUNIT5_SIGNS.search(text)
    for text in ("<exclusions>" * (n // 12), "<exclusions></exclusions>" * (n // 25)):
        _without_exclusions(text)
    _why_unread(path, ValueError("at line " * (n // 8)))
    for key in ("module:" * (n // 7), "module:" + "a" * n + ":stack.languag"):
        re.fullmatch(r"module:[^:]+:stack\.language", key)
""", 2.0)


def test_the_name_of_a_receipt_over_long_tails_of_its_kind() -> None:  # covers: run_receipts._receipt_target, _FAMILY_TAILS
    _time(r"""
from pathlib import Path
from tools.run_receipts import _FAMILY_TAILS, _receipt_target
n = 100_000
def run():
    for kind in [family + tail for family in _FAMILY_TAILS for tail in ("9" * n + "x", "BATCH-" + "a-" * n + "/", "-" * n)]:
        for attempt in ("a" * 32, "a" * n):
            try:
                _receipt_target(Path("run"), attempt, kind)
            except ValueError:
                pass
""", 2.0)


def test_the_code_of_an_answer_among_many_ports() -> None:  # covers: quarantine.answer_codes, _PORT_BEFORE, _CODE
    _time(r"""
from tools.quarantine import answer_codes
def run():
    for piece in ("https://stand:443 ", "a.a.a:443 ", "('" + "a" * 90 + "', 443", "a-" * 50 + ":443 to "):
        answer_codes(piece * 20_000)
""", 4.0)


def test_the_code_of_an_answer_among_many_times_and_in_long_words() -> None:  # covers: quarantine.answer_codes, _TIME_BEFORE, _TIME_UNIT, _PORT_BEFORE
    _time(r"""
from tools.quarantine import answer_codes
def run():
    for piece in ("timeout=300 ", "300" + " " * 50):
        answer_codes(piece * 20_000)
    for text in ("a." * 200_000 + ":443", "to " * 100_000 + ":443", "timeout" * 50_000 + " 300", "(" * 200_000 + "', 443"):
        answer_codes(text)
""", 4.0)


def test_the_words_beside_the_code_of_an_answer_and_its_body_over_long_texts() -> None:  # covers: _STATUS, _STATUS_BOUND, _ALONE, _FAILED_BEFORE, _FEIGN_AFTER, _CAME_AFTER, _CLASS_WANTED, _ONE_NUMBER, _HOST, _PYTEST_STATUS, _PYTEST_WHERE, _WANTED_BEFORE, _CLAUSE, _SHOULD_BEFORE, _SAID_BEFORE, _BODY, _BRACE, _PAGE, _IN_NAME
    _time(r"""
from tools.quarantine import answer_codes
def run():
    for text in ("expected 201" + " " * 200_000 + "but was", "expected: 201 " + "A_" * 100_000, "assert 201 == " * 20_000, "where 201 " * 30_000, "should " * 50_000 + "201",
                 "код ответа " * 20_000, "status" * 50_000 + " 500", "{    " * 50_000, "403 " + "{ " * 100_000, "TC-" * 60_000 + " 403", "?" + "a" * 200_000 + "= 403", "}{" * 100_000,
                 "403 {}" * 50_000, "<html" * 50_000, "<html></html>" * 20_000 + " 403", "expecting actual:" * 20_000, "expecting actual:" + " " * 200_000 + "404", "0x500 " * 50_000,
                 "GET " * 50_000 + "403", "GET /" + "a/" * 100_000 + " 403", ("ответ, " * 20 + "403 ") * 2_000, "expecting actual: 200 " * 20_000, "expecting actual: 200" + " " * 200_000 + "to", "failed: " * 50_000 + "503", "(503)" * 40_000 + "x", "failed: 503" + " " * 200_000 + "x", "server returned " * 20_000 + "500", "got " * 60_000 + "404", "://" + "a" * 200_000, "[500] during [" * 20_000, "expected " * 30_000 + "2xx", "500 received " * 20_000):
        answer_codes(text)
""", 4.0)


def test_the_words_of_the_name_of_a_file() -> None:  # covers: project_inventory._NAME_WORD, _of_the_tests
    _time(r"""
from tools.project_inventory import file_kind
def run():
    for name in ("A" * 100_000, "Aa" * 100_000, "a_" * 100_000, "A" * 100_000 + "a", "src/main/" * 20_000 + "A"):
        file_kind(name + ".java")
""", 2.0)


def test_the_name_of_a_setting_of_the_tests() -> None:  # covers: exec_commands._SETTINGS
    _time(r"""
from tools.exec_commands import _SETTINGS
def run():
    for name in ("application" + "." * 100_000, "application" + ".ym" * 60_000, "application-" * 20_000 + ".yml"):
        _SETTINGS.fullmatch(name)
""", 2.0)


def test_the_numbers_of_a_report_are_held_against_its_rows_in_a_pass() -> None:  # covers: exec_runner._denies_itself; suites side by side and one inside another
    _time(r"""
from tools.exec_runner import _denies_itself
flat = b"<testsuites>" + b'<testsuite tests="1"><testcase/></testsuite>' * 60_000 + b"</testsuites>"
deep = b'<testsuite tests="1">' * 900 + b"<testcase/>" * 100_000 + b"</testsuite>" * 900
named = b'<testsuite tests="60000">' * 900 + b"".join(b'<testcase name="%d"/>' % i for i in range(60_000)) + b"</testsuite>" * 900
def run():
    assert _denies_itself(flat) is None and _denies_itself(deep) is None and _denies_itself(named) is None
""", 4.0)


def test_a_wrong_number_of_a_line_is_put_right_over_long_documents() -> None:  # covers: requirement_lines._CITED, cited_right
    _time(r"""
from tools.requirement_lines import cited_right
lines = {"docs/a.md": [f"FR-{n}. Требование номер {n} о сроке хранения" for n in range(5_000)] + ["а " * 50_000]}
rows = [{"text": f"Требование номер {n} о сроке хранения", "provenance": [f"docs/a.md:{5_000 - n}"]} for n in range(300)] + [{"text": "а " * 50_000, "provenance": ["a:" * 50_000, "docs/a.md:1" + " " * 50_000]}]
def run():
    cited_right(rows, lines)
""", 2.0)


def test_the_block_of_curl_and_the_name_of_a_set_over_long_texts() -> None:  # covers: _REQUEST_BLOCK, _REVISION, _for_javascript
    _time(r"""
from tools.cases_import import _REQUEST_BLOCK
from tools.load_advice import _REVISION
from tools.collection_postman import _for_javascript
from tools.zephyr_csv import REQUEST_HEAD
def run():
    for text in ("\n\n" * 100_000, ("\n\n" + REQUEST_HEAD + "\ncurl ") * 3_000 + "x" * 100_000, "\r\n" * 100_000):
        _REQUEST_BLOCK.sub("", text)
    _REVISION.search(".r" + "1" * 200_000 + ".json"); _REVISION.search(".r1" * 60_000)
    _for_javascript("\\w" * 50_000); _for_javascript("\\" * 100_001)
""", 1.0)


def test_a_long_row_of_names_is_read_in_a_pass() -> None:  # covers: _FIELD_LIST
    _time(r"""
from tools.cases_import import _FIELD_LIST, _as_names
def run():
    for text in ("a_token, " * 5_000 + "x", "a_" * 100_000 + "b", "a_b " * 30_000, "a_b, " * 3_000 + "a_b-", "a_b" + " " * 100_000 + ", c_d"):
        _FIELD_LIST.sub(_as_names, text)
""", 1.0)


def test_a_name_of_a_module_full_of_unclosed_properties() -> None:  # covers: discover_project._PROPERTY
    _time(r"""
from tools.discover_project import _PROPERTY
names = ["${" * 100_000, "${a}" * 50_000, "$" * 200_000]
def run():
    for name in names:
        _PROPERTY.sub("x", name)
""", 2.0)


def test_a_warning_full_of_marks_before_what_happens_now() -> None:  # covers: defect_source._NOW
    _time(r"""
from tools.defect_source import _NOW
lines = ["*_ " * 100_000, "сейчас" + " *_" * 100_000, "сейчас " + "—:-" * 100_000, "SREQ-" + "1" * 200_000, "*" * 200_000 + "сейчас"]
def run():
    for line in lines:
        _NOW.match(line)
""", 1.0)


def test_a_test_file_full_of_near_signs_of_http() -> None:  # covers: existing_tests._HTTP_SIGN, existing_tests._PY_HTTP_SIGN
    _time(r"""
from tools.existing_tests import _HTTP_SIGN, _PY_HTTP_SIGN
texts = [".exchange" + " " * 200_000, "import" + " " * 200_000, "requests" + " " * 200_000 + "." + " " * 200_000, "client" + " " * 100_000 + ". " * 100_000, "from " * 50_000]
def run():
    for text in texts:
        _HTTP_SIGN.search(text)
        _PY_HTTP_SIGN.search(text)
""", 1.0)


def test_a_test_file_full_of_near_requests() -> None:  # covers: existing_tests._SENDS, existing_tests._PY_SENDS
    _time(r"""
from tools.existing_tests import _PY_SENDS, _SENDS
texts = ["given()" * 20_000, "given() " + "a" * 200_000, ".send(" * 20_000, ".exchange" + " " * 200_000, "client" * 20_000, "session" + " " * 200_000 + "(" + " " * 200_000, "new" + " " * 200_000, "RestAssured" + " " * 200_000]
def run():
    for text in texts:
        _SENDS.search(text)
        _PY_SENDS.search(text)
""", 1.0)


def test_a_copied_file_of_questions_is_read_in_a_pass() -> None:  # covers: _COPIED, _OUR_HEADING, _LOOKED_AT, _LABELLED, _LISTS, _PLACE_OF_BLOCK, _OWN_ANSWER, _copied, _by_look, _block_head, _names, _addressed, _alike, _NUMBERED_BLOCK, _LEADS, _BRACKETED, _AFTER_LEAD, _DIGITS_NAMED, _BY_PACKAGE, _BY_LINE, _OUR_SENTENCE, _ITEM_OF_GENERATOR, _HEADING_LINE, _DASH, _MARK_OF_LIST, _dashed, _PLACED, _SENTENCE_END, _as_copy
    _time(r"""
from tools.scope_pause import _Mark, _copied, _names
marks = [_Mark("docs/x.md", "2", "A01", "слово", "|слово|"), _Mark("docs/x.md", "3", "3", "слово", "|слово|")]
named = ["по " * 100_000, "Ответ: " * 40_000, "([«" * 100_000, "A01" + " " * 200_000 + ":", "1" * 200_000 + ":", "3" + " " * 200_000 + ":", "№ " + "1" * 200_000, "№ 1" + " " * 200_000, "строка " + " " * 200_000 + "2", "- " + "а " * 100_000 + "— в CSV нет", "- " + "а, " * 70_000, "- а: " + "а?" * 100_000, "- " + " " * 200_000, "#" * 200_000, "Замечания " * 20_000, "— " + " " * 200_000, "- № 1 (строка " * 10_000, "- " + "а, " * 3 + "№ " * 60_000, "- " + "a (строка 1), " * 20_000, " " * 200_000 + "*", "*" + " " * 200_000, "\t " * 100_000 + "* а"]
long = ["### " + "а — " * 50_000 + ", строка ", "### A01 — " + ", строка 1" * 20_000 + " ", "- Требование и источник: " + "(" * 100_000, "- Требование и источник: " + "(a:1" * 50_000,
        "- Требование и источник: " + " " * 200_000 + "x", "  - Вопрос: " + "?" * 200_000, " " * 200_000 + "Ответ", "> " * 100_000 + "Ответ :" + " " * 100_000, "Расхождений " + "1" * 200_000]
def run():
    for line in long:
        _copied(["# Вопросы аналитику", "### A01 — docs/x.md, строка 2", line, "## №" + line], marks, {"a"})
    for line in named:
        _names(line, marks, {"a"})
        _copied(["# Вопросы аналитику", "### № 1 — docs/x.md, строка 2", line, "## Замечания ревью", line, "## Вопросы генератора", line, "## Прочее", "- " + line, "- a." * 50_000, "  - Вопрос: " + line], marks, {"a"})
""", 4.0)


@pytest.mark.parametrize("lines", ["first + tail", 'first + [""] + tail', "first + second + tail", "first + tail + second"],
                         ids=["under a question", "set apart by a blank line", "under the last block", "between blocks"])
def test_a_long_tail_of_a_copy_is_read_in_a_pass(lines: str) -> None:  # covers: scope_pause.answers_text, _copied, _answer_lines, no_answers
    _time(r"""
from tools.scope_pause import answers_text
doc = "\n".join(["# t"] + [f"A{n:02d}. Требование {n}." for n in range(1, 4)])
rows = [{"source_requirement_id": f"SREQ-{n:04d}", "text": "x", "provenance": [f"docs/x.md:{n + 1}"]} for n in range(1, 4)]
first = ["# Вопросы аналитику", "", "## Главные вопросы — по требованиям A01, A02", "", "### A01 — docs/x.md, строка 2", "- Что неясно: что-то.", "  - Вопрос: кто?"]
second = ["### A02 — docs/x.md, строка 3", "- Что неясно: даёт 500.", "  - Вопрос: какой ответ?"]
def run():
    for count in (2_000, 20_000):
        tail = [f"Заметка {i}: поведение описано в разделе {i % 40} регламента" for i in range(count)]
        answers_text(rows, {"docs/x.md": doc, "docs/otvety.md": "\n".join(""" + lines + r""")})
""", 4.0)
