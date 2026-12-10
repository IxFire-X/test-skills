"""«Канон в числах» of the report of a run: the sizes of the canonical document and their lines in report.md — numbers
only, no text of a case.  A pure reading of the document ``run_report`` already holds."""
from __future__ import annotations

import json
from typing import Any, Mapping


def _size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"))


def canon_numbers(document: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """«Канон в числах»: the size of the canonical document (compact JSON) per case; steps, assertions and automation blockers
    per case; of the bytes of the cases, those of the machine layer (what is not empty of ``operation``, ``inputs``, ``outputs``
    and ``assertions``), and the cases with a manual step."""
    if not isinstance(document, Mapping) or not isinstance(document.get("test_cases"), list) or not document["test_cases"]:
        return None
    cases = document["test_cases"]
    size = _size(document)
    steps = [step for case in cases for step in case.get("steps") or []]
    assertions = sum(len(expectation.get("assertions") or []) for step in steps for expectation in step.get("expectations") or [])
    blockers = sum(len(step.get("automation_blockers") or []) for step in steps)
    machine = [step.get(key) for step in steps for key in ("operation", "inputs", "outputs")]
    machine += [expectation.get("assertions") for step in steps for expectation in step.get("expectations") or []]
    return {"cases": len(cases), "bytes": size, "bytes_per_case": round(size / len(cases)),
            "steps_per_case": round(len(steps) / len(cases), 1), "assertions_per_case": round(assertions / len(cases), 1),
            "blockers": blockers, "blockers_per_case": round(blockers / len(cases), 2),
            "case_bytes": sum(_size(case) for case in cases), "machine_bytes": sum(_size(part) for part in machine if part),
            "manual_cases": sum(any(step.get("manual_only") for step in case.get("steps") or []) for case in cases)}


def canon_lines(report: Mapping[str, Any]) -> list[str]:
    canon = report.get("canon")
    if canon is None:
        return ["## Канон в числах", "", "канона нет", ""]
    share = round(100 * canon["machine_bytes"] / canon["case_bytes"])
    return ["## Канон в числах", "", f"- кейсов: {canon['cases']}; размер канона, Б: {canon['bytes']}; байт на кейс: {canon['bytes_per_case']}",
            f"- шагов на кейс: {canon['steps_per_case']}; утверждений на кейс: {canon['assertions_per_case']}; "
            f"блокеров всего {canon['blockers']}, на кейс {canon['blockers_per_case']}",
            f"- машинный слой (операции, входы, выходы, проверки): {share} % байт кейсов; кейсов с ручными шагами: {canon['manual_cases']} из {canon['cases']}", ""]
