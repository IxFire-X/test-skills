"""FaT-PT (step 1): a parameter group in the canonical — one case per variant stays, the group is only shown together."""
from __future__ import annotations

import copy
import json

import pytest

from tests.helpers_canon import EXAMPLE, NAMES, grouped, document_codes as _codes, variant_rows as _variant_rows
from tools.canonical_document import _design_variants, param_groups, validate_canonical_document
from tools.fixes import FIXES, fix_for
from tools.review_view import render
from tools.case_projections import (DEFAULT_PROFILE as PROFILE, LINES_COUNTED, PRINTED_NOW, render_html_preview, render_html_preview_validated, render_markdown, render_markdown_validated,
                                    render_zephyr_csv)


# --- the canonical ------------------------------------------------------------------------------

def test_a_group_whose_cases_differ_only_in_values_is_valid() -> None:
    assert _codes(grouped()) == []


def test_the_old_canonical_without_groups_stays_valid_in_both_versions() -> None:
    document = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    assert document["schema_version"] == "1.0.0" and validate_canonical_document(document) == []
    document["schema_version"] = "1.1.0"
    assert validate_canonical_document(document) == []


def test_a_group_needs_canonical_1_1_0() -> None:
    codes = _codes(grouped(version="1.0.0"))
    assert codes and all(path.startswith("/schema_version") or path == "" for path, _ in codes), codes


def _step_output_check(document: dict) -> None:
    """Every case of the group checks the count of its own first step at its last step (actual is a step output)."""
    for case in document["test_cases"][:3]:
        step = case["steps"][-1]
        assertion = step["expectations"][0]["assertions"][0]
        assertion["actual"] = {"kind": "step_output", "step_id": case["steps"][0]["step_id"], "output_id": "count"}


def test_a_group_whose_check_reads_an_earlier_step_of_its_own_case_is_valid() -> None:
    document = grouped()
    _step_output_check(document)
    assert _codes(document) == []
    document["test_cases"][1]["steps"][-1]["expectations"][0]["assertions"][0]["actual"]["step_id"] = document["test_cases"][1]["steps"][1]["step_id"]
    assert any(code == "SEMANTIC_PARAM_GROUP_MISMATCH" and "/actual/step_id" in path for path, code in _codes(document))


def test_a_group_with_an_exists_check_has_no_expected_and_is_compared() -> None:
    document = grouped()
    for case in document["test_cases"][:3]:
        assertion = case["steps"][-1]["expectations"][0]["assertions"][0]
        assertion["operator"] = "exists"
        del assertion["expected"]
    assert _codes(document) == []
    document["test_cases"][2]["steps"][-1]["expectations"][0]["assertions"][0]["operator"] = "not_exists"
    assert any(code == "SEMANTIC_PARAM_GROUP_MISMATCH" and path.endswith("/operator") for path, code in _codes(document))


def test_a_group_of_one_case_is_refused() -> None:
    assert ("/test_cases/0/param_group", "SEMANTIC_PARAM_GROUP_SINGLE") in _codes(grouped(NAMES[:1]))


def _set(document: dict, case_index: int, path: tuple, value) -> None:
    target = document["test_cases"][case_index]
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value


@pytest.mark.parametrize(("path", "value"), [
    (("preconditions",), ["Другое предусловие для варианта."]),
    (("priority",), "LOW"),
    (("categories",), ["negative"]),
    (("requirement_ids",), ["CREQ-B1-001"]),
    (("steps", 1, "operation", "capability_id"), "CAP-B1-owners_state"),
    (("steps", 2, "inputs", 0, "target", "name"), "verb"),
    (("steps", 2, "expectations", 0, "assertions", 0, "operator"), "not_equals"),
    (("technique",), "EP"),
])
def test_a_group_whose_cases_differ_beyond_values_is_refused_at_the_first_difference(path: tuple, value) -> None:
    document = grouped()
    _set(document, 1, path, value)
    codes = _codes(document)
    assert any(code == "SEMANTIC_PARAM_GROUP_MISMATCH" and found.startswith("/test_cases/1/" + "/".join(map(str, path)))
               for found, code in codes), codes


PATTERNS = ("^owners/Anna", "^owners/(Boris|Borya)$", "^owners/Vera")


