"""«Канон в числах»: what of the cases is the machine layer and how many cases have a manual step — the numbers by which the
report of a work run decides the compact answer of the generator."""
from __future__ import annotations

import json

from tools.report_canon import canon_lines, canon_numbers

OPERATION, INPUTS, ASSERTIONS = {"kind": "http"}, [{"name": "id"}], [{"kind": "http_status"}]
HTTP = {"steps": [{"action": "GET /items/1", "operation": OPERATION, "inputs": INPUTS, "outputs": [], "manual_only": False,
                   "expectations": [{"text": "200", "assertions": ASSERTIONS}]}]}
MANUAL = {"steps": [{"action": "Открыть карточку", "manual_only": True, "expectations": [{"text": "Видна цена", "assertions": []}]}]}


def _bytes(value: object) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def test_the_machine_layer_and_the_manual_cases_are_counted() -> None:
    canon = canon_numbers({"test_cases": [HTTP, MANUAL]})

    assert canon["case_bytes"] == _bytes(HTTP) + _bytes(MANUAL)
    assert canon["machine_bytes"] == _bytes(OPERATION) + _bytes(INPUTS) + _bytes(ASSERTIONS)  # an empty part is not counted
    assert canon["manual_cases"] == 1


def test_the_report_says_the_machine_share_in_one_line() -> None:
    canon = {"cases": 8, "bytes": 51793, "bytes_per_case": 6474, "steps_per_case": 1.0, "assertions_per_case": 1.0,
             "blockers": 0, "blockers_per_case": 0.0, "case_bytes": 9824, "machine_bytes": 2584, "manual_cases": 0}

    assert canon_lines({"canon": canon})[4] == "- машинный слой (операции, входы, выходы, проверки): 26 % байт кейсов; кейсов с ручными шагами: 0 из 8"
