"""The stages of a run and the one rule that names the next step from the facts of ``status`` (V1).

Pure: a dict of facts in, a dict out — no read, no write, no flag; the one path is the name of the slot of an answer (:func:`slot`).  The answer is a hint: nothing here runs a step."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence

from tools.names import PROFILE_CASES_ONLY

STAGES = ("scan", "marker", "scope_pause", "generator", "review", "automation", "automation_review", "materialize", "human_run",
          "closure", "done", "drift", "left", "check", "unknown")
ROLES = ("context-marker", "tc-generator", "tc-reviewer", "tc-to-autotest", "autotest-reviewer")
# The verb is the command of the step by its one name (flags and paths are gone): ``prepare`` and ``submit`` for every stage that asks a model.
VERBS = ("scan", "prepare", "submit", "materialize", "ingest", "finish", "report", None)
_ROLE_OF_STATE = {"marker": "context-marker", "generator": "tc-generator", "review": "tc-reviewer", "automation": "tc-to-autotest",
                  "automation_review": "autotest-reviewer", "check": "check"}  # ``check``: the step of ``scan --check``, no role of its own
_STATE_OF_ROLE = {role: state for state, role in _ROLE_OF_STATE.items()}

# the next step the facts of a run name (``tools.run_facts``): (state, verb); None — the attempt is closed
SCAN = ("scan", "scan")
MARKER = ("marker", "prepare")
CHECK = ("check", "prepare")
GENERATOR = ("generator", "prepare")
REVIEW = ("review", "prepare")
REVIEW_ANSWER = ("review", "submit")
AUTOMATION = ("automation", "prepare")
AUTOMATION_REVIEW = ("automation_review", "prepare")
MATERIALIZE = ("materialize", "materialize")
HUMAN_RUN = ("human_run", "ingest")
CLOSURE = ("closure", "finish")
DRIFT = ("drift", "scan")
UNKNOWN = ("unknown", None)


# the steps a person is told (В14): of a run with the automation; a run of cases only has the first three and the last
_STEPS = ("разбираем требования", "пишем кейсы", "проверяем кейсы", "пишем автотесты", "проверяем автотесты", "запускаем тесты", "собираем результат")
_STEP_OF_STATE = {"marker": 0, "scope_pause": 0, "generator": 1, "review": 2, "automation": 3, "automation_review": 4, "materialize": 5, "human_run": 5, "closure": 6}
BREAK_SECONDS = 3600  # a longer silence of a journal is a break, not work: a step of a model over an hour is rare (p95 — 19 minutes)


def step_line(full: bool, state: str, stage: object = None, part: tuple[int, int] | None = None) -> str | None:
    """«Шаг N из M: …» of a run that waits at ``stage`` in ``state``; ``full``: the run has the automation; ``part``: which of the parts of the cases; None where the
    state is no step (done, left, a drift, a check)."""
    index = _STEP_OF_STATE.get(state)
    if stage == "plan":
        index = 0
    elif str(stage or "").startswith("tc-generator:rework"):  # the rework is a part of the check of the cases
        index = 2
    if index is not None and not full:
        index = 3 if index == 6 else index if index < 3 else None
    if index is None:
        return None
    names = _STEPS if full else (*_STEPS[:3], _STEPS[-1])
    return f"Шаг {index + 1} из {len(names)}: {names[index]}" + (f", пачка {part[0]} из {part[1]}" if part and part[1] > 1 else "") + "."


def breaks(moments: Sequence[float]) -> list[tuple[float, float]]:
    """``(from, to)`` of the silences over ``BREAK_SECONDS`` between the moments of a journal, in their order."""
    return [(first, last) for first, last in zip(moments, moments[1:]) if last - first > BREAK_SECONDS]


def working_seconds(moments: Sequence[float]) -> float:
    """The time from the first moment to the last without the breaks."""
    return moments[-1] - moments[0] - sum(last - first for first, last in breaks(moments)) if moments else 0.0


def answer_of(stage_instance_id: str) -> tuple[str, str | None]:
    """The step of a request of the model that waits for its answer: the state of its role and ``submit``; a role the table does not
    know is ``UNKNOWN``."""
    state = _STATE_OF_ROLE.get(str(stage_instance_id).split(":", 1)[0])
    return (state, "submit") if state else UNKNOWN


def state_of(stage_instance_id: str) -> str:
    """The state of a run that waits at a step of ``prepare`` — a request of the model, the plan of the batches or the pause of the human."""
    return {"scope": "scope_pause", "plan": "generator"}.get(stage_instance_id) or answer_of(stage_instance_id)[0]


# one fixed text for each cause of a way out — the state alone does not say which; a changed file of the project comes first (it also
# breaks the evidence the status reads back)
_RECOVERY = {
    "files": "файлы проекта изменились после scan: верните их — тогда прогон продолжится; пока они изменены, первый materialize закроет прогон, а ingest после materialize откажет; или начните новый прогон тем же scan с --new-run (drift.command)",
    "files_cases": "файлы проекта изменились после scan: верните их — тогда прогон продолжится; или начните новый прогон тем же scan с --new-run (drift.command)",  # a cases-only run: no materialize
    "rules": "пакет обновился, правила стали строже, начните новый прогон тем же scan с --new-run (drift.command)",
    "rules_repair": "пакет обновился, правила стали строже: починка не начнётся; закройте прогон по первому запуску командой finish (он закроет его как не "
                    "принятый); новый прогон — после закрытия",
    "files_repair": "файлы проекта изменились после scan: починка не начнётся — тесты правились бы по старому снимку; закройте прогон по первому запуску командой finish (он закроет его как не принятый); новый прогон — после закрытия",
    "files_repair_tests": "файлы тестов или проекта изменили после запуска ({files}): починка не начнётся — тесты правились бы поверх правки человека; закройте прогон по первому запуску командой finish (он закроет его как не принятый, правка в файлах останется как есть)",
    "run": "файлы прогона не прошли проверку (evidence_errors): они повреждены или изменились; продолжать нельзя — начните новый прогон тем же scan с --new-run",
    "unknown": "стадия не распознана: ничего не выполняй, покажи человеку этот вывод status",
}


RULES_UPDATED = "пакет обновился, правила стали строже"  # the drift of a run another version of the package froze: never «you changed files»


def _of_other_rules(facts: Mapping[str, Any]) -> bool:
    return bool((facts.get("drift") or {}).get("rules_changed"))


_STOPPING_FILES = ("CONTEXT_DRIFTED", "IMPORT_CSV_CHANGED")  # of a cases-only run: the files every step of it reads again


def stops_on_drift(policy_profile: object) -> bool:
    """The one rule of a project that changed after ``scan``: the files of mode B stop the run (``materialize`` closes it); a cases-only run goes on by the
    snapshot, the change is a note (but a file of its context or the CSV of an import stops it: ``prepare`` refuses, so ``status`` says so).  What cannot be read stops, the stricter way."""
    return str(policy_profile) != PROFILE_CASES_ONLY


def _circle_runs(facts: Mapping[str, Any], step: Any) -> bool:
    """Whether the repair circle is going on: a repair was offered (its input is published) and the run is not closed (the caller has dealt with a closed one) — at whatever step of it: a
    ``prepare`` or a ``submit`` of the repairer or of the reviewer, the closing, the drift a repeated ``ingest`` recorded.  A step that is not known, and a run whose files cannot be verified,
    are no circle's business."""
    return bool(facts.get("repair_circle")) and tuple(step) != UNKNOWN and facts.get("stop_reason") != "EVIDENCE_UNVERIFIED"


