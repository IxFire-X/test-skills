"""The commands of the generated tests: ``materialize`` puts the accepted tests into the project and prints the command, a human runs
it, ``ingest`` takes the reports; ``exec`` only answers that it was replaced.  The core reaches this module through ``tools.execution_gate``.
"""

from __future__ import annotations

import ast
import contextlib
import dataclasses
import functools
import hashlib
import os
import re
import stat
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, NamedTuple, Sequence

from tools.scan_rules import is_source
from tools.stack_catalog import walk_confined
from tools.fixes import DEAD_ATTEMPT, INGEST_AGAIN_FIX, MATERIALIZED_ASK, fix_for
from tools.refusal_log import one_closure as _one_closure
from tools.names import PROFILE_LOCAL_PILOT, plural
from tools.names import VERDICT_ACCEPTED
from tools.command_text import HostStop, command_token
from tools.run_tests import (
    ProcessOutcome,
    COLLECTION,
    RENAMED,
    python_test_ids,
    process_evidence_row as _core_process_row,
    report_digest_evidence as _report_digest_evidence,
    report_snapshots as _report_snapshots,
    runner_report as _core_report,
)
from tools.run_receipts import ReceiptFileUnbound, last_command_kind, next_command_kind, publish_bound as _publish_bound, published_ns as _published_ns, receipt_installed
from tools.run_store import canonical_digest as _canonical_digest
from tools.run_facts import quarantine_summary as _quarantine_summary, report_mismatch as _report_mismatch, run_numbers as _run_numbers, style_notes as _style_notes, execution_payload as _execution_payload
from tools.open_runs import read_run_coordinate as _read_run_coordinate
from tools.run_pipeline import (
    automation_split_fields as _automation_split,
    defect_summary as _defect_summary,
    drift_report as _drift_report,
    print_payload as _print,
    report_next as _report_next,
    status_result as _status_result,
)
from tools.run_scan import baseline_check as _baseline_check, left_temporaries
from tools.model_records import as_recorded
from tools.schema_validation import diagnostic
from tools.stages import RULES_UPDATED


def _resolve_host_context(
    project: Path,
    module_id: str | None,
    language_override: str | None,
    skillsrc_document: Mapping[str, Any] | None = None,
) -> tuple[Path, str, dict[str, Any]]:
    from tools.run_tests import resolve_execution_context, resolve_execution_context_document
    from tools.skillsrc_manifest import SkillsrcError

    if skillsrc_document is None:
        execution_root, language, module = resolve_execution_context(project, project / ".skillsrc", module_id, language_override)
    else:
        execution_root, language, module = resolve_execution_context_document(
            project, skillsrc_document, module_id, language_override
        )
    if language not in {"python", "java"}:
        raise SkillsrcError(
            "language_unsupported",
            "selected module language is unsupported by the V5 runner",
        )
    expected_framework = "pytest" if language == "python" else "junit5"
    if (module.get("test") or {}).get("framework") != expected_framework:
        raise SkillsrcError("test_framework_unsupported", f"selected {language} module requires {expected_framework}")
    return execution_root, language, module


def _attempt_module(project: Path, coordinates: Mapping[str, Any], args: Any) -> tuple[Path, str, dict[str, Any]]:
    """The module of the call, settled before anything is written: ``--module`` when given, else the one scan chose for this attempt.  A module that is not
    the attempt's is a stop with its way out, not a rejection that persists a receipt and ends the attempt."""
    from tools.skillsrc_manifest import SkillsrcError

    request = coordinates["manifest"].get("scan_request")
    chosen = getattr(args, "module", None) or (request.get("module") if isinstance(request, Mapping) else None)
    try:
        context = _resolve_host_context(project, chosen, getattr(args, "language", None))
    except SkillsrcError as error:
        raise HostStop(str(error.code).upper(), str(error), "повторите с --module <id модуля из .skillsrc>: модуль попытки — тот, с которым сделан scan; ничего не записано") from error
    if context[0].resolve() != Path(coordinates["module_root"]).resolve():
        raise HostStop("MODULE_MISMATCH", f"модуль {chosen} (флаг --module) — не модуль этой попытки ({coordinates['attempt']['module']})",
                       "уберите --module или назовите модуль, с которым сделан scan; ничего не записано")
    return context


def _dead_attempt_fix() -> str:
    from tools.finalize_attempt import NEW_RUN_FIX

    return f"{DEAD_ATTEMPT}{NEW_RUN_FIX}"


def _validated_execution_coordinates(project: Path, run_id: str) -> dict[str, Any]:
    """Bind CLI execution to one durable local-pilot run and its latest attempt."""
    root, run, state = _read_run_coordinate(project, run_id)
    manifest = run["manifest"]
    authorization = run.get("authorization")
    if (
        not isinstance(authorization, Mapping)
        or authorization.get("execution_requested") is not True
        or authorization.get("policy_profile") != PROFILE_LOCAL_PILOT
    ):
        raise HostStop("EXECUTION_COORDINATES", "run lacks local execution authorization; a run without execution "
                       "(cases-only or lowered to it) closes with run_pipeline finish")
    attempts = state.get("attempts")
    if not isinstance(attempts, list) or not attempts:
        raise HostStop("EXECUTION_COORDINATES", "run has no attempt to continue")
    attempt = attempts[-1]
    if (
        attempt.get("project") != str(Path(project).resolve())
        or attempt.get("run_id") != manifest["run_id"]
        or attempt.get("policy_profile") != PROFILE_LOCAL_PILOT
        or not isinstance(attempt.get("module"), str)
    ):
        raise HostStop("EXECUTION_COORDINATES", "attempt is not active local-pilot execution state")
    module_root = (project / Path(attempt["module"])).resolve()
    try:
        module_root.relative_to(project)
    except ValueError as error:
        raise HostStop("EXECUTION_COORDINATES", "attempt module escapes project") from error
    if not module_root.is_dir():
        raise HostStop("EXECUTION_COORDINATES", "attempt module root is unavailable")
    return {"run_root": root, "manifest": manifest, "authorization": authorization, "attempt": attempt, "module_root": module_root}


def _revalidate_execution_baseline(coordinates: Mapping[str, Any], request: Any, closes: bool = False) -> None:
    """Reject any non-delta baseline drift before the execution-start gate; the stop names the changed paths."""
    from tools.project_inventory import InventoryError

    try:
        project = Path(str(coordinates["manifest"]["project"])).resolve()
        root, attempt, module_root = Path(coordinates["run_root"]), coordinates["attempt"], Path(coordinates["module_root"])
        result = _baseline_check(project, root, attempt, module_root, request)
    except (InventoryError, KeyError, TypeError, ValueError, OSError) as error:
        executable = Path(str(getattr(request, "executable", "") or ""))
        if str(executable) not in {"", "."} and not executable.is_file():  # name the vanished runtime
            raise HostStop("BASELINE_INCOMPLETE", f"среда запуска модуля недоступна: {executable}; верните её или начните "
                           "новый прогон (команда — в status: drift)") from error
        raise HostStop("BASELINE_INCOMPLETE", "execution baseline is unreadable or incomplete") from error
    if result.get("status") != "UNCHANGED":
        updated = bool(result.get("rules_changed"))  # the run was frozen by another version of the package
        report = _drift_report(project, coordinates["manifest"], result.get("changed") or [], "gate" if closes else False, updated=updated)
        changed = ", ".join(report["changed"]) or "входы baseline"
        raise HostStop(str(result.get("reason_code") or "BASELINE_DRIFT"),
                       report["fix"] if updated else f"файлы проекта изменились после scan: {changed}; {report['fix']}", report["fix"])


def _reject_prestart_execution(
    coordinates: Mapping[str, Any],
    reason: str,
    message: str,
    *,
    request: Any = None,
    automation_artifact: Mapping[str, Any] | None = None,
    autotest_review: Mapping[str, Any] | None = None,
    fix: str | None = None,
) -> int:
    """Persist an attempt-bound pre-process rejection from durable facts only."""
    from tools.execution_adapters import GRADLE, MAVEN, SYSTEM_MAVEN, PYTEST
    from tools.accepted_set import read_effective_canonical
    from tools.run_receipts import read_attempt_receipt  # the owner, taken where it is read
    from tools.project_inventory import read_execution_baseline
    from tools.run_tests import (
        runner_report as _report,
        request_is_attempt_local as _request_is_attempt_local,
        request_report_path as _request_report_path,
    )

    try:
        root, attempt = Path(coordinates["run_root"]), coordinates["attempt"]
        attempt_id = str(attempt["attempt_id"])
        project = Path(str(attempt["project"])).resolve(strict=True)
        module_name = str(attempt["module"])
        module_root = (project / module_name).resolve(strict=True)
        module_root.relative_to(project)
        baseline = read_execution_baseline(project, root, root / "baselines" / (str(attempt["baseline_digest"]).removeprefix("sha256:") + ".json"))
        delta = read_attempt_receipt(root, attempt_id, "generated-delta", "ARTIFACT_PUBLISHED")["record"]["delta"]
        effective = read_effective_canonical(root, attempt_id)
        document = effective["document"]
        adapter_id = baseline["adapter_id"]
        language = "python" if adapter_id == PYTEST else "java" if adapter_id in {MAVEN, SYSTEM_MAVEN, GRADLE} else None
        if language is None or delta.get("baseline_digest") != attempt["baseline_digest"]:
            raise ValueError("durable execution facts are invalid")
        source = {
            "document_id": document["document_id"],
            "revision": document["revision"],
            "source_digest": effective["document_digest"],
            "effective_bundle_receipt_digest": effective["effective_bundle_receipt_digest"],
        }
        exact_request = request if (
            _request_is_attempt_local(request, project, module_root)
            and _request_report_path(request) is not None
        ) else None
        report = _report(
            "NOT_RUNNABLE", module_root, language, source,
            str(delta["automation_digest"]), str(delta["review_digest"]),
            diagnostics=[diagnostic("/execution", reason, message)],
            request=exact_request, run_root=root, attempt_id=attempt_id, ran_at=_attempt_time(root, attempt_id),
        )
        _publish_result_receipt(coordinates, report)
    except (KeyError, TypeError, ValueError, OSError, RuntimeError):
        _print({
            "status": "error", "reason": "EXECUTION_RECEIPT",
            "message": "pre-start rejection could not be persisted as an execution receipt", "fix": _dead_attempt_fix(),
            "attempt_id": coordinates["attempt"]["attempt_id"],
        })
        return 2
    if not isinstance(automation_artifact, Mapping) or not isinstance(autotest_review, Mapping):
        _print({
            "status": "error", "reason": "RUNNER_INPUT", "message": "execution carriers are unavailable",
            "attempt_id": coordinates["attempt"]["attempt_id"],
        })
        return 2
    try:
        from tools.finalize_attempt import finalize_durable_execution_attempt

        closed = finalize_durable_execution_attempt(
            Path(coordinates["run_root"]), attempt_id,
        )
    except (KeyError, TypeError, ValueError, OSError, RuntimeError) as error:
        _print({
            "status": "error", "reason": "FINALIZATION", "message": str(error), "fix": _dead_attempt_fix(),
            "attempt_id": coordinates["attempt"]["attempt_id"],
        })
        return 2
    _print({
        "status": "error", "reason": reason, "message": message, **({"fix": fix} if fix else {}),
        **({"cause": "updated" if RULES_UPDATED in fix else "closed"} if reason == "BASELINE_DRIFT" and fix and fix.startswith("прогон закрыт: ") else {}),
        "attempt_id": coordinates["attempt"]["attempt_id"], "verdict": "NOT_RUNNABLE",
        "accepted": closed["result"]["accepted"], "finalization": "complete", "next": _report_next(project, root).get("next_command"),
    })
    return int(closed["exit_code"])


_NOT_PREPARED_FIX = ("materialize кладёт в проект только принятую автоматизацию: run_pipeline status называет следующий шаг — prepare и submit "
                     "стадий tc-to-autotest:rN и autotest-reviewer:rN (вердикт ревью ПРИНЯТО), затем снова materialize")


# after a review that did not accept the automation — never push for another review past the limit
_REFUSED_FIX = ("статическое ревью не приняло автоматизацию, ревизий больше нет: закройте попытку командой finish — "
                "она напечатает next_run, команду следующего захода")


_REVISION_FIX = "ревью вернуло автоматизацию на правку: prepare и submit --stage tc-to-autotest:r2, затем её ревью --stage autotest-reviewer:r2 (другая --invocation-id), затем materialize"


# the review accepted the automation, but materialize cannot write it into the project — no later step changes that
_UNMATERIALIZABLE_FIX = ("ревью приняло автоматизацию, но materialize не может записать её в проект (причина в message): закройте попытку "
                         "командой finish — она закроет её отрицательно (AUTOMATION_NOT_MATERIALIZABLE) и напечатает next_run")


def _not_prepared_fix(root: Path, attempt_id: str) -> str:
    from tools.finalize_attempt import automation_next, correction_offered

    try:
        outcome, detail = automation_next(root, attempt_id)
        if outcome == "AUTOMATION_REJECTED" and correction_offered(root, attempt_id):
            return _REVISION_FIX + "; не берёшься за правку — finish закроет попытку"
    except (KeyError, OSError, TypeError, ValueError):
        return _NOT_PREPARED_FIX
    if outcome == "PENDING":
        return _REVISION_FIX if detail == "tc-to-autotest:r2" else (
            f"автоматизация не закончена: prepare и submit стадии {detail}, затем ревью автотестов (ПРИНЯТО) и снова materialize")
    return {"AUTOMATION_REJECTED": _REFUSED_FIX, "AUTOMATION_BLOCKED": _REFUSED_FIX,
            "AUTOMATION_NOT_MATERIALIZABLE": _UNMATERIALIZABLE_FIX}.get(outcome, _NOT_PREPARED_FIX)


def _prepare_execution(coordinates: Mapping[str, Any]) -> list[str]:
    """Before the first run, materialize the accepted reviewed automation of the attempt, if not done yet.

    Inside the materialize step, not a driver: the same ``materialize_delta`` the agent would call, from the journal's own
    tc-to-autotest:rN and autotest-reviewer:rN answers.  Its checks stay as they are; a repeat is a no-op.
    """
    from tools.generated_delta import GeneratedDeltaError, journal_automation, materialize_delta
    from tools.accepted_set import read_effective_canonical
    from tools.run_receipts import read_attempt_receipt  # the owner, taken where it is read
    from tools.project_inventory import read_execution_baseline

    root = Path(coordinates["run_root"])
    attempt = coordinates["attempt"]
    attempt_id = str(attempt["attempt_id"])
    try:
        read_attempt_receipt(root, attempt_id, "generated-delta", "ARTIFACT_PUBLISHED")
        return []
    except (KeyError, OSError, TypeError, ValueError):
        pass
    inputs = journal_automation(root, attempt_id)
    if inputs is None:
        raise HostStop("EXECUTION_NOT_PREPARED", "no static review of the automation in this attempt", _not_prepared_fix(root, attempt_id))
    try:
        baseline = read_execution_baseline(Path(str(coordinates["manifest"]["project"])), root, root / "baselines" / (str(attempt["baseline_digest"]).removeprefix("sha256:") + ".json"))
        document = read_effective_canonical(root, attempt_id)["document"]
        materialize_delta(
            Path(str(coordinates["manifest"]["project"])), Path(coordinates["module_root"]), baseline, inputs["automation"], inputs["review"],
            canonical_document=document, run_root=root, attempt_id=attempt_id,
            automation_history=inputs["automation_history"], review_history=inputs["review_history"],
        )
    except (GeneratedDeltaError, KeyError, TypeError, ValueError, OSError) as error:
        if isinstance(error, ReceiptFileUnbound):
            raise HostStop("RECEIPT_FILE_UNBOUND", str(error)) from error  # a file's own refusal and way out, not the preparation's
        if (moved := _moved_files(Path(str(coordinates["manifest"]["project"])), root)) and moved[0]:  # a record that stands on a moved file does not read: said by the file
            from tools.model_inputs import new_run_fix

            raise HostStop(moved[0], f"файлы проекта изменились после scan: {moved[1]}", f"верните их; не вернуть — {new_run_fix(root)}") from error
        raise HostStop("EXECUTION_NOT_PREPARED", str(error), _prepare_failure_fix(root, attempt_id, error)) from error
    return ["execution-inputs", "generated-delta"]


