"""v0.9 B4: every refusal of the package belongs to one of five families — what the agent does next — and the envelope says which."""
from __future__ import annotations

import argparse
import ast
import json
import re
from pathlib import Path

import pytest

from tests.helpers import literal_start
from tools import api, exec_commands, finalize_attempt, fixes, json_cli, pilot_state, run_pipeline

TOOLS = Path(__file__).resolve().parents[1] / "tools"
_CODE = re.compile(r"^([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)(?::|$)")
_WORD = re.compile(r"[A-Z][A-Z0-9_]+")  # a code given as a whole value: one word is a code too (``FINALIZATION``)
_ROWS = ("SEMANTIC_", "SCHEMA_", "CANONICAL_")  # the codes of the rows of ``diagnostics``: the family is the one of the envelope that carries them
_REFUSING = re.compile(r"Error|Stop|Mismatch|Refus|refus|Failure|Unsafe|Writer|Corrupt|_stuck|_refuse|Reuse")  # the names of what raises a refusal


def _opening(node: ast.expr | None) -> str:
    found = _CODE.match(literal_start(node))
    return found[1] if found else ""


def _raised() -> set[str]:
    """The codes the refusals of ``tools/`` are raised with: what opens the message or the code given to an error, and the ``code`` of an error class."""
    codes: set[str] = set()
    for path in sorted(TOOLS.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "id", getattr(node.func, "attr", ""))
                if _REFUSING.search(name):
                    codes |= {_opening(arg) for arg in [*node.args[:2], *(item.value for item in node.keywords if item.arg == "code")]}
            elif isinstance(node, ast.ClassDef):
                codes |= {_opening(item.value) for item in node.body if isinstance(item, ast.Assign) and any(getattr(target, "id", "") == "code" for target in item.targets)}
    return codes - {""}


def _named(node: ast.expr | None) -> set[str]:
    """The codes a value of a refusal can be: a word, either branch of a condition, the default of ``getattr``; any other value is read where it is raised."""
    if isinstance(node, ast.IfExp):
        return _named(node.body) | _named(node.orelse)
    if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "getattr" and len(node.args) == 3:
        return _named(node.args[2])
    return {node.value} if isinstance(node, ast.Constant) and isinstance(node.value, str) and _WORD.fullmatch(node.value) else set()


def _printed() -> set[str]:
    """The codes of the refusals a command prints without raising them: ``reason`` or ``code`` of a dictionary with ``"status": "error"``, and the code
    given to ``_ingest_refusal``."""
    codes: set[str] = set()
    for path in sorted(TOOLS.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Dict):
                said = {key.value: value for key, value in zip(node.keys, node.values) if isinstance(key, ast.Constant)}
                if isinstance(said.get("status"), ast.Constant) and said["status"].value == "error":
                    codes |= _named(said.get("reason")) | _named(said.get("code"))
            elif isinstance(node, ast.Call) and getattr(node.func, "id", "") == "_ingest_refusal":
                codes |= _named(node.args[1])
    return codes


def test_every_refusal_code_is_named_in_a_family() -> None:
    known = _raised() | set(fixes.FIXES)
    assert len(known) > 200, "the reading of tools/ finds the codes"
    assert sorted(code for code in known if not code.startswith(_ROWS) and code not in fixes.FAMILY) == [], "name the family of the code in tools.fixes._FAMILY_CODES"


def test_a_printed_refusal_code_is_named_too() -> None:
    printed = _printed()
    assert {"FINALIZATION", "RUNNER_INPUT", "MATERIALIZATION_INCOMPLETE", "INTERNAL"} <= printed, "the reading of tools/ finds the printed codes"
    assert sorted(code for code in printed if code not in fixes.FAMILY) == [], "name the family of the code in tools.fixes._FAMILY_CODES"


def test_an_attempt_that_cannot_be_closed_ends_the_run() -> None:
    fix = exec_commands._dead_attempt_fix()
    assert fix.startswith(fixes.DEAD_ATTEMPT)
    assert {fixes.family_of(code, fix) for code in ("EXECUTION_RECEIPT", "FINALIZATION")} == {"STOP_NEW_RUN"}


