"""C5, the report: the steps of the package are «шаги модели», not «вызовы модели» (the program of the tester counts requests, and its number is a hundred times
larger), and one line says how big the biggest step was against the window."""
from __future__ import annotations

import pytest

from tests.test_run_report import _finished_run


@pytest.fixture(scope="module")
def made(tmp_path_factory: pytest.TempPathFactory) -> tuple[dict, str]:  # a finished run is built once for the two tests
    from tools.run_report import build_report, render_markdown

    run_root = _finished_run(tmp_path_factory.mktemp("c5report"))
    report = build_report(run_root.parents[1], run_root.name)[0]
    return report, render_markdown(report)


def test_the_report_names_the_steps_of_the_model_not_the_calls(made: tuple[dict, str]) -> None:
    report, markdown = made
    assert f"Шагов модели {report['counts']['model_calls']}, шагов кодом" in markdown and "\n## Шаги модели\n" in markdown
    assert "Вызовов модели" not in markdown and "Вызовы модели" not in markdown and "| Итого по прогону | шагов модели " in markdown
    assert "model_calls" in report and "model_totals" in report  # the keys of report.json stay


def test_biggest_step_line_names_the_share(made: tuple[dict, str]) -> None:
    report, markdown = made
    totals = report["model_totals"]
    assert totals["window_bytes"] == 1_000_000 and totals["largest_step_bytes"] > 0 and totals["largest_step_stage"]
    share = round(100 * totals["largest_step_bytes"] / totals["window_bytes"])
    assert f"Самый крупный шаг модели — {share} % окна ({totals['largest_step_stage']}, вход с ролью " in markdown
    assert "КБ из 1000 КБ). Это размер входа шагов пакета, а не расход сессии: настоящие токены показывает ваша программа." in markdown
