"""V6, part B: a test written from the description of a defect (mode B only).

The description is a file of the project that ``scan --defect`` names, or the text of the chat that the agent writes with its file tool at the one place :func:`slot` gives.  The scan reads it by the
rules of a document, pins its sha256 in the manifest and keeps a copy in the run: the requirements of the run are of that copy alone, one requirement and one case.  The words the person reads of the
result are code's (:func:`verdict_lines`); nothing here runs a test."""
from __future__ import annotations

import hashlib
import os
import re
import stat
from pathlib import Path
from typing import Any, Mapping, Sequence

from tools import confined_output, quarantine, repair_circle, run_store
from tools.confined_output import OutputConfinementError, is_reparse
from tools.context_marker_merge import requirements_of
from tools.accepted_set import read_effective_canonical  # the accepted case
from tools.failure_triage import fact, recorded_sides, words
from tools.model_records import read_model_stage_artifact
from tools.names import DEFECT_COPY, DEFECT_SLOT
from tools.secret_rules import shown_words
from tools.names import one_line
from tools.requirement_lines import mark_place
from tools.run_journal import derive_state, is_left
from tools.run_scan import input_files, project_not_found
from tools.command_text import HostStop
from tools.scope_pause import question_row, unset_ids
from tools.secret_rules import secret_rule, token_signature_rule

MAX_BYTES = 32 * 1024
SAID_CHARS = 300  # a text of the description in a line for the person
_NOT_SAID, _ASK = "в описании не сказано, как должно быть", "что должно происходить?"
_NOW = re.compile(r"[*_ ]*(?:SREQ-\d+ ?:? ?)?(?:сейчас|фактически)(?!\w)[ *_]*[—–:-]*[ *_]*", re.IGNORECASE)  # over a line with its blanks folded
_PLACE = re.compile(r"\((?=[^()]*(?:\.md|:\d))[^()]*\)$")  # the place at the end of a warning: (defect.md:3)

REPRODUCED = "Воспроизведён: тест упал на проверке{message}.{who} После исправления запустите ту же команду: прошёл — исправлено."
NOT_REPRODUCED = "Не воспроизведён: тест прошёл. Это не значит, что дефекта нет — проверьте шаги и данные в описании."
NOT_CHECKED = "Не проверено: проверка в тесте не выполнялась, о дефекте это ничего не говорит."
NOT_RUN = "Не проверено: результата теста нет, о дефекте это ничего не говорит."
BY_TRIAGE = "Воспроизведён: тест упал, разбор падений винит приложение{message}. После исправления запустите ту же команду: прошёл — исправлено."
BEFORE_CHECK = "Не проверено: тест упал ещё на подготовке данных и к проверке по описанию не дошёл{message}. Разбор падений винит приложение — это другая ошибка, разберите её отдельно."
EXCEPTION = "Не проверено: проверка не выполнялась, приложение бросило исключение. Если в описании эта же ошибка — дефект повторён."
SKIPPED = "Не проверено: тесты прошли не все, часть пропущена, о дефекте это ничего не говорит."
FLAKY = "Не проверено: тест упал и прошёл на повторе, о дефекте это ничего не говорит."
BY_HAND = "Не проверено: проверка по описанию осталась ручной."
OF_THE_STAND = "Не проверено: разбор падений винит стенд, о дефекте это ничего не говорит."
UNCLEAR = "Не проверено: разбор падений не смог определить, кто виноват, о дефекте это ничего не говорит."
NO_ANSWER = "Не проверено: стенд не ответил, о дефекте это ничего не говорит."
OF_THE_TEST = "Не проверено: разбор падений относит падение к самому тесту, о дефекте это ничего не говорит."