def test_a_close_an_ingest_did_not_finish_asks_for_it_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    def cut(*_args: object) -> None:
        raise OSError("cut")

    monkeypatch.setattr(finalize_attempt, "finalize_durable_execution_attempt", cut)
    monkeypatch.setattr(run_pipeline, "_ARGS", [])
    assert exec_commands._finish_ingest({"run_root": tmp_path, "attempt": {"attempt_id": "a"}}, {}) == 2
    said = json.loads(capsys.readouterr().out)
    assert (said["code"], said["fix"], said["family"]) == ("FINALIZATION", fixes.INGEST_AGAIN_FIX, "RETRY_OR_WAIT")


def test_a_code_that_ends_the_run_is_not_repeated() -> None:
    assert fixes.family_of("JOURNAL_CORRUPT", fixes.INGEST_AGAIN_FIX) == "STOP_NEW_RUN"


def test_a_line_of_run_pipeline_keeps_the_family_its_fix_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = tmp_path / ".pilot-runs" / ("a" * 32)
    root.mkdir(parents=True)
    (root / "run-manifest.json").write_bytes(b"{}")
    monkeypatch.setattr(pilot_state, "append_event", lambda *_args, **_kwargs: None)  # the line is what is read here
    monkeypatch.setattr(run_pipeline, "_ARGS", [argparse.Namespace(command="materialize", run=root.name, project=str(tmp_path))])
    run_pipeline._print({"status": "error", "reason": "FINALIZATION", "fix": exec_commands._dead_attempt_fix()})
    assert fixes.family_counts(json_cli.jsonl_rows(root / "refusals.jsonl")) == {"by_family": {fixes.FAMILY_NAMES["STOP_NEW_RUN"]: 1}}


def test_a_code_is_in_one_family_and_is_a_code_of_the_package() -> None:
    named = [code for codes in fixes._FAMILY_CODES.values() for code in codes.split()]
    assert len(named) == len(set(named)) and set(fixes._FAMILY_CODES) == set(fixes.FAMILIES)
    sources = "".join(path.read_text(encoding="utf-8") for path in TOOLS.glob("*.py") if path.name != "fixes.py")
    assert sorted(code for code in named if code not in fixes.FIXES and code not in sources) == []


@pytest.mark.parametrize(("message", "family"), [
    ("STAGE_UNKNOWN: x", "FOLLOW_NEXT"),
    ("BATCH_SEMANTIC_CONFLICT: x", "FIX_ANSWER"),
    ("SCHEMA_REQUIRED: x", "FIX_ANSWER"),
    ("CONCURRENT_WRITER: x", "RETRY_OR_WAIT"),
    ("RUN_LEFT: x", "STOP_NEW_RUN"),
    ("A_CODE_NOBODY_NAMED: x", "ASK_HUMAN"),
    ("BATCH_SEMANTIC_CONFLICT: x; fix: " + fixes.RETRY_SPENT + "…", "STOP_NEW_RUN"),
    ("MODEL_STAGE_ARTIFACT_INVALID: x; fix: " + fixes.CODE_ANSWER_FIX, "STOP_NEW_RUN"),
    ("MODEL_REUSE_MISMATCH: x", "FOLLOW_NEXT"),  # an answer of a reused stage in the slot: another command gives it
    ("MODEL_REUSE_MISMATCH: перенесённые кейсы расходятся с источником: x; fix: " + fixes.CLOSE_RUN_FIX, "STOP_NEW_RUN"),
    ("MODEL_REUSE_MISMATCH: пачка B1 перенесена, а записанный ответ не тот, что в квитанции carried-cases; fix: " + fixes.CLOSE_RUN_FIX, "STOP_NEW_RUN"),
])
def test_the_envelope_says_the_family(message: str, family: str) -> None:
    assert json_cli.error_envelope(ValueError(message))["family"] == family


def test_a_refusal_of_a_carry_spends_no_retry() -> None:
    assert not fixes.refused_answer("MODEL_REUSE_MISMATCH", fixes.CLOSE_RUN_FIX)


