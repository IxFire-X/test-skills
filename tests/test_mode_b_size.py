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
    assert "не больше 21" in text and "кампани" not in text and "прогон идёт дальше" in text


def test_java_density_below_the_threshold_has_no_warning(tmp_path: Path) -> None:
    assert _found(tmp_path, 20, "java") is None


def test_python_density_has_its_own_threshold(tmp_path: Path) -> None:
    from tools.build_context import AUTOTEST_CAMPAIGN_PER_NUMBER

    assert AUTOTEST_CAMPAIGN_PER_NUMBER == {"java": 23_000, "python": 8_000}
    assert _found(tmp_path, 30, "python") is None  # 30 × 8 000 B fits, 30 × 23 000 B would not
    assert _found(tmp_path, 30, "java") is not None


def test_cases_only_run_has_no_size_warning_of_the_autotests(tmp_path: Path) -> None:
    assert _found(tmp_path, 30, "java", automation=False) is None


def test_the_estimate_over_the_step_budget_is_a_warning_and_its_measure_is_as_before(tmp_path: Path) -> None:
    from tools.build_context import AUTOTEST_PER_NUMBER

    assert AUTOTEST_PER_NUMBER == 13_000
    assert _found(tmp_path, 36, "java")[0] is False  # the set of A3: the plan went on
    over = _found(tmp_path, 38, "python")  # over the step budget, within the window: a warning (C5)
    assert over and over[0] is False and "прогон идёт дальше" in over[1] and "не поместится" not in over[1] and "не состоится" not in over[1], over
    between = _found(tmp_path, 38, "java")  # 38 × 13 000 B: over the budget, within the window — the warning of the level below, no question
    assert between and between[0] is False and "прогон идёт дальше" in between[1] and "Решите сейчас" not in between[1], between
    stops = _found(tmp_path, 70, "java")  # 70 × 13 000 B, the role and the answer of the review: over 85 % of the window
    assert stops and stops[0] is False and "Ревью, скорее всего, не поместится в окно модели" in stops[1] and "прогон идёт дальше" not in stops[1], stops


def test_the_hint_of_an_autotest_step_over_the_budget_is_about_requirements_not_a_module(tmp_path: Path) -> None:
    from tools.fixes import human_for
    from tools.step_size import measure

    big = tmp_path / "big.md"
    big.write_bytes(b"y" * 600_000)
    hint = measure(tmp_path, [big], "autotest-reviewer")["hint"]
    assert "меньше требований за прогон" in hint and "--target" not in hint
    assert "меньше требований за прогон" in human_for("STEP_OVER_BUDGET") and "модулем" not in human_for("STEP_OVER_BUDGET")


def test_d3b_6_a_document_with_headings_and_no_numbers_is_led_by_sections_not_by_files(tmp_path: Path, monkeypatch, capsys) -> None:
    from tests.test_requirement_labels import DOC
    from tests.test_sections import _marker_at, _plan, _scan

    text = "# Требования\n\n" + "".join(f"## Глава {c}\n\n" + "".join(f"Система делает действие {c}.{n}.\n\n" for n in range(1, 25)) for c in range(1, 5))
    project = _project(tmp_path, text)
    lines = [number for number, line in enumerate(text.splitlines(), start=1) if line.startswith("Система")]
    scan = _scan(project, monkeypatch, [DOC])
    assert _marker_at(scan, project, lines, capsys)[0] == 0
    code, out = _plan(scan, capsys)
    assert code == 0, out
    line = " ".join(note for note in out["result"]["notes"] if note.startswith("ВНИМАНИЕ"))
    assert f'--docs "{DOC}#Глава 1"' in line and "разделить нечем" not in line, line


