"""Canonical documents, batches and parameter groups the tests of many files build on (moved out of tests/test_*.py, v0.9 step 0.3)."""
from __future__ import annotations

import hashlib
import json
import re

from tests.helpers_cli import ROOT


# ---- from tests/test_requirement_traceability.py -------------------------------------------------

def canonical_fixture() -> dict:
    source = [
        {"source_requirement_id": "SREQ-batch-a-001", "display_order": 1, "text": "Пользователь видит карточку товара.", "provenance": ["docs/feature.md — sha256:" + "a" * 64], "digest": "sha256:" + "a" * 64},
        {"source_requirement_id": "SREQ-batch-a-002", "display_order": 2, "text": "Пользователь может открыть список товаров.", "provenance": ["docs/feature.md — sha256:" + "b" * 64], "digest": "sha256:" + "b" * 64},
    ]
    requirements = [
        {"requirement_id": "CREQ-batch-a-001", "display_order": 1, "text": "Карточка товара отображается пользователю.", "provenance": ["SREQ-batch-a-001"]},
        {"requirement_id": "CREQ-batch-a-002", "display_order": 2, "text": "Список товаров доступен пользователю.", "provenance": ["SREQ-batch-a-002"]},
    ]
    return {
        "schema_version": "1.0.0",
        "content_locale": "ru-RU",
        "document_id": "TCDOC-batch-a",
        "revision": 1,
        "parent_sha256": None,
        "metadata": {"subject": {"kind": "generic", "name": "Каталог"}, "documentation": ["docs/feature.md"], "project": "Демонстрация", "author": "pipeline", "date": "2026-08-26"},
        "operation_capabilities": [],
        "source_requirements": source,
        "requirements": requirements,
        "source_to_canonical_mappings": [
            {"source_requirement_id": "SREQ-batch-a-001", "canonical_requirement_ids": ["CREQ-batch-a-001", "CREQ-batch-a-002"]},
            {"source_requirement_id": "SREQ-batch-a-002", "canonical_requirement_ids": ["CREQ-batch-a-002"]},
        ],
        "test_cases": [
            {"case_id": "TC-batch-a-001", "display_order": 1, "requirement_ids": ["CREQ-batch-a-001", "CREQ-batch-a-002"], "title": "Проверка отображения каталога", "objective": "Подтвердить доступность карточек товара.", "categories": ["functional"], "priority": "MEDIUM", "preconditions": ["Пользователь имеет доступ к каталогу."], "management": {"status": None, "folder": None, "components": [], "labels": [], "owner": None, "estimated_time": None, "external_keys": {}, "external_links": {"issues": [], "pages": []}, "custom_fields": {}}, "steps": [{"step_id": "STEP-batch-a-001", "display_order": 1, "action": "Открыть каталог товаров.", "test_data": "—", "manual_only": True, "manual_reason": "Автоматизация не входит в этот сценарий.", "automation_blockers": [], "operation": None, "inputs": [], "outputs": [], "expectations": [{"expectation_id": "EXP-batch-a-001", "display_order": 1, "text": "Отображается список доступных товаров.", "assertions": []}]}]},
        ],
    }


# ---- from tests/test_batch_assembly.py -----------------------------------------------------------

def letter_digest(letter: str) -> str:
    return "sha256:" + letter * 64


