"""V2: the agent's cycle for the stages that went over to it — ``status`` → ``prepare <stage>`` → the model → the answer in
``<run>/incoming/<stage>.json`` → ``submit <stage>`` → ``status``.  ``prepare`` publishes the request from the journal and says what the model
reads and where the answer goes; ``submit`` reads the answer from that one place, checks and records it (``--dry-run`` writes nothing); both are
safe to repeat.  A stage joins by a row of ``STEPS``: its steps (``input_digests``, size, ``done``) and what the code does inside the call that
recorded an answer.  The code counts inside the step the agent called: it calls no model, starts no process, chooses no next step."""

from __future__ import annotations

import contextlib
import stat
import sys
from pathlib import Path
from typing import Any, Callable, Mapping

from tools import batch_assembly, carry, cases_import, check_run, confined_output, effective_canonical, model_records, model_steps, output_guard, requirements_file, review_ledger, run_journal, run_receipts, run_store, scope_pause, step_limits, step_size
from tools import model_inputs, stand as stand_rules
from tools.carry_records import CARRY_MODEL_ID
from tools.command_text import abort_command, printed_or
from tools.context_marker_parts import attempt_of as _attempt, receipts_of as _receipts, responses_of as _responses
from tools.context_marker_merge import with_requirements
from tools.fixes import CLOSE_RUN_FIX, fix_for, WINDOW_ABANDON, WINDOW_ABORT, refused_answer, reviewer_stage, spent_abandon, spent_abort
from tools.json_cli import error_fields
from tools.refusal_log import last_answer_refusal, spent_stages
from tools.marker_notes import unread_questions
from tools.model_inputs import publish_batch_skeletons, quote_sources
from tools.model_records import ModelReuseMismatch, context_receipts
from tools.model_records import as_recorded
from tools.model_steps import BAD_INVOCATION, ModelRequestInvalid, refuse_unchanged
from tools.model_records import read_model_request
from tools.names import PROFILE_CASES_ONLY
from tools.project_inventory import read_inventory_receipt
from tools.requirements_file import write_draft, write_requirements_file
from tools.revision_selection import REWORK_REVIEW_STAGE, REWORK_STAGE
from tools.run_journal import CHECK_RUN_STEP, REPAIR_GENERATOR, REPAIR_REVIEWER  # the two stages of the repair circle
from tools.run_store import project_of, safe_session_label
from tools.design_hints import left_behind, of_the_model, quality_pass, quoted_from_code
from tools.step_size import LOST_WORD_MARK, answered as _answered, events_of as _events, plan, window_stop
from tools.stages import SLOT_DIR, slot


def _marker_accepted(root: Path, _stage: str) -> Mapping[str, Any]:
    """The last part answered: the merge by code is the one more step of that call.  Once the markup stands, the file of the requirements it took."""
    said: dict[str, Any] = {}
    following = step_size.plan(root)["next"]
    if following not in ("merge", "done"):
        return said  # parts are still to answer: no markup stands, nothing to show
    if following == "merge":
        merged = merge_parts(root)
        said["merged"] = {key: merged[key] for key in ("content_digest", "questions_draft") if key in merged}
    return {**said, **write_requirements_file(root, draft=True)}  # a marking of one part, with disagreements or gaps: the file of questions stands from now


def _with_requirements_file(root: Path, said: Mapping[str, Any], dry_run: bool = False) -> Mapping[str, Any]:
    """A decision of the scope that is recorded, a plan that is published: the file of the requirements says it."""
    return said if dry_run else {**said, **write_requirements_file(root)}


def _with_plan_files(root: Path, said: Mapping[str, Any], dry_run: bool = False) -> Mapping[str, Any]:
    """A plan that is published: the prints of its requirements in the documents (``carry``; where they cannot be written the answer says why), then the
    file of the requirements."""
    noted = {} if dry_run else carry.publish_blocks(root)
    return _with_requirements_file(root, {**said, **noted}, dry_run)


def _scope_steps(root: Path) -> list[dict[str, Any]]:
    """The scope the human sets after the marker: a step without a request of a model (``direct``: what ``prepare`` says, what ``submit`` does with the answer)."""
    state = run_journal.derive_state(root)
    attempt_id = str(state["attempts"][-1]["attempt_id"])
    scope = scope_pause.scope_state(root, attempt_id, state)
    return [{"stage": "scope", "waiting_for": "human", "done": scope["decision"] is not None, "recheck": True, **scope,
             "direct": (lambda root, step: requirements_file.ask(root, attempt_id, step, state),
                        lambda root, value, dry_run: _with_requirements_file(root, scope_pause.take(root, attempt_id, value, dry_run), dry_run))}
            ] if scope["known"] else []


def _plan_steps(root: Path) -> list[dict[str, Any]]:
    """The plan of the batches once the marker is answered (``direct`` too: no request of a model): the agent names the subject, the header, the plan and the
    skeletons come from the journal.  Published — the step stands as done and its slot is not read again."""
    state = run_journal.derive_state(root)
    attempt_id = str(state["attempts"][-1]["attempt_id"])
    done = model_inputs.published_generator_inputs(project_of(root), root, state, attempt_id) is not None
    marked = any(event.get("attempt_id") == attempt_id and event["event_type"] == "MODEL_RESPONSE_RECEIVED" and event.get("stage_instance_id") == "context-marker:baseline"
                 for event in state["events"])  # the answer is there, readable or not: a changed context file is the plan's refusal, not an unknown stage
    return [{"stage": "plan", "waiting_for": "agent", "done": done,
             "direct": (lambda root, step: model_inputs.plan_ask(root, attempt_id, step["done"]),
                        lambda root, value, dry_run: _with_plan_files(root, model_inputs.publish_plan(root, attempt_id, value, dry_run), dry_run))}
            ] if marked else []


MANUAL_SHARE_WARN = 0.5  # a candidate of a project with code whose manual steps are over this share: the reviewer's check is not measured


def _batch_stage(batch: Mapping[str, Any]) -> str:
    return f"tc-generator:{batch['batch_id']}"


def _at_once(root: Path, state: Mapping[str, Any], attempt_id: str) -> int:
    """``limits.parts_at_once`` the run froze: how many batches after the first may go at the same time; 1 — one after another.  Read once for a command (``run_parts_at_once``)."""
    return step_limits.run_parts_at_once(project_of(root), root, state, attempt_id)


def _generator_steps(root: Path) -> list[dict[str, Any]]:
    """The batches of the published plan in order; one waits for the answer of the batch before it (the order is the code's), but for the batches the run lets go in waves
    (``limits.parts_at_once`` above 1): from the third on they wait for the first only.  A batch the plan carries from an earlier run is the code's (``by_code``) while no answer
    of it is recorded."""
    state = run_journal.derive_state(root)
    attempt_id = str(state["attempts"][-1]["attempt_id"])
    published = model_inputs.published_generator_inputs(project_of(root), root, state, attempt_id)
    if published is None:
        return []
    done = {event.get("stage_instance_id") for event in run_journal.whole_answers(state["events"], attempt_id)}
    carried = carry.carried_listed(root, attempt_id, state, published[0]["digest"])
    steps: list[dict[str, Any]] = []
    waves: int | None = None  # read once, and only where it matters: a third batch or later, the first answered, the one before it not
    for batch in sorted(published[0]["batches"], key=model_inputs.batch_ordinal):
        step: dict[str, Any] = {"stage": _batch_stage(batch), "input_digests": [], "done": _batch_stage(batch) in done,
                                "invocation": f"tc-generator-{batch['namespace']}"}  # a label: no ":" and no long hex (the id of the batch reads as a secret)
        if batch["batch_id"] in carried and not _events(state, attempt_id, step["stage"], "MODEL_RESPONSE_RECEIVED"):
            step["by_code"] = True
        if model_inputs.batch_ordinal(batch) > 1:  # the capabilities of the batches before it are its fifth input, published by the code before its request
            step["before"] = lambda like=None, batch_id=batch["batch_id"]: model_inputs.publish_prior_capabilities(root, attempt_id, batch_id, like)
        if steps and not steps[-1]["done"]:
            later = len(steps) > 1 and steps[0]["done"]
            if later and waves is None:
                waves = _at_once(root, state, attempt_id)
            if not (later and waves and waves > 1):
                step["waits"] = f"ждёт принятого ответа {steps[-1]['stage']}"
        steps.append(step)
    rework = _rework_step(root, attempt_id, REWORK_STAGE in done)
    return [*steps, *([rework] if rework else [])]


def _rework_step(root: Path, attempt_id: str, answered: bool) -> dict[str, Any] | None:
    """The rework of the rejected cases: a step while the first review waits for it (its receipt is in the journal) and the set is not published."""
    from tools.accepted_set import read_effective_canonical_if_present
    from tools.model_records import rework_round_if_present  # the owner, taken where it is read

    if rework_round_if_present(root, attempt_id) is None or read_effective_canonical_if_present(root, attempt_id) is not None:
        return None
    from tools.review_steps import abort_rework

    return {"stage": REWORK_STAGE, "input_digests": [], "done": answered, "invocation": "tc-generator-rework-1", "abort": lambda reason, dry_run: abort_rework(root, attempt_id, reason, dry_run)}


def _manual_share(root: Path, document: Mapping[str, Any]) -> dict[str, Any] | None:
    """The manual steps of a candidate of a project with code (the frozen inventory has a source or a test file) when they are over the share."""
    state = run_journal.derive_state(root)
    inventory = read_inventory_receipt(project_of(root), root, root / "inventories" / (str(run_journal.frozen_baseline(root, state["attempts"][-1])["inventory_digest"]).removeprefix("sha256:") + ".json"))
    steps = [step for case in document["test_cases"] for step in case["steps"]]
    manual = sum(1 for step in steps if step["manual_only"])
    if not steps or manual / len(steps) <= MANUAL_SHARE_WARN or not any(row["kind"] in ("source", "test") for row in inventory["files"]):
        return None
    return {"code": "MANUAL_SHARE_HIGH", "manual_steps": manual, "steps": len(steps)}


