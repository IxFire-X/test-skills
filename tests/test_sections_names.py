"""C9, the last small things: the repeats of the assembly by sections are the repeats of the column Name of the CSV that goes into it, not of the titles of the documents."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from tests.test_zephyr_name import NAMING, V7, _receipt_of


def _closed_run(project: Path, capsys: pytest.CaptureFixture[str], naming: tuple[str, str] | None) -> Path:
    """A real cases-only run whose effective set is published, by the profile v7 and the setting *naming* (none: the names are the titles), and closed."""
    from tests.test_finish import _cases_only_effective, _finish
    from tools import pilot_state
    from tools.publish_test_case_bundle import publish_bundle

    with mock.patch("tests.helpers_review.effective_bundle", lambda document: _receipt_of(document, V7, naming)):
        run_root, attempt_id = _cases_only_effective(project)
    publish_bundle(pilot_state.read_effective_canonical(run_root, attempt_id)["document"], run_root / "published", V7, naming=naming)
    _finish(project, run_root, capsys)
    return run_root


def _summary(result: dict[str, Any]) -> dict[str, Any]:
    return json.loads(Path(result["summary"]).read_text(encoding="utf-8"))


def test_the_titles_that_repeat_in_two_runs_are_no_repeats_when_their_names_differ(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools.assemble_sections import assemble

    first, second = _closed_run(tmp_path, capsys, None), _closed_run(tmp_path, capsys, NAMING)  # the same titles; the second has the system and the code before them
    summary = _summary(assemble(tmp_path, [first.name, second.name]))
    assert [row["title_repeats"] for row in summary["runs"]] == [0, 0] and summary["title_repeats"] == 0


def test_the_names_that_repeat_in_two_runs_are_counted_by_the_column_name(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools.assemble_sections import assemble

    first, second = _closed_run(tmp_path, capsys, NAMING), _closed_run(tmp_path, capsys, NAMING)
    result = assemble(tmp_path, [first.name, second.name])
    names = [row["Name"] for row in csv.DictReader(io.StringIO(Path(result["output"]).read_text(encoding="utf-8-sig"), newline=""))]
    summary = _summary(result)
    assert len(names) == 2 * len(set(names)) and [row["title_repeats"] for row in summary["runs"]] == [0, len(set(names))]


@pytest.mark.parametrize(("one", "other"), [("За казы", "ЗА казы"), ("За казы", "За   казы")], ids=["case", "blanks"])
def test_names_that_differ_in_their_case_or_blanks_only_are_the_same_name(tmp_path: Path, capsys: pytest.CaptureFixture[str], one: str, other: str) -> None:
    from tools.assemble_sections import assemble

    first, second = (_closed_run(tmp_path, capsys, (NAMING[0], system)) for system in (one, other))
    summary = _summary(assemble(tmp_path, [first.name, second.name]))
    assert [row["title_repeats"] for row in summary["runs"]] == [0, 1]