# the accepted automation passed the precheck, then its preparation failed
_PREPARE_IO_FIX = ("подготовка принятой автоматизации прервалась на вводе-выводе (причина в message): снова вызови materialize — "
                   "ответы и журнал те же, повтор безопасен")


_PREPARE_FINAL_FIX = ("подготовка принятой автоматизации отказала после записанных входов исполнения, и повтор materialize ответит так же: "
                      "закрой попытку командой finish --abandon AUTOMATION_NOT_MATERIALIZABLE — она закроет её отрицательно "
                      "и напечатает next_run")


def _prepare_failure_fix(root: Path, attempt_id: str, error: BaseException) -> str:
    from tools.finalize_attempt import automation_next
    from tools.finalize_attempt import accepted_unprepared as _accepted_unprepared
    from tools.run_store import read_run

    if getattr(error, "code", None) == "EXECUTION_RUNTIME_UNAVAILABLE":
        return ("остановись и попроси человека вернуть то, чего не хватает (причина в message: Maven (mvn) в PATH, wrapper или интерпретатор модуля); "
                "сам ничего не устанавливай и не скачивай; после этого повтори materialize — прогон остаётся открытым; если человек среду вернуть не может, "
                "новый прогон: scan с теми же --module, --docs, --profile и флагом --new-run")
    try:
        outcome, _detail = automation_next(root, attempt_id)
    except (KeyError, OSError, TypeError, ValueError):
        return _NOT_PREPARED_FIX
    if outcome != VERDICT_ACCEPTED:
        return _not_prepared_fix(root, attempt_id)
    if isinstance(error, OSError) or isinstance(error.__cause__, OSError) or not _accepted_unprepared(root, attempt_id):
        return _PREPARE_IO_FIX
    try:  # the project of the manifest comes from the disk: it is checked again when it is printed
        return _PREPARE_FINAL_FIX.replace("finish --abandon", _pipeline_line("finish", read_run(root)["manifest"]["project"], root.name, "--abandon"))
    except HostStop:
        return _PREPARE_FINAL_FIX


# ---- the build is run by a human ----------------------------------------------------------------------------------
#
# ``materialize`` puts the accepted tests into the project and prints the command; ``ingest`` takes the reports of that run.  The package
# starts no process, opens no connection and passes no environment: what it holds against a report is the attempt it belongs to — the
# module, the reviewed tests, the files as they were written, the reports that lay there before, and a word (the challenge) the command
# carries into the report.  It cannot prove that the command was run; the result says so (``execution_source``).

_INGEST_REASONS = {"BUILD_FAILED": "NOT_RUNNABLE", "TESTS_NOT_STARTED": "NOT_RUNNABLE", "RESULT_UNAVAILABLE": "UNKNOWN"}
HUMAN_RESULT_NOTE = "результат запуска предоставлен человеком, пакет его не воспроизводил"
_REVIEW_NOTICE = ("код этих тестов написала модель и ещё не запускала: просмотрите перечисленные файлы до запуска; не правьте и не "
                  "форматируйте их после materialize — напечатанная команда уже отключает проверки стиля, а правка файла даст SOURCE_CHANGED. "
                  "Что проверить до запуска и как откатить — в HOW-TO-USE-AUTOTESTS.md пакета")


class _NotBuilt(Exception):
    def __init__(self, code: str, message: str, request: Any = None, fix: str | None = None):
        super().__init__(message)
        self.code, self.message, self.request, self.fix = code, message, request, fix


def _closed_note(coordinates: Mapping[str, Any], stage: str, again: bool, statement: str | None = None) -> dict[str, str]:
    """What a command asked on a closed attempt did not do, where the person expects it: the reports of a later run lie there and were not read — of the printed command or of another —, a statement
    that there are none was not recorded, or a new command was asked for.
    Nothing where the reports are the recorded ones, none lies there, or what lies there cannot be read, and nothing for the recorded statement said again: a line
    never fails the step."""
    root, attempt_id = Path(coordinates["run_root"]), str(coordinates["attempt"]["attempt_id"])
    if stage == "ingest" and statement is not None:
        try:
            if statement == (_execution_payload(root, attempt_id).get("execution_source") or {}).get("statement"):
                return {}
        except (AttributeError, KeyError, OSError, TypeError, ValueError):
            pass  # no record to hold the words against: they are said to be not recorded
        said = "Прогон уже закрыт, его результат не меняется: ваши слова о запуске без отчётов не записаны, все числа здесь — прежние. Чтобы учесть новый запуск, нужен "
    elif stage == "ingest":
        try:
            printed = _read_printed(root, attempt_id)
            if printed is None:
                return {}
            module_root = Path(coordinates["module_root"])
            location = module_root / printed["report_location"]
            found = _read_reports(Path(coordinates["manifest"]["project"]), coordinates, printed, _report_files(location, [location]))
            recorded = {row["digest"] for row in _execution_payload(root, attempt_id)["execution"].get("report_evidence") or []}
            if found.foreign is None and not {row["digest"] for row in _report_digest_evidence(found.snapshots, module_root)} - recorded:
                return {}
        except (AttributeError, HostStop, KeyError, OSError, TypeError, ValueError):
            return {}
        said = ("Прогон уже закрыт, его результат не меняется. В папке отчётов лежат отчёты " + ("более позднего запуска тестов" if found.foreign is None else "другого запуска тестов, не командой пакета")
                + ": они не прочитаны, все числа здесь — прежние. Чтобы учесть новый запуск, нужен ")
    elif again:
        said = "Прогон уже закрыт, его результат не меняется: новой команды нет. Чтобы запустить тесты и принять новый результат, нужен "
    else:
        return {}
    from tools.model_inputs import new_run_fix  # the one phrase of the new run of this package; loaded when the line is built

    return {"closed_note": said + new_run_fix(root)}


def _terminal_answer(coordinates: Mapping[str, Any], stage: str, again: bool = False, statement: str | None = None) -> int | None:
    """The answer of a command run again on an attempt that is closed: its result, exit code of the result.  *again*: a new command was asked for (``--again``, ``--restore``), *statement*:
    the reason the person gives for having no reports (``--no-reports --reason``)."""
    from tools.run_closure import read_terminal_result
    from tools.run_store import exit_code  # the owner, taken where it is read

    root, attempt_id = Path(coordinates["run_root"]), str(coordinates["attempt"]["attempt_id"])
    try:
        terminal = read_terminal_result(root, attempt_id)
    except KeyError:
        return None
    _print({
        "status": "ok", "stage": stage, "run_id": coordinates["manifest"]["run_id"], "attempt_id": attempt_id,
        "verdict": terminal.get("verification"), "accepted": terminal.get("accepted"), "finalization": "complete",
        **_closed_note(coordinates, stage, again, statement),
        **_quarantine_summary(root, attempt_id),
        **_style_notes(Path(coordinates["manifest"]["project"]), root, attempt_id),
        **_report_mismatch(root, attempt_id), **_run_numbers(root, attempt_id),
        **_automation_split(root, attempt_id), **(_late_lines(coordinates) if stage == "ingest" else {}),
    })
    return exit_code(terminal)


def _durable_carriers(coordinates: Mapping[str, Any]) -> dict[str, Any]:
    """The six carriers of an execution, from the attempt's durable evidence (as ``ingest`` reads them)."""
    from tools.accepted_set import read_effective_canonical
    from tools.run_receipts import read_attempt_receipt, read_execution_inputs  # the owner, taken where it is read

    root, attempt_id = Path(coordinates["run_root"]), str(coordinates["attempt"]["attempt_id"])
    effective = read_effective_canonical(root, attempt_id)
    inputs = read_execution_inputs(root, attempt_id)
    delta = read_attempt_receipt(root, attempt_id, "generated-delta", "ARTIFACT_PUBLISHED")["record"]
    revision = inputs["autotest_review"]["artifacts"]["autotest_review"]["automation_revision"]
    isolation = read_attempt_receipt(root, attempt_id, f"automation-review-boundary-r{revision}", "ARTIFACT_PUBLISHED")["record"]
    return {"document": effective["document"], "automation": inputs["automation_artifact"], "review": inputs["autotest_review"],
            "authorization": coordinates["authorization"], "isolation": isolation, "delta": delta}


def _closed_request(project: Path, coordinates: Mapping[str, Any], args: Any, carriers: Mapping[str, Any], closes: bool = False) -> tuple[Any, str, dict[str, Any], Path]:
    """The closed request of the attempt, admitted before anything is written or run."""
    from tools.run_tests import build_closed_execution_request, validate_execution_eligibility

    try:
        execution_root, language, module = _attempt_module(project, coordinates, args)
        coordinates = {**coordinates, "module": module}
        request, _compatibility = build_closed_execution_request(execution_root, language, module, carriers["document"], carriers["automation"], project)
    except HostStop as error:
        raise _NotBuilt(error.code, str(error)) from error
    except (ValueError, TypeError, OSError) as error:
        raise _NotBuilt(getattr(error, "code", "RUNNER_INPUT"), str(error)) from error
    try:
        _revalidate_execution_baseline(coordinates, request, closes)
        eligibility = validate_execution_eligibility(
            request, carriers["authorization"], carriers["automation"], carriers["review"], generated_delta_receipt=carriers["delta"],
            run_root=Path(coordinates["run_root"]), attempt_id=str(coordinates["attempt"]["attempt_id"]),
        )
    except HostStop as error:
        raise _NotBuilt(error.code, str(error), request, error.fix) from error
    except (ValueError, TypeError, OSError) as error:
        raise _NotBuilt("BASELINE_INCOMPLETE", str(error), request) from error
    if eligibility.get("ready") is not True:
        raise _NotBuilt(str(eligibility.get("reason_code", "RUNNER_INPUT")), "execution admission is not ready", request)
    return request, language, coordinates, execution_root


def _durable_request(coordinates: Mapping[str, Any], carriers: Mapping[str, Any], lower_bound: bool = False) -> tuple[Any, str]:
    """The closed request of the attempt from what the journal and the baseline say, without a look at the test files — for the statement of
    a human who ran nothing, which must not depend on files the human may have touched.  ``lower_bound`` (the check at ``submit``): a launcher that is not
    there yet is the shortest name of its kind, so that the length of the command is a lower bound, never a reason to skip the check."""
    from tools.automation_validation import required_symbol_pairs
    from tools.execution_adapters import ExecutionRequest, GRADLE, PYTEST, SYSTEM_MAVEN, command_for
    from tools.project_inventory import RuntimeUnavailableError, module_runtime_path, read_execution_baseline, system_maven_path

    root, attempt = Path(coordinates["run_root"]), coordinates["attempt"]
    module_root = Path(coordinates["module_root"]).resolve()
    try:
        baseline = read_execution_baseline(Path(str(coordinates["manifest"]["project"])), root, root / "baselines" / (str(attempt["baseline_digest"]).removeprefix("sha256:") + ".json"))
        automation, document = carriers["automation"], carriers["document"]
        artifacts = automation["artifacts"]
        files = {row["file_id"]: row for row in artifacts["generated_files"]}
        symbols = {(row["file_id"], row["symbol_id"]): row for row in artifacts["generated_symbols"]}
        selectors: list[str] = []
        for pair in sorted(required_symbol_pairs(dict(automation), dict(document))):
            locator = symbols[pair]["locator"]
            if baseline["adapter_id"] == PYTEST:
                node = locator["function_name"] if locator["kind"] == "python_module_function" else "::".join([*locator["qualified_class_name"].split("."), locator["method_name"]])
                selectors.append(f"{files[pair[0]]['path']}::{node}")
            else:
                selectors.append(f"{locator['class_fqn']}#{locator['method_name']}")
        adapter_id = baseline["adapter_id"]
        runtime_path = Path(baseline["interpreter_path"] if adapter_id == PYTEST else baseline["executable_path"] if adapter_id == SYSTEM_MAVEN else baseline["wrapper_path"])
        try:
            executable = str(system_maven_path(str(runtime_path)) if adapter_id == SYSTEM_MAVEN else module_runtime_path(module_root, runtime_path.as_posix()))
        except RuntimeUnavailableError:
            if not lower_bound:
                raise
            executable = {SYSTEM_MAVEN: "mvn", GRADLE: str(module_root / "gradlew"), PYTEST: str(module_root / "python")}.get(adapter_id, str(module_root / "mvnw"))
        profile = str(baseline["build_profile"])
        typed = tuple(sorted((str(key), str(value)) for key, value in baseline["adapter_parameters"].items()))
        reports, argv = command_for(adapter_id, executable, profile, selectors)
        request = ExecutionRequest(adapter_id, executable, tuple(argv), str(module_root), tuple(selectors), 600, reports, ("PROJECT_NATIVE_ENV",), profile, typed)
    except (KeyError, TypeError, ValueError, OSError) as error:
        raise HostStop("EXECUTION_COORDINATES", f"the closed request of the attempt cannot be rebuilt: {error}") from error
    return request, "python" if adapter_id == PYTEST else "java"


def cmd_exec(args: Any) -> int:
    """``exec`` started the build itself; now a human runs it.  The answer names the way out and nothing is read, written or started."""
    _print({"status": "error", "stage": "exec", "reason": "EXEC_REPLACED",
            "message": "exec больше не запускает сборку: тесты кладёт materialize, команду запускает человек, отчёты принимает ingest",
            "fix": "python -m tools.run_pipeline materialize --project <project> --run <run_id> → человек запускает напечатанную команду → "
                   "python -m tools.run_pipeline ingest --project <project> --run <run_id>"})
    return 2


def _challenge(request: Any, nonce: str) -> dict[str, Any]:
    """The word the printed command carries into the report: a system property of the test JVM (Maven), the name of the suite (pytest)."""
    from tools.execution_adapters import MAVEN, PYTEST, SYSTEM_MAVEN

    if request.adapter_id in {MAVEN, SYSTEM_MAVEN}:
        return {"kind": "system-property", "name": "pilot.run", "value": nonce}
    if request.adapter_id == PYTEST:
        return {"kind": "suite-name", "name": "junit_suite_name", "value": "PILOT-" + nonce}
    return {"kind": "not_available", "name": None, "value": None}  # Gradle does not hand a -D of the build to the test JVM


def _relative_executable(executable: str, base: Path) -> str:
    try:
        return Path(os.path.relpath(executable, base)).as_posix()
    except ValueError:
        return executable