def _sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def slot(project: Path) -> Path:
    """``<project>/.pilot-runs/init/defect.md``, the place of a description taken from the chat (``defect-2.md`` and on while an open run holds it): the folders are made without a link
    on the way, the name is free or a regular file."""
    project = Path(project).resolve()
    if missing := project_not_found(project):
        raise missing
    if (unsafe := run_store.run_root_problem(project)) is not None:
        raise HostStop("RUN_ROOT_UNSAFE", unsafe[0], unsafe[1])
    held = {_held(run) for run in run_store.run_roots(project)}
    named, number = DEFECT_SLOT, 1
    while named in held:
        number += 1
        named = DEFECT_SLOT.replace(".md", f"-{number}.md")
    target = project / named
    refused = HostStop("DEFECT_SLOT_UNSAFE", f"место описания дефекта {named} занято ссылкой, junction или не файлом: пакет туда не пишет")
    try:
        confined_output.ensure_project_child_directory(project, project / ".pilot-runs")
        if not os.path.lexists(target.parent):
            confined_output.create_confined_directory_exclusive(project, project / ".pilot-runs", target.parent)
        if any(is_reparse(folder) or not folder.is_dir() for folder in (target.parent.parent, target.parent)):
            raise refused
        if os.path.lexists(target) and (is_reparse(target) or not stat.S_ISREG(os.lstat(target).st_mode)):
            raise refused
    except (OSError, OutputConfinementError):
        raise refused from None
    return target


def _held(run: Path) -> str | None:
    """The description an open run of a defect is pinned to: another text there would be its drift, and its result would not be taken."""
    try:
        request = run_store.read_run(run)["manifest"].get("scan_request") or {}
    except (OSError, KeyError, TypeError, ValueError):
        return None
    if not (named := request.get("defect")):
        return None
    try:
        state = derive_state(run)
        over = bool(state["attempts"]) and (state["attempts"][-1]["state"] == "TERMINAL" or is_left(state["events"], str(state["attempts"][-1]["attempt_id"])))
    except (OSError, KeyError, TypeError, ValueError):
        return str(named)
    return None if over else str(named)


def read(project: Path, raw: str) -> tuple[str, bytes]:
    """The description ``--defect`` names, as ``(path from the root, bytes)``: a file inside the project with no link on the way, ≤32 KiB of UTF-8 that is not blank and holds no secret."""
    [(rel, data)] = input_files(Path(project).resolve(), [raw], "--defect")
    if len(data) > MAX_BYTES:
        raise HostStop("DEFECT_FILE_TOO_LARGE", f"{rel}: описание дефекта больше {MAX_BYTES // 1024} КБ ({len(data) // 1024} КБ)")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HostStop("DEFECT_FILE_UNREADABLE", f"{rel}: описание дефекта — не текст в UTF-8") from None
    if not text.strip():
        raise HostStop("DEFECT_FILE_UNREADABLE", f"{rel}: описание дефекта пустое")
    found = secret_rule(Path(rel), data, rel)
    if (rule := found[0] if found else token_signature_rule(data, headers=True)) is not None:  # the description goes to the model: a header of an authorization too
        raise HostStop("DEFECT_FILE_SECRET", f"{rel}: в описании дефекта есть то, что пакет читает как секрет (правило {rule}): значение не повторяется")
    return rel, data


def keep(project: Path, run_root: Path, data: bytes) -> None:
    """The copy of the description in the run, which the steps read; a copy already there stays."""
    target = run_root / DEFECT_COPY
    if confined_output.read_confined_bytes(project, run_root, target) is None:
        confined_output.atomic_write_confined_bytes_at_root(project, run_root, target, data)


def drift_of(project: Path, request: Mapping[str, Any]) -> str | None:
    """The path of the description where it is not the bytes ``scan`` pinned (changed, gone, a link now), else None."""
    rel = str(request["defect"])
    try:
        [(_rel, data)] = input_files(Path(project).resolve(), [rel], "--defect")
    except (HostStop, OSError):
        return rel
    return None if _sha(data) == request.get("defect_sha256") else rel


# --- the answers of the models -----------------------------------------------------------------------------------------------------------

def _whole(text: Any) -> str:
    return " ".join(str(text or "").split()).rstrip(". ")


def _now_of(marker: Mapping[str, Any]) -> str | None:
    """What happens now, as the marking wrote it: the warning «сейчас — …», with another sign or none, «Фактически: …» too — unread, it would leave the guard of ``_refuse_now`` off."""
    lines = (" ".join(str(warning).split()) for warning in marker.get("warnings") or [])
    return next((said for line in lines if (head := _NOW.match(line)) and (said := _PLACE.sub("", line[head.end():]).rstrip())), None)


