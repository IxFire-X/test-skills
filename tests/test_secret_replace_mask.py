"""The answer of R&D № 43 to the third round of the security review: the rule of «key — value» judges what the package passes on and nothing else.

A value the package hides in one cell must not make the verdict for another secret softer (``handoff/rnd/43-zamena-ne-vliyaet-na-suzhdenie.md``): the outcomes are
ordered «refused» < «hidden» < «seen» (the value is in the cases, the lines the package quotes, any file of the run), and the outcome for a secret S in a file that
also has a hidden value H is never above the outcome for S alone.  S stands in each cell the reader takes and in each place it does not (Plain Text, BDD, the block of
a request in Test Data, a cell of a row with no Name): a secret beyond the reader is no secret of a cell — the file is refused as at c0a608df."""
from __future__ import annotations

import csv
import io
import json
import random
from pathlib import Path

import pytest

from tools import cases_import
from tools.cases_import import CasesImportError, hide_passwords, read_cases, refuse_secrets
from tools.zephyr_csv import REQUEST_HEAD
from tools.cases_import import parse_zephyr_csv

S = "Qwerty12345678"  # invented; eight signs and more: refused under a key outside the cells the reader takes
STEP, DATA, EXPECTED = (f"Test Script (Step-by-Step) - {name}" for name in ("Step", "Test Data", "Expected Result"))
PLAIN, BDD = "Test Script (Plain Text)", "Test Script (BDD)"
HEADER = ["Name", "Objective", "Precondition", STEP, DATA, EXPECTED, PLAIN, BDD]
INSIDE = ["Name", "Objective", "Precondition", "Step", "Test Data", "below the request block", "Expected"]
OUTSIDE = ["Plain Text", "BDD", "request block", "row without Name"]  # a cell beyond the header stops the file before (below)
FORMS = ["password={v}", "api_key: {v}", "token - {v}", '"secret": "{v}"', "пароль => {v}", "pwd={v}"]
HIDDEN_VALUES = {  # H, each of a kind: a whole key, a part of a key, a separator, the head of S, a parameter, a quote
    "password": "password", "pass": "pass", "word": "word", "s": "s", "a": "a", "equal": "=", "colon": ":", "head": "Qwerty1", "parameter": "{x}", "quote": '"'}


def _file(place: str, secret: str, hidden: str | None = None) -> bytes:
    """Row 2 is a case with a step, row 3 a step with no Name; ``secret`` stands in ``place``, the value ``hidden`` (after the word «пароль») in a cell the reader takes."""
    case = {"Name": "Вход", "Objective": "", "Precondition": "", STEP: "Открыть", DATA: "—", EXPECTED: "Готово", PLAIN: "", BDD: ""}
    second = {"Name": "", "Objective": "", "Precondition": "", STEP: "Второй", DATA: "—", EXPECTED: "Готово", PLAIN: "", BDD: ""}
    columns = {"Name": "Name", "Objective": "Objective", "Precondition": "Precondition", "Step": STEP, "Test Data": DATA, "Expected": EXPECTED, "Plain Text": PLAIN, "BDD": BDD}
    if hidden is not None:
        case["Precondition" if place == "Objective" else "Objective"] = f"пароль: {hidden}"
    extra: list[str] = []
    if place == "request block":
        case[DATA] = f"—\n\n{REQUEST_HEAD}\ncurl -X POST https://stand.local/login -d {secret}"
    elif place == "below the request block":
        case[DATA] = f"—\n\n{REQUEST_HEAD}\ncurl -X POST https://stand.local/login\n{secret}"
    elif place == "row without Name":
        second["Objective"] = secret
    elif place == "cell beyond the header":
        extra = [secret]
    else:
        case[columns[place]] = secret
    stream = io.StringIO(newline="")
    csv.writer(stream).writerows([HEADER, [case[name] for name in HEADER], [second[name] for name in HEADER] + extra])
    return stream.getvalue().encode("utf-8")