def _human_command(project: Path, module_root: Path, module_relative: str, request: Any, challenge: Mapping[str, Any]) -> tuple[str, list[str]]:
    """The directory and the argument list a human runs: the closed request, from the root of the reactor for a Maven module of a
    multi-module project (``-pl <module> -am``), with the challenge in it.  A module the ``pom.xml`` of the project root does not take
    into its build (or with no ``pom.xml`` there) is a build of its own (a tests repository in one folder with the sources of an application): it runs from its own directory."""
    from tools.discover_project import in_reactor  # read where a command of Maven is built
    from tools.execution_adapters import GRADLE, MAVEN, SYSTEM_MAVEN, PYTEST, UNNAMED_PROFILE, declares_maven_profile

    argv = list(request.argv)
    if request.adapter_id in {MAVEN, SYSTEM_MAVEN}:
        named = [name for option in argv if option.startswith("-P") for name in option[2:].split(",")]
        from_reactor = module_relative not in {"", "."} and in_reactor(module_root, project, named)
        base = project if from_reactor else module_root
        executable = request.executable if request.adapter_id == SYSTEM_MAVEN else _relative_executable(request.executable, base)
        extra = ["-pl", module_relative, "-am", "-Dsurefire.failIfNoSpecifiedTests=false", "-DfailIfNoTests=false"] if from_reactor else []
        options = argv[1:-1]
        if request.build_profile == UNNAMED_PROFILE and not declares_maven_profile(project, module_root, UNNAMED_PROFILE):
            options.remove(f"-P{UNNAMED_PROFILE}")
        return ("." if from_reactor else module_relative), [executable, *options, *extra, f"-Dpilot.run={challenge['value']}", argv[-1]]
    if request.adapter_id == PYTEST:
        index = argv.index("--junitxml") + 2
        return module_relative, [_relative_executable(request.executable, module_root), *argv[1:index], "-o", f"junit_suite_name={challenge['value']}", *argv[index:]]
    assert request.adapter_id == GRADLE
    return module_relative, [_relative_executable(request.executable, module_root), *argv[1:]]


# cmd.exe takes 8191 characters, and gradlew.bat / mvn.cmd build a longer line inside themselves (the path of java, -classpath, options, then %*): 300 to 1500
# more, by the length of the project path and JAVA_HOME.  A printed command over this limit lists its tests by class; over it still, it is refused.
_LINE_LIMIT = 6000


def _python_tests(text: str) -> set[str]:
    """The pytest node ids (default collection) a generated file holds; empty when it does not parse."""
    try:
        return python_test_ids(ast.parse(text).body)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return set()


def _by_class(request: Any, artifacts: Mapping[str, Any]) -> tuple[str, ...]:
    """The selectors with each class (pytest: file) written once where every test it holds is selected — the same tests.  A Java class is listed by class only where the count of
    its test annotations equals the count of the selected methods: a helper with ``@Test``, a test no symbol names or a test in a nested class would be run by the class too."""
    from tools.execution_adapters import PYTEST
    from tools.run_tests import java_class_test_count

    pytest_run = request.adapter_id == PYTEST
    files = {row["file_id"]: row for row in artifacts["generated_files"]}
    whole: dict[str, set[str]] = {}  # the group -> every test of it, as a selector
    if pytest_run:
        for row in files.values():
            whole[row["path"]] = {f"{row['path']}::{node}" for node in _python_tests(row["content"])}
    else:
        tests = {(row["file_id"], row["symbol_id"]) for row in artifacts["implementation_relations"] if row["kind"] != "setup"}  # as ``required_symbol_pairs``: a setup helper (``given*``) is no test
        selected: dict[str, tuple[str, set[str]]] = {}  # the class -> its file and its selected methods
        for row in artifacts["generated_symbols"]:
            if (row["file_id"], row["symbol_id"]) in tests:
                locator = row["locator"]
                selected.setdefault(locator["class_fqn"], (row["file_id"], set()))[1].add(f"{locator['class_fqn']}#{locator['method_name']}")
        counted: dict[str, int | None] = {}  # the test annotations of a file, parsed once; what the code of the class runs, not what the answer declares
        for fqn, (file_id, methods) in selected.items():
            if file_id not in counted:
                counted[file_id] = java_class_test_count(Path(files[file_id]["path"]), files[file_id]["content"])
            if counted[file_id] == len(methods):
                whole[fqn] = methods
    group = lambda selector: selector.partition("::" if pytest_run else "#")[0]  # noqa: E731
    chosen: dict[str, set[str]] = {}
    for selector in request.selectors:
        chosen.setdefault(group(selector), set()).add(selector)
    listed = [name if whole.get(name) == chosen[name] else selector for selector in request.selectors for name in [group(selector)]]
    return tuple(dict.fromkeys(listed))


def _fitted(project: Path, module_root: Path, module_relative: str, request: Any, challenge: Mapping[str, Any],
            artifacts: Mapping[str, Any]) -> tuple[str, list[str], int]:
    """The command a human runs, by class where the plain one is over the limit and the same tests stay selected; and the length of its longer printed form."""
    from tools.execution_adapters import command_for

    longest = lambda working, command: max(len(form) for form in printed_forms(project, working, command))  # noqa: E731
    working, command = _human_command(project, module_root, module_relative, request, challenge)
    if longest(working, command) > _LINE_LIMIT:
        selectors = _by_class(request, artifacts)
        _reports, argv = command_for(request.adapter_id, request.executable, request.build_profile, selectors)
        working, command = _human_command(project, module_root, module_relative, dataclasses.replace(request, selectors=selectors, argv=argv), challenge)
    return working, command, longest(working, command)


def _fit_command(project: Path, module_root: Path, module_relative: str, request: Any, challenge: Mapping[str, Any],
                 artifacts: Mapping[str, Any]) -> tuple[str, list[str]]:
    """``_human_command`` that fits the limit in both printed forms: by class where the same tests stay selected, else ``COMMAND_NOT_PRINTABLE``."""
    working, command, length = _fitted(project, module_root, module_relative, request, challenge, artifacts)
    if length > _LINE_LIMIT:
        raise HostStop("COMMAND_NOT_PRINTABLE", f"команда запуска тестов — {length} знаков, предел {_LINE_LIMIT}: cmd.exe и .bat/.cmd сборщика длиннее не принимают, "
                       "а перечислить тесты по классам нельзя (выбраны не все тесты класса или в классе есть вложенный класс)",
                       "повтор materialize даст тот же отказ: тесты уже в проекте, команда не напечатана. Выход — новый прогон (scan с теми же --module, --docs, --profile "
                       "и флагом --new-run) с более узкой областью (--target) или проект в каталоге с более коротким путём")
    return working, command


_NOT_WRITTEN = "тесты ещё не записаны в проект"
_TOO_LONG_JAVA = ("сократи автоматизацию — меньше классов (файлов с тестами), без вложенных классов с тестами, без методов с @Test, не связанных с кейсами; "
                  "помощника подготовки оставь методом без @Test и свяжи как setup")
_TOO_LONG_PYTEST = ("сократи автоматизацию — меньше файлов с тестами, без функций и методов test_*, не связанных с кейсами; "
                    "помощника подготовки назови без префикса test_ и свяжи как setup")


def _unprintable_name(request: Any) -> str | None:
    """The characters of a selector (a class or a method of a test) that no shell takes as they are, else None."""
    for selector in request.selectors:
        for part in re.split("#|::", selector):
            try:
                command_token(part)
            except HostStop as stop:
                found = re.search(r"символ\(ы\) (.*?): ", str(stop))
                return found.group(1) if found else "?"
    return None


def command_too_long_row(project: Path, module_root: Path, module_relative: str, request: Any, artifacts: Mapping[str, Any]) -> dict[str, str] | None:
    """The row of ``submit`` when the command ``materialize`` would print for this automation cannot be printed, else None: ``RUNNER_COMMAND_TOO_LONG`` over the limit in a printed form,
    ``RUNNER_COMMAND_NOT_PRINTABLE`` where a name or a path holds a character no shell takes (the very refusal of ``materialize``, before anything is written into the project)."""
    from tools.execution_adapters import PYTEST

    try:
        _working, _command, length = _fitted(project, module_root, module_relative, request, _challenge(request, "0" * 16), artifacts)
    except HostStop as stop:
        if stop.code != "COMMAND_NOT_PRINTABLE":
            return None
        if (shown := _unprintable_name(request)) is not None:
            return {"path": "/artifacts/generated_symbols", "code": "RUNNER_COMMAND_NOT_PRINTABLE", "message": f"в имени метода или класса теста есть символ(ы) {shown}",
                    "fix": f"в имени метода или класса теста есть символ(ы) {shown}: cmd.exe, PowerShell или sh прочтут их как подстановку; переименуй так, чтобы в имени были только буквы, цифры и _ "
                           f"(без $), и повтори submit; {_NOT_WRITTEN}"}
        return {"path": "/artifacts/generated_files", "code": "RUNNER_COMMAND_NOT_PRINTABLE", "message": str(stop),
                "fix": f"{stop}; путь проекта или сборщика входит в команду запуска: человек переименовывает или переносит проект (или mvn, обёртку, интерпретатор) в каталог без этих символов "
                       f"и повторяет submit; {_NOT_WRITTEN}"}
    except (KeyError, TypeError, ValueError, OSError):
        return None
    if length <= _LINE_LIMIT:
        return None
    return {"path": "/artifacts/generated_files", "code": "RUNNER_COMMAND_TOO_LONG",
            "message": f"команда запуска этих тестов — {length} знаков, предел {_LINE_LIMIT}",
            "fix": f"команда запуска этих тестов — {length} знаков, предел {_LINE_LIMIT}: cmd.exe не принимает длиннее; "
                   + (_TOO_LONG_PYTEST if request.adapter_id == PYTEST else _TOO_LONG_JAVA)}


def command_text(tokens: Sequence[str]) -> str:
    return " ".join(command_token(token) for token in tokens)


def command_text_powershell(tokens: Sequence[str]) -> str:
    """The same tokens for PowerShell: ``& `` and every token in double quotes.  A line that starts with a quoted token is an expression there, not a
    call; Windows PowerShell 5.1 splits a bare ``-Dfoo.bar=baz`` at the dot and reads a comma as an array.  The characters that PowerShell expands in
    double quotes (``$`` and the back quote) are among those ``command_token`` refuses."""
    for token in tokens:
        command_token(token)
    return "& " + " ".join('"' + token + '"' for token in tokens)


def printed_forms(project: Path, working: str, command: Sequence[str]) -> tuple[str, str]:
    """The command as printed for cmd.exe/sh and for PowerShell.  A wrapper of the module (``mvnw.cmd``, ``gradlew``) is named by its absolute path:
    PowerShell never starts a program of the current directory by its bare name, nor do cmd.exe with NoDefaultCurrentDirectoryInExePath and sh.
    The array ``command`` that the receipt binds stays as it is.  A module in a folder of the project: the line goes into that folder itself — its paths are of the module, and
    a person starts it where the terminal is open, at the root."""
    first = str(command[0])
    wrapper = os.path.normpath(os.path.join(project, working, first))
    printed = [wrapper, *command[1:]] if not os.path.isabs(first) and os.path.isfile(wrapper) else list(command)
    shown, powershell = command_text(printed), command_text_powershell(printed)
    if working in ("", "."):
        return shown, powershell
    folder = os.path.normpath(os.path.join(project, working))
    return f"{'pushd' if os.name == 'nt' else 'cd'} {command_token(folder)} && {shown}", f'Push-Location -LiteralPath {command_text_powershell([folder])[2:]} -ErrorAction Stop; {powershell}'


def _pipeline_line(subcommand: str, project: Any, run_id: str, *tail: str) -> str:
    """``python -m tools.run_pipeline <subcommand> --project <project> --run <run>`` for a person, every value checked when it is printed
    (the project may come from the manifest on the disk): ``COMMAND_NOT_PRINTABLE`` where no shell takes one as it is."""
    return command_text([sys.executable, "-m", "tools.run_pipeline", subcommand, "--project", str(project), "--run", run_id, *tail])


def _api_line(subcommand: str, root: Any, *tail: str) -> str:
    """``python -m tools.api <subcommand> --run-root <run> …`` for a person: ``prepare`` and ``submit`` are the commands of ``tools.api``, ``run_pipeline`` has neither."""
    return command_text([sys.executable, "-m", "tools.api", subcommand, "--run-root", str(root), *tail])


def _command_line(project: Path, working: str, tokens: Sequence[str]) -> str:
    """The command for a refusal's fix: its text as ``materialize`` prints it, or the note that it cannot be printed."""
    try:
        shown, powershell = printed_forms(project, working, tokens)
        return f"{shown} (в PowerShell: {powershell})"
    except HostStop:
        return "(команда не печатается: путь в ней нельзя записать безопасно, см. ответ materialize)"


def _link(path: Path) -> bool:
    try:
        info = os.lstat(path)
    except OSError:
        return True
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)  # a symbolic link or a Windows reparse point


def _report_files(location: Path, allowed: Sequence[Path]) -> list[tuple[Path, os.stat_result]]:
    """The XML files under ``location`` — which has to lie inside one of ``allowed`` with no link on the way and holds no link or special
    file; (path, lstat) in path order.  A missing location is an empty list."""
    location = Path(os.path.abspath(location))
    base = next((root for root in allowed if location == root or root in location.parents), None)
    if base is None:
        raise HostStop("INGEST_REPORT_OUTSIDE_MODULE", f"{location} — не место отчётов сборки {allowed[0]}: ingest читает отчёты только там, куда их пишет команда из materialize")
    walk = base
    for part in location.relative_to(base).parts:
        walk = walk / part
        if os.path.lexists(walk) and _link(walk):
            raise HostStop("INGEST_REPORT_OUTSIDE_MODULE", f"на пути к отчётам {walk} — ссылка; пакет по ссылкам отчёты не читает")
    if _link(base) if os.path.lexists(base) else False:
        raise HostStop("INGEST_REPORT_OUTSIDE_MODULE", f"{base} — ссылка")
    if not os.path.lexists(location):
        return []
    found: list[tuple[Path, os.stat_result]] = []
    candidates = [location] if location.is_file() else []
    if location.is_dir():
        for directory, _folders, files, links in walk_confined(location):
            if links:
                raise HostStop("INGEST_REPORT_OUTSIDE_MODULE", f"в каталоге отчётов ссылка: {directory / sorted(links)[0]}")
            candidates.extend(directory / name for name in files)
    for path in sorted(candidates):
        if path.suffix.lower() != ".xml":
            continue
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode):
            raise HostStop("INGEST_REPORT_OUTSIDE_MODULE", f"{path} — не обычный файл")
        found.append((path, info))
    return found


def _file_fingerprint(path: Path, info: os.stat_result) -> tuple[int, int, str]:
    from tools.run_tests import NATIVE_REPORT_MAX_BYTES

    digest = "oversized"
    if info.st_size <= NATIVE_REPORT_MAX_BYTES:
        with path.open("rb") as stream:
            digest = hashlib.sha256(stream.read(NATIVE_REPORT_MAX_BYTES + 1)).hexdigest()
    return info.st_mtime_ns, info.st_size, digest


def _inventory_rows(project: Path, entries: Sequence[tuple[Path, os.stat_result]]) -> list[dict[str, Any]]:
    rows = []
    for path, info in entries:
        mtime_ns, size, digest = _file_fingerprint(path, info)
        rows.append({"path": path.relative_to(project).as_posix(), "mtime_ns": mtime_ns, "size": size, "sha256": digest})
    return rows


