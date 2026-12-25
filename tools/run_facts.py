"""The facts of a run: what its journal and receipts say, read only — the one computation that status, finish, the report and the
execution commands show (v0.8, C1).  Nothing here prints, runs a step or names the next command: ``run_scan`` names it
(``_durable_status``, with ``tools.stages``) and ``run_pipeline`` prints it."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from tools import check_run, execution_gate, stages
from tools.change_check import of_run as change_of_run
from tools.check_run import ANSWER_FILE, OUTCOME, RESULT_FILE, SAID, SECOND_FILE, second_pending
from tools.fixes import envelope_human
from tools.json_cli import jsonl_lines
from tools.names import PROFILE_CASES_ONLY
from tools.names import VERDICT_ACCEPTED, VERDICT_REJECTED
from tools.run_journal import REPAIR_GENERATOR, REPAIR_REVIEWER, REPAIR_STAGES  # the stages after the result: the circle of the repair
from tools.run_journal import CHECK_ANSWER_KIND, CHECK_SECOND_KIND, check_kind, is_checked
from tools.run_receipts import publication_in  # the receipts the journal publishes, from the file that owns them
from tools.stages import (AUTOMATION, AUTOMATION_REVIEW, CHECK, CLOSURE, DRIFT, GENERATOR, HUMAN_RUN, MARKER, MATERIALIZE, REVIEW, REVIEW_ANSWER, SCAN,
                          answer_of)


def _exclusion_summary(run_root: Path, attempt: Mapping[str, Any]) -> dict[str, Any] | None:
    """What the scan left out, for a person; derived from the attempt's frozen inventory, never stored."""
    from tools.pilot_state import frozen_baseline
    from tools.project_inventory import read_inventory_receipt
    from tools.scan_rules import exclusion_summary
    from tools.run_store import project_of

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
    from tools import pilot_state as pilot

    try:
        batches = pilot.read_attempt_receipt(root, attempt_id, "batch-plan", "ARTIFACT_PUBLISHED")["record"]["plan"]["batches"]
        return bool(batches) and {f"tc-generator:{row['batch_id']}" for row in batches} <= {row.get("stage_instance_id") for row in responses}
    except (OSError, KeyError, TypeError, ValueError):
        return False


def _quarantine_summary(run_root: Path, attempt_id: str) -> dict[str, Any]:
    """What the FAIL closure did to the generated tests, read from the attempt's disposition receipt."""
    from tools import pilot_state as pilot

    try:
        rows = pilot.read_attempt_receipt(run_root, attempt_id, "disposition-receipt", "ARTIFACT_PUBLISHED")["record"]["payload"]["files"]
    except (KeyError, OSError, TypeError, ValueError):
        return {}
    quarantine = [
        {"file": row["path"], "method": item["method"], "ref": item["ref"], "message": item["message"],
         **{key: item[key] for key in ("kind", "failed_rows", "disabled_passed_rows") if key in item}}  # the kind of the failure and a group method's rows
        for row in rows if row.get("disposition") == "QUARANTINED" for item in row["quarantine"]
    ]
    unresolved = [row["path"] for row in rows if row.get("reason_code") == "QUARANTINE_UNRESOLVED"]
    if not quarantine and not unresolved:
        return {}
    return {"quarantine": quarantine, **({"quarantine_unresolved": (
        "QUARANTINE_UNRESOLVED: упавшие методы не удалось однозначно сопоставить с отчётом ingest, "
        f"поэтому сгенерированные файлы убраны целиком, включая прошедшие тесты: {', '.join(unresolved)}"
    )} if unresolved else {})}


def _review_notes_summary(run_root: Path, attempt_id: str) -> dict[str, Any]:
    """How many notes the accepted case/autotest review left and where its answer is; nothing when there are none."""
    from tools.run_report import review_notes

    summary: dict[str, Any] = {}
    for field, review in (("review_notes", "cases"), ("autotest_review_notes", "autotests")):
        try:
            notes = review_notes(run_root, attempt_id, review)
        except (KeyError, OSError, TypeError, ValueError):  # a hint never fails the step
            continue
        if notes["count"]:
            summary[field] = {"count": notes["count"], "path": notes["path"], **({"paths": notes["paths"]} if "paths" in notes else {})}
    return summary


