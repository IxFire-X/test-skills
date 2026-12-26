"""v0.11 (№ 144, 9 testers of 11 asked what the planted errors are and whether they reached their file): where the report and the page speak of them, one sentence says that it is the check of the
reviewer itself — once, at the first place."""
from __future__ import annotations

import contextlib
import io
from pathlib import Path

import pytest

from tests import test_profile_flows as flows
from tests.test_pack_profile import copy_profile
from tests.test_pult_data import _data, _report
from tools import run_pipeline, run_report

OWN = "Это проверка самого ревьюера: ошибки были только в его копии, в ваш файл они не попали."


@pytest.mark.parametrize("lines, canaries, at", [
    (["## Итог", "Кейсы: ревьюер нашёл 9 из 10 нарочно подложенных ошибок", "контрольных ошибок в виде ревьюера"], {"seeded": 10}, 1),
    (["## Итог", "> **Внимание: ревьюер пропустил 2 из 3 контрольных ошибок**"], {"seeded": 3}, 1),
    (["## Итог", "- поймано 3 из 3 контрольных ошибок"], {"seeded": 3}, 1),
    (["## Итог", "- ничего о них"], {"seeded": 3}, None),
    (["## Итог", "- поймано контрольных ошибок"], {"seeded": 0}, None),
    (["## Итог", "- поймано контрольных ошибок"], None, None),
], ids=["first-mention", "warning", "section", "no-mention", "none-planted", "no-canaries"])
def test_the_sentence_stands_once_at_the_first_line_of_the_planted_errors(lines: list[str], canaries: dict | None, at: int | None) -> None:
    said = run_report._own_check(list(lines), {"review_canaries": canaries})
    assert said == (lines if at is None else [*lines[:at], f"{lines[at]} {OWN}", *lines[at + 1:]])


def test_the_page_gets_the_sentence_where_errors_were_planted() -> None:
    assert _data()["says"]["own"] == OWN
    assert _data(report=_report(review_canaries=None))["says"]["own"] == ""
    template = (Path(__file__).resolve().parents[1] / "tools" / "pult_page.html").read_text(encoding="utf-8")
    assert "D.says.own" in template and OWN not in template  # the words are the data's


def test_the_report_of_an_accepted_run_says_it_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pack = copy_profile(tmp_path / "pack", "cases-only")
    run = flows._front(pack, tmp_path, "cases-only-v1", requirements=1)
    flows._cases_to_effective(pack, run)
    project, root = run["project"], run["run_root"]
    real = run_report.build_report  # the review of this flow plants nothing: the report is given the outcome of one that did
    planted = {"status": "ALL_CAUGHT", "seeded": 3, "caught": 3, "note": "поймано 3 из 3 контрольных ошибок"}

    def built(*args, **kwargs):
        report, warnings = real(*args, **kwargs)
        return {**report, "review_canaries": planted}, warnings

    monkeypatch.setattr(run_report, "build_report", built)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        run_pipeline.main(["finish", "--project", str(project), "--run", root.name])
        assert run_pipeline.main(["report", "--project", str(project), "--run", root.name]) == 0, out.getvalue()
    text = (root / "report.md").read_text(encoding="utf-8")
    assert text.count(OWN) == 1, text[:1500]


def test_the_page_calls_the_review_a_review_and_not_a_check() -> None:
    template = (Path(__file__).resolve().parents[1] / "tools" / "pult_page.html").read_text(encoding="utf-8")
    assert "кейсов прошли ревью" in template and "ошибок нашёл ревьюер" in template and "прошли проверку" not in template and "проверка нашла" not in template