def _read_printed(root: Path, attempt_id: str) -> Mapping[str, Any] | None:
    """The command printed last, as it was recorded: a file of the project edited since is no part of that record.  ``None`` only where the journal publishes no command; a published
    one that does not read is a stop of its own — it was printed."""
    from tools.run_journal import derive_state  # the owners, taken where they are read
    from tools.run_lock import JournalRefusal
    from tools.run_receipts import publication_in, read_attempt_receipt

    try:
        state = derive_state(root)
        kind = last_command_kind(state, attempt_id)
        if publication_in(state, attempt_id, kind) is None:
            return None
        with as_recorded(root):
            return read_attempt_receipt(root, attempt_id, kind, "ARTIFACT_PUBLISHED")["record"]
    except JournalRefusal:  # a journal another command holds, or a broken one: it says its own code
        raise
    except (KeyError, ValueError, OSError) as error:
        from tools.model_inputs import new_run_fix  # loaded when the line is built, as ``_closed_note`` does

        raise HostStop("JOURNAL_CORRUPT", "команда запуска напечатана, но её запись в папке прогона не читается: файл записи стёрт или изменён",
                       f"верните файл записи, если он у вас есть; иначе нужен {new_run_fix(root)}") from error


def _reads_as_recorded(command: Callable[[Any], int]) -> Callable[[Any], int]:
    """Once the command of the tests is printed, ``materialize`` and ``ingest`` read the records of the run as they were written (``as_recorded``): a file of the project edited since is
    told by the comparison with the baseline, by its name — not by a record under the command that no longer reads."""
    @functools.wraps(command)
    def run(args: Any) -> int:
        from tools.run_journal import derive_state  # the owners, taken where they are read
        from tools.run_receipts import publication_in

        root = Path(args.project).resolve() / ".pilot-runs" / str(args.run)
        try:
            state = derive_state(root)
            attempt_id = str(state["attempts"][-1]["attempt_id"])
            printed = publication_in(state, attempt_id, last_command_kind(state, attempt_id)) is not None
        except (HostStop, IndexError, KeyError, TypeError, ValueError, OSError):
            printed = False  # no such run or a journal that does not read: the command says it itself
        with as_recorded(root) if printed else contextlib.nullcontext():
            return command(args)

    return run


def _new_command(project: Path, coordinates: Mapping[str, Any], printed: Mapping[str, Any]) -> Mapping[str, Any]:
    """The command of *printed* under the next number and a new word, with the reports that lie there now: from here on only the report of this command is taken."""
    from tools.run_journal import derive_state  # the owner, taken where it is read

    root, attempt_id, module_root = Path(coordinates["run_root"]), str(coordinates["attempt"]["attempt_id"]), Path(coordinates["module_root"])
    kind = next_command_kind(root, derive_state(root), attempt_id)
    facts = {key: value for key, value in printed.items() if key not in {"schema_version", "kind", "run_id", "attempt_id", "policy_profile", "digest"}}
    challenge = dict(printed["challenge"])
    if challenge["value"] is not None:  # Gradle carries no word: its old reports are told by the list alone
        word = hashlib.sha256(f"{attempt_id}\n{printed['generated_delta_digest']}\n{printed['execution_request_digest']}\n{kind}".encode("utf-8")).hexdigest()[:16]
        challenge["value"] = ("PILOT-" if challenge["kind"] == "suite-name" else "") + word
        facts["command"] = [token.replace(printed["challenge"]["value"], challenge["value"]) for token in printed["command"]]
    taken = time.time_ns()  # before the look at the reports
    facts.update(challenge=challenge, inventory_taken_ns=taken, command_digest=_canonical_digest({"working_directory": facts["working_directory"], "command": facts["command"]}),
                 report_inventory=_inventory_rows(project, _report_files(module_root / printed["report_location"], [module_root])))
    return _publish_bound(root, attempt_id, kind, facts)["record"]


def _new_command_note(project: Path, coordinates: Mapping[str, Any], printed: Mapping[str, Any]) -> dict[str, str]:
    """The line of ``materialize`` for a command printed after the first one.  Maven takes the classes of an edit for fresh when a source came back with its old time: only a person can remove them."""
    if printed["kind"] == "materialization-command":
        return {}
    note = "Это новая команда: отчёт прежней пакет уже не примет. Запустите её целиком."
    if printed["challenge"]["kind"] == "system-property":
        target = (Path(coordinates["module_root"]) / "target").relative_to(project).as_posix()
        note += f" Если исходники правили и вернули, сначала удалите {target}/classes и {target}/test-classes: иначе Maven может проверить старую правку."
    return {"new_command_note": note}


def _changed_files(coordinates: Mapping[str, Any], printed: Mapping[str, Any]) -> list[tuple[str, str]]:
    """The files of ``materialize`` that are not as it wrote them: (path from the project, the digest it wrote)."""
    module_root, project = Path(coordinates["module_root"]), Path(coordinates["manifest"]["project"])
    changed = []
    for row in printed["files"]:
        target = module_root / Path(row["path"])
        try:
            current = "sha256:" + hashlib.sha256(target.read_bytes()).hexdigest()
        except OSError:
            current = None
        if current != row["content_digest"]:
            changed.append((target.relative_to(project).as_posix(), row["content_digest"]))
    return changed


def _fresh_reports(project: Path, printed: Mapping[str, Any], entries: Sequence[tuple[Path, os.stat_result]]) -> list[tuple[Path, os.stat_result]]:
    """Of the reports on the disk those that are not as they lay when ``materialize`` looked, and not older than that look (a copy that kept an old time is an old report)."""
    before = {row["path"]: (row["size"], row["sha256"]) for row in printed["report_inventory"]}  # by the bytes: a copy or a checkout gives an old report a new time, a new run always writes other bytes
    return [(path, info) for path, info in entries
            if before.get(path.relative_to(project).as_posix()) != _file_fingerprint(path, info)[1:] and info.st_mtime_ns >= int(printed["inventory_taken_ns"])]


_SETTINGS = re.compile(r"(?:pytest|tox)\.ini|junit-platform\.properties|application[\w.-]*\.(?:ya?ml|properties)", re.IGNORECASE)  # what the tests ran with and do not write themselves; their data they may


def _code_written_after(project: Path, coordinates: Mapping[str, Any], printed: Mapping[str, Any], reports: Sequence[tuple[Path, os.stat_result]]) -> list[str]:
    """The tests of the run, the sources of the project and the files of its build written after the newest of *reports*: what the build ran may not be what lies there now — a file edited for the run and then put
    back has its old bytes, and only its time tells.  These, and the settings no test writes (``_SETTINGS``), by the newest report: any other file, and a source written while the tests ran, may be written by the tests themselves —
    who changed those the words of ``INGEST_REQUEST_CHANGED`` ask the person.  A time ahead of the clock tells nothing, and no link is followed."""
    from tools.project_inventory import is_build_file  # as the journal below
    from tools.run_journal import frozen_baseline  # the journal: read where the reports are judged

    newest, now = max(info.st_mtime_ns for _path, info in reports), time.time_ns()
    module_root = Path(coordinates["module_root"])
    paths = [(module_root / Path(row["path"])).relative_to(project).as_posix() for row in printed["files"]]
    frozen = frozen_baseline(Path(coordinates["run_root"]), coordinates["attempt"])
    paths += [str(row["project_path"]) for key in ("inputs", "secret_inputs") for row in frozen.get(key) or [] if is_source(str(row["project_path"])) or is_build_file(str(row["project_path"])) or _SETTINGS.fullmatch(Path(str(row["project_path"])).name)]  # a source with a password in it is code too
    found = []
    for path in dict.fromkeys(paths):
        try:
            written = os.stat(project / path, follow_symlinks=False).st_mtime_ns
        except OSError:
            continue
        if newest < written <= now:
            found.append(path)
    return found


REPLACED = "replaced"  # the folder of the run that keeps what ``materialize --restore`` wrote over: ``<run>/replaced/<path from the project>``
MAX_KEPT_NUMBER = 99  # a name that is taken gets a number up to this one; beyond it the file is not touched


def _keep_replaced(project: Path, root: Path, anchor: Path, target: Path, shown: str, wrote: str) -> str | None:
    """The file a person changed is copied into ``<run>/replaced/<shown>`` (a name taken by other bytes gets a number: ``name.2.ext``) before ``--restore`` writes the answer over it.
    The path of the copy relative to the run, or ``None`` where there is nothing to keep: the file is gone, or its bytes are those materialize wrote.  A copy that cannot be made
    raises — the caller leaves the file as it is."""
    from tools.confined_output import OutputConfinementError, create_confined_bytes_exclusive, read_confined_bytes  # the readers and writers of the confined files, as the restore's own

    current = read_confined_bytes(project, anchor, target)
    if current is None or "sha256:" + hashlib.sha256(current).hexdigest() == wrote:
        return None
    relative = Path(*Path(shown).parts)
    for number in range(1, MAX_KEPT_NUMBER + 1):
        name = relative.name if number == 1 else f"{relative.stem}.{number}{relative.suffix}"
        copy = root / REPLACED / relative.parent / name
        try:
            create_confined_bytes_exclusive(project, root, copy, current)  # taken by the same bytes: that is the copy already
        except OutputConfinementError as error:
            if "differs" in str(error):
                continue
            raise
        return copy.relative_to(root).as_posix()
    raise OutputConfinementError("no free name for the copy")


def _restore_files(coordinates: Mapping[str, Any], printed: Mapping[str, Any], kept: dict[str, str] | None = None) -> tuple[list[str], list[str]]:
    """``materialize --restore``: write again, from the reviewed answer of the journal, each file that is not as materialize wrote it —
    only when the bytes of the answer are the digest materialize recorded.  Before that the file as the person left it is copied into the folder of the run (*kept*: file → copy).
    (restored, not restorable)"""
    kept = {} if kept is None else kept
    from tools.confined_output import OutputConfinementError, atomic_write_confined_bytes_at_root, read_confined_bytes
    from tools.generated_delta import journal_automation
    from tools.run_receipts import read_attempt_receipt

    root, attempt_id = Path(coordinates["run_root"]), str(coordinates["attempt"]["attempt_id"])
    module_root, project = Path(coordinates["module_root"]).resolve(), Path(coordinates["manifest"]["project"])
    anchor = module_root / read_attempt_receipt(root, attempt_id, "generated-delta", "ARTIFACT_PUBLISHED")["record"]["delta"]["test_root"]  # as materialize
    inputs = journal_automation(root, attempt_id)
    answered = {row["path"]: row for row in inputs["automation"]["artifacts"]["generated_files"]} if inputs else {}
    wanted = {path: digest for path, digest in _changed_files(coordinates, printed)}
    restored, stuck = [], []
    for row in printed["files"]:
        target = module_root / Path(row["path"])
        shown = target.relative_to(project).as_posix() if target.is_relative_to(project) else str(target)
        if shown not in wanted:
            continue
        content = answered.get(row["path"], {}).get("content")
        data = content.encode("utf-8") if isinstance(content, str) else None
        if data is None or not target.parent.is_dir() or "sha256:" + hashlib.sha256(data).hexdigest() != row["content_digest"]:
            stuck.append(shown)
            continue
        try:  # what a person made of the file is kept in the folder of the run before it is written over; no copy — the file is not touched
            kept_as = _keep_replaced(project, root, anchor, target, shown, row["content_digest"])
        except (OSError, OutputConfinementError):
            stuck.append(shown)
            continue
        if kept_as:
            kept[shown] = kept_as
        try:  # the writer of materialize: every directory from the project down is checked, a temporary file is replaced in
            atomic_write_confined_bytes_at_root(project, anchor, target, data)
            written = read_confined_bytes(project, anchor, target) == data
        except (OSError, OutputConfinementError):
            written = False
        (restored if written else stuck).append(shown)
    return restored, stuck


_OWN_TESTS_NOTE = ("тесты прошлых прогонов лежат в проекте с момента scan и запускаются вместе с новыми: обычная сборка видит и те, и другие, а счёт пакета — только новые; "
                   "если прежние не нужны, удалите, когда этот прогон закрыт, и начните новый scan")


def _stand_paths_note(project: Path, root: Path, attempt: Mapping[str, Any]) -> dict[str, str]:
    """The line of ``materialize`` for a module at a stand: the paths of the cases and of the project's own tests differ by one first segment (``existing_tests.prefix_difference``) — the person checks the address before the
    build.  The value of the variable is not read and nothing is sent; a run whose files do not read gets no line, never a failure."""
    from tools import existing_tests, stand  # modules of the mode-B delivery, as _stand_fail_note's
    from tools.accepted_set import read_effective_canonical  # the journal by its owners, read where the line is made
    from tools.model_records import context_receipts  # the same
    from tools.run_journal import derive_state, frozen_inventory  # the same
    from tools.secret_rules import shown_word  # the name of the variable and the segment are words of the project

    module = stand.module_stand(project, root, attempt)
    if module is None:
        return {}
    try:
        attempt_id = str(attempt["attempt_id"])
        receipts = context_receipts(root, attempt_id, derive_state(root))
        inventory = frozen_inventory(project, root, str(receipts[0]["inventory_digest"]))
        document = read_effective_canonical(root, attempt_id)["document"]
        found = existing_tests.prefix_difference(document, existing_tests.call_pairs(project, inventory))
    except (KeyError, IndexError, OSError, TypeError, ValueError):
        return {}
    if found is None:
        return {}
    name, segment = shown_word(module["service_url_env"], ".skillsrc: service_url_env"), shown_word(found[0], "сегмент пути")
    return {"stand_paths_note": f"Пути кейсов начинаются с /{segment}, тесты проекта ходят без него. До сборки проверьте: {name} плюс /{segment}/… — настоящий адрес приложения?" if found[1] else
                                f"Тесты проекта ходят с /{segment}, а пути кейсов — без него. До сборки проверьте: {name} оканчивается на /{segment}?"}


def _moved_files(project: Path, root: Path) -> tuple[str | None, str] | None:
    """``(the code status names, the files)`` of a project that moved since ``scan``; None where no file moved.  It never fails the step."""
    try:
        drift = _status_result(project, root.name).get("drift") or {}
    except Exception:  # noqa: BLE001  # the answer stays itself
        return None
    changed = [str(path) for path in drift.get("changed") or []]
    if not changed or drift.get("rules_changed"):
        return None
    return drift.get("code"), ", ".join(changed[:5]) + (f" и ещё {len(changed) - 5}" if len(changed) > 5 else "")


def _project_changed_note(project: Path, root: Path) -> dict[str, str]:
    """The line of a command printed again over a project that moved: ``ingest`` will not take its report — said before the person runs it, with the files and the two ways out."""
    if not (moved := _moved_files(project, root)):
        return {}
    from tools.model_inputs import new_run_fix  # loaded when the line is built

    return {"project_changed_note": f"файлы проекта изменились после scan: {moved[1]} — пока они такие, отчёт этой команды пакет не примет: верните их; не вернуть — {new_run_fix(root)}"}