def _level(tmp_path: Path, data: bytes, secret: str) -> int:
    """0 refused, 1 hidden (taken, the value is nowhere), 2 seen (taken, the value is in the cases or in the bytes the lines are quoted from)."""
    try:
        cases = read_cases(data, hide=False)
        hidden, _note = refuse_secrets(tmp_path, "cases.csv", data, cases)
    except CasesImportError:
        return 0
    seen = secret in cases_import.hidden_bytes(data).decode("utf-8-sig") or secret in json.dumps(hidden, ensure_ascii=False)
    return 2 if seen else 1


@pytest.mark.parametrize("place", [*INSIDE, *OUTSIDE])
def test_a_hidden_value_never_makes_the_outcome_for_a_secret_softer(tmp_path: Path, place: str) -> None:
    softer = []
    for form in FORMS:
        secret = form.format(v=S)
        alone = _level(tmp_path, _file(place, secret), S)
        if place in OUTSIDE:
            assert alone == 0, (place, form, alone)  # the baseline: a secret beyond the reader is refused (as at c0a608df)
        softer += [(form, name, alone, level) for name, hidden in HIDDEN_VALUES.items() if (level := _level(tmp_path, _file(place, secret, hidden), S)) > alone]
    assert softer == [], softer


@pytest.mark.parametrize("place", OUTSIDE)
@pytest.mark.parametrize("form", ["password={{{v}}}", 'api_key: "{{{v}}}"', "token - {{{v}}}"])
def test_a_parameter_beyond_the_reader_is_judged_as_it_stands(tmp_path: Path, place: str, form: str) -> None:
    """The softening of ``{name}`` is the reader's, for what it takes; beyond it the braces are no placeholder (the CSV had none at c0a608df)."""
    assert _level(tmp_path, _file(place, form.format(v=S)), S) == 0


@pytest.mark.parametrize("place", INSIDE)
def test_a_parameter_in_a_cell_the_reader_takes_is_still_a_placeholder(tmp_path: Path, place: str) -> None:
    assert _level(tmp_path, _file(place, "password: {user_password}"), S) >= 1


def test_a_parameter_in_the_block_of_a_request_is_judged_as_it_stands_though_the_same_one_in_test_data_is_a_placeholder(tmp_path: Path) -> None:
    assert _level(tmp_path, _file("Test Data", "password: {pwd}"), S) == 1
    assert _level(tmp_path, _file("request block", "password: {Qwerty7777}"), "Qwerty7777") == 0


@pytest.mark.parametrize("place", OUTSIDE)
def test_a_hidden_value_that_is_the_head_of_a_secret_beyond_the_reader_does_not_leave_a_tail_to_be_judged(tmp_path: Path, place: str) -> None:
    """Refused by construction: the secret stands whole in the text the rule reads (at 8dae5038 the tail ``<пароль>2345678`` was found by a rule of a loose form, by chance)."""
    assert _level(tmp_path, _file(place, f"password={S}", "Qwerty1"), S) == 0


# ---- what goes on is the text the rule read: the cases read from it are the hidden cases ----

def _delimited(rows: list[list[str]], delimiter: str = ",", bom: bool = False, lineterminator: str = "\r\n") -> bytes:
    stream = io.StringIO(newline="")
    csv.writer(stream, delimiter=delimiter, lineterminator=lineterminator).writerows(rows)
    return (("﻿" if bom else "") + stream.getvalue()).encode("utf-8")


_NAME = "Name"
_ROWS = [
    [_NAME, "Objective", "Labels", "Component", STEP, DATA, EXPECTED],
    ["Вход", "пароль: " + S, "a, password: Zx9!Qw8vB, b", "api", "Открыть", "логин anna password: " + S, "Готово"],
    ["", "", "", "", "Второй", f"логин anna password: {S}\n\n{REQUEST_HEAD}\ncurl -X POST https://stand.local/login -H 'x: {{token}}'", "Готово"],
    ["Выход", "", "x", "", "Выйти", "token: Ab1!Cd2@Ef3", f"Строка 1\r\nсказал \"{S}\"\r\nСтрока 3"],
    ["Ещё", "", "", "", "Шаг", "'=1+1 secret: " + S, "Ок"],
]