_KEPT_DISPOSITIONS = frozenset({"RETAINED", "QUARANTINED", "PRESERVED_EXECUTION_UNKNOWN", "PRESERVED_CONTENT_CONFLICT",
                                 "PRESERVED_CLEANUP_CONFLICT"})


def _style_notes(project: Path, run_root: Path, attempt_id: str) -> dict[str, str]:
    """The project's style checks the selected-tests run skipped and how to format the files left in the project."""
    if not execution_gate.mode_b_available():
        return {}  # a delivery of cases has no build and no style checks to report
    adapters = execution_gate.load_mode_b("execution_adapters")
    from tools import pilot_state as pilot
    from tools.project_inventory import read_execution_baseline

    try:
        attempt = next(row for row in pilot.derive_state(run_root)["attempts"] if row.get("attempt_id") == attempt_id)
        baseline = read_execution_baseline(Path(project), Path(run_root), Path(run_root) / "baselines" / (str(attempt["baseline_digest"]).removeprefix("sha256:") + ".json"))
        project_root = Path(project).resolve()
        module_root = project_root if attempt["module"] == "." else project_root.joinpath(*str(attempt["module"]).split("/"))
        adapter_id = str(baseline["adapter_id"])
        runtime = str(baseline[{adapters.PYTEST: "interpreter_path", adapters.SYSTEM_MAVEN: "executable_path"}.get(adapter_id, "wrapper_path")])
        executable = runtime if adapter_id == adapters.SYSTEM_MAVEN else str(module_root / runtime)
        try:
            rows = pilot.read_attempt_receipt(run_root, attempt_id, "disposition-receipt", "ARTIFACT_PUBLISHED")["record"]["payload"]["files"]
        except (KeyError, OSError, TypeError, ValueError):
            rows = []
        kept = tuple(str(row["path"]) for row in rows if row.get("disposition") in _KEPT_DISPOSITIONS)
        return adapters.style_notes(adapter_id, executable, adapters.project_style_checks(project_root, module_root), kept)
    except (KeyError, OSError, StopIteration, TypeError, ValueError):  # a hint never fails the step
        return {}


def execution_payload(run_root: Path, attempt_id: str) -> Any:
    """The payload of the execution receipt of an attempt (a receipt that is not there raises, as ``read_attempt_receipt`` does): the one reading of it for the hints."""
    from tools import pilot_state as pilot

    return pilot.read_attempt_receipt(run_root, attempt_id, "execution-receipt", "ARTIFACT_PUBLISHED")["record"]["payload"]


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
    from tools import pilot_state as pilot
    from tools.run_report import automation_artifact

    method_name = execution_gate.from_mode_b("generated_delta", "method_name")[0]
    try:
        payload = execution_payload(run_root, attempt_id)
        if payload["verdict"] not in ("PASS", "FAIL") or payload["execution_source"]["statement"] != "reports":
            return {}
        stats = payload["stats"]
        automation = automation_artifact(Path(run_root), pilot.derive_state(run_root)["events"])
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