def _with_patterns(document: dict) -> None:
    """Every case of the group checks the name of the view at its second step by a pattern of its own."""
    for case, pattern in zip(document["test_cases"], PATTERNS):
        assertion = case["steps"][1]["expectations"][0]["assertions"][0]
        assertion.update(operator="matches", expected={"kind": "regex", "dialect": "portable-regex-v1", "pattern": pattern})


def test_the_patterns_of_a_group_are_values_of_its_variants() -> None:
    document = grouped()
    _with_patterns(document)
    assert _codes(document) == []


@pytest.mark.parametrize(("path", "value"), [
    (("actual", "name"), "formFields"),
    (("operator",), "contains"),
])
def test_a_group_with_patterns_is_still_refused_where_its_check_differs(path: tuple, value: str) -> None:
    document = grouped()
    _with_patterns(document)
    where = ("steps", 1, "expectations", 0, "assertions", 0, *path)
    _set(document, 1, where, value)
    assert any(code == "SEMANTIC_PARAM_GROUP_MISMATCH" and found == "/test_cases/1/" + "/".join(map(str, where)) for found, code in _codes(document)), _codes(document)


def _imported(document: dict, *, keys: tuple[str, ...] = ("PC-T1", "PC-T2")) -> None:
    for case, key in zip(document["test_cases"], keys):
        case["management"]["external_keys"] = {"zephyr_scale": key}


def test_imported_cases_of_a_group_keep_their_own_key_priority_and_preconditions() -> None:
    document = grouped()
    _imported(document)
    document["test_cases"][1].update(priority="LOW", preconditions=["Предусловие из CSV другого варианта."])
    document["test_cases"][1]["management"]["labels"] = ["из-csv"]
    assert _codes(document) == []


def test_imported_cases_of_a_group_are_still_compared_by_their_steps() -> None:
    document = grouped()
    _imported(document)
    _set(document, 1, ("steps", 1, "operation", "capability_id"), "CAP-B1-owners_state")
    assert any(code == "SEMANTIC_PARAM_GROUP_MISMATCH" for _path, code in _codes(document))


def test_the_fix_of_the_group_refusal_names_the_fields_an_imported_case_keeps() -> None:
    assert "management" in FIXES["SEMANTIC_PARAM_GROUP_MISMATCH"]


def test_a_group_with_a_missing_step_is_refused() -> None:
    document = grouped()
    document["test_cases"][2]["steps"].pop()
    assert any(code == "SEMANTIC_PARAM_GROUP_MISMATCH" and path.startswith("/test_cases/2/steps") for path, code in _codes(document))


@pytest.mark.parametrize("edit", ["two parameters vary", "a variant twice", "an undeclared parameter", "no reference"])
def test_a_group_must_vary_exactly_one_declared_design_parameter(edit: str) -> None:
    document = grouped()
    refs = document["test_cases"][1]["design_refs"]
    if edit == "two parameters vary":
        refs[1]["class"] = "C-phone-bad"
    elif edit == "a variant twice":
        refs[0] = dict(document["test_cases"][0]["design_refs"][0])
    elif edit == "an undeclared parameter":
        for case in document["test_cases"][:3]:
            for ref in case["design_refs"]:
                if ref["parameter"] == "P-first":
                    ref["parameter"] = "P-unknown"
    else:
        document["test_cases"][1]["design_refs"] = []
    assert any(code == "SEMANTIC_PARAM_GROUP_PARAMETER" for _, code in _codes(document)), _codes(document)


def test_the_group_parameter_is_the_one_whose_variants_differ() -> None:
    groups = param_groups(grouped())
    assert [(group["group_id"], group["parameter"]["id"], [case["case_id"] for case in group["cases"]]) for group in groups] == [
        ("PG-first-name", "P-first", ["TC-B1-001", "TC-B1-001-V1", "TC-B1-001-V2"])]
    assert param_groups(json.loads(EXAMPLE.read_text(encoding="utf-8"))) == []


# --- projections --------------------------------------------------------------------------------


def test_html_shows_a_group_once_with_a_parameter_and_a_row_per_case() -> None:
    plain = render_html_preview(json.loads(EXAMPLE.read_text(encoding="utf-8"))).payload.decode("utf-8")
    page = render_html_preview(grouped()).payload.decode("utf-8")
    assert page.count("<section>") == plain.count("<section>")
    assert "<code>&lt;имя&gt;</code>" in page and "PG-first-name" not in page
    table = page[page.index("Варианты данных"):]
    table = table[:table.index("</table>")]
    for name in NAMES:
        assert name in table
    assert "TC-B1" not in table, "the table of the variants carries no internal ID"
    assert "<th>Вариант</th>" not in table, "the same title in every row is not repeated"


