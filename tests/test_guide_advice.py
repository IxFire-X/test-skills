"""v0.10, С15: each advice of «Что пакет делает, если вы изменили файл после scan» (HOW-TO-USE.md, § 7) is run as it is written."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers_project import python_project, write
from tests.helpers_run import DOCS, scan_nested, shared_generator_run, stage_call as call
from tests.test_cases_import import _project, _scan
from tools import run_pipeline
from tools.cases_import import CasesImportError, run_csv
from tools.pilot_state import derive_state


def test_a_file_of_the_context_changed_after_scan_stops_the_step_and_status_names_it(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    changed = run["project"] / "src" / "evidence.py"  # the file of the context: ``src`` holds a second one, and the order of a folder is the file system's
    changed.write_text("x = 1\n", encoding="utf-8")
    code, out = call(capsys, "prepare", run["root"], run["stages"][0])
    assert code == 2 and out["code"] == "CONTEXT_DRIFTED", out
    drift = run_pipeline.status_result(run["project"], run["root"].name)["drift"]
    assert changed.relative_to(run["project"]).as_posix() in drift["changed"] and "--new-run" in drift["fix"], drift


def test_a_csv_of_cases_changed_after_scan_is_refused_at_the_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path)
    code, scan = _scan(project, monkeypatch)
    assert code == 0, scan
    root = Path(scan["run_root"])
    csv = project / "cases" / "zephyr.csv"
    csv.write_text(csv.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(CasesImportError) as refused:
        run_csv(root, derive_state(root)["attempts"][-1])
    assert refused.value.code == "IMPORT_CSV_CHANGED"


def test_a_document_changed_after_scan_is_taken_by_a_new_scan_without_the_flag_for_a_new_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = python_project(tmp_path, runtime=False)
    write(project, DOCS, "# Раздел\n\nПользователь видит список.\n")
    code, first = scan_nested(project, monkeypatch)
    assert code == 0, first
    write(project, DOCS, "# Раздел\n\nПользователь видит список и пустое состояние.\n")
    code, second = scan_nested(project, monkeypatch)
    assert code == 0 and second["run_id"] != first["run_id"], second


def test_the_guide_names_the_line_of_the_report_as_the_report_prints_it() -> None:
    """§ 6 sends the person to a line of the report: the words are those the report prints, and the old name of the line is gone from every guide."""
    from tools import run_report

    root = Path(__file__).resolve().parents[1]
    guide = (root / "HOW-TO-USE.md").read_text(encoding="utf-8")
    assert "«Что делать в Zephyr»" in guide and "## Что делать в Zephyr" in Path(run_report.__file__).read_text(encoding="utf-8")
    assert not [name for name in ("HOW-TO-USE.md", "HOW-TO-USE-AUTOTESTS.md", "QUICKSTART.md") if "«Что изменилось»" in (root / name).read_text(encoding="utf-8")]
    csv = next(paragraph for paragraph in guide.split("\n\n") if paragraph.startswith("Повтор по правленому документу даёт два CSV"))
    told = next(paragraph for paragraph in guide.split("\n\n") if paragraph.startswith("Пакет не видит ваш Zephyr. Поэтому"))
    assert ".новые-<число>.csv" in csv and "оба файла сразу не грузите" in csv and "удалите" not in csv + told
    assert "что убрать в архив" in told and "уходит в архив, только если на его место что-то есть" in told