def human_summary(acceptance: Mapping[str, Any], csv: str | None, present: bool, new_only: tuple[str | None, int] | None = None, previous: str | None = None,
                  zephyr: Mapping[str, Any] | None = None, whole_taken: bool = False, sent_back: str | None = None) -> str:
    """The outcome of the review of a set of cases in one line for a person (``human_summary`` of finish and status).  *new_only* — of a repeat that carries cases: its second CSV
    and the number of the cases in it (``None``, 0 where nothing was written anew): two files, and which of them to load where the earlier set is in Zephyr and where it is not;
    *previous* — the earlier run and the day it ended (``carry.earlier_said``): its CSV has the name of this run's, so the sets are told apart by their runs, as in the report; *whole_taken* — the run
    took the whole set of that run: the same set, nothing to load where it is in Zephyr; *zephyr* — ``zephyr_template_export.zephyr_file`` of the set: the files to load are those it decides
    (``files_to_load``) — the file by the template where the template is set, said to be still to build where it is not built — and where the template is not set the file is said to have empty fields
    and the steps to fill them; *sent_back* — of a set rejected whole, the file of its cases with the words of the reviewer."""
    from tools.zephyr_template_export import files_to_load  # the one decision of the file to load: the template's; loaded where a line is made

    total, accepted = acceptance["generated"], acceptance["accepted"]
    if acceptance["outcome"] == "REWORK":
        why = (f"ревью отклонило {acceptance['removed']} из {total} (больше допустимой доли)" if acceptance.get("reason") == "OVER_SHARE"
               else "замечание ревьюера относится ко всему набору")
        said = f"Кейсы требуют доработки: {why}, файл для Zephyr не создан."
        return said if sent_back is None else f"{said} Кейсы с замечаниями — {sent_back}: прочтите их, поправьте документ, если дело в нём, и скажите агенту начать новый прогон."
    whole = acceptance["outcome"] == "ACCEPTED_WHOLE"
    head = f"Кейсы приняты ({accepted} из {total})" if whole else f"Кейсы приняты частично ({accepted} из {total}): {total - accepted} не вошли в файл (отклонены ревью или сняты вместе со своей группой)"
    if not present:
        return f"{head}, но файла для Zephyr в прогоне нет" + (f": {csv}." if csv else ".")
    rejected = "" if whole else f", отклонённые — {str(csv).removesuffix('.zephyr-scale.csv')}.REJECTED-CASES.html"
    state, template = (zephyr or {}).get("state"), (zephyr or {}).get("template")
    load, load_new = files_to_load(zephyr) if zephyr else (csv, None)  # no state read: the file of the set, as it lies
    fields = f"(поля — из {'шаблона ' + template if template else 'вашего шаблона'})"
    after = _no_fields(zephyr) if state == "none" else " " + _not_built(zephyr) if state == "set" else ""
    choice = (zephyr or {}).get("choice")
    if choice and choice["state"] == "broken":  # the file of the choice is not the one the package wrote: no file is offered
        return f"{head}. {choice['words']}"
    if choice and choice["state"] == "applied":  # the person took cases out: the words of the choice stand beside those of a repeat; a choice carried from an earlier run comes first
        from tools.carry import WHOLE_TAKEN, cases_said  # the words of a repeat are the carry's; the module is above this one: up the layers only inside a function

        fields_said = "" if state == "none" else " " + fields
        whole_said = f"{load}{fields_said}{rejected}"
        earlier = f"набор прошлого прогона ({previous})" if previous else "прошлый набор"
        if whole_taken and not load_new:
            said = f"{WHOLE_TAKEN.format(earlier=previous or 'прошлый прогон')} Не загружали — загрузите набор этого прогона: {whole_said}.{after}"
        elif load_new and (whole_taken or new_only is not None):
            said = (f"В Zephyr: {earlier} уже там — грузите {load_new} ({cases_said(choice['new'])}); не загружали — загрузите весь набор этого прогона: {whole_said}. "
                    f"Оба файла сразу не грузите: будут дубли.{after}")
        elif new_only is not None and new_only[0] is not None:  # every case written anew was taken out
            said = f"В Zephyr: {earlier} уже там — новых кейсов в файле нет, загружать нечего; не загружали — загрузите весь набор этого прогона: {whole_said}.{after}"
        elif new_only is not None:
            said = f"Файл всего набора: {whole_said}; что из него грузить — в report.md, раздел „Что делать в Zephyr“.{after}"
        else:
            said = f"{'Набор для импорта в Zephyr' if state == 'set' else 'Файл для Zephyr готов'}: {whole_said}.{after}"
        return f"{choice['words']} {head}. {said}" if choice["carried"] else f"{head}. {choice['words']} {said}"
    if whole_taken:
        from tools.carry import WHOLE_TAKEN  # the words of the report: the carry's; the module is above this one: up the layers only inside a function

        return f"{head}. {WHOLE_TAKEN.format(earlier=previous or 'прошлый прогон')} Не загружали — загрузите набор этого прогона: {load}{rejected}.{after}"
    if new_only is not None:
        from tools.carry import cases_said  # the words of a repeat are the carry's; the module is above this one: up the layers only inside a function

        second, count = new_only
        if second is None:  # no second file, or not one: a package before wrote none and wrote cases anew; only the report counts what is new
            return f"{head}. Файл всего набора: {load}{rejected}; что из него грузить — в report.md, раздел „Что делать в Zephyr“.{after}"
        earlier = f"набор прошлого прогона ({previous})" if previous else "прошлый набор"
        said = f"{head}. В Zephyr: {earlier} уже там — грузите {load_new or second} ({cases_said(count)}); не загружали — загрузите весь набор этого прогона: {load}{rejected}. Оба файла сразу не грузите: будут дубли."
        return said + after
    ready = f"{head}{',' if whole else ';'} файл для Zephyr готов: "
    if state == "built":
        return f"{ready}{load} {fields}{rejected}."
    if state == "set":
        return f"{head}. Набор для импорта в Zephyr: {load} {fields}{rejected}. {_not_built(zephyr)}"
    return f"{ready}{load}{rejected}.{after}"


