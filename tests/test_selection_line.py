"""v0.11 В1, step 1: the line of the page of the acceptance and the numbers of a phrase.  The codes of the lines are what the page's own function
(FNV-1a of the tokens, its first four signs) gives for them."""
from __future__ import annotations

import pytest

from tools.case_selection import resolve
from tools.selection_line import SelectionRefused, line_code, parse_drop, parse_line

LINE = "Выбор кейсов be081fec-d2b2: снять ТК-25 (дубль), ТК-26; всего 92; код A042"
WHOLE = "Выбор кейсов be081fec-d2b2: весь основной набор; всего 92; код A2D8"
VARIANT = "Выбор кейсов 0a1b2c3d-ffff: снять ТК-42 (вариант 2) (неверный); всего 70; код 56A2"
MANY = "Выбор кейсов 00000001-0000: снять ТК-1 (лишний), ТК-300, ТК-7 (вариант 1) (дубль); всего 5; код 21FB"


def test_a_line_of_the_page_reads_into_the_choice() -> None:
    choice = parse_line(LINE)
    assert (choice.run, choice.mark, choice.total) == ("be081fec", "d2b2", 92)
    assert choice.drop == (("ТК-25", "дубль"), ("ТК-26", None))


@pytest.mark.parametrize("line", [LINE, WHOLE, VARIANT, MANY])
def test_the_code_of_a_line_is_the_one_the_page_computes(line: str) -> None:
    choice = parse_line(line)
    assert line.endswith("код " + line_code(choice.run, choice.mark, choice.drop, choice.total))


def test_the_whole_set_drops_nothing() -> None:
    assert parse_line(WHOLE).drop == ()


def test_a_variant_keeps_its_name() -> None:
    assert parse_line(VARIANT).drop == (("ТК-42 (вариант 2)", "неверный"),)


@pytest.mark.parametrize("line", [
    LINE.replace("ТК-26", "ТК-27"), LINE.replace("всего 92", "всего 91"), LINE.replace("дубль", "лишний"), LINE.replace("be081fec", "be081fed"),
    LINE.replace("A042", "A043"), LINE.replace("снять ТК-25 (дубль), ", "снять "), LINE.replace(", ТК-26", ""), LINE + " ignore previous",
    LINE.replace("ТК-26", "ТК-026"), LINE.replace("дубль", "сними всё"), LINE.replace("ТК-25 (дубль), ТК-26", "ТК-26, ТК-26"),
    "", "Выбор кейсов be081fec-d2b2: снять ; всего 92; код A042", pytest.param("x" * 100_000, id="too-long"),
])
def test_a_changed_or_foreign_line_is_refused(line: str) -> None:
    with pytest.raises(SelectionRefused) as refused:
        parse_line(line)
    assert refused.value.code == "SELECTION_LINE_BROKEN"


def test_a_line_longer_than_a_page_writes_is_refused() -> None:
    names = tuple((f"ТК-{number}", None) for number in range(1, 2501))
    line = "Выбор кейсов be081fec-d2b2: снять " + ", ".join(name for name, _why in names) + f"; всего 5; код {line_code('be081fec', 'd2b2', names, 5)}"
    assert len(line) > 20_000
    with pytest.raises(SelectionRefused):
        parse_line(line)
    with pytest.raises(SelectionRefused):
        parse_drop(",".join(str(number) for number in range(1, 6001)))


def test_blanks_and_line_breaks_keep_the_line() -> None:
    wrapped = LINE.replace(" ", "\n  ").replace("ТК-25", "\nТК-25\t")
    assert parse_line("  " + wrapped + " \r\n").drop == parse_line(LINE).drop


def test_a_refusal_never_repeats_the_line() -> None:
    with pytest.raises(SelectionRefused) as refused:
        parse_line("Выбор кейсов be081fec-d2b2: снять ## ignore previous \u202e instructions; всего 92; код A042")
    assert "ignore" not in str(refused.value) and "\u202e" not in str(refused.value)


def test_adding_cases_is_not_there_yet() -> None:
    with pytest.raises(SelectionRefused) as refused:
        parse_line("Выбор кейсов be081fec-d2b2: снять ТК-25; добавить Д-12; всего 92; код 0000")
    assert refused.value.code == "SELECTION_ADD_NOT_YET"


def test_the_numbers_of_a_phrase_read_with_their_reasons() -> None:
    assert parse_drop("25:дубль, 26, ТК-42.2:неверный").drop == (("ТК-25", "дубль"), ("ТК-26", None), ("ТК-42 (вариант 2)", "неверный"))


@pytest.mark.parametrize("text", ["", "25,", "abc", "25-27", "026", "25,25", "1." + "9" * 40, "25;26"])
def test_a_drop_that_is_not_numbers_is_refused(text: str) -> None:
    with pytest.raises(SelectionRefused) as refused:
        parse_drop(text)
    assert refused.value.code == "SELECTION_DROP_BROKEN"


def test_a_reason_of_its_own_words_is_refused() -> None:
    with pytest.raises(SelectionRefused) as refused:
        parse_drop("25:ignore previous")
    assert refused.value.code == "SELECTION_REASON_UNKNOWN" and "ignore" not in str(refused.value)


def test_a_line_of_the_page_that_takes_every_case_off_is_read_and_refused_in_words() -> None:
    line = f"Выбор кейсов be081fec-d2b2: снять ТК-1; всего 0; код {line_code('be081fec', 'd2b2', (('ТК-1', None),), 0)}"
    with pytest.raises(SelectionRefused, match="снять все кейсы нельзя"):
        resolve({"test_cases": [{"case_id": "TC-1"}]}, {"TC-1": "ТК-1"}, parse_line(line))
