"""One table of what an answer of the automation must pass, and when: a row is a check, the codes it refuses by, the moments it stands at (1 ``submit`` of the generator, 2 ``submit`` of the
reviewer, 3 ``materialize``, 4 ``ingest``), who mends what it refuses, and — for a check that stands at ``materialize`` or ``ingest`` only — why it is not at ``submit``.  What the answer alone
shows is refused at ``submit``, while the answer can be given again: nothing is written, started or asked of a model.  A moment is one more line of ``MOMENTS``; a check one more row of
``TABLE``.  The core asks ``execution_gate.acceptance_rows``; the checks of ``materialize`` and ``ingest`` are their owners' own functions, the table names them (``run`` is empty)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Mapping, NamedTuple, Sequence

from tools import accepted_set, canonical_document, execution_gate, model_records, run_journal
from tools.fixes import COMPONENT_FIXES, PATH_FIXES, SELECTOR_FIX
from tools.secret_rules import shown_word
from tools.run_store import project_of

M1, M2, M3, M4 = "submit:generator", "submit:reviewer", "materialize", "ingest"
LATE = ("bytes", "report", "run_state", "guarded", "flow")  # why a check is not at ``submit``: it reads the bytes on the disk, a report, the state of the project; a step of the flow guards it; it is the flow
FIXERS = ("model", "reviewer", "human", "code")
MENDED_BY_REVIEWER = frozenset({"AUTOTEST_REVIEW_COVERAGE", "AUTOTEST_REVIEW_FILE_COVERAGE"})  # the two lists the reviewer writes itself; the digests are the code's, the boundary the host's
TOKEN = ("<метка прогона>",)  # the token of shared-data.md: no data of a test, a closed list (not every «<…>»: a generic type and «<пароль>» are text)
MECHANICS = ("AUTOTEST_REVIEW_AUTOMATION_DIGEST AUTOTEST_REVIEW_RELATION_COVERAGE AUTOTEST_REVIEW_REVISION AUTOTEST_REVIEW_VERDICT "  # the digests and the revision are the code's; the verdict and these three outcomes are the flow
             "AUTOMATION_BLOCKED AUTOMATION_NOT_MATERIALIZABLE AUTOMATION_REJECTED").split()


class Row(NamedTuple):
    name: str
    codes: tuple[str, ...]
    at: tuple[str, ...]
    fixer: str
    run: Callable[[dict[str, Any]], list[dict[str, Any]]] | None = None
    needs: str | None = None  # the row that must give no row before this one runs (a skipped row gives none to an answer that is not judged by it)
    late: str | None = None  # a row without ``submit`` in ``at``: one of ``LATE``
    fresh: bool = False  # only a new answer is judged by it: a recorded one (a reuse, a repeated ``submit``) is not
    via: str | None = None  # a check at ``submit`` that is not run here: the function of the core that does it (the code puts the field, a value of the answer that is another is refused)


def _row(name: str, codes: str, at: str, fixer: str, run: Callable | None = None, **more: Any) -> Row:
    return Row(name, tuple(codes.split()), tuple((M1, M2, M3, M4)[int(number) - 1] for number in at), fixer, run, **more)


def _generator(root: Path, stage: str, value: Mapping[str, Any]) -> dict[str, Any]:
    attempt = run_journal.derive_state(root)["attempts"][-1]
    frozen, adapters = run_journal.frozen_baseline(root, attempt), execution_gate.load_mode_b("execution_adapters")
    language = "python" if frozen["adapter_id"] == adapters.PYTEST else "java" if frozen["adapter_id"] in {adapters.MAVEN, adapters.SYSTEM_MAVEN, adapters.GRADLE} else None
    return {"root": root, "stage": stage, "value": value, "attempt": attempt, "project": project_of(root), "frozen": frozen, "language": language,
            "document": accepted_set.read_effective_canonical(root, str(attempt["attempt_id"]))["document"]}


def _reviewer(root: Path, stage: str, value: Mapping[str, Any]) -> dict[str, Any]:
    from tools.stage_steps import boundary_of_revision  # the boundary is the core's: read back from the journal

    revision, state = int(stage.rpartition(":r")[2]), run_journal.derive_state(root)
    attempt_id, generator = str(state["attempts"][-1]["attempt_id"]), f"tc-to-autotest:r{revision}"
    sent = [row for row in state["events"] if row.get("attempt_id") == attempt_id and row.get("stage_instance_id") == generator and row["event_type"] == "MODEL_RESPONSE_RECEIVED"]
    return {"root": root, "stage": stage, "value": value, "attempt_id": attempt_id, "boundary": boundary_of_revision(root, attempt_id, revision),
            "automation": model_records.read_model_stage_artifact(root, attempt_id, generator, str(sent[-1]["artifact_digest"]))["artifact"],
            "document": accepted_set.read_effective_canonical(root, attempt_id)["document"]}


MOMENTS: dict[str, Callable | None] = {M1: _generator, M2: _reviewer, M3: None, M4: None}  # None: the owner of the moment makes the check; the table names it


def _relations(c: dict[str, Any]) -> list[dict[str, Any]]:
    return execution_gate.load_mode_b("automation_validation").validate_automation_artifact(dict(c["value"]), dict(c["document"]))


def _token(c: dict[str, Any]) -> list[dict[str, Any]]:
    files = c["value"]["artifacts"]["generated_files"]
    return [{"path": f"/artifacts/generated_files/{index}/content", "code": "AUTOMATION_PLACEHOLDER_LITERAL"} for index, file in enumerate(files) if any(word in file["content"] for word in TOKEN)]


def _runner(c: dict[str, Any]) -> list[dict[str, Any]]:
    if c["language"] is None:
        return []
    found = execution_gate.load_mode_b("run_tests").validate_artifact_runner_compatibility(
        c["project"] / str(c["attempt"]["module"]), c["language"], c["document"], c["value"], materialized=False, project_root=c["project"])
    gradle = c["frozen"]["adapter_id"] == execution_gate.load_mode_b("execution_adapters").GRADLE
    groups = None if found.diagnostics else {file_id: sum(1 for (of_file, _symbol), row in found.bindings.items() if of_file == file_id and row.get("param_rows")) for file_id, _symbol in found.bindings}
    return list(found.diagnostics) + (execution_gate.load_mode_b("run_tests").gradle_name_rows(c["value"]["artifacts"]["generated_files"], groups) if gradle else [])


def _command(c: dict[str, Any]) -> list[dict[str, Any]]:
    commands = execution_gate.load("exec_commands")  # a delivery without the execution files has no command to print
    return [] if c["language"] is None or commands is None else _command_length_rows(commands, c["root"], c["attempt"], c["document"], c["value"])


def _command_length_rows(commands: Any, root: Path, attempt: Mapping[str, Any], document: Mapping[str, Any], value: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The row of an automation whose command cannot be printed - too long or unprintable (``exec_commands.command_too_long_row``).  The request is the one ``ingest`` rebuilds from the baseline,
    bound to the one ``materialize`` closes by its digest; a launcher not there yet counts by its shortest name, so the length is a lower bound."""
    project = project_of(root)
    module_root = (project / str(attempt["module"])).resolve()
    coordinates = {"run_root": root, "attempt": attempt, "module_root": str(module_root), "manifest": {"project": str(project)}}
    try:
        request, _language = commands._durable_request(coordinates, {"automation": value, "document": document}, lower_bound=True)
    except (commands.HostStop, KeyError, TypeError, ValueError, OSError):  # a request that cannot be rebuilt here is ``materialize``'s refusal, never a reason to refuse the answer
        return []
    row = commands.command_too_long_row(project, module_root, str(attempt["module"]), request, value["artifacts"])
    unsafe = _selector_rows(request.selectors, value["artifacts"]["generated_files"])
    if row and row["code"] == "RUNNER_COMMAND_NOT_PRINTABLE":  # the same sign seen twice is one refusal: a file is named by its path, a method by the row of the command
        return [item for item in unsafe if item["path"] != "/artifacts/generated_symbols"] or [row]
    return unsafe + ([row] if row else [])