def test_markdown_shows_a_group_once_with_a_parameter_and_a_row_per_case() -> None:
    plain = render_markdown(json.loads(EXAMPLE.read_text(encoding="utf-8"))).payload.decode("utf-8")
    document = grouped()
    document["test_cases"][1]["title"] += " (Boris)"
    document["test_cases"][1]["steps"][4]["expectations"][0]["text"] = "Количество владельцев изменилось на 2."
    text = render_markdown(document).payload.decode("utf-8")
    assert text.count("\n## ТК-") == plain.count("\n## ТК-")
    assert "<имя>" in text and "PG-first-name" not in text and "TC-B1" not in text.split("**Варианты данных**")[1]
    rows = _variant_rows(text)
    assert len(rows) == 3 and all(name in row for row, name in zip(rows, NAMES))
    assert "(Boris)" in rows[1], "a title that differs is shown in its row"
    assert "| Ожидаемый результат |" in text and "| 2 | Boris | 2 |" in rows[1] and "| 1 | Anna | 1 |" in rows[0]


def test_an_empty_or_blank_value_of_a_group_is_shown_in_quotes_in_the_published_set_and_the_reviewer_view() -> None:
    document = grouped(("Anna", "", "   "))
    rows = _variant_rows(render_markdown(document).payload.decode("utf-8"))
    assert '| 2 | "" |' in rows[1] and '| 3 | "   " |' in rows[2]
    page = render_html_preview(document).payload.decode("utf-8")
    assert "<td>&quot;&quot;</td>" in page and "<td>&quot;   &quot;</td>" in page
    view = render(document).decode("utf-8")
    assert '| 2 | "" |' in view and '| 3 | "   " |' in view


def test_a_variant_that_puts_nothing_in_the_slot_says_so() -> None:  # № 169, № 170: «Inner{<…>}» with "" was read as «Inner{""}»
    document = grouped(("Anna", "", "   "))
    for extras, empty in ((None, '""'), ({"setup_shown": 2}, '""'), ({"setup_shown": 3}, "(пусто)")):  # a set built earlier keeps its bytes
        rows = _variant_rows(render_markdown_validated(document, PROFILE, extras).payload.decode("utf-8"))
        assert f"| 2 | {empty} |" in rows[1] and '| 3 | "   " |' in rows[2]
        page = render_html_preview_validated(document, PROFILE, extras).payload.decode("utf-8")
        assert f"<td>{empty.replace(chr(34), '&quot;')}</td>" in page


def test_patterns_that_differ_under_one_text_are_shown_in_the_table_of_the_variants() -> None:
    document = grouped()
    _with_patterns(document)
    rows = _variant_rows(render_markdown(document).payload.decode("utf-8"))
    assert [f"образец: {pattern.replace('|', chr(92) + '|')}" in row for row, pattern in zip(rows, PATTERNS)] == [True] * 3, rows
    page = render_html_preview(document).payload.decode("utf-8")
    table = page[page.index("Варианты данных"):]
    assert all(f"<td>образец: {pattern}</td>" in table[:table.index("</table>")] for pattern in PATTERNS), table[:1500]


def test_patterns_are_not_said_again_where_the_texts_already_tell_the_variants_apart() -> None:
    document = grouped()
    _with_patterns(document)
    for case, name in zip(document["test_cases"], NAMES):
        case["steps"][1]["expectations"][0]["text"] = f"Форма создания для {name}."
    assert "образец:" not in render_markdown(document).payload.decode("utf-8").split("**Варианты данных**")[1].split("\n---\n")[0]


def _expecting_the_value_sent() -> dict:
    """The group of the example whose expected result at its third step is the very value the case sends."""
    document = grouped()
    for case, name in zip(document["test_cases"], NAMES):
        case["steps"][2]["expectations"][0]["text"] = f"Сохранено имя {name}."
    return document