def _not_built(zephyr: Mapping[str, Any]) -> str:
    """The words of a file by the template that is not built yet, as ``finish`` and ``status`` say them: the agent builds it (the command is in the report and in the answer of the key)."""
    from tools.zephyr_template_export import not_built_words  # the words are the template's: one place for them; loaded where a line is made

    return not_built_words(zephyr, str)


def _no_fields(zephyr: Mapping[str, Any] | None) -> str:
    """The words after a file for Zephyr whose fields are empty (no template), with a space before them; nothing where the template is set or is not known."""
    from tools.zephyr_template_export import NO_FIELDS, THREE_STEPS  # the words are the template's: one place for them; loaded where a line is made

    return f" {NO_FIELDS} {THREE_STEPS}" if (zephyr or {}).get("state") == "none" and not zephyr.get("filled") else ""


def _outcome_facts(project: Path, root: Path, attempt_id: str, manifest: Mapping[str, Any], state: Mapping[str, Any] | None = None, closed: bool | None = None) -> dict[str, Any]:
    """What ``finish`` and ``status`` say of the outcome of the review, from one reading of it: ``human_summary`` (a run of cases only, from the same outcome the report draws) and ``zephyr_file``
    (either mode: where the template of Zephyr stands for the file of the set); nothing before the verdict of the review.  *closed* — the attempt is closed (``finish`` has just closed it, ``status`` reads
    it from the journal; by the *state* where it is not said): a closed attempt is read as it was recorded, like its report — a file of the project edited since (the settings, a template) is no part of it."""
    if check_kind(manifest):  # a check run has no review: its line only, once its mark closed it
        from tools.run_journal import derive_state  # read only for a check run; the journal (its owner), as below

        state = derive_state(root) if state is None else state
        return {"human_summary": SAID} if is_checked(state["events"], attempt_id) else {}
    if closed is None:
        from tools.run_journal import derive_state  # the journal (its owner, not the facade), taken where the line is made

        state = derive_state(root) if state is None else state
        closed = any(str(attempt["attempt_id"]) == attempt_id and attempt["state"] == "TERMINAL" for attempt in state["attempts"])

    def read() -> dict[str, Any]:
        found = _accepted(root, attempt_id)
        if found is None:
            return {}
        acceptance, document, csv = found
        shown = acceptance["outcome"] != "REWORK" and csv is not None and csv.is_file()
        from tools.carry import carry_state  # the carry is above this module: up the layers only inside a function

        carried = carry_state(root, attempt_id, state)  # a repeat reads its journal once for what the line says of the earlier set; a run that carries nothing reads none for it
        new_only = _new_only(project, root, attempt_id, document, carried) if shown else None
        zephyr = _zephyr_state(project, root, csv, None if not new_only or new_only[0] is None else Path(project).resolve() / new_only[0]) if shown else None
        line = _human_summary_read(project, root, attempt_id, carried, found, zephyr, new_only) if manifest.get("policy_profile") == PROFILE_CASES_ONLY else {}
        return {**line, **({"zephyr_file": zephyr} if zephyr is not None else {})}

    facts = read()
    if not facts and closed:  # a closed attempt whose outcome does not read as the files are today (the settings edited after the run): read as it was recorded, like its report
        from tools.model_records import as_recorded  # the journal is below this module: read where the closed attempt is read as it was recorded

        with as_recorded(root):
            facts = read()
    return facts


