"""v0.11: the own number of a case in its data is not a difference of its group — the group is one section with ``<номер строки>``
in place of the number; a set published by an earlier build keeps its rule, so its numbers «ТК-n» do not move."""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest

from tests.helpers_canon import document_codes, grouped, variant_rows
from tools.case_projections import (LINES_COUNTED, PRINTED_NOW, _render_html_preview_validated, _render_markdown_validated, _render_zephyr_csv_validated,
                                    render_html_preview_validated, render_markdown_validated, section_labels, shown_groups)

NEW = {"setup_shown": 2}  # the mark of a set built by the rule of this version
PROFILE = "zephyr-scale-step-row-24-v7"
NUMBERS = ("921", "922", "923")  # the example has cases of its own with the low numbers


def _document(said: str = "u{n}<метка прогона>@example.com", ids: tuple[str, ...] = NUMBERS) -> dict[str, Any]:
    """The group of the example whose cases send, beside the name, data that holds the number of the case."""
    document = grouped()
    for case, number in zip(document["test_cases"], ids):
        case["case_id"] = f"TC-B1-{number}"
        step = case["steps"][1]
        step["test_data"] = "email: " + said.format(n=number[-3:])
        step["inputs"][2]["source"]["value"] = {"email": said.format(n=number[-3:])}
    return document


def _md(document: dict[str, Any], extras: dict[str, Any] | None = NEW) -> str:
    return render_markdown_validated(document, PROFILE, extras).payload.decode("utf-8")


def test_the_group_of_cases_that_differ_by_their_number_is_one_section() -> None:
    document = _document()
    assert document_codes(document) == []
    assert shown_groups(document) == [] and len(shown_groups(document, 2)) == 1
    assert len(set(section_labels(document).values())) == len(document["test_cases"])
    assert [section_labels(document, 2)[f"TC-B1-{number}"] for number in NUMBERS] == [1, 1, 1]


def test_the_table_gives_the_number_of_each_row_and_one_phrase() -> None:
    text = _md(_document())
    assert [[cell.strip() for cell in row.split("|")[1:3]] for row in variant_rows(text)] == [[str(place), number] for place, number in enumerate(NUMBERS, 1)]
    assert "| № | Номер строки |" in text
    section = text.split("## ТК-1.")[1].split("\n---\n")[0]
    assert "u<номер строки>" in section and not re.search(r"u92\d", section)
    assert section.count("подставьте номер из столбца „Номер строки“ своей строки") == 1


def test_the_number_of_a_variant_is_the_one_select_reads() -> None:
    from tools.pult import case_labels

    document = _document()
    labels = case_labels(document, section_labels(document, 2))
    for row in variant_rows(_md(document)):
        place, number = (cell.strip() for cell in row.split("|")[1:3])
        assert labels[f"TC-B1-{number}"] == f"ТК-1 (вариант {place})"


def test_the_page_says_the_same() -> None:
    page = render_html_preview_validated(_document(), PROFILE, NEW).payload.decode("utf-8")
    assert "u&lt;номер строки&gt;" in page and "<td>1</td><td>921</td>" in page and "<td>3</td><td>923</td>" in page and "u922" not in page


def test_a_group_folded_before_keeps_its_bytes() -> None:
    document = grouped()
    assert _md(document) == _md(document, {"setup_shown": True})
    page = lambda extras: render_html_preview_validated(document, PROFILE, extras).payload
    assert page(NEW) == page({"setup_shown": True})


@pytest.mark.parametrize("said", ["+7 {n}", "0.{n}", "({n}) 555", "{n}", "{n} символ"])
def test_a_number_not_glued_to_a_word_is_a_value(said: str) -> None:
    assert shown_groups(_document(said), 2) == []


@pytest.mark.parametrize("said", ["u{n}@x.ru", "read-{n}-x", "«Read {n}»", "<метка прогона>-{n}", "<метка прогона>{n}"])
def test_a_number_glued_to_a_word_or_the_mark_of_the_run_is_the_case_number(said: str) -> None:
    assert len(shown_groups(_document(said), 2)) == 1


def _tagged(ids: tuple[str, ...] = ("012", "013", "014")) -> dict[str, Any]:
    """The group whose data names the folder of each case by the run mark and the number of the case without its zeros, as the model writes it (live run r19, 27.12)."""
    document = grouped()
    for case, number in zip(document["test_cases"], ids):
        case["case_id"] = f"TC-B1-{number}"
        case["steps"][2]["test_data"] += f"\nПапка проекта: osx-<метка прогона>-{int(number)}"
    return document


def test_the_number_after_the_run_mark_is_the_row_number_and_no_value_of_the_group() -> None:
    document, extras = _tagged(), {"setup_shown": PRINTED_NOW}
    text = _md(document, extras)
    section = text.split("## ТК-1.")[1].split("\n---\n")[0]
    rows = variant_rows(text)
    assert "Папка проекта: osx-<метка прогона>-<номер строки>" in section, section
    assert not any("Папка проекта" in row for row in rows), rows
    assert [row.split("|")[2].strip() for row in rows] == ["12", "13", "14"], rows
    page = render_html_preview_validated(document, PROFILE, extras).payload.decode("utf-8")
    assert "osx-&lt;метка прогона&gt;-&lt;номер строки&gt;" in page and "<td>1</td><td>12</td>" in page
    assert "Папка проекта" not in page.split("Варианты данных")[1].split("</table>")[0]


