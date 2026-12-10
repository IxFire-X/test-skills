"""What comes next, in the answer of ``prepare`` and ``submit`` and in their refusal (v0.9, B4): the agent goes on from the answer it holds instead of asking
``status`` between the steps.  A call that recorded an answer says it as ``status`` does, by the same function — the comparison of the project with the
frozen inventory too, where the gates of the run close the attempt for good (mode B) and this answer is the last point to bring the files back;
a cases-only run is not compared in the answer of a step: its files of the context are caught by ``CONTEXT_DRIFTED``, ``status`` and ``finish`` name
the rest.  A request just opened waits for the answer: ``submit`` of the same stage, nothing read of the project.  Only reads."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from tools import output_guard, stages
from tools.json_cli import UNTOUCHED_RUN, spent_stages
from tools.model_steps import read_model_request
from tools.run_journal import closure_cache, derive_state

# what ``status`` says of the way on, as it says it
_KEYS = ("state", "waiting_for", "next", "next_command", "recovery", "abandon", "drift", "drift_check_error", "scan_command", "scan_incomplete", "scope_warning", "next_command_add", "carry_reason")
_RUN_WARNINGS = ("STAND_SKILLSRC_DRIFT:", "RUN_OF_OTHER_VERSION:", "RECEIPTS_UNREADABLE:")  # warnings of ``status`` that no answer of a step carries
NO_MODEL_NOTE = ("без --model-id в отчёте у этого шага не будет модели; не повторяй prepare ради --model-id: запрос от повторного prepare не меняется; "
                 "у следующих prepare называй --model-id <ID модели твоей сессии>")
MODEL_ID_ADVICE = "добавь --model-id с ID модели твоей сессии к prepare из next_command, в submit его не давай: без него у шага не будет модели в отчёте"
REVIEWER_ID_ADVICE = "добавь --model-id с ID модели той сессии, что делает ревью, к prepare из next_command, в submit его не давай: без него у шага не будет модели в отчёте"
_MODEL_STATES = ("marker", "generator", "review", "automation", "automation_review")  # the steps a model answers; the plan and the scope pause take no model


def model_id_advice(found: Mapping[str, Any]) -> str | None:
    """The advice to add ``--model-id`` where ``next_command`` is a ``prepare`` of a step a model answers (not the plan, not a step of the code, not a step taken from an earlier run); the code never writes the id itself."""
    step = found.get("next") or {}
    if step.get("verb") != "prepare" or "answer_slot" not in found or not found.get("next_command") or " --reuse-from " in found["next_command"] or step.get("stage") in ("plan", "scope") or found.get("state") not in _MODEL_STATES:
        return None
    return REVIEWER_ID_ADVICE if found["state"] in ("review", "automation_review") else MODEL_ID_ADVICE


def compares_project(run_root: Path) -> bool:
    """Whether the answer of a step compares the project with the baseline: only for an attempt of mode B (``materialize`` refuses a changed project
    for good).  A cases-only attempt is not stopped by it, so the inventory is not built; what cannot be read compares, as before."""
    try:
        return stages.stops_on_drift(derive_state(output_guard.existing_run(run_root)[1])["attempts"][-1]["policy_profile"])
    except Exception:  # not readable: the stricter way
        return True


def _as_status(run_root: Path, compare: bool = True) -> dict[str, Any]:
    """The next step as ``status`` says it; ``{}`` where that cannot be read — the answer of the step stands without it and the agent asks ``status``.
    ``compare`` false: without the comparison of the project; true: where ``compares_project`` says so."""
    try:
        from tools.run_pipeline import status_result  # up the layers: the command ``status`` computes it

        project, root = output_guard.existing_run(run_root)
        with closure_cache():  # the closure of the command when it has one: what it read is not read and checked again
            found = status_result(project, root.name, compare and compares_project(run_root))
    except Exception:  # whatever fails here, an answer that was recorded stays a success and a refusal stays itself
        return {}
    warnings = [row for row in found.get("warnings") or [] if str(row).startswith(_RUN_WARNINGS)]
    return {**{key: found[key] for key in _KEYS if key in found}, **({"run_warnings": warnings} if warnings else {})}


def _joined(result: Mapping[str, Any], found: Mapping[str, Any]) -> dict[str, Any]:
    return {**result, **{key: value for key, value in found.items() if key not in result}}  # a step that already says who it waits for keeps its word


def after_submit(run_root: Path, result: Mapping[str, Any]) -> dict[str, Any]:
    return _joined(result, _as_status(run_root))


def after_prepare(run_root: Path, stage: str, result: Mapping[str, Any], model_id: str | None) -> dict[str, Any]:
    """A call that waits for an answer in its slot is followed by ``submit`` of its stage; one that answered the stage itself (a reuse, the code, a
    repeat) says what ``status`` says.  ``note``: the request was opened without ``--model-id``."""
    if "answer_slot" not in result or result.get("answered"):
        return after_submit(run_root, result)
    try:
        project, root = output_guard.existing_run(run_root)
        attempt_id = str(derive_state(root)["attempts"][-1]["attempt_id"])
        if stage in spent_stages(root, attempt_id):  # the one retry was refused: ``status`` names the way out
            return after_submit(run_root, result)
        step = {"verb": "submit", "stage": stage}
        if stage == "plan" and (said := _as_status(run_root, False)).get("state") == "scope_pause":  # a pause of the scope: ``status`` names the step, the answer does not make one up
            return {**result, **said}
        found: dict[str, Any] = {"state": stages.state_of(stage), "waiting_for": "model", "next": step}
        from tools.run_scan import next_command  # up the layers

        if command := next_command(project, root, step):
            found["next_command"] = command
        if model_id is None and "request_digest" in result and read_model_request(root, attempt_id, stage, str(result["request_digest"])).get("model_id") is None:
            found["note"] = NO_MODEL_NOTE
    except Exception:  # as in ``_as_status``
        return dict(result)
    return _joined(result, found)


def of_refusal(run_root: Path, command: str, stage: str, code: str | None = None) -> str | None:
    """The command for a refusal of ``prepare`` or ``submit``, only where it is another step than the refused one: a refused answer is mended as its
    ``fix`` says (``status`` would repeat the refused command, without ``--transport-attempts 2``)."""
    if code in UNTOUCHED_RUN:  # ``status`` would meet the same run: a second wait for a busy lock, to say nothing
        return None

    def other(compare: bool) -> str | None:
        found = _as_status(run_root, compare)
        step = found.get("next") or {}
        return None if (step.get("verb"), step.get("stage")) == (command, stage) else found.get("next_command")

    found = other(False)  # the project is compared only where there is a command to name: a changed file takes it away, it never gives one
    return found and (other(True) if compares_project(run_root) else found)
