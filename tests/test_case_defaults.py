"""C18: the empty fields of a case are the code's — the model writes ``"folder"`` where it wrote the whole block ``management`` (419 KB of nulls on 3 050 cases);
and the name of the variable of the stand's address is put where the HTTP step leaves it out (the sample no longer shows ``BASE_URL`` for a stand)."""
from __future__ import annotations

import copy
from pathlib import Path

import pytest

from tests.test_o12_mechanics import _full_fragment, _lean, _synthetic
from tools.batch_assembly import fill_fragment_mechanics, fill_rework_mechanics

EMPTY = {"status": None, "folder": None, "components": [], "labels": [], "owner": None, "estimated_time": None, "external_keys": {},
         "external_links": {"issues": [], "pages": []}, "custom_fields": {}}


def _lean_fragment(folder: str | None = "/Платежи") -> dict:
    plan, _header, context = _synthetic()
    fragment = _lean(_full_fragment(plan, context))
    for case in fragment["test_cases"]:
        case["management"] = {**EMPTY, "folder": folder}
    return fragment


def test_a_case_with_a_folder_and_no_block_gets_the_block_with_empty_fields() -> None:
    written = _lean_fragment()
    expected = copy.deepcopy(written)
    for case in written["test_cases"]:
        case.pop("management")
        case["folder"] = "/Платежи"
    filled, summary = fill_fragment_mechanics(written)
    assert filled["test_cases"] == fill_fragment_mechanics(expected)[0]["test_cases"] and any(item.startswith("management ×") for item in summary), summary
    assert all("folder" not in case for case in filled["test_cases"])


def test_a_block_the_model_wrote_is_not_changed() -> None:
    written = _lean_fragment()
    written["test_cases"][0]["management"]["labels"] = ["smoke"]
    filled, summary = fill_fragment_mechanics(copy.deepcopy(written))
    assert filled["test_cases"][0]["management"] == written["test_cases"][0]["management"] and not any(item.startswith("management") for item in summary)


def test_a_folder_beside_a_block_stays_for_the_schema_to_refuse() -> None:
    written = _lean_fragment()
    written["test_cases"][0]["folder"] = "/Другая"
    filled, _summary = fill_fragment_mechanics(written)
    assert filled["test_cases"][0]["folder"] == "/Другая" and filled["test_cases"][0]["management"]["folder"] == "/Платежи"


def test_a_case_with_neither_is_left_for_the_check_to_name() -> None:
    written = _lean_fragment()
    written["test_cases"][0].pop("management")
    filled, _summary = fill_fragment_mechanics(written)
    assert "management" not in filled["test_cases"][0] and "folder" not in filled["test_cases"][0]


def test_a_case_of_a_csv_keeps_its_block() -> None:
    written = _lean_fragment()
    block = {**EMPTY, "folder": "/Из CSV", "external_keys": {"zephyr_scale": "PAY-T1"}, "labels": ["a"]}
    written["test_cases"][0]["management"] = copy.deepcopy(block)
    written["test_cases"][0]["folder"] = "/Лишняя"
    filled, _summary = fill_fragment_mechanics(written)
    assert filled["test_cases"][0]["management"] == block


def test_a_case_of_the_rework_is_laid_out_the_same_way() -> None:
    case = _lean_fragment()["test_cases"][0]
    case.pop("management")
    case["folder"] = "/Платежи"
    filled, summary = fill_rework_mechanics({"status": "COMPLETE", "test_cases": [case]})
    assert filled["test_cases"][0]["management"] == {**EMPTY, "folder": "/Платежи"} and any(item.startswith("management ×") for item in summary)


# ---- the name of the variable of the stand --------------------------------------------------------------------------------------------------

def _http(fragment: dict, **source) -> dict:
    fragment["test_cases"][0]["steps"][0]["operation"] = {"kind": "http", "binding_profile": "http-binding-v1", "method": "GET", "path": "/pets",
                                                          "base_url_source": {"kind": "environment", "provenance": ["src"], **source}}
    return fragment


@pytest.mark.parametrize("source", [{}, {"name": None}, {"name": ""}])
def test_a_stand_address_without_a_name_gets_the_variable_of_the_module(source: dict) -> None:
    filled, summary = fill_fragment_mechanics(_http(_lean_fragment(), **source), stand_name="PETCLINIC_URL")
    assert filled["test_cases"][0]["steps"][0]["operation"]["base_url_source"]["name"] == "PETCLINIC_URL" and any("PETCLINIC_URL" in item or "base_url" in item for item in summary)