@pytest.mark.parametrize("name,kwargs", [
    ("comma", {}), ("semicolon", {"delimiter": ";"}), ("BOM", {"bom": True}), ("LF", {"lineterminator": "\n"}), ("semicolon BOM LF", {"delimiter": ";", "bom": True, "lineterminator": "\n"})])
def test_the_bytes_the_lines_are_quoted_from_read_as_the_hidden_cases(name: str, kwargs: dict) -> None:
    data = _delimited(_ROWS, **kwargs)
    cases = read_cases(data, hide=False)
    taken = cases_import.hidden_bytes(data)
    assert S.encode() not in taken and parse_zephyr_csv(taken) == hide_passwords(cases)[0]
    assert "curl -X POST https://stand.local/login -H 'x: {token}'".encode() in taken  # the block of a request stands as written, the parameter in it too


def test_a_short_record_and_a_long_one_keep_their_cells() -> None:
    rows = [[_NAME, STEP, EXPECTED, DATA], ["Вход пароль: " + S, "Открыть", "Готово"], ["Выход", "Выйти", "Ок", "x", "", " "]]  # the empty cells a spreadsheet adds
    data = _delimited(rows)
    cases = read_cases(data, hide=False)
    assert parse_zephyr_csv(cases_import.hidden_bytes(data)) == hide_passwords(cases)[0]


# ---- the one cut of the file into cells is the cut of ``csv.reader`` ----

_CUTS = ["", "a", "a,b", "a,b\n", "a,b\r\n", "a,b\rc,d", "\n", "\r\n\r\n", "\n\r", ",", ",,", "a,", "a,\n", '"a"', '"a",b', '"a""b"', '"a"b', '"a"b"c', 'a"b,c', '"a\nb",c',
         '"a\r\nb"\r\n', '"a', '"a,b', '"a""', '"a"""', '""', '"",x', 'x,""', ' "a",b', '"a" ,b', "a;b", '"a;b";c', '"a"\n"b"', "a,b\n\nc", '"a""b""c",d', "a\r\r\nb", '"', '""\n"']


def _by_the_reader(text: str, delimiter: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))


def _by_the_cut(text: str, delimiter: str) -> list[list[str]]:
    return [[cases_import._decode(text[start:end]) for start, end in record] for record in cases_import._spans(text, delimiter)]


@pytest.mark.parametrize("delimiter", [",", ";"])
def test_the_cut_of_a_file_gives_the_cells_csv_reader_gives(delimiter: str) -> None:
    for text in _CUTS:
        assert _by_the_cut(text, delimiter) == _by_the_reader(text, delimiter), repr(text)


@pytest.mark.parametrize("delimiter", [",", ";"])
def test_the_cut_of_a_file_gives_the_cells_csv_reader_gives_on_a_random_text(delimiter: str) -> None:
    import random

    rnd = random.Random(11)
    for _ in range(6000):
        text = "".join(rnd.choice(['a', ',', ';', '"', '"', '\r', '\n', ' ']) for _ in range(rnd.randint(0, 14)))
        assert _by_the_cut(text, delimiter) == _by_the_reader(text, delimiter), repr(text)


def test_a_cut_that_is_not_the_cut_of_the_reader_is_a_refusal_not_a_guess(monkeypatch: pytest.MonkeyPatch) -> None:
    data = _delimited(_ROWS)
    cases = read_cases(data, hide=False)
    monkeypatch.setattr(cases_import, "_spans", lambda text, delimiter: [[(0, 0)]])
    with pytest.raises(CasesImportError) as refused:
        cases_import.hidden_bytes(data)
    assert refused.value.code == "ZEPHYR_CSV_NOT_CSV", refused.value
    with pytest.raises(CasesImportError) as refused:
        refuse_secrets(Path("."), "cases.csv", data, cases)
    assert refused.value.code == "ZEPHYR_CSV_NOT_CSV", refused.value