def _refuse_now(now: str | None, texts: Sequence[Any]) -> None:
    """The observed behaviour repeated as an expected one is a test that passes while the defect is there.  Only the whole line is refused: a longer one, another sign or case is other words."""
    said = _whole(now)
    if said and any(said == _whole(text) for text in texts):
        raise ValueError("DEFECT_NOW_EXPECTED: «сейчас» из описания стоит как ожидаемое: ожидается то, что должно быть по описанию, а не то, что происходит")


def check_marker(run_root: Path, value: Mapping[str, Any]) -> None:
    """The requirements of a defect run are one, and of the copy of the description alone: the documents of ``--docs`` are read to compare, they give no case."""
    rows = requirements_of(value)
    copy = f".pilot-runs/{run_root.name}/{DEFECT_COPY}"
    if len(rows) != 1:
        raise ValueError(f"DEFECT_ONE_CASE: один дефект — одно требование и один кейс, а требований в ответе {len(rows)}: что должно быть по описанию, соберите в одно требование")
    marks = rows[0].get("provenance") or []
    if not marks or any((place := mark_place(mark)[0]) != copy and not place.endswith("/" + copy) for mark in marks):
        raise ValueError(f"DEFECT_REQUIREMENT_SOURCE: требование берётся из описания дефекта: provenance — только строки {copy} (путь:строка); другой документ упоминают в warnings")
    _refuse_now(_now_of(value), [rows[0].get("text")])


def _marking(run_root: Path, attempt_id: str, state: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The marking of the attempt as recorded, None before it."""
    stage = "context-marker:baseline"
    digest = next((str(event["artifact_digest"]) for event in reversed(state["events"])
                   if event.get("attempt_id") == attempt_id and event["event_type"] == "MODEL_RESPONSE_RECEIVED" and event.get("stage_instance_id") == stage), None)
    return None if digest is None else read_model_stage_artifact(run_root, attempt_id, stage, digest, state)["artifact"]


def check_cases(run_root: Path, attempt_id: str, state: Mapping[str, Any], value: Mapping[str, Any]) -> None:
    """One defect — one case in the answer of the generator, and it does not expect what happens now."""
    cases = value.get("test_cases") or []
    if len(cases) != 1:
        raise ValueError(f"DEFECT_ONE_CASE: один дефект — один кейс, а в ответе кейсов {len(cases)}: оставьте тот, что проверяет «должно быть» из описания")
    expected = [expectation.get("text") for step in cases[0].get("steps") or [] for expectation in step.get("expectations") or []]
    _refuse_now(_now_of(_marking(run_root, attempt_id, state) or {}), expected)


# --- what the person reads ----------------------------------------------------------------------------------------------------------------

def _said(text: Any) -> str:
    said = shown_words(one_line(text))
    return said if len(said) <= SAID_CHARS else said[:SAID_CHARS - 1] + "…"


def _question(marker: Mapping[str, Any]) -> tuple[str, str] | None:
    """``(what is unclear, the question)`` where the outcome of the one requirement is not set: the question the marking wrote, else the plain one; None where it is set."""
    rows = requirements_of(marker)
    if len(rows) != 1 or not unset_ids(rows):
        return None
    sid = str(rows[0]["source_requirement_id"])
    asked = next((row for warning in marker.get("warnings") or [] if (row := question_row(warning, {sid})) and row["source_requirement_id"] == sid), None)
    return (str(asked["unclear"]), str(asked["question"])) if asked else (_NOT_SAID, _ASK)


def pause_rows(marker: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The one reason a defect run stops after the marking, as a gap of the pause (``scope_pause``): its outcome is not set.  The gaps the marking lists (what the description leaves
    out) are no reason, and the plan never leaves out the only requirement, so the stop is asked for here."""
    if (asked := _question(marker)) is None:
        return []
    sid = str(requirements_of(marker)[0]["source_requirement_id"])
    return [{"requirement": sid, "source_requirement_ids": [sid], "missing": asked[0], "blocks": "тест по описанию", "question": asked[1], "warning": f"{sid}: {asked[0]}. {asked[1]}"}]


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:]


