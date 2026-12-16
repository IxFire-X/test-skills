"""C18, round 2: a case is "unchanged" for the second review only when everything that leads to it equals the first revision — its rows of every kind, the rows of its symbols whole
(locator, kind, file) and the rows of their files whole (path, framework, not only the text).  The guard is a sweep, not a list: every field of every row of the files, the symbols and the
relations of r1 is changed one at a time, and the case the row belongs to must be shown whole (or the view be the whole one)."""
from __future__ import annotations

import copy
import re

import pytest

from tests.helpers_short import full_rows, generated, shaped_document
from tests.test_second_review_view import DIGEST, FILES, METHODS, _cases, _code, _edit, _render, _review, _text
from tools.automation_text import render

LEGEND = ("остальные файлы первое ревью читало, с тех пор не менялись; в `reviewed_files` назови и их, в `reviewed_symbol_pairs` — все пары таблицы «символы». "
          "Ниже связи и кейсы, которые изменились или названы первым ревью; к остальным у него блокирующих замечаний нет")
HELPER = (("FILE-2", "SYMBOL-SETUP", "prepare_two"),)


def _base() -> tuple[dict, dict, dict]:
    """(document, r1, r2 = r1): four cases in four files; the case 3 has a setup, its helper stands in FILE-2 (a file of tests, as in a Java class)."""
    document = shaped_document(*({"steps": [2, 1], "setups": 1 if number == 3 else 0} for number in range(1, 5)))
    helper = {("TC-batch-a-003", document["test_cases"][2]["setup"][0]["setup_id"]): ("FILE-2", "SYMBOL-SETUP")}
    first = generated(document, dict(FILES), METHODS, extra_symbols=HELPER)
    first["artifacts"]["implementation_relations"] = full_rows(document, METHODS, helper)
    second = copy.deepcopy(first)
    second["artifacts"]["automation_revision"] = 2
    return document, first, second


def _sweep(first: dict) -> list[tuple[str, tuple, set[str]]]:
    """(where, path in the artifact, the cases that the row leads to) for every leaf field of every row of the files, the symbols and the relations of *first*."""
    body, out = first["artifacts"], []
    rows = body["implementation_relations"]
    for table in ("generated_files", "generated_symbols", "implementation_relations"):
        for index, row in enumerate(body[table]):
            if table == "generated_files":
                cases = {item["case_id"] for item in rows if item["file_id"] == row["file_id"]}
            elif table == "generated_symbols":
                cases = {item["case_id"] for item in rows if (item["file_id"], item["symbol_id"]) == (row["file_id"], row["symbol_id"])}
            else:
                cases = {row["case_id"]}
            for key, value in row.items():
                if isinstance(value, dict):
                    out += [(f"{table}[{index}].{key}.{name}", (table, index, key, name), cases) for name in value]
                else:
                    out.append((f"{table}[{index}].{key}", (table, index, key), cases))
    return out


def _changed(first: dict, path: tuple) -> dict:
    second = copy.deepcopy(first)
    second["artifacts"]["automation_revision"] = 2
    holder = second["artifacts"][path[0]][path[1]]
    for key in path[2:-1]:
        holder = holder[key]
    holder[path[-1]] = str(holder[path[-1]]) + "X"
    return second


def test_a_change_of_any_field_of_a_row_of_the_files_the_symbols_or_the_relations_shows_the_case_it_leads_to() -> None:
    document, first, _ = _base()
    review = _review()  # names nothing: what is shown is what changed
    missed = []
    for where, path, cases in _sweep(first):
        second = _changed(first, path)
        rows = _render(document, first, second, review)
        if rows == render(second, DIGEST, document):  # the whole view: the code could not tell, or the field is no one's
            continue
        if not cases <= set(_cases(rows)):
            missed.append((where, sorted(cases - set(_cases(rows)))))
    assert not missed, missed


def test_two_symbols_that_swap_their_locators_show_their_cases_though_no_file_was_sent() -> None:
    document, first, second = _base()
    rows = second["artifacts"]["generated_symbols"]
    one, three = next(row for row in rows if row["symbol_id"] == "SYMBOL-001"), next(row for row in rows if row["symbol_id"] == "SYMBOL-003")
    one["locator"], three["locator"] = three["locator"], one["locator"]
    shown = _render(document, first, second, _review())
    assert {"TC-batch-a-001", "TC-batch-a-003"} <= set(_cases(shown))