def _materialize_answer(project: Path, coordinates: Mapping[str, Any], printed: Mapping[str, Any], *, repeated: bool, restored: Sequence[str] = (), stuck: Sequence[str] = (),
                        kept: Mapping[str, str] | None = None) -> int:
    from tools.carry import own_tests_left  # the answer names what lies in the project from earlier runs; the commands of mode B take no carry otherwise

    root, attempt_id = Path(coordinates["run_root"]), str(coordinates["attempt"]["attempt_id"])
    module_root = Path(coordinates["module_root"])
    changed = []
    for row in printed["files"]:
        try:
            current = "sha256:" + hashlib.sha256((module_root / Path(row["path"])).read_bytes()).hexdigest()
        except OSError:
            current = None
        if current != row["content_digest"]:
            changed.append((module_root / Path(row["path"])).relative_to(project).as_posix())
    command = printed["command"]
    working = printed["working_directory"]
    try:
        shown, shown_powershell = printed_forms(project, working, command)
        tail = f'--run {root.name}'
        ingest = f'{command_text([sys.executable, "-m", "tools.run_pipeline", "ingest", "--project", str(project)])} {tail}'
        ingest_powershell = f'{command_text_powershell([sys.executable, "-m", "tools.run_pipeline", "ingest", "--project", str(project)])} {tail}'
    except HostStop as stop:
        _print({"status": "error", "stage": "materialize", "reason": stop.code, "message": str(stop), "fix": stop.fix, "attempt_id": attempt_id})
        return 2
    _print({
        "status": "ok", "stage": "materialize", "run_id": coordinates["manifest"]["run_id"], "attempt_id": attempt_id,
        "repeated": repeated, "working_directory": working, "command": command,
        "command_text": shown, "command_text_powershell": shown_powershell,
        "report_location": printed["report_location"], "challenge": printed["challenge"]["kind"], **_new_command_note(project, coordinates, printed),
        **(_project_changed_note(project, root) if repeated else {}),
        "files_to_review": [(module_root / Path(row["path"])).relative_to(project).as_posix() for row in printed["files"]],
        **({"files_changed_since_materialize": changed} if changed else {}),
        **({"files_restored": list(restored)} if restored else {}),
        **({"files_not_restorable": list(stuck)} if stuck else {}),
        **({"files_kept": dict(kept), "kept_note": "Ваш вариант сохранён: " + "; ".join(f"{path} → {copy}" for path, copy in kept.items()) + " (путь — от папки прогона)"} if kept else {}),
        **({"own_tests_left": {**own, "note": _OWN_TESTS_NOTE}} if (own := own_tests_left(root, attempt_id)) else {}),
        **({"left_temporaries": left, "left_temporaries_note": f"остался временный файл пакета {', '.join(left)}, его можно удалить"}
           if (left := left_temporaries(project, root, coordinates["attempt"])) else {}),
        "review_required": True, "note": _REVIEW_NOTICE,
        "service_note": "если у модуля есть стенд (service_url_env), поднимите его до запуска; пакет к нему не обращается. Значение переменной — базовый адрес, от которого в документе даны пути, с префиксом, если он есть",
        **_stand_paths_note(project, root, coordinates["attempt"]),
        "ask": MATERIALIZED_ASK, "next": ingest, "next_powershell": ingest_powershell,
    })
    return 0


def _close_incomplete_materialization(root: Path, attempt_id: str) -> int | None:
    """Tests written only in part (a file could not be written): the files written are already cleaned by the plan; the attempt is closed here, not by a new run.  None when whole."""
    from tools.finalize_attempt import finalize_durable_branch_attempt, partial_delta

    delta = partial_delta(root, attempt_id)
    if delta is None:
        return None
    failed = next((str(row["path"]) for row in delta["files"] if row.get("materialization") == "NOT_MATERIALIZED"), "?")
    try:
        finalize_durable_branch_attempt(root, attempt_id)
    except (KeyError, TypeError, ValueError, OSError, RuntimeError) as error:  # as the neighbours: an answer with the attempt, never the bare one of the general handler
        _print({"status": "error", "stage": "materialize", "reason": "FINALIZATION", "message": str(error), "attempt_id": attempt_id,
                "fix": "попытку закрывает finish (python -m tools.run_pipeline finish --project <project> --run <run_id>): он идёт той же веткой"})
        return 2
    _print({"status": "error", "stage": "materialize", "reason": "MATERIALIZATION_INCOMPLETE", "attempt_id": attempt_id, "accepted": False,
            "message": f"тесты записаны в проект не полностью: файл {failed} не записан (ошибка записи); записанные пакетом файлы убраны, попытка закрыта",
            "fix": "причину ошибки записи (место на диске, права, длина пути, антивирус) исправляет человек; затем новый прогон тем же scan с флагом --new-run"})
    return 2


def _unprepared_next(project: Path, run_id: str) -> dict[str, str]:
    """``next`` of ``EXECUTION_NOT_PREPARED``: the step ``status`` names; none where it names ``materialize`` again (the ``fix`` says what a person does first)."""
    try:
        status = _status_result(project, run_id)
        command = status.get("next_command")
        if not command or status["next"]["verb"] == "materialize":
            return {}
        from tools.next_step import review_add  # the words of the flags stand with the other words of ``next``

        add = review_add(command)
        return {"next": command, **({"next_command_add": add} if add else {})}
    except Exception:  # noqa: BLE001  # the refusal stays itself
        return {}


def _refused_after_result(project: Path, root: Path, attempt_id: str) -> int:
    _print({"status": "error", "stage": "materialize", "reason": "INGEST_REASON_AFTER_RESULT", "message": "результат запуска уже записан: новая команда его не изменит", "attempt_id": attempt_id,
            "fix": f"закончить этот прогон — {_pipeline_line('ingest', project, root.name)}; запустить тесты заново — новый прогон (scan --new-run)"})
    return 2


@_one_closure
@_reads_as_recorded
def cmd_materialize(args: Any) -> int:
    """The accepted tests into the project, then the command a human runs — nothing is started."""
    from tools.execution_adapters import request_digest

    project = Path(args.project).resolve()
    try:
        coordinates = _validated_execution_coordinates(project, args.run)
    except HostStop as error:
        _print({"status": "error", "stage": "materialize", "reason": error.code, "message": str(error)})
        return 2
    answered = _terminal_answer(coordinates, "materialize", bool(getattr(args, "again", False) or getattr(args, "restore", False)))
    if answered is not None:
        return answered
    root, attempt = Path(coordinates["run_root"]), coordinates["attempt"]
    attempt_id = str(attempt["attempt_id"])
    try:
        printed = _read_printed(root, attempt_id)
    except HostStop as stop:
        _print({"status": "error", "stage": "materialize", "reason": stop.code, "message": str(stop), "fix": stop.fix, "attempt_id": attempt_id})
        return 2
    if printed is not None:
        kept: dict[str, str] = {}
        restore, again = getattr(args, "restore", False), getattr(args, "again", False)
        recorded = receipt_installed(root, attempt_id, "execution-receipt", "unsafe execution receipt path")
        if again and recorded:
            return _refused_after_result(project, root, attempt_id)
        restored, stuck = _restore_files(coordinates, printed, kept) if restore else ([], [])
        if (restore or again) and not recorded:  # a report made before this moment may be of other code
            try:
                printed = _new_command(project, coordinates, printed)
            except (HostStop, KeyError, TypeError, ValueError, OSError) as error:
                _print({"status": "error", "stage": "materialize", "reason": getattr(error, "code", "MATERIALIZATION_COMMAND_UNBOUND"), "message": str(error), "attempt_id": attempt_id,
                        "fix": "уберите причину из message и повторите ту же команду: тесты уже в проекте, повтор безопасен"})
                return 2
        return _materialize_answer(project, coordinates, printed, repeated=True, restored=restored, stuck=stuck, kept=kept)
    if getattr(args, "restore", False):
        _print({"status": "error", "stage": "materialize", "reason": "MATERIALIZE_RESTORE_NOTHING", "message": "тесты ещё не положены в проект: восстанавливать нечего",
                "fix": "materialize без --restore", "attempt_id": attempt_id})
        return 2
    try:
        command_text([sys.executable, str(project), str(attempt["module"])])  # what the printed lines will hold, before anything is written
        _attempt_module(project, coordinates, args)  # the module of the call is settled before the tests are written
        _prepare_execution(coordinates)
    except HostStop as stop:
        _print({"status": "error", "stage": "materialize", "reason": stop.code, "message": str(stop), **({"fix": stop.fix} if stop.fix else {}),
                **(_unprepared_next(project, args.run) if stop.code == "EXECUTION_NOT_PREPARED" else {}), "attempt_id": attempt_id})
        return 2
    incomplete = _close_incomplete_materialization(root, attempt_id)
    if incomplete is not None:
        return incomplete
    try:
        carriers = _durable_carriers(coordinates)
    except (HostStop, KeyError, ValueError, TypeError, OSError) as error:
        _print({"status": "error", "stage": "materialize", "reason": getattr(error, "code", "RUNNER_INPUT"), "message": str(error), "attempt_id": attempt_id})
        return 2
    try:
        request, language, coordinates, execution_root = _closed_request(project, coordinates, args, carriers, closes=True)  # materialize: a changed project closes the run
    except _NotBuilt as error:
        return _reject_prestart_execution(coordinates, error.code, error.message, request=error.request,
                                          automation_artifact=carriers["automation"], autotest_review=carriers["review"], fix=error.fix)
    delta = carriers["delta"]["delta"]
    digest = request_digest(request)
    nonce = hashlib.sha256(f"{attempt_id}\n{delta['digest']}\n{digest}".encode("utf-8")).hexdigest()[:16]
    challenge = _challenge(request, nonce)
    module_relative = str(attempt["module"])
    try:
        working, command = _fit_command(project, Path(coordinates["module_root"]), module_relative, request, challenge, carriers["automation"]["artifacts"])
        command_text([working, *command])  # a command that cannot be printed is not published as one
    except HostStop as stop:
        _print({"status": "error", "stage": "materialize", "reason": stop.code, "message": str(stop), "fix": stop.fix, "attempt_id": attempt_id})
        return 2
    taken = _published_ns(root, attempt_id, "generated-delta")  # before the look at the reports, and the same on a repeat after a cut
    try:
        entries = _report_files(Path(coordinates["module_root"]) / request.report_paths[0], [Path(coordinates["module_root"])])
    except HostStop as stop:  # the tests are already in the project: the person removes the link, the repeat goes on
        _print({"status": "error", "stage": "materialize", "reason": stop.code, "message": str(stop), "attempt_id": attempt_id,
                "fix": stop.fix or "уберите ссылку на пути к отчётам (причина в message) и повторите materialize: тесты уже записаны, повтор безопасен"})
        return 2
    facts = {
        "baseline_digest": attempt["baseline_digest"], "generated_delta_digest": delta["digest"], "execution_request_digest": digest,
        "language": language, "module": module_relative, "working_directory": working, "command": command,
        "command_digest": _canonical_digest({"working_directory": working, "command": command}),
        "report_location": request.report_paths[0], "inventory_taken_ns": taken, "report_inventory": _inventory_rows(project, entries), "challenge": challenge,
        "files": [{"path": row["path"], "content_digest": row["content_digest"]} for row in delta["files"] if row.get("materialization") == "MATERIALIZED"],
    }
    try:
        published = _publish_bound(root, attempt_id, "materialization-command", facts)
    except (KeyError, TypeError, ValueError, OSError) as error:
        _print({"status": "error", "stage": "materialize", "reason": getattr(error, "code", "MATERIALIZATION_COMMAND_UNBOUND"), "message": str(error), "attempt_id": attempt_id})
        return 2
    return _materialize_answer(project, coordinates, published["record"], repeated=False)


def _tree(content: bytes) -> ET.Element | None:
    """The root of a report, or None where it does not read: cut, empty, over the limit (``b""``)."""
    try:
        return ET.fromstring(content)
    except (ET.ParseError, LookupError, ValueError):  # an unknown encoding is no report either
        return None


def _word_in(challenge: Mapping[str, Any], content: bytes) -> str:
    """Whose report it is by the word in it: ``ours`` — of the last printed command, ``other`` — of another one (a file that holds a test of another run beside our word too), ``none`` — no word.  A report that does not read is ours where its bytes hold the word."""
    tree = _tree(content)
    if tree is None:
        return "ours" if str(challenge["value"]).encode("utf-8") in content else "none"
    seen, foreign = set(), False
    walk = [(tree, False)]
    while walk:
        node, ours = walk.pop()
        said = ({str(item.get("value")) for item in node.iterfind("properties/property") if item.get("name") == challenge["name"]} if challenge["kind"] == "system-property"
                else {name for name in (str(node.get("name")),) if name.startswith("PILOT-")})
        seen |= said
        ours = challenge["value"] in said or ours and not said  # the word of a suite is of the suites inside it too
        foreign = foreign or not ours and node.find("testcase") is not None
        walk += [(child, ours) for child in node if child.tag == "testsuite"]
    return "ours" if challenge["value"] in seen and not foreign else "other" if seen else "none"


class _Reading(NamedTuple):
    """What the reports that lie where the build writes them say of the last printed command."""
    fresh: list[tuple[Path, os.stat_result]]  # those that are judged: fresh, with its word (Gradle has no word: all the fresh ones)
    snapshots: Mapping[Path, bytes]  # their bytes
    foreign: str | None  # the refusal where fresh reports lie and none is of this command
    unread: list[str]  # the judged ones that do not read; where no fresh one has a word, all of them when none reads by itself
    too_big: list[str]  # those the limits of the reading refuse: one over its own, the one that goes over that of all together
    old_word: bool  # a report with the word of this command that only its time makes old
    edited: list[str]  # the files written after the run of the judged ones
    no_tests: bool  # every judged report proves that no test was collected
    tests: int  # the test cases they hold; a row of pytest for a file it could not import is no test
    skipped: int


def _read_reports(project: Path, coordinates: Mapping[str, Any], printed: Mapping[str, Any], entries: Sequence[tuple[Path, os.stat_result]]) -> _Reading:
    """The one reading of the reports: whose, fresh, readable, of the code that lies there, how many tests ran.  ``ingest``, a statement that there are none and the words of a closed run
    read this and open no report of their own.  A report that is not judged lies beside the others — of an earlier command, of all the tests of the project, unreadable."""
    from tools.execution_adapters import is_zero_test_report  # the adapters are loaded where a report is read

    challenge, fresh, seen = printed["challenge"], _fresh_reports(project, printed, entries), set()

    def ours(content: bytes) -> bool:
        seen.add(whose := _word_in(challenge, content))
        return whose == "ours"

    snapshots = _report_snapshots(tuple(path for path, _info in fresh), None if challenge["kind"] == "not_available" else ours)
    foreign = None if snapshots or not seen else "INGEST_CHALLENGE_MISMATCH" if "other" in seen else "INGEST_CHALLENGE_MISSING"
    judged, lying = [row for row in fresh if row[0] in snapshots], snapshots
    if foreign == "INGEST_CHALLENGE_MISSING":  # a report that does not read shows no word: where none reads, that is what is wrong with them
        lying = {path: content for one, _info in fresh for path, content in _report_snapshots((one,)).items()}  # each by itself: the limit of all together is no fault of one
    sizes = {path.resolve(): info.st_size for path, info in entries}
    over = {path for path, content in lying.items() if not content and sizes.get(path)}  # no bytes of a file that has some: the reading refused it
    too_big = [path.relative_to(project).as_posix() for path in lying if path in over]
    unread = [path.relative_to(project).as_posix() for path, content in lying.items() if path not in over and _tree(content) is None]
    if not snapshots and len(unread) < len(lying):
        unread = []
    old_word = False
    if not judged and challenge["kind"] != "not_available":
        lay = {row["sha256"] for row in printed["report_inventory"]}  # what lay there is old, whatever its time
        older = tuple(path for path, info in entries if info.st_mtime_ns < int(printed["inventory_taken_ns"]) and _file_fingerprint(path, info)[2] not in lay)
        old_word = any(_word_in(challenge, content) == "ours" for content in _report_snapshots(older).values())
    cases = [case for content in snapshots.values() if (tree := _tree(content)) is not None for case in tree.iter("testcase")
             if case.get("classname") or not any(row.get("message") == "collection failure" for row in case.iter("error"))]
    return _Reading(judged, snapshots, foreign, unread, too_big, old_word, _code_written_after(project, coordinates, printed, judged) if judged else [],
                    all(is_zero_test_report(content) for content in snapshots.values()), len(cases), sum(case.find("skipped") is not None for case in cases))


