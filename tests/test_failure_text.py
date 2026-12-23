"""The text of a failure keeps its label and its end: the rules of secrets read the whole line, then it is cut in characters (J1)."""
from __future__ import annotations

import json
from xml.sax.saxutils import quoteattr

import pytest

from tools.quarantine import failure_groups, failure_note
from tools.run_tests import parse_junit_bytes

EN = ["must not be empty, please fill the field in"] * 5
RU = ["Поле «Номер договора» обязательно для заполнения", "Поле «Дата начала» не может быть раньше сегодняшней", "Поле «ИНН» должно содержать 10 или 12 цифр",
      "Поле «Сумма» должно быть больше нуля", "Поле «Телефон» заполнено неверно"]


def _answer(ref: str, texts: list[str]) -> str:
    """A failure of AssertJ ``as(…)`` with the body of the answer in its label, as the autotests of the package write it."""
    body = json.dumps({"errors": [{"field": f"f{index}", "message": text} for index, text in enumerate(texts)]}, ensure_ascii=False)
    return f"[{ref} HTTP status; POST /contracts -> HTTP 400 {body}] \nexpected: 201\n but was: 400"


def _recorded(message: str) -> str:
    """What the reading of a JUnit report keeps of a failure with *message*."""
    xml = f'<testsuite tests="1"><testcase classname="a.T" name="m"><failure type="org.opentest4j.AssertionFailedError" message={quoteattr(message)}>x</failure></testcase></testsuite>'
    return parse_junit_bytes(xml.encode("utf-8")).cases[0].message


@pytest.mark.parametrize("texts", [EN, RU], ids=["english", "russian"])
def test_five_failures_with_a_body_keep_their_checks_and_are_one_cause(texts: list[str]) -> None:
    rows, by, checks = [], {}, {}
    for index in range(5):
        ref = f"ASSERT-B1-00{index}-01-1-1"
        text = _recorded(_answer(ref, texts[index:] + texts[:index]))
        mark, note = failure_note(text)
        assert mark == ref
        rows.append({"file": "T.java", "method": f"m{index}", "ref": mark, "kind": "failure", "message": note})
        by["T.java", f"m{index}"], checks[ref] = text, True
    assert [(group["rule"], group["count"]) for group in failure_groups(rows, by, checks)] == [("status", 5)]


def test_a_long_text_keeps_its_label_and_what_was_expected() -> None:
    text = _recorded(_answer("ASSERT-B1-001-01-1-1", RU * 5))
    assert len(text) <= 500 and text.startswith("[ASSERT-B1-001-01-1-1 HTTP status; POST /contracts -> HTTP 400") and text.endswith("expected: 201 but was: 400")


def test_a_secret_in_the_cut_middle_of_a_line_hides_the_line() -> None:
    token = "ghp_" + "a1B2c3D4" * 5  # invented
    assert _recorded("expected 200 " + "x " * 400 + f"token {token} " + "y " * 400) == "<redacted>"