def _human_summary_read(project: Path, root: Path, attempt_id: str, state: Mapping[str, Any] | None, found: tuple[Mapping[str, Any], Mapping[str, Any], Path | None],
                        zephyr: Mapping[str, Any] | None, new_only: tuple[str | None, int] | None) -> dict[str, str]:
    from tools.carry import earlier_run_said, earlier_said, ended_on, whole_set_source  # the carry is above this module: up the layers only inside a function
    from tools.canonical_document import awaiting_said  # the words of a requirement without a case: the canon's
    from tools.openspec_scope import summary_tail
    from tools.pilot_state import openspec_code_lines
    from tools.run_store import project_of  # the store of the runs: the project of a run named by its folder

    acceptance, document, csv = found
    try:
        shown = None if csv is None else csv.relative_to(Path(project).resolve()).as_posix()
    except ValueError:
        shown = str(csv)
    previous = None if not new_only or new_only[0] is None else earlier_run_said(root, attempt_id, state)  # the earlier set is named where the second file is told of
    taken = None
    if new_only is None and document and acceptance["outcome"] != "REWORK":  # a run that carries nothing may have taken the whole set of an earlier one: the review answered from it
        state = state if state is not None else _journal(root)
        taken = whole_set_source(root, attempt_id, state)
        previous = None if taken is None else earlier_said(taken, ended_on(Path(project_of(root)), Path(project_of(root)) / ".pilot-runs" / taken))
    present = csv is not None and csv.is_file()
    sent_back = ((acceptance.get("files") or {}).get("rejected") or "").partition(",")[0] if acceptance["outcome"] == "REWORK" else ""
    sent_back = (Path(root).resolve() / sent_back).relative_to(Path(project).resolve()).as_posix() if sent_back else None
    said = human_summary(acceptance, shown, present, new_only, previous, zephyr, taken is not None, sent_back)
    if waiting := acceptance.get("awaiting"):  # no case and no word of being covered: they wait for the analyst
        said += f" Без кейса, ждут ответа аналитика: {awaiting_said(waiting)} — вопросы в questions-for-analyst.md."
        if disputed := [row for row in waiting if row.get("disputed")]:  # the reviewer's words are in report.md: here only that there is a dispute
            said += (f" Ревьюер спорит: по {awaiting_said(disputed)} исход, по его мнению, в документе задан (его слова — в report.md). "
                     "Ответьте на вопрос в документе или в файле ответов otvety.md и повторите прогон: требование снова получит генератор. Из-за файла ответов все кейсы напишутся заново.")
    if (choice := (zephyr or {}).get("choice")) and choice["state"] == "ignored":  # a record of a choice that is not applied: said after the line of the whole set
        said = f"{said} {choice['words']}"
    elif choice and choice["state"] == "lost":  # the choice of an earlier run did not carry: said first
        said = f"{choice['words']} {said}"
    return {"human_summary": summary_tail(said, openspec_code_lines(root, attempt_id, state))}  # the tail of a change only


def _journal(root: Path) -> Mapping[str, Any]:
    from tools.run_journal import derive_state  # the journal (its owner, not the facade), taken where the line needs it

    return derive_state(root)


