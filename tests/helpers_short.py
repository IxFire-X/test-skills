"""C18: documents and answers of several cases for the short form of the answer of the automation (``case_symbols``)."""
from __future__ import annotations

import copy
import hashlib
from pathlib import Path
from typing import Any

from tests.helpers_canon import automated_document
from tools.canonical_document import document_sha256


def _renamed(value: Any, old: str, new: str) -> Any:
    return json_loads(json_dumps(value).replace(old, new))


def json_dumps(value: Any) -> str:
    import json

    return json.dumps(value, ensure_ascii=False)


def json_loads(text: str) -> Any:
    import json

    return json.loads(text)


def shaped_document(*cases: dict[str, Any]) -> dict[str, Any]:
    """A canonical document of the given cases.  A case: ``{"steps": [asserts of step 1, asserts of step 2, …], "manual": [numbers of manual steps], "setups": n, "blocked": [numbers]}`` —
    the numbers from 1; ``steps`` is the number of assertions each step holds."""
    base = automated_document()
    template = base["test_cases"][0]
    step_template = template["steps"][0]
    out = []
    for number, spec in enumerate(cases, start=1):
        tail = f"{number:03d}"
        case = copy.deepcopy(template)
        case["case_id"], case["display_order"] = f"TC-batch-a-{tail}", number
        case["steps"] = []
        for index, assertions in enumerate(spec.get("steps", [1]), start=1):
            step = copy.deepcopy(step_template)
            step["step_id"], step["display_order"] = f"STEP-batch-a-{tail}-{index:02d}", index
            expectation = step["expectations"][0]
            expectation["expectation_id"] = f"EXP-batch-a-{tail}-{index:02d}"
            row = expectation["assertions"][0]
            expectation["assertions"] = []
            for position in range(1, assertions + 1):
                expectation["assertions"].append({**copy.deepcopy(row), "assertion_id": f"ASSERT-batch-a-{tail}-{index:02d}-{position}", "display_order": position})
            if index in spec.get("manual", ()):
                step.update(manual_only=True, manual_reason="Проверяется глазами на стенде.", operation=None, inputs=[], outputs=[])
                for item in step["expectations"]:
                    item["assertions"] = []
            if index in spec.get("blocked", ()):
                step["operation"] = None
                step["automation_blockers"] = [{"blocker_id": f"BLOCK-{tail}-{index:02d}", "code": "UNRESOLVED_OPERATION", "field_path": "/operation",
                                                "reason": "Адрес сервиса не подтверждён.", "provenance": ["test"]}]
            case["steps"].append(step)
        if spec.get("setups"):
            case["setup"] = [{"setup_id": f"SETUP-batch-a-{tail}-{k:02d}", "display_order": k, "precondition_index": 0,
                              "operation": dict(step_template["operation"], method="POST"), "inputs": [], "outputs": []} for k in range(1, spec["setups"] + 1)]
        out.append(case)
    base["test_cases"] = out
    if any(spec.get("setups") for spec in cases):
        base["schema_version"] = "1.2.0"
    return base


def generated(document: dict[str, Any], files: dict[str, str] | None = None, methods: dict[str, tuple[str, str]] | None = None, *, revision: int = 1,
              bundle: str | None = None, extra_symbols: tuple[tuple[str, str, str], ...] = (), java: bool = False, paths: dict[str, str] | None = None) -> dict[str, Any]:
    """The skeleton of an answer of the generator: the files (id → text), the test symbols (case id → (file id, symbol id)) and what the symbols are named;
    ``implementation_relations`` empty — the test fills them (rows by hand or ``case_symbols``).  *java*: Java files and the locator of a Java method."""
    files = files or {"FILE-1": "def test_all():\n    assert True\n"}
    methods = methods or {}
    rows = []
    for index, (file_id, text) in enumerate(files.items(), start=1):
        path = (paths or {}).get(file_id) or (f"src/test/java/app/Test{index}.java" if java else f"tests/test_{index}.py")
        rows.append({"file_id": file_id, "path": path, "language": "java" if java else "python", "framework": "junit5" if java else "pytest", "content": text,
                     "content_digest": "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()})

    def locator(file_id: str, symbol_id: str, name: str) -> dict[str, str]:
        if java:
            return {"kind": "java_class_method", "class_fqn": "app." + next(Path(row["path"]).stem for row in rows if row["file_id"] == file_id), "method_name": name}
        return {"kind": "python_module_function", "function_name": name}

    symbols, seen = [], set()
    for file_id, symbol_id in methods.values():
        if (file_id, symbol_id) not in seen:
            seen.add((file_id, symbol_id))
            symbols.append({"file_id": file_id, "symbol_id": symbol_id, "locator": locator(file_id, symbol_id, "test_" + symbol_id.lower().replace("-", "_"))})
    for file_id, symbol_id, name in extra_symbols:
        symbols.append({"file_id": file_id, "symbol_id": symbol_id, "locator": locator(file_id, symbol_id, name)})
    source = {"document_id": document["document_id"], "revision": document["revision"], "source_digest": document_sha256(document),
              "effective_bundle_receipt_digest": bundle or "sha256:" + "0" * 64}
    artifacts = {"automation_status": "GENERATED", "source": source, "automation_revision": revision, "predecessor_automation_sha256": None, "correction_review_sha256": None,
                 "generated_files": rows, "generated_symbols": symbols, "implementation_relations": [], "manual_dispositions": [], "diagnostics": []}
    return {"schema_version": "5.0.0", "stage": "tc-to-autotest", "artifacts": artifacts, "warnings": []}


def full_rows(document: dict[str, Any], methods: dict[str, tuple[str, str]], setups: dict[tuple[str, str], tuple[str, str]] | None = None) -> list[dict[str, Any]]:
    """The relations written by hand, as a model writes them today: per case its setups, then each ready step: the operation, the assertions."""
    out = []
    for case in document["test_cases"]:
        if case["case_id"] not in methods:
            continue
        file_id, symbol_id = methods[case["case_id"]]
        for item in case.get("setup", []):
            sf, ss = (setups or {}).get((case["case_id"], item["setup_id"]), (file_id, "SYMBOL-SETUP"))
            out.append({"kind": "setup", "case_id": case["case_id"], "setup_id": item["setup_id"], "file_id": sf, "symbol_id": ss})
        for step in case["steps"]:
            if step["manual_only"] or step["automation_blockers"]:
                continue
            out.append({"kind": "operation", "case_id": case["case_id"], "step_id": step["step_id"], "file_id": file_id, "symbol_id": symbol_id})
            for expectation in step["expectations"]:
                for assertion in expectation["assertions"]:
                    out.append({"kind": "assertion", "case_id": case["case_id"], "step_id": step["step_id"], "expectation_id": expectation["expectation_id"],
                                "assertion_id": assertion["assertion_id"], "file_id": file_id, "symbol_id": symbol_id})
    return out


def case_rows(methods: dict[str, tuple[str, str]]) -> list[dict[str, str]]:
    return [{"case_id": case_id, "file_id": file_id, "symbol_id": symbol_id} for case_id, (file_id, symbol_id) in methods.items()]
