"""v0.11 В1, step 3: after a choice every place that offers a file for Zephyr names the file of the choice, says how many cases of how many are in it and
which were taken out, and offers no other; the file by the template of a choice is built and held like the file of the set."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import re
from pathlib import Path

import pytest

from tests.test_carry_flow import pack  # noqa: F401  (the fixture of the flow, taken by its name)
from tests.test_zephyr_what_to_load import KINDS, PLACES, STATES, _built_run, _page_lines, _section, _settings
from tools import run_pipeline, run_report, zephyr_template_export

NAMED = re.compile(r"[\w.\-]+?\.zephyr-(?:scale|import)(?:\.новые-\d+|\.выбор(?:-нов)?)?\.csv")


def _json(main, *argv: str) -> dict:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        main(list(argv))
    return json.loads(out.getvalue())


def _places(project: Path, root: Path, summary: dict) -> dict[str, str]:
    run_report.write_report(project, root.name)
    report = (root / "report.md").read_text(encoding="utf-8")
    return {"summary": summary.get("human_summary", ""), "files": _section(report, "Файлы для работы:"), "todo": _section(report, "## Что делать в Zephyr"),
            "page": "\n".join(_page_lines(root)), "key": json.dumps(summary.get("zephyr_file"), ensure_ascii=False)}


def _status(project: Path, root: Path) -> dict:
    return _json(run_pipeline.main, "status", "--project", str(project), "--run", root.name)


@pytest.fixture(scope="module", params=KINDS)
def walked(request: pytest.FixtureRequest, pack: Path, tmp_path_factory: pytest.TempPathFactory) -> tuple[str, Path, Path, dict]:  # noqa: F811  (the fixture of the flow)
    """A closed run of each kind with its first case taken out, through the three states of the template."""
    project, root = _built_run(request.param, pack, tmp_path_factory)
    _json(run_pipeline.main, "finish", "--project", str(project), "--run", root.name)
    skillsrc = project / ".skillsrc"
    before = skillsrc.read_bytes() if skillsrc.is_file() else None
    chosen = _json(run_pipeline.main, "select", "--project", str(project), "--run", root.name, "--drop", "1", "--yes")
    assert chosen["status"] == "ok" and chosen["written"], chosen
    said = {"none": _places(project, root, _status(project, root))}
    _settings(project)
    said["set"] = _places(project, root, _status(project, root))
    [scale] = [path for path in (root / "published").glob("*.zephyr-scale.выбор.csv")]
    made = _json(zephyr_template_export.main, "--project", str(project), "--run", root.name, "--cases", str(scale))
    assert made["status"] == "ok", made
    said["built"] = _places(project, root, _status(project, root))
    yield request.param, project, root, said
    if before is None:
        skillsrc.unlink()
    else:
        skillsrc.write_bytes(before)


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("state", STATES)
def test_each_place_offers_the_chosen_files_with_the_count_and_the_cases(walked: tuple, state: str, place: str) -> None:
    kind, _project, root, said = walked
    text = re.sub(r"`[^`]*`", "", said[state][place])  # the command that builds the file has its own paths: it advises nothing
    names = set(NAMED.findall(text))
    allowed = {f"zephyr-scale.выбор.csv", "zephyr-scale.выбор-нов.csv"} if state == "none" else {"zephyr-import.выбор.csv", "zephyr-import.выбор-нов.csv",
                                                                                                  *(("zephyr-scale.выбор.csv", "zephyr-scale.выбор-нов.csv") if state == "set" else ())}
    assert all(any(name.endswith(end) for end in allowed) for name in names), (kind, state, place, names, text)
    if names:
        assert "ТК-1" in text and re.search(r"\d+ из \d+ кейсов|ваш выбор, \d+ кейс", text), (kind, state, place, text)


def test_a_case_taken_out_by_the_person_is_no_gap_of_the_assembly(walked: tuple) -> None:
    from tools.assemble_sections import _facts, _uncovered
    from tools.pilot_state import as_recorded, derive_state, read_effective_canonical

    _kind, project, root, _said = walked
    with as_recorded(root):  # the settings of the template came after the run
        accepted = read_effective_canonical(root, derive_state(root)["attempts"][-1]["attempt_id"])["document"]
    fact = _facts(project, root.name)
    assert "ТК-1" in fact["chosen"] and fact.get("uncovered") == _uncovered(accepted).get("uncovered"), fact.get("uncovered")
    titles = [" ".join(case["title"].split()).casefold() for case in accepted["test_cases"]]
    assert fact.get("taken_out", []) == [titles[0]] * (titles.count(titles[0]) == 1), fact.get("taken_out")  # by it an older run of the document does not bring the case back


@pytest.mark.parametrize("state", STATES)
def test_the_key_of_the_choice_carries_its_words(walked: tuple, state: str) -> None:
    _kind, _project, _root, said = walked
    key = json.loads(said[state]["key"])
    assert key["choice"]["state"] == "applied" and "ТК-1" in key["choice"]["words"], key
    assert key["state"] == state


def test_the_file_by_the_template_of_a_choice_has_the_rows_of_the_chosen_cases(walked: tuple) -> None:
    _kind, _project, root, _said = walked
    [chosen] = (root / "published").glob("*.zephyr-scale.выбор.csv")
    [made] = (root / "published").glob("*.zephyr-import.выбор.csv")
    assert len(made.read_bytes().split(b"\r\n")) == len(chosen.read_bytes().split(b"\r\n"))


def test_a_changed_file_by_the_template_of_a_choice_is_not_offered(walked: tuple) -> None:
    """The record of the export changed to fit the changed file: the file is still the one of the choice only if the code derives it."""
    _kind, project, root, _said = walked
    [made] = (root / "published").glob("*.zephyr-import.выбор.csv")
    record = root / "zephyr-import.json"
    keep, kept = made.read_bytes(), record.read_bytes()
    made.write_bytes(keep + b"mine\r\n")
    record.write_text(json.dumps({**json.loads(kept), "output_sha256": "sha256:" + hashlib.sha256(made.read_bytes()).hexdigest()}), encoding="utf-8")
    try:
        key = _status(project, root)["zephyr_file"]
        assert key["state"] != "built", key
    finally:
        made.write_bytes(keep)
        record.write_bytes(kept)


def test_an_export_of_the_whole_set_does_not_make_the_file_of_the_choice_stale(walked: tuple) -> None:
    from tools.zephyr_template_export import export_import_csv

    _kind, project, root, _said = walked
    full = min((root / "published").glob("*.zephyr-scale.csv"), key=lambda path: len(path.name))
    export_import_csv(project, root.name, full)
    said = json.dumps(_status(project, root), ensure_ascii=False)
    assert "прежнему шаблону" not in said and "zephyr-import.выбор.csv" in said, said


def test_keeping_all_returns_the_file_of_the_set_built_by_the_template(walked: tuple) -> None:
    _kind, project, root, _said = walked
    said = _json(run_pipeline.main, "select", "--project", str(project), "--run", root.name, "--keep-all", "--yes")
    try:
        key = _status(project, root)["zephyr_file"]
        assert said["written"] and key["state"] == "built" and "choice" not in key and not key["file"].endswith(".выбор.csv"), (said, key)
    finally:
        _json(run_pipeline.main, "select", "--project", str(project), "--run", root.name, "--drop", "1", "--yes")
