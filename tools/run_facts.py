"""The facts of a run: what its journal and receipts say, read only — the one computation that status, finish, the report and the
execution commands show (v0.8, C1).  Nothing here prints, runs a step or names the next command: ``run_scan`` names it
(``_durable_status``, with ``tools.stages``) and ``run_pipeline`` prints it."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any, Mapping, Sequence

from tools import check_run, execution_gate, output_guard, set_trust, stages
from tools.change_check import of_run as change_of_run
from tools.check_run import ANSWER_FILE, OUTCOME, RESULT_FILE, SECOND_FILE, second_pending
from tools.confined_output import is_reparse
from tools.fixes import envelope_human
from tools.json_cli import jsonl_lines
from tools.model_records import automation_artifact, run_pack
from tools.names import PROFILE_CASES_ONLY, plural
from tools.names import VERDICT_ACCEPTED, VERDICT_REJECTED
from tools.run_journal import REPAIR_GENERATOR, REPAIR_REVIEWER, REPAIR_STAGES  # the stages after the result: the circle of the repair
from tools.run_journal import CHECK_ANSWER_KIND, CHECK_SECOND_KIND, check_kind, is_checked
from tools.run_receipts import publication_in  # the receipts the journal publishes, from the file that owns them
from tools.run_store import project_of
from tools.stages import (AUTOMATION, AUTOMATION_REVIEW, CHECK, CLOSURE, DRIFT, GENERATOR, HUMAN_RUN, MARKER, MATERIALIZE, REVIEW, REVIEW_ANSWER, SCAN,
                          answer_of)
from tools.zephyr_csv import STAYED, nothing_to_load
from tools.zephyr_template import GONE, NO_FIELDS, THREE_STEPS, empty_fields_words, files_to_load, gone_why, not_built_words, read_template

if TYPE_CHECKING:
    from tools.zephyr_fates import Advice


def _exclusion_summary(run_root: Path, attempt: Mapping[str, Any]) -> dict[str, Any] | None:
    """What the scan left out, for a person; derived from the attempt's frozen inventory, never stored."""
    from tools.run_journal import frozen_baseline
    from tools.project_inventory import read_inventory_receipt
    from tools.scan_rules import exclusion_summary

    root = Path(run_root)
    try:
        baseline = frozen_baseline(root, attempt)
        inventory = read_inventory_receipt(project_of(root), root, root / "inventories" / (str(baseline["inventory_digest"]).removeprefix("sha256:") + ".json"))
    except (KeyError, OSError, ValueError):
        return None
    return exclusion_summary(inventory["exclusions"], str(attempt.get("module") or "."))


def step_line_of(root: Path, profile: object, state: object, stage: object, journal: Mapping[str, Any] | None = None) -> str | None:
    """«Шаг N из M» of a run of ``profile`` that waits at ``stage`` in ``state`` (``stages.step_line``), with the part of the cases from the published plan where the caller
    has the ``journal`` of the run; None for a check run, whose steps are its own (only reads)."""
    from tools.run_receipts import read_attempt_receipt_with_state  # up the layers

    if check_run.kind_of(root):
        return None
    part = None
    if journal is not None and str(stage or "").startswith("tc-generator:"):
        try:
            attempt_id = str(journal["attempts"][-1]["attempt_id"])
            receipt = read_attempt_receipt_with_state(root.parents[1], root, journal, attempt_id, "batch-plan", "ARTIFACT_PUBLISHED")
            names = [f"tc-generator:{row['batch_id']}" for row in receipt["record"]["plan"]["batches"]]
            part = (names.index(str(stage)) + 1, len(names)) if stage in names else None
        except (OSError, KeyError, IndexError, TypeError, ValueError):  # a plan that does not read names no part
            part = None
    return stages.step_line(profile == execution_gate.LOCAL_PILOT, str(state), stage, part)


def _batches_all_answered(root: Path, attempt_id: str, responses: Sequence[Mapping[str, Any]]) -> bool:
    """Whether every batch of the published plan has its answer in the journal (only reads; an unreadable plan is «not yet»)."""
    from tools import run_receipts

    try:
        batches = run_receipts.read_attempt_receipt(root, attempt_id, "batch-plan", "ARTIFACT_PUBLISHED")["record"]["plan"]["batches"]
        return bool(batches) and {f"tc-generator:{row['batch_id']}" for row in batches} <= {row.get("stage_instance_id") for row in responses}
    except (OSError, KeyError, TypeError, ValueError):
        return False


def _quarantine_summary(run_root: Path, attempt_id: str) -> dict[str, Any]:
    """What the FAIL closure did to the generated tests, read from the attempt's disposition receipt."""
    from tools import run_receipts

    try:
        rows = run_receipts.read_attempt_receipt(run_root, attempt_id, "disposition-receipt", "ARTIFACT_PUBLISHED")["record"]["payload"]["files"]
    except (KeyError, OSError, TypeError, ValueError):
        return {}
    quarantine = [
        {"file": row["path"], "method": item["method"], "ref": item["ref"], "message": item["message"],
         **{key: item[key] for key in ("kind", "failed_rows", "disabled_passed_rows") if key in item}}  # the kind of the failure and a group method's rows
        for row in rows if row.get("disposition") == "QUARANTINED" for item in row["quarantine"]
    ]
    left, removed = ([row["path"] for row in rows if row.get("reason_code") == "QUARANTINE_UNRESOLVED" and (row.get("disposition") == "RETAINED") is kept] for kept in (True, False))
    if not quarantine and not left and not removed:
        return {}
    said = [f"упавшие тесты в этих файлах пометить не удалось, файлы оставлены в проекте как есть: {', '.join(left)}"] if left else []
    if removed:  # a run closed by 0.11
        said.append(f"упавшие методы не удалось однозначно сопоставить с отчётом ingest, поэтому сгенерированные файлы убраны целиком, включая прошедшие тесты: {', '.join(removed)}")
    return {"quarantine": quarantine, **({"quarantine_unresolved": "QUARANTINE_UNRESOLVED: " + "; ".join(said)} if said else {})}


_KEPT_DISPOSITIONS = frozenset({"RETAINED", "QUARANTINED", "PRESERVED_EXECUTION_UNKNOWN", "PRESERVED_CONTENT_CONFLICT",
                                 "PRESERVED_CLEANUP_CONFLICT"})


