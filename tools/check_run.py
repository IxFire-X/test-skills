"""The check run (``scan --check``): a set of ready cases (``cases``) or a document (``doc``) is checked.  It writes no case for Zephyr and accepts
nothing: ``finish`` closes it by a mark of the journal (``CHECK_ONLY``: partial, not accepted), never by a terminal result — so no reader of an accepted
set can take it for one.  The kind is the manifest's only; the journal refuses the events of an ordinary run in it (``run_journal._refuse_outside_check``)."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from tools import case_audit, cases_import, check_page, step_size
from tools.step_limits import WINDOW_SHARE  # the share of the window that leaves room for the answer
from tools.cases_import import hide_document
from tools.change_check import (
    ANSWER_FILE, BASE_FILE, ITEMS_FILE, PAGE_FILE, ROLE_FILE as CHANGE_ROLE_FILE, STEP as CHANGE_STEP, answer_rows, base_text as _base_text, composed_of as _composed,
    items_text as _items_text, recorded, sorted_answer as _sorted, stale_cases as _stale, unbound,
)
from tools.confined_output import atomic_write_confined_bytes_at_root, is_reparse, read_confined_bytes
from tools.doc_sections import view_name
from tools.fixes import fix_for, human_for
from tools.model_records import named_docs
from tools.openspec_headings import UNCLOSED, UNREAD
from tools.openspec_scope import DISPUTED, PARTIAL
from tools.pause_text import answers_slot
from tools.requirement_lines import run_documents
from tools.run_journal import CHECK_ANSWER_KIND, CHECK_KIND, CHECK_SECOND_KIND, RUN_CHECKED, check_kind, derive_state, is_checked
from tools.run_receipts import bind_bytes
from tools.run_store import project_of, read_run, scan_command

KINDS = ("cases", "doc")
FAMILIES = {"cases": ("check",), "doc": ("context-marker", "check"), "change": ("check",)}  # the stages ``prepare`` and ``submit`` take, by the shape of the check run
STEP, SECOND_STEP = "check:cases", "check:second"  # the steps a check of cases asks the model; a check of a document is the marking, the step an ordinary run has too
NOT_CHECKED = "Проверки не было: ответа модели в этом прогоне нет, прогон закрыт. Чтобы проверить, попросите агента начать проверку заново."  # a check left with no answer
NOT_CHECKED_YET = "Проверка ещё не сделана: ответа модели в этом прогоне пока нет."  # an open one
PAGE_LIMIT = 200_000
SECOND_FILE, RESULT_FILE = "check-second.json", "check-result.json"
PACK_NAME = "check-second-pack.json"  # what the second look reads, in doc-sections
ANSWER_TEXT = "check-answer.txt"  # the page of the answer for the person: plain text, so no markup and no link of a model's answer is ever run by opening it
ROLE_FILE = Path(__file__).resolve().parents[1] / "skills" / "orchestrate" / "references" / "audit.md"
SECOND_ROLE = ROLE_FILE.with_name("second.md")
OUTCOME = {"reason_code": "CHECK_ONLY", "completion": "PARTIAL", "verification": "NOT_APPLICABLE", "accepted": False}
SAID = "Проверка готова. Это не приёмка: для Zephyr ничего не создано, что править — решаете вы."
HIDDEN_DOCS = "В копии документа для проверки скрыты значения, похожие на пароль: строк — {}. Замечания по этим строкам могут быть неполными."
STALE = "Документ или выгрузку изменили после начала проверки: замечания — о прежней версии. Нужна проверка новой — скажите агенту проверить ещё раз."


def kind_of(root: Path) -> str | None:
    """``cases``, ``doc`` or None (an ordinary run) — from the manifest of the run, read the strict way."""
    return check_kind(read_run(Path(root))["manifest"])


def shape_of(root: Path) -> str | None:
    """:func:`kind_of`, with ``change`` for a check of a document that asks about one change of OpenSpec (``change_check``)."""
    from tools.change_check import of_run  # its name is that of the check of a document too: taken where it is asked

    kind = kind_of(root)
    return "change" if kind == "doc" and of_run(root) else kind


def answered(state: Mapping[str, Any], attempt_id: str, kind: str) -> bool:
    """The check of the attempt has its answer: the page of the check step (of a change too), or the whole marking of a document."""
    if kind == "doc":
        return any(event.get("attempt_id") == attempt_id and event["event_type"] == "MODEL_RESPONSE_RECEIVED"
                   and event.get("stage_instance_id") == "context-marker:baseline" for event in state["events"])
    return any(event.get("attempt_id") == attempt_id and event.get("kind") == CHECK_ANSWER_KIND for event in state["events"])


def stale(root: Path, state: Mapping[str, Any], attempt_id: str) -> bool:
    """A document or the CSV of the run changed, or is gone, since the scan: the remarks are about what was there."""
    return None in run_documents(root, attempt_id, state).values()


def second_answered(state: Mapping[str, Any], attempt_id: str) -> bool:
    return any(event.get("attempt_id") == attempt_id and event.get("kind") == CHECK_SECOND_KIND for event in state["events"])


def second_pending(root: Path, state: Mapping[str, Any], attempt_id: str) -> bool:
    """The check of cases has remarks and nobody looked at them again yet."""
    return not second_answered(state, attempt_id) and bool(((recorded(root, state, attempt_id) or {}).get("found") or {}).get("items"))


def review(root: Path, state: Mapping[str, Any], attempt_id: str) -> dict[str, Any]:
    """What the person reads of a check of cases (``case_audit.person``), from the two answers the journal binds."""
    first = recorded(root, state, attempt_id)
    if first is None:
        raise unbound(ANSWER_FILE)
    second = None
    if second_answered(state, attempt_id):
        value = recorded(root, state, attempt_id, CHECK_SECOND_KIND, SECOND_FILE)
        if value is None:
            raise unbound(SECOND_FILE)
        second = {key: {**row, "why": check_page.readable(row["why"])[0]} for key, row in value["verdicts"].items()}
    return case_audit.person(first["found"], second)


def _write_text(project: Path, root: Path, page: str) -> int:
    """Write the answer as a person reads it (``check_page.readable``); how many of its lines had something hidden.  A link under its name is refused."""
    if is_reparse(root / ANSWER_TEXT):
        raise ValueError(f"CHECK_ANSWER_LINKED: {ANSWER_TEXT} в прогоне — ссылка; fix: {fix_for('CHECK_ANSWER_LINKED')}")
    text, hidden = check_page.readable(page)
    atomic_write_confined_bytes_at_root(project, root, root / ANSWER_TEXT, f"{check_page.ANSWER_HEAD}\n\n{text}\n".encode("utf-8"))
    return hidden


def close_cases(root: Path, state: Mapping[str, Any], attempt_id: str, hidden: int) -> str:
    """The page of a check of cases, written as the check is closed, and the words the person gets with it."""
    view, project = review(root, state, attempt_id), project_of(root)
    note = STALE if stale(root, state, attempt_id) else ""
    atomic_write_confined_bytes_at_root(project, root, root / PAGE_FILE, check_page.page(view, note, hidden))
    summary = view["summary"]
    said = "Проверка готова: " + summary[0].lower() + summary[1:] if view["counted"] else "Проверка готова. " + summary
    return " ".join([said, f"Откройте .pilot-runs/{root.name}/{PAGE_FILE} — на ней тексты документа, за пределы компании не отправляйте. Что из этого править, решаете вы.",
                     "Это не приёмка: для Zephyr ничего не создано.", *view["notes"], *([note] if note else []), *([check_page.HIDDEN_LINES.format(hidden)] if hidden else [])])


def doc_view(root: Path, state: Mapping[str, Any], attempt_id: str) -> dict[str, Any]:
    """What the person reads of a check of a document (``doc_check.view``), from the marking the journal binds; of a change, what the journal binds of its step
    (``change_check.view``)."""
    if shape_of(root) == "change":
        from tools.change_check import view  # as in ``shape_of``

        return view(root, state, attempt_id)
    from tools.doc_check import of_run  # it takes the pause and the page of the acceptance: asked only for a check of a document

    return of_run(root, state, attempt_id)


def close_doc(root: Path, state: Mapping[str, Any], attempt_id: str) -> tuple[str, str | None]:
    """The page of a check of a document, written as the check is closed; the words the person gets with it and the file of answers beside the document (None: no document can have one)."""
    from tools.doc_check import OTHERWISE  # as ``doc_view``

    view, project = doc_view(root, state, attempt_id), project_of(root)
    note = STALE if stale(root, state, attempt_id) else ""
    atomic_write_confined_bytes_at_root(project, root, root / PAGE_FILE, check_page.document_page(view, note))
    if "change" in view:
        from tools.change_check import words  # as in ``shape_of``

        return words(root.name, view, note), None
    summary = view["summary"]
    said = "Проверка готова: " + summary[0].lower() + summary[1:] if view["counted"] else "Проверка готова. " + summary
    answers = answers_slot(project, named_docs(project, root)) or None
    reply = "Ответьте здесь — впишу в документ с вашего согласия" + (" или положу в файл ответов рядом, как удобнее." if answers else ".") if view["counted"] else ""
    later = "" if note else (f"Когда понадобятся кейсы, скажите «напиши кейсы по {', '.join(read_run(root)['manifest']['scan_request']['docs'])}»: "
                             "разбирать документ заново не придётся.")
    otherwise = f"{OTHERWISE} — эти места на странице сверху." if any(group["title"] == OTHERWISE for group in view["groups"]) else ""
    return " ".join(filter(None, [said, view.get("cases", ""), f"Откройте .pilot-runs/{root.name}/{PAGE_FILE}. На ней тексты документа, за пределы компании не отправляйте.",
                                  reply, later, *view["notes"], otherwise, note])), answers


def restore_text(root: Path, state: Mapping[str, Any], attempt_id: str) -> tuple[str, int]:
    """``(the recorded answer, the lines hidden in it)`` with its readable file built again from ``check-answer.json`` (its digest checked): one that failed to be written, or was
    edited by hand, is no answer.  Asked by everything that says a check of cases is ready."""
    first = recorded(root, state, attempt_id)
    if first is None:
        raise unbound(ANSWER_FILE)
    return first["page"], _write_text(project_of(root), root, first["page"])


def steps(root: Path) -> list[dict[str, Any]]:
    """The steps of a check, asked without a model request (as the plan of the batches is): of a check of cases the page of the model, then, where it has remarks, the second
    look at them by a fresh subagent; of a check of a change its one step, after the marking; none in any other run."""
    shape = shape_of(root)
    if shape == "change":
        state = derive_state(root)
        return [{"stage": CHANGE_STEP, "input_digests": [], "done": answered(state, str(state["attempts"][-1]["attempt_id"]), shape),
                 "direct": (ask_change, take_change), "waiting_for": "model"}]
    if shape != "cases":
        return []
    state = derive_state(root)
    attempt_id = str(state["attempts"][-1]["attempt_id"])
    done = answered(state, attempt_id, "cases")
    rows = [{"stage": STEP, "input_digests": [], "done": done, "direct": (ask, take), "waiting_for": "model"}]
    if done and (second_answered(state, attempt_id) or second_pending(root, state, attempt_id)):
        rows.append({"stage": SECOND_STEP, "input_digests": [], "done": second_answered(state, attempt_id), "direct": (ask_second, take_second), "waiting_for": "model", "fresh_subagent": True})
    return rows


def _copies(project: Path, root: Path) -> tuple[list[Path], int]:
    """``<run>/doc-sections/`` — what the model reads of each document of ``--docs``: the text with every value that reads as a password hidden, line by line; with the copies,
    how many lines had something hidden."""
    from tools.run_scan import docs_entries  # up the layers: run_scan reaches this module through run_facts

    request = read_run(root)["manifest"]["scan_request"]
    copies, hidden = [], 0
    for entry in docs_entries(project, request["docs"]):
        target = root / "doc-sections" / f"check-{view_name(entry['path'], 'check')}"
        text, lines = cases_import.hide_document(entry["content"])
        atomic_write_confined_bytes_at_root(project, root, target, text.encode("utf-8"))
        copies.append(target)
        hidden += lines
    return copies, hidden


def _inputs(project: Path, root: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """``(the cases, the documents)`` as the model of the check read them: the view of the CSV and the hidden copies of the run."""
    view, copies = cases_import.cases_view(root), sorted((root / "doc-sections").glob("check-*.md"))
    if not view.is_file() or not copies:  # a submit of a run whose prepare did not write them
        cases_import.write_cases_view(project, root)
        copies = _copies(project, root)[0]
    cases = json.loads(read_confined_bytes(project, root, view) or b'{"cases": []}')["cases"]
    return cases, [(read_confined_bytes(project, root, path) or b"").decode("utf-8", "replace") for path in copies]


def size(project: Path, root: Path, files: list[Path], step: str = STEP,
         advice: str = "проверять по частям — документ по разделам (--docs путь#раздел) или выгрузка с меньшим числом кейсов") -> tuple[dict[str, Any], bool]:
    """The input of the check against the budget of a step and the window of the model, measured and recorded as the other model steps are
    (``build_context.measure``, ``step-sizes.jsonl``): over either, a warning before the model works — never a stop.  ``(the budget of the answer, over the window)``."""
    state = derive_state(root)
    limits, _note = step_size.run_limits(project, root, state, str(state["attempts"][-1]["attempt_id"]))  # the limits the run froze
    report = step_size.measure(project, files, budget=step_size.step_budget(project, limits), limits=limits)
    window = step_size.step_window(project, limits)
    if step_size.recorded_step(root, step) is None:  # a repeat of prepare adds no row
        step_size.record(project, root.name, step, {**report, "window_bytes": window})
    total, over = report["bytes"], bool(window) and report["bytes"] > int(window * WINDOW_SHARE)
    if report["fits"] and not over:
        return {"bytes": total, "budget_bytes": report["budget_bytes"], "fits": True, "hint": None}, False
    limit = f"окна модели ({window} Б, limits.step_window_bytes)" if over else f"бюджета шага ({report['budget_bytes']} Б, limits.step_input_bytes)"
    return {"bytes": total, "budget_bytes": report["budget_bytes"], "fits": False, "human": human_for("STEP_OVER_WINDOW" if over else step_size.OVER_BUDGET, "check"),
            "hint": f"вход проверки {total} Б велик для {limit}: {advice}"}, over


def ask(root: Path, step: Mapping[str, Any]) -> dict[str, Any]:
    """What the model reads for the check of cases and what it answers; the copies are written while the step waits for its answer."""
    from tools.run_scan import docs_entries  # up the layers: run_scan reaches this module through run_facts

    project = project_of(root)
    request = read_run(root)["manifest"]["scan_request"]
    said: list[str] = []
    if step["done"]:
        state = derive_state(root)
        restore_text(root, state, str(state["attempts"][-1]["attempt_id"]))  # a repeat of submit writes the file that failed
        documents = [root / "doc-sections" / f"check-{view_name(entry['path'], 'check')}" for entry in docs_entries(project, request["docs"])]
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
        asked["budget"], over = size(project, root, [cases_import.cases_view(root), *documents, ROLE_FILE])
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


def bind(root: Path, attempt_id: str, name: str, value: Mapping[str, Any], kind: str, label: str) -> None:
    data = json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
    bind_bytes(root, attempt_id, root / name, data, digest="sha256:" + hashlib.sha256(data).hexdigest(), kind=kind, label=label)


def take(root: Path, value: Any, dry_run: bool) -> dict[str, Any]:
    """Record the page of the check and what the code sorted of it: a file of the run bound to the journal, once."""
    page = _page(value)
    if not dry_run:
        attempt_id = str(derive_state(root)["attempts"][-1]["attempt_id"])
        project = project_of(root)
        cases, documents = _inputs(project, root)
        found = case_audit.sort_out(check_page.readable(page)[0], cases, documents)
        if found["items"]:
            atomic_write_confined_bytes_at_root(project, root, root / "doc-sections" / PACK_NAME,
                                                json.dumps(case_audit.pack(found, cases, documents), ensure_ascii=False, indent=1).encode("utf-8"))
        bind(root, attempt_id, ANSWER_FILE, {"attempt_id": attempt_id, "page": page, "found": found}, CHECK_ANSWER_KIND, "check answer")
        _write_text(project, root, page)
        if found["items"]:
            return {"answered": True, "note": "замечания перепроверяет свежий субагент: prepare --stage check:second --fresh-context yes, ему read и answer_slot; субагента нет — сразу finish"}
    return {"answered": True}


def ask_second(root: Path, step: Mapping[str, Any]) -> dict[str, Any]:
    """What the fresh subagent reads to look at the remarks again: the pack the code made at the answer of the first step."""
    pack = root / "doc-sections" / PACK_NAME
    asked: dict[str, Any] = {"read": {"pack": str(pack), "role_files": [str(SECOND_ROLE)]}}
    if not step["done"]:
        state = derive_state(root)
        if is_checked(state["events"], str(state["attempts"][-1]["attempt_id"])):
            raise ValueError(RUN_CHECKED)
        asked["budget"], over = size(project_of(root), root, [pack, SECOND_ROLE], SECOND_STEP)
        if over:
            asked["for_human"] = asked["budget"]["human"]
    return asked


def take_second(root: Path, value: Any, dry_run: bool) -> dict[str, Any]:
    """Record the verdicts of the second look: one for each remark of the pack, a file of the run bound to the journal."""
    state = derive_state(root)
    attempt_id = str(state["attempts"][-1]["attempt_id"])
    first = recorded(root, state, attempt_id)
    if first is None:
        raise unbound(ANSWER_FILE)
    given = case_audit.verdicts(value, [item["id"] for item in first["found"]["items"]])
    if not dry_run:
        bind(root, attempt_id, SECOND_FILE, {"attempt_id": attempt_id, "verdicts": given}, CHECK_SECOND_KIND, "check second")
    return {"answered": True}


def _requirements_by_code(root: Path) -> None:
    """The requirements of the change as the code composes them, recorded once: the lines of what does not apply come from them.  No model is asked."""
    from tools.model_steps import openspec_marker_requirements  # read only for a check of a change

    openspec_marker_requirements(root, str(derive_state(root)["attempts"][-1]["attempt_id"]))


def ask_change(root: Path, step: Mapping[str, Any]) -> dict[str, Any]:
    """What the model reads for the check of the change; the two files are written while the step waits for its answer."""
    folder = root / "doc-sections"
    asked: dict[str, Any] = {"read": {"base": str(folder / BASE_FILE), "change": str(folder / ITEMS_FILE), "role_files": [str(CHANGE_ROLE_FILE)]}}
    if step["done"]:
        return asked
    project = project_of(root)
    name, composed = _composed(root)
    _requirements_by_code(root)
    hidden = composed["hidden"]
    for file, text in ((BASE_FILE, _base_text(composed)), (ITEMS_FILE, _items_text(name, composed))):
        text, lines = hide_document(text)  # the texts of the requirements are clean already, their names are not
        hidden += lines
        atomic_write_confined_bytes_at_root(project, root, folder / file, text.encode("utf-8"))
    asked["budget"], over = size(project, root, [folder / BASE_FILE, folder / ITEMS_FILE, CHANGE_ROLE_FILE], CHANGE_STEP, "разделить изменение на два поменьше")
    said = [asked["budget"]["human"]] if over else []
    if hidden:
        said.append(HIDDEN_DOCS.format(hidden))
    if said:
        asked["for_human"] = " ".join(said)
    return asked


def take_change(root: Path, value: Any, dry_run: bool) -> dict[str, Any]:
    """Record the answer of the check of the change and what the code made of it: a file of the run bound to the journal, once."""
    from tools.model_steps import openspec_code_lines  # read only for a check of a change

    name, composed = _composed(root)
    rows = answer_rows(value, len(composed["items"]))
    if not dry_run:
        _requirements_by_code(root)  # recorded by prepare: here for a submit that came without it
        state = derive_state(root)
        attempt_id = str(state["attempts"][-1]["attempt_id"])
        project = project_of(root)
        found = _sorted(composed, rows)
        wanted = {(area, title) for area, title in composed["wanted"]}
        cases = _stale(project, root, wanted, {(area, title) for area, title in found.pop("contradicted")}, composed["missing"])
        said = openspec_code_lines(root, attempt_id)
        lines = [line for line in said if line.startswith((DISPUTED, PARTIAL))]
        unread = [line for line in said if UNREAD in line or UNCLOSED in line]  # said in the first words: the model saw none of these lines
        record = {"attempt_id": attempt_id, "change": name, "areas": composed["areas"], "requirements": len(composed["requirements"]), "lines": lines, "found": found,
                  "points": composed["points"], "missing": composed["missing"], "cases": cases, **({"unread": unread} if unread else {})}
        bind(root, attempt_id, ANSWER_FILE, record, CHECK_ANSWER_KIND, "check answer")
    return {"answered": True}


def close(root: Path, attempt_id: str) -> dict[str, Any]:
    """``finish`` of a check run whose step has its answer: the mark (written once) and the facts of the outcome."""
    if not is_checked(derive_state(root)["events"], attempt_id):
        bind(root, attempt_id, RESULT_FILE, {"attempt_id": attempt_id, **OUTCOME}, CHECK_KIND, "check result")
    return dict(OUTCOME)
