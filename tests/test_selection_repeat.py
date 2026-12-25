"""v0.11 В1, step 4: a repeat that carries cases — or takes the whole set — of a run where the person took cases out keeps them out without a new «да», says it first
in the line of ``finish`` and in the report, and takes back nothing the carry did not carry unchanged."""
from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path

import pytest

from tests import test_profile_flows as flows
from tests.test_carry_flow import _accepted_by_review, _all_carried, _answered, pack  # noqa: F401  (the fixture of the flow, taken by its name)
from tools import case_selection, run_pipeline, run_report


def _command(*argv: str) -> dict:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        run_pipeline.main(list(argv))
    return json.loads(out.getvalue())


def _chosen(project: Path, root: Path, drop: str) -> None:
    said = _command("finish", "--project", str(project), "--run", root.name)
    assert said["status"] == "ok", said
    said = _command("select", "--project", str(project), "--run", root.name, "--drop", drop, "--yes")
    assert said["written"], said


def _source(pack: Path, folder: Path, drop: str) -> dict:  # noqa: F811  (the fixture of the flow)
    source = flows._front(pack, folder, "cases-only-v1", requirements=3)
    flows._cases_to_effective(pack, source)
    _chosen(source["project"], source["run_root"], drop)
    return source


def _finished(project: Path, root: Path) -> tuple[dict, str]:
    said = _command("finish", "--project", str(project), "--run", root.name)
    run_report.write_report(project, root.name)
    return said, (root / "report.md").read_text(encoding="utf-8")


def _titles(project: Path, root: Path) -> list[str]:
    found = case_selection.applied(project, root)
    assert found and "csv" in found, found
    return [label for label, _why in found["dropped"]]


def test_only_a_case_carried_as_it_was_keeps_its_place_out() -> None:
    dropped = {"kept": None, "edited": "дубль", "gone": None, "anew": "лишний"}
    now = {"kept": "x", "edited": "y2", "anew": "w"}
    carried = {"kept": "x", "edited": "y", "gone": "z"}
    assert case_selection.carried_drops(dropped, now, carried) == {"kept": None}


