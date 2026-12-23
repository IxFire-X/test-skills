"""The check run (``scan --check``): a set of ready cases (``cases``) or a document (``doc``) is checked.  It writes no case for Zephyr and accepts
nothing: ``finish`` closes it by a mark of the journal (``CHECK_ONLY``: partial, not accepted), never by a terminal result — so no reader of an accepted
set can take it for one.  The kind is the manifest's only; the journal refuses the events of an ordinary run in it (``run_journal._refuse_outside_check``)."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from tools import cases_import, check_page, step_size
from tools.batch_assembly import WINDOW_SHARE  # the share of the window that leaves room for the answer
from tools.confined_output import atomic_write_confined_bytes_at_root, is_reparse, read_confined_bytes
from tools.doc_sections import view_name
from tools.fixes import fix_for, human_for
from tools.requirement_lines import run_documents
from tools.run_journal import CHECK_ANSWER_KIND, CHECK_KIND, check_kind, derive_state, is_checked
from tools.run_receipts import bind_bytes
from tools.run_store import project_of, read_run

KINDS = ("cases", "doc")
FAMILIES = {"cases": ("check",), "doc": ("context-marker",)}  # the stages ``prepare`` and ``submit`` take in a check run of each kind
STEP = "check:cases"  # the step a check of cases asks the model; a check of a document is the marking, the step an ordinary run has too
PAGE_LIMIT = 200_000
ANSWER_FILE, RESULT_FILE = "check-answer.json", "check-result.json"
ANSWER_TEXT = "check-answer.txt"  # the page of the answer for the person: plain text, so no markup and no link of a model's answer is ever run by opening it
ROLE_FILE = Path(__file__).resolve().parents[1] / "skills" / "orchestrate" / "references" / "audit.md"
OUTCOME = {"reason_code": "CHECK_ONLY", "completion": "PARTIAL", "verification": "NOT_APPLICABLE", "accepted": False}
SAID = "Проверка готова. Это не приёмка: для Zephyr ничего не создано, что править — решаете вы."
HIDDEN_DOCS = "В копии документа для проверки скрыты значения, похожие на пароль: строк — {}. Замечания по этим строкам могут быть неполными."
STALE = "Документ или выгрузку изменили после начала проверки: замечания — о прежней версии. Нужна проверка новой — скажите агенту проверить ещё раз."


def kind_of(root: Path) -> str | None:
    """``cases``, ``doc`` or None (an ordinary run) — from the manifest of the run, read the strict way."""
    return check_kind(read_run(Path(root))["manifest"])


def answered(state: Mapping[str, Any], attempt_id: str, kind: str) -> bool:
    """The check of the attempt has its answer: the page of the check step, or the whole marking of a document."""
    if kind == "doc":
        return any(event.get("attempt_id") == attempt_id and event["event_type"] == "MODEL_RESPONSE_RECEIVED"
                   and event.get("stage_instance_id") == "context-marker:baseline" for event in state["events"])
    return any(event.get("attempt_id") == attempt_id and event.get("kind") == CHECK_ANSWER_KIND for event in state["events"])


def stale(root: Path, state: Mapping[str, Any], attempt_id: str) -> bool:
    """A document or the CSV of the run changed, or is gone, since the scan: the remarks are about what was there."""
    return None in run_documents(root, attempt_id, state).values()


def answer_page(root: Path, state: Mapping[str, Any], attempt_id: str) -> str | None:
    """The answer of the check step as the journal binds it; None where there is none, or the file is not the bytes of its publication."""
    digest = next((event["artifact_digest"] for event in state["events"]
                   if event.get("attempt_id") == attempt_id and event.get("kind") == CHECK_ANSWER_KIND), None)
    data = read_confined_bytes(project_of(root), root, root / ANSWER_FILE) if digest else None
    return json.loads(data)["page"] if data is not None and "sha256:" + hashlib.sha256(data).hexdigest() == digest else None


def _write_text(project: Path, root: Path, page: str) -> int:
    """Write the answer as a person reads it (``check_page.readable``); how many of its lines had something hidden.  A link under its name is refused."""
    if is_reparse(root / ANSWER_TEXT):
        raise ValueError(f"CHECK_ANSWER_LINKED: {ANSWER_TEXT} в прогоне — ссылка; fix: {fix_for('CHECK_ANSWER_LINKED')}")
    text, hidden = check_page.readable(page)
    atomic_write_confined_bytes_at_root(project, root, root / ANSWER_TEXT, f"{check_page.ANSWER_HEAD}\n\n{text}\n".encode("utf-8"))
    return hidden


def restore_text(root: Path, state: Mapping[str, Any], attempt_id: str) -> tuple[str, int]:
    """``(the recorded answer, the lines hidden in it)`` with its readable file built again from ``check-answer.json`` (its digest checked): one that failed to be written, or was
    edited by hand, is no answer.  Asked by everything that says a check of cases is ready."""
    page = answer_page(root, state, attempt_id)
    if page is None:
        raise ValueError(f"CHECK_ANSWER_UNBOUND: {ANSWER_FILE} в прогоне — не те байты, что записаны в журнале; fix: {fix_for('CHECK_ANSWER_UNBOUND')}")
    return page, _write_text(project_of(root), root, page)


def steps(root: Path) -> list[dict[str, Any]]:
    """The one step of a check of cases, asked without a model request (as the plan of the batches is); none in any other run."""
    if kind_of(root) != "cases":
        return []
    state = derive_state(root)
    done = answered(state, str(state["attempts"][-1]["attempt_id"]), "cases")
    return [{"stage": STEP, "input_digests": [], "done": done, "direct": (ask, take), "waiting_for": "model"}]


def _copies(project: Path, root: Path) -> tuple[list[Path], int]:
    """``<run>/doc-sections/`` — what the model reads of each document of ``--docs``: the text with every value that reads as a password hidden, line by line; with the copies,
    how many lines had something hidden."""
    from tools.run_scan import docs_entries  # up the layers: run_scan reaches this module through run_facts

    request = read_run(root)["manifest"]["scan_request"]
    copies, hidden = [], 0
    for entry in docs_entries(project, request["docs"]):
        target = root / "doc-sections" / view_name(entry["path"], "check")
        text, lines = cases_import.hide_document(entry["content"])
        atomic_write_confined_bytes_at_root(project, root, target, text.encode("utf-8"))
        copies.append(target)
        hidden += lines
    return copies, hidden


def _size(project: Path, root: Path, files: list[Path]) -> tuple[dict[str, Any], bool]:
    """The input of the check against the budget of a step and the window of the model, measured and recorded as the other model steps are
    (``step_size.measure``, ``step-sizes.jsonl``): over either, a warning before the model works — never a stop.  ``(the budget of the answer, over the window)``."""
    state = derive_state(root)
    limits, _note = step_size.run_limits(project, root, state, str(state["attempts"][-1]["attempt_id"]))  # the limits the run froze
    report = step_size.measure(project, [*files, ROLE_FILE], budget=step_size.step_budget(project, limits), limits=limits)
    window = step_size.step_window(project, limits)
    if step_size.recorded_step(root, STEP) is None:  # a repeat of prepare adds no row
        step_size.record(project, root.name, STEP, {**report, "window_bytes": window})
    total, over = report["bytes"], bool(window) and report["bytes"] > int(window * WINDOW_SHARE)
    if report["fits"] and not over:
        return {"bytes": total, "budget_bytes": report["budget_bytes"], "fits": True, "hint": None}, False
    limit = f"окна модели ({window} Б, limits.step_window_bytes)" if over else f"бюджета шага ({report['budget_bytes']} Б, limits.step_input_bytes)"
    return {"bytes": total, "budget_bytes": report["budget_bytes"], "fits": False, "human": human_for("STEP_OVER_WINDOW" if over else step_size.OVER_BUDGET, "check"),
            "hint": f"вход проверки {total} Б велик для {limit}: проверять по частям — документ по разделам (--docs путь#раздел) или выгрузка с меньшим числом кейсов"}, over


def ask(root: Path, step: Mapping[str, Any]) -> dict[str, Any]:
    """What the model reads for the check of cases and what it answers; the copies are written while the step waits for its answer."""
    from tools.run_scan import docs_entries, scan_command  # up the layers: run_scan reaches this module through run_facts

    project = project_of(root)
    request = read_run(root)["manifest"]["scan_request"]
    said: list[str] = []
    if step["done"]:
        state = derive_state(root)
        restore_text(root, state, str(state["attempts"][-1]["attempt_id"]))  # a repeat of submit writes the file that failed
        documents = [root / "doc-sections" / view_name(entry["path"], "check") for entry in docs_entries(project, request["docs"])]
    else:
        try:
            cases_import.write_cases_view(project, root)
        except cases_import.CasesImportError as error:
            if error.code == "IMPORT_CSV_CHANGED":  # the fix of the table is the scan of an import, without --check: the person would get new cases, not a check
                error.fix = "CSV изменился после scan; новая проверка того же набора: " + scan_command(project, request, extra=("--new-run",))
            raise
        documents, hidden = _copies(project, root)
        if hidden:
            said = [HIDDEN_DOCS.format(hidden)]
    asked = {"read": {"cases": str(cases_import.cases_view(root)), "documents": [str(path) for path in documents], "role_files": [str(ROLE_FILE)]}}
    if not step["done"]:
        asked["budget"], over = _size(project, root, [cases_import.cases_view(root), *documents])
        if over:  # over the window the answer may be cut short: the person hears it before the model works
            said.insert(0, asked["budget"]["human"])
    if said:
        asked["for_human"] = " ".join(said)
    return asked


def _page(value: Any) -> str:
    """The answer is closed: one object of one key, a text that is not empty and not longer than the limit."""
    if not (isinstance(value, Mapping) and set(value) == {"page"} and isinstance(value["page"], str) and value["page"].strip() and len(value["page"]) <= PAGE_LIMIT):
        raise ValueError(f'MODEL_STAGE_ARTIFACT_INVALID: ответ проверки — один JSON {{"page": "<страница>"}}: непустой текст до {PAGE_LIMIT} знаков, других полей нет; '
                         "fix: исправь файл в answer_slot и повтори submit")
    return value["page"]


def _bind(root: Path, attempt_id: str, name: str, value: Mapping[str, Any], kind: str, label: str) -> None:
    data = json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
    bind_bytes(root, attempt_id, root / name, data, digest="sha256:" + hashlib.sha256(data).hexdigest(), kind=kind, label=label)


def take(root: Path, value: Any, dry_run: bool) -> dict[str, Any]:
    """Record the page of the check: a file of the run bound to the journal, once."""
    page = _page(value)
    if not dry_run:
        attempt_id = str(derive_state(root)["attempts"][-1]["attempt_id"])
        _bind(root, attempt_id, ANSWER_FILE, {"attempt_id": attempt_id, "page": page}, CHECK_ANSWER_KIND, "check answer")
        _write_text(project_of(root), root, page)
    return {"answered": True}


def close(root: Path, attempt_id: str) -> dict[str, Any]:
    """``finish`` of a check run whose step has its answer: the mark (written once) and the facts of the outcome."""
    if not is_checked(derive_state(root)["events"], attempt_id):
        _bind(root, attempt_id, RESULT_FILE, {"attempt_id": attempt_id, **OUTCOME}, CHECK_KIND, "check result")
    return dict(OUTCOME)