def _style_notes(project: Path, run_root: Path, attempt_id: str) -> dict[str, str]:
    """The project's style checks the selected-tests run skipped and how to format the files left in the project."""
    if not execution_gate.mode_b_available():
        return {}  # a delivery of cases has no build and no style checks to report
    adapters = execution_gate.load_mode_b("execution_adapters")
    from tools import run_journal, run_receipts
    from tools.project_inventory import read_execution_baseline

    try:
        attempt = next(row for row in run_journal.derive_state(run_root)["attempts"] if row.get("attempt_id") == attempt_id)
        baseline = read_execution_baseline(Path(project), Path(run_root), Path(run_root) / "baselines" / (str(attempt["baseline_digest"]).removeprefix("sha256:") + ".json"))
        project_root = Path(project).resolve()
        module_root = project_root if attempt["module"] == "." else project_root.joinpath(*str(attempt["module"]).split("/"))
        adapter_id = str(baseline["adapter_id"])
        runtime = str(baseline[{adapters.PYTEST: "interpreter_path", adapters.SYSTEM_MAVEN: "executable_path"}.get(adapter_id, "wrapper_path")])
        executable = runtime if adapter_id == adapters.SYSTEM_MAVEN else str(module_root / runtime)
        try:
            rows = run_receipts.read_attempt_receipt(run_root, attempt_id, "disposition-receipt", "ARTIFACT_PUBLISHED")["record"]["payload"]["files"]
        except (KeyError, OSError, TypeError, ValueError):
            rows = []
        kept = tuple(str(row["path"]) for row in rows if row.get("disposition") in _KEPT_DISPOSITIONS)
        return adapters.style_notes(adapter_id, executable, adapters.project_style_checks(project_root, module_root), kept)
    except (KeyError, OSError, StopIteration, TypeError, ValueError):  # a hint never fails the step
        return {}


def execution_payload(run_root: Path, attempt_id: str) -> Any:
    """The payload of the execution receipt of an attempt (a receipt that is not there raises, as ``read_attempt_receipt`` does): the one reading of it for the hints."""
    from tools import run_receipts

    return run_receipts.read_attempt_receipt(run_root, attempt_id, "execution-receipt", "ARTIFACT_PUBLISHED")["record"]["payload"]


def _report_mismatch(run_root: Path, attempt_id: str) -> dict[str, str]:
    """Why an UNKNOWN run could not match its JUnit report, and the fix — never the report text.

    A testcase whose method is selected but whose classname is none of that method's selected classes is what a class
    display name does (Surefire writes it as the classname); the hint names the selected classes only."""
    if not execution_gate.mode_b_available():
        return {}  # a delivery of cases has no test report to match
    parse_junit_bytes, selected_classes_renamed = execution_gate.from_mode_b("run_tests", "parse_junit_bytes", "selected_classes_renamed")

    try:
        payload = execution_payload(run_root, attempt_id)
        if payload.get("verdict") != "UNKNOWN" or not any(row.get("kind") == "JUNIT_INVALID" for row in payload.get("process_evidence", [])):
            return {}
        execution = payload["execution"]
        classes: set[str] = set()
        for row in execution["artifact_evidence"]:
            relative = Path(str(row.get("path", "")))
            if row.get("kind") != "native_report" or relative.is_absolute() or relative.parts[:2] != ("artifacts", attempt_id) or ".." in relative.parts:
                continue
            # audit U4: the reading of run_tests, the one of the verdict
            classes |= selected_classes_renamed(parse_junit_bytes((Path(run_root) / relative).read_bytes()), execution["selectors"])
    except (AttributeError, KeyError, OSError, TypeError, ValueError):  # a hint never fails the step
        return {}
    if not classes:
        return {}
    return {
        "report_mismatch": (f"отчёт JUnit не сопоставлен с тестами: методы класса {', '.join(sorted(classes))} записаны в отчёт "
                            "под другим classname — так делает @DisplayName на классе теста"),
        "report_fix": "убери @DisplayName с класса и методов теста и начни новый прогон тем же scan",
    }


_FAILED_NAMED = 20  # the failed methods the line of ``ingest`` names; the rest are counted


def _run_numbers(run_root: Path, attempt_id: str) -> dict[str, str]:
    """``for_human`` of ``ingest`` after a run by reports that gave a verdict: the numbers of the reports and the failed methods, for the
    human to hold against the output of their own build — a report rewritten in the project is accepted, that output is out of its reach."""
    if not execution_gate.mode_b_available():
        return {}
    from tools import run_journal

    method_name = execution_gate.from_mode_b("quarantine", "method_name")[0]
    try:
        payload = execution_payload(run_root, attempt_id)
        if payload["verdict"] not in ("PASS", "FAIL") or payload["execution_source"]["statement"] != "reports":
            return {}
        stats = payload["stats"]
        automation = automation_artifact(Path(run_root), run_journal.derive_state(run_root)["events"])
        names = {(row["file_id"], row["symbol_id"]): method_name(row["locator"]) for row in automation["artifacts"]["generated_symbols"]}
        failed = [names[row["file_id"], row["symbol_id"]] for row in payload["execution_evidence"] if row["status"] in ("FAILED", "ERROR")]
        more = f" и ещё {len(failed) - _FAILED_NAMED}" if len(failed) > _FAILED_NAMED else ""
        named = f"; упали: {', '.join(failed[:_FAILED_NAMED])}{more}" if failed else ""
        return {"for_human": f"По отчётам пакета: тестовых методов {stats['total']}, прошли {stats['passed']}, упали {stats['failed'] + stats['errors']}, "
                             f"пропущены {stats['skipped']}{', нестабильных ' + str(stats['flaky']) if stats.get('flaky') else ''}{named}. Сверьте с выводом вашей сборки."}
    except (AttributeError, KeyError, OSError, TypeError, ValueError):  # a hint never fails the step
        return {}


