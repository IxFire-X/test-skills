"""What comes next, in the answer of ``prepare`` and ``submit`` and in their refusal (v0.9, B4): the agent goes on from the answer it holds instead of asking
``status`` between the steps.  A call that recorded an answer says it as ``status`` does, by the same function — the comparison of the project with the
frozen inventory too, where the gates of the run close the attempt for good (mode B) and this answer is the last point to bring the files back;
a cases-only run is not compared in the answer of a step: its files of the context are caught by ``CONTEXT_DRIFTED``, ``status`` and ``finish`` name
the rest.  A request just opened waits for the answer: ``submit`` of the same stage, nothing read of the project.  Only reads."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Mapping, Sequence

from tools import run_store, stages, step_size
from tools.fixes import RETRY_SPENT, refused_answer
from tools.json_cli import jsonl_rows as json_rows
from tools.refusal_log import UNTOUCHED_RUN, spent_stages
from tools.model_steps import read_model_request
from tools.names import new_session
from tools.run_journal import closure_cache, derive_state

# what ``status`` says of the way on, as it says it
_KEYS = ("state", "waiting_for", "next", "next_command", "recovery", "abandon", "drift", "drift_check_error", "scan_command", "scan_incomplete", "scope_warning", "next_command_add", "carry_reason", "close_now", "repair_note", "repair_warnings", "ready", "differences_text", "step_line")
_RUN_WARNINGS = ("STAND_SKILLSRC_DRIFT:", "RUN_OF_OTHER_VERSION:", "RECEIPTS_UNREADABLE:")  # warnings of ``status`` that no answer of a step carries
NO_MODEL_NOTE = ("без --model-id в отчёте у этого шага не будет модели; не повторяй prepare ради --model-id: запрос от повторного prepare не меняется; "
                 "у следующих prepare называй --model-id <ID модели твоей сессии>")
MODEL_ID_ADVICE = "добавь --model-id с ID модели твоей сессии к prepare из next_command, в submit его не давай: без него у шага не будет модели в отчёте"
REVIEWER_ID_ADVICE = "добавь --model-id с ID модели той сессии, что делает ревью, к prepare из next_command, в submit его не давай: без него у шага не будет модели в отчёте"
_MODEL_STATES = tuple(stages.state_of(role) for role in stages.ROLES)  # the steps a model answers (what the table of the stages names); the plan and the scope pause take no model
SESSION_ADVICE = ("Эта сессия агента уже прочитала {size} КБ. Чтобы модель не теряла внимание, выполните /clear или откройте новую сессию "
                  "и напишите: {phrase} Свои особые просьбы к этому прогону допишите туда же: новая сессия их не видела.")


def session_phrase(run_id: str) -> str:
    """The words a new session is given to go on with *run_id*."""
    return new_session(f"Продолжай {run_id}")


_CODE_LABEL = re.compile(r"tc-generator-(B[1-9][0-9]*|rework-[1-9][0-9]*)|tc-to-autotest-r[1-9][0-9]*|autotest-review-self-r[1-9][0-9]*|openspec-[0-9a-f]{12}")  # the labels the code gives a step when the host names none, in the very form it writes them (a batch B<n>, a revision r<n>, twelve hex digits of the attempt)


def code_label(label: str) -> bool:
    """Whether *label* is one the code gave a step itself — never a label of the host that only begins like it (``tc-generator-main``)."""
    return _CODE_LABEL.fullmatch(label) is not None


def model_id_advice(found: Mapping[str, Any]) -> str | None:
    """The advice to add ``--model-id`` where ``next_command`` is a ``prepare`` of a step a model answers (not the plan, not a step of the code, not a step taken from an earlier run); the code never writes the id itself."""
    step = found.get("next") or {}
    if step.get("verb") != "prepare" or found.get("waiting_for") == "model" or "answer_slot" not in found or not found.get("next_command") or " --reuse-from " in found["next_command"] or step.get("stage") in ("plan", "scope") or found.get("state") not in _MODEL_STATES:
        return None
    return REVIEWER_ID_ADVICE if found["state"] in ("review", "automation_review") else MODEL_ID_ADVICE


def compares_project(run_root: Path) -> bool:
    """Whether the answer of a step compares the project with the baseline: only for an attempt of mode B (``materialize`` refuses a changed project
    for good).  A cases-only attempt is not stopped by it, so the inventory is not built; what cannot be read compares, as before."""
    try:
        return stages.stops_on_drift(derive_state(run_store.existing_run(run_root)[1])["attempts"][-1]["policy_profile"])
    except Exception:  # not readable: the stricter way
        return True


def _as_status(run_root: Path, compare: bool = True) -> dict[str, Any]:
    """The next step as ``status`` says it; ``{}`` where that cannot be read — the answer of the step stands without it and the agent asks ``status``.
    ``compare`` false: without the comparison of the project; true: where ``compares_project`` says so."""
    try:
        from tools.run_pipeline import status_result  # up the layers: the command ``status`` computes it

        project, root = run_store.existing_run(run_root)
        with closure_cache():  # the closure of the command when it has one: what it read is not read and checked again
            found = status_result(project, root.name, compare and compares_project(run_root))
    except Exception:  # whatever fails here, an answer that was recorded stays a success and a refusal stays itself
        return {}
    warnings = [row for row in found.get("warnings") or [] if str(row).startswith(_RUN_WARNINGS)]
    return {**{key: found[key] for key in _KEYS if key in found}, **({"run_warnings": warnings} if warnings else {})}


def drift_of(run_root: Path | None) -> dict[str, Any]:
    """The ``drift`` of ``status`` where the files changed since the scan stop the run — compared in every mode, unlike the step it answers beside; ``{}`` else."""
    if run_root is None:
        return {}
    try:
        from tools.run_pipeline import status_result  # up the layers: the command ``status`` computes it

        project, root = run_store.existing_run(run_root)
        with closure_cache():
            found = status_result(project, root.name)
    except Exception:  # noqa: BLE001  # whatever fails here, the refusal stays itself
        return {}
    return dict(found.get("drift") or {}) if found.get("state") == "drift" else {}


def _joined(result: Mapping[str, Any], found: Mapping[str, Any]) -> dict[str, Any]:
    return {**result, **{key: value for key, value in found.items() if key not in result}}  # a step that already says who it waits for keeps its word


def _measured(root: Path) -> dict[str, int]:
    """The input bytes of each measured step: the last row of ``step-sizes.jsonl`` per step is the one that stands."""
    sizes: dict[str, int] = {}
    for row in json_rows(root / step_size.RECORD):
        if isinstance(row, dict) and isinstance(row.get("bytes"), int) and isinstance(row.get("step"), str):
            sizes[row["step"]] = row["bytes"]
    return sizes


def _read_files(root: Path) -> dict[str, dict[str, int]]:
    """What each measured step read, file by file (``step_size.read_sizes``); a run of an earlier version has none."""
    return {row["step"]: row["read"] for row in json_rows(root / step_size.RECORD) if isinstance(row, dict) and isinstance(row.get("step"), str) and isinstance(row.get("read"), dict)}


def first_reads(rows: Sequence[tuple[str, str | None, int]], read: Mapping[str, Mapping[str, int]]) -> list[tuple[str, str | None, int]]:
    """*rows* of ``_session_rows`` with the bytes a session read for the first time: the inventory, the requirements and the role are the same files at every part, and an agent reads them once."""
    seen: dict[str, set[tuple[str, int]]] = {}
    fresh = []
    for stage, label, size in rows:
        files, before = set(read.get(stage, {}).items()), seen.setdefault(str(label), set())
        fresh.append((stage, label, size if label is None else size - sum(count for _name, count in files & before)))
        before |= files
    return fresh


def _is_review(stage: str) -> bool:
    return stage.partition(":")[0] in step_size.REVIEW_ANSWER_BYTES


def held_total(rows: Sequence[tuple[str, str | None, int]], answered: Sequence[str], limit: int) -> int | None:
    """The sum of the session to say at this answer: that of the step answered last, or of a step before the reviews answered since — before a review the advice is held, a review is read in a context of its own, and
    it is said at the next answer with a step of a model after it.  *rows*: ``(stage, label, input bytes)`` of the session of the agent in the journal's order; *answered*: every answered step in that order."""
    crossed = {stage: step_size.session_crossed(rows[:at + 1], limit) for at, (stage, _label, _size) in enumerate(rows)}
    for stage in reversed(answered):
        if (total := crossed.get(stage)) is not None:
            return total
        if not _is_review(stage):
            return None
    return None


