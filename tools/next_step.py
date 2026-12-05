"""What comes next, in the answer of ``prepare`` and ``submit`` and in their refusal (v0.9, B4): the agent goes on from the answer it holds instead of asking
``status`` between the steps.  A call that recorded an answer says it as ``status`` does, by the same function — the comparison of the project with the
frozen inventory too, so a changed file is named no later than before.  A request just opened waits for the answer: ``submit`` of the same stage, nothing
read of the project.  Only reads."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Mapping

from tools import output_guard, stages
from tools.json_cli import spent_stages
from tools.model_steps import read_model_request
from tools.run_journal import closure_cache, derive_state

# what ``status`` says of the way on, as it says it
_KEYS = ("state", "waiting_for", "next", "next_command", "recovery", "abandon", "drift", "drift_check_error", "scan_command", "scan_incomplete", "scope_warning")
_RUN_WARNINGS = ("STAND_SKILLSRC_DRIFT:", "RUN_OF_OTHER_VERSION:", "RECEIPTS_UNREADABLE:")  # warnings of ``status`` that no answer of a step carries
NO_MODEL_NOTE = "без --model-id в отчёте у этого шага не будет модели; у следующих prepare называй --model-id <ID модели твоей сессии>"


def next_command(project: Path, run_root: Path, step: Mapping[str, Any], abandon: str | None = None) -> str | None:
    """The command of ``next`` to copy as it is: prepare and submit live in ``tools.api``, finish and report in ``tools.run_pipeline``."""
    from tools.run_scan import printed  # up the layers: run_scan takes this module at its top

    verb, stage = step.get("verb"), step.get("stage")
    if verb in ("prepare", "submit") and stage:
        return f"{printed(sys.executable)} -m tools.api {verb} --run-root {printed(run_root)} --stage {printed(stage)}"
    if verb in ("finish", "report"):
        return f"{printed(sys.executable)} -m tools.run_pipeline {verb} --project {printed(project)} --run {printed(run_root.name)}" + (f" --abandon {abandon}" if abandon and verb == "finish" else "")
    return None


def _as_status(run_root: Path) -> dict[str, Any]:
    """The next step as ``status`` says it; ``{}`` where that cannot be read — the answer of the step stands without it and the agent asks ``status``."""
    try:
        from tools.run_pipeline import status_result  # up the layers: the command ``status`` computes it

        project, root = output_guard.existing_run(run_root)
        with closure_cache():  # the closure of the command when it has one: what it read is not read and checked again
            found = status_result(project, root.name)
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
        found: dict[str, Any] = {"state": {"scope": "scope_pause", "plan": "generator"}.get(stage) or stages.answer_of(stage)[0], "waiting_for": "model", "next": step}
        if command := next_command(project, root, step):
            found["next_command"] = command
        if model_id is None and "request_digest" in result and read_model_request(root, attempt_id, stage, str(result["request_digest"])).get("model_id") is None:
            found["note"] = NO_MODEL_NOTE
    except Exception:  # as in ``_as_status``
        return dict(result)
    return _joined(result, found)


def of_refusal(run_root: Path, command: str, stage: str) -> str | None:
    """The command for a refusal of ``prepare`` or ``submit``, only where it is another step than the refused one: a refused answer is mended as its
    ``fix`` says (``status`` would repeat the refused command, without ``--transport-attempts 2``)."""
    found = _as_status(run_root)
    step = found.get("next") or {}
    return None if (step.get("verb"), step.get("stage")) == (command, stage) else found.get("next_command")
