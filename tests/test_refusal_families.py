"""v0.9 B4: every refusal of the package belongs to one of five families — what the agent does next — and the envelope says which."""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

from tools import fixes, json_cli, run_pipeline

TOOLS = Path(__file__).resolve().parents[1] / "tools"
_CODE = re.compile(r"^([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)(?::|$)")
_ROWS = ("SEMANTIC_", "SCHEMA_", "CANONICAL_")  # the codes of the rows of ``diagnostics``: the family is the one of the envelope that carries them
_REFUSING = re.compile(r"Error|Stop|Mismatch|Refus|refus|Failure|Unsafe|Writer|Corrupt|_stuck|_refuse|Reuse")  # the names of what raises a refusal


def _opening(node: ast.expr | None) -> str:
    if isinstance(node, ast.JoinedStr) and node.values:
        node = node.values[0]
    if isinstance(node, ast.BinOp):
        return _opening(node.left)
    found = _CODE.match(node.value) if isinstance(node, ast.Constant) and isinstance(node.value, str) else None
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


def test_every_refusal_code_is_named_in_a_family() -> None:
    known = _raised() | set(fixes.FIXES)
    assert len(known) > 200, "the reading of tools/ finds the codes"
    assert sorted(code for code in known if not code.startswith(_ROWS) and code not in fixes.FAMILY) == [], "name the family of the code in tools.fixes._FAMILY_CODES"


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
])
def test_the_envelope_says_the_family(message: str, family: str) -> None:
    assert json_cli.error_envelope(ValueError(message))["family"] == family


def test_a_refusal_of_run_pipeline_says_it_too(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    def refuse(_args: object) -> int:
        raise run_pipeline.HostStop("SCAN_RUN_IN_PROGRESS", "busy", "продолжите его")

    monkeypatch.setattr(run_pipeline, "cmd_status", refuse)
    assert run_pipeline.main(["status", "--project", ".", "--run", "a" * 32]) == 2
    assert json.loads(capsys.readouterr().out)["family"] == "ASK_HUMAN"


def test_the_other_envelopes_say_it_too(capsys: pytest.CaptureFixture[str]) -> None:
    assert json_cli.cli_error(OSError("gone"), fix="…")["family"] == "FOLLOW_NEXT"
    json_cli.emit_error("argument error: x")
    assert json.loads(capsys.readouterr().out)["family"] == "FOLLOW_NEXT"
