"""Parser robustness (external audit 9b3d1d20): the n-squared inputs of the audit, 100–190 KB each, through the production calls in a child
interpreter (the frame of test_hunt8_d6_regex_time: the budget is many times a linear pass, a child past HARD_LIMIT is killed).  At 7c1bf4e3,
on these inputs R1 did not finish in 8 s, R2 and R3 took 3–6 s, R4 (190 KB) 1.6 s, R5b (190 KB) 0.8 s; the fixes 0.003–0.06 s for R4 and R5b.
Not timed during a parallel run of the gate."""
from __future__ import annotations

from tests.test_hunt8_d6_regex_time import _time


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
""", 7.0)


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


def test_the_declaration_with_a_type_over_long_runs_of_a_key_a_type_and_blanks() -> None:  # covers: _SOURCE_TYPED_LITERAL; the runs a type and its blanks can split in many ways (60 KB each: linear 0.1 s, quadratic seconds)
    _time(r"""
from tools.secret_rules import token_signature_rule
n = 60_000
text = (b"password " + b"a" * n + b"\npassword:" + b" " * n + b"x\n" + b"password a " * (n // 10) + b"\npassword: a<" + b"[" * n
        + b"\ntoken :=" + b" " * n + b"x\npassword: String" + b" " * n)
def run():
    token_signature_rule(text, source=True)
""", 0.25)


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
""", 2.0)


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


def test_notes_of_the_marker_the_theme_and_the_5xx_of_a_question_are_read_in_a_pass() -> None:  # covers: marker_notes._STATUS, _TEXT, _FIVE (the words of a match are bounded, the line is cut at LINE_LIMIT), 400 000 characters of the shapes that make a word-chain regex quadratic
    _time(r"""
from tools.marker_notes import question_theme, says_5xx
words = ["отвеча" * 700, "статус " * 700, "ответ статус " * 700, "status 5 " * 700, "http " + "а " * 1500 + "500", "не более 500 " * 400, "5xx " * 900, "статус" + "а" * 3900, "точн" * 1000 + " ", "код" + "а" * 3900, "текст " * 700, "возвраща" * 500, "\n ".join(["—"] * 2000), "выда" + " " * 3900, "ответ a" * 500]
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
""", 2.0)


def test_the_named_sections_nothing_was_taken_from_are_found_in_a_pass() -> None:  # covers: scope_pause.named_empty, requirement_lines.mark_lines, requirements_file.named_line
    _time(r"""
from pathlib import Path
from tools.scope_pause import named_empty
from tools.requirements_file import named_line
text = "".join(f"## Раздел {n}\nFR-{n}. Требование номер {n}.\n\n" for n in range(20_000))
requirements = [{"source_requirement_id": f"SREQ-{n}", "display_order": n, "text": "x", "provenance": [f"a.md:{3 * n + 2}", f".pilot-runs/r/doc-sections/{n:016x}.md:{n}"]} for n in range(0, 20_000, 2)] * 5
marker = {"artifacts": {"analytics_documentation": {"requirements": requirements}}}
docs = [f"a.md#Раздел {n}" for n in range(0, 20_000, 100)]
def run():
    rows = named_empty(marker, {"a.md": text}, docs, Path("."))
    for row in rows:
        named_line(row)
""", 2.0)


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