def understood(run_root: Path, attempt_id: str, state: Mapping[str, Any]) -> str | None:
    """What the person is told once the marking stands: «Понял так: должно быть «…», сейчас «…». Пишу тест на это.», or, where the outcome is not set, the question; None before the marking."""
    if (marker := _marking(run_root, attempt_id, state)) is None:
        return None
    rows = requirements_of(marker)
    if len(rows) != 1:
        return None
    if asked := _question(marker):
        unclear, question = (_said(part).rstrip(".") for part in asked)
        return f"{_sentence(unclear)}. {_sentence(question)}"
    now = _now_of(marker)
    return f"Понял так: должно быть «{_said(rows[0].get('text'))}»" + (f", сейчас «{_said(now)}»" if now else "") + ". Пишу тест на это."


def _on_check(row: Mapping[str, Any]) -> bool:
    kind = row.get("failure_class")
    return kind == "check" or (not kind and row.get("kind") == "assertion_failed")


def _silent(row: Mapping[str, Any]) -> bool:
    kind, message = str(row.get("failure_type") or ""), str(row.get("message") or "")
    return quarantine.stand_is_silent(kind, message) or repair_circle.answer_of_stand(kind, message) == "нет соединения"


def verdict_lines(payload: Mapping[str, Any], sides: Sequence[str]) -> list[str]:
    """What the run of the test says about the defect: reproduced only by a failed check, not reproduced only by a passed test, else not checked.  *payload*: the execution receipt;
    *sides*: the sides of the causes of the triage of the failures, where there was one."""
    stats = payload.get("stats") or {}
    rows = [row for row in payload.get("failed_methods") or [] if isinstance(row, Mapping)]
    if not rows:
        if stats.get("failed") or stats.get("errors"):
            return [NOT_CHECKED]
        return [FLAKY if stats.get("flaky") else SKIPPED if stats.get("passed") and stats.get("skipped") else NOT_REPRODUCED if stats.get("passed") and payload.get("verdict") != "UNKNOWN" else NOT_RUN]
    if any(_silent(row) for row in rows):
        return [NO_ANSWER]
    of_application = "application" in sides
    if sides and not of_application:
        return [OF_THE_TEST if "test" in sides else OF_THE_STAND if "stand" in sides else UNCLEAR]
    checked = next((row for row in rows if _on_check(row)), None)
    if checked is None and not of_application:
        return [EXCEPTION if any(row.get("failure_class") == "project" for row in rows) else NOT_CHECKED]
    message = words(" ".join(fact((checked or rows[0]).get("message")).split()), SAID_CHARS).rstrip(". ")  # as in the draft of the defect
    message = f" — {message}" if message else ""
    if checked is None and all(row.get("failure_class") == "setup" for row in rows):  # the application failed another request than the one the defect is about
        return [BEFORE_CHECK.format(message=message)]
    if checked is None:
        return [BY_TRIAGE.format(message=message)]
    return [REPRODUCED.format(message=message, who="" if of_application else " Кто виноват, скажет разбор.")]


def _by_hand(root: Path) -> bool:
    """Whether a check of the accepted case is left to a hand or blocked: no run of the test says anything of it."""
    try:
        document = read_effective_canonical(root, derive_state(root)["attempts"][-1]["attempt_id"])["document"]
    except (OSError, KeyError, IndexError, TypeError, ValueError):
        return False  # closed before the review: there is no accepted case, and no test ran
    return any((step.get("manual_only") or step.get("automation_blockers")) and step.get("expectations") for case in document["test_cases"] for step in case["steps"])


def report_lines(project: Path, root: Path, payload: Mapping[str, Any], digest: str | None) -> list[str]:
    """The lines of the result of a closed defect run for the report, ``ingest``, ``triage`` and ``finish``; only reads."""
    if not payload.get("failed_methods") and _by_hand(root):  # a test that failed says what it found, whatever else is left to a hand
        return [BY_HAND]
    return verdict_lines(payload, recorded_sides(project, root, digest) if digest else [])