def _session_rows(root: Path, state: Mapping[str, Any], attempt_id: str, sizes: Mapping[str, int]) -> tuple[list[tuple[str, str | None, int]], list[str]]:
    """``(rows, answered)``: ``(stage, label of the session, input bytes)`` of the answered model steps of the session of the agent in the order of the journal, and every answered step of the attempt in that order.
    The label is None for a step the host named no session (the code's own label stands in its place) and for a step answered from another run (no model read it here).  A review whose label occurs in no other
    role is the session of an independent reviewer: it is not in the sum of the session of the agent."""
    events = [row for row in state["events"] if row.get("attempt_id") == attempt_id]
    answered = [str(row["stage_instance_id"]) for row in events if row["event_type"] == "MODEL_RESPONSE_RECEIVED" and row.get("stage_instance_id") in sizes]

    def label_of(stage: str) -> str | None:
        asked = [row for row in events if row["event_type"] == "MODEL_REQUESTED" and row.get("stage_instance_id") == stage]
        request = read_model_request(root, attempt_id, stage, str(asked[-1]["artifact_digest"])) if asked else {}
        label = request.get("invocation_id")
        own = not isinstance(label, str) or label == stage.replace(":", "-") or code_label(label) or "reuse" in request
        return None if own else str(label)

    labels = {stage: label_of(stage) for stage in answered}
    others = {label for stage, label in labels.items() if label is not None and not _is_review(stage)}  # the labels of the session of the agent: the steps of the other roles
    alone = {stage for stage in answered if _is_review(stage) and labels[stage] not in others}  # a review whose label no other role has: the session of an independent reviewer, not of the agent
    return [(stage, labels[stage], sizes[stage]) for stage in answered if stage not in alone], answered


