"""C9: the technique of a case is in the ``Labels`` of the Zephyr CSV (profile v7), by code, one word per technique; v6 keeps its bytes."""
from __future__ import annotations

import copy
import csv
import inspect
import io
from pathlib import Path
from typing import Any

import pytest

from tests.test_requirement_traceability import canonical_fixture

V6, V7 = "zephyr-scale-step-row-24-v6", "zephyr-scale-step-row-24-v7"
WORDS = {"EP": "классы-эквивалентности", "BVA": "граничные-значения", "DT": "таблица-решений", "PAIRWISE": "попарное-тестирование"}


def _document(technique: str | None = None, labels: list[str] | None = None) -> dict[str, Any]:
    document = copy.deepcopy(canonical_fixture())
    case = document["test_cases"][0]
    if technique is not None:
        case["technique"] = technique
    case["management"]["labels"] = list(labels or [])
    return document


def _cells(data: bytes) -> dict[str, str]:
    """The first record of a CSV: column → cell."""
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline="")))
    return dict(zip(rows[0], rows[1]))


def _labels(document: dict[str, Any], profile: str = V7) -> str:
    from tools.case_projections import render_zephyr_csv

    return _cells(render_zephyr_csv(document, profile).payload)["Labels"]


@pytest.mark.parametrize("technique", sorted(WORDS))
def test_a_known_technique_is_a_label(technique: str) -> None:
    assert _labels(_document(technique)) == WORDS[technique]


@pytest.mark.parametrize("technique", ["OTHER", None])
def test_other_and_no_technique_get_no_label(technique: str | None) -> None:
    assert _labels(_document(technique)) == ""


def test_the_labels_of_the_case_stay_and_the_word_comes_last() -> None:
    assert _labels(_document("BVA", ["smoke", "регресс"])) == "smoke, регресс, граничные-значения"


@pytest.mark.parametrize("held", [["граничные-значения"], ["Граничные-Значения"]])
def test_the_word_of_the_same_technique_among_the_labels_is_not_doubled(held: list[str]) -> None:
    assert _labels(_document("BVA", ["smoke", *held])) == ", ".join(["smoke", *held])


@pytest.mark.parametrize(("held", "technique", "labels"), [
    (["граничные-значения"], "EP", "классы-эквивалентности"),  # a CSV of the package given back, the model named another technique: the word follows it
    (["smoke", "граничные-значения"], "EP", "smoke, классы-эквивалентности"),
    (["граничные-значения", "smoke"], "EP", "классы-эквивалентности, smoke"),  # in its place
    (["таблица-решений"], "BVA", "граничные-значения"),
    (["граничные-значения", "таблица-решений"], "EP", "классы-эквивалентности"),  # one technique to a case
    (["граничные-значения", "таблица-решений"], "BVA", "граничные-значения"),
], ids=["a word", "a word after a label", "a word before a label", "another word", "two words", "two words, one is the technique"])
def test_the_word_of_the_technique_of_a_case_without_a_key_is_the_word_of_the_technique_of_today(held: list[str], technique: str, labels: str) -> None:
    assert _labels(_document(technique, held)) == labels


@pytest.mark.parametrize("technique", ["OTHER", None])
def test_a_case_with_no_technique_today_keeps_the_word_it_has(technique: str | None) -> None:
    assert _labels(_document(technique, ["smoke", "граничные-значения"])) == "smoke, граничные-значения"


def test_every_word_is_one_word_without_a_space_or_a_comma() -> None:
    from tools.design_hints import TECHNIQUE_LABELS

    assert TECHNIQUE_LABELS == WORDS
    assert all(word.split() == [word] and "," not in word for word in TECHNIQUE_LABELS.values())


@pytest.mark.parametrize("held", [[], ["smoke"], ["граничные-значения"], ["smoke", "граничные-значения"]])
def test_a_case_with_a_key_of_zephyr_keeps_its_labels_as_they_are(held: list[str]) -> None:
    document = _document("BVA", held)
    document["test_cases"][0]["management"]["external_keys"] = {"zephyr_scale": "PC-T1"}
    assert _labels(document) == ", ".join(held)


def test_a_case_with_a_key_keeps_the_word_of_its_technique_whatever_the_model_says_now() -> None:
    document = _document("EP", ["граничные-значения"])
    document["test_cases"][0]["management"]["external_keys"] = {"zephyr_scale": "PC-T1"}
    assert _labels(document) == "граничные-значения"


def test_v7_is_the_default_profile() -> None:
    from tools.publish_test_case_bundle import build_bundle
    from tools.case_projections import DEFAULT_PROFILE, PUBLISHABLE_PROFILES

    assert DEFAULT_PROFILE == V7 and {V6, V7} <= PUBLISHABLE_PROFILES
    assert inspect.signature(build_bundle).parameters["csv_profile"].default == V7


def test_v6_does_not_carry_the_word() -> None:
    assert _labels(_document("EP"), V6) == ""


def test_without_a_setting_v7_differs_from_v6_in_the_labels_only() -> None:
    from tools.case_projections import render_zephyr_csv

    document = _document("EP", ["smoke"])
    old, new = (_cells(render_zephyr_csv(document, profile).payload) for profile in (V6, V7))
    assert {column for column in old if old[column] != new[column]} == {"Labels"}


def test_the_example_with_http_steps_differs_from_v6_in_the_labels_only() -> None:  # the request block of an HTTP step is in v7 as it is in v6
    import json

    from tools.case_projections import render_zephyr_csv

    document = json.loads((Path(__file__).resolve().parent.parent / "docs" / "examples" / "petclinic-owner-lifecycle" / "cases.json").read_text(encoding="utf-8"))
    for case in document["test_cases"]:
        case["technique"] = "EP"
    old, new = (list(csv.reader(io.StringIO(render_zephyr_csv(document, profile).payload.decode("utf-8-sig"), newline=""))) for profile in (V6, V7))
    labels = old[0].index("Labels")
    assert any("curl" in row[old[0].index("Test Script (Step-by-Step) - Test Data")] for row in new[1:])
    assert [row[:labels] + row[labels + 1:] for row in old] == [row[:labels] + row[labels + 1:] for row in new] and old != new


def test_a_v6_set_still_verifies_after_the_default_moved(tmp_path: Path) -> None:
    from tools.publish_test_case_bundle import publish_bundle, verify_bundle

    document = _document("EP")
    receipt = publish_bundle(document, tmp_path, V6)
    assert receipt.csv_profile == V6 and verify_bundle(document, tmp_path, V6) == receipt