def test_a_setup_that_goes_to_another_helper_shows_its_case_and_the_file_of_the_helper() -> None:
    document, first, second = _base()
    second["artifacts"]["generated_symbols"].append({"file_id": "FILE-4", "symbol_id": "SYMBOL-SETUP-4", "locator": {"kind": "python_module_function", "function_name": "prepare_four"}})
    row = next(item for item in second["artifacts"]["implementation_relations"] if item["kind"] == "setup")
    row.update(file_id="FILE-4", symbol_id="SYMBOL-SETUP-4")
    shown = _render(document, first, second, _review())
    assert "TC-batch-a-003" in _cases(shown) and "FILE-4" in _code(shown)


def test_a_file_whose_path_changed_and_whose_text_did_not_is_shown_whole_with_its_cases() -> None:
    document, first, second = _base()
    next(row for row in second["artifacts"]["generated_files"] if row["file_id"] == "FILE-3")["path"] = "tests/moved/test_3.py"
    shown = _render(document, first, second, _review())
    assert "FILE-3" in _code(shown) and "TC-batch-a-003" in _cases(shown)


def test_the_helper_file_of_a_shown_case_is_shown_whole_even_when_it_stands_among_the_tests() -> None:
    document, first, second = _base()
    _edit(second, "FILE-3", lambda text: text + "# corrected\n")  # the case 3 is shown; its helper stands in FILE-2, which did not change
    shown = _render(document, first, second, _review())
    assert "TC-batch-a-003" in _cases(shown) and {"FILE-2", "FILE-3"} <= set(_code(shown))


def test_a_new_file_that_no_row_leads_to_is_shown_whole_not_named_as_unchanged() -> None:
    document, first, second = _base()
    second["artifacts"]["generated_files"].append({"file_id": "FILE-6", "path": "tests/data6.py", "language": "python", "framework": "pytest", "content": "DATA = 1\n", "content_digest": "sha256:" + "6" * 64})
    shown = _render(document, first, second, _review())
    assert "FILE-6" in _code(shown) and "FILE-6" not in _text(shown, "таблицы").split("## не менялись с r1")[1].split("\n## ")[0]


def test_a_changed_symbol_that_no_row_leads_to_makes_the_view_whole() -> None:
    document, first, second = _base()
    second["artifacts"]["generated_symbols"].append({"file_id": "FILE-3", "symbol_id": "SYMBOL-LOOSE", "locator": {"kind": "python_module_function", "function_name": "loose"}})
    assert _render(document, first, second, _review()) == render(second, DIGEST, document)


def test_a_view_that_leaves_nothing_out_is_the_whole_view_without_the_legend() -> None:
    document, first, second = _base()
    for number in range(1, 5):
        _edit(second, f"FILE-{number}", lambda text: text + "# corrected\n")
    assert _render(document, first, second, _review()) == render(second, DIGEST, document)


def test_the_legend_stands_when_no_file_is_left_but_a_case_stayed() -> None:
    document, first, second = _base()
    for number in (2, 3, 4):
        _edit(second, f"FILE-{number}", lambda text: text + "# test_1\n")  # FILE-2 names the method of FILE-1, which stays: it is shown whole, no file is left, the case 1 stays
    rows = _render(document, first, second, _review())
    assert _cases(rows) == ["TC-batch-a-002", "TC-batch-a-003", "TC-batch-a-004"] and "FILE-1" in _code(rows) and LEGEND in _text(rows, "таблицы")


def test_a_file_that_no_row_leads_to_and_that_moved_is_shown_though_its_text_stayed() -> None:
    document, first, _ = _base()
    for answer in (first,):
        answer["artifacts"]["generated_files"].append({"file_id": "FILE-6", "path": "tests/data6.py", "language": "python", "framework": "pytest", "content": "DATA = 1\n", "content_digest": "sha256:" + "6" * 64})
    second = copy.deepcopy(first)
    second["artifacts"]["automation_revision"] = 2
    next(row for row in second["artifacts"]["generated_files"] if row["file_id"] == "FILE-6")["path"] = "tests/moved6.py"
    assert "FILE-6" in _code(_render(document, first, second, _review()))