def session_advice(run_root: Path, found: Mapping[str, Any]) -> str | None:
    """The sentence for the human when the answered steps of one session (the label ``--invocation-id`` of ``prepare`` names) have taken the sum of their input over a multiple of
    ``step_size.SESSION_ADVICE_BYTES`` — once for each multiple, at the answer that crosses it, and only where a model step comes next that is no review: before a review it is held (``held_total``).  A step
    with no label of the host is no one's session, and the package keeps silent; ``status`` does not say it (it is read again at every ask)."""
    step = found.get("next") or {}
    if step.get("verb") != "prepare" or found.get("state") not in _MODEL_STATES or step.get("stage") in ("plan", "scope") or _is_review(str(step.get("stage"))) or " --reuse-from " in str(found.get("next_command")):
        return None
    try:
        project, root = run_store.existing_run(run_root)
        sizes = _measured(root)
        if sum(sizes.values()) < step_size.SESSION_ADVICE_BYTES:  # no session can have read more than all the steps together: the journal is not opened below the number
            return None
        with closure_cache():  # the journal is read once for the answer, as ``_as_status`` does
            state = derive_state(root)
            rows, answered = _session_rows(root, state, str(state["attempts"][-1]["attempt_id"]), sizes)
        total = held_total(first_reads(rows, _read_files(root)), answered, step_size.SESSION_ADVICE_BYTES)
    except (OSError, ValueError, KeyError, IndexError, TypeError):  # an advice is never a reason to refuse an answer that was recorded
        return None
    return None if total is None else SESSION_ADVICE.format(size=total // 1000, phrase=session_phrase(root.name))


def after_submit(run_root: Path, result: Mapping[str, Any], advise: bool = True) -> dict[str, Any]:
    """*advise* False: the call answered nothing new (a repeat, a reuse) — the advice of a session is said by the call that took the answer."""
    found = _as_status(run_root)
    advice = session_advice(run_root, found) if advise and not result.get("answered") else None  # a repeat of a submit answered nothing new: the call that took the answer said it
    return _joined(result, {**found, **({"session_advice": advice} if advice else {})})


def after_prepare(run_root: Path, stage: str, result: Mapping[str, Any], model_id: str | None) -> dict[str, Any]:
    """A call that waits for an answer in its slot is followed by ``submit`` of its stage; one that answered the stage itself (a reuse, the code, a
    repeat) says what ``status`` says.  ``note``: the request was opened without ``--model-id``."""
    if "answer_slot" not in result or result.get("answered") or result.get("stop") is False:  # a step that has no stop in force (scope) is followed by what ``status`` says
        return after_submit(run_root, result, advise=False)
    try:
        project, root = run_store.existing_run(run_root)
        journal = derive_state(root)
        attempt_id = str(journal["attempts"][-1]["attempt_id"])
        if stage in spent_stages(root, attempt_id):  # the one retry was refused: ``status`` names the way out
            return after_submit(run_root, result, advise=False)
        step = {"verb": "submit", "stage": stage}
        if stage == "plan" and (said := _as_status(run_root, False)).get("state") == "scope_pause":  # a pause of the scope: ``status`` names the step, the answer does not make one up
            return {**result, **said}
        found: dict[str, Any] = {"state": stages.state_of(stage), "waiting_for": "model", "next": step}
        from tools.run_facts import step_line_of  # up the layers

        if line := step_line_of(root, journal["attempts"][-1].get("policy_profile"), found["state"], stage, journal):
            found["step_line"] = line
        from tools.run_status import next_command  # up the layers

        if command := next_command(project, root, step):
            found["next_command"] = command
        if model_id is None and "request_digest" in result and read_model_request(root, attempt_id, stage, str(result["request_digest"])).get("model_id") is None:
            found["note"] = NO_MODEL_NOTE
    except Exception:  # as in ``_as_status``
        return dict(result)
    return _joined(result, found)


# what a refused call needs beside its command: a command run as it is would be refused again
RETRY_ADD = "сначала исправь ответ в answer_slot по fix, потом выполни next"
REVIEW_RETRY_ADD = "сначала сессия ревьюера исправляет ответ в answer_slot по fix, потом выполни next"
REVIEW_LABEL_ADD = "допиши к next --fresh-context yes|no, --invocation-id сессии ревьюера (не генератора и не прежнего ревью) и --model-id её модели"


def _refused_model_answer(command: str, code: str | None, fix: str | None) -> bool:
    """A refused answer of a model with its one retry left: the same stage once more."""
    return command == "submit" and refused_answer(code, fix) and not str(fix or "").startswith(RETRY_SPENT)


def review_add(next_command: str) -> str | None:
    """The flags a ``prepare`` of a review takes beside the printed line: the label of the reviewer's session and whether it is fresh are the host's own
    statement, the code writes neither."""
    words = next_command.split(" -m tools.api ", 1)[-1]
    return REVIEW_LABEL_ADD if words.startswith("prepare ") and "reviewer:" in words.rsplit("--stage", 1)[-1] else None


def refusal_add(command: str, stage: str, code: str | None, fix: str | None, next_command: str) -> str | None:
    """The words beside the ``next`` of a refusal, where the command alone does not get through."""
    if _refused_model_answer(command, code, fix):
        return REVIEW_RETRY_ADD if _is_review(stage) else RETRY_ADD
    return review_add(next_command)


def step_command(run_root: Path, verb: str, stage: str | None) -> str | None:
    """The line of the step *verb* of *stage*; None where it cannot be printed or the run is not found."""
    try:
        project, root = run_store.existing_run(run_root)
        from tools.run_status import next_command  # up the layers

        return next_command(project, root, {"verb": verb, "stage": stage})
    except Exception:  # noqa: BLE001  # as in ``_as_status``: the refusal stays itself
        return None


def of_refusal(run_root: Path, command: str, stage: str, code: str | None = None, fix: str | None = None) -> str | None:
    """The command for a refusal of ``prepare`` or ``submit``: a refused answer with its retry left — the same stage with ``--transport-attempts 2``
    (mended first, as ``fix`` says); a review asked without its label, a part open under another one — its ``prepare``; else the step ``status`` names, only where it is another one
    than the refused (repeating a refused call as it is leads nowhere)."""
    if code in UNTOUCHED_RUN:  # ``status`` would meet the same run: a second wait for a busy lock, to say nothing
        return None
    if _refused_model_answer(command, code, fix):
        found_retry = step_command(run_root, "submit", stage)
        return found_retry and found_retry + " --transport-attempts 2"
    if code == "REVIEW_INVOCATION_REQUIRED":
        return step_command(run_root, command, stage)
    if code == "STAGE_CLAIMED":  # the part is open under another label: with no label its ``prepare`` gives the same request and slot, while ``status`` may name a ``submit`` no answer is written for
        return step_command(run_root, "prepare", stage)

    def other(compare: bool) -> str | None:
        found = _as_status(run_root, compare)
        if code == "RUN_LEFT":  # nothing goes on in a left run: the one command is the scan that starts anew
            return found.get("scan_command")
        step = found.get("next") or {}
        return None if (step.get("verb"), step.get("stage")) == (command, stage) else found.get("next_command")

    found = other(False)  # the project is compared only where there is a command to name: a changed file takes it away, it never gives one
    return found and (other(True) if compares_project(run_root) else found)