@pytest.mark.parametrize("made", [grouped, _document, lambda: _document("{n}"), lambda: _document("<метка прогона>-7")],
                         ids=["no number", "a number glued to a word", "a number that is a value", "another number after the mark"])
def test_a_group_with_no_own_number_after_the_run_mark_is_shown_as_before(made) -> None:
    document = made()
    assert shown_groups(document, PRINTED_NOW) == shown_groups(document, LINES_COUNTED)


def test_a_set_published_before_keeps_the_number_after_the_run_mark_in_its_table() -> None:
    rows = variant_rows(_md(_tagged(), {"setup_shown": LINES_COUNTED}))
    assert all("Папка проекта: osx-<метка прогона>-" in row for row in rows), rows


def test_two_cases_of_one_number_are_not_folded() -> None:
    document = _document()
    document["test_cases"][1]["case_id"] = "TC-B2-921"
    for key, value in (("test_data", "email: u921<метка прогона>@example.com"),):
        document["test_cases"][1]["steps"][1][key] = value
    assert shown_groups(document, 2) == []


def _fragment(real: Any) -> Any:
    def made(plan: dict, context: dict, index: int) -> dict:
        from tests.helpers_canon import refresh_digest

        fragment = real(plan, context, index)
        if index:
            return fragment
        base, ns = fragment["test_cases"][0], fragment["namespace"]
        fragment["requirements"][0]["design"] = {"parameters": [{"id": "P-len", "name": "длина имени", "valid": [{"id": f"C-len-{i}"} for i in range(3)], "invalid": []}]}
        text = {"kind": "json", "type": "string"}
        fragment["operation_capabilities"].append({"capability_id": f"CAP-{ns}-api", "adapter": "native", "action": "register", "provenance": ["source:cap"],
                                                   "results": [{"name": "code", "semantic_type": {"kind": "json", "type": "integer"}}],
                                                   "arguments": [{"name": name, "semantic_type": text, "required": True} for name in ("email", "name")]})
        cases = []
        for i, (number, name) in enumerate(zip(NUMBERS, ("abc", "abcdefghij", "abcdefghijklmnopqrst"))):
            case = copy.deepcopy(base)
            case.update(case_id=f"TC-{ns}-{number}", title=f"Регистрация: имя из {len(name)} знаков", param_group="PG-len",
                        design_refs=[{"parameter": "P-len", "class": f"C-len-{i}", "value": str(len(name))}])
            email = f"u{number}<метка прогона>@example.com"
            step = case["steps"][0]
            step.update(step_id=f"STEP-{ns}-{number}", action="Зарегистрировать пользователя", test_data=f"name: {name}; email: {email}", manual_only=False,
                        manual_reason=None, operation={"kind": "project_action", "capability_id": f"CAP-{ns}-api"},
                        inputs=[{"input_id": f"INPUT-{ns}-{number}-{n}", "display_order": n, "semantic_type": text, "source": {"kind": "literal", "value": value},
                                 "target": {"location": "arg", "name": key, "sensitive": False}} for n, (key, value) in enumerate((("email", email), ("name", name)), 1)])
            step["expectations"][0].update(expectation_id=f"EXP-{ns}-{number}", text="Пользователь создан",
                                           assertions=[{"assertion_id": f"ASSERT-{ns}-{number}", "display_order": 1, "operator": "equals",
                                                        "actual": {"kind": "project_result", "name": "code"}, "expected": {"kind": "literal", "value": 1}}])
            cases.append(case)
        fragment["test_cases"] = cases
        refresh_digest(fragment)
        return fragment

    return made


def _run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    """``(the run, its accepted set, the numbers of the headings of its .md)`` of a run whose cases send their own number."""
    import tests.helpers_canon as canon
    from tests.helpers_review import canary_answer, open_with_canaries, submit_review
    from tests.helpers_run import build_generated_run

    header = canon.batch_header
    monkeypatch.setattr(canon, "batch_fragment", _fragment(canon.batch_fragment))
    monkeypatch.setattr(canon, "batch_header", lambda: {**header(), "schema_version": "1.1.0"})
    run = build_generated_run(tmp_path)
    open_with_canaries(run, monkeypatch)
    submit_review(run, canary_answer(run))
    published = run["run_root"] / "published"
    headings = re.findall(r"^## ТК-(\d+)\.", (published / "TCDOC-pilot.r1.md").read_text(encoding="utf-8"), re.M)
    return run, json.loads((published / "TCDOC-pilot.r1.json").read_bytes()), headings