def test_a_file_that_is_a_conftest_now_makes_the_view_whole_though_its_text_stayed() -> None:
    document, first, second = _base()
    next(row for row in second["artifacts"]["generated_files"] if row["file_id"] == "FILE-3")["path"] = "tests/conftest.py"
    assert _render(document, first, second, _review()) == render(second, DIGEST, document)


def test_an_unchanged_file_with_no_test_in_it_is_shown_whole_though_the_case_that_calls_it_stayed() -> None:
    document = shaped_document(*({"steps": [2, 1], "setups": 1 if number == 1 else 0} for number in range(1, 5)))
    helper = {("TC-batch-a-001", document["test_cases"][0]["setup"][0]["setup_id"]): ("FILE-5", "SYMBOL-SETUP-5")}
    first = generated(document, {**FILES, "FILE-5": "def prepare():\n    return 1\n"}, METHODS, extra_symbols=(("FILE-5", "SYMBOL-SETUP-5", "prepare"),))
    first["artifacts"]["implementation_relations"] = full_rows(document, METHODS, helper)
    second = copy.deepcopy(first)
    second["artifacts"]["automation_revision"] = 2
    _edit(second, "FILE-3", lambda text: text + "# corrected\n")
    shown = _render(document, first, second, _review())
    assert _cases(shown) == ["TC-batch-a-003"] and _code(shown) == ["FILE-3", "FILE-5"]


@pytest.mark.parametrize("name", ["conftest.py", "__init__.py"])
def test_a_changed_shared_file_makes_the_view_whole(name: str) -> None:
    document, first, second = _base()
    for answer in (first, second):
        next(row for row in answer["artifacts"]["generated_files"] if row["file_id"] == "FILE-1")["path"] = f"tests/{name}"
    _edit(second, "FILE-1", lambda text: text + "# corrected\n")
    assert _render(document, first, second, _review()) == render(second, DIGEST, document)


# ---- the legend ------------------------------------------------------------------------------------------------------------------------------

def test_the_legend_says_that_the_pairs_are_those_of_the_table_of_symbols_and_where_the_first_review_found_nothing() -> None:
    document, first, second = _base()
    _edit(second, "FILE-3", lambda text: text + "# corrected\n")
    assert LEGEND in _text(_render(document, first, second, _review()), "таблицы")


def test_the_pairs_taken_from_the_table_of_symbols_of_the_view_are_the_pairs_the_review_must_list() -> None:
    from tests.helpers_mode_b import review as make_review
    from tools.automation_validation import review_binding_rows

    document, first, second = _base()
    _edit(second, "FILE-3", lambda text: text + "# corrected\n")
    body = second["artifacts"]
    body["predecessor_automation_sha256"] = body["correction_review_sha256"] = "sha256:" + "1" * 64
    tables = _text(_render(document, first, second, _review()), "таблицы")
    section = tables.split("## символы\n")[1].split("\n## ")[0]
    from_symbols = [{"file_id": line.split()[1], "symbol_id": line.split()[0]} for line in section.splitlines() if line.strip()]
    heads = dict.fromkeys((line.split()[1], line.split()[0]) for line in tables.split("## связи\n")[1].splitlines() if re.match(r"^SYMBOL-\S+ FILE-", line))
    from_relations = [{"file_id": file_id, "symbol_id": symbol_id} for file_id, symbol_id in heads]
    answer = make_review(document, second, {"reviewer_invocation_id": "r", "generator_invocation_id": "g"}, "ПРИНЯТО", session_id="s")
    for pairs, ok in ((from_symbols, True), (from_relations, False)):  # the second list is what a reader of the relations alone gets: 72 pairs of 255 on the recorded run
        answer["artifacts"]["autotest_review"]["reviewed_symbol_pairs"] = pairs
        codes = {row["code"] for row in review_binding_rows(answer, second, document, None)}
        assert ("AUTOTEST_REVIEW_COVERAGE" not in codes) is ok, (ok, len(pairs), codes)


def test_the_fix_of_the_coverage_refusal_names_the_table_of_symbols() -> None:
    from tools.fixes import FIXES

    text = FIXES["AUTOTEST_REVIEW_COVERAGE"]
    assert "таблицы «символы»" in text and "у которой есть строка" not in text