def test_an_expected_result_equal_to_the_value_sent_stands_in_the_table_of_the_variants() -> None:  # № 189: the step said «see the table», the table said «—»
    document, extras = _expecting_the_value_sent(), {"setup_shown": PRINTED_NOW}
    text = render_markdown_validated(document, PROFILE, extras).payload.decode("utf-8")
    assert "| Ожидаемый результат |" in text and [row.split("|")[3].strip() for row in _variant_rows(text)] == list(NAMES), _variant_rows(text)
    page = render_html_preview_validated(document, PROFILE, extras).payload.decode("utf-8")
    table = page[page.index("Варианты данных"):]
    assert all(f"<td>{name}</td><td>{name}</td>" in table[:table.index("</table>")] for name in NAMES), table[:1500]


def test_an_expected_result_one_for_all_the_variants_takes_no_column() -> None:
    document = grouped()
    for case in document["test_cases"][1:len(NAMES)]:
        for step, first in zip(case["steps"], document["test_cases"][0]["steps"]):
            for expectation, same in zip(step["expectations"], first["expectations"]):
                expectation["text"] = same["text"]
    text = render_markdown_validated(document, PROFILE, {"setup_shown": PRINTED_NOW}).payload.decode("utf-8")
    assert "| Ожидаемый результат |" not in text.split("**Варианты данных**")[1].split("\n---\n")[0]


def test_a_set_built_before_that_keeps_its_table_of_variants() -> None:
    text = render_markdown_validated(_expecting_the_value_sent(), PROFILE, {"setup_shown": LINES_COUNTED}).payload.decode("utf-8")
    assert "| Ожидаемый результат |" not in text.split("**Варианты данных**")[1].split("\n---\n")[0]


def test_the_zephyr_csv_keeps_one_case_per_variant() -> None:
    document = grouped()
    plain = copy.deepcopy(document)
    for case in plain["test_cases"]:
        case.pop("param_group", None)
    assert render_zephyr_csv(document).payload == render_zephyr_csv(plain).payload


def test_a_document_without_groups_renders_the_same_bytes() -> None:
    document = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    newer = dict(document, schema_version="1.1.0")
    assert render_html_preview(newer).payload == render_html_preview(document).payload
    assert render_markdown(newer).payload == render_markdown(document).payload


# --- the reviewer view (step 2) ------------------------------------------------------------------

def test_the_reviewer_view_shows_a_group_once_with_a_row_per_case() -> None:
    plain = render(json.loads(EXAMPLE.read_text(encoding="utf-8"))).decode("utf-8")
    view = render(grouped()).decode("utf-8")
    assert view.count("\n### ") == plain.count("\n### ")
    assert "reviewed_case_ids по порядку: TC-B1-001, TC-B1-001-V1, TC-B1-001-V2," in view
    block = view[view.index("### PG-first-name"):]
    block = block[:block.index("\n### ")]
    assert "TC-B1-001-V1" in block and "STEP-B1-001-03-V1" not in block, "the steps once, with the IDs of the first case"
    assert 'firstName="<имя>"' in block and '"firstName":"<имя>"' in block, "text and machine values slotted"
    rows = [line for line in block.splitlines() if line.startswith("| ") and "TC-B1-001" in line]
    assert len(rows) == 3 and all(name in row for row, name in zip(rows, NAMES))


def test_the_reviewer_view_of_a_group_is_smaller_and_without_groups_unchanged() -> None:
    document = grouped()
    plain = copy.deepcopy(document)
    for case in plain["test_cases"]:
        case.pop("param_group", None)
    assert len(render(document)) < len(render(plain))
    example = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    def without_digest(view: bytes) -> list[bytes]:  # the version is part of the document digest in the header
        return [line for line in view.splitlines() if b"document_sha256" not in line]

    assert without_digest(render(dict(example, schema_version="1.1.0"))) == without_digest(render(example))


def test_the_same_design_reference_with_its_keys_in_another_order_is_no_variant() -> None:
    one = {"design_refs": [{"parameter": "P-first", "class": "C-1", "value": "Anna"}]}
    other = {"design_refs": [{"value": "Anna", "class": "C-1", "parameter": "P-first"}]}
    assert _design_variants([one, other])[0] == []
    assert _design_variants([one, {"design_refs": [{"parameter": "P-first", "class": "C-2", "value": "Anna"}]}])[0] == ["P-first"]


def test_the_fix_of_the_parameter_refusal_says_where_the_design_goes() -> None:
    assert "каждого CREQ" in str(fix_for("SEMANTIC_PARAM_GROUP_PARAMETER"))