def _selector_rows(selectors: Sequence[str], files: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """A selector the request of ``materialize`` refuses (``execution_adapters.unsafe_selector``, the very check): the file whose path names it, or the symbols."""
    paths = [str(file["path"]) for file in files]
    unsafe = execution_gate.load_mode_b("execution_adapters").unsafe_selector
    return [{"path": f"/artifacts/generated_files/{paths.index(file)}/path" if (file := selector.partition("::")[0]) in paths else "/artifacts/generated_symbols", "code": "RUNNER_REQUEST",
             "fix": SELECTOR_FIX.replace("{selector}", shown_word(selector.partition("::")[0] if file in paths else selector, "имя в ответе"))} for selector in selectors if unsafe(selector)]


def _paths(c: dict[str, Any]) -> list[dict[str, Any]]:
    """A path that ``materialize`` refuses for good (held by the inventory, outside the test root, a file no run owns)."""
    refused = execution_gate.load_mode_b("generated_delta").path_refusals(c["project"], c["project"] / str(c["attempt"]["module"]), c["frozen"], c["value"]["artifacts"]["generated_files"])
    return [{"path": f"/artifacts/generated_files/{index}/path", "code": "MATERIALIZATION_CONFLICT",
             "fix": PATH_FIXES[kind.partition(":")[0]].replace("{root}", str(c["frozen"]["test_root"]).rstrip("/")).replace("{detail}", shown_word(kind.partition(":")[2], "путь в описи проекта"))}
            for index, kind in refused]


def _components(c: dict[str, Any]) -> list[dict[str, Any]]:
    """A file where the folder of another file stands, a folder written two ways: ``materialize`` refuses the set for good (``_plan_files``, the same two functions); the answer can be given again now."""
    paths = [str(file["path"]) for file in c["value"]["artifacts"]["generated_files"]]
    delta, root = execution_gate.load_mode_b("generated_delta"), str(c["frozen"]["test_root"]).rstrip("/")
    found = [("file", first, later) for first, later in delta.component_collisions(paths)] + [("spelling", first, later) for first, later in delta.spelling_clashes(paths)]
    return [{"path": f"/artifacts/generated_files/{later}/path", "code": "MATERIALIZATION_CONFLICT",
             "fix": COMPONENT_FIXES[kind].replace("{first}", shown_word(paths[first], "путь в ответе")).replace("{second}", shown_word(paths[later], "путь в ответе")).replace("{root}", root)}
            for kind, first, later in sorted(found, key=lambda item: item[2])]


def _blocked(c: dict[str, Any]) -> list[dict[str, Any]]:
    """``BLOCKED`` beside a case with no blocker and a step to automate: the answer that closes the attempt without tests for that case.  Not in the validator: it reads recorded answers too (the trace)."""
    ready = canonical_document.automatable_cases(c["document"])
    if c["value"]["artifacts"]["automation_status"] != "BLOCKED" or not ready or not canonical_document.blocked_cases(c["document"]):
        return []
    return [{"path": "/artifacts/automation_status", "code": "AUTOMATION_BLOCKED_PARTIAL", "message": "BLOCKED requires that nothing can be automated",
             "fix": (f"статус BLOCKED — только когда автоматизировать нечего, а у кейсов {execution_gate.load_mode_b('automation_validation').named_cases(ready)} блокера нет и есть шаги, "
                     "которые можно автоматизировать: ответь GENERATED — кейсы с блокером внеси в artifacts.excluded_cases (в порядке документа), этим кейсам напиши автотесты")}]


def _review_lists(c: dict[str, Any]) -> list[dict[str, Any]]:
    """The lists the reviewer writes itself (pairs, files), by the very check of ``materialize`` (``review_binding_rows``); the digests and the boundary are no business of its answer."""
    rows = execution_gate.load_mode_b("automation_validation").review_binding_rows(
        dict(c["value"]), c["automation"], dict(c["document"]), c["boundary"], run_root=c["root"], attempt_id=c["attempt_id"])
    return [row for row in rows if row["code"] in MENDED_BY_REVIEWER]


TABLE = (
    _row("relations", "AUTOMATION_BLOCKED_CONTENT AUTOMATION_BLOCKED_WITHOUT_BLOCKER AUTOMATION_BLOCKER_REQUIRES_BLOCKED AUTOMATION_CONTENT_DIGEST AUTOMATION_DUPLICATE_FILE AUTOMATION_DUPLICATE_LOCATOR "
         "AUTOMATION_DUPLICATE_MANUAL_DISPOSITION AUTOMATION_DUPLICATE_PATH AUTOMATION_DUPLICATE_RELATION AUTOMATION_DUPLICATE_SYMBOL AUTOMATION_EXCLUDED_CASE_TARGET AUTOMATION_EXCLUSION_MISSING "
         "AUTOMATION_EXCLUSION_ORDER AUTOMATION_EXCLUSION_WITHOUT_BLOCKER AUTOMATION_GENERATED_DIAGNOSTICS AUTOMATION_INVALID_JAVA_IDENTIFIER AUTOMATION_INVALID_PYTHON_IDENTIFIER "
         "AUTOMATION_LOCATOR_LANGUAGE AUTOMATION_MANUAL_DISPOSITION_BLOCKED AUTOMATION_MANUAL_DISPOSITION_READY AUTOMATION_MANUAL_ORDER AUTOMATION_MISSING_ASSERTION_COVERAGE "
         "AUTOMATION_MISSING_MANUAL_DISPOSITION AUTOMATION_MISSING_OPERATION_COVERAGE AUTOMATION_MISSING_SETUP_COVERAGE AUTOMATION_MIXED_LANGUAGE AUTOMATION_NONREADY_TARGET "
         "AUTOMATION_NOTHING_TO_AUTOMATE AUTOMATION_ORPHAN_FILE AUTOMATION_ORPHAN_SYMBOL AUTOMATION_PORTABLE_PATH AUTOMATION_RELATION_ORDER AUTOMATION_SETUP_ASSERTED AUTOMATION_SOURCE_DIGEST "
         "AUTOMATION_SOURCE_DOCUMENT AUTOMATION_SOURCE_REVISION AUTOMATION_UNKNOWN_ASSERTION AUTOMATION_UNKNOWN_CASE AUTOMATION_UNKNOWN_EXPECTATION AUTOMATION_UNKNOWN_FILE "
         "AUTOMATION_UNKNOWN_MANUAL_STEP AUTOMATION_UNKNOWN_SETUP AUTOMATION_UNKNOWN_STEP AUTOMATION_UNKNOWN_SYMBOL", "134", "model", _relations),
    _row("blocked", "AUTOMATION_BLOCKED_PARTIAL", "1", "model", _blocked, fresh=True),
    _row("token", "AUTOMATION_PLACEHOLDER_LITERAL", "1", "model", _token),
    _row("runner", "RUNNER_INPUT_TOO_LARGE RUNNER_LANGUAGE_FRAMEWORK RUNNER_FILE_CONFINEMENT RUNNER_CLASS_DISPLAY_NAME RUNNER_API_LEVEL RUNNER_GRADLE_TEST_NAME RUNNER_LOCATOR RUNNER_NOT_A_TEST "
         "RUNNER_PARAM_ROWS RUNNER_PARAMS_UNAVAILABLE RUNNER_COMPATIBILITY", "134", "model", _runner, needs="relations"),
    _row("command", "RUNNER_COMMAND_TOO_LONG RUNNER_COMMAND_NOT_PRINTABLE RUNNER_REQUEST", "13", "model", _command, needs="runner"),
    _row("paths", "MATERIALIZATION_CONFLICT", "13", "model", _paths),
    _row("components", "MATERIALIZATION_CONFLICT", "13", "model", _components, fresh=True),
    _row("review_lists", "AUTOTEST_REVIEW_COVERAGE AUTOTEST_REVIEW_FILE_COVERAGE", "234", "reviewer", _review_lists),
    _row("review_ids", "AUTOTEST_REVIEW_SOURCE AUTOTEST_REVIEW_ISOLATION", "234", "code", via="tools.model_inputs._response_bindings"),
    _row("chain", "AUTOMATION_CORRECTION_PREDECESSOR AUTOMATION_CORRECTION_REVIEW AUTOMATION_CORRECTION_VERDICT AUTOMATION_REVIEW_BUDGET AUTOMATION_REVIEW_CADENCE AUTOMATION_REVISION_BUDGET "
         "AUTOMATION_RUNTIME_FAIL_REGENERATION AUTOTEST_REVIEW_SESSION", "3", "code", late="guarded"),
    _row("owned_bytes", "RUNNER_FILE_DIGEST INGEST_TESTS_CHANGED", "34", "human", late="bytes"),
    _row("run_state", "AUTOTEST_REVIEW_EFFECTIVE_SELECTION MATERIALIZATION_COMMAND_UNBOUND MATERIALIZATION_INCOMPLETE MATERIALIZATION_INTERRUPTED RUNNER_ADAPTER RUNNER_ATTEMPT_SCOPE "
         "RUNNER_AUTHORIZATION RUNNER_EXECUTION_GATE RUNNER_GENERATED_DELTA RUNNER_INPUT RUNNER_REQUEST RUNNER_REQUEST_PROVENANCE RUNNER_SELECTORS INGEST_REQUEST_CHANGED INGEST_WITHOUT_MATERIALIZE",
         "34", "human", late="run_state"),
    _row("reports", "RUNNER_DIAGNOSTICS RUNNER_DUPLICATE_EVIDENCE RUNNER_EVIDENCE_AUTHORITATIVE RUNNER_EVIDENCE_FILE_DIGEST RUNNER_EVIDENCE_SOURCE RUNNER_EVIDENCE_VERDICT RUNNER_EXIT_CODE_VERDICT "
         "RUNNER_FAIL_EVIDENCE RUNNER_FOREIGN_EVIDENCE RUNNER_NATIVE_REPORT_INVALID RUNNER_NATIVE_REPORT_LIMIT RUNNER_NATIVE_REPORT_SECRET RUNNER_PRESTART_EVIDENCE RUNNER_REPORT_SCHEMA "
         "RUNNER_SOURCE_CHANGED_EVIDENCE RUNNER_STALE_EVIDENCE RUNNER_STATS INGEST_CHALLENGE_MISMATCH INGEST_CHALLENGE_MISSING INGEST_REASON_AFTER_RESULT INGEST_REASON_UNKNOWN "
         "INGEST_REASON_WITH_REPORTS INGEST_REPORT_CHANGED INGEST_REPORT_MISMATCH INGEST_REPORT_MISSING INGEST_REPORT_OUTSIDE_MODULE INGEST_REPORT_STALE INGEST_TESTS_NOT_RUN", "4", "human", late="report"),
)


def rows(moment: str, root: Path, stage: str, value: Mapping[str, Any], *, fresh: bool = True) -> list[dict[str, Any]]:
    """The rows of the checks of the table that stand at *moment*, for the answer *value* of *stage*.  A row runs only when the row it needs gave none; *fresh* False leaves out the rows of a new answer."""
    context, found, gave = MOMENTS[moment](root, stage, value), [], {}
    for row in TABLE:
        if moment not in row.at or row.run is None or (row.fresh and not fresh) or (row.needs is not None and gave.get(row.needs) != []):
            continue
        gave[row.name] = [dict(item) for item in row.run(context)]
        found += gave[row.name]
    return found
