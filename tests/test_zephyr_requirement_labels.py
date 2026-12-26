"""The numbers the team's document gives the requirements of a case are in the ``Labels`` of the Zephyr CSV (v7), in the sets whose receipt says ``setup_shown``."""
from __future__ import annotations

import copy
import csv
import io
from typing import Any

import pytest

from tests.test_requirement_traceability import canonical_fixture
from tools.case_projections import render_zephyr_csv_validated

V6, V7 = "zephyr-scale-step-row-24-v6", "zephyr-scale-step-row-24-v7"


def _document(*texts: str, labels: tuple[str, ...] = (), technique: str | None = None) -> dict[str, Any]:
    """One case that traces to the two source requirements of the fixture, in their order; *texts* are their lines."""
    document = copy.deepcopy(canonical_fixture())
    for row, text in zip(document["source_requirements"], texts):
        row["text"] = text
    case = document["test_cases"][0]
    case["management"]["labels"] = list(labels)
    if technique:
        case["technique"] = technique
    return document


def _labels(document: dict[str, Any], profile: str = V7, shown: bool = True) -> str:
    data = render_zephyr_csv_validated(document, profile, None, setup_shown=shown).payload.decode("utf-8-sig")
    return next(csv.DictReader(io.StringIO(data, newline="")))["Labels"]


def test_every_number_of_the_case_is_a_label() -> None:
    assert _labels(_document("REQ-7. Вход", "FR-3.1 Выход")) == "REQ-7, FR-3.1"


def test_the_numbers_stand_before_the_word_of_the_technique() -> None:
    assert _labels(_document("REQ-1 a", "REQ-2 b", labels=("smoke",), technique="BVA")) == "smoke, REQ-1, REQ-2, граничные-значения"


def test_one_number_of_two_requirements_stands_once() -> None:
    assert _labels(_document("REQ-7 a", "REQ-7 b")) == "REQ-7"


def test_no_number_in_the_document_leaves_the_labels() -> None:
    assert _labels(_document("Вход по паролю", "Выход", labels=("smoke",))) == "smoke"


def test_no_more_than_five_numbers() -> None:
    document = _document("REQ-1 a", "REQ-2 b")
    rows, links = document["source_requirements"], document["source_to_canonical_mappings"]
    for number in range(3, 8):
        rows.append({**rows[0], "source_requirement_id": f"SREQ-x-{number}", "display_order": number, "text": f"REQ-{number} x"})
        links.append({"source_requirement_id": f"SREQ-x-{number}", "canonical_requirement_ids": links[0]["canonical_requirement_ids"]})
    assert _labels(document).split(", ") == ["REQ-1", "REQ-3", "REQ-4", "REQ-5", "REQ-6"]


def test_a_number_the_password_rule_hides_is_no_label(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import cases_import

    monkeypatch.setattr(cases_import, "hide_text", lambda text: "<пароль>" if text == "REQ-1" else text)
    assert _labels(_document("REQ-1 a", "REQ-2 b")) == "REQ-2"


def test_the_numbers_of_an_earlier_file_give_way_to_those_of_today() -> None:
    document = _document("REQ-1 a", "REQ-2 b", labels=("smoke", "REQ-5", "OTHER-9"))
    rows = document["source_requirements"]
    rows.append({**rows[0], "source_requirement_id": "SREQ-x", "display_order": 3, "text": "REQ-5 another"})
    document["source_to_canonical_mappings"].append({"source_requirement_id": "SREQ-x", "canonical_requirement_ids": []})
    assert _labels(document) == "smoke, OTHER-9, REQ-1, REQ-2"


def test_a_csv_read_back_keeps_its_labels() -> None:
    from tools.cases_import import parse_zephyr_csv

    document = _document("REQ-1 a", "REQ-2 b", labels=("smoke",), technique="EP")
    first = render_zephyr_csv_validated(document, V7, None, setup_shown=True).payload
    document["test_cases"][0]["management"]["labels"] = parse_zephyr_csv(first)[0]["management"]["labels"]
    assert render_zephyr_csv_validated(document, V7, None, setup_shown=True).payload == first


def test_a_case_with_a_key_keeps_its_labels() -> None:
    document = _document("REQ-1 a", "REQ-2 b", labels=("REQ-9",))
    document["test_cases"][0]["management"]["external_keys"] = {"zephyr_scale": "PC-T1"}
    assert _labels(document) == "REQ-9"


@pytest.mark.parametrize(("profile", "shown"), [(V7, False), (V6, True)], ids=["a set without the mark", "v6"])
def test_the_older_sets_keep_their_column(profile: str, shown: bool) -> None:
    assert _labels(_document("REQ-1 a", "REQ-2 b", labels=("REQ-1",)), profile, shown) == "REQ-1"


def test_the_new_only_file_has_the_numbers() -> None:
    from tools.carry import new_only_csv

    data = new_only_csv(_document("REQ-1 a", "REQ-2 b"), ["TC-batch-a-001"], V7, None, True)
    assert next(csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline="")))["Labels"] == "REQ-1, REQ-2"


def test_the_file_by_the_template_has_the_numbers() -> None:
    from tools.publish_test_case_bundle import build_bundle
    from tools.zephyr_template_export import Template, build_import_csv

    document = _document("REQ-1 a", "REQ-2 b")
    bundle = build_bundle(document, V7, setup_shown=True)
    data = build_import_csv(bundle.csv_bytes, document, Template(path="t.csv", digest="", header=["Name", "Labels"], values={"Labels": "из шаблона"}, delimiter=","),
                            automated_case_ids=set())
    assert next(csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline="")))["Labels"] == "REQ-1, REQ-2"