def _accepted(root: Path, attempt_id: str) -> tuple[Mapping[str, Any], Mapping[str, Any], Path | None] | None:
    """The outcome of the review of the run, its document and the CSV of the set (the path it has, whether it lies there or not); ``None`` before a verdict or where the journal does not read."""
    from tools.orchestrate_test_case_revision import acceptance_summary  # the module of the journal of the cases: read where the outcome is asked
    from tools.pilot_state import read_effective_canonical_if_present  # the journal, taken where it is read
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


def _zephyr_state(project: Path, root: Path, csv: Path | None, second: Path | None = None) -> dict[str, Any] | None:
    from tools.zephyr_template_export import zephyr_file  # the state of the template is the export's: loaded where the line or the key is made

    try:
        return None if csv is None else zephyr_file(project, root, csv, second)
    except (KeyError, OSError, TypeError, ValueError):  # a word about the fields never fails the command that says it
        return None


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
    from tools import pilot_state as pilot
    from tools.project_inventory import read_execution_baseline
    from tools.revision_selection import REWORK_REVIEW_STAGE, REWORK_STAGE

    root = Path(run_root).resolve()
    run = pilot.read_run(root)
    state = pilot.derive_state(root)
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
        **({"self_review_accepted": True} if pilot.self_review_accepted(root) else {}),  # at scan or at the step of the review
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
    responses = pilot.whole_answers(events, attempt_id)  # a response whose candidate a cut left unwritten confirms nothing: its request waits
    # a change only: until the parts are merged into the baseline, the warnings of the requirements the code wrote (the lines of the scope,
    # «Не применено» among them) — the merge takes them in (context_marker_merge), so they are shown once and to the end of the run
    marker = next((row for row in responses if row.get("stage_instance_id") == "context-marker:baseline"), None) or next(
        (row for row in responses if row.get("stage_instance_id") == "context-marker:requirements"), None)
    model_outputs = {}
    if marker:
        marker_path = f"model-stage-artifacts/{attempt_id}/{marker['artifact_digest'][7:]}.json"
        try:
            publication = pilot.read_model_stage_artifact(root, attempt_id, marker["stage_instance_id"], marker["artifact_digest"])
            model_outputs[marker["artifact_digest"]] = publication
            result["warnings"] = list(publication["artifact"]["warnings"])
            result["warning_evidence_path"] = str(root / publication["path"])
        except (OSError, KeyError, TypeError, ValueError):
            unreadable(marker_path)
    if check and is_checked(state["events"], attempt_id):  # closed by its mark: no terminal result, nothing accepted
        result.update(OUTCOME, last_confirmed_stage="checked", next_step=None, evidence_path=str(root / RESULT_FILE), stop_reason=OUTCOME["reason_code"])
        return result
    if attempt["state"] == "TERMINAL":
        terminal = pilot.read_terminal_result(root, attempt_id)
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
            pilot.read_context_selection(root, attempt_id, context["artifact_digest"])
            record(context["artifact_digest"], "authorized-context", CHECK if shape in ("cases", "change") else MARKER, path)
        except (OSError, KeyError, TypeError, ValueError):
            unreadable(path)
    if responses:
        response = responses[-1]
        stage_id, digest = response["stage_instance_id"], response["artifact_digest"]
        path = f"model-stage-artifacts/{attempt_id}/{digest[7:]}.json"
        repair_facts: dict[str, Any] = {}  # the one word of an answer of the repair that changes no file
        try:
            publication = model_outputs.get(digest) or pilot.read_model_stage_artifact(root, attempt_id, stage_id, digest)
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
    ledger_events = [row for row in events if row["event_type"] == "ARTIFACT_PUBLISHED" and row.get("kind") == pilot.LEDGER_KIND]
    aborted = False  # a review closed without a verdict leaves its request without an answer for good: nothing waits for it
    if ledger_events:
        digest = ledger_events[-1]["artifact_digest"]
        path = f"reviewer-session-ledgers/{attempt_id}/{digest[7:]}.json"
        try:
            ledger = pilot.read_reviewer_session_ledger(root, attempt_id, digest)
            lifecycle = pilot.reviewer_lifecycle_projection(ledger)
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
        ("materialization-command", HUMAN_RUN), ("execution-receipt", CLOSURE),
        ("disposition-receipt", CLOSURE), ("resume-validation", DRIFT), ("repair-input", AUTOMATION),
    ):
        path = pilot._receipt_target(root, attempt_id, kind)
        if not path.exists():
            if kind == "effective-canonical":  # gone where the journal recorded an accepting verdict is a named loss, not «nothing yet»
                try:
                    pilot.effective_canonical_or_reason(root, attempt_id)
                except (OSError, KeyError, TypeError, ValueError):
                    unreadable(str(path.relative_to(root)))
                    named_receipts += 1
            continue
        if pilot.publication_in(state, attempt_id, kind) is None:
            continue  # a file the journal does not publish is no receipt and no damage (a cut command leaves one: its repeat writes it again)
        try:
            receipt = pilot.read_attempt_receipt_with_state(project, root, state, attempt_id, kind, "ARTIFACT_PUBLISHED")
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
    lost = pilot.lost_attempt_receipts(root, state, attempt_id)
    if lost:
        # the journal bound a receipt of the attempt (its digest) and no file of the run carries that digest any more; the plan and the header
        # are named by their own path, a receipt of another kind (the list carries digests alone) by its digest
        for generator_input, receipt_kind in (("plan", "batch-plan"), ("header", "generator-header")):
            try:
                pilot.generator_input(project, root, state, attempt_id, generator_input)
            except (OSError, KeyError, TypeError, ValueError):
                unreadable(str(pilot._receipt_target(root, attempt_id, receipt_kind).relative_to(root)))
                named_receipts += 1
        for digest in lost[named_receipts:]:
            result["evidence_errors"].append({"code": "EVIDENCE_UNVERIFIED", "path": f"{root}: квитанция {digest} из журнала без файла"})
    for kind in ("pre_finalization_trace", "terminal"):
        path = root / "closure" / attempt_id / f"{kind}.json"
        if not path.exists() or pilot.publication_in(state, attempt_id, kind) is None:  # a file without its publication: a cut finish, as above
            continue
        try:
            value = pilot._read_artifact(project, root, path, kind.replace("_", " "))
            value = pilot.read_closure_artifact(root, attempt_id, kind, value["digest"])
            facts = {"stop_reason": "FINALIZATION_INVALID"} if kind == "terminal" and not value["finalization"]["valid"] else {}
            record(value["digest"], "terminal_file" if kind == "terminal" else kind, CLOSURE, str(path.relative_to(root)), **facts)  # «terminal» says the attempt ended
        except (OSError, KeyError, TypeError, ValueError):
            unreadable(str(path.relative_to(root)))
    if confirmed:
        result.update(max(confirmed, key=lambda row: row[0])[1])
    if publication_in(state, attempt_id, "repair-input") is not None:
        result["repair_circle"] = True  # the input of a repair was published: a drift of the project is then answered by the closing (``stages.next_action``)
    pending = [row for row in events if row["event_type"] == "MODEL_REQUESTED" and not any(response.get("stage_instance_id") == row.get("stage_instance_id") for response in responses)
               and not (aborted and row.get("stage_instance_id") == "tc-reviewer:canonical") and not (nothing and row.get("stage_instance_id") == "tc-to-autotest:r1")
               and not (row.get("stage_instance_id") in (REWORK_STAGE, REWORK_REVIEW_STAGE) and pilot.read_effective_canonical_if_present(root, attempt_id) is not None)]  # a rework closed unfinished waits for nothing
    if pending:
        request = pending[-1]
        path = f"model-requests/{attempt_id}/{request['artifact_digest'][7:]}.json"
        try:
            pilot.read_model_request(root, attempt_id, request["stage_instance_id"], request["artifact_digest"])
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