def test_a_repeat_after_an_edit_leaves_out_the_cases_carried_unchanged_and_only_those(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (the fixture of the flow)
    source = _source(pack, tmp_path_factory.mktemp("sel-edit"), "1,2")
    root, attempt_id = _answered(pack, source)  # requirement 2 is edited: its case is written anew, the two others are carried
    _accepted_by_review(pack, root, attempt_id)
    said, report = _finished(source["project"], root)
    assert said["human_summary"].startswith("Как в прошлый раз"), said
    assert _titles(source["project"], root) == ["ТК-1"]
    record = json.loads((root / "selection.json").read_text(encoding="utf-8"))
    assert record["source"] == source["run_root"].name and len(record["dropped"]) == 1
    [first] = [line for line in report.splitlines()[1:] if line][:1]
    assert first.startswith("Как в прошлый раз") and "ТК-1" in first, first


def test_a_repeat_of_the_same_set_keeps_the_choice(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (the fixture of the flow)
    source = _source(pack, tmp_path_factory.mktemp("sel-same"), "3")
    root, attempt_id = _all_carried(pack, source)
    _accepted_by_review(pack, root, attempt_id)
    said, _report = _finished(source["project"], root)
    assert said["human_summary"].startswith("Как в прошлый раз") and _titles(source["project"], root) == ["ТК-3"], said


def test_a_repeat_that_takes_the_whole_set_keeps_the_choice(tmp_path: Path) -> None:
    from tests.test_reuse_cases import _all, _follow, _source as taken

    source = taken(tmp_path)
    project = source["run_root"].parents[1]
    _chosen(project, source["run_root"], "1")
    followed = _follow(source)
    _all(followed)
    said, _report = _finished(project, followed["run_root"])
    assert said["human_summary"].startswith("Как в прошлый раз") and _titles(project, followed["run_root"]) == ["ТК-1"], said


def test_a_repeat_of_a_run_with_no_choice_has_none(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (the fixture of the flow)
    source = flows._front(pack, tmp_path_factory.mktemp("sel-none"), "cases-only-v1", requirements=3)
    flows._cases_to_effective(pack, source)
    _command("finish", "--project", str(source["project"]), "--run", source["run_root"].name)
    root, attempt_id = _all_carried(pack, source)
    _accepted_by_review(pack, root, attempt_id)
    said, _report = _finished(source["project"], root)
    assert not (root / "selection.json").exists() and "прошлый раз сняты" not in said["human_summary"], said


def test_a_repeat_chosen_again_replaces_what_was_carried(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (the fixture of the flow)
    source = _source(pack, tmp_path_factory.mktemp("sel-again"), "1")
    root, attempt_id = _all_carried(pack, source)
    _accepted_by_review(pack, root, attempt_id)
    _command("finish", "--project", str(source["project"]), "--run", root.name)
    said = _command("select", "--project", str(source["project"]), "--run", root.name, "--keep-all", "--yes")
    assert said["written"] and json.loads((root / "selection.json").read_bytes())["dropped"] == [], said


def _new_file(root: Path) -> str:
    [path] = (root / "published").glob("*.zephyr-scale.выбор-нов.csv")
    return path.read_text(encoding="utf-8-sig")


@pytest.mark.parametrize("asked", [("--keep-all",), ("--drop", "3")], ids=["every case back", "another case out"])
def test_a_case_brought_back_in_a_repeat_is_in_the_file_of_what_is_new(pack: Path, tmp_path_factory: pytest.TempPathFactory, asked: tuple[str, ...]) -> None:  # noqa: F811  (the fixture of the flow)
    source = _source(pack, tmp_path_factory.mktemp("sel-back"), "1")
    root, attempt_id = _answered(pack, source)  # the case of requirement 2 is written anew
    _accepted_by_review(pack, root, attempt_id)
    _finished(source["project"], root)
    said = _command("select", "--project", str(source["project"]), "--run", root.name, *asked, "--yes")
    assert [name in _new_file(root) for name in ("REQ-1", "REQ-2", "REQ-3")] == [True, True, False], said
    status = _command("status", "--project", str(source["project"]), "--run", root.name)["human_summary"]
    assert status in said["human_summary"] and "выбор-нов.csv (2 кейса)" in status and "Оба файла сразу не грузите" in status, said
    assert "выбор-нов.csv" in _finished(source["project"], root)[1]


def test_a_case_brought_back_in_a_repeat_of_the_whole_set_has_its_own_file(tmp_path: Path) -> None:
    from tests.test_reuse_cases import _all, _follow, _source as taken

    source = taken(tmp_path)
    project = source["run_root"].parents[1]
    _chosen(project, source["run_root"], "1")
    followed = _follow(source)
    _all(followed)
    _finished(project, followed["run_root"])
    said = _command("select", "--project", str(project), "--run", followed["run_root"].name, "--keep-all", "--yes")
    _said, report = _finished(project, followed["run_root"])
    assert "выбор-нов.csv (1 кейс)" in said["human_summary"] and "загрузите только возвращённое" in report and _new_file(followed["run_root"]), said


def test_finish_of_a_repeat_builds_the_file_of_the_choice_by_the_template(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (the fixture of the flow)
    from tests.test_finish_zephyr import _template_in
    from tools.zephyr_template_export import files_to_load

    source = _source(pack, tmp_path_factory.mktemp("sel-template"), "3")
    root, attempt_id = _all_carried(pack, source)
    _accepted_by_review(pack, root, attempt_id)
    _template_in(source["project"])
    said, report = _finished(source["project"], root)
    file = said["zephyr_file"]
    assert file["state"] == "built" and file["choice"]["state"] == "applied" and "command" not in file, said
    name = Path(files_to_load(file)[0]).name
    assert name.endswith(".zephyr-import.выбор.csv") and name in said["human_summary"] and name in report, said
    assert [path.name for path in sorted((root / "published").glob("*.zephyr-import*.csv"))] == [name]