def _over_limit(names: Sequence[str]) -> str:
    from tools.run_tests import NATIVE_REPORT_MAX_BYTES, NATIVE_REPORT_SET_MAX_BYTES  # the limits of the reading, said where it refused

    return f"{', '.join(names[:5])} — больше предела, пакет такие не читает (отчёт — до {NATIVE_REPORT_MAX_BYTES >> 20} МБ, все вместе — до {NATIVE_REPORT_SET_MAX_BYTES >> 20} МБ)"


def _ran_at_and_duration(snapshots: Mapping[Path, bytes], entries: Sequence[tuple[Path, os.stat_result]]) -> tuple[str, float]:
    """The time of the run and its length from the reports alone: the newest ``timestamp`` of a suite (pytest), else the newest report
    file; the sum of the ``time`` of the test cases."""
    stamps: list[datetime] = []
    duration = 0.0
    for content in snapshots.values():
        try:
            tree = ET.fromstring(content)
        except ET.ParseError:
            continue
        for suite in tree.iter("testsuite"):
            try:
                parsed = datetime.fromisoformat(suite.get("timestamp", ""))
            except ValueError:
                continue
            stamps.append(parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc))
        for case in tree.iter("testcase"):
            try:
                duration += float(case.get("time", 0) or 0)
            except ValueError:
                pass
    if stamps:
        return max(stamps).isoformat(), round(duration, 3)
    newest = max((info.st_mtime_ns for _path, info in entries), default=0)
    return datetime.fromtimestamp(newest / 1_000_000_000, timezone.utc).isoformat(), round(duration, 3)


def _ingest_refusal(attempt_id: str, code: str, message: str, fix: str, **extra: Any) -> int:
    _print({"status": "error", "stage": "ingest", "reason": code, "message": message, "fix": fix, "attempt_id": attempt_id, **extra})
    return 2


def _publish_result_receipt(coordinates: Mapping[str, Any], report: Mapping[str, Any]) -> Mapping[str, Any]:
    """The result of the attempt as a receipt: a pure function of the report, installed, a missing publication written (the same bytes), or refused
    (other bytes) — never bound from what lies on the disk."""
    from tools.execution_journal import record_execution_unknown
    from tools.run_journal import derive_state
    from tools.run_receipts import read_attempt_receipt  # the owner, taken where it is read

    root, attempt_id = Path(coordinates["run_root"]), str(coordinates["attempt"]["attempt_id"])
    try:
        published = _publish_bound(root, attempt_id, "execution-receipt", {"payload": dict(report)})
    except (KeyError, TypeError, ValueError, OSError) as error:
        raise HostStop(getattr(error, "code", "EXECUTION_RECEIPT"), f"the result receipt could not be installed: {error}") from error
    record = read_attempt_receipt(root, attempt_id, "execution-receipt", "ARTIFACT_PUBLISHED")["record"]
    if record.get("payload") != dict(report):
        raise HostStop("EXECUTION_RECEIPT", "execution receipt read-back does not equal the report")
    if report.get("verdict") == "UNKNOWN" and not any(
        event.get("attempt_id") == attempt_id and event.get("event_type") == "EXECUTION_UNKNOWN" for event in derive_state(root)["events"]
    ):
        record_execution_unknown(root, attempt_id, str(record["digest"]))
    return published


def _record_late_drift(coordinates: Mapping[str, Any], request: Any, report: Mapping[str, Any]) -> None:
    """A result recorded by an ingest that was cut before the attempt was closed: if the project or the runtime moved since, that is said once
    (``resume-validation``) and the attempt closes as not accepted (BASELINE_DRIFT, SKILLSRC_DRIFT) — never as the PASS that was recorded.  Not
    asked again once the finalization is written or the drift published; a rejection before the start (NOT_RUNNABLE) has nothing to hold."""
    from tools.finalize_attempt import freeze_drift
    from tools.run_closure import finalization_written
    from tools.run_receipts import read_resume_validation_if_present  # the owner, taken where it is read

    root, attempt_id = Path(coordinates["run_root"]), str(coordinates["attempt"]["attempt_id"])
    if report.get("verdict") == "NOT_RUNNABLE":
        return
    if finalization_written(root, attempt_id) or read_resume_validation_if_present(root, attempt_id) is not None:
        return
    try:
        _revalidate_execution_baseline(coordinates, request)
    except HostStop as drift:
        freeze_drift(root, attempt_id, drift.code)


def _project_classes(coordinates: Mapping[str, Any]) -> tuple[frozenset[str], frozenset[str]] | None:
    """``(main, test)`` Java classes of the inventory the attempt's baseline froze at ``scan`` (U11: the receipt is read, the disk is not walked); None when
    the receipt does not read back — the failures are then named by their type only."""
    from tools.project_inventory import InventoryError, java_classes, read_execution_baseline, read_inventory_receipt  # the inventory is read only for a Java run

    root, attempt = Path(coordinates["run_root"]), coordinates["attempt"]
    project = Path(str(coordinates["manifest"]["project"]))
    try:
        baseline = read_execution_baseline(project, root, root / "baselines" / (str(attempt["baseline_digest"]).removeprefix("sha256:") + ".json"))
        inventory = read_inventory_receipt(project, root, root / "inventories" / (str(baseline["inventory_digest"]).removeprefix("sha256:") + ".json"))
    except (InventoryError, KeyError, OSError, TypeError, ValueError):
        return None
    return java_classes(inventory)


def _failure_context(language: str, coordinates: Mapping[str, Any]) -> dict[str, Any]:
    """What ``ingest_reports`` needs to name the kind of a failure (rule J): the classes of the project of a Java run; a Python run, or an inventory that does not
    read back, gives nothing — the failures are then named as they were."""
    classes = _project_classes(coordinates) if language == "java" else None
    return {"project_classes": classes[0], "test_classes": classes[1]} if classes else {}


def _failure_classes(report: Mapping[str, Any]) -> dict[str, Any]:
    """The count of each kind of failure of a Java run for ``ingest`` (a run of an older version, or a Python one, has no kinds: nothing)."""
    from tools.quarantine import stand_is_silent  # the one reading of a failure of a silent stand: the report and the question to the person name it the same

    counts: dict[str, int] = {}
    for row in report.get("failed_methods") or []:
        if isinstance(row, Mapping) and row.get("failure_class"):
            kind = "stand" if stand_is_silent(str(row.get("failure_type") or ""), str(row.get("message") or "")) else str(row["failure_class"])
            counts[kind] = counts.get(kind, 0) + 1
    return {"failure_classes": counts} if counts else {}


def _stand_fail_note(project: Any, root: Any, attempt: Mapping[str, Any], report: Mapping[str, Any]) -> dict[str, str]:
    """The line of ``ingest`` for a module at a stand that none of the tests got through: no test passed, and at least two failures of the set-up (``setup``) or of the
    network (``ConnectException``…) say the same — the same code of the answer or «нет соединения».  Then the address or the access comes first; if they are right, the
    answer is the application's.  A run with a passed test, or with no number of them, says nothing of the stand.  The name of the variable is a word of the file of the person."""
    from tools import stand  # a module of the mode-B delivery, as stand_skip_note's
    from tools.quarantine import stand_is_silent, stand_key  # loaded when the line is built
    from tools.secret_rules import shown_word  # the name of the variable is a word of the file of the person

    stats = report.get("stats")
    if not isinstance(stats, Mapping) or not stats.get("total") or stats.get("passed") != 0:  # the numbers of a run that read no report say nothing: no test passed of none
        return {}
    rows = [row for row in report.get("failed_methods") or [] if isinstance(row, Mapping)
            and (row.get("failure_class") == "setup" or stand_is_silent(str(row.get("failure_type") or ""), str(row.get("message") or "")))]
    keys = {stand_key(str(row.get("failure_type") or ""), str(row.get("message") or "")) for row in rows}
    module = stand.module_stand(project, root, attempt) if len(rows) >= 2 and len(keys) == 1 and None not in keys else None
    if not module:
        return {}
    variable = shown_word(module["service_url_env"], ".skillsrc: service_url_env")
    return {"stand_fail_note": f"Ни один тест не прошёл, и {len(rows)} {plural(len(rows), 'падение', 'падения', 'падений')} подготовки одинаковы ({keys.pop()}): "
                               f"сначала проверьте адрес и доступ в {variable}. Если они верны — это ответ приложения: прочтите текст падения."}


def _flaky_note(report: Mapping[str, Any], names: Mapping[str, str], root: Path) -> dict[str, str]:
    """The line of ``ingest`` for the tests that failed and passed on a rerun (*names*: node id → the name of the method); beside a failed run it only counts them."""
    from tools.model_inputs import new_run_fix  # the one phrase of the new run of this package; loaded when the line is built
    from tools.quarantine import flaky_line  # loaded when the line is built

    nodes = [str(row["nodeid"]) for row in report.get("flaky_methods") or [] if isinstance(row, Mapping) and row.get("nodeid")]
    failed = report.get("verdict") == "FAIL"
    return {"flaky_note": flaky_line([names.get(node, node) for node in nodes], len(nodes), "" if failed else new_run_fix(root), failed=failed)} if nodes else {}


def _failure_lines(project: Path, root: Path, attempt: Mapping[str, Any], report: Mapping[str, Any]) -> dict[str, Any]:
    """The lines of ``ingest`` that name the failures of a run: the count of each class, the stand, the flaky tests."""
    return {**_failure_classes(report), **_stand_fail_note(project, root, attempt, report), **_flaky_note(report, _method_names(root) if report.get("flaky_methods") else {}, root)}


def _late_lines(coordinates: Mapping[str, Any]) -> dict[str, Any]:
    """The same lines for ``ingest`` asked again on a closed attempt: from the execution receipt of the attempt; a receipt that does not read back gives nothing."""
    root, attempt = Path(coordinates["run_root"]), coordinates["attempt"]
    try:
        return _failure_lines(Path(str(coordinates["manifest"]["project"])), root, attempt, _execution_payload(root, str(attempt["attempt_id"])))
    except (AttributeError, KeyError, OSError, TypeError, ValueError):  # a line never fails the step
        return {}


def _method_names(root: Path) -> dict[str, str]:
    """``node id -> the name of the method`` of the generated tests of the run, for the lines that name them."""
    from tools.run_journal import derive_state  # the journal is read only for a run with flaky tests
    from tools.quarantine import method_name  # as run_facts reads the names
    from tools.run_report import automation_artifact  # as run_facts reads the automation

    try:
        automation = automation_artifact(root, derive_state(root)["events"])
        return {f"{row['file_id']}::{row['symbol_id']}": method_name(row["locator"]) for row in automation["artifacts"]["generated_symbols"]}
    except (AttributeError, KeyError, OSError, TypeError, ValueError):  # a line never fails the step
        return {}


def _circle_open(root: Path, attempt_id: str) -> bool:
    """The attempt is open and the input of a repair was published for it: ``finish`` closes it by the result that is recorded."""
    from tools.run_receipts import publication_in  # the receipts the journal publishes, from the file that owns them
    from tools.run_journal import derive_state  # the journal: the attempt and its publications

    state = derive_state(root)
    return publication_in(state, attempt_id, "repair-input") is not None and next((row["state"] for row in state["attempts"] if row["attempt_id"] == attempt_id), "TERMINAL") != "TERMINAL"


def rerun_line(project: Path, root: Path, attempt_id: str) -> str | None:
    """The command of the tests as ``materialize`` printed it last, for the person who checks a fix after the run is closed: without the word of the run, which nothing reads any more,
    and with no path of this machine — a program outside the project is named, not located (the report may leave the machine).  ``None`` where nothing was printed."""
    try:
        printed = _read_printed(root, attempt_id)
    except (HostStop, ValueError):  # a line of the report never fails it
        return None
    if printed is None:
        return None
    word = str((printed.get("challenge") or {}).get("value") or "")
    command = [str(token) for token in printed.get("command") or []]
    if word:  # ``-Dpilot.run=<word>``; of pytest ``-o junit_suite_name=<word>``, the two tokens
        command = [token for at, token in enumerate(command) if word not in token and not (token == "-o" and word in "".join(command[at + 1:at + 2]))]
    if not command:
        return None
    working, program = str(printed.get("working_directory") or "."), command[0]
    if os.path.isabs(program) or program.startswith(".."):
        command[0] = Path(program).stem
    elif (project / working / program).is_file():
        command[0] = os.path.join(".", os.path.normpath(program))  # a wrapper of the module: PowerShell starts nothing of the folder by its bare name
    try:
        said, powershell = command_text(command), command_text_powershell(command)  # both, as ``materialize`` prints them
    except HostStop:
        return None
    where = "из корня проекта" if working in ("", ".") else f"из папки `{working}` проекта"
    return f"Команда, которой запускали тесты ({where}): `{said}` (в PowerShell: `{powershell}`)"


def repair_asked_again(project: Path, run_id: str) -> dict[str, Any] | None:
    """The question of ``ingest`` as it was asked, for ``status`` of a run that still waits for the person's answer: the repair was offered and not begun.  Nothing is written."""
    from tools import repair_circle  # a module of the mode-B delivery
    from tools.run_journal import derive_state  # the journal is read for the offer
    from tools.run_receipts import publication_in, read_attempt_receipt  # the receipts of the offer, read where the question is asked again

    coordinates = _validated_execution_coordinates(project, run_id)
    root, attempt_id = Path(coordinates["run_root"]), str(coordinates["attempt"]["attempt_id"])
    if publication_in(derive_state(root), attempt_id, "repair-input") is None or repair_circle.repair_state(root, attempt_id) is not None:
        return None
    return _repair_offer(coordinates, read_attempt_receipt(root, attempt_id, "execution-receipt", "ARTIFACT_PUBLISHED")["record"]["payload"], publish=False)


