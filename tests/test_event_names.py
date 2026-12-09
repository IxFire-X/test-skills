"""One name, one owner for events: the set of the code is the enum of the schema, and the order of the contract is the one the checker holds."""
from __future__ import annotations

import json
from pathlib import Path

from tools import contract_check, run_journal

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_EVENTS = json.loads((ROOT / "schemas" / "event.schema.json").read_text(encoding="utf-8"))["properties"]["event_type"]["enum"]
RUN_CREATED = "RUN_CREATED"  # written by ``create_run``, not by ``append_event``, so it is not in ``_EVENT_TYPES``


def test_the_event_types_of_the_journal_are_the_enum_of_the_schema() -> None:
    assert run_journal._EVENT_TYPES | {RUN_CREATED} == set(SCHEMA_EVENTS)


def test_the_event_order_of_the_contract_is_what_the_checker_holds_and_the_schema_knows_it() -> None:
    contract = json.loads((ROOT / "contracts" / "pipeline.json").read_text(encoding="utf-8"))
    order = [item["event_type"] for item in contract["event_order"]]
    assert order == contract_check.EXPECTED_EVENT_ORDER and len(set(order)) == len(order) and set(order) <= set(SCHEMA_EVENTS)