# ---- the two texts: what goes on, and what the rule reads ----

def test_the_parameters_are_placeholders_for_the_rule_in_the_cells_the_reader_takes_and_in_no_other_place() -> None:
    rows = [[_NAME, "Objective", "Labels", STEP, DATA, EXPECTED, PLAIN],
            ["Вход {a}", "цель {b}", "x, {c}", "Шаг {d}", f"данные {{e}}\n\n{REQUEST_HEAD}\ncurl {{f}}", "Готово {g}", "{h}"]]
    data = _delimited(rows)
    cleaned, judged = cases_import._masked(data, read_cases(data, hide=False), hide_passwords(read_cases(data, hide=False))[0])
    assert cleaned == data.decode("utf-8") and "{a}" not in judged and "<имя>" in judged
    assert all(f"{{{name}}}" not in judged for name in "abcdeg") and "curl {f}" in judged and "{h}" in judged


def test_a_cell_the_reader_takes_is_put_whole_by_its_place_and_a_value_over_the_file_is_not_looked_for() -> None:
    """The value hidden in one cell stands where it stands in another place the reader leaves out (it is judged there as written)."""
    rows = [[_NAME, "Objective", STEP, DATA, EXPECTED, PLAIN],
            ["Вход", "пароль: Zx9!Qw8vB", "Шаг", "—", "Готово", "в логе Zx9!Qw8vB и пароль: Zx9!Qw8vB"]]
    data = _delimited(rows)
    cleaned = cases_import._masked(data, read_cases(data, hide=False), hide_passwords(read_cases(data, hide=False))[0])[0]
    assert cleaned.count("Zx9!Qw8vB") == 2 and "<пароль>" in cleaned and cleaned.splitlines()[1].endswith("Готово,в логе Zx9!Qw8vB и пароль: Zx9!Qw8vB")


@pytest.mark.parametrize("place,column", [("Plain Text", PLAIN), ("BDD", BDD), ("row without Name", "Objective"), ("request block", DATA)])
def test_the_refusal_of_a_secret_beyond_the_reader_names_its_row_and_column_and_never_the_value(tmp_path: Path, place: str, column: str) -> None:
    data = _file(place, f"password={S}")
    with pytest.raises(CasesImportError) as refused:
        refuse_secrets(tmp_path, "cases.csv", data, read_cases(data, hide=False))
    row = 3 if place == "row without Name" else 2
    assert refused.value.code == "IMPORT_CSV_SECRET" and f"строка {row}, колонка {column}" in str(refused.value) and S not in str(refused.value), str(refused.value)


def test_a_cell_beyond_the_header_stops_the_file_by_its_row_and_the_value_is_not_quoted() -> None:
    with pytest.raises(CasesImportError) as refused:
        read_cases(_file("cell beyond the header", f"password={S}"), hide=False)
    assert refused.value.code == "ZEPHYR_CSV_ROWS" and "строка 3: ячеек больше, чем колонок" in str(refused.value) and S not in str(refused.value), str(refused.value)


def test_of_two_columns_of_one_name_the_reader_takes_the_last_and_the_first_is_judged_as_written(tmp_path: Path) -> None:
    rows = [[_NAME, "Labels", STEP, DATA, EXPECTED, "Labels"], ["Вход", f"password={S}", "Открыть", "—", "Готово", "a, password: Zx9!Qw8vB"]]
    data = _delimited(rows)
    cases = read_cases(data, hide=False)
    assert cases[0]["management"]["labels"] == ["a", "password: Zx9!Qw8vB"]  # the last column is the one the reader takes
    with pytest.raises(CasesImportError) as refused:
        refuse_secrets(tmp_path, "cases.csv", data, cases)
    assert "строка 2, колонка Labels" in str(refused.value) and S not in str(refused.value), str(refused.value)
    taken = _delimited([rows[0], ["Вход", "", "Открыть", "—", "Готово", "a, password: Zx9!Qw8vB"]])
    cases = read_cases(taken, hide=False)
    assert refuse_secrets(tmp_path, "cases.csv", taken, cases)[1] and "Zx9!Qw8vB" not in cases_import.hidden_bytes(taken).decode("utf-8")


