"""The words a person reads when they come to a second run: what a repeat takes, why it took nothing, why «дополни набор» refuses, what the line about the code counts."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests import test_profile_flows as flows
from tests.helpers_project import csv_project
from tests.helpers_run import csv_scan
from tests.test_carry_flow import pack  # noqa: F401  (the fixture of the flow, taken by its name)
from tests.test_complement import _source
from tests.test_pult_data import FOUR, _document, _facts, _pair
from tools import complement, fixes, run_pipeline, run_scan
from tools.clock import local_day
from tools.command_text import HostStop

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "projects" / "python-pytest"
DOC = "docs/requirements.md"


# ---- a file of cases with no Key ------------------------------------------------------------------------------------------------------

def test_a_file_without_a_key_promises_no_carry(tmp_path: Path) -> None:
    said = run_scan.check_cases(csv_project(tmp_path), "cases/zephyr.csv")[2]
    assert "нет ни одного Key" in said and "найдёт сам" not in said, said
    assert said.endswith("Эти кейсы уже в Zephyr? Остановите меня и дайте выгрузку: иначе переписанные и новые лягут копиями. Ещё не в Zephyr — продолжаю"), said


# ---- the file the package wrote, given back as an export ------------------------------------------------------------------------------

OF_THE_PACKAGE = ("Это файл самого Камертона, а не выгрузка из Zephyr. Набор уже в Zephyr — дайте выгрузку из Zephyr. "
                  "Ещё нет — скопируйте файл рядом с документом и назовите новый путь")


@pytest.mark.parametrize(("path", "own"), [(".pilot-runs/0f1e2d3c/published/TCDOC-req.zephyr-scale.csv", True),
                                           (".pilot-runs/assembled/sections-ab.zephyr-scale.csv", True),
                                           (".pilot-runs/0f1e2d3c/moi.csv", False)])
def test_a_file_of_the_package_is_named_as_its_own(path: str, own: bool) -> None:
    stop = run_scan.cases_csv_stop(path, "исключён правилом pipeline-state-root-v1: служебная папка прогонов")
    said = fixes.human_for(stop.code, stop.cause)
    assert (said == OF_THE_PACKAGE) is own and ".pilot-runs" in str(stop) and "скопируйте" in fixes.fix_for(stop.code, stop.cause), said


# ---- the fork of a second run -----------------------------------------------------------------------------------------------------------

def _asked(pack: Path, project: Path, *flags: str) -> dict:  # noqa: F811 — the fixture's name
    code, scanned = flows._scan(pack, "--project", str(project), "--docs", DOC, "--profile", "cases-only-v1", "--new-run", *flags)
    assert code == 0, scanned
    return scanned


def test_a_second_run_that_carries_nothing_asks_before_it_writes(pack: Path, without_code: Path) -> None:  # noqa: F811 — the fixture
    [first] = [path for path in (without_code / ".pilot-runs").iterdir() if (path / "published").is_dir()]
    last = json.loads((first / "events.jsonl").read_text(encoding="utf-8").splitlines()[-1])["observed_at"]
    day = "{2}.{1}".format(*local_day(last).split("-"))  # the day the run ended, by the clock of the person
    project = _code_came(without_code)
    flows._skillsrc(project, None)  # written anew with the module of the code
    said = _asked(pack, project, "--module", "python-pytest").get("human_summary")
    assert said == (f"По этому документу уже есть набор: прогон {first.name[:8]} от {day}, 1 кейс. Прежние кейсы не переносятся: в прошлый раз шли без кода. Напишу набор заново. "
                    "Если прежний набор уже в Zephyr, решите, что с ним: сохранить и добавить новое — скажите „сравни с прежним набором и оставь только новое“: повторы сниму я, снятое "
                    "покажу; сохранить и переписать устаревшее — остановите меня и дайте выгрузку из Zephyr: „обнови кейсы из <выгрузка> по <документ>“ (новых проверок по коду этот путь "
                    "не пишет); заменить — после загрузки нового уберёте все прежние в архив, и проверки прежнего набора, которых нет в новом, пропадут")


def test_a_repeat_that_takes_the_cases_asks_nothing(pack: Path, without_code: Path) -> None:  # noqa: F811 — the fixture
    assert "human_summary" not in _asked(pack, without_code)


def test_a_first_run_says_not_a_word_of_it(pack: Path, tmp_path: Path) -> None:  # noqa: F811 — the fixture
    project = flows._front(pack, tmp_path, "cases-only-v1", code_of_project=False)["project"]  # an earlier run with no accepted set
    scanned = _asked(pack, project)
    assert "human_summary" not in scanned and "уже есть набор" not in str(scanned), scanned
    shutil.rmtree(project / ".pilot-runs")  # and the very first one
    assert "human_summary" not in _asked(pack, project)


# ---- the run before had no code -------------------------------------------------------------------------------------------------------

@pytest.fixture
def without_code(pack: Path, tmp_path: Path) -> Path:  # noqa: F811 — the fixture
    """A project of documents alone with one accepted run of cases; the code comes into it after."""
    run = flows._front(pack, tmp_path, "cases-only-v1", code_of_project=False)
    flows._cases_to_effective(pack, run)
    return run["project"]


def _code_came(project: Path) -> Path:
    shutil.copytree(FIXTURE / "src", project / "src")
    shutil.copy(FIXTURE / "pyproject.toml", project / "pyproject.toml")
    return project


@pytest.mark.parametrize("named", ["module", "folder", "module in a folder"])
def test_code_that_came_after_is_said_as_it_is(pack: Path, without_code: Path, named: str) -> None:  # noqa: F811 — the fixture
    project, flags = without_code, ("--target", "src")
    if named == "module in a folder":  # the module of the code is another one than the module of the documents
        _code_came(project / "backend")
        flows._skillsrc(project, None)
        written = (project / ".skillsrc").read_text(encoding="utf-8")
        (project / ".skillsrc").write_text(written.replace('"root": "."', '"root": "backend"'), encoding="utf-8")
        flags = ("--module", "python-pytest")
    else:
        _code_came(project)
        if named == "module":  # the .skillsrc written anew names a module of the code
            flows._skillsrc(project, None)
            flags = ("--module", "python-pytest")
    code, scanned = flows._scan(pack, "--project", str(project), "--docs", DOC, "--profile", "cases-only-v1", "--new-run", *flags)
    assert code == 0, scanned
    cases = scanned["reuse"].get("cases") or scanned["reuse"]
    assert cases["code"] == "CODE_ADDED" and cases["reason"].endswith("в прошлый раз шли без кода"), scanned["reuse"]


def test_a_new_file_beside_documents_alone_is_no_code(pack: Path, without_code: Path) -> None:  # noqa: F811 — the fixture
    project = without_code
    (project / "docs" / "notes.md").write_text("Заметка.\n", encoding="utf-8")
    code, scanned = flows._scan(pack, "--project", str(project), "--docs", DOC, "--profile", "cases-only-v1", "--new-run")
    assert code == 0 and "без кода" not in str(scanned.get("reuse")), scanned


def test_scan_says_what_ready_says_of_code_it_does_not_read(pack: Path, without_code: Path) -> None:  # noqa: F811 — the fixture
    project = _code_came(without_code)
    code, scanned = flows._scan(pack, "--project", str(project), "--docs", DOC, "--profile", "cases-only-v1", "--new-run")
    assert code == 0, scanned
    [said] = [line for line in scanned["warnings"] if "только документы" in line]
    assert said.endswith("назовите папку: «Код: <папка>»") and "init_skillsrc" not in said, said


# ---- «дополни набор» ------------------------------------------------------------------------------------------------------------------

def test_the_run_by_an_export_is_refused_with_the_reason_and_a_way_out(pack: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811 — the fixture
    project = csv_project(tmp_path)
    _code, first = csv_scan(project, monkeypatch, profile="cases-only-v1")
    run_id = Path(first["run_root"]).name
    code, refused = flows._scan(pack, "--project", str(project), "--complement", run_id, "--new-run")
    assert code == 2 and refused["code"] == complement.NOT_ACCEPTED, refused
    assert refused["human"].startswith(f"К прогону {run_id[:8]} по вашей выгрузке проверки не дописываются.") and "в Zephyr сами" in refused["human"], refused
    assert run_id[:8] in refused["message"] and "выгрузк" in refused["message"], refused


def test_an_accepted_run_by_an_export_says_it_has_a_set(pack: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811 — the fixture
    run = _source(pack, tmp_path, requirements=1)
    monkeypatch.setattr(complement, "kind_refused", lambda _run: complement.BY_EXPORT)
    with pytest.raises(complement.ComplementRefused) as refused:
        complement.read_source(run["project"], run["run_root"].name)
    assert (refused.value.cause, refused.value.run, refused.value.has_set) == ("export", run["run_root"].name, True)


@pytest.mark.parametrize("has_set, taken", [(True, None), (False, "b" * 32)], ids=["a set of an export", "an export that left no set"])
def test_without_a_number_a_newer_set_of_an_export_is_not_passed_over(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, has_set: bool, taken: str | None) -> None:
    newest, older = "a" * 32, "b" * 32

    def read(_project: Path, run_id: str) -> tuple:
        if run_id == newest:
            raise complement.ComplementRefused(complement.NOT_ACCEPTED, "по выгрузке", cause="export", run=newest, has_set=has_set)
        return {}, {}, {}

    monkeypatch.setattr(run_pipeline, "read_source", read)
    monkeypatch.setattr("tools.open_runs.closed_cases", lambda _project: [newest, older])
    if taken:
        assert run_pipeline._named_source(tmp_path, complement.LAST)[0] == taken
    else:
        with pytest.raises(HostStop) as refused:
            run_pipeline.adopt(tmp_path, SimpleNamespace(complement=complement.LAST))
        assert (refused.value.run, refused.value.cause) == (newest, "export")


def test_without_a_number_the_refusal_of_a_changed_project_names_the_run(pack: Path, tmp_path: Path) -> None:  # noqa: F811 — the fixture
    run = _source(pack, tmp_path, requirements=1)
    with (run["project"] / DOC).open("a", encoding="utf-8") as document:
        document.write("REQ-9 Пользователь выходит.\n")
    code, refused = flows._scan(pack, "--project", str(run["project"]), "--complement", "--new-run")
    assert code == 2 and refused["code"] == complement.CHANGED, refused
    name = run["run_root"].name[:8]
    assert refused["human"].startswith(f"Набор прогона {name} написан по прежнему состоянию проекта") and "обнови кейсы из" in refused["human"], refused
    assert name in refused["message"], refused


# ---- the line about the code ----------------------------------------------------------------------------------------------------------

def test_cases_outside_the_documents_are_no_requirements_of_the_document() -> None:
    document = _document([*FOUR, ("TC-5", ["SREQ-CSV-7"], ["positive"], "LOW"), ("TC-6", ["SREQ-CSV-8"], ["positive"], "LOW")])
    for row in document["source_requirements"][4:]:
        row["provenance"] = [f"cases/zephyr.csv:{row['display_order']}"]  # the requirement code makes for a case «вне документов» stands in the file of cases
    facts = _facts(document=document, notes=[_pair("SREQ-1")])
    assert "в 1 требовании из 4 (U01)" in facts["summary"]["code"]["line"], facts["summary"]["code"]["line"]
    assert facts["summary"]["scope"]["requirements"] == 4


def test_a_run_with_no_document_requirement_counts_the_ones_it_has() -> None:
    facts = _facts([("TC-5", ["SREQ-CSV-7"], ["positive"], "LOW")])
    assert facts["summary"]["scope"]["requirements"] == 1


def test_the_request_to_keep_only_the_new_starts_no_run_where_the_set_is_already_written() -> None:
    text = (flows.ROOT / "skills" / "orchestrate" / "references" / "requests.md").read_text(encoding="utf-8")
    [line] = [row for row in text.splitlines() if row.startswith("- «сравни с прежним набором и оставь только новое»")]
    written, otherwise = line.split("; else ")
    assert "do not start a new run" in written and "references/select.md" in written and "--reference" not in written, written
    assert "a new run with `--reference" in otherwise and "name only the file of the choice" in otherwise, otherwise


def test_how_to_use_says_that_a_written_set_needs_no_new_run_to_lose_its_repeats() -> None:
    how_to = " ".join((flows.ROOT / "HOW-TO-USE.md").read_text(encoding="utf-8").split())
    assert "Если набор уже написан заново — снимет повторы в нём, без нового прогона." in how_to


def test_how_to_use_says_when_the_person_hears_that_nothing_is_taken() -> None:
    how_to = " ".join((flows.ROOT / "HOW-TO-USE.md").read_text(encoding="utf-8").split())
    assert ("агент скажет это до того, как начнёт писать, когда пакет знает это заранее (в прошлый раз шли без кода, изменился код, взят другой модуль); "
            "если выяснится после разбора документа — в итоговом отчёте, раздел „Что делать в Zephyr“.") in how_to
