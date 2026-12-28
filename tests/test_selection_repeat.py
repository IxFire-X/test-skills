"""v0.11 В1, step 4: a repeat that carries cases — or takes the whole set — of a run where the person took cases out keeps them out without a new «да», says it first
in the line of ``finish`` and in the report, and takes back nothing the carry did not carry unchanged."""
from __future__ import annotations

import contextlib
import io
import json
import shutil
from pathlib import Path

import pytest

from tests import test_profile_flows as flows
from tests.test_carry_flow import _accepted_by_review, _all_carried, _answered, _by_code, _lines, _plan_from, _repeat, _stages, _written_by_model, pack  # noqa: F401  (the fixture of the flow, taken by its name)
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
    assert status in said["human_summary"] and "загрузить новые 2" in status, said  # the returned case and the one written anew
    report = _finished(source["project"], root)[1]
    assert "выбор-нов.csv` — новые из вашего выбора, 2 кейса." in report and "повторная загрузка создаёт дубли" in report, report


def test_after_a_choice_the_report_says_which_of_the_two_files_is_not_to_load(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (the fixture of the flow)
    source = _source(pack, tmp_path_factory.mktemp("sel-twin"), "1")
    root, attempt_id = _answered(pack, source)
    _accepted_by_review(pack, root, attempt_id)
    report = _finished(source["project"], root)[1]
    [twin] = (root / "published").glob("*.zephyr-scale.новые-1.csv")
    assert twin.read_text(encoding="utf-8-sig") == _new_file(root) and twin.name not in report
    assert "- CSV без слова «выбор» в имени не грузите: в них набор без вашего выбора." in report.splitlines(), report  # a line of its own: the line of the file names every case taken out


def test_a_repeat_with_nothing_taken_out_names_the_files_of_status_when_asked_for_every_case(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (the fixture of the flow)
    source = flows._front(pack, tmp_path_factory.mktemp("sel-already"), "cases-only-v1", requirements=3)
    flows._cases_to_effective(pack, source)
    _finished(source["project"], source["run_root"])
    root, attempt_id = _answered(pack, source)
    _accepted_by_review(pack, root, attempt_id)
    finished, report = _finished(source["project"], root)
    said = _command("select", "--project", str(source["project"]), "--run", root.name, "--keep-all")["human_summary"]
    assert said.startswith("Все кейсы и так в файле. ") and finished["human_summary"] in said and "загрузить новые 1" in said, said
    assert "новые-1.csv` — только новые, 1 кейс." in report, report


def test_a_case_an_earlier_file_held_is_not_offered_as_new_when_it_is_brought_back(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (the fixture of the flow)
    first = flows._front(pack, tmp_path_factory.mktemp("sel-loaded"), "cases-only-v1", requirements=3)
    flows._cases_to_effective(pack, first)
    _finished(first["project"], first["run_root"])  # the whole set is loaded
    second, attempt_id = _answered(pack, first)  # the case of requirement 2 is written anew
    _accepted_by_review(pack, second, attempt_id)
    _chosen(first["project"], second, "1,2")  # 1 is in Zephyr already, 2 never was
    third, attempt_id = _repeat(pack, {"project": first["project"], "run_root": second}, _lines(2, 3))
    assert _plan_from(pack, third, {"run_root": second})[0] == 0
    [stage] = _stages(third, attempt_id).values()
    _written_by_model(pack, third, attempt_id, stage, 3)
    _accepted_by_review(pack, third, attempt_id)
    _finished(first["project"], third)
    shutil.rmtree(second)  # the folder of an earlier run is the person's to delete
    _command("select", "--project", str(first["project"]), "--run", third.name, "--keep-all", "--yes")
    assert [name in _new_file(third) for name in ("REQ-1", "REQ-2", "REQ-3")] == [False, True, True]
    again = _command("select", "--project", str(first["project"]), "--run", third.name, "--keep-all")
    assert again["human_summary"].startswith("Все кейсы и так в файле. ") and "Записать?" not in again["human_summary"], again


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
    new = "выбор-нов.csv` — новые из вашего выбора, 1 кейс."
    assert "загрузить новые 1" in said["human_summary"] and new in report and _new_file(followed["run_root"]), said
    built = run_report.build_report(project, followed["run_root"].name)[0]
    assert any("Что из него грузить — ниже, в „Что делать в Zephyr“" in line for line in run_report.zephyr_lines(built)), run_report.zephyr_lines(built)  # the page says which in the section
    assert "Верните из архива Zephyr" not in report.split("### А. ")[1].split("### Б. ")[0], report  # it was in no file that could be loaded
    assert "Возвращены все кейсы" in case_selection.page_choice(project, followed["run_root"])["note"]


def test_finish_of_a_repeat_builds_the_file_of_the_choice_by_the_template(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (the fixture of the flow)
    from tests.test_finish_zephyr import _template_in
    from tools.zephyr_template import files_to_load

    source = _source(pack, tmp_path_factory.mktemp("sel-template"), "3")
    root, attempt_id = _all_carried(pack, source)
    _accepted_by_review(pack, root, attempt_id)
    _template_in(source["project"])
    said, report = _finished(source["project"], root)
    file = said["zephyr_file"]
    assert file["state"] == "built" and file["choice"]["state"] == "applied" and "command" not in file, said
    name = Path(files_to_load(file)[0]).name
    assert name.endswith(".zephyr-import.выбор.csv") and name in report, said
    assert [path.name for path in sorted((root / "published").glob("*.zephyr-import*.csv"))] == [name]


def _scoped_repeat(pack: Path, source: dict, out: int) -> tuple[Path, list[str]]:  # noqa: F811  (the fixture of the flow)
    """A finished repeat of *source* on the same document whose scope the person cut by the requirement *out*, and the lines of its report."""
    root, attempt_id = _repeat(pack, source, _lines(), tail="\n")
    code, asked = flows._api(pack, "prepare", "--run-root", str(root), "--stage", "scope")
    assert code == 0, asked
    flows._put(Path(asked["result"]["answer_slot"]), {"decision": "exclude", "excluded": [f"SREQ-{out:04}"], "reason": "другой раздел"})
    code, taken = flows._api(pack, "submit", "--run-root", str(root), "--stage", "scope")
    assert code == 0, taken
    assert _plan_from(pack, root, source)[0] == 0
    for stage in _stages(root, attempt_id).values():
        _by_code(pack, root, source, stage)
    _accepted_by_review(pack, root, attempt_id)
    return root, _finished(source["project"], root)[1].splitlines()


def test_a_case_taken_out_before_is_not_in_force_out_of_the_scope(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (the fixture of the flow)
    source = _source(pack, tmp_path_factory.mktemp("sel-scope"), "3: неверный")
    _root, lines = _scoped_repeat(pack, source, 3)
    assert "- «Проверка» (прежний ТК-3) — вы сняли его как «неверный»" in lines, lines
    assert not any("вне охвата этого прогона" in line for line in lines), lines


def test_a_case_that_stays_in_force_out_of_the_scope_is_said_beside_another_taken_out(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (the fixture of the flow)
    source = _source(pack, tmp_path_factory.mktemp("sel-scope-two"), "1")
    _root, lines = _scoped_repeat(pack, source, 3)
    assert "1 прежний кейс вне охвата этого прогона не трогайте." in lines, lines
    assert not any("— вы сняли" in line for line in lines), lines  # 1 is carried: the choice of this run says it


def test_a_case_taken_out_before_is_not_to_be_looked_for_where_its_requirement_changed(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (the fixture of the flow)
    source = _source(pack, tmp_path_factory.mktemp("sel-changed"), "2")
    root, attempt_id = _answered(pack, source)
    _accepted_by_review(pack, root, attempt_id)
    lines = _finished(source["project"], root)[1].splitlines()
    assert "- «Проверка» (прежний ТК-2)" in lines, lines
    assert not any("Проверьте" in line for line in lines), lines


def test_a_case_an_earlier_file_held_is_to_archive_and_not_in_force_out_of_the_scope(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (the fixture of the flow)
    first = flows._front(pack, tmp_path_factory.mktemp("sel-scope-loaded"), "cases-only-v1", requirements=3)
    flows._cases_to_effective(pack, first)
    _finished(first["project"], first["run_root"])  # the whole set is loaded
    second, attempt_id = _all_carried(pack, first)
    _accepted_by_review(pack, second, attempt_id)
    _chosen(first["project"], second, "3")
    _root, lines = _scoped_repeat(pack, {"project": first["project"], "run_root": second}, 3)
    assert any("Вы сняли без причины — 1 кейс" in line for line in lines) and "- «Проверка» (прежний ТК-3)" in lines, lines  # by the repeat between: not «leave it, out of the scope»
    assert any("Сняли как повтор — оставьте; как неверный или лишний — в архив." in line for line in lines), lines
    assert not any("вне охвата этого прогона" in line for line in lines), lines


def test_a_case_taken_out_before_and_written_anew_is_said_to_be_back(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (the fixture of the flow)
    source = _source(pack, tmp_path_factory.mktemp("sel-again"), "1, 2")
    root, attempt_id = _answered(pack, source)  # requirement 2 is edited: of the two cases taken out one carries, the other is written anew
    _accepted_by_review(pack, root, attempt_id)
    said, _report = _finished(source["project"], root)
    first = said["human_summary"].splitlines()[0]
    assert "сняты: ТК-1" in first and "Кейс ТК-2 «" in first and "вы снимали. Его требование изменилось, кейсы по нему написаны заново. Если такой же снова в файле и не нужен, снимите его ещё раз." in first, said