def test_the_section_of_readme_names_the_columns_the_reader_leaves_out_and_what_the_package_does_with_a_secret_in_them() -> None:
    """A password in a column the reader does not take refuses the file (it is named by row and column); what that check misses there stays in the file of the user and goes on nowhere (v0.10: no line of it is quoted)."""
    root = Path(__file__).resolve().parents[1]
    text = (root / "README.md").read_text(encoding="utf-8").split("\n## Пароли в документах и кейсах\n", 1)[1].split("\n## ", 1)[0]
    flat = " ".join(text.split())
    for words in ("в колонках, которые пакет не читает", "Test Script (Plain Text), Test Script (BDD)", "«Запрос curl» в Test Data", "ячейки строки без Name",
                  "ячейки правее заголовка", "не мешает этому", "оно остаётся в вашем файле CSV, но в кейсы, модели и `requirements.md`"):
        assert words in flat, words
    for words in ("остаётся в строке файла, которую пакет цитирует", "стоящее там отдельным словом, пакет в цитате заменяет"):
        assert words not in flat, words


def test_the_block_of_a_request_the_package_writes_is_taken_and_stays_as_written(tmp_path: Path) -> None:
    """A CSV of the package's own export (v6) carries ``{{name}}`` variables of Postman in the block: no secret in them, before and after the cell-wise judgment."""
    block = (f"{REQUEST_HEAD}\ncurl -X POST '{{{{baseUrl}}}}/login' -H 'Authorization: Bearer {{{{token}}}}' -H 'Content-Type: application/json' "
             "--data-raw '{\"username\":\"anna\",\"password\":\"{{password}}\"}'\n{{baseUrl}} — базовый URL; {{token}} — токен; {{password}} — пароль.")
    rows = [[_NAME, STEP, DATA, EXPECTED], ["Вход", "Открыть", f"логин anna, пароль из {{password}}\n\n{block}", "Готово"]]
    data = _delimited(rows)
    assert refuse_secrets(tmp_path, "cases.csv", data, read_cases(data, hide=False))[1] == ""
    assert cases_import.hidden_bytes(data) == data


# ---- the lines the package quotes: a value hidden in a cell is hidden where it is repeated beyond the reader too (after the judgment, for the output only) ----

W = "Ab1!xy9"  # seven signs: the rule of the file reads no value of seven signs under a key beyond the reader, the package hides it in a cell after the word «пароль»
REPEATS = ["в логе {v} и всё", 'сказал "{v}"', "первая\n{v}\nтретья", "{v}", "{v}, {v}"]


@pytest.mark.parametrize("place", OUTSIDE)
@pytest.mark.parametrize("repeat", REPEATS)
def test_a_value_hidden_in_a_cell_and_repeated_beyond_the_reader_is_not_in_the_lines_the_package_quotes(tmp_path: Path, place: str, repeat: str) -> None:
    data = _file(place, repeat.format(v=W), W)
    assert _level(tmp_path, data, W) == 1, "the CSV is taken (the rule reads no value of the repeat), the value must be nowhere in what goes on"
    assert W.encode() not in cases_import.hidden_bytes(data)


@pytest.mark.parametrize("place", OUTSIDE)
@pytest.mark.parametrize("repeat", ["Q{v}9", "x{v}", "{v}z"])
def test_a_value_stuck_to_a_letter_or_a_digit_beyond_the_reader_is_not_looked_for(tmp_path: Path, place: str, repeat: str) -> None:
    """The border of the word, as in the second pass: README names it («склеенное с буквой или цифрой»)."""
    data = _file(place, repeat.format(v=W), W)
    assert _level(tmp_path, data, W) == 2