def test_a_refusal_of_run_pipeline_says_it_too(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    def refuse(_args: object) -> int:
        raise run_pipeline.HostStop("SCAN_RUN_IN_PROGRESS", "busy", "продолжите его")

    monkeypatch.setattr(run_pipeline, "cmd_status", refuse)
    assert run_pipeline.main(["status", "--project", ".", "--run", "a" * 32]) == 2
    assert json.loads(capsys.readouterr().out)["family"] == "ASK_HUMAN"


def test_the_phrases_and_the_names_are_the_approved_ones() -> None:  # the user, 05.12: «1 да»
    assert fixes.FAMILY_HUMAN == {
        "FIX_ANSWER": "Ответ модели не прошёл проверку. Делать ничего не нужно: агент исправит его по подсказке и подаст ещё раз.",
        "FOLLOW_NEXT": "Агент вызвал не тот шаг. Делать ничего не нужно: пакет назвал ему следующую команду.",
        "ASK_HUMAN": "Здесь решаете вы: агент покажет, что нужно ответить или поправить, и продолжит после вашего слова.",
        "RETRY_OR_WAIT": "Прогон занят или запись не завершилась. Делать ничего не нужно: агент повторит ту же команду, а если не поможет — скажет вам.",
        "STOP_NEW_RUN": "Этот прогон дальше не пойдёт. Скажите агенту закрыть его и начать заново тем же запросом.",
    }
    assert fixes.FAMILY_NAMES == {"FIX_ANSWER": "исправить ответ", "FOLLOW_NEXT": "следующая команда", "ASK_HUMAN": "решает человек",
                                  "RETRY_OR_WAIT": "повторить позже", "STOP_NEW_RUN": "начать заново"}


def test_every_family_has_a_phrase_and_a_name_of_the_report() -> None:
    assert set(fixes.FAMILY_HUMAN) == set(fixes.FAMILY_NAMES) == set(fixes.FAMILIES)
    envelope = json_cli.error_envelope(ValueError("A_CODE_NOBODY_NAMED: x"))
    assert envelope["human"] == fixes.FAMILY_HUMAN["ASK_HUMAN"]
    assert json_cli.cli_error(OSError("gone"), fix="…")["human"] == fixes.FAMILY_HUMAN["FOLLOW_NEXT"]


def test_a_phrase_of_the_code_stays_above_the_one_of_its_family() -> None:
    assert json_cli.error_envelope(ValueError("PROJECT_NOT_FOUND: x"))["human"] == fixes.HUMAN["PROJECT_NOT_FOUND"]
    assert json_cli.error_envelope(ValueError("PROJECT_NOT_FOUND: x; fix: " + fixes.RETRY_SPENT))["human"] == fixes.SPENT_HUMAN


def test_the_report_counts_the_refusals_by_family_in_words() -> None:
    rows = [{"code": "BATCH_SEMANTIC_CONFLICT"}, {"code": "BATCH_SEMANTIC_CONFLICT", "spent": True}, {"code": "STAGE_UNKNOWN"},
            {"code": "MODEL_STAGE_ARTIFACT_INVALID", "family": "STOP_NEW_RUN"}]
    counted = fixes.family_counts(rows)
    assert counted == {"by_family": {"исправить ответ": 1, "следующая команда": 1, "начать заново": 2}}
    assert fixes.family_line(counted) == ["- по семействам: исправить ответ 1, следующая команда 1, начать заново 2"]
    assert fixes.family_counts([]) == {} and fixes.family_line({}) == []


@pytest.mark.parametrize("message", [
    "STAGE_UNKNOWN: x",
    "BATCH_SEMANTIC_CONFLICT: x; fix: " + fixes.RETRY_SPENT + "…",
    "MODEL_STAGE_ARTIFACT_INVALID: x; fix: " + fixes.CODE_ANSWER_FIX,
], ids=["of-the-code", "spent-retry", "answer-of-the-code"])
def test_the_report_reads_from_a_line_the_family_the_envelope_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, message: str) -> None:
    root = tmp_path / ".pilot-runs" / ("a" * 32)
    root.mkdir(parents=True)
    (root / "run-manifest.json").write_bytes(b"{}")
    monkeypatch.setattr(pilot_state, "append_event", lambda *_args, **_kwargs: None)  # the line is what is read here
    envelope = json_cli.error_envelope(ValueError(message))
    api._record_refusal(argparse.Namespace(run_root=root, command="submit", stage="tc-generator:b1"), envelope)
    assert fixes.family_counts(json_cli.jsonl_rows(root / "refusals.jsonl")) == {"by_family": {fixes.FAMILY_NAMES[envelope["family"]]: 1}}


def test_the_other_envelopes_say_it_too(capsys: pytest.CaptureFixture[str]) -> None:
    assert json_cli.cli_error(OSError("gone"), fix="…")["family"] == "FOLLOW_NEXT"
    json_cli.emit_error("argument error: x")
    assert json.loads(capsys.readouterr().out)["family"] == "FOLLOW_NEXT"