def test_another_name_is_left_for_the_check_to_refuse() -> None:
    filled, _summary = fill_fragment_mechanics(_http(_lean_fragment(), name="BASE_URL"), stand_name="PETCLINIC_URL")
    assert filled["test_cases"][0]["steps"][0]["operation"]["base_url_source"]["name"] == "BASE_URL"


def test_a_run_without_a_stand_puts_no_name() -> None:
    filled, _summary = fill_fragment_mechanics(_http(_lean_fragment()))
    assert "name" not in filled["test_cases"][0]["steps"][0]["operation"]["base_url_source"]


def test_an_address_that_is_no_variable_gets_no_name() -> None:
    fragment = _http(_lean_fragment())
    fragment["test_cases"][0]["steps"][0]["operation"]["base_url_source"] = {"kind": "literal", "value": "https://x"}
    filled, _summary = fill_fragment_mechanics(fragment, stand_name="PETCLINIC_URL")
    assert filled["test_cases"][0]["steps"][0]["operation"]["base_url_source"] == {"kind": "literal", "value": "https://x"}


def test_the_rework_gets_the_variable_too() -> None:
    case = _http(_lean_fragment())["test_cases"][0]
    filled, _summary = fill_rework_mechanics({"status": "COMPLETE", "test_cases": [case]}, stand_name="PETCLINIC_URL")
    assert filled["test_cases"][0]["steps"][0]["operation"]["base_url_source"]["name"] == "PETCLINIC_URL"


def test_the_submit_of_a_batch_hands_the_variable_of_a_stand_module_to_the_mechanics(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.helpers import prepare_stage
    from tests.test_answer_bindings import _fragment, _stage
    from tests.test_cases_import import _to_generator
    from tools import batch_assembly, pilot_state, stand

    run = _to_generator(tmp_path, monkeypatch)
    assert prepare_stage(run["root"], _stage(run))[0] == 0
    seen: list[dict] = []
    real = batch_assembly.fill_fragment_mechanics
    monkeypatch.setattr(batch_assembly, "fill_fragment_mechanics", lambda fragment, **options: (seen.append(options), real(fragment, **options))[1])
    monkeypatch.setattr(stand, "module_stand", lambda *_: {"service_url_env": "PETCLINIC_URL", "tests_only": True})
    pilot_state.publish_model_stage_artifact(run["root"], run["attempt_id"], _stage(run), _fragment(run), dry_run=True)
    assert seen[0] == {"stand_name": "PETCLINIC_URL"}  # the later calls are the assembly of the answer already filled


def test_the_submit_of_the_rework_hands_the_variable_of_a_stand_module_to_the_mechanics(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.test_cases_import_new import NEW, _rework
    from tools import batch_assembly, stand

    seen: list[dict] = []
    real = batch_assembly.fill_rework_mechanics
    monkeypatch.setattr(batch_assembly, "fill_rework_mechanics", lambda value, **options: (seen.append(options), real(value, **options))[1])
    monkeypatch.setattr(stand, "module_stand", lambda *_: {"service_url_env": "PETCLINIC_URL", "tests_only": True})
    _rework(tmp_path, monkeypatch, capsys, NEW + 1)  # the answer may be refused after the mechanics (the case has no HTTP step): what is asked is what the mechanics were given
    assert seen[0] == {"stand_name": "PETCLINIC_URL"}


# ---- the sample of the fragment ---------------------------------------------------------------------------------------------------------------

def test_the_sample_of_a_case_writes_a_folder_and_names_the_variable_of_the_stand_where_a_step_names_the_address() -> None:
    text = (Path(__file__).parents[1] / "skills" / "orchestrate" / "references" / "fragment-sample.md").read_text(encoding="utf-8")
    block = text.split("A case (fields for the human")[1].split("```json")[1].split("```")[0]
    assert '"folder": "<папка>"' in block and '"management"' not in block
    assert '"name": "BASE_URL"' not in text and text.count("the variable the read names, else BASE_URL") == 2  # a copy of the sample is a refusal at a stand (STAND_URL_NAME)
