"""mode-b size: the plan of a run with autotests says before the first model call that the input of its steps will not fit with room to spare."""
from __future__ import annotations

from pathlib import Path

from tests.test_requirement_labels import _project


def _found(tmp_path: Path, requirements: int, language: str | None, automation: bool = True):
    from tools.build_context import large_document

    return large_document(_project(tmp_path, "# Т\n"), {}, {}, automation, requirements=requirements, language=language)


def test_java_density_over_twenty_one_requirements_warns_on_the_plan_with_the_advice(tmp_path: Path) -> None:
    from tools.build_context import say

    found = _found(tmp_path, 22, "java")
    assert found and found[0] is False  # a warning, the plan goes on
    text = say(found[1], found[2])
    assert "меньше требований за прогон" in text and "по разделам" in text and "--target" not in text


def test_java_density_below_the_threshold_has_no_warning(tmp_path: Path) -> None:
    assert _found(tmp_path, 20, "java") is None


def test_python_density_has_its_own_threshold(tmp_path: Path) -> None:
    from tools.build_context import AUTOTEST_CAMPAIGN_PER_NUMBER

    assert AUTOTEST_CAMPAIGN_PER_NUMBER == {"java": 23_000, "python": 8_000}
    assert _found(tmp_path, 30, "python") is None  # 30 × 8 000 B fits, 30 × 23 000 B would not
    assert _found(tmp_path, 30, "java") is not None


def test_cases_only_run_has_no_size_warning_of_the_autotests(tmp_path: Path) -> None:
    assert _found(tmp_path, 30, "java", automation=False) is None


def test_the_stop_of_the_plan_and_its_measure_are_as_before(tmp_path: Path) -> None:
    from tools.build_context import AUTOTEST_PER_NUMBER

    assert AUTOTEST_PER_NUMBER == 13_000
    assert _found(tmp_path, 36, "java")[0] is False  # the set of A3: the plan went on
    assert _found(tmp_path, 38, "java")[0] is True  # over the step budget: the stop
    assert _found(tmp_path, 38, "python")[0] is True


def test_the_hint_of_an_autotest_step_over_the_budget_is_about_requirements_not_a_module(tmp_path: Path) -> None:
    from tools.fixes import human_for
    from tools.step_size import measure

    big = tmp_path / "big.md"
    big.write_bytes(b"y" * 600_000)
    hint = measure(tmp_path, [big], "autotest-reviewer")["hint"]
    assert "меньше требований за прогон" in hint and "--target" not in hint
    assert "меньше требований за прогон" in human_for("STEP_OVER_BUDGET") and "модулем" not in human_for("STEP_OVER_BUDGET")


def test_d3b_6_a_document_with_headings_and_no_numbers_is_led_by_sections_not_by_files(tmp_path: Path, monkeypatch, capsys) -> None:
    import json

    from tests.test_requirement_labels import DOC
    from tests.test_sections import _marker_at, _plan, _scan

    text = "# Требования\n\n" + "".join(f"## Глава {c}\n\n" + "".join(f"Система делает действие {c}.{n}.\n\n" for n in range(1, 25)) for c in range(1, 5))
    project = _project(tmp_path, text)
    lines = [number for number, line in enumerate(text.splitlines(), start=1) if line.startswith("Система")]
    scan = _scan(project, monkeypatch, [DOC])
    assert _marker_at(scan, project, lines, capsys)[0] == 0
    code, out = _plan(scan, capsys)
    assert code == 2 and "PLAN_REVIEW_TOO_LARGE" in json.dumps(out, ensure_ascii=False), out
    assert f'--docs "{DOC}#Глава 1"' in out["fix"] and "разделить нечем" not in out["fix"], out["fix"]
