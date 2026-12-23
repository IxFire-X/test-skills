"""v0.11 В11: cases that create records in a shared stand and leave them — an entry of ``quality``, never a refusal."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers_run import generator_run, stage_call, write_slot
from tools import stand


def _step(method: str, path: str, status: int = 201, action: str = "Вызвать") -> dict:
    assertion = {"actual": {"kind": "http_status"}, "operator": "equals", "expected": {"kind": "literal", "value": status}}
    return {"step_id": f"STEP-{method}", "action": action, "operation": {"kind": "http", "method": method, "path": path}, "inputs": [],
            "expectations": [{"text": "Ответ получен.", "assertions": [assertion]}]}


def _case(number: int, *steps: dict) -> dict:
    return {"case_id": f"TC-{number:02d}", "title": "Проверка", "preconditions": [], "steps": list(steps)}


CREATE = _step("POST", "/api/items")
DELETE = _step("DELETE", "/api/items/{id}", 204, "Уборка: удалить созданное")
DELETING = _case(99, CREATE, DELETE)  # the batch knows how a record of this kind is deleted


def _named(*cases: dict) -> list[str]:
    from tools.design_hints import left_behind

    entry = left_behind({"test_cases": list(cases)})
    return [row["case_id"] for row in entry["cases"]] if entry else []


def test_creating_cases_without_a_cleanup_are_named() -> None:
    from tools.design_hints import left_behind

    entry = left_behind({"test_cases": [*(_case(number, CREATE) for number in range(5)), DELETING]})
    assert (entry["rule"], entry["code"]) == ("C", "SHARED_RECORDS_LEFT")
    assert [row["case_id"] for row in entry["cases"]] == ["TC-00", "TC-01", "TC-02", "TC-03", "TC-04"]
    assert "Уборка" in entry["fix"] and "5 из 6" in entry["human"]


def test_under_the_threshold_is_silent() -> None:
    assert not _named(*(_case(number, CREATE) for number in range(4)), DELETING)


def test_a_case_that_says_what_is_left_is_silent() -> None:
    said = _step("GET", "/api/items", 200, "Уборка: запись остаётся, на неё ссылается демо-запись")
    assert not _named(*(_case(number, CREATE, said) for number in range(5)), DELETING)


def test_a_case_that_deletes_what_it_creates_is_silent() -> None:
    gone = _step("DELETE", "/api/items/{id}", 204, "Удалить")
    assert not _named(*(_case(number, CREATE, gone) for number in range(5)), DELETING)


def test_a_case_of_the_human_is_left_alone() -> None:
    human = {"management": {"external_keys": {"zephyr_scale": "PRJ-T1"}}}
    assert not _named(*({**_case(number, CREATE), **human} for number in range(5)), DELETING)


def test_a_record_the_batch_cannot_delete_is_silent() -> None:
    assert not _named(*(_case(number, _step("POST", "/api/users")) for number in range(5)), DELETING)


def test_a_refused_request_creates_nothing() -> None:
    assert not _named(*(_case(number, _step("POST", "/api/items", 400)) for number in range(5)), DELETING)


def test_a_record_made_in_the_setup_counts() -> None:
    cases = [{**_case(number, _step("GET", "/api/items", 200)), "setup": [{"operation": CREATE["operation"]}]} for number in range(5)]
    assert len(_named(*cases, DELETING)) == 5


@pytest.mark.parametrize("shared", [True, False])
def test_a_dry_run_says_it_only_where_the_data_are_shared(shared: bool, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import stage_steps

    monkeypatch.setattr(stand, "shared_data", lambda *_args: shared)
    monkeypatch.setattr(stage_steps, "left_behind", lambda _value: {"rule": "C"})
    run = generator_run(tmp_path)
    assert stage_call(capsys, "prepare", run["root"], run["stages"][0])[0] == 0
    write_slot(run["root"], run["stages"][0], run["values"][0])
    code, out = stage_call(capsys, "submit", run["root"], run["stages"][0], "--dry-run")
    assert code == 0 and ({"rule": "C"} in out["result"].get("quality", [])) is shared
