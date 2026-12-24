"""What the human holds against what they see themselves: the numbers of ``ingest`` against the output of their own build, the fingerprint
of ``doctor`` against the page the pack was taken from."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.helpers_mode_b import prepared_project
from tests.p4_flow import ingest, junit, materialize, word, write_report
from tests.snapshots import restored
from tests.test_p6a_portability import _pack_copy
from tools import pilot_state, run_report
from tools.doctor import inspect_environment
from tools.run_facts import run_numbers

REPORT = "test-results/pytest.xml"
FAILED = "По отчётам пакета: тестовых методов 1, прошли 0, упали 1, пропущены 0; упали: test_selected. Сверьте с выводом вашей сборки."
PASSED = "По отчётам пакета: тестовых методов 1, прошли 1, упали 0, пропущены 0. Сверьте с выводом вашей сборки."


def _built(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> tuple[Path, Path, str]:
    """Materialized tests and, where the printed command writes it, the report of a build that failed the one test; the third value is the
    report as a passed build would have written it."""
    def build(folder: Path) -> tuple[Path, Path, str]:
        project, run_root, _attempt_id = prepared_project(folder)
        passed = junit([("tests.test_generated", "test_selected")], suite=word(materialize(project, run_root, capsys)))
        write_report(project / REPORT, passed.replace('failures="0"', 'failures="1"').replace(
            'time="0.01"/>', 'time="0.01"><failure message="assert 1 == 2">assert 1 == 2</failure></testcase>'))
        return project, run_root, passed

    return restored(tmp_path, "trust-lines-built", build)[1]


def test_ingest_counts_the_methods_and_names_the_failed_ones_when_it_closes_and_when_asked_again(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, _passed = _built(tmp_path, capsys)
    output = ingest(project, run_root, capsys)[1]
    assert (output["verdict"], output["for_human"]) == ("FAIL", FAILED), output
    assert ingest(project, run_root, capsys)[1]["for_human"] == FAILED


def test_the_line_names_twenty_failed_methods_and_counts_the_rest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    methods = [f"test_{index:02d}" for index in range(22)]
    rows = [{"file_id": "F", "symbol_id": name, "status": "ERROR" if index < 2 else "FAILED"} for index, name in enumerate(methods)]
    payload = {"verdict": "FAIL", "execution_source": {"statement": "reports"}, "execution_evidence": rows,
               "stats": {"total": 23, "passed": 1, "failed": 20, "errors": 2, "skipped": 0}}
    symbols = [{"file_id": "F", "symbol_id": name, "locator": {"kind": "python_module_function", "function_name": name}} for name in methods]
    monkeypatch.setattr(pilot_state, "read_attempt_receipt", lambda *_args: {"record": {"payload": payload}})
    monkeypatch.setattr(pilot_state, "derive_state", lambda *_args: {"events": []})
    monkeypatch.setattr(run_report, "automation_artifact", lambda *_args: {"artifacts": {"generated_symbols": symbols}})
    assert run_numbers(tmp_path, "0" * 32)["for_human"] == (
        f"По отчётам пакета: тестовых методов 23, прошли 1, упали 22, пропущены 0; упали: {', '.join(methods[:20])} и ещё 2. Сверьте с выводом вашей сборки.")


def test_a_report_rewritten_to_passed_is_taken_and_its_numbers_differ_from_the_build(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The boundary the line is for: the build of the human failed the test, the report rewritten in the project says it passed."""
    project, run_root, passed = _built(tmp_path, capsys)
    write_report(project / REPORT, passed)
    output = ingest(project, run_root, capsys)[1]
    assert (output["verdict"], output["for_human"]) == ("PASS", PASSED), output


def test_ingest_without_reports_has_no_numbers(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, _passed = _built(tmp_path, capsys)
    output = ingest(project, run_root, capsys, no_reports=True, reason="RESULT_UNAVAILABLE")[1]
    assert output["status"] == "ok" and "for_human" not in output, output


def test_doctor_prints_the_fingerprint_of_a_whole_pack_only(tmp_path: Path) -> None:
    pack = _pack_copy(tmp_path)
    digest = json.loads((pack / "release" / "manifest.json").read_bytes())["digest"]
    assert inspect_environment(pack)["for_human"] == f"отпечаток поставки: {digest.removeprefix('sha256:')[:16]}"
    (pack / "tools" / "doctor.py").write_bytes(b"# changed\n")
    assert "for_human" not in inspect_environment(pack)


def test_doctor_gives_the_phrase_for_the_agent_with_the_real_path_of_the_pack_only_where_it_passes(tmp_path: Path) -> None:
    pack = _pack_copy(tmp_path)
    assert inspect_environment(pack)["next_phrase"] == (
        f"Пакет цел. Скажите агенту: «Выполни {pack.resolve().as_posix()}/skills/orchestrate/SKILL.md. Проверь готовность по изменению OpenSpec <имя>: только ready, кейсы не пиши.» "
        "(для обычного документа вместо «изменению OpenSpec <имя>» — «документу <путь>»).")
    (pack / "tools" / "doctor.py").write_bytes(b"# changed\n")
    assert "next_phrase" not in inspect_environment(pack)