def _repair_offer(coordinates: Mapping[str, Any], report: Mapping[str, Any], publish: bool = True) -> dict[str, Any] | None:
    """Step 3a: the question that stands in the place of the closing of an attempt whose first run failed where a repair may touch (``repair_circle.selected_rows``) — the input of
    the repairing model is published as a receipt of the attempt, from the failures the receipt of the run already holds (no report is read again), and the attempt stays open.
    ``None``: the circle is off, the run did not fail so, the module's stand is the first suspect (``_stand_fail_note``), the attempt is closed, or the automation is not the executed one."""
    from tools import repair_circle  # a module of the mode-B delivery, as stand's
    from tools.automation_validation import automation_sha256  # the same tie of a report to its automation as the quarantine's
    from tools.execution_journal import canonical_runner_output, publish_repair_input  # the scan of the text of a run (a secret is replaced, not refused) and the publisher of the receipt of the repair
    from tools.run_journal import derive_state  # the journal is read for the state of the attempt
    from tools.run_receipts import read_attempt_receipt, read_resume_validation_if_present  # and the receipt of the run, from the files that own them
    from tools.run_report import automation_artifact, review_notes  # the automation the run executed and the warnings of its review

    if not repair_circle.REPAIR_OFFERED or report.get("verdict") != "FAIL":
        return None
    root, attempt_id = Path(coordinates["run_root"]), str(coordinates["attempt"]["attempt_id"])
    failed = [row for row in report.get("failed_methods") or [] if isinstance(row, Mapping)]
    if not repair_circle.selected_rows(failed) or _stand_fail_note(Path(coordinates["manifest"]["project"]), root, coordinates["attempt"], report):
        return None
    state = derive_state(root)
    if next((row["state"] for row in state["attempts"] if row["attempt_id"] == attempt_id), "TERMINAL") == "TERMINAL":
        return None
    project, run = Path(coordinates["manifest"]["project"]), root.name
    if (begun := repair_circle.repair_state(root, attempt_id)) is not None:  # the circle was begun: ingest asked again says where it stands, it does not ask again
        changed = repair_circle.files_changed(project, root, attempt_id)  # a test a person edited, a project that moved: the circle cannot go on, and the edit is not erased
        said = (f" Файлы тестов или проекта изменили после запуска ({'; '.join(changed[:3])}): починка не продолжится — закройте прогон по первому запуску, правка останется как есть."
                if changed else "")
        return {"text": f"{repair_circle.state_text(begun)}{said} Состояние и следующий шаг — status; закрыть по первому запуску — {_pipeline_line('finish', project, run)}.", "state": begun,
                "close": _pipeline_line("finish", project, run)}
    if read_resume_validation_if_present(root, attempt_id) is not None:  # the project changed after the run (``ingest`` has said so): the repair would be made on an old snapshot — the attempt is closed as it is
        return None
    try:
        automation = automation_artifact(root, state["events"])
        if automation_sha256(automation) != report.get("automation_sha256"):
            return None
        tables = repair_circle.automation_tables(automation)
        executed = read_attempt_receipt(root, attempt_id, "execution-receipt", "ARTIFACT_PUBLISHED")["record"]["digest"]
        try:
            warnings = review_notes(root, attempt_id, "autotests")["texts"]
        except (KeyError, OSError, TypeError, ValueError):  # the warnings are help for the model, not a condition
            warnings = []
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        return None

    def clean(text: str) -> str:
        return canonical_runner_output(text, headers=True).decode("utf-8", errors="replace")

    nested = repair_circle.nested_tests(failed, tables["names"])  # told to the person in the question and to the repairer in the warnings: such a change is not tied to its test
    if nested:
        warnings = [*warnings, f"{nested} из выбранных тестов — во вложенных классах (@Nested): охранник не свяжет их правку с тестом, не меняй их"]
    document = repair_circle.repair_input(failed, names=tables["names"], cases=tables["cases"], clean=clean, warnings=warnings, execution_receipt_digest=executed)
    if not document["groups"]:  # not one group fits the input: nothing the model could answer — the attempt is closed as before
        return None
    if publish:
        publish_repair_input(root, attempt_id, document)
    return repair_circle.question(document, failed=len(failed), total=int((report.get("stats") or {}).get("total") or len(failed)),
                                  repair=_api_line("prepare", root, "--stage", repair_circle.GENERATOR_STAGE), close=_pipeline_line("finish", project, run),
                                  rest=repair_circle.rest_kinds(failed), nested=nested)


def _finish_ingest(coordinates: Mapping[str, Any], report: Mapping[str, Any]) -> int:
    from tools.finalize_attempt import finalize_durable_execution_attempt
    from tools.stand import stand_skip_note

    root, attempt_id = Path(coordinates["run_root"]), str(coordinates["attempt"]["attempt_id"])
    try:
        asked = _repair_offer(coordinates, report)
    except (KeyError, TypeError, ValueError, OSError, RuntimeError) as error:
        reason = "RECEIPT_FILE_UNBOUND" if isinstance(error, ReceiptFileUnbound) else "FINALIZATION"
        _print({"status": "error", "stage": "ingest", "reason": reason, "message": str(error), "attempt_id": attempt_id,
                "fix": fix_for(reason) if reason == "RECEIPT_FILE_UNBOUND" else INGEST_AGAIN_FIX})
        return 2
    if asked is not None:
        _print({"status": "ok", "stage": "ingest", "run_id": coordinates["manifest"]["run_id"], "attempt_id": attempt_id, "verdict": report.get("verdict"), "accepted": False,
                "finalization": "open", "repair": asked, **_run_numbers(root, attempt_id), **_failure_lines(Path(coordinates["manifest"]["project"]), root, coordinates["attempt"], report)})
        return 0
    try:
        closed = finalize_durable_execution_attempt(root, attempt_id)
    except (KeyError, TypeError, ValueError, OSError, RuntimeError) as error:
        reason = "RECEIPT_FILE_UNBOUND" if isinstance(error, ReceiptFileUnbound) else "FINALIZATION"  # a file's own refusal
        _print({"status": "error", "stage": "ingest", "reason": reason, "message": str(error), "attempt_id": attempt_id,
                "fix": fix_for(reason) if reason == "RECEIPT_FILE_UNBOUND" else INGEST_AGAIN_FIX})
        return 2
    result = closed["result"]
    source = report.get("execution_source") or {}
    _print({
        "status": "ok", "stage": "ingest", "run_id": coordinates["manifest"]["run_id"], "attempt_id": attempt_id,
        "verdict": result.get("verification"), "accepted": result.get("accepted"), "finalization": "complete",
        "execution_source": {**source, "note": HUMAN_RESULT_NOTE} if source else None,
        **_quarantine_summary(root, attempt_id),
        **_style_notes(Path(coordinates["manifest"]["project"]), root, attempt_id),
        **_report_mismatch(root, attempt_id), **_run_numbers(root, attempt_id),
        **_automation_split(root, attempt_id), **_report_next(Path(coordinates["manifest"]["project"]), root),
        **stand_skip_note(Path(coordinates["manifest"]["project"]), root, coordinates["attempt"], report, result.get("verification")),
        **_failure_lines(Path(coordinates["manifest"]["project"]), root, coordinates["attempt"], report),
        **_defect_summary(Path(coordinates["manifest"]["project"]), root, attempt_id, coordinates["manifest"]),  # a test from a defect: ingest closes the run, so it says what of the defect
    })
    return int(closed["exit_code"])


def _mismatch_way_out(problems: Sequence[str], sources: Mapping[str, Sequence[str]], renew: str, command: str, close: Callable[[str], str]) -> str:
    """The words and the ways out of a report that is not the reviewed tests: a new command (the reports of two runs are not mixed so), and where that gives the same, close the attempt with no result (``close(reason)``: the
    command of it).  A file that does not import ran no test: a library or a setting is mended by the person, a test is not edited after materialize.  A testcase the build names
    by text is named so again — by @DisplayName where the reviewed tests carry one (*sources*, ``generated_sources``), else by a setting of the project."""
    broken = next((problem.removeprefix(COLLECTION) for problem in problems if problem.startswith(COLLECTION)), None)
    if broken is not None:
        path, _, error = broken.partition(" → ")
        return (f"тесты не запустились: файл {path} не импортируется — {error}. Если не хватает библиотеки или настройки окружения, это поправляет человек (файлы проекта не менять), "
                f"затем та же команда и ingest. Если ошибка в самом тесте, его после materialize не правят: {close('TESTS_NOT_STARTED')} — тесты уберутся из проекта. Команда: {command}")
    head, named = "отчёты не те тесты, что рецензированы", next((problem.removeprefix(RENAMED) for problem in problems if problem.startswith(RENAMED)), None)
    closing = f"закрыть попытку без результата (тесты останутся в проекте): {close('RESULT_UNAVAILABLE')}"
    if named is None:
        return f"{head}: {renew}. Если повтор даст то же — {closing}"
    if any("@DisplayName" in line for lines in sources.values() for line in lines):
        return (f"{head}: тесты после materialize не правят, та же команда даст те же имена: уберите @DisplayName из автотестов и начните новый прогон тем же scan --new-run. "
                f"Можно {closing}")
    of_class, _, name = named.partition(" → ")
    return (f"{head}: сборка записала тест класса {of_class} под именем {name}, а не по имени метода (например, в проекте настроен генератор имён тестов JUnit). "
            f"Повторный запуск даст то же. Можно {closing}")


def _ingest_statement(project: Path, coordinates: Mapping[str, Any], carriers: Mapping[str, Any], request: Any, printed: Mapping[str, Any],
                      reason: str, language: str) -> int:
    """``ingest --no-reports --reason …``: the human says the run left no reports.  Only a negative result can come of it: the tests were not
    run (BUILD_FAILED, TESTS_NOT_STARTED — NOT_RUNNABLE, the files taken out again) or their result is lost (RESULT_UNAVAILABLE — UNKNOWN,
    the files kept)."""
    from tools.execution_adapters import request_digest
    from tools.execution_journal import claim_execution_start
    from tools.accepted_set import read_effective_canonical
    from tools.run_journal import derive_state  # the owner, taken where it is read

    root, attempt = Path(coordinates["run_root"]), coordinates["attempt"]
    attempt_id = str(attempt["attempt_id"])
    delta = carriers["delta"]["delta"]
    effective = read_effective_canonical(root, attempt_id)
    source = {
        "document_id": effective["document"]["document_id"], "revision": effective["document"]["revision"],
        "source_digest": effective["document_digest"], "effective_bundle_receipt_digest": effective["effective_bundle_receipt_digest"],
    }
    execution_source = {"run_by": "human", "human_command_digest": printed["command_digest"], "challenge": "not_available", "statement": reason}
    verdict = _INGEST_REASONS[reason]
    module_root = Path(coordinates["module_root"])
    starts = [row for row in derive_state(root)["events"] if row.get("event_type") == "EXECUTION_STARTED" and row.get("attempt_id") == attempt_id]
    if starts and (verdict == "NOT_RUNNABLE" or len(starts) != 1 or starts[0].get("artifact_digest") != request_digest(request)):
        # an ingest that was cut after its claim left the start: it is the one of this request (RESULT_UNAVAILABLE goes on with it); a build that
        # "did not start" cannot follow a start, and a start of another request is not ours
        return _ingest_refusal(attempt_id, "INGEST_REASON_AFTER_RESULT", "исполнение этой попытки уже начато",
                               "приём отчётов уже начинался: повторите ingest с теми же отчётами или `ingest --no-reports --reason RESULT_UNAVAILABLE`")
    if verdict == "NOT_RUNNABLE":
        report = _core_report(
            "NOT_RUNNABLE", module_root, language, source, str(delta["automation_digest"]), str(delta["review_digest"]),
            diagnostics=[diagnostic("/execution", reason, f"{HUMAN_RESULT_NOTE}: {reason}")],
            request=request, run_root=root, attempt_id=attempt_id, execution_source=execution_source,
            ran_at=_printed_time(root, attempt_id),
        )
    else:
        if not starts:
            claim_execution_start(root, attempt_id, request_digest(request))
        run_id = "RUN-human-" + attempt_id
        lost = _core_process_row("JUNIT_MISSING", ProcessOutcome(0, "", "", "NOT_OBSERVED"), run_id, source, request.adapter_id, 0.0)
        report = _core_report(  # no report of the run: the same row a run without a report gets, its reason in the statement
            "UNKNOWN", module_root, language, source, str(delta["automation_digest"]), str(delta["review_digest"]),
            run_id=run_id, process_evidence=[lost], authoritative=False, exit_code=None, duration_sec=0.0, request=request,
            run_root=root, attempt_id=attempt_id, execution_source=execution_source, ran_at=_printed_time(root, attempt_id),
        )
    try:
        _publish_result_receipt(coordinates, report)
    except HostStop as error:
        return _ingest_refusal(attempt_id, error.code, str(error), "повторите ingest с теми же аргументами")
    return _finish_ingest(coordinates, report)


def _attempt_time(root: Path, attempt_id: str) -> str:
    """The time of the first event of the attempt: a rejection before the start is made again by the next command, and a receipt that carried
    the clock of the moment would then differ from the one already installed."""
    from tools.run_journal import derive_state

    return next(str(row["observed_at"]) for row in derive_state(root)["events"] if row.get("attempt_id") == attempt_id and row.get("observed_at"))


def _printed_time(root: Path, attempt_id: str) -> str:
    """A time that is a fact of the attempt, not a clock: the modification time of the receipt of the command printed last."""
    from tools.run_journal import derive_state  # the owners, taken where they are read
    from tools.run_receipts import receipt_target

    path = receipt_target(root, attempt_id, last_command_kind(derive_state(root), attempt_id))
    return datetime.fromtimestamp(os.stat(path).st_mtime_ns / 1_000_000_000, timezone.utc).isoformat()


def _build_broke_refusal(project: Path, coordinates: Mapping[str, Any], printed: Mapping[str, Any], renew: str, no_result: str) -> tuple[str, str] | None:
    """Why «the build did not reach the tests» is not taken, and the way out: a report of the last command says that it did.  None where none says so."""
    location = Path(coordinates["module_root"]) / printed["report_location"]
    try:
        found = _read_reports(project, coordinates, printed, _report_files(location, [location]))
    except (HostStop, OSError):  # no report is read there: the statement of the person stays as it is
        return None
    if not found.tests and not ((found.unread or found.too_big) and found.snapshots):
        return None
    lies = f"отчёт последней команды лежит в {printed['report_location']}"
    again = f"{renew}, а не дойдёт до тестов и она — повторите это заявление; запускать больше не будете — закройте попытку без результата: {no_result}"
    accept = _pipeline_line("ingest", project, Path(coordinates["run_root"]).name)
    if found.edited:
        return f"тесты запускались: {lies}, но после того запуска записывали файлы: {', '.join(found.edited[:5])} — принять этот отчёт нельзя", again
    if found.too_big:
        return f"{lies}, и он слишком большой: {_over_limit(found.too_big)} — запуск до тестов дошёл", again
    if found.unread:
        return f"{lies} и не читается: {', '.join(found.unread[:5])} (обрезан или пуст) — запуск до тестов дошёл", again
    if found.skipped == found.tests:
        return (f"{lies}: тесты собраны, но все пропущены (skipped) — ни один не выполнялся и не упал",
                f"поправьте то, из-за чего они пропускаются (например, нет стенда), и {renew}; принять отчёт как есть — {accept}: результата не будет, тесты останутся в проекте; "
                f"запускать больше не будете — закройте попытку без результата: {no_result}")
    return (f"тесты запускались: {lies}; «BUILD FAILURE» и «BUILD FAILED» сборка пишет и тогда, когда упали сами тесты",
            f"упали сами тесты — примите отчёт: {accept}; последняя сборка сорвалась, а отчёт остался от прошлой — {renew}, "
            f"а не дойдёт до тестов и она — повторите это заявление; запускать больше не будете — закройте попытку без результата: {no_result}")