def _candidate(root: Path, document: Mapping[str, Any], receipt: Mapping[str, Any]) -> dict[str, Any]:
    """What the agent is told of the assembled candidate: digests and numbers (the review takes the files from the journal, none is written)."""
    share = _manual_share(root, document)
    return {"candidate": {"document_digest": receipt["document_digest"], "assembly_receipt_digest": receipt["digest"], "cases": len(document["test_cases"]),
                          "warnings": sorted({*(row["code"] for row in receipt["warnings"]), *([share["code"]] if share else [])}), **({"manual_share": share} if share else {})}}


def _assemble(root: Path, stage: str, value: Mapping[str, Any], dry_run: bool, _extra: Any) -> dict[str, Any] | None:
    """Before the write of the answer that completes the set — the last one by the order of the plan, one after another, whichever it is when the batches go in waves: the
    candidate of all the batches — a refusal leaves the answer unwritten, so the one retry is still there.  The same ``assemble_candidate`` the review reads from the journal
    (``journal_assembly``).  A dry run of any batch also says ``quality`` (``design_hints.quality_pass``, ``left_behind`` where the data are shared, and ``quoted_from_code``; of the completing answer also ``review_fit``): never a refusal —
    the agent may ask the generator once before the batch is written."""
    state = run_journal.derive_state(root)
    attempt_id = str(state["attempts"][-1]["attempt_id"])
    _stand_address(root, state, value)
    plan, header = (model_records.generator_input(project_of(root), root, state, attempt_id, kind) for kind in ("plan", "header"))
    found = []
    if dry_run:
        own = model_records.own_cases(project_of(root), root, state, attempt_id, value)
        value_of_model = of_the_model(value, own)
        quoted = quoted_from_code(value_of_model, lambda: quote_sources(project_of(root), root, attempt_id, plan))  # reads the context only when the answer quotes something
        left = left_behind(value_of_model) if stand_rules.shared_data(project_of(root), root, state["attempts"][-1]) else None
        found = [*(quality_pass(value_of_model) or []), *([left] if left else []), *([quoted] if quoted else [])]
    quality = {"quality": found} if found else {}
    answered = {event.get("stage_instance_id") for event in run_journal.whole_answers(state["events"], attempt_id)}  # of the journal read here, under the lock of the run
    if stage not in {_batch_stage(batch) for batch in plan["batches"]} or any(_batch_stage(batch) not in answered for batch in plan["batches"] if _batch_stage(batch) != stage):
        return quality or None  # not a batch (the rework is answered after the set), or the set is not whole by this answer
    earlier = model_inputs.accepted_earlier_fragments(project_of(root), root, state, attempt_id, plan, stage.split(":", 1)[1])
    document, receipt = batch_assembly.assemble_candidate(dict(header), dict(plan), [*earlier, dict(value)], model_records.own_cases(project_of(root), root, state, attempt_id, *earlier, value))
    if dry_run:
        from tools import review_fit  # the view of the review is built only for a dry run of the completing answer

        if (size := review_fit.window_note(root, state, attempt_id, document)) is not None:
            quality = {"quality": [size, *quality.get("quality", [])]}
    return {**_candidate(root, document, receipt), **quality}


def _modes(project: Path, root: Path, state: Mapping[str, Any], attempt_id: str, stage: str, summary: Mapping[str, Any]) -> tuple[str, ...]:
    """The inserts of rare modes the step reads (W3.2): ``model_inputs.step_modes`` — the one source every count of the role's bytes reads too."""
    return step_size.step_modes(root, stage, attempt_id)


def _stand_address(root: Path, state: Mapping[str, Any], value: Any) -> None:
    """STAND_URL_NAME: an answer of the generator (a batch, the rework — written or taken from a source run) whose HTTP step takes its address elsewhere."""
    if (stand := stand_rules.module_stand(project_of(root), root, state["attempts"][-1])) and (wrong := _other_address(value, stand["service_url_env"])):
        name = stand["service_url_env"]
        raise ValueError(f"STAND_URL_NAME: {wrong[0]}, а адрес стенда модуля — в переменной {name} (.skillsrc, service_url_env); "
                         f"fix: в base_url_source этого шага укажи kind: environment, name: {name} — другую переменную тестировщик не задаёт")


def _other_address(value: Any, name: str, case: str = "?", step: str = "?") -> list[str]:
    """«кейс <id>, шаг <id>: адрес HTTP-шага берётся из переменной <имя>» for every step of the answer whose address is another variable than *name*
    (or «адрес не из переменной окружения (kind: <kind>)» when it is no variable at all)."""
    if isinstance(value, list):
        return [row for item in value for row in _other_address(item, name, case, step)]
    if not isinstance(value, Mapping):
        return []
    case, step, source = str(value.get("case_id", case)), str(value.get("step_id", step)), value.get("base_url_source")
    environment = isinstance(source, Mapping) and source.get("kind") == "environment"
    said = f"адрес HTTP-шага берётся из переменной {source.get('name')}" if environment else f"адрес не из переменной окружения (kind: {source.get('kind')})" if isinstance(source, Mapping) else ""
    wrong = [f"кейс {case}, шаг {step}: {said}"] if isinstance(source, Mapping) and (not environment or source.get("name") != name) else []
    return wrong + [row for item in value.values() for row in _other_address(item, name, case, step)]


def _generator_accepted(root: Path, _stage: str) -> Mapping[str, Any]:
    """Every batch answered: the candidate the journal gives (a repeated ``submit`` of the last batch says it again)."""
    from tools.orchestrate_test_case_revision import journal_assembly

    if not all(step["done"] for step in _generator_steps(root) if step["stage"] != REWORK_STAGE):
        return {}
    return _candidate(root, *journal_assembly(root, str(run_journal.derive_state(root)["attempts"][-1]["attempt_id"]))[:2])


def _reviewer_steps(root: Path) -> list[dict[str, Any]]:
    """The review of the candidate once every batch of the generator is answered.  The row is a family: a later round is one more step with its own ``open``."""
    state = run_journal.derive_state(root)
    attempt_id = str(state["attempts"][-1]["attempt_id"])
    batches = [step for step in _generator_steps(root) if step["stage"] != REWORK_STAGE]
    if not batches or not all(step["done"] for step in batches):
        return []
    from tools.orchestrate_test_case_revision import REVIEW_STAGE, rework_label
    from tools.review_steps import abort_review, abort_rework_review, open_review, open_rework_review  # the review is loaded only where its steps are asked for

    steps = [{"stage": REVIEW_STAGE, "input_digests": [], "done": bool(_events(state, attempt_id, REVIEW_STAGE, "MODEL_RESPONSE_RECEIVED")), "extra": "evidence",
              "open": lambda model_id, invocation_id, fresh, reuse_from=None: open_review(root, attempt_id, model_id=model_id, invocation_id=invocation_id, fresh_context=fresh, reuse_from=reuse_from),
              "abort": lambda reason, dry_run: abort_review(root, attempt_id, reason, dry_run)}]
    from tools.accepted_set import read_effective_canonical_if_present
    from tools.model_records import rework_round_if_present  # the owner, taken where it is read

    answered = _answered(state, attempt_id, REWORK_STAGE) and rework_round_if_present(root, attempt_id) is not None
    reviewed = _events(state, attempt_id, REWORK_REVIEW_STAGE, "MODEL_RESPONSE_RECEIVED")
    if answered and (reviewed or read_effective_canonical_if_present(root, attempt_id) is None):  # the rework is answered and the set is not published (or the answer of the second round stands): the second round, on the reworked cases only
        steps.append({"stage": REWORK_REVIEW_STAGE, "input_digests": [], "done": bool(_events(state, attempt_id, REWORK_REVIEW_STAGE, "MODEL_RESPONSE_RECEIVED")),
                      "extra": "evidence",  # taken out as in the first round, then not used (``_reviewer_check``): a reviewer that names files here is not refused by the schema
                      "invocation": rework_label(root, attempt_id, REWORK_STAGE),  # no label from the host: the generator's of the rework (the same session)
                      "open": lambda model_id, invocation_id, fresh, reuse_from=None: open_rework_review(root, attempt_id, model_id=model_id, invocation_id=invocation_id, fresh_context=fresh),
                      "abort": lambda reason, dry_run: abort_rework_review(root, attempt_id, reason, dry_run)})
    return steps


def _reviewer_accepted(root: Path, stage: str) -> Mapping[str, Any]:
    """The answer is recorded: the selection by the journal — what a refusal left is finished by the repeat."""
    from tools.review_steps import select_review, select_rework_review

    if stage == REWORK_REVIEW_STAGE:
        return select_rework_review(root, str(run_journal.derive_state(root)["attempts"][-1]["attempt_id"]))
    return select_review(root, str(run_journal.derive_state(root)["attempts"][-1]["attempt_id"]))


def _reviewer_check(root: Path, stage: str, value: Mapping[str, Any], dry_run: bool, evidence: Any) -> dict[str, Any] | None:
    """After every check of the answer, before its write: the evidence it names (a refusal leaves the answer unwritten; the same files again are no duplicate);
    a dry run says what the selection would publish."""
    from tools.orchestrate_test_case_revision import provide_reviewer_evidence, published_dir
    from tools.review_steps import select_review, select_rework_review  # the same

    attempt_id = str(run_journal.derive_state(root)["attempts"][-1]["attempt_id"])
    published_dir(root)  # the set is published below <run>/published: a link in its place is refused before the answer is written
    if stage == REWORK_REVIEW_STAGE:  # no evidence in the second round; a dry run says what the set would be
        return select_rework_review(root, attempt_id, review=value, dry_run=True) if dry_run else None
    if evidence is not None:
        if not isinstance(evidence, list) or not all(isinstance(path, str) for path in evidence):
            raise ValueError("REVIEW_EVIDENCE_INVALID: evidence — список путей внутри проекта; fix: evidence: [\"src/файл.py\", …] или без ключа")
        provide_reviewer_evidence(root, attempt_id, evidence, dry_run=dry_run)
    return select_review(root, attempt_id, review=value, dry_run=True) if dry_run else None


# ---- V5: the automation — the generator and the reviewer of the revision the code names (r1; r2 only after a correction, before the materialization) ----