def next_action(facts: Mapping[str, Any]) -> dict[str, Any]:
    """``{state, waiting_for, next: {verb, stage}}`` (+ ``recovery`` for a way out) of the facts of a run.

    A left run and a closed run (``next_step`` is None) win over a drift of the project: the project may change after them."""
    step = facts.get("next_step")
    recovery = None
    if facts.get("attempt_id") is None:
        state, verb = SCAN
    elif facts.get("left"):
        state, verb = "left", "scan"
    elif step is None:
        state, verb = "done", "report"
    elif _circle_runs(facts, step) and (facts.get("repair_files") or (facts.get("drift") and stops_on_drift(facts.get("policy_profile")))):  # the result is recorded and a repair was offered: the way out is the closing
        state, verb = "closure", "finish"  # the project that changed since, a test file that a person edited, the drift an ingest asked again found: the closing, never a new scan that would end the run
        files = list(facts.get("repair_files") or ())
        recovery = (_RECOVERY["files_repair_tests"].format(files=", ".join(files[:3]) + (f" и ещё {len(files) - 3}" if len(files) > 3 else "")) if files else _RECOVERY["files_repair"])
        if _of_other_rules(facts) and (not files or files == [RULES_UPDATED]):
            recovery = _RECOVERY["rules_repair"]
    elif facts.get("stop_reason") == "EVIDENCE_UNVERIFIED" or (facts.get("drift") and (stops_on_drift(facts.get("policy_profile")) or facts["drift"].get("code") in _STOPPING_FILES)) or tuple(step) == DRIFT:
        state, verb = "drift", "scan"
        recovery = _RECOVERY[("rules" if _of_other_rules(facts) else "files" if stops_on_drift(facts.get("policy_profile")) else "files_cases") if facts.get("drift") else "run"]
    elif facts.get("scan_cut"):
        state, verb = SCAN
    elif facts.get("scope_pause") and facts.get("after_marker"):
        state, verb = "scope_pause", "submit" if facts.get("scope_answer") else "prepare"
    elif tuple(step) == UNKNOWN:
        state, verb, recovery = "unknown", None, _RECOVERY["unknown"]
    else:
        state, verb = step
    # drift and unknown wait for the human: to bring the files back or to start anew is his decision, never the agent's
    waiting = ("model" if verb == "submit" and state != "scope_pause" else
               "human" if state in ("human_run", "drift", "unknown") or (state == "closure" and recovery) or (state == "scope_pause" and not facts.get("scope_answer")) else "agent")
    return {"state": state, "waiting_for": waiting, "next": {"verb": verb, "stage": "scope" if state == "scope_pause" else _ROLE_OF_STATE.get(state)},
            **({"recovery": recovery} if recovery else {})}


