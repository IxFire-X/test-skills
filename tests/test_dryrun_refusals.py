"""Campaign v0.8 C1, finding 5: a refusal of ``submit --dry-run`` is a line of ``dry-run-refusals.jsonl`` — no event, no line of
refusals.jsonl — and report.json counts it apart (``refusals.dry_run``); a run with no such refusal keeps its report."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_run_lock import _run
from tools import api, pilot_state
from tools.refusal_log import record_refusal
from tools.run_report import refusals


def _events(root: Path) -> list[str]:
    return [event["event_type"] for event in pilot_state.derive_state(root)["events"] if event["event_type"] == "COMMAND_REFUSED"]


def test_a_dry_run_refusal_is_a_line_without_an_event(tmp_path: Path) -> None:
    root = _run(tmp_path)
    record_refusal(root, "submit", "BATCH_SEMANTIC_CONFLICT", "tc-generator:B1", codes=["SEMANTIC_PARAM_GROUP_MISMATCH"], dry_run=True)
    line = json.loads((root / "dry-run-refusals.jsonl").read_bytes())
    assert line["codes"] == ["SEMANTIC_PARAM_GROUP_MISMATCH"] and _events(root) == [] and not (root / "refusals.jsonl").exists()


def test_a_dry_run_line_spends_no_retry(tmp_path: Path) -> None:
    root = _run(tmp_path)
    record_refusal(root, "submit", "MODEL_STAGE_ARTIFACT_INVALID", "plan", spent=True, dry_run=True)
    assert "spent" not in json.loads((root / "dry-run-refusals.jsonl").read_bytes())


def test_submit_dry_run_writes_its_refusal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    from tools.model_records import ModelStageArtifactInvalid

    def refuse(_args):
        raise ModelStageArtifactInvalid("invalid model stage artifact: x", row_codes=["SCHEMA_REQUIRED"])

    root = _run(tmp_path)
    monkeypatch.setitem(api.COMMANDS, "submit", (refuse, *api.COMMANDS["submit"][1:]))
    assert api.main(["submit", "--run-root", str(root), "--stage", "plan", "--dry-run"]) == 2
    capsys.readouterr()
    assert json.loads((root / "dry-run-refusals.jsonl").read_bytes())["codes"] == ["SCHEMA_REQUIRED"] and _events(root) == []


def test_the_report_counts_the_dry_run_refusals_apart(tmp_path: Path) -> None:
    root = _run(tmp_path)
    record_refusal(root, "submit", "BATCH_SEMANTIC_CONFLICT", codes=["SEMANTIC_TYPE_MISMATCH"], dry_run=True)
    record_refusal(root, "submit", "BATCH_SEMANTIC_CONFLICT", codes=["SEMANTIC_TYPE_MISMATCH", "SEMANTIC_PARAM_GROUP_MISMATCH"], dry_run=True)
    summary = refusals(root)
    assert summary["total"] == 0 and summary["mismatch"] is None
    assert summary["dry_run"] == {"total": 2, "by_code": {"BATCH_SEMANTIC_CONFLICT": 2},
                                  "row_codes": {"SEMANTIC_PARAM_GROUP_MISMATCH": 1, "SEMANTIC_TYPE_MISMATCH": 2}, "rows_total": 0}


def test_a_report_without_dry_run_refusals_has_no_such_key(tmp_path: Path) -> None:
    root = _run(tmp_path)
    record_refusal(root, "submit", "INVALID_ARGUMENT")
    assert "dry_run" not in refusals(root)


# --- the promise of the line (security review, wave 3, N2): an identifier of the code may stand, a path and a literal of the answer never ---------

_LITERAL, _NUMBER, _OUTSIDE = "LIT-VALUE-7731", "424217", "C:/Users/ivan/secret-project/x.py"
_HOLDS = f'"{_LITERAL}", {_NUMBER}, "{_OUTSIDE}"'


def _leaks(kept: str, *words: str) -> bool:
    """Whether a word stands in the line as the JSON of it or as the text it decodes to (a Windows path is doubled in the JSON)."""
    return any(word in kept or word in json.loads(kept).get("fix", "") for word in words)


def _runner_fix(tmp_path: Path, language: str, content: str, locator: dict) -> tuple[Path, str]:
    from tests.test_runner_test_pairs import _check
    from tools.stage_steps import _refuse_rows

    result = _check(tmp_path, language, content, locator)
    assert result.status == "NOT_RUNNABLE" and result.diagnostics, result
    with pytest.raises(Exception) as caught:
        _refuse_rows("tc-to-autotest:r1", list(result.diagnostics))
    root = _run(tmp_path)
    record_refusal(root, "submit", "MODEL_STAGE_ARTIFACT_INVALID", "tc-to-autotest:r1", dry_run=True, fix=str(caught.value), codes=[row["code"] for row in result.diagnostics])
    return root, (root / "dry-run-refusals.jsonl").read_text(encoding="utf-8")


def _java_holding(body: str) -> str:
    return "package sample;\nimport org.junit.jupiter.api.*;\nimport java.util.*;\nclass ProductsTest {\n" + body + "\n}\n"


_RUNNER_REFUSALS = [
    ("python", f"def test_products():\n    assert price == {_NUMBER}\n\n\ndef tidy_up():\n    return [{_HOLDS}]\n", {"kind": "python_module_function", "function_name": "tidy_up"}, "tidy_up"),
    ("java", _java_holding(f"  @Test void t() {{ count(); }}\n  private static int count() {{ return {_NUMBER}; }}\n  String s = {_HOLDS.split(',')[0]};"),
     {"kind": "java_class_method", "class_fqn": "sample.ProductsTest", "method_name": "count"}, "count"),
]


@pytest.mark.parametrize(("language", "content", "locator", "name"), _RUNNER_REFUSALS)
def test_a_runner_refusal_keeps_the_identifier_of_the_code_and_no_literal_of_the_answer(tmp_path: Path, language: str, content: str, locator: dict, name: str) -> None:
    _root, kept = _runner_fix(tmp_path, language, content, locator)
    row = json.loads(kept)
    assert row["code"] == "MODEL_STAGE_ARTIFACT_INVALID" and "RUNNER_NOT_A_TEST" in row["codes"] and name in row["fix"], kept
    assert not _leaks(kept, _LITERAL, _NUMBER, _OUTSIDE, str(tmp_path), str(tmp_path).replace("\\", "/")), kept


def test_a_path_a_message_would_carry_never_stands_in_the_line(tmp_path: Path) -> None:
    root = _run(tmp_path)
    inside, outside = tmp_path / "src" / "ProductsTest.java", tmp_path.parent / "elsewhere-7731" / "Other.java"
    paths = [str(inside), str(inside).replace(chr(92), "/"), str(outside), str(outside).replace(chr(92), "/")]
    record_refusal(root, "submit", "MODEL_STAGE_ARTIFACT_INVALID", "tc-to-autotest:r1", dry_run=True, fix="count — помощник, а не тест: " + "; ".join(paths))
    kept = (root / "dry-run-refusals.jsonl").read_text(encoding="utf-8")
    assert "count" in kept and not _leaks(kept, str(tmp_path), str(tmp_path).replace("\\", "/"), "elsewhere-7731", "Other.java"), kept


def test_a_java_api_level_refusal_keeps_no_literal_of_the_answer_and_no_path(tmp_path: Path) -> None:
    (tmp_path / "pom.xml").write_text("<project><properties><maven.compiler.release>8</maven.compiler.release></properties></project>", encoding="utf-8")
    _root, kept = _runner_fix(tmp_path, "java", _java_holding(f'  @Test void t() {{ List.of({_HOLDS}); }}'), {"kind": "java_class_method", "class_fqn": "sample.ProductsTest", "method_name": "t"})
    assert "RUNNER_API_LEVEL" in json.loads(kept)["codes"] and "List.of" in json.loads(kept)["fix"], kept
    assert not _leaks(kept, _LITERAL, _NUMBER, _OUTSIDE, str(tmp_path), str(tmp_path).replace("\\", "/")), kept


def test_a_digest_refusal_names_the_relative_path_of_the_file_of_the_answer_and_no_absolute_path(tmp_path: Path) -> None:
    from tests.helpers_canon import automated_document
    from tests.helpers_mode_b import automation
    from tools.automation_validation import validate_automation_artifact
    from tools.stage_steps import _refuse_rows

    document = automated_document()
    artifact = automation(document)
    artifact["artifacts"]["generated_files"][0].update(path="tests/test_named_in_answer.py", language="python", framework="pytest", content="def test_a():\n    pass\n", content_digest="sha256:" + "0" * 64)
    rows = validate_automation_artifact(artifact, document)
    assert "AUTOMATION_CONTENT_DIGEST" in [row["code"] for row in rows], rows
    with pytest.raises(Exception) as caught:
        _refuse_rows("tc-to-autotest:r1", rows)
    root = _run(tmp_path)
    record_refusal(root, "submit", "MODEL_STAGE_ARTIFACT_INVALID", "tc-to-autotest:r1", dry_run=True, fix=f"{caught.value} (run {root}, project {tmp_path})", codes=[row["code"] for row in rows])
    kept = (root / "dry-run-refusals.jsonl").read_text(encoding="utf-8")
    assert "tests/test_named_in_answer.py" in json.loads(kept)["fix"] and not _leaks(kept, str(root), str(root).replace("\\", "/"), str(tmp_path), str(tmp_path).replace("\\", "/")), kept