def _automation_steps(root: Path, family: str) -> list[dict[str, Any]]:
    """The steps of ``tc-to-autotest`` or ``autotest-reviewer``: the revision is the code's (``automation_next`` names the stage the chain waits for), never the agent's.
    A cases-only run and a run whose cases are not yet accepted have none; r2 is a step only where the chain waits for it and nothing was materialized."""
    from tools import finalize_attempt, review_view

    state = run_journal.derive_state(root)
    attempt = state["attempts"][-1]
    attempt_id = str(attempt["attempt_id"])
    if attempt["policy_profile"] == PROFILE_CASES_ONLY or "document" not in effective_canonical.effective_canonical_or_reason(root, attempt_id):  # «not yet» is a list without steps; a canon the journal accepted and the disk lost is its refusal
        return []
    outcome, waits = finalize_attempt.automation_next(root, attempt_id)
    if outcome == "NOTHING_TO_AUTOMATE":  # no step to ask: the attempt is closed by ``finish``
        return []
    steps: list[dict[str, Any]] = []
    for revision in (1, 2):
        generator, reviewer = f"tc-to-autotest:r{revision}", f"autotest-reviewer:r{revision}"
        taken = (revision == 1 or bool(_events(state, attempt_id, generator, "MODEL_REQUESTED")) or (waits == generator and not _materialization_began(root, attempt_id))
                 or finalize_attempt.correction_offered(root, attempt_id))  # r2 after «ТРЕБУЕТ ДОРАБОТКИ» is the agent's to take
        if not taken:
            break
        answered = _answered(state, attempt_id, generator)
        steps += [{"stage": generator, "input_digests": [], "done": answered, "invocation": f"tc-to-autotest-r{revision}",
                   "before": lambda like=None: review_view.ensure_autotest_view(project_of(root), root, run_journal.derive_state(root))},  # the view the generator reads, built before the size is measured
                  {"stage": reviewer, "input_digests": [], "done": bool(_events(state, attempt_id, reviewer, "MODEL_RESPONSE_RECEIVED")),
                   "open": lambda model_id, invocation_id, fresh, revision=revision: _open_automation_review(root, attempt_id, revision, model_id, invocation_id, fresh),
                   **({} if answered else {"waits": f"ждёт принятого ответа {generator}"})}]
    repair_generator, repair_reviewer = REPAIR_GENERATOR, REPAIR_REVIEWER
    if _events(state, attempt_id, repair_generator, "MODEL_REQUESTED") or finalize_attempt.repair_offered(root, attempt_id):  # after the result of the first run: the repair, once
        from tools import execution_gate  # the gate: the module of the repair is of mode B

        answered = _answered(state, attempt_id, repair_generator)
        open_review, answer_of = execution_gate.from_mode_b("repair_circle", "open_review", "answer_of")
        files = (answer_of(root, attempt_id) or {}).get("files") if answered else None
        steps.append({"stage": repair_generator, "input_digests": [], "done": answered, "invocation": "tc-to-autotest-repair"})
        if files != []:  # an answer that changes no file (every group is the application's) has no review: the word of the model is told as unchecked by a second one
            steps.append({"stage": repair_reviewer, "input_digests": [], "done": bool(_events(state, attempt_id, repair_reviewer, "MODEL_RESPONSE_RECEIVED")),
                          "open": lambda model_id, invocation_id, fresh, reuse_from=None: open_review(root, attempt_id, model_id, invocation_id, fresh),
                          **({} if answered else {"waits": f"ждёт ответа {repair_generator}"})})
    return [step for step in steps if step["stage"].startswith(family + ":")]


def _materialization_began(root: Path, attempt_id: str) -> bool:
    """Whether the journal bound the ownership of the materialization — the way ``open_automation_review_boundary`` knows r2 is forbidden."""
    try:
        run_receipts.read_attempt_receipt(root, attempt_id, "materialization-ownership", "ARTIFACT_PUBLISHED")
    except ValueError:
        return False
    return True


def _automation_check(root: Path, stage: str, value: Mapping[str, Any], *, fresh: bool = True) -> None:
    """After every check of the answer of the generator, before its write (the dry run too): the rows of the table of acceptance for the moment ``submit`` of the generator
    (``tools.automation_acceptance``).  A refusal leaves the answer unwritten.  *fresh* False: the answer is a recorded one (a reuse, a repeated ``submit``) — the rows of a new answer do not judge it."""
    from tools import execution_gate

    if stage == REPAIR_GENERATOR:  # its own form: the verdicts, the files and the guard (``repair_circle``), not the table of the acceptance of an automation
        if fresh:
            _refuse_rows(stage, execution_gate.from_mode_b("repair_circle", "answer_rows")[0](project_of(root), root, str(run_journal.derive_state(root)["attempts"][-1]["attempt_id"]), value))
        return
    _refuse_rows(stage, execution_gate.acceptance_rows("submit:generator", root, stage, value, fresh=fresh))


def _automation_review_check(root: Path, stage: str, value: Mapping[str, Any]) -> None:
    """After every check of the answer of the reviewer, before its write (the dry run too): the rows of the table of acceptance for the moment ``submit`` of the reviewer — the lists
    (pairs, files) it mends in its own answer.  A refusal leaves the answer unwritten; the reviewer mends it in its own step."""
    from tools import execution_gate

    if stage == REPAIR_REVIEWER:
        _refuse_rows(stage, execution_gate.from_mode_b("repair_circle", "review_answer_rows")[0](project_of(root), root, str(run_journal.derive_state(root)["attempts"][-1]["attempt_id"]), value))
        return
    rows = execution_gate.acceptance_rows("submit:reviewer", root, stage, value)
    if stage == "autotest-reviewer:r2" and ((value.get("artifacts") or {}).get("autotest_review") or {}).get("verdict") == "AUTO_FIX_APPLIED":  # no revision follows the second: the fix would be
        rows = [*rows, {"path": "/artifacts/autotest_review/verdict", "code": "AUTOTEST_REVIEW_LAST"}]  # made by no one, and every autotest rejected without a word of it
    _refuse_rows(stage, rows)


def _refuse_rows(stage: str, rows: list[dict[str, Any]]) -> None:
    """The refusal of the rows of a check: three of them with the fix of each code, then the way out; nothing is written."""
    if rows:
        from tools.fixes import fix_for

        firsts = [index for index, row in enumerate(rows) if row["code"] not in {earlier["code"] for earlier in rows[:index]}][:8]  # the first row of each code (eight at most: the size of the refusal) is shown, then the rest up to three
        shown = [rows[index] for index in sorted((firsts + [index for index in range(len(rows)) if index not in firsts])[:max(3, len(firsts))])]
        own = "; ".join(dict.fromkeys(text for row in shown if (text := row.get("fix") or fix_for(row["code"]) or row.get("message"))))  # what the code of each refusal asks, before the general way out
        raise model_records.ModelStageArtifactInvalid(
            f"invalid model stage artifact: {stage}: " + "; ".join(f"{row['path'] or '/'} {row['code']}" for row in shown) + (f" and {len(rows) - len(shown)} more" if len(rows) > len(shown) else "")
            + "; fix: " + (own + "; " if own else "") + "исправь ответ в слоте по этим строкам и повтори submit (--dry-run проверяет, ничего не записывая); ничего не записано, "
            "единственный повтор стадии — submit --transport-attempts 2", row_codes=[str(row["code"]) for row in rows])


def boundary_of_revision(root: Path, attempt_id: str, revision: int) -> dict[str, Any]:
    """The boundary of the review of the automation r<revision> read back from the journal; ``{}`` where it is not there."""
    try:
        return dict(run_receipts.read_attempt_receipt(root, attempt_id, f"automation-review-boundary-r{revision}", "ARTIFACT_PUBLISHED")["record"])
    except (KeyError, TypeError, ValueError, OSError):
        return {}