MODEL_ID_ADVICE = "добавь --model-id с ID модели твоей сессии к prepare из next_command, в submit его не давай: без него у шага не будет модели в отчёте"
REVIEWER_ID_ADVICE = "добавь --model-id с ID модели той сессии, что делает ревью, к prepare из next_command, в submit его не давай: без него у шага не будет модели в отчёте"
_MODEL_STATES = tuple(state_of(role) for role in ROLES)  # the steps a model answers (what the table of the stages names); the plan and the scope pause take no model


def model_id_advice(found: Mapping[str, Any]) -> str | None:
    """The advice to add ``--model-id`` where ``next_command`` is a ``prepare`` of a step a model answers (not the plan, not a step of the code, not a step taken from an earlier run); the code never writes the id itself."""
    step = found.get("next") or {}
    if step.get("verb") != "prepare" or found.get("waiting_for") == "model" or "answer_slot" not in found or not found.get("next_command") or " --reuse-from " in found["next_command"] or step.get("stage") in ("plan", "scope") or found.get("state") not in _MODEL_STATES:
        return None
    return REVIEWER_ID_ADVICE if found["state"] in ("review", "automation_review") else MODEL_ID_ADVICE


SLOT_DIR = "incoming"


def slot(root: Path, stage: str) -> Path:
    """Where the agent puts the answer of ``stage``: built here from the id of a stage the table knows, never taken from the agent."""
    return Path(root) / SLOT_DIR / (stage.replace(":", "-") + ".json")


MODEL_STATES = _MODEL_STATES  # the public name: the advice of a new session (``next_step``) asks the same states