@pytest.mark.parametrize("place", OUTSIDE)
def test_a_value_of_five_signs_hidden_in_a_cell_stays_where_it_is_repeated_beyond_the_reader(tmp_path: Path, place: str) -> None:
    """``MIN_ELSEWHERE``: a value shorter than six signs is not looked for elsewhere (README, «короче 6 знаков»)."""
    data = _file(place, "в логе Ab1!x и всё", "Ab1!x")
    assert _level(tmp_path, data, "Ab1!x") == 2


# ---- the output step works by cell: a value is replaced inside a cell, in the record of that cell, and never across the border of two (code review of de6581fb, 1) ----

HEAD4 = ["Name", STEP, DATA, EXPECTED]


def _raw(delimiter: str, *records: list[str]) -> bytes:
    """The text of a CSV written by hand: the cells of a record joined by ``delimiter`` as they are given (a cell with a delimiter in it is quoted by the caller)."""
    return ("\r\n".join(delimiter.join(record) for record in records) + "\r\n").encode("utf-8")


def _shape(data: bytes, delimiter: str) -> list[int]:
    """The number of cells of each record of the CSV as ``csv.reader`` reads it."""
    return [len(record) for record in csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), delimiter=delimiter)]


@pytest.mark.parametrize("delimiter", [",", ";"])
def test_a_value_with_the_delimiter_in_it_is_replaced_where_it_stands_whole_in_a_quoted_cell(delimiter: str) -> None:
    """Green before and after: the delimiter is inside the quotes of the cell, the value is one piece of one cell."""
    value = f"Ab{delimiter}cd12!"
    data = _raw(delimiter, HEAD4, ["Вход", "шаг", f'"password: ""{value}"""', "ок"], ["Второй", "шаг", f'"данные {value} вошёл"', "ок"])
    cases = read_cases(data, hide=False)
    assert value in hide_passwords(cases)[2]
    taken = cases_import.hidden_bytes(data)
    assert value.encode() not in taken and parse_zephyr_csv(taken) == hide_passwords(cases)[0]
    assert _shape(taken, delimiter) == _shape(data, delimiter)


def test_a_cell_with_no_value_in_it_stands_byte_for_byte() -> None:
    """Green before and after: only a cell a value is replaced in changes; the quotes, the doubled quotes, the line breaks, the formula sign of the others stay."""
    rows = [HEAD4, ["Вход", "шаг", f"password: {W}", "ок"], ["Один", "шаг", f"в логе {W} и всё", "ок"],
            ["Два", "'=1+1 «шаг»", 'сказал "да"', "Строка 1\nСтрока 2"], ["Три", "шаг", "—", "ок"]]
    data = _delimited(rows)
    taken = cases_import.hidden_bytes(data).decode()
    kept = [line for line in data.decode().split("\r\n") if line and W not in line]
    assert len(kept) == 3 and W not in taken and all(line in taken for line in kept), (taken, kept)


@pytest.mark.parametrize("delimiter", [",", ";"])
def test_a_value_with_the_delimiter_in_it_is_not_cut_out_across_the_border_of_two_cells(delimiter: str) -> None:
    """Red on de6581fb: the same signs stand in another row without quotes, over the border of Test Data and Expected Result; the replacement of the text of the file joined
    the two cells, the lines the package quotes no longer read as cases, and the quote of each record of the CSV was lost (``missing: unreadable``)."""
    from tools.requirement_lines import requirement_source

    value = f"Ab{delimiter}cd12!"
    data = _raw(delimiter, HEAD4, ["Вход", "шаг", f'"password: ""{value}"""', "ок"], ["Второй", "шаг", "данные Ab", f"{value.split(delimiter, 1)[1]} вошёл"])
    cases = read_cases(data, hide=False)
    assert value in hide_passwords(cases)[2] and value.encode() in data  # the value is hidden in a cell; the same signs stand across the border of two cells
    taken = cases_import.hidden_bytes(data)
    assert _shape(taken, delimiter) == _shape(data, delimiter)
    assert parse_zephyr_csv(taken) == hide_passwords(cases)[0]
    source = requirement_source({"provenance": ["cases/zephyr.csv#строка 2"]}, {"cases/zephyr.csv": taken})
    assert source["missing"] is None and source["text"] == "Вход", source