def test_a_run_of_the_former_rule_keeps_the_numbers_of_its_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import orchestrate_test_case_revision as revision

    with monkeypatch.context() as former:
        former.setattr(revision, "PRINTED_NOW", True)  # the mark of the builds before this rule
        run, document, headings = _run(tmp_path, former)
    assert revision.run_shown(run["run_root"], run["attempt_id"], document) is True
    assert [str(number) for number in revision.shown_numbers(run["run_root"], run["attempt_id"], document).values()] == headings == ["1", "2", "3", "4"]
    assert section_labels(document, 2)["TC-B2-refund"] == 2  # by the rule of today the numbers of these files would move


def test_a_new_run_folds_and_numbers_its_files_by_the_new_rule(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.orchestrate_test_case_revision import PRINTED_NOW, run_shown, shown_numbers

    run, document, headings = _run(tmp_path, monkeypatch)
    assert run_shown(run["run_root"], run["attempt_id"], document) == PRINTED_NOW
    assert list(shown_numbers(run["run_root"], run["attempt_id"], document).values()) == [1, 1, 1, 2] and headings == ["1", "2"]


def _with_preconditions(said: str) -> dict[str, Any]:
    """The group whose cases each add a precondition: *said* with the number of the case (``{n}``) and its place (``{place}``)."""
    document = _document()
    for place, (case, number) in enumerate(zip(document["test_cases"], NUMBERS), 1):
        case["preconditions"] = [*case["preconditions"], said.format(n=number, place=place)]
    return document


def test_the_own_number_of_a_case_in_a_precondition_is_no_difference_of_its_group() -> None:
    document = _with_preconditions("Зарегистрирован пользователь user{n}.")
    assert document_codes(document) == []
    section = _md(document).split("## ТК-1.")[1].split("\n---\n")[0]
    assert "user<номер строки>" in section and not re.search(r"user92\d", section)


def test_another_number_in_a_precondition_is_still_a_difference_of_the_group() -> None:
    document = _with_preconditions("Зарегистрирован пользователь user{n}, заказов у него: {place}.")
    found = f"/test_cases/1/preconditions/{len(grouped()['test_cases'][1]['preconditions'])}"
    assert (found, "SEMANTIC_PARAM_GROUP_MISMATCH") in document_codes(document)


def test_one_precondition_for_all_that_names_the_number_of_one_case_stays_one() -> None:
    assert document_codes(_with_preconditions(f"Есть пользователь user{NUMBERS[0]}.")) == []

_SERVICE_MARK = re.compile(r"[\ue000-\uf8ff]|%EE%8[0-9A-F]%[0-9A-F]{2}|\\ue[0-9a-f]{3}", re.IGNORECASE)  # as it is, in an address, or escaped


def _sent_in_the_address() -> dict[str, Any]:
    """The group whose cases say their own number everywhere a case has words, and send it in the path and the query of a request."""
    document = _document()
    for case, number in zip(document["test_cases"], NUMBERS):
        case["title"], case["objective"] = f"{case['title']} u{number}", f"{case['objective']} u{number}"
        case["preconditions"] = [*case["preconditions"], f"Есть пользователь u{number}."]
        step = case["steps"][1]
        step["operation"] = {"kind": "http", "method": "GET", "path": "/owners/{owner}", "binding_profile": "http-binding-v1",
                             "base_url_source": {"kind": "environment", "name": "BASE_URL", "provenance": ["README"]}}
        step["action"] = "Отправить запрос."
        step["inputs"] = [{"input_id": f"INPUT-{position}", "display_order": position, "semantic_type": {"kind": "json", "type": "string"},
                           "target": {"location": location, "name": name, "sensitive": False}, "source": {"kind": "literal", "value": value}}
                          for position, (location, name, value) in enumerate([("path", "owner", f"u{number}a"), ("query", "author", f"u{number} b")], 1)]
        for expectation in step["expectations"]:
            expectation["text"], expectation["assertions"] = f"{expectation['text']} u{number}", []
    return document


def _files(mark: int) -> dict[str, str]:
    document, extras = _sent_in_the_address(), {"setup_shown": mark}  # the renderers alone: the fixture is no whole canonical document
    return {"md": _render_markdown_validated(document, PROFILE, extras).payload.decode("utf-8"),
            "html": _render_html_preview_validated(document, PROFILE, extras).payload.decode("utf-8"),
            "csv": _render_zephyr_csv_validated(document, PROFILE, None, setup_shown=mark).payload.decode("utf-8-sig")}


def test_no_service_mark_reaches_a_person_in_any_file() -> None:  # № 194: «author=u%EE%80%82a» in the address of a request
    files = _files(PRINTED_NOW)
    assert {name: _SERVICE_MARK.findall(text)[:3] for name, text in files.items()} == {name: [] for name in files}
    assert "GET /owners/u<номер строки>a?author=u<номер строки>%20b" in files["md"]
    assert "GET /owners/u&lt;номер строки&gt;a?author=u&lt;номер строки&gt;%20b" in files["html"]


def test_the_page_of_a_set_published_before_keeps_its_bytes() -> None:
    assert "/owners/u%EE%80%82a?author=u%EE%80%82%20b" in _files(LINES_COUNTED)["html"]  # the receipt of that set holds them