def header_digest(header: dict) -> str:
    return "sha256:" + hashlib.sha256(json.dumps(header, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def self_digest(value: dict) -> str:
    body = {key: item for key, item in value.items() if key != "digest"}
    return "sha256:" + hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def context_receipt() -> dict:
    receipt = {
        "schema_version": "1.0.0", "inventory_digest": letter_digest("e"), "batch_index": 1,
        "files": [], "byte_count": 0, "byte_set_digest": letter_digest("f"),
    }
    receipt["digest"] = self_digest(receipt)
    return receipt


def batch_header():
    return {
        "schema_version": "1.0.0",
        "document_id": "TCDOC-pilot",
        "revision": 1,
        "parent_sha256": None,
        "content_locale": "ru-RU",
        "metadata": {"subject": {"kind": "generic", "name": "Платежи"}, "documentation": ["source"], "project": "pilot", "author": "controller", "date": "2026-08-26"},
    }


def batch_requirements():
    return [
        {"source_requirement_id": "SREQ-payment", "display_order": 1, "text": "Оплата", "provenance": ["source:payment"], "digest": letter_digest("a")},
        {"source_requirement_id": "SREQ-refund", "display_order": 2, "text": "Возврат", "provenance": ["source:refund"], "digest": letter_digest("b")},
    ]


def batch_plan(header, context, requirements=None):
    from tools.batch_assembly import canonical_bytes, plan_batches

    requirements = batch_requirements() if requirements is None else requirements
    # FaT-BO: a window that leaves room for one requirement's expected answer splits the two into two batches
    input_bytes = int(10_000 * 0.85) - len(canonical_bytes(requirements)) - 600
    return plan_batches(requirements, {"header_digest": header_digest(header), "context_receipt_digest": context["digest"]},
                        window_bytes=10_000, input_bytes=input_bytes)


def batch_fragment(plan, context, batch_index: int):
    batch = plan["batches"][batch_index]
    source_id = batch["owned_source_requirement_ids"][0]
    suffix = source_id.removeprefix("SREQ-")
    namespace = batch["namespace"]
    canonical_id = f"CREQ-{namespace}-{suffix}"
    fragment = {
        "schema_version": "1.0.0",
        "status": "COMPLETE",
        "batch_id": batch["batch_id"],
        "namespace": batch["namespace"],
        "plan_digest": plan["digest"],
        "header_digest": plan["header_digest"],
        "context_receipt_digest": context["digest"],
        "context_receipt": context,
        "owned_source_requirement_ids": [source_id],
        "requirements": [{"requirement_id": canonical_id, "display_order": 99, "text": "Требование " + suffix, "provenance": ["source:" + suffix]}],
        "source_to_canonical_mappings": [{"source_requirement_id": source_id, "canonical_requirement_ids": [canonical_id]}],
        "operation_capabilities": [{"capability_id": "CAP-shared", "adapter": "native", "action": "call", "arguments": [], "results": [], "provenance": ["source:cap"]}],
        "test_cases": [{"case_id": f"TC-{namespace}-{suffix}", "display_order": 99, "requirement_ids": [canonical_id], "title": "Проверка", "objective": "Проверить сценарий", "categories": ["functional"], "priority": "MEDIUM", "preconditions": [], "management": {"status": None, "folder": None, "components": [], "labels": [], "owner": None, "estimated_time": None, "external_keys": {}, "external_links": {"issues": [], "pages": []}, "custom_fields": {}}, "steps": [{"step_id": f"STEP-{namespace}-{suffix}", "display_order": 1, "action": "Выполнить действие", "test_data": "Данные", "manual_only": True, "manual_reason": "Ручная проверка", "automation_blockers": [], "operation": None, "inputs": [], "outputs": [], "expectations": [{"expectation_id": f"EXP-{namespace}-{suffix}", "display_order": 1, "text": "Результат", "assertions": []}]}]}],
        "diagnostics": [],
    }
    fragment["digest"] = self_digest(fragment)
    return fragment


def refresh_digest(fragment: dict) -> None:
    fragment["digest"] = self_digest(fragment)


def renumbered(text: str, number: int) -> str:
    """*text* (a fragment of ``batch_fragment`` as JSON) with the number 0001 of its ids, texts and marks as *number*, but in a string that holds a run of hex digits (a digest): a digest
    of the fragment holds «0001» now and then, and a replace over the whole text breaks it."""
    def walk(value: object) -> object:
        if isinstance(value, str):
            return value if re.search(r"[0-9a-f]{16,}", value) else value.replace("0001", f"{number:04d}")
        if isinstance(value, list):
            return [walk(item) for item in value]
        return {key: walk(item) for key, item in value.items()} if isinstance(value, dict) else value

    return json.dumps(walk(json.loads(text)), ensure_ascii=False)


# ---- from tests/test_param_groups.py -------------------------------------------------------------

EXAMPLE = ROOT / "docs" / "examples" / "petclinic-owner-lifecycle" / "cases.json"
NAMES = ("Anna", "Boris", "Clara")


def _variant(case: dict, number: int, name: str) -> dict:
    """A copy of the first example case whose owner first name is ``name``: only literals and texts change."""
    text = json.dumps(case, ensure_ascii=False).replace('"Anna"', json.dumps(name)).replace("Anna", name)
    variant = json.loads(text)
    suffix = f"-V{number}"
    variant["case_id"] = case["case_id"] + suffix
    ids = {step["step_id"]: step["step_id"] + suffix for step in variant["steps"]}
    for step in variant["steps"]:
        step["step_id"] = ids[step["step_id"]]
        for item in step["inputs"]:
            if item["source"]["kind"] == "step_output":
                item["source"]["step_id"] = ids[item["source"]["step_id"]]
        for expectation in step["expectations"]:
            expectation["expectation_id"] += suffix
            for assertion in expectation["assertions"]:
                assertion["assertion_id"] += suffix
                for key in ("actual", "expected"):
                    if assertion.get(key, {}).get("kind") == "step_output":
                        assertion[key]["step_id"] = ids[assertion[key]["step_id"]]
    return variant


def grouped(names: tuple[str, ...] = NAMES, *, version: str = "1.1.0") -> dict:
    document = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    document["schema_version"] = version
    first = document["test_cases"][0]
    requirement = next(item for item in document["requirements"] if item["requirement_id"] == first["requirement_ids"][0])
    requirement["design"] = {"parameters": [
        {"id": "P-first", "name": "имя", "valid": [{"id": f"C-first-{index}"} for index in range(len(names))], "invalid": []},
        {"id": "P-phone", "name": "телефон", "valid": [{"id": "C-phone-ok"}], "invalid": []},
    ]}
    variants = [first] + [_variant(first, number, name) for number, name in enumerate(names[1:], 1)]
    for index, case in enumerate(variants):
        case["param_group"] = "PG-first-name"
        case["design_refs"] = [{"parameter": "P-first", "class": f"C-first-{index}", "value": names[index]},
                               {"parameter": "P-phone", "class": "C-phone-ok"}]
    document["test_cases"][1:1] = variants[1:]
    for order, case in enumerate(document["test_cases"], 1):
        case["display_order"] = order
    return document


def document_codes(document: dict) -> list[tuple[str, str]]:
    from tools.canonical_document import validate_canonical_document

    return [(item["path"], item["code"]) for item in validate_canonical_document(document)]


def variant_rows(text: str) -> list[str]:
    """The rows of the table «Варианты данных» of the first group of a Markdown file, its head left out."""
    block = text.split("**Варианты данных**")[1].split("\n---\n")[0]
    return [line for line in block.splitlines() if line.startswith("| ")][1:]


# ---- from tests/test_automation_revision_budget.py -----------------------------------------------

def automated_document() -> dict:
    document = canonical_fixture()
    step = document["test_cases"][0]["steps"][0]
    step.update({
        "manual_only": False,
        "manual_reason": None,
        "operation": {
            "kind": "http", "binding_profile": "http-binding-v1",
            "base_url_source": {"kind": "environment", "name": "BASE_URL", "provenance": ["test"]},
            "method": "GET", "path": "/products",
        },
        "test_data": "Тело запроса отсутствует.",
    })
    step["expectations"][0]["text"] = "Отображается список доступных товаров.\n\nHTTP 200 OK"
    step["expectations"][0]["assertions"] = [{
        "assertion_id": "ASSERT-batch-a-001", "display_order": 1,
        "actual": {"kind": "http_status"}, "operator": "equals",
        "expected": {"kind": "literal", "value": 200},
    }]
    return document