def _last_refusal(root: Path, events: Sequence[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """The last line of ``refusals.jsonl`` a ``COMMAND_REFUSED`` event of the journal confirms by the sha256 of the line (as ``run_report.refusals``
    checks them: a line no event confirms is not believed); None without one."""
    raw = jsonl_lines(root / "refusals.jsonl")
    if raw is None:
        return None
    lines = {"sha256:" + hashlib.sha256(line).hexdigest(): line for line in raw}
    for event in reversed(events):
        line = lines.get(str(event.get("artifact_digest"))) if event.get("event_type") == "COMMAND_REFUSED" else None
        try:
            row = json.loads(line) if line is not None else None
        except ValueError:
            continue
        if isinstance(row, Mapping) and isinstance(row.get("code"), str):
            return row
    return None


def numbers_said(numbers: Sequence[int], accepted: int) -> str:
    """Where the variants of a group share a number «ТК-n», the count of the cases and the last number differ: both are said, inside the brackets of the count.  *numbers* — of each accepted case."""
    found = sorted(set(numbers))
    if len(numbers) != accepted or not found or len(found) == accepted:
        return ""
    return f"; на странице приёмки это ТК-{found[0]}…ТК-{found[-1]}: у части кейсов — варианты"


def zephyr_advice(project: Path, root: Path, attempt_id: str, state: Mapping[str, Any] | None, document: Mapping[str, Any], acceptance: Mapping[str, Any], zephyr: Mapping[str, Any]) -> Advice | None:
    """The advice of the set (``zephyr_fates.advice``) where there is more than one thing a person may have loaded, or the one thing is that nothing is loaded yet (``Column.new_only``);
    None otherwise, and where the facts do not read: a word about the file never fails a command."""
    from tools.zephyr_fates import advice  # the advice is above this module: up the layers only inside a function

    try:
        found = advice(project, root, attempt_id, state, document, acceptance, zephyr)
    except (KeyError, OSError, TypeError, ValueError):
        return None
    return found if len(found.columns) > 1 or any(column.new_only for column in found.columns) else None


def human_summary(acceptance: Mapping[str, Any], csv: str | None, present: bool, zephyr: Mapping[str, Any] | None = None, said: Sequence[str] = (), sent_back: str | None = None,
                  readable: str | None = None, numbers: Sequence[int] = ()) -> str:
    """The outcome of the review of a set of cases for a person (``human_summary`` of finish and status).  *zephyr* — ``zephyr_template_export.zephyr_file`` of the set: the file to load is the
    one it decides (``files_to_load``) — the file by the template where the template is set, said to be still to build where it is not built — and where the template is not set the file is said to
    have empty fields and the steps to fill them; *said* — the advice as ``zephyr_words.render`` prints it for the chat: where there is one, what to load depends on what was loaded before and no line here says it;
    *sent_back* — of a set rejected whole, the file of its cases with the words of the reviewer; *readable* — of a set whose CSV is gone, the file to read it in;
    *numbers* — «ТК-n» of each accepted case, said beside the count where variants share one (a choice of the person gives its own counts)."""
    total, accepted = acceptance["generated"], acceptance["accepted"]
    if acceptance["outcome"] == "REWORK":
        why = (f"ревью отклонило {acceptance['removed']} из {total} (больше допустимой доли)" if acceptance.get("reason") == "OVER_SHARE"
               else "замечание ревьюера относится ко всему набору")
        said = f"Кейсы требуют доработки: {why}, файл для Zephyr не создан."
        return said if sent_back is None else f"{said} Кейсы с замечаниями — {sent_back}: прочтите их, поправьте документ, если дело в нём, и скажите агенту начать новый прогон."
    whole = acceptance["outcome"] == "ACCEPTED_WHOLE"
    left = total - accepted
    out = f"{left} {plural(left, 'не вошёл в файл (отклонён ревью или снят', 'не вошли в файл (отклонены ревью или сняты', 'не вошли в файл (отклонены ревью или сняты')} вместе со своей группой)"
    count = f"{accepted} из {total}" + ("" if ((zephyr or {}).get("choice") or {}).get("state") == "applied" else numbers_said(numbers, accepted))
    head = f"Кейсы приняты ({count})" if whole else f"Кейсы приняты частично ({count}): {out}"
    if not present:
        return f"{head}. {GONE}: {gone_why({'csv': csv, 'read': readable})}." if csv else f"{head}. {GONE}."
    rejected = "" if whole else f", отклонённые — {str(csv).removesuffix('.zephyr-scale.csv')}.REJECTED-CASES.html"
    state, template = (zephyr or {}).get("state"), (zephyr or {}).get("template")
    load = files_to_load(zephyr)[0] if zephyr else csv  # no state read: the file of the set, as it lies
    fields = f"(поля — из {'шаблона ' + template if template else 'вашего шаблона'})"
    after = _no_fields(zephyr) if state == "none" else " " + _not_built(zephyr) if state == "set" else ""
    after += f" {empty}" if (empty := empty_fields_words(zephyr or {})) else ""
    choice = (zephyr or {}).get("choice")
    if choice and choice["state"] == "broken":  # the file of the choice is not the one the package wrote: no file is offered
        return f"{head}. {choice['words']}"
    if broken := (zephyr or {}).get("broken"):
        return f"{head}. {broken}"
    after += f" {zephyr['edited']}" if (zephyr or {}).get("edited") else ""
    applied = choice if choice and choice["state"] == "applied" else None  # the person took cases out: the words of a choice carried from an earlier run come first
    if (zephyr or {}).get("in_file") == 0:
        return f"{head}{rejected}. {applied['words'] if applied else nothing_to_load(zephyr['stayed'])}"
    if not applied and (stayed := (zephyr or {}).get("stayed")):
        after += " " + STAYED.format(count=stayed)
    before, beside = (f"{applied['words']} ", "") if applied and applied["carried"] else ("", f" {applied['words']}" if applied else "")
    if said:
        first, last = (after.strip(), "") if state == "set" else ("", after.strip())  # files that are not there yet are said before the rows that name them
        return "\n".join([f"{before}{head}{rejected}.{beside}", *([first] if first else []), *said, *([last] if last else [])]).rstrip()
    if applied:
        fields_said = "" if state == "none" else " " + fields
        return f"{before}{head}.{beside} {'Набор для импорта в Zephyr' if state == 'set' else 'Файл для Zephyr готов'}: {load}{fields_said}{rejected}.{after}"
    ready = f"{head}{',' if whole else ';'} файл для Zephyr готов: "
    if state == "built":
        return f"{ready}{load} {fields}{rejected}.{after}"
    if state == "set":
        stayed_said = f" {STAYED.format(count=zephyr['stayed'])}" if zephyr.get("stayed") else ""
        empty_said = f" {empty}" if (empty := empty_fields_words(zephyr)) else ""
        return f"{head}. Набор для импорта в Zephyr: {load} {fields}{rejected}. {_not_built(zephyr)}{stayed_said}{empty_said}"
    return f"{ready}{load}{rejected}.{after}"


def _not_built(zephyr: Mapping[str, Any]) -> str:
    """The words of a file by the template that is not built yet, as ``finish`` and ``status`` say them: the agent builds it (the command is in the report and in the answer of the key)."""
    return not_built_words(zephyr, str)


def _no_fields(zephyr: Mapping[str, Any] | None) -> str:
    """The words after a file for Zephyr whose fields are empty (no template), with a space before them; nothing where the template is set or is not known."""
    return f" {NO_FIELDS} {THREE_STEPS}" if (zephyr or {}).get("state") == "none" and not zephyr.get("filled") else ""


def gone_file(project: Path, csv: Path | None) -> dict[str, Any] | None:
    """``{"csv", "read"}`` of an accepted set whose CSV does not lie there (``zephyr_template.gone_why``), the paths from the project; ``None`` where it does, or where the set has none."""
    if csv is None or csv.is_file():
        return None
    read = csv.with_name(csv.name.removesuffix(".zephyr-scale.csv") + ".html")
    base = Path(project).resolve()
    return {"csv": Path(os.path.relpath(csv, base)).as_posix(), "read": Path(os.path.relpath(read, base)).as_posix() if read.is_file() else None}


def _with_reasons(said: str, found: Sequence[Mapping[str, Any]]) -> str:
    """The line with why the set is not ready to load, by the one list the report and the page read (``set_trust.reasons``)."""
    if not found:
        return said
    if found[0]["code"] == "CLOSING_INVALID":
        return "{}: {}.".format(*set_trust.said(found, {}))
    return said if found[0]["code"] in set_trust.HOLDS else said + reasons_tail(found)  # a file that is gone or was changed the line has said


def reasons_tail(found: Sequence[Mapping[str, Any]]) -> str:
    """What the line of the outcome adds of the reasons: that a part of the set was not taken it has said itself."""
    why = set_trust.said(found, {}, without=("NOT_WHOLE",))[1]
    return f" Перед загрузкой просмотрите кейсы: {why}." if why else ""


PACK_REPLACED = "После начала этого прогона пакет заменили: прогон начинала другая его версия."


def _shares_numbers(document: Mapping[str, Any]) -> bool:
    """Whether variants of the set can share a number «ТК-n»: only a set with groups can; without them the numbers are all distinct, and nothing is read for them."""
    from tools.canonical_document import param_groups  # the canon: taken where it is asked, as the other words of this module

    return bool(param_groups(dict(document)))


def pack_replaced(root: Path, attempt_id: str | None, state: Mapping[str, Any] | None = None) -> bool:
    """Whether the package was replaced after the run began, by the requests of its models that record it (``skill_pack_digest``: the marking and the reused answers): two of them differ,
    or — while the run goes on — the package that runs now is not that of the last one.  A closed run is judged by its records alone: the package of today is no part of it.  Said, the run is
    refused for nothing of it.  Nothing where the attempt, the journal or a request does not read, or none records a package.  *state*: the journal the caller has derived."""
    from tools import model_inputs, model_records, run_journal  # the fingerprint of this package is the requests' of the model: up the layers only inside a function

    if not attempt_id:
        return False
    try:
        state = run_journal.derive_state(root) if state is None else state
        recorded = [model_records.read_model_request(root, str(attempt_id), str(event["stage_instance_id"]), str(event["artifact_digest"]), state).get("skill_pack_digest")
                    for event in state["events"] if event.get("attempt_id") == attempt_id and event["event_type"] == "MODEL_REQUESTED"]
        over = run_journal.is_closed(state) or run_journal.is_left(state["events"], str(attempt_id))
    except (KeyError, OSError, TypeError, ValueError):
        return False
    packs = [value for value in recorded if isinstance(value, str)]
    if len(set(packs)) > 1:
        return True
    here = model_inputs.skill_pack_digest()
    return bool(packs) and not over and here is not None and packs[-1] != here


def _human_summary_read(project: Path, root: Path, attempt_id: str, state: Mapping[str, Any] | None, found: tuple[Mapping[str, Any], Mapping[str, Any], Path | None],
                        zephyr: Mapping[str, Any] | None, advised: Sequence[str], found_reasons: Sequence[Mapping[str, Any]] = ()) -> dict[str, str]:
    from tools.canonical_document import awaiting_said  # the words of a requirement without a case: the canon's
    from tools.openspec_scope import summary_tail
    from tools.model_steps import openspec_code_lines

    acceptance, document, csv = found
    try:
        shown = None if csv is None else csv.relative_to(Path(project).resolve()).as_posix()
    except ValueError:
        shown = str(csv)
    present = csv is not None and csv.is_file()
    sent_back = ((acceptance.get("files") or {}).get("rejected") or "").partition(",")[0] if acceptance["outcome"] == "REWORK" else ""
    sent_back = (Path(root).resolve() / sent_back).relative_to(Path(project).resolve()).as_posix() if sent_back else None
    gone = None if present else gone_file(project, csv)
    numbers: list[int] = []
    if document and acceptance["outcome"] != "REWORK":
        from tools.orchestrate_test_case_revision import shown_numbers  # the review is above this module: up the layers only inside a function
        from tools.review_canaries import recorded_answer  # the answer of the review, read with the journal at hand

        try:
            if _shares_numbers(document):
                numbers = list(shown_numbers(root, attempt_id, document, recorded_answer(root, attempt_id, state)).values())
        except (AttributeError, IndexError, KeyError, OSError, TypeError, ValueError):  # a word about the numbers never fails the command
            pass
    said = human_summary(acceptance, shown, present, zephyr, advised, sent_back, gone and gone["read"], numbers)
    if waiting := acceptance.get("awaiting"):  # no case and no word of being covered: they wait for the analyst
        said += f" Без кейса, ждут ответа аналитика: {awaiting_said(waiting)} — вопросы в questions-for-analyst.md."
        if disputed := [row for row in waiting if row.get("disputed")]:  # the reviewer's words are in report.md: here only that there is a dispute
            said += (f" Ревьюер спорит: по {awaiting_said(disputed)} исход, по его мнению, в документе задан (его слова — в report.md). "
                     "Ответьте на вопрос в документе или в файле ответов otvety.md и повторите прогон: требование снова получит генератор.")
    said = _with_reasons(said, found_reasons)
    from tools.carry import OTHER_VERSION, of_another_version  # the carry is above this module: up the layers only inside a function

    if of_another_version(root, attempt_id):
        said = f"{said} {OTHER_VERSION}"
    if (choice := (zephyr or {}).get("choice")) and choice["state"] == "ignored":  # a record of a choice that is not applied: said after the line of the whole set
        said = f"{said} {choice['words']}"
    elif choice and choice["state"] == "lost":  # the choice of an earlier run did not carry: said first
        said = f"{choice['words']} {said}"
    said = summary_tail(said, openspec_code_lines(root, attempt_id, state))  # the tail of a change only
    return {"human_summary": f"{said} {PACK_REPLACED}" if pack_replaced(root, attempt_id, state) else said}


def _journal(root: Path) -> Mapping[str, Any]:
    from tools.run_journal import derive_state  # the journal (its owner, not the facade), taken where the line needs it

    return derive_state(root)


def _accepted(root: Path, attempt_id: str) -> tuple[Mapping[str, Any], Mapping[str, Any], Path | None] | None:
    """The outcome of the review of the run, its document and the CSV of the set (the path it has, whether it lies there or not); ``None`` before a verdict or where the journal does not read."""
    from tools.orchestrate_test_case_revision import acceptance_summary  # the module of the journal of the cases: read where the outcome is asked
    from tools.accepted_set import read_effective_canonical_if_present  # the journal, taken where it is read
    from tools.review_canaries import recorded_answer  # the answer of the review, the same

    try:
        acceptance = acceptance_summary(root, attempt_id, recorded_answer(root, attempt_id))
        effective = read_effective_canonical_if_present(root, attempt_id) if acceptance else None
    except (KeyError, OSError, TypeError, ValueError):  # a line for a person never fails the command
        return None
    if acceptance is None:
        return None
    document = (effective or {}).get("document") or {}
    return acceptance, document, (root / "published" / f"{document['document_id']}.r{document['revision']}.zephyr-scale.csv" if document else None)


def _new_only(project: Path, root: Path, attempt_id: str, document: Mapping[str, Any], state: Mapping[str, Any] | None) -> tuple[str | None, int] | None:
    """Of a run that carries cases: its second CSV (the path from the project; ``None`` where there is not exactly one of the set — none written, none by a package before, two of a cut run and
    its repeat) and the number of its cases; ``None`` for a run that carries none.  The file is looked for by its name — the start of the CSV of the set — in the folder: nothing of the carry is read."""
    from tools.carry import NEW_ONLY, NEW_ONLY_BEFORE, carries, new_only_file_changed  # the carry is above this module: up the layers only inside a function

    if not document or not carries(root, attempt_id, state):
        return None
    bases = [f"{document['document_id']}.r{document['revision']}.zephyr-scale.{part}-" for part in (NEW_ONLY, NEW_ONLY_BEFORE)]
    found = sorted((path, int(count)) for base in bases for path in (root / "published").glob(f"{base}*.csv") if (count := path.name.removeprefix(base).removesuffix(".csv")).isdigit())
    if len(found) != 1:  # none, or a cut run and its repeat: which one is the latest is no knowledge
        return None, 0
    path, count = found[0]
    if new_only_file_changed(root, attempt_id, path, state):  # not the file the package wrote: no word of loading it (the report says why)
        return None, 0
    try:
        return path.relative_to(Path(project).resolve()).as_posix(), count
    except ValueError:
        return str(path), count


def _durable_status_facts(project: Path, run_root: Path, *, stage: str, status: str = "ok", **extra: Any) -> dict[str, Any]:
    from tools import accepted_set, effective_canonical, model_records, review_ledger, run_closure, run_journal, run_receipts, run_store
    from tools.project_inventory import read_execution_baseline
    from tools.revision_selection import REWORK_REVIEW_STAGE, REWORK_STAGE

    root = Path(run_root).resolve()
    run = run_store.read_run(root)
    state = run_journal.derive_state(root)
    attempt = state["attempts"][-1] if state["attempts"] else None
    result = {
        "status": status,
        "stage": stage,
        "project": str(Path(project).resolve()),
        "run_id": run["manifest"]["run_id"],
        "run_root": str(root),
        "attempt_id": attempt.get("attempt_id") if attempt else None,
        "attempt_state": attempt.get("state") if attempt else None,
        "event_count": len(state["events"]),
        "last_confirmed_stage": "run-created",
        "next_step": SCAN,
        "stop_reason": None,
        "evidence_path": str(root / "run-manifest.json"),
        "policy_profile": run["manifest"]["policy_profile"],
        **{key: run["manifest"][key] for key in ("requested_policy_profile", "execution_skipped") if key in run["manifest"]},
        **({"self_review_accepted": True} if review_ledger.self_review_accepted(root) else {}),  # at scan or at the step of the review
        **({"disposition_policy": "cleanup"} if run["authorization"].get("disposition_policy") == "cleanup" else {}),
        **(_quarantine_summary(root, attempt["attempt_id"]) if attempt else {}),
        "warnings": [], "warning_evidence_path": None, "evidence_errors": [],
        **extra,
    }
    if attempt is None:
        last = _last_refusal(root, state["events"])
        result["stop_detail"] = ("No attempt yet; an early scan failure may have no persisted cause." if last is None else
                                 f"Попытки ещё нет; последний отказ этого прогона: {last['code']} ({last.get('command')}, {last.get('at')}).")
        if last is not None:
            result["stop_human"] = envelope_human(last["code"])
        return result
    summary = _exclusion_summary(root, attempt)
    if summary is not None:
        result["exclusion_summary"] = summary
    attempt_id = attempt["attempt_id"]
    check = check_kind(run["manifest"])
    shape = "change" if check == "doc" and change_of_run(root) else check  # a check of a change asks its own step, and no marking
    events = [row for row in state["events"] if row.get("attempt_id") == attempt_id]
    confirmed: list[tuple[int, dict[str, Any]]] = []

    def record(digest: str, label: str, next_artifact: tuple[str, str | None], path: str, **facts: Any) -> None:
        sequence = max((row["seq"] for row in state["events"] if row.get("artifact_digest") == digest and row.get("attempt_id") in (None, attempt_id)), default=0)
        confirmed.append((sequence, {"last_confirmed_stage": label, "next_step": next_artifact, "evidence_path": str(root / path), **facts}))

    def unreadable(path: str) -> None:
        result["evidence_errors"].append({"code": "EVIDENCE_UNVERIFIED", "path": str(root / path)})

    # Requirement gaps survive later empty warning arrays. Current-source drift must
    # not erase an independently valid historical terminal result.
    responses = run_journal.whole_answers(events, attempt_id)  # a response whose candidate a cut left unwritten confirms nothing: its request waits
    # a change only: until the parts are merged into the baseline, the warnings of the requirements the code wrote (the lines of the scope,
    # «Не применено» among them) — the merge takes them in (context_marker_merge), so they are shown once and to the end of the run
    marker = next((row for row in responses if row.get("stage_instance_id") == "context-marker:baseline"), None) or next(
        (row for row in responses if row.get("stage_instance_id") == "context-marker:requirements"), None)
    model_outputs = {}
    if marker:
        marker_path = f"model-stage-artifacts/{attempt_id}/{marker['artifact_digest'][7:]}.json"
        try:
            publication = model_records.read_model_stage_artifact(root, attempt_id, marker["stage_instance_id"], marker["artifact_digest"])
            model_outputs[marker["artifact_digest"]] = publication
            result["warnings"] = list(publication["artifact"]["warnings"])
            result["warning_evidence_path"] = str(root / publication["path"])
        except (OSError, KeyError, TypeError, ValueError):
            unreadable(marker_path)
    if check and is_checked(state["events"], attempt_id):  # closed by its mark: no terminal result, nothing accepted
        result.update(OUTCOME, last_confirmed_stage="checked", next_step=None, evidence_path=str(root / RESULT_FILE), stop_reason=OUTCOME["reason_code"])
        return result
    if attempt["state"] == "TERMINAL":
        terminal = run_closure.read_terminal_result(root, attempt_id)
        result.update(last_confirmed_stage="terminal", next_step=None,
                      evidence_path=str(root / "closure" / attempt_id / "terminal.json"),
                      stop_reason=terminal.get("reason_code"))
        result.update({key: terminal[key] for key in ("completion", "verification", "coverage", "accepted")})
        return result

    baseline_path = f"baselines/{attempt['baseline_digest'][7:]}.json"
    try:
        baseline = read_execution_baseline(Path(project), root, root / baseline_path)
        if baseline["digest"] != attempt["baseline_digest"]:
            raise ValueError("baseline digest mismatch")
        record(baseline["digest"], "baseline", SCAN, baseline_path)
    except (OSError, KeyError, TypeError, ValueError):
        unreadable(baseline_path)
    contexts = [row for row in events if row["event_type"] == "CONTEXT_SELECTED"]
    if contexts:
        context = contexts[-1]
        path = f"context-selections/{attempt_id}/{context['artifact_digest'][7:]}.json"
        try:
            model_records.read_context_selection(root, attempt_id, context["artifact_digest"])
            record(context["artifact_digest"], "authorized-context", CHECK if shape in ("cases", "change") else MARKER, path)
        except (OSError, KeyError, TypeError, ValueError):
            unreadable(path)
    if responses:
        response = responses[-1]
        stage_id, digest = response["stage_instance_id"], response["artifact_digest"]
        path = f"model-stage-artifacts/{attempt_id}/{digest[7:]}.json"
        repair_facts: dict[str, Any] = {}  # the one word of an answer of the repair that changes no file
        try:
            publication = model_outputs.get(digest) or model_records.read_model_stage_artifact(root, attempt_id, stage_id, digest)
            next_artifact = {
                "context-marker": GENERATOR, "tc-generator": GENERATOR, "tc-reviewer": REVIEW_ANSWER, "tc-to-autotest": AUTOMATION_REVIEW,
                "autotest-reviewer": MATERIALIZE,
            }[stage_id.split(":", 1)[0]]
            if stage_id.startswith(("context-marker:requirements", "context-marker:batch-")):
                next_artifact = MARKER  # the remaining parts, then the merge by code
            if stage_id == "tc-generator:rework-1":
                next_artifact = REVIEW  # nobody reviews the rework before V7b: finish publishes r2
            elif stage_id.startswith("tc-generator:") and _batches_all_answered(root, attempt_id, responses):
                next_artifact = REVIEW  # the last answer assembled the candidate; prepare of the review publishes it from the journal
            if stage_id == REPAIR_GENERATOR:  # an answer that changes no file has no review: the closing is next
                taken = execution_gate.from_mode_b("repair_circle", "answer_of")[0](root, attempt_id) or {}  # mode B: asked only where a repair was
                if taken.get("files"):
                    next_artifact = AUTOMATION_REVIEW
                else:  # no file to review: the model called the application wrong, or its files were set aside whole — the person is told which
                    next_artifact, repair_facts = CLOSURE, {"repair_note": execution_gate.from_mode_b("repair_circle", "repair_note")[0](taken)}
            elif stage_id == REPAIR_REVIEWER:
                next_artifact = CLOSURE
            elif stage_id.startswith("autotest-reviewer:"):
                from tools.finalize_attempt import automation_next, correction_offered

                outcome = automation_next(root, attempt_id)[0]
                next_artifact = (MATERIALIZE if outcome == VERDICT_ACCEPTED
                                 else AUTOMATION if outcome == "PENDING" or correction_offered(root, attempt_id) else CLOSURE)
            if stage_id in (REPAIR_GENERATOR, REPAIR_REVIEWER):  # what the repairer wrote for the person stays in the status until the closing
                repair_facts.update(execution_gate.from_mode_b("repair_circle", "warnings_note")[0](root, attempt_id))
            if shape == "change" and stage_id.startswith("context-marker:"):  # the requirements by code: a check of a change reads no marking of the code
                next_artifact = CHECK
            elif check == "doc" and next_artifact == GENERATOR:  # a check of a document ends at its whole marking: no plan, no pause
                next_artifact = CLOSURE
            marker_done = stage_id.startswith("context-marker:") and next_artifact == GENERATOR  # the plan may wait for the human here (scope pause)
            record(digest, stage_id, next_artifact, publication["path"], **({"after_marker": True} if marker_done else {}), **repair_facts)
        except (OSError, KeyError, TypeError, ValueError):
            unreadable(path)
    if shape in ("cases", "change") and (page := next((row for row in reversed(events) if row.get("kind") == CHECK_ANSWER_KIND), None)):
        record(page["artifact_digest"], "check-answer", CHECK if shape == "cases" and second_pending(root, {"events": events}, attempt_id) else CLOSURE, ANSWER_FILE)
    if check == "cases" and (second := next((row for row in reversed(events) if row.get("kind") == CHECK_SECOND_KIND), None)):
        record(second["artifact_digest"], "check-second", CLOSURE, SECOND_FILE)
    assembly = next((row for row in reversed(events) if row["event_type"] == "CANDIDATE_PUBLISHED" and row.get("stage_instance_id") == "assembly"), None)
    if assembly:
        # The journal has the candidate digest, but its bundle path arrives with
        # reviewer evidence. Do not claim to have reread an unknown bundle here.
        confirmed.append((assembly["seq"], {
            "last_confirmed_stage": "assembly-publication-event",
            "next_step": REVIEW,
            "evidence_path": str(root / "events.jsonl"),
        }))
    ledger_events = [row for row in events if row["event_type"] == "ARTIFACT_PUBLISHED" and row.get("kind") == run_journal.LEDGER_KIND]
    aborted = False  # a review closed without a verdict leaves its request without an answer for good: nothing waits for it
    if ledger_events:
        digest = ledger_events[-1]["artifact_digest"]
        path = f"reviewer-session-ledgers/{attempt_id}/{digest[7:]}.json"
        try:
            ledger = review_ledger.read_reviewer_session_ledger(root, attempt_id, digest)
            lifecycle = review_ledger.reviewer_lifecycle_projection(ledger)
            next_artifact = REVIEW_ANSWER
            if lifecycle["pre_verdict_abort"] or lifecycle["authoritative_verdict"] == VERDICT_REJECTED:
                next_artifact, aborted = CLOSURE, lifecycle["pre_verdict_abort"]
            record(digest, "canonical-review:" + ledger["status"], next_artifact, path, stop_reason=lifecycle["abort_reason"])
        except (OSError, KeyError, TypeError, ValueError):
            unreadable(path)
    named_receipts = 0
    # These readers are read-only; the similarly named recovery helpers may write events.
    nothing = False  # the document holds no step to automate (``finalize_attempt.nothing_to_automate``)
    for kind, next_artifact in (
        ("rework-round", GENERATOR),
        ("effective-canonical", CLOSURE if attempt["policy_profile"] == PROFILE_CASES_ONLY else AUTOMATION),
        ("execution-inputs", MATERIALIZE), ("generated-delta", MATERIALIZE),
        (run_receipts.last_command_kind(state, attempt_id), HUMAN_RUN), ("execution-receipt", CLOSURE),
        ("disposition-receipt", CLOSURE), ("resume-validation", DRIFT), ("repair-input", AUTOMATION),
    ):
        path = run_receipts.receipt_target(root, attempt_id, kind)
        if not path.exists():
            if kind == "effective-canonical":  # gone where the journal recorded an accepting verdict is a named loss, not «nothing yet»
                try:
                    effective_canonical.effective_canonical_or_reason(root, attempt_id)
                except (OSError, KeyError, TypeError, ValueError):
                    unreadable(str(path.relative_to(root)))
                    named_receipts += 1
            continue
        if run_receipts.publication_in(state, attempt_id, kind) is None:
            continue  # a file the journal does not publish is no receipt and no damage (a cut command leaves one: its repeat writes it again)
        try:
            receipt = run_receipts.read_attempt_receipt_with_state(project, root, state, attempt_id, kind, "ARTIFACT_PUBLISHED")
            value, facts = receipt["record"], {}
            if kind == "effective-canonical" and next_artifact == AUTOMATION:  # no step to automate: the closing is next, whatever request of the generator an older version left
                from tools.finalize_attempt import nothing_to_automate  # the closing sits above this module

                nothing = nothing_to_automate(value, any(row["event_type"] == "MODEL_RESPONSE_RECEIVED" and row.get("attempt_id") == attempt_id and row.get("stage_instance_id") == "tc-to-autotest:r1" for row in events))
                next_artifact = CLOSURE if nothing else AUTOMATION
            if kind == "repair-input":  # the repair is the next step of an attempt that offers it; a closed circle or an answer that changes no file leaves the closing
                from tools.finalize_attempt import repair_offered  # the closing sits above this module

                next_artifact = AUTOMATION if repair_offered(root, attempt_id) and not any(row.get("stage_instance_id") in REPAIR_STAGES and row["event_type"] == "MODEL_RESPONSE_RECEIVED"
                                                                                           and row.get("attempt_id") == attempt_id for row in events) else CLOSURE
            if kind == "generated-delta" and value["delta"]["facts"]["completion"] != "COMPLETE":
                next_artifact, facts["stop_reason"] = CLOSURE, "MATERIALIZATION_INCOMPLETE"
            if kind == "execution-receipt":
                facts["verification"] = value["payload"]["verdict"]
                facts["execution_diagnostics"] = value["payload"].get("diagnostics", [])
                if value["payload"].get("execution_source"):  # a human ran the build — said wherever the result is shown
                    facts["execution_source"] = {**value["payload"]["execution_source"], "note": "результат запуска предоставлен человеком, пакет его не воспроизводил"}
            if kind == "resume-validation":
                facts["stop_reason"] = value.get("reason_code")
            record(receipt["digest"], kind, next_artifact, receipt["path"], **facts)
        except (OSError, KeyError, TypeError, ValueError):
            unreadable(str(path.relative_to(root)))
    lost = run_receipts.lost_attempt_receipts(root, state, attempt_id)
    if lost:
        # the journal bound a receipt of the attempt (its digest) and no file of the run carries that digest any more; the plan and the header
        # are named by their own path, a receipt of another kind (the list carries digests alone) by its digest
        for generator_input, receipt_kind in (("plan", "batch-plan"), ("header", "generator-header")):
            try:
                model_records.generator_input(project, root, state, attempt_id, generator_input)
            except (OSError, KeyError, TypeError, ValueError):
                unreadable(str(run_receipts.receipt_target(root, attempt_id, receipt_kind).relative_to(root)))
                named_receipts += 1
        for digest in lost[named_receipts:]:
            result["evidence_errors"].append({"code": "EVIDENCE_UNVERIFIED", "path": f"{root}: квитанция {digest} из журнала без файла"})
    for kind in ("pre_finalization_trace", "terminal"):
        path = root / "closure" / attempt_id / f"{kind}.json"
        if not path.exists() or run_receipts.publication_in(state, attempt_id, kind) is None:  # a file without its publication: a cut finish, as above
            continue
        try:
            value = run_store.read_artifact(project, root, path, kind.replace("_", " "))
            value = run_journal.read_closure_artifact(root, attempt_id, kind, value["digest"])
            facts = {"stop_reason": "FINALIZATION_INVALID"} if kind == "terminal" and not value["finalization"]["valid"] else {}
            record(value["digest"], "terminal_file" if kind == "terminal" else kind, CLOSURE, str(path.relative_to(root)), **facts)  # «terminal» says the attempt ended
        except (OSError, KeyError, TypeError, ValueError):
            unreadable(str(path.relative_to(root)))
    if confirmed:
        result.update(max(confirmed, key=lambda row: row[0])[1])
    if publication_in(state, attempt_id, "repair-input") is not None:
        result["repair_circle"] = True  # the input of a repair was published: a drift of the project is then answered by the closing (``stages.next_action``)

    def set_stands() -> bool:
        """An accepted set is there; one that does not read is evidence that does not, like every record read here."""
        try:
            return accepted_set.read_effective_canonical_if_present(root, attempt_id) is not None
        except (OSError, KeyError, TypeError, ValueError):
            name = str(run_receipts.receipt_target(root, attempt_id, "effective-canonical").relative_to(root))
            if str(root / name) not in {row["path"] for row in result["evidence_errors"]}:
                unreadable(name)
            return True

    pending = [row for row in events if row["event_type"] == "MODEL_REQUESTED" and not any(response.get("stage_instance_id") == row.get("stage_instance_id") for response in responses)
               and not (aborted and row.get("stage_instance_id") == "tc-reviewer:canonical") and not (nothing and row.get("stage_instance_id") == "tc-to-autotest:r1")
               and not (row.get("stage_instance_id") in (REWORK_STAGE, REWORK_REVIEW_STAGE) and set_stands())]  # a rework closed unfinished waits for nothing
    if pending:
        request = pending[-1]
        path = f"model-requests/{attempt_id}/{request['artifact_digest'][7:]}.json"
        try:
            model_records.read_model_request(root, attempt_id, request["stage_instance_id"], request["artifact_digest"])
            result.pop("after_marker", None)
            result.update(next_step=answer_of(request["stage_instance_id"]), pending_request_path=str(root / path))
        except (OSError, KeyError, TypeError, ValueError):
            unreadable(path)
    if result["evidence_errors"]:
        result.pop("after_marker", None)
        result.update(stop_reason="EVIDENCE_UNVERIFIED", next_step=DRIFT)
    elif attempt["state"] == "WAITING_FOR_INPUT" and result["stop_reason"] is None:
        result["stop_detail"] = "WAITING_FOR_INPUT has no persisted cause; consult the originating request."
    return result


# the receipts whose refused read status and report would pass in silence: the accepted set (a run of cases only has no other), the
# execution and the dispositions
_WARNED_KINDS = ("effective-canonical", "execution-receipt", "disposition-receipt")


def unread_record(root: Path, attempt_id: str, state: Mapping[str, Any]) -> str | None:
    """The name from the folder of the run of the first record of the attempt that does not read as the journal bound it: a receipt, else an answer of a model."""
    from tools import model_records, run_receipts  # as in ``receipts_warning``: read only where a record is lost

    events = [event for event in state["events"] if event.get("attempt_id") == attempt_id]
    for kind in dict.fromkeys(str(event["kind"]) for event in events if event["event_type"] == "ARTIFACT_PUBLISHED" and event.get("kind")):
        try:
            path = run_receipts.receipt_target(root, attempt_id, kind)
        except ValueError:  # a mark of the journal, or a file that is no receipt of the attempt
            continue
        try:
            run_receipts.read_attempt_receipt(root, attempt_id, kind, "ARTIFACT_PUBLISHED")
        except (KeyError, OSError, TypeError, ValueError):
            return path.relative_to(root).as_posix()
    for event in events:
        if event["event_type"] == "MODEL_RESPONSE_RECEIVED":
            try:
                model_records.read_model_stage_artifact(root, attempt_id, event["stage_instance_id"], event["artifact_digest"], state)
            except (KeyError, OSError, TypeError, ValueError):
                return f"model-stage-artifacts/{attempt_id}/{str(event['artifact_digest'])[7:]}.json"
    return None


def receipts_warning(project: Path, root: Path, attempt_id: str | None, state: Mapping[str, Any] | None = None) -> str | None:
    """``RUN_OF_OTHER_VERSION`` or ``RECEIPTS_UNREADABLE``: a receipt of the attempt (``_WARNED_KINDS``) is on the disk and its strict
    read refuses it, or the requirements answer the code wrote does not read, so status and report leave out what it holds — the outcome of the review, the findings, the numbers of the run
    (13 of 17 of our earlier runs of cases only do not read their accepted set).
    «Another version» only when the run recorded the fingerprint of its package (``skill_pack_digest`` of the marker's request) and it is
    not this package's; the same fingerprint, or none, says that the receipts are not read and not why (a changed or a broken file).
    A receipt the journal bound that no file carries any more is told the same way.
    Nothing when no receipt was bound and no such file is there, and nothing about the receipts of a moved project: ``PROJECT_MOVED`` says why (a receipt binds its folder).
    The requirements answer binds no folder: when it does not read, a moved project is told too."""
    from tools import model_inputs, model_records, run_journal, run_receipts, run_store

    if not attempt_id:
        return None
    unread = lost = False  # a receipt; the requirements answer of the code
    for kind in _WARNED_KINDS:
        if run_receipts.receipt_target(root, attempt_id, kind).is_file():
            try:
                run_receipts.read_attempt_receipt(root, attempt_id, kind, "ARTIFACT_PUBLISHED")
            except (KeyError, OSError, TypeError, ValueError):
                unread = True
    # the lines of the scope come from the requirements answer the code wrote (model_steps.openspec_code_lines), after the merge too, where
    # status reads it no more: changed or gone, it takes «Объём неполный» and «Не применено» out of the report - which has to say so.
    # ``state``: the journal the caller has already derived; only a run whose requirements the code answers has its answer read here
    try:
        state = state if state is not None else run_journal.derive_state(root)
    except (KeyError, OSError, TypeError, ValueError):  # a moved project, a journal that does not read: no answer to look for, the receipts above have their word
        state = {"events": []}
    unread = unread or bool(run_receipts.lost_attempt_receipts(root, state, attempt_id))  # a receipt the journal bound and no file carries: a closed run says nothing else of it
    for row in state["events"]:
        if (row.get("attempt_id"), row["event_type"], row.get("stage_instance_id")) == (attempt_id, "MODEL_RESPONSE_RECEIVED", "context-marker:requirements"):
            try:
                if model_records.openspec_marker_by_code(root):
                    model_records.read_model_stage_artifact(root, attempt_id, row["stage_instance_id"], row["artifact_digest"], state)
            except (KeyError, OSError, TypeError, ValueError):
                lost = True
    if not lost and (not unread or run_store.run_project_move(project, root) is not None):
        return None
    here = model_inputs.skill_pack_digest()
    return "RUN_OF_OTHER_VERSION" if here is not None and run_pack(root, attempt_id) not in (None, here) else "RECEIPTS_UNREADABLE"


def _count(value: Any) -> int | None:
    return value if type(value) is int else None


ZEPHYR_BASIS = "по файлу zephyr-import.json, журналом не подтверждено"


def _zephyr_import(root: Path) -> Any:
    """Only the template path and digest of the import CSV, never its values. The file has no event in the journal (the export runs after
    ``finish``, the attempt is closed): it is printed only for the template it names — the digest of the file at ``template_path`` in the project — and
    labelled as the file's."""
    try:
        if is_reparse(root / "zephyr-import.json"):  # never read through a link
            return None
        record = json.loads((root / "zephyr-import.json").read_text(encoding="utf-8"))
        shown = {key: record[key] for key in ("template_path", "template_digest", "columns_added", "rows")}
        template = output_guard.project_file(project_of(root), str(shown["template_path"]))  # its text and place first, then the bytes
        if "sha256:" + hashlib.sha256(template.read_bytes()).hexdigest() != shown["template_digest"]:
            return None
        read, added = read_template(project_of(root), shown["template_path"]), shown["columns_added"]
        header = read.header
        return {**shown, "template_path": read.path, "columns_added": [column for column in added if column in header] if isinstance(added, list) else [],  # only names the checked template has
                "rows": _count(shown["rows"]), "basis": ZEPHYR_BASIS,
                **({"columns_added_other": other} if type(other := record.get("columns_added_other")) is int and other >= 0 else {})}  # the columns the export did not name: a number only
    except (OSError, ValueError, KeyError, TypeError):
        return None


def zephyr_import_made_from(root: Path, template: str) -> bool:
    """Whether the run holds the record of an export that is valid (``_zephyr_import``: the template it names has the bytes it had) and was made from *template* — the template the settings name now."""
    record = _zephyr_import(root)
    return record is not None and str(record["template_path"]) == template.replace("\\", "/")


# Public names for run_pipeline, run_report, zephyr_template_export and the execution files: the same objects under names without an underscore (П1).
durable_status_facts = _durable_status_facts
accepted = _accepted
new_only = _new_only
human_summary_read = _human_summary_read
count = _count
zephyr_import = _zephyr_import
run_numbers = _run_numbers
quarantine_summary = _quarantine_summary
style_notes = _style_notes
report_mismatch = _report_mismatch