def _open_automation_review(root: Path, attempt_id: str, revision: int, model_id: str | None, invocation_id: str | None, fresh_context: bool | None) -> dict[str, Any]:
    """``prepare autotest-reviewer:rN``: the boundary (read back, or made from the journal), ``REVIEW_REQUESTED`` and the request of the reviewer — what five commands did.
    The label of the boundary is decided before it is read, by the statement and the labels alone, so the same call again is the same call.  A session that is not
    fresh (SELF: the run admitted it) gets the label the host named when it is no one else's, else the code's, and its boundary says ``distinct_invocations: false``.
    ``repair_circle.open_review`` is the copy of this for the review of a repair — kept apart: there is no boundary, the label is compared with every session that wrote tests of the attempt, and a SELF review has the label of the code."""
    from tools.orchestrate_test_case_revision import ReviewRefused

    if fresh_context is None and not review_ledger.self_review_accepted(root):  # a run that admitted SELF needs no statement: the session is the same
        raise ReviewRefused("FRESH_CONTEXT_REQUIRED", "prepare без --fresh-context: прогон не принимал ревью в той же сессии; fix: --fresh-context yes — ревьюер отдельный субагент или "
                            "вызов без истории генерации; ревью в той же сессии — человек согласен: --fresh-context no --accept-self-review (или review.self: true в .skillsrc)")
    fresh = bool(fresh_context)
    review_ledger.require_fresh_context_statement(root, fresh)
    stage, generator_stage = f"autotest-reviewer:r{revision}", f"tc-to-autotest:r{revision}"
    asked = _events(run_journal.derive_state(root), attempt_id, generator_stage, "MODEL_REQUESTED")
    generator = str(model_records.read_model_request(root, attempt_id, generator_stage, str(asked[-1]["artifact_digest"]))["invocation_id"])
    if fresh and invocation_id is None:
        raise ReviewRefused("REVIEW_INVOCATION_REQUIRED", "--fresh-context yes без --invocation-id: независимость заявляет хост, назвав сессию ревьюера; "
                            "fix: --invocation-id <метка сессии ревьюера> (не метка генератора) или --fresh-context no, если ревью в той же сессии")
    if fresh and invocation_id == generator:
        raise review_ledger.IndependenceUnverified("INDEPENDENCE_UNVERIFIED: метка ревьюера та же, что у генератора; fix: назови сессию ревьюера своей --invocation-id; "
                                                 "ревью в той же сессии — --fresh-context no (только в прогоне, принявшем SELF)")
    label = invocation_id if invocation_id not in (None, generator) else f"autotest-review-self-r{revision}"
    if revision == 2 and label == boundary_of_revision(root, attempt_id, 1).get("reviewer_invocation_id"):  # the chain refuses it at the acceptance: one session reviews one revision
        raise ReviewRefused("REVIEW_INVOCATION_REQUIRED", "метка ревьюера та же, что у r1, а приём ревью такую цепочку отклонит; fix: ревью r2 — новой сессией: другая --invocation-id")
    from tools import review_view

    effective = review_view.ensure_autotest_view(project_of(root), root, run_journal.derive_state(root))["document"]  # the generator's view: made again if it was changed (the reviewer reads the short form of it)
    boundary = boundary_of_revision(root, attempt_id, revision)
    if not boundary:
        from tools import execution_gate

        boundary_facts, open_boundary = execution_gate.from_mode_b("execution_journal", "automation_boundary_facts", "open_automation_review_boundary")
        facts = boundary_facts(root, attempt_id, revision, fresh_context=fresh, reviewer_invocation_id=label)
        boundary = dict(open_boundary(root, attempt_id, facts)["record"])
    if boundary["reviewer_invocation_id"] != label or boundary["host_isolation"]["fresh_context"] != fresh:
        raise ReviewRefused("REVIEW_ALREADY_OPEN", f"ревью автотестов уже открыто с ревьюером {boundary['reviewer_invocation_id']} (fresh_context={boundary['host_isolation']['fresh_context']}); "
                            "fix: повтори prepare с теми же --invocation-id и --fresh-context или иди дальше: submit")
    digest = str(boundary["automation_digest"])
    step_size.automation_text_rows(project_of(root), root, [root / "model-stage-artifacts" / attempt_id / (digest.removeprefix("sha256:") + ".json")], digest, True, effective)  # the reviewer's files, before its request
    run_journal.request_review(root, attempt_id, stage, str(boundary["automation_digest"]))
    asked = _events(run_journal.derive_state(root), attempt_id, stage, "MODEL_REQUESTED")
    if not asked:
        model_steps.publish_model_request(root, attempt_id, stage, model_id=model_id, invocation_id=label, input_digests=[])
    elif model_records.read_model_request(root, attempt_id, stage, str(asked[-1]["artifact_digest"]))["invocation_id"] != label:
        raise ReviewRefused("REVIEW_ALREADY_OPEN", "запрос ревьюера автотестов уже записан с другой меткой; fix: повтори prepare с теми же --invocation-id и --fresh-context")
    answer = slot(root, stage)
    return {"generator_checks": ["смысл ответа генератора (validate_automation_artifact)", "статическая совместимость с раннером"],
            "for_human": (f"Ревью автотестов в этой же сессии (SELF; результат не называется независимым): прочти файлы из read (список — read.list_path), проверь автотесты "
                          f"по эффективному документу и запиши ответ в {answer}. Затем `submit` этой стадии.") if not fresh else
                         ("Ревью автотестов в свежей сессии (руками): открой новую сессию агента или выполни /clear — в ней не должно быть истории генерации; "
                          f"вставь «проведи ревью автотестов test-skills {root.name}»: модель прочтёт файлы из read и запишет ответ в {answer}. Вернись в рабочую сессию — `submit` этой стадии.")}


STEPS: dict[str, tuple[Callable, Callable, Callable | None]] = {
    "context-marker": (lambda root: step_size.plan(root)["parts"], _marker_accepted, None),
    "tc-generator": (_generator_steps, _generator_accepted, _assemble),
    "tc-reviewer": (_reviewer_steps, _reviewer_accepted, _reviewer_check),
    "tc-to-autotest": (lambda root: _automation_steps(root, "tc-to-autotest"), lambda root, _stage: {}, lambda root, stage, value, _dry, _extra, fresh=True: _automation_check(root, stage, value, fresh=fresh)),
    "autotest-reviewer": (lambda root: _automation_steps(root, "autotest-reviewer"), lambda root, _stage: {}, lambda root, stage, value, _dry, _extra: _automation_review_check(root, stage, value)),
    "scope": (_scope_steps, lambda root, _stage: {}, None),
    "check": (check_run.steps, lambda root, _stage: {}, None),
    "plan": (_plan_steps, lambda root, _stage: {}, None),
}


def _no_plan(root: Path, state: Mapping[str, Any], attempt_id: str) -> str | None:
    """A request of a batch is in the journal and the plan of the batches never was published: a run of an earlier version has no steps; the text says so."""
    asked = any(event.get("attempt_id") == attempt_id and event["event_type"] == "MODEL_REQUESTED" and str(event.get("stage_instance_id")).startswith("tc-generator:")
                for event in state["events"])
    if asked and model_inputs.published_generator_inputs(project_of(root), root, state, attempt_id) is None:
        return ("STAGE_NO_PLAN: в журнале есть запрос пачки, а плана пачек в прогоне нет (прогон начат версией без опубликованного плана); "
                "fix: покажи это человеку — прогон не продолжается; новый прогон тем же scan с --new-run")
    return None


def _locate(run_root: Path, stage: str) -> tuple[Path, Path, Mapping[str, Any], str, Mapping[str, Any]]:
    project, root = run_store.existing_run(run_root)
    state = run_journal.derive_state(root)
    if not state["attempts"]:
        raise ValueError("STAGE_NO_ATTEMPT: the run has no attempt yet; fix: scan создаёт попытку — повтори scan")
    row = STEPS.get(stage.split(":", 1)[0])
    if (shape := check_run.shape_of(root)) and stage.split(":", 1)[0] not in check_run.FAMILIES[shape]:  # before the first file of the step
        raise ValueError(CHECK_RUN_STEP)
    if stage.split(":", 1)[0] in ("tc-generator", "tc-reviewer") and (refusal := _no_plan(root, state, str(state["attempts"][-1]["attempt_id"]))):
        raise ValueError(refusal)
    if stage.split(":", 1)[0] in ("tc-to-autotest", "autotest-reviewer") and state["attempts"][-1]["policy_profile"] == PROFILE_CASES_ONLY:
        raise ValueError(f"MODEL_STAGE_NOT_IN_PROFILE: {stage} is a stage of the automation, and this run is «Только кейсы»; fix: прогон только кейсов — "
                         "автотесты строит новый прогон «Кейсы и автотесты» (scan без --profile cases-only) в поставке с автотестами")
    steps = row[0](root) if row else []
    step = next((item for item in steps if item["stage"] == stage), None)
    if step is None and stage.startswith("context-marker:batch-") and any(item["stage"] == "context-marker:requirements" and not item["done"] for item in steps):
        raise ValueError(f"STAGE_WAITS: {stage}: ждёт ответа context-marker:requirements — по нему считаются части; fix: сначала prepare и submit этой стадии")
    if step is None:
        waiting = next((item["stage"] for item in steps if not item["done"]), None)  # the step `status` names; the others are done or later
        # every step of the asked family done: the run waits for another one, and naming a done one contradicted `next`
        told = waiting or ("другую: шаги этой роли уже сделаны" if steps else "эта стадия идёт своей командой или её в этом прогоне нет (scope: разметка ещё не принята) — next.verb")
        raise ValueError(f"STAGE_UNKNOWN: {stage} — не стадия, которую ведут prepare и submit; fix: возьми команду из `next` этого отказа или `next_command` у `status`; прогон ждёт стадию "
                         f"({told})")
    return project, root, state, str(state["attempts"][-1]["attempt_id"]), step


def _accepted(root: Path, stage: str) -> Mapping[str, Any]:
    if stage == REWORK_STAGE:
        return {"rework": {"answered": True}}
    return STEPS[stage.split(":", 1)[0]][1](root, stage)


def _answered_and_closed(run_root: Path, stage: str) -> bool:
    """Whether the answer of *stage* is in the journal and its attempt is closed: what a repeated ``submit --follow`` of the last review meets when the chain
    was cut after ``finish``.  Only reads; a run that does not read says no."""
    try:
        state = run_journal.derive_state(run_store.existing_run(run_root)[1])
        attempt = state["attempts"][-1]
        return attempt.get("state") == "TERMINAL" and _answered(state, str(attempt["attempt_id"]), stage)
    except (OSError, KeyError, TypeError, ValueError, IndexError):
        return False


def _complete(root: Path, state: Mapping[str, Any], attempt_id: str, stage: str, dry_run: bool) -> None:
    """For a stage with a recorded response that is no whole answer — a command was cut between the two events: the response goes through
    the checks of a submit once more and the candidate is written.  The slot is not read, no model is asked."""
    if not _answered(state, attempt_id, stage):
        _refuse_terminal(state, attempt_id)
        check = STEPS[stage.split(":", 1)[0]][2]  # a stage of two events has its check
        response = _events(state, attempt_id, stage, "MODEL_RESPONSE_RECEIVED")[0]
        recorded = {"fresh": False} if stage.startswith("tc-to-autotest:") else {}  # an answer the journal holds is not judged by the rows of a new one
        model_steps.publish_recorded_answer(root, attempt_id, response, dry_run=dry_run, before_write=lambda value: check(root, stage, value, dry_run, None, **recorded))