@_one_closure
@_reads_as_recorded
def cmd_ingest(args: Any) -> int:
    """The reports of a run a human made of the printed command, held against the attempt — or the human's statement that there are none."""
    from tools.confined_output import OutputConfinementError  # as the restore's own
    from tools.execution_adapters import request_digest
    from tools.exec_runner import generated_sources, ingest_reports, report_set_problems
    from tools.execution_journal import claim_execution_start
    from tools.run_receipts import read_attempt_receipt
    from tools.run_tests import validate_artifact_runner_compatibility

    project = Path(args.project).resolve()
    try:
        coordinates = _validated_execution_coordinates(project, args.run)
    except HostStop as error:
        _print({"status": "error", "stage": "ingest", "reason": error.code, "message": str(error)})
        return 2
    answered = _terminal_answer(coordinates, "ingest", False, str(getattr(args, "reason", None) or "") if getattr(args, "no_reports", False) else None)
    if answered is not None:
        return answered
    root, attempt = Path(coordinates["run_root"]), coordinates["attempt"]
    attempt_id = str(attempt["attempt_id"])
    reports_given, no_reports, reason = getattr(args, "reports", None), bool(getattr(args, "no_reports", False)), getattr(args, "reason", None)
    if no_reports and reports_given:
        return _ingest_refusal(attempt_id, "INGEST_REASON_WITH_REPORTS", "--no-reports и --reports вместе", "оставьте одно: отчёты — --reports <каталог>, их отсутствие — --no-reports --reason …")
    if no_reports and reason not in _INGEST_REASONS or reason is not None and not no_reports:
        return _ingest_refusal(attempt_id, "INGEST_REASON_UNKNOWN", "причина без --no-reports или не из списка", "--no-reports --reason BUILD_FAILED|TESTS_NOT_STARTED|RESULT_UNAVAILABLE")
    try:
        printed = _read_printed(root, attempt_id)
    except HostStop as stop:
        return _ingest_refusal(attempt_id, stop.code, str(stop), stop.fix)
    if printed is None:
        lay = _pipeline_line("materialize", project, root.name)
        return _ingest_refusal(attempt_id, "INGEST_WITHOUT_MATERIALIZE", "команда запуска не напечатана: тесты ещё не положены в проект", lay, next=lay)
    renew = f"напечатайте новую команду — {_pipeline_line('materialize', project, root.name, '--again')}, — запустите её и повторите ingest"  # where a report that lies there may be of other code or of two runs
    no_result = _pipeline_line("ingest", project, root.name, "--no-reports", "--reason", "RESULT_UNAVAILABLE")
    existing = None
    try:
        existing = read_attempt_receipt(root, attempt_id, "execution-receipt", "ARTIFACT_PUBLISHED")["record"]
    except (KeyError, ValueError, OSError):
        pass
    try:
        carriers = _durable_carriers(coordinates)
        if no_reports or existing is not None:  # a statement without reports, or a result already recorded, does not depend on the test files, which the human may have touched
            request, language = _durable_request(coordinates, carriers)
        else:
            request, language, coordinates, execution_root = _closed_request(project, coordinates, args, carriers)
    except _NotBuilt as error:
        if error.code == "RUNNER_COMPATIBILITY":
            changed = _changed_files(coordinates, printed)
            restore = _pipeline_line("materialize", project, root.name, "--restore")
            return _ingest_refusal(
                attempt_id, "INGEST_TESTS_CHANGED", "файлы тестов не такие, как были при materialize: отчёт нельзя отнести к рецензированному коду; "
                + "; ".join(f"{path} (ожидался {digest})" for path, digest in changed),
                f"верните файлы командой {restore} — ваши правки сохранятся в <папка прогона>/{REPLACED}/<путь файла>, — запустите новую команду из её ответа и повторите ingest; "
                f"если вернуть нельзя — {no_result} (файлы сохранятся)", files_changed=[path for path, _digest in changed])
        return _ingest_refusal(attempt_id, "INGEST_REQUEST_CHANGED", f"{error.code}: {error.message}", "верните файлы и окружение модуля, как были при materialize (новые удалите). Меняли их вы — " + renew + "; "
                               "их записали сами тесты или приложение (данные, отчёт покрытия; не код и не файл сборки вроде pom.xml) — повторите ingest сразу, без запуска. Не вернуть — новый прогон")
    except (HostStop, KeyError, ValueError, TypeError, OSError) as error:
        return _ingest_refusal(attempt_id, getattr(error, "code", "RUNNER_INPUT"), str(error), "повторите команду; если не помогает — новый scan")
    digest = request_digest(request)
    if digest != printed["execution_request_digest"]:
        return _ingest_refusal(attempt_id, "INGEST_REQUEST_CHANGED", "закрытый запрос модуля стал другим, чем при materialize", "верните runtime модуля или повторите materialize")
    if existing is not None and no_reports:
        return _ingest_refusal(attempt_id, "INGEST_REASON_AFTER_RESULT", "результат попытки уже записан", "ingest без --no-reports печатает его снова")
    if no_reports:
        if _INGEST_REASONS[str(reason)] == "NOT_RUNNABLE" and (refused := _build_broke_refusal(project, coordinates, printed, renew, no_result)):
            return _ingest_refusal(attempt_id, "INGEST_REASON_WITH_REPORTS", *refused)
        return _ingest_statement(project, coordinates, carriers, request, printed, str(reason), language)
    # the reports
    module_root = Path(coordinates["module_root"])
    location = Path(os.path.abspath(reports_given)) if reports_given else module_root / printed["report_location"]  # a relative path is the caller's
    try:
        # only where the build writes them: a report elsewhere in the module is a drift of the baseline, one in <run>/incoming/ is outside
        # the report path of the receipt (execution_journal) — neither ever closed an attempt
        entries = _report_files(location, [module_root / printed["report_location"]])
    except HostStop as error:
        return _ingest_refusal(attempt_id, error.code, str(error), "перенесите отчёты туда, куда их пишет команда из materialize (report_location), и повторите ingest без --reports")
    found = _read_reports(project, coordinates, printed, entries)
    fresh, snapshots = found.fresh, found.snapshots
    if existing is not None:
        if existing["payload"].get("execution_source", {}).get("statement") == "reports" and fresh:
            recorded = {row["digest"] for row in existing["payload"]["execution"]["report_evidence"]}
            if {row["digest"] for row in _report_digest_evidence(snapshots, module_root)} != recorded:
                return _ingest_refusal(attempt_id, "INGEST_REPORT_CHANGED", "отчёты в каталоге другие, чем те, по которым записан результат",
                                       "результат попытки записан и не меняется; для нового прогона — scan --new-run"
                                       + (f"; закрыть эту попытку по записанному результату — {_pipeline_line('finish', project, root.name)}" if _circle_open(root, attempt_id) else ""))
        try:
            _record_late_drift(coordinates, request, existing["payload"])
        except (HostStop, KeyError, TypeError, ValueError, OSError) as error:
            return _ingest_refusal(attempt_id, getattr(error, "code", "FINALIZATION"), str(error), fix_for(error.code) if isinstance(error, ReceiptFileUnbound) else INGEST_AGAIN_FIX)
        return _finish_ingest(coordinates, existing["payload"])
    command_text = _command_line(project, str(printed["working_directory"]), printed["command"])
    again = f"запустите команду из materialize (она напечатается снова: materialize --run {root.name}), затем повторите ingest"
    if not entries:
        return _ingest_refusal(attempt_id, "INGEST_REPORT_MISSING", f"в {location} нет XML-отчётов",
                               f"{again}; отчёты ищутся там, где напечатал materialize, — --reports не нужен, а с ним путь абсолютный (относительный считается от текущей папки команды); "
                               f"если сборка не дошла до тестов — ingest --no-reports --reason BUILD_FAILED|TESTS_NOT_STARTED; тест завис и человек остановил команду — "
                               f"ingest --no-reports --reason RESULT_UNAVAILABLE: результата не будет, тесты останутся в проекте. Команда: {command_text}")
    if found.foreign is not None and not found.unread:
        problem = found.foreign
        no_word = (f"{again}. Если запускали именно её, запись свойств в отчёт выключена в pom.xml (enablePropertiesElement=false у surefire), и повтор не поможет: закройте попытку без результата "
                   f"(тесты останутся в проекте) — {no_result}")
        said = "в отчётах нет слова последней команды: тесты запускали не ею" if problem.endswith("MISSING") else "отчёты прежней команды или другого прогона, а не последней команды"
        return _ingest_refusal(attempt_id, problem, f"{said}; {_over_limit(found.too_big)}" if found.too_big else said,
                               f"{no_word if problem.endswith('MISSING') and printed['challenge']['kind'] == 'system-property' else again}. Команда: {command_text}")
    if not fresh and not found.unread:
        old, way = "все отчёты старые: они лежали здесь до последней напечатанной команды или старше её по времени файла", again
        if found.old_word:
            old = "в отчёте слово последней команды, но по времени файла он старше неё: копия сохранила прежнее время или часы машины, где шёл запуск, отстают — такой отчёт не принимается"
            way = "запустите команду ещё раз там, где лежит проект; если отстают часы — сначала поставьте их; затем повторите ingest"  # a copy with a new time would pass for newer than a file edited after the launch
        return _ingest_refusal(attempt_id, "INGEST_REPORT_STALE", old, f"{way}. Команда: {command_text}")
    if found.too_big:
        return _ingest_refusal(attempt_id, "INGEST_REPORT_MISMATCH", f"отчёт слишком большой: {_over_limit(found.too_big)}",
                               f"удалять файл не нужно: запустите команду из materialize — она гоняет только проверяемые тесты — и повторите ingest; если и тогда больше предела (тесты много пишут "
                               f"в вывод), закройте попытку без результата (тесты останутся в проекте): {no_result}. Команда: {command_text}", reports=found.too_big[:10])
    if unread := found.unread:
        return _ingest_refusal(attempt_id, "INGEST_REPORT_MISMATCH", f"отчёт не читается: {', '.join(unread[:5])} (обрезан или пуст)",
                               f"удалите этот файл и повторите ingest: если в нём были проверяемые тесты, пакет назовёт, каких не хватает, — тогда {renew}. Не хотите запускать снова — закройте попытку "
                               f"без результата (тесты останутся в проекте): {no_result}", reports=unread[:10])
    if edited := found.edited:
        return _ingest_refusal(attempt_id, "INGEST_REPORT_STALE", f"после этого запуска тестов записывали файлы: {', '.join(edited[:5])}{f' и ещё {len(edited) - 5}' if len(edited) > 5 else ''}; "
                               "отчёт мог быть о других тестах или о другом коде",
                               f"{renew}. Если эти файлы при каждом запуске переписывает сама сборка, повтор даст то же: оставьте их переписанными и начните новый прогон "
                               f"или закройте попытку без результата: {no_result}")
    if found.no_tests:  # no test failed: the build stopped before them or a setting took them out, and they stay in the project
        return _ingest_refusal(attempt_id, "INGEST_TESTS_NOT_RUN", "ни один тест не запускался: отчёт сборки есть, но тестов в нём нет; новые тесты остаются в проекте",
                               f"посмотрите в выводе сборки, почему: она остановилась до тестов (например, нет стенда) или настройка проекта их отсеяла. Поправьте это и {renew}. "
                               f"Не хотите запускать снова — закройте попытку без результата (тесты останутся в проекте): {no_result}")
    compatibility = validate_artifact_runner_compatibility(execution_root.resolve(), language, carriers["document"], carriers["automation"], project_root=project)
    source = carriers["automation"]["artifacts"]["source"]
    problems = report_set_problems(snapshots, compatibility, source, language)
    if problems:
        way_out = _mismatch_way_out(problems, generated_sources(compatibility, carriers["automation"]), renew, command_text,
                                    lambda reason: _pipeline_line("ingest", project, root.name, "--no-reports", "--reason", reason))
        return _ingest_refusal(attempt_id, "INGEST_REPORT_MISMATCH", "; ".join(problems[:3]), way_out,
                               reports=[path.relative_to(project).as_posix() for path, _info in fresh][:10])
    ran_at, duration = _ran_at_and_duration(snapshots, fresh)
    run_id = "RUN-" + hashlib.sha256((digest + "\n" + "\n".join(sorted(row["digest"] for row in _report_digest_evidence(snapshots, module_root)))).encode("utf-8")).hexdigest()[:32]
    execution_source = {"run_by": "human", "human_command_digest": printed["command_digest"],
                        "challenge": "ok" if printed["challenge"]["kind"] != "not_available" else "not_available", "statement": "reports"}

    def on_execution_start(request_value: Any) -> None:
        _revalidate_execution_baseline(coordinates, request_value)
        claim_execution_start(root, attempt_id, request_digest(request_value))

    def post_execution_check() -> str | None:
        try:
            _revalidate_execution_baseline(coordinates, request)
        except HostStop as error:
            return error.code
        return None

    try:
        report = ingest_reports(
            request, carriers["authorization"], carriers["document"], carriers["automation"], carriers["review"],
            host_isolation_receipt=carriers["isolation"], generated_delta_receipt=carriers["delta"], run_root=root, attempt_id=attempt_id,
            snapshots=snapshots, execution_source=execution_source, run_id=run_id, ran_at=ran_at, duration_sec=duration,
            on_execution_start=on_execution_start, post_execution_check=post_execution_check,
            **_failure_context(language, coordinates),
        )
    except (OSError, OutputConfinementError) as error:  # the copies of the reports in the folder of the run
        return _ingest_refusal(attempt_id, "RUN_WRITE_FAILED", f"копия отчёта не записалась в папку прогона: {error}",
                               f"освободите место или закройте файл и повторите ingest; не помогает — закройте попытку без результата (тесты останутся в проекте): {no_result}")
    try:
        _publish_result_receipt(coordinates, report)
    except HostStop as error:
        return _ingest_refusal(attempt_id, error.code, str(error), "повторите ingest с теми же отчётами; если файл результата с иными байтами уже лежит — новый прогон")
    return _finish_ingest(coordinates, report)


def add_parsers(sub: Any, shared: Any) -> None:
    """The parsers of ``exec`` (replaced), ``materialize`` and ``ingest`` — added by ``run_pipeline.build_parser`` when this module is in the package."""
    exec_parser = sub.add_parser("exec", parents=[shared], help="Replaced by materialize and ingest (P4b): answers with the way out and starts nothing.")
    exec_parser.add_argument("--run")
    exec_parser.add_argument("--language", choices=("python", "java"))
    exec_parser.add_argument("--executor", choices=("local",), default="local")
    for flag in ("--canonical-document", "--automation-artifact", "--autotest-review", "--authorization-receipt", "--host-isolation-receipt", "--generated-delta-receipt"):
        exec_parser.add_argument(flag)
    materialize_parser = sub.add_parser("materialize", parents=[shared], help="P4: put the accepted tests into the project and print the command a human runs.")
    materialize_parser.add_argument("--run", required=True)
    materialize_parser.add_argument("--language", choices=("python", "java"))
    materialize_parser.add_argument("--restore", action="store_true", help="write again the test files that are not as materialize wrote them (from the reviewed answer of the journal), and print a new command")
    materialize_parser.add_argument("--again", action="store_true", help="print a new command: from then on only its report is taken")
    ingest_parser = sub.add_parser("ingest", parents=[shared], help="P4: take the reports of the human's run of the printed command.")
    ingest_parser.add_argument("--run", required=True)
    ingest_parser.add_argument("--language", choices=("python", "java"))
    ingest_parser.add_argument("--reports", help="where the printed command writes the reports (report_location of materialize, the default) or a part of it; another folder is refused")
    ingest_parser.add_argument("--no-reports", action="store_true", help="the run left no reports (needs --reason); only a negative result can come of it")
    ingest_parser.add_argument("--reason", choices=("BUILD_FAILED", "TESTS_NOT_STARTED", "RESULT_UNAVAILABLE"))


COMMANDS = {
    "materialize": cmd_materialize,
    "ingest": cmd_ingest,
    "exec": cmd_exec,
}
