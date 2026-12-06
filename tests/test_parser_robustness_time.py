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
""", 1.0)


def test_r2_calls_of_a_helper_left_open() -> None:
    _time(r"""
from tools.autotest_hints import _java
text = "class T {\n  void helper(int a, int b) { assertThat(a).isGreaterThanOrEqualTo(b); }\n  @Test void t() {\n" + "helper(" * 14_000 + "\n}}\n"
def run():
    list(_java(text))
""", 1.0)


def test_r3_the_test_methods_of_a_python_file_that_does_not_parse() -> None:
    _time(r"""
from tools.existing_tests import _python_tests
text = "class C:\n" + "    def test_a(self): pass\n" * 4_000 + "def (\n"
def run():
    assert len(list(_python_tests(text))) == 4_000
""", 1.0)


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


_CELL = """
from tools.cases_import import password_cells
case = {"row": 2, "key": "", "title": "t", "objective": %s, "preconditions": "", "steps": [], "management": {"custom_fields": {}}}
def run(): password_cells([case])
"""


def test_a_cell_of_a_long_word_with_no_key() -> None:  # the widest cell a CSV holds: a prefix of a key was tried from every letter of it
    _time(_CELL % '"a" * 131_072', 1.0)


def test_a_cell_of_one_word_full_of_keys() -> None:
    _time(_CELL % '"pwd" * 43_690', 1.0)


_HIDE = """
from tools.cases_import import hide_passwords
case = {"row": 2, "key": "", "title": "t", "objective": %s, "preconditions": "", "steps": [], "management": {"custom_fields": {}}}
def run(): hide_passwords([case])
"""


def test_the_replacement_on_a_megabyte_cell_with_one_value_in_every_line() -> None:  # the first pass finds one, the second takes 45 000 of the same
    _time(_HIDE % '"password: Qwerty123 " + "и Qwerty123 в ответе. " * 45_000', 3.0)


def test_the_replacement_on_a_megabyte_cell_of_a_hundred_values() -> None:  # the one expression of the second pass over a hundred values
    _time(_HIDE % '"".join(f"password: Qwerty{n:04d} " for n in range(100)) + "Qwerty0042 и Qwerty0099 в ответе. " * 30_000', 3.0)


def test_the_replacement_on_a_cell_of_findings_with_a_quote_that_never_closes() -> None:  # each finding looked for its closing quote to the end of the cell
    _time(_HIDE % '"password = “x " * 70_000', 3.0)


def test_the_replacement_on_a_cell_of_findings_in_one_word_with_no_blank() -> None:  # each finding looked for the next blank to the end of the cell
    _time(_HIDE % '"password:" * 100_000', 3.0)