def test_the_plan_and_ready_of_a_python_module_at_the_project_root_are_measured_as_python(tmp_path: Path, monkeypatch) -> None:
    from tests import test_profile_flows as flows
    from tests.test_repeat_reads import Counter, Recorder
    from tools import build_context

    recorder = Recorder(Counter(tmp_path / "project", reads=False))  # the commands in this process: the spy sees the plan and ready
    monkeypatch.setattr(flows, "_cli", recorder.cli)
    monkeypatch.setattr(flows, "_scan", recorder.scan)
    plan, ready, real = [], [], build_context.large_document

    def spy(*args, **kwargs):
        if len(args) > 4:  # the plan passes the requirements of the marker; ready passes none
            plan.append(args[6] if len(args) > 6 else kwargs.get("language"))
        else:
            ready.append(kwargs.get("language"))
        return real(*args, **kwargs)

    monkeypatch.setattr(build_context, "large_document", spy)
    flows._front(flows.ROOT, tmp_path, "local-pilot-v1")
    assert plan and plan[0] == "python", plan
    assert ready and ready[0] == "python", ready


def test_the_stop_of_a_java_run_with_autotests_names_runs_its_plan_will_not_warn_of(tmp_path: Path) -> None:
    import re

    from tools.build_context import large_document

    text = "# Т\n\n" + "".join(f"## {c}. Глава {c}\n\n" + "".join(f"{c}.1.{n}. Утверждение {c}.{n}.\n\n" for n in range(1, 13)) for c in range(1, 7))
    found = large_document(_project(tmp_path, text), {"docs/requirements.md": text}, {}, True, 72, language="java")
    assert found and found[0] is False and "не поместится в окно модели" in found[1], found  # 72 numbers of Java at 13 000 B: the review of the autotests does not fit the window
    sizes = [int(n) for n in re.findall(r"прогон \d+ \((\d+) ном\.\)", found[2])]
    assert sizes and max(sizes) <= 21 and large_document(_project(tmp_path, text), {}, {}, True, max(sizes), language="java") is None, (sizes, found[2])


def test_the_stop_of_an_undivisible_java_run_with_autotests_names_the_same_number_and_the_warning_does_not_say_sections(tmp_path: Path) -> None:
    from tools.build_context import large_document

    stop = large_document(_project(tmp_path, "# Т\n"), {}, {}, True, 70, language="java")
    assert stop and stop[0] is False and "не больше 21 на файл" in stop[2] and "не больше 37" not in stop[2] and "идёт как есть" not in stop[2], stop
    assert "Ревью, скорее всего, не поместится в окно модели" in stop[1] and "после того, как автотесты уже написаны" in stop[1], stop  # 70 numbers × 13 000 B
    warning = large_document(_project(tmp_path, "# Т\n"), {}, {}, True, 27, language="java")
    assert warning and warning[0] is False and "требования по файлам" in warning[2], warning


def test_over_budget_hint_and_human_of_every_role_give_one_advice(tmp_path: Path) -> None:
    """fx38 F2: the sentence for the tester and the hint of the agent name the same remedy, for each role; C5: the review of the cases reads a view
    that grows with the requirements, as the autotest steps do — fewer requirements, and the number comes from the budget."""
    from tools.step_size import AUTOTEST_ROLES, measure, over_budget_human

    big = tmp_path / "big.md"
    big.write_bytes(b"y" * 600_000)
    for role in ("context-marker", "tc-generator", "tc-reviewer", *AUTOTEST_ROLES):
        hint = measure(tmp_path, [big], role)["hint"]
        human = over_budget_human(role, tmp_path)
        if role in ("tc-reviewer", *AUTOTEST_ROLES):
            assert "меньше требований" in hint and "меньше требований" in human and "--target" not in hint and "--target" not in human, (role, hint, human)
        else:
            assert "--target" in hint and "меньше требований" not in hint, (role, hint)
            assert "сузьте контекст" in human and "меньше требований" not in human and "--target" not in human, (role, human)  # the phrase for the tester: no flag (test_human_refusals)


def test_the_estimate_of_the_plan_counts_no_insert_of_the_repair() -> None:
    """The repair of the autotests is a stage after the run: its insert is in no review the plan is measured against (it moved the advice from 21 requirements to 20)."""
    from tools.step_limits import REVIEW_MODES
    from tools.step_limits import MODES
    from tools.step_size import role_files

    assert "repair" in MODES and "repair" not in REVIEW_MODES and set(MODES) - set(REVIEW_MODES) == {"repair"}
    assert not [path for role in ("tc-reviewer", "autotest-reviewer") for path in role_files(role, REVIEW_MODES) if path.name == "repair.md"]