def receipts_warning(project: Path, root: Path, attempt_id: str | None, state: Mapping[str, Any] | None = None) -> str | None:
    """``RUN_OF_OTHER_VERSION`` or ``RECEIPTS_UNREADABLE``: a receipt of the attempt (``_WARNED_KINDS``) is on the disk and its strict
    read refuses it, or the requirements answer the code wrote does not read, so status and report leave out what it holds — the outcome of the review, the findings, the numbers of the run
    (handoff/v08/golden-mode-b-gap.md: 13 of 17 runs of cases only of the campaign do not read their accepted set).
    «Another version» only when the run recorded the fingerprint of its package (``skill_pack_digest`` of the marker's request) and it is
    not this package's; the same fingerprint, or none, says that the receipts are not read and not why (a changed or a broken file).
    A receipt the journal bound that no file carries any more is told the same way.
    Nothing when no receipt was bound and no such file is there, and nothing about the receipts of a moved project: ``PROJECT_MOVED`` says why (a receipt binds its folder).
    The requirements answer binds no folder: when it does not read, a moved project is told too."""
    from tools import pilot_state as pilot

    if not attempt_id:
        return None
    unread = lost = False  # a receipt; the requirements answer of the code
    for kind in _WARNED_KINDS:
        if pilot.receipt_target(root, attempt_id, kind).is_file():
            try:
                pilot.read_attempt_receipt(root, attempt_id, kind, "ARTIFACT_PUBLISHED")
            except (KeyError, OSError, TypeError, ValueError):
                unread = True
    # the lines of the scope come from the requirements answer the code wrote (model_steps.openspec_code_lines), after the merge too, where
    # status reads it no more: changed or gone, it takes «Объём неполный» and «Не применено» out of the report - which has to say so.
    # ``state``: the journal the caller has already derived; only a run whose requirements the code answers has its answer read here
    try:
        state = state if state is not None else pilot.derive_state(root)
    except (KeyError, OSError, TypeError, ValueError):  # a moved project, a journal that does not read: no answer to look for, the receipts above have their word
        state = {"events": []}
    unread = unread or bool(pilot.lost_attempt_receipts(root, state, attempt_id))  # a receipt the journal bound and no file carries: a closed run says nothing else of it
    for row in state["events"]:
        if (row.get("attempt_id"), row["event_type"], row.get("stage_instance_id")) == (attempt_id, "MODEL_RESPONSE_RECEIVED", "context-marker:requirements"):
            try:
                if pilot.openspec_marker_by_code(root):
                    pilot.read_model_stage_artifact(root, attempt_id, row["stage_instance_id"], row["artifact_digest"], state)
            except (KeyError, OSError, TypeError, ValueError):
                lost = True
    if not lost and (not unread or pilot.run_project_move(project, root) is not None):
        return None
    here = pilot.skill_pack_digest()
    return "RUN_OF_OTHER_VERSION" if here is not None and run_pack(root, attempt_id) not in (None, here) else "RECEIPTS_UNREADABLE"


def run_pack(root: Path, attempt_id: str) -> str | None:
    """The ``skill_pack_digest`` that the marker's request of the attempt recorded, or None: a run before the fingerprint, a run with no
    request of the marker, or a request that does not read."""
    from tools import pilot_state as pilot

    try:
        asked = next((event for event in pilot.derive_state(root)["events"] if event.get("attempt_id") == attempt_id
                      and event["event_type"] == "MODEL_REQUESTED" and str(event.get("stage_instance_id")).startswith("context-marker")), None)
        value = asked and pilot.read_model_request(root, attempt_id, str(asked["stage_instance_id"]), str(asked["artifact_digest"])).get("skill_pack_digest")
    except (KeyError, OSError, TypeError, ValueError):
        return None
    return value if isinstance(value, str) else None

# Public names for run_pipeline, run_report and the execution files: the same objects under names without an underscore (П1).
durable_status_facts = _durable_status_facts
run_numbers = _run_numbers
quarantine_summary = _quarantine_summary
review_notes_summary = _review_notes_summary
run_outcome_facts = _outcome_facts
style_notes = _style_notes
report_mismatch = _report_mismatch