def _measured_budget(root: Path, step: Mapping[str, Any], found: Mapping[str, Any] | None = None, state: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The one measurement of a step against the budget: a step of the table has its bytes, a batch of the generator the files of its published request.  ``role_bytes`` is the part of the
    bytes the role takes (None for a step with bytes of its own) — what the window stop needs beside ``bytes``; *state*: the journal the caller holds."""
    if "bytes" in step:
        return {"bytes": step["bytes"]["total"], "budget_bytes": step_size.step_budget(project_of(root)), "fits": step["fits"], "hint": step["hint"], "role_bytes": None}
    found = found or step_size.stage_inputs(root, step["stage"], write_views=False, state=state)
    report = step_size.measure(project_of(root), [], step["stage"].split(":", 1)[0], modes=step_size.step_modes(root, step["stage"], None, state),  # the bytes are the rows' own: a view of the step that is not on the disk (status writes none) is no refusal
                               extra_bytes=sum(row["bytes"] for row in (*found["files"], *found["bindings"])),
                               language_of=lambda: step_size.run_language(root, state if state is not None else run_journal.derive_state(root)))
    return {**{key: report[key] for key in ("bytes", "budget_bytes", "fits", "hint")}, "role_bytes": report["role_bytes"]}


def _told(root: Path, step: Mapping[str, Any], measured: Mapping[str, Any], state: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """What the answer says of the size of a step: the measurement without its inner part, and over the budget the phrase for the tester (the number from the budget of the project and,
    with autotests, the language of the run)."""
    budget = {key: value for key, value in measured.items() if key != "role_bytes"}
    if budget["fits"]:
        return budget
    role = step["stage"].split(":", 1)[0]
    language = step_size.run_language(root, state if state is not None else run_journal.derive_state(root)) if role in step_size.AUTOTEST_ROLES else None
    return {**budget, "human": step_size.over_budget_human(role, project_of(root), language)}


def _budget(root: Path, step: Mapping[str, Any], found: Mapping[str, Any] | None = None, state: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The size of the step against the budget, as the answer says it (``_measured_budget``, ``_told``)."""
    return _told(root, step, _measured_budget(root, step, found, state), state)


def _refuse_over_window(root: Path, state: Mapping[str, Any], attempt_id: str, stage: str, measured: tuple[int, int] | None = None) -> None:
    """The refusal ``window_stop`` gives, as ``prepare`` (after its request is written: the same call again is refused the same way) and ``submit`` (before the slot is read) raise it."""
    if message := window_stop(root, state, attempt_id, stage, measured):
        from tools.build_context import RequirementConflict  # the heavy module is read when a review is refused, not with the steps

        raise RequirementConflict("STEP_OVER_WINDOW", message, stage.split(":", 1)[0])


def _window_exit(root: Path, stage: str, message: str) -> dict[str, Any]:
    """``status`` of a review the window stops: the next step is the way out the refusal names, never ``submit`` and never a model — the abandon of the autotest chain, or the abort of the
    review of the cases (``next`` has no verb for it, ``next_command`` is the command itself)."""
    if stage.startswith("autotest-reviewer:"):
        return {"next": {"verb": "finish", "stage": None}, "abandon": WINDOW_ABANDON, "waiting_for": "agent",
                "recovery": f"{message}: ревью этого шага не вести, закрой прогон командой next_command и скажи человеку, что новый запрос — с меньшим числом требований"}
    return {"next": {"verb": None, "stage": None}, "waiting_for": "agent", "next_command": abort_command(root, stage, WINDOW_ABORT),
            "recovery": f"{message}: ревью этого шага не вести, закрой стадию без ответа командой next_command, затем finish и скажи человеку, что новый запрос — с меньшим числом требований"}


def _refuse_linked_inbox(root: Path) -> None:
    """``incoming`` that is a link or a junction leads out of the run: no answer is taken from it and none is announced for it."""
    try:
        details = (root / SLOT_DIR).lstat()
    except FileNotFoundError:
        return
    if stat.S_ISLNK(details.st_mode) or getattr(details, "st_file_attributes", 0) & 0x400 or not stat.S_ISDIR(details.st_mode):
        raise ValueError(f"STAGE_INBOX_UNSAFE: {SLOT_DIR} of the run is a link, a junction or no directory; fix: покажи это человеку — каталог "
                         f"{SLOT_DIR} в прогоне подменён, ответ в него не клади; прогон продолжать нельзя — новый прогон тем же scan с --new-run")


def _refuse_terminal(state: Mapping[str, Any], attempt_id: str) -> None:
    """A closed attempt, or one the run was left at, takes no request and no answer, whatever the stage: refused before the first file."""
    if next(row for row in state["attempts"] if row["attempt_id"] == attempt_id)["state"] == "TERMINAL":
        raise ValueError(f"ATTEMPT_TERMINAL: the attempt {attempt_id} is closed; nothing more is asked or recorded in it")
    run_journal.refuse_left(state["events"], attempt_id)


def _refuse_changed_files(project: Path, root: Path, attempt_id: str) -> None:
    from tools import execution_gate  # the gate: the module of the repair is of mode B

    changed = execution_gate.from_mode_b("repair_circle", "files_changed")[0](project, root, attempt_id)
    if changed:
        raise ValueError(f"REPAIR_FILES_CHANGED: файлы проекта или тестов не такие, как при запуске: {', '.join(changed)}; "
                         "fix: finish закроет прогон по первому запуску, правка в файлах останется как есть; если правка не нужна — верни файлы сам, и тогда починку можно начать")


def _refuse_unready(stage: str, step: Mapping[str, Any]) -> None:
    if "waits" in step:
        raise ValueError(f"STAGE_WAITS: {stage}: {step['waits']}; fix: сначала prepare и submit этой стадии")


CLAIMED = ("context-marker:", "tc-generator:BATCH-")  # the stages that can go to several hands at once: a part of the marker, a batch of the generator


def _refuse_claimed(root: Path, state: Mapping[str, Any], attempt_id: str, stage: str, step: Mapping[str, Any], invocation_id: str | None) -> None:
    """A part or a batch has one owner — the label of the call that wrote its request — and one slot and one retry, which a second hand spoils.  A label
    that is not the owner's, on a stage that is open, is refused with the command that goes on under the owner's.  Not a claim: no label, a label the code
    gave (a first call without one), a stage with its answer (``prepare`` answered it before)."""
    asked = _events(state, attempt_id, stage, "MODEL_REQUESTED")
    if invocation_id is None or not asked or not stage.startswith(CLAIMED):
        return
    owner = str(read_model_request(root, attempt_id, stage, str(asked[-1]["artifact_digest"]))["invocation_id"])
    if invocation_id == owner or owner == (step.get("invocation") or stage.replace(":", "-")):
        return
    command = (f"{printed_or(sys.executable, '<python>')} -m tools.api prepare --run-root {printed_or(root, '<прогон>')} --stage {printed_or(stage, '<стадия>')} "
               f"--invocation-id {printed_or(owner, '<метка владельца>')}")
    raise ValueError(f"STAGE_CLAIMED: {stage}: стадию открыла метка {owner}, метка {invocation_id} её не берёт — у стадии один слот и один повтор, второй вызов их портит; "
                     f"fix: продолжай под меткой владельца, `{command}` даст тот же запрос и тот же слот")


def _mark_lost_word(project: Path, root: Path, stage: str) -> None:
    """The word of the batch was shown once and is asked for again: a mark of the run for the report, no refusal (the repeat is a call that succeeded).
    The mark is a file of its own, made exclusively; a repeat finds it and writes nothing."""
    try:
        confined_output.create_confined_bytes_exclusive(project, root, root / (LOST_WORD_MARK + stage.replace(":", "-")), stage.encode("utf-8"))
    except confined_output.OutputConfinementError:  # other bytes in the place of the mark (an agent, a cleaning): the report loses its line, the call goes on
        pass


def _cached(stage: str, reuse: bool = False) -> contextlib.AbstractContextManager:
    """Every stage reads the journal and its receipts many times in one call: one closure cache for the call (the way ``open_review`` runs), the inventory too for
    the automation stages and a reuse (it reads the source run whole, twice)."""
    from tools.project_inventory import inventory_cache

    stack = contextlib.ExitStack()
    stack.enter_context(run_journal.closure_cache())
    if reuse or stage.startswith(("tc-to-autotest:", "autotest-reviewer:")):
        stack.enter_context(inventory_cache())
    return stack


def prepare(run_root: Path, stage: str, **kwargs: Any) -> dict[str, Any]:
    """Publish the request of ``stage`` and say what the model reads and where the answer goes (see ``_prepare``)."""
    if str(kwargs.get("model_id") or "").startswith("controller:"):  # the labels of the steps of the code: from a host it is dropped, or the report would count its step as one
        kwargs["model_id"] = None
    if (label := kwargs.get("invocation_id")) is not None and not safe_session_label(label):  # before anything of the stage is written
        raise ModelRequestInvalid(f"invalid model request: {BAD_INVOCATION[0]}; fix: {BAD_INVOCATION[1]}")
    with _cached(stage, kwargs.get("reuse_from") is not None):
        return _prepare(run_root, stage, **kwargs)


UNWRITTEN = "unwritten"  # the mark of an answer that ``follow`` checked and did not record


def submit(run_root: Path, stage: str, load: Callable[[str, Path], Any], *, follow: bool = False, **kwargs: Any) -> dict[str, Any]:
    """Take the answer of ``stage`` from its slot and record it (see ``_submit``).  *follow*: the answer is checked without a write first and recorded by the same call; one
    with ``quality`` or ``unread_questions`` is not recorded (``UNWRITTEN``) and a refusal of the check is marked ``checked_only`` — nothing is written for either, the retry of the stage stands."""
    with _cached(stage):
        if not follow or kwargs.get("dry_run") or kwargs.get("abort") is not None:
            return _submit(run_root, stage, load, **kwargs)
        if stage.startswith("tc-reviewer:") and _answered_and_closed(run_root, stage):  # the chain cut after ``finish``: the closing is said again
            return {"stage": stage, "answered": True}
        try:
            checked = _submit(run_root, stage, load, **{**kwargs, "dry_run": True}, checking=True)
        except Exception as error:
            error.checked_only = True  # type: ignore[attr-defined]
            raise
        return {**checked, UNWRITTEN: True} if "quality" in checked or "unread_questions" in checked else _submit(run_root, stage, load, **kwargs)


def _recorded_reuse(root: Path, state: Mapping[str, Any], attempt_id: str, stage: str) -> str | None:
    """The run a recorded request of ``stage`` reuses (its answer is that run's), None for an ordinary one."""
    asked = _events(state, attempt_id, stage, "MODEL_REQUESTED")
    reuse = model_records.read_model_request(root, attempt_id, stage, str(asked[-1]["artifact_digest"])).get("reuse") if asked else None
    return str(reuse["run_id"]) if isinstance(reuse, Mapping) else None


def _stuck(stage: str, run_id: str, why: str = "") -> model_records.ReuseSourceInvalid:
    return model_records.ReuseSourceInvalid(f"REUSE_SOURCE_INVALID: запрос стадии {stage} уже записан как повтор из прогона {run_id}" + (f"; причина: {why[:200]}" if why else "") + "; fix: повтори prepare с тем же --reuse-from, "
                                          "а если источник не проходит проверки — обычным путём её не ответить: оставь прогон (finish --abandon LEFT_BEFORE_REVIEW, если ревью ещё не открывалось) и начни новый: scan с --new-run")


def _by_code(root: Path, state: Mapping[str, Any], attempt_id: str, step: Mapping[str, Any], dry_run: bool = False) -> dict[str, Any]:
    """The answer of a step the code answers (``step["by_code"]``), for ``prepare`` and ``submit`` alike: the code writes it, no slot is looked at."""
    stage = step["stage"]
    if stage.startswith("tc-generator:"):
        return _carried_batch(root, state, attempt_id, step, dry_run)
    made = {} if dry_run else model_steps.openspec_marker_requirements(root, attempt_id) if cases_import.cases_path(root) is None else model_steps.import_requirements(root, attempt_id)
    return {"stage": stage, "model_call": False, "note": "ответа модели не нужно: требования собрал код", **{key: value for key, value in made.items() if key != "artifact"}}


def request_batch(root: Path, attempt_id: str, stage: str) -> None:
    """The request of a carried batch, written by the code: the inputs the journal fixes, the receipt of the carry the last of them.  A call cut after it
    finds it again."""
    state = run_journal.derive_state(root)
    attempt = next(row for row in state["attempts"] if row["attempt_id"] == attempt_id)
    inputs = model_inputs.expected_model_inputs(project_of(root), root, state, attempt, stage)
    model_steps.publish_code_step_request(root, attempt_id, stage, model_id=CARRY_MODEL_ID, invocation_id=f"carry-{attempt_id[:12]}",
                                          input_digests=[digest for digest, _source in inputs])


def _carried_batch(root: Path, state: Mapping[str, Any], attempt_id: str, step: Mapping[str, Any], dry_run: bool) -> dict[str, Any]:
    """The answer of a carried batch: cut by the code from the source run proved anew, recorded under a request of the code after the checks of a submit — a call
    cut before the answer does the same again.  No file of a role, no control word, no slot.  A check that refuses this answer ends the run: no answer of a
    model mends it."""
    stage = step["stage"]
    _refuse_terminal(state, attempt_id)
    said = {"stage": stage, "model_call": False, "note": "ответа модели не нужно: пачку перенёс код из прошлого прогона"}
    if dry_run:
        return said
    fragment, run_id = carry.code_fragment(root, attempt_id, stage.partition(":")[2])  # before anything is written: a source that no longer holds writes nothing
    if "before" in step:  # the capabilities of the earlier batches, an input of its request
        step["before"]()
    request_batch(root, attempt_id, stage)
    try:
        model_steps.publish_model_stage_artifact(root, attempt_id, stage, fragment, before_write=lambda value: _assemble(root, stage, value, False, None))
    except Exception as error:  # noqa: BLE001 — told apart below: what refuses no answer goes on as it is
        fields = error_fields(error)
        if not refused_answer(fields["code"], fields.get("fix")):
            raise
        raise ModelReuseMismatch(f"MODEL_REUSE_MISMATCH: {fields['message'].partition('; fix: ')[0][:300]}; fix: {CLOSE_RUN_FIX}") from error
    return {**said, "answered": True, "reused_from": run_id, **_accepted(root, stage)}


def _prepare(run_root: Path, stage: str, *, model_id: str | None = None, invocation_id: str | None = None, reuse_from: str | None = None,
            fresh_context: bool | None = None, accept_self_review: bool = False) -> dict[str, Any]:
    """Publish the request of ``stage`` and say what the model reads and where the answer goes; a reuse answers it from the source run.
    ``invocation_id`` is the host's label of the session that does the work (the review compares it with the reviewer's: same label, no independence);
    without it the code's label; ``fresh_context`` is the host's statement for a step that opens a session (the review); ``accept_self_review`` is the
    human's consent to a review in the same session, which the host passes with ``fresh_context`` ``no`` (it is written once for the run, before the review opens)."""
    project, root, state, attempt_id, step = _locate(run_root, stage)
    if stage.startswith("context-marker:") and reuse_from is None and "by_code" not in step and (added := model_records.of_run(root)):
        reuse_from, invocation_id, fresh_context = added["run_id"], None, None  # «дополни набор»: the marking is the source's, no model is asked

    def check_consent() -> None:
        if accept_self_review and ("open" not in step or fresh_context is not False):  # the consent is the host's word for a review step with «the same session»: nothing is written otherwise
            raise ValueError("INVALID_ARGUMENT: --accept-self-review — согласие человека на ревью в той же сессии, только с --fresh-context no и только у стадии ревью; "
                             "fix: prepare --stage <стадия ревью> --fresh-context no --accept-self-review после явного «да» человека (SKILL orchestrate §1)")

    if reuse_from is None:
        check_consent()
    elif model_inputs.reuse_family(stage) is None:
        raise model_inputs.ModelReuseRefused(f"MODEL_REUSE_REFUSED: {stage} не переиспользуется — --reuse-from берёт разметку, plan, пачки генератора, ревью кейсов, доработку с её ревью и автотесты r1; fix: prepare без --reuse-from")
    elif fresh_context is not None or invocation_id is not None:  # the statement of the session is the source's: the host does not make it again
        raise ValueError("INVALID_ARGUMENT: --fresh-context и --invocation-id не идут с --reuse-from — сессия и независимость ревью берутся из источника; fix: prepare --stage "
                         f"{stage} --reuse-from <run_id>" + (" --accept-self-review (только если источник проверен в той же сессии и человек согласен)" if "open" in step else ""))
    model_records.context_receipts(root, attempt_id, state)  # a changed file of the context is CONTEXT_DRIFTED with its way out, before any request or consent is written (the readers below fail after them)
    if "by_code" in step:  # the requirements of an import without documents or of OpenSpec files alone, and a carried batch: the code answers (one transition)
        _refuse_unready(stage, step)
        return _by_code(root, state, attempt_id, step)
    if "direct" in step:  # no request of a model: the step says what the answer needs and takes it itself
        if step.get("fresh_subagent") and fresh_context is not True and not step["done"]:  # the second look at a check: the host states a fresh subagent, or does without
            raise ValueError(f"CHECK_SECOND_NOT_FRESH: {stage} без --fresh-context yes; fix: {fix_for('CHECK_SECOND_NOT_FRESH')}")
        noted: Mapping[str, Any] = {}
        if stage == "plan" and not step["done"] and model_records.of_run(root):  # «дополни набор»: the code plans the batches of the source
            _refuse_terminal(state, attempt_id)
            return {"stage": stage, **_with_plan_files(root, carry.plan_complement(root, attempt_id))}
        if reuse_from is not None and stage == "plan" and not step["done"]:  # the plan of the source repeated, or one that carries its cases
            _refuse_terminal(state, attempt_id)  # as the submit of the plan does
            noted = carry.plan_from(root, attempt_id, reuse_from)
            if "carry" not in noted or noted["carry"]["carried"]:  # published: exactly the source's, or carrying
                return {"stage": stage, **_with_plan_files(root, noted)}
        if not step["done"]:
            run_journal.refuse_left(state["events"], attempt_id)  # the draft of the questions of the scope is a write too
            _refuse_linked_inbox(root)
        elif stage == "plan":
            noted = _finish_plan(root, state, attempt_id)
        asked = step["direct"][0](root, step)
        if not step["done"] and not (root / SLOT_DIR).is_dir():
            confined_output.create_confined_directory_exclusive(project, root, root / SLOT_DIR)
        waits = asked.get("stop") is not False  # a step that says «no stop» keeps its slot (the human may still exclude requirements) and waits for no one
        return {"stage": stage, **asked, **noted, **({} if step["done"] else {"answer_slot": str(slot(root, stage)), **({"waiting_for": step["waiting_for"]} if waits else {})})}
    if _events(state, attempt_id, stage, "MODEL_RESPONSE_RECEIVED"):
        _complete(root, state, attempt_id, stage, False)
        if reuse_from is not None and _recorded_reuse(root, state, attempt_id, stage) == reuse_from:  # a reuse is one call: one cut after the answer was written (the selection of the review) is finished by the repeat
            return {"stage": stage, "answered": True, "model_call": False, "reused_from": reuse_from, **_accepted(root, stage)}
        return {"stage": stage, "answered": True}
    _refuse_terminal(state, attempt_id)
    _refuse_unready(stage, step)
    if stage == REPAIR_GENERATOR:  # the repair works on the bytes the run was made on: before the model is asked, the files of the delta are what materialize left
        _refuse_changed_files(project, root, attempt_id)
    if reuse_from is None:
        _refuse_claimed(root, state, attempt_id, stage, step, invocation_id)
        _refuse_linked_inbox(root)
    else:  # every condition on the source, before anything is written; the label and the statement of the session are the source's
        try:
            said = model_inputs.check_reuse(root, attempt_id, stage, reuse_from)
        except (model_inputs.ModelReuseRefused, model_records.ReuseSourceInvalid) as refused:
            if recorded := _recorded_reuse(root, state, attempt_id, stage):
                raise _stuck(stage, recorded, str(refused).partition("; fix:")[0]) from refused
            raise
        invocation_id, fresh_context = said["invocation_id"], said["fresh_context"]
        check_consent()
    if accept_self_review:
        review_ledger.grant_self_review(root, attempt_id)  # before the review it belongs to; a repeat writes nothing
    if stage == "context-marker:requirements" and reuse_from is None:  # the view of the cases of an import with documents: once, from the bytes the run binds; a CSV changed since the scan is refused before the step is asked
        cases_import.write_cases_view(project, root)
    try:
        opened = step["open"](model_id, invocation_id, fresh_context, **({"reuse_from": reuse_from} if reuse_from else {})) if "open" in step else {}  # the session is opened (its request is a part of that) or recognised again
    except review_ledger.IndependenceUnverified as refused:
        if reuse_from is None:
            raise
        raise review_ledger.IndependenceUnverified(  # the advice of the ordinary step (--fresh-context) does not go with a reuse: the statement of the session is the source's
            f"INDEPENDENCE_UNVERIFIED: ревью источника {reuse_from} сделано в той же сессии (SELF), а этот прогон не принял SELF; fix: только если человек согласен "
            f"на ревью в той же сессии, повтори prepare --stage {stage} --reuse-from {reuse_from} --accept-self-review; иначе ревью делается заново — prepare "
            "без --reuse-from, ревьюер отдельным субагентом и --fresh-context yes") from refused
    state = run_journal.derive_state(root) if opened else state
    requested = _events(state, attempt_id, stage, "MODEL_REQUESTED")
    prior = step["before"](reuse_from) if "before" in step else None  # the capabilities of the earlier batches: published once, the same value again changes nothing — and the agent sees them in each call
    request = (model_records.read_model_request(root, attempt_id, stage, str(requested[-1]["artifact_digest"])) if requested else
               model_steps.publish_model_request(root, attempt_id, stage, model_id=model_id, invocation_id=invocation_id or step.get("invocation") or stage.replace(":", "-"), input_digests=step["input_digests"],
                                                 reuse_from=reuse_from))
    reuse = request.get("reuse")
    if isinstance(reuse, Mapping):  # the answer is the source run's, read from it — the slot is not looked at
        try:
            origin = project / ".pilot-runs" / output_guard.run_name(reuse["run_id"])
            with as_recorded(origin) if stage.startswith("context-marker:") else contextlib.nullcontext():  # the projects of the two runs were compared by ``check_reuse``
                source = model_records.read_model_stage_artifact(origin, reuse["attempt_id"], stage, reuse["response_digest"])
        except (ValueError, OSError) as error:
            raise _stuck(stage, reuse["run_id"], str(error)) from error
        model_steps.publish_model_stage_artifact(root, attempt_id, stage, source["artifact"],
                                                 before_write=(lambda value: _automation_check(root, stage, value, fresh=False)) if stage == "tc-to-autotest:r1" else  # the checks of a submit, but not the rows of a new answer: it is the source's
                                                 (lambda value: _stand_address(root, state, value)) if stage.startswith("tc-generator:") else None)
        return {"stage": stage, "answered": True, "model_call": False, "reused_from": reuse["run_id"], **_accepted(root, stage)}
    if not (root / SLOT_DIR).is_dir():
        confined_output.create_confined_directory_exclusive(project, root, root / SLOT_DIR)
    found = step_size.request_files(root, stage)  # the automation also reads the Java level and junit-params
    word = {key: request[key] for key in ("nonce", "nonce_note") if key in request}  # the control word is shown once, by the call that wrote the request
    if requested and stage.startswith("tc-generator:BATCH-"):
        word = {"nonce_note": model_inputs.codeword_lost_note(root, state, attempt_id, stage).strip()}
        _mark_lost_word(project, root, stage)
    told = {key: opened[key] for key in ("reviewer_view", "canaries", "for_human", "generator_checks") if key in opened}
    if stage == "tc-reviewer:canonical":  # the paths the evidence of the review is named from: the view is written and named, the reviewer builds no path
        told["inventory_view"] = step_size.write_inventory_view(project, root, state["attempts"][-1])
    summary = step_size.compact_inputs(root, stage, found)
    read = {**summary["files_summary"], **{key: summary[key] for key in ("adapter", "java_level", "junit_params", "occupied_paths", "stand") if key in summary},  # what the automation stages keep to
            "role_files": [str(path) for path in step_size.role_files(stage.split(":", 1)[0], _modes(project, root, state, attempt_id, stage, summary))]}  # the files of the role the stage is done by
    measured = _measured_budget(root, step, found, state)
    budget = _told(root, step, measured, state)
    if measured["role_bytes"] is not None:
        _refuse_over_window(root, state, attempt_id, stage, (measured["bytes"], measured["role_bytes"]))  # the bytes the budget measured: nothing is measured twice
    return {"stage": stage, "request_digest": request["digest"], "answer_slot": str(slot(root, stage)), "read": read,
            "budget": budget, **word, **told, **({"prior_capabilities": prior} if prior and stage.startswith("tc-generator:BATCH-") else {})}  # only the batch's: the automation's ``before`` returns the whole view of the document


def _numbers_of(marker: Mapping[str, Any]) -> set[str]:
    """The numbers of the requirements of an answer of the marking, as far as it has a readable form (the check of the schema comes after)."""
    found = marker.get("artifacts")
    rows = found.get("analytics_documentation", {}).get("requirements") if isinstance(found, Mapping) and isinstance(found.get("analytics_documentation", {}), Mapping) else None
    return {str(row.get("source_requirement_id")) for row in rows if isinstance(row, Mapping)} if isinstance(rows, list) else set()


def _finish_plan(root: Path, state: Mapping[str, Any], attempt_id: str) -> Mapping[str, Any]:
    """A call cut after the plan was written: its repeat writes the receipts it lacks — the skeletons of the batches of an import, the blocks of a carry."""
    attempt = next(row for row in state["attempts"] if row["attempt_id"] == attempt_id)
    if attempt["state"] != "TERMINAL" and not run_journal.is_left(state["events"], attempt_id) and publish_batch_skeletons(root, attempt_id):
        return carry.publish_blocks(root)  # the journal has grown
    return carry.publish_blocks(root, state)


def _submit(run_root: Path, stage: str, load: Callable[[str, Path], Any], *, dry_run: bool = False, transport_attempts: int = 1, abort: str | None = None,
            checking: bool = False) -> dict[str, Any]:
    """Take the answer of ``stage`` from its slot and record it; ``load(path, project)`` reads the file strictly (``api._load_answer``)."""
    project, root, state, attempt_id, step = _locate(run_root, stage)
    if abort is not None:  # a step that can end without an answer says how
        if "abort" not in step:
            raise ValueError(f"STAGE_NO_ABORT: {stage} не прерывается; fix: --abort только у ревью (REVIEW_CONTEXT_LIMIT или REVIEW_UNUSABLE) и у доработки (REWORK_UNUSABLE)")
        return {"stage": stage, **step["abort"](abort, dry_run)}
    if "direct" in step:  # a recorded answer stands without a file; where the step rechecks, a file there is checked again
        if step["done"] and not (step.get("recheck") and slot(root, stage).is_file()):
            noted = _finish_plan(root, state, attempt_id) if stage == "plan" and not dry_run else {}  # as the repeat of prepare
            return {"stage": stage, **step["direct"][0](root, step), **noted}
        _refuse_terminal(state, attempt_id)
        _refuse_linked_inbox(root)
        if stage == "plan" and model_records.of_run(root):  # the plan of a complement is the code's: what a slot holds is not taken
            return {"stage": stage, "model_call": False, "note": "план дополнения строит код: prepare --stage plan"} if dry_run else {"stage": stage, **_with_plan_files(root, carry.plan_complement(root, attempt_id))}
        return {"stage": stage, **step["direct"][1](root, load(str(slot(root, stage)), project).value, dry_run)}
    if _events(state, attempt_id, stage, "MODEL_RESPONSE_RECEIVED"):  # the recorded answer stands: the slot is not read again
        _complete(root, state, attempt_id, stage, dry_run)
        return {"stage": stage, "answered": True, **({} if dry_run else _accepted(root, stage))}
    _refuse_unready(stage, step)
    if "by_code" in step:  # also after a prepare cut between its request and its answer: what lies in the slot is never taken under the code's request
        _refuse_terminal(state, attempt_id)
        model_records.context_receipts(root, attempt_id, state)
        return _by_code(root, state, attempt_id, step, dry_run)
    if not _events(state, attempt_id, stage, "MODEL_REQUESTED"):
        raise ValueError(f"STAGE_NOT_PREPARED: {stage} has no request yet; fix: prepare --stage {stage}, затем модель, затем submit")
    _refuse_terminal(state, attempt_id)  # a closed attempt takes no answer: refused before the slot is read, nothing written
    context_receipts(root, attempt_id, state)  # a file of the context changed while the model worked: said so before the request is read back
    if recorded := _recorded_reuse(root, state, attempt_id, stage):  # the answer of this stage is the source's, not the slot's
        raise _stuck(stage, recorded)
    _refuse_over_window(root, state, attempt_id, stage)  # nor a review the window does not hold: the same refusal as prepare, the answer is not read
    if not dry_run or checking:  # nor a stage whose retry is spent; a check without a write stays open, but not the check of a submit that writes next
        model_steps.refuse_third_answer(root, attempt_id, stage)
    if stage == "tc-reviewer:canonical":  # a session that was closed takes none either
        from tools.review_steps import refuse_closed_review

        refuse_closed_review(root, attempt_id)
    _refuse_linked_inbox(root)  # as prepare: a link in the place of incoming leads out of the run, and the way out the refusal names is a new run
    answer = None
    try:
        answer = load(str(slot(root, stage)), project)
        if not isinstance(answer.value, Mapping):  # null, a list, a word: the steps below read the keys of an object
            raise model_records.ModelStageArtifactInvalid(
                f"invalid model stage artifact: {stage}: / SCHEMA_TYPE; fix: give the role its original input and ask for the answer as one JSON object, "
                "then submit --transport-attempts 2 — nothing is written", row_codes=["SCHEMA_TYPE"])
        check, told = STEPS[stage.split(":", 1)[0]][2], {}
        key = step.get("extra")  # a key of the slot that is not part of the answer (the evidence of the review): taken out before the answer is checked
        value, extra = ({k: v for k, v in answer.value.items() if k != key}, answer.value.get(key)) if key else (answer.value, None)
        if stage.startswith("context-marker:batch-"):  # the requirements of a part are the step's: code puts them in, the model writes its observations only
            value = with_requirements(value, model_records.requirements_answer(root, attempt_id))
        if dry_run and stage.startswith("context-marker:") and isinstance(value, Mapping) and isinstance(value.get("warnings"), list) and (lost := unread_questions(value["warnings"], _numbers_of(value))):
            told["unread_questions"] = lost
        published = model_steps.publish_model_stage_artifact(root, attempt_id, stage, value, transport_attempts=transport_attempts, raw_bytes=answer.raw_bytes,
                                                             dry_run=dry_run, before_write=(lambda value: told.update(check(root, stage, value, dry_run, extra) or {})) if check else None)
    except Exception as error:
        if not dry_run:  # a second refused answer spends the retry whatever flag it came with — but the very file refused last spends none
            if digest := getattr(answer, "sha256", None):
                error.answer_sha256 = digest  # type: ignore[attr-defined]  # the line of the refusal keeps it
            refuse_unchanged(root, attempt_id, stage, error)
            model_steps.say_retry_spent(root, attempt_id, stage, error, transport_attempts)
        raise
    return {**{key: value for key, value in published.items() if key != "artifact"}, **(told or ({} if dry_run else _accepted(root, stage)))}


def _ready_batches(root: Path, state: Mapping[str, Any], attempt_id: str, parts: list[dict[str, Any]], pending: list[dict[str, Any]], step: Mapping[str, Any]) -> list[dict[str, str]] | None:
    """The batches of the generator that may go now, as ``status`` says them (``limits.parts_at_once`` above 1, a plan of three batches or more: with fewer nothing goes beside
    another and ``status`` says no more than ``next``): the batches with no answer that wait for no one — the first alone while it has none —, those asked first, as they are in flight, then by
    the order of the plan, at most as many as the limit; the first is the step ``next`` names (a journal that asked a batch which waits — no command does — says that step only).  The step of the rework stands alone.
    Every batch answered: none — the submit that repeats the last is the step ``next`` names (in waves the last of the plan is not the one that completed the set; with the rework it is its step)."""
    free = [part["stage"] for part in pending if "waits" not in part]
    if not free or sum(part["stage"] != REWORK_STAGE for part in parts) < 3 or (at_once := _at_once(root, state, attempt_id)) < 2:  # no batch to go: nothing to read
        return None
    ordered = sorted(free, key=lambda stage: not _events(state, attempt_id, stage, "MODEL_REQUESTED"))  # stable
    rows = [{"verb": "submit" if _events(state, attempt_id, stage, "MODEL_REQUESTED") else "prepare", "stage": stage} for stage in ordered[:at_once]]
    return rows if rows[0]["stage"] == step["stage"] else [{"verb": "submit", "stage": str(step["stage"])}]


def _answer_refused(root: Path, state: Mapping[str, Any], attempt_id: str, stage: str) -> dict[str, Any]:
    """What ``status`` says of a stage that waits after a refused answer: ``answer_refused`` — the code, and but for a reviewer's stage (``reviewer_stage``) the codes of its
    rows and its fix — and what to do first.  ``{}`` without one the journal confirms."""
    row = last_answer_refusal(root, stage, attempt_id, state["events"])
    if row is None:
        return {}
    review = reviewer_stage(stage)
    told = {"code": str(row.get("code")), **({} if review else {key: row[key] for key in ("codes", "fix") if row.get(key)})}
    first = ("ответ ревьюера отклонён ({code}): замечания смотрит и ответ исправляет сессия ревьюера (та же команда с --dry-run покажет их ей), потом выполните next_command"
             if review else "ответ стадии отклонён ({code}): сначала исправьте файл в answer_slot (замечания покажет та же команда с --dry-run), потом выполните next_command")
    return {"answer_refused": told, "recovery": first.format(code=told["code"])}


def stage_status(root: Path, family: str) -> dict[str, Any]:
    """What ``status`` says of the marker or the generator: the next verb and the id of the step, who waits, the slot and the size.  Only reads."""
    state = run_journal.derive_state(root)
    attempt_id = str(state["attempts"][-1]["attempt_id"])
    if family in ("tc-generator", "tc-reviewer") and (refusal := _no_plan(root, state, attempt_id)):  # no step to name: not the plan (it cannot go on), not the family
        return {"next": {"verb": None, "stage": None}, "waiting_for": "human", "recovery": refusal}
    marker = step_size.plan(root) if family == "context-marker" else None  # the plan itself: it says the limit it was made with, and what may go at once
    parts = marker["parts"] if marker else STEPS[family][0](root) or (STEPS["plan"][0](root) if family == "tc-generator" else [])  # the generator before its plan: the step of the plan
    if not parts:
        return {}
    pending = [part for part in parts if not part["done"]]
    asked = next((part for part in pending if _events(state, attempt_id, part["stage"], "MODEL_REQUESTED")), None)
    step = asked or (pending[0] if pending else parts[-1])  # every part of the marker answered, the merge not: submit repeats it
    ready = marker.get("ready") if marker else _ready_batches(root, state, attempt_id, parts, pending, step) if family == "tc-generator" else None  # the parts that may go at once: only with limits.parts_at_once above 1
    if asked and step["stage"] in (REPAIR_GENERATOR, REPAIR_REVIEWER) and step["stage"] in spent_stages(root, attempt_id):  # the repair was not accepted: the first result stands, finish closes by it
        return {"next": {"verb": "finish", "stage": None}, "waiting_for": "agent",
                "recovery": f"повтор стадии {step['stage']} исчерпан: починка не принята; прогон закрывает finish по результату первого запуска (ничего не записано)"}
    if asked and step["stage"] in spent_stages(root, attempt_id) and (cause := spent_abandon(step["stage"])):  # the one retry was refused: submit again is no way on, the run is closed
        return {"next": {"verb": "finish", "stage": None}, "abandon": cause, "waiting_for": "agent",
                "recovery": f"повтор стадии {step['stage']} исчерпан, третьего вызова модели нет: закрой прогон командой next_command (finish --abandon {cause}) и выполни команду нового scan, которую она напечатает"}
    if asked and step["stage"] in spent_stages(root, attempt_id) and (command := abort_command(root, step["stage"])):  # the way out is the abort of the stage: ``next`` has no verb for it, ``next_command`` is the command itself
        return {"next": {"verb": None, "stage": None}, "waiting_for": "agent", "next_command": command,
                "recovery": f"повтор стадии {step['stage']} исчерпан, третьего вызова модели нет: закрой стадию без ответа командой next_command (submit --abort " + (spent_abort(step["stage"]) or "") + "), дальше следующий шаг назовёт status"}
    if asked and (stop := window_stop(root, state, attempt_id, step["stage"])):  # a review with its request the window does not hold: the question prepare asks, here
        return _window_exit(root, step["stage"], stop)
    verb = "submit" if asked or not pending or ("direct" in step and slot(root, step["stage"]).is_file()) else "prepare"
    model = asked is not None and "by_code" not in step  # a request of the code asks no model
    refused = _answer_refused(root, state, attempt_id, step["stage"]) if model else {}
    if ready:  # each part of the list whose answer was refused says so: its command carries the retry
        ready = [{**row, **({"answer_refused": True} if row["verb"] == "submit" and _answer_refused(root, state, attempt_id, row["stage"]) else {})} for row in ready]
    read: dict[str, Any] = {}
    if model and not refused and not slot(root, step["stage"]).is_file() and not _events(state, attempt_id, step["stage"], "MODEL_RESPONSE_RECEIVED"):  # a recorded answer stands without the slot: ``submit`` finishes it  # a new session holds no list of files: only ``prepare`` gives it
        if reviewer_stage(step["stage"]):  # its ``prepare`` takes the labels of the reviewer's session, which no command of the code writes: the files of the role stand here
            read = {"read": {"role_files": [str(path) for path in step_size.role_files(step["stage"].split(":", 1)[0], step_size.step_modes(root, step["stage"], attempt_id, state))]}}
        elif not ready:  # parts at once: a part with a request is in flight, and the subagent it is given to anew calls ``prepare`` itself
            verb = "prepare"  # the same request and slot, no retry spent
    return {"next": {"verb": verb, "stage": step["stage"]}, "waiting_for": "model" if model else "agent", **refused, **read,
            **({"budget": _budget(root, step, None, state)} if "bytes" in step or model else {}), **({} if "by_code" in step else {"answer_slot": str(slot(root, step["stage"]))}),
            **({"ready": ready} if ready else {})}


MERGE_MODEL_ID = "controller:context-marker-merge"


def merge_parts(root: Path) -> Mapping[str, Any]:
    """Publish the merged ``context-marker:baseline`` of a marker in parts; stop while any part answer is missing."""
    from tools.context_marker_merge import merge_marker_artifacts

    root = Path(root).resolve()
    state, attempt = _attempt(root)
    attempt_id = str(attempt["attempt_id"])
    receipts = _receipts(root, state, attempt_id)
    responses = _responses(state, attempt_id)
    stages = [part["stage"] for part in plan(root)["parts"]]  # the requirements step and the parts as the plan groups the receipts
    missing = [stage for stage in stages if stage not in responses]
    if missing:
        raise ValueError(f"CONTEXT_MARKER_PARTS_INCOMPLETE: нет ответов {missing}")
    answer = model_records.read_model_stage_artifact(root, attempt_id, stages[0], responses[stages[0]])["artifact"]
    parts = [model_records.read_model_stage_artifact(root, attempt_id, stage, responses[stage])["artifact"] for stage in stages[1:]]
    baseline = run_journal.frozen_baseline(root, attempt)
    inputs = [baseline["requirements"]["digest"], baseline["inventory_digest"], *(receipt["digest"] for receipt in receipts),
              *dict.fromkeys(responses[stage] for stage in stages)]  # an answer once: a part that found nothing answers what the requirements step did
    try:  # the merged marker is built and checked before its request is written — a refusal leaves no orphan request
        from tools.cases_import import run_marker_requirements

        derived = run_marker_requirements(root, attempt, answer)  # an import with documents
        merged = merge_marker_artifacts(answer, parts, derived)
        model_steps.check_merged_marker(root, attempt_id, inputs, merged)
    except ValueError as error:
        raise ValueError(f"CONTEXT_MARKER_MERGE_INVALID: {str(error).split('; fix: ')[0]}; fix: слияние — код, его повтор даст то же: "
                         "исправить можно только ответы частей — начните разметку заново (scan --new-run); запрос слияния не записан") from None
    model_steps.publish_code_step_request(root, attempt_id, "context-marker:baseline", model_id=MERGE_MODEL_ID,
                                          invocation_id=f"merge-{attempt_id[:12]}", input_digests=inputs)  # a merge cut here goes on
    published = dict(model_steps.publish_model_stage_artifact(root, attempt_id, "context-marker:baseline", merged))
    published["warning"] = None  # the merge is code, not a model answer — no STEP_OUTPUT_LARGE about it
    draft = write_draft(root, attempt_id)  # the gaps of the marker as questions, for the human's decision on the scope
    return {**published, **({"questions_draft": str(draft)} if draft else {})}