def _random_csv(rnd: random.Random, delimiter: str, value: str) -> bytes:
    """A CSV of cases whose first row hides ``value`` after the word «пароль»; the cells of the other rows hold its signs whole, broken at its delimiter over the border
    of two cells, quoted, stuck to letters, with a quote and a line break next to them."""
    head, _, tail = value.partition(delimiter)
    pieces = [value, head, tail, "x", " ", "\n", '"', delimiter, "поле", "Ab", "cd12!", f"{value}{value}", f"({value})"]
    first = ["Вход", "шаг", "пароль: " + value, "ок"]
    rows = [HEAD4, first]
    for number in range(rnd.randint(1, 6)):
        cells = ["Случай %d" % number if rnd.random() < 0.7 else "", "шаг ок", "".join(rnd.choice(pieces) for _ in range(rnd.randint(0, 4))), "ок"]
        if rnd.random() < 0.6:  # the value over the border of two cells
            place = rnd.choice([1, 2])
            cells[place] += " " + head
            cells[place + 1] = tail + " " + cells[place + 1]
        if rnd.random() < 0.3:
            cells[3] += rnd.choice(pieces)
        rows.append(cells)
    stream = io.StringIO(newline="")
    csv.writer(stream, delimiter=delimiter, lineterminator=rnd.choice(["\r\n", "\n"])).writerows(rows)
    return stream.getvalue().encode("utf-8")


@pytest.mark.parametrize("delimiter", [",", ";"])
def test_the_lines_the_package_quotes_have_the_records_and_the_cells_of_the_file(delimiter: str) -> None:
    """Whatever the cells hold, ``hidden_bytes`` has the number of records and of cells in each that the file has, and reads as cases."""
    rnd, taken, hidden = random.Random(31), 0, 0
    for _ in range(250):
        value = rnd.choice([f"Ab{delimiter}cd12!", f"Zx{delimiter}Qw8{delimiter}vB9", f"Ab{delimiter}cd 12!"])
        data = _random_csv(rnd, delimiter, value)
        cases = read_cases(data, hide=False)
        hidden += value in hide_passwords(cases)[2]
        quoted = cases_import.hidden_bytes(data)
        assert _shape(quoted, delimiter) == _shape(data, delimiter), (data, quoted)
        read_cases(quoted, hide=False)
        taken += 1
    assert taken == 250 and hidden > 150, hidden  # the value of the first row is hidden in most of the files: the test looks at what the output step does with it


def test_a_cell_of_a_column_the_reader_checks_and_the_header_are_no_place_for_a_replacement() -> None:
    """Red on de6581fb: a value hidden in a cell that is the same word as the priority «Normal» or as a name of a column made the CSV unreadable as cases."""
    for value in ("Normal", "Objective"):
        data = _delimited([["Name", "Objective", "Priority", STEP, DATA, EXPECTED], ["Вход", "", "High", "шаг", f"password: {value}", "ок"], ["Второй", "", "Normal", "шаг", "—", "ок"]])
        cases = read_cases(data, hide=False)
        assert value in hide_passwords(cases)[2], value
        taken = cases_import.hidden_bytes(data)
        assert parse_zephyr_csv(taken) == hide_passwords(cases)[0]
        assert taken.splitlines()[0] == data.splitlines()[0] and b"Normal" in taken.splitlines()[2]
