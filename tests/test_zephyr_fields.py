"""0.10.1 I6: the package says what the fields of Zephyr are, where a person stumbles — in the answer of finish and status, in the report, in the answer of the export.

Three states of one run: the template is not set (the file for Zephyr has empty fields), it is set and the file by it is not built, it is built.
The key ``zephyr_file`` carries the state in both modes; the words of a person are made from it."""
from __future__ import annotations

import csv
import io
import json
import sys
from pathlib import Path

import pytest

from tests.test_review_canaries import _answer, _generated_run, _open, _select
from tests.test_zephyr_template import _cases_only_run, _template_bytes
from tools import cases_import, run_pipeline, run_report
from tools.load_advice import load_advice
from tools.zephyr_template import files_to_load
from tools.zephyr_csv import detect_delimiter

NONE_WORDS = ("Если ваш Zephyr требует при создании кейса заполнить свои поля (АС, Команда…), файл он не примет: пакет не знает, что в них писать, и оставляет их пустыми. Создайте в Zephyr пустой кейс с заполненными "
              "обязательными полями, выгрузите его в CSV, положите в проект и скажите агенту: «возьми поля Zephyr из файла <путь>».")
WHOLE = {"outcome": "ACCEPTED_WHOLE", "generated": 12, "accepted": 12, "removed": 0}
PARTIAL = {"outcome": "PARTIAL", "generated": 12, "accepted": 9, "removed": 3}
LOOK_FIRST = "Перед загрузкой просмотрите кейсы: ревьюер не нашёл ни одной из 2 нарочно подложенных ошибок."  # what the reviewer of ``_reviewed`` leaves
CSV = "p/x.zephyr-scale.csv"
IMPORT = "p/x.zephyr-import.csv"
NONE = {"state": "none", "file": CSV}
SET = {"state": "set", "template": "zephyr/stubs.csv", "file": CSV, "import_file": IMPORT, "command": "COMMAND"}
BUILT = {"state": "built", "template": "zephyr/stubs.csv", "file": IMPORT}


def _said(acceptance: dict, zephyr: dict | None, **more) -> str:
    return run_pipeline.human_summary(acceptance, CSV, True, zephyr=zephyr, **more)


# --- the words of finish and status ----------------------------------------------------------------------------------------------------------------

def test_a_whole_set_without_a_template_says_the_fields_are_empty_and_what_to_do() -> None:
    assert _said(WHOLE, NONE) == f"Кейсы приняты (12 из 12), файл для Zephyr готов: {CSV}. {NONE_WORDS}"


def test_a_partial_set_without_a_template_says_it_after_the_rejected_file() -> None:
    assert _said(PARTIAL, NONE).endswith(f"отклонённые — p/x.REJECTED-CASES.html. {NONE_WORDS}")


def test_a_set_with_a_template_not_built_names_the_file_by_the_template_and_no_command() -> None:
    text = _said(WHOLE, SET)
    assert text == (f"Кейсы приняты (12 из 12). Набор для импорта в Zephyr: {IMPORT} (поля — из шаблона zephyr/stubs.csv). "
                    f"Его ещё нет: агент соберёт его следующим шагом. Файл {CSV} не грузите: поля в нём пустые.")
    assert "COMMAND" not in text


def test_a_template_the_text_cannot_show_is_not_named() -> None:
    text = _said(WHOLE, {**SET, "template": None})
    assert f"Набор для импорта в Zephyr: {IMPORT} (поля — из вашего шаблона). Его ещё нет:" in text


def test_a_built_file_is_the_file_to_load_and_the_scale_file_is_not_named() -> None:
    assert _said(WHOLE, BUILT) == f"Кейсы приняты (12 из 12), файл для Zephyr готов: {IMPORT} (поля — из шаблона zephyr/stubs.csv)."
    assert CSV not in _said(PARTIAL, BUILT) and f"{IMPORT} (поля — из шаблона zephyr/stubs.csv), отклонённые — p/x.REJECTED-CASES.html." in _said(PARTIAL, BUILT)


SECOND = ("p/x.zephyr-scale.новые-3.csv", 3)
NEW_SCALE, NEW_IMPORT = SECOND[0], "p/x.zephyr-import.новые-3.csv"
TWO = ("Что грузить в Zephyr — выберите свой случай:\n- Последний раз грузили по прогону a от 17.12.2026 — грузите только новое: {new} (3 кейса).\n"
       "- Кейсы по этому документу в Zephyr ещё не грузили — загрузите этот файл целиком: {whole}. Загруженное раньше он не заменяет.\nЗагрузите один раз: повторная загрузка создаёт дубли.")


def test_the_two_files_of_a_repeat_are_the_files_by_the_template_where_it_is_set() -> None:
    none, built = {**NONE, "new_file": NEW_SCALE}, {**BUILT, "new_file": NEW_IMPORT}
    only_set = {**SET, "new_file": NEW_SCALE, "new_import_file": NEW_IMPORT}

    def said(zephyr: dict) -> str:
        return _said(WHOLE, zephyr, rows=load_advice(files_to_load(zephyr)[0], base="a, 17.12.2026", new=(files_to_load(zephyr)[1], 3)))

    assert said(none) == f"Кейсы приняты (12 из 12).\n{TWO.format(new=NEW_SCALE, whole=CSV)} {NONE_WORDS}"
    assert said(built) == f"Кейсы приняты (12 из 12).\n{TWO.format(new=NEW_IMPORT, whole=IMPORT)}"
    assert said(only_set) == ("Кейсы приняты (12 из 12).\n"  # that the files are not there yet is said before the rows that name them
                              f"Файлов по шаблону ещё нет: агент соберёт их следующим шагом. Файлы {CSV} и {NEW_SCALE} не грузите: поля в них пустые.\n"
                              f"{TWO.format(new=NEW_IMPORT, whole=IMPORT)}")


def test_a_repeat_taken_in_part_names_the_rejected_before_the_rows() -> None:
    first = _said(PARTIAL, BUILT, rows=load_advice(IMPORT, base="a, 17.12.2026")).splitlines()[0]
    assert first.endswith(", отклонённые — p/x.REJECTED-CASES.html."), first


def test_no_file_no_words_about_its_fields() -> None:
    rework = {"outcome": "REWORK", "reason": "OVER_SHARE", "generated": 12, "accepted": 0, "removed": 5}
    assert run_pipeline.human_summary(rework, None, False, zephyr=NONE) == run_pipeline.human_summary(rework, None, False)
    assert run_pipeline.human_summary(WHOLE, CSV, False, zephyr=NONE) == run_pipeline.human_summary(WHOLE, CSV, False)


# --- the state of the run -------------------------------------------------------------------------------------------------------------------------

def _rel(project: Path, path: Path) -> str:
    return path.relative_to(project).as_posix()


def _no_template(project: Path) -> None:
    settings = json.loads((project / ".skillsrc").read_text(encoding="utf-8"))
    settings.pop("projection", None)
    (project / ".skillsrc").write_text(json.dumps(settings), encoding="utf-8")


def _state(project: Path, run_root: Path, bundle: Path) -> dict | None:
    from tools.zephyr_template_export import zephyr_file

    return zephyr_file(project, run_root, bundle)


def test_no_template_is_the_state_none_with_the_file_to_load(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, bundle = _cases_only_run(tmp_path, capsys)
    _no_template(project)
    assert _state(project, run_root, bundle) == {"state": "none", "file": _rel(project, bundle)}


def _fields_written(bundle: Path, but: str | None) -> None:
    """The fields of Zephyr in every case of the file, as the person's own CSV keeps them — all of them, or all but *but*."""
    text = bundle.read_text(encoding="utf-8-sig")
    delimiter = detect_delimiter(text)
    head, *rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    for row in rows:
        for field in ("АС", "Вид тестирования", "Команда", "Приоритет теста"):
            if row[head.index("Name")] and field != but:
                row[head.index(field)] = "x"
    out = io.StringIO()
    csv.writer(out, delimiter=delimiter).writerows([head, *rows])
    bundle.write_text(out.getvalue(), encoding="utf-8")


@pytest.mark.parametrize("missing", [None, "Команда"])
def test_a_file_whose_cases_have_the_fields_says_they_are_filled(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, missing: str | None) -> None:
    project, run_root, bundle = _cases_only_run(tmp_path, capsys)
    monkeypatch.setattr(cases_import, "cases_path", lambda _root: "qa/given.csv")  # a run of --cases: the fields are those of the person's file
    _no_template(project)
    _fields_written(bundle, missing)
    assert _state(project, run_root, bundle).get("filled", False) is (missing is None)


def test_a_run_without_the_cases_of_a_file_is_not_asked_about_the_fields(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, bundle = _cases_only_run(tmp_path, capsys)
    _no_template(project)
    _fields_written(bundle, None)
    assert "filled" not in _state(project, run_root, bundle)


def test_nothing_is_said_of_empty_fields_where_they_are_filled() -> None:
    assert _said(WHOLE, {**NONE, "filled": True}) == f"Кейсы приняты (12 из 12), файл для Zephyr готов: {CSV}."
    assert run_report._zephyr_bullets({"zephyr_file": {**NONE, "filled": True}}, WHOLE) == ["- Набор для импорта в Zephyr: published/x.zephyr-scale.csv (12 кейсов)"]


def test_a_template_without_the_file_by_it_is_the_state_set_with_the_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools.run_scan import printed

    project, run_root, bundle = _cases_only_run(tmp_path, capsys)
    found = _state(project, run_root, bundle)
    command = (f"{printed(sys.executable)} -m tools.zephyr_template_export --project {printed(project.resolve())} --run {run_root.name} --cases {printed(bundle)}")
    assert found == {"state": "set", "template": "zephyr/stubs.csv", "file": _rel(project, bundle),
                     "import_file": _rel(project, bundle).replace(".zephyr-scale.csv", ".zephyr-import.csv"), "command": command}


def _built(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> tuple[Path, Path, Path]:
    from tools.zephyr_template_export import export_import_csv

    project, run_root, bundle = _cases_only_run(tmp_path, capsys)
    export_import_csv(project, run_root.name, bundle)
    return project, run_root, bundle


def test_the_file_by_the_template_is_the_state_built_and_the_file_to_load(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, bundle = _built(tmp_path, capsys)
    assert _state(project, run_root, bundle) == {"state": "built", "template": "zephyr/stubs.csv",
                                                 "file": _rel(project, bundle).replace(".zephyr-scale.csv", ".zephyr-import.csv")}


def test_a_template_changed_after_the_build_makes_the_file_not_built(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, bundle = _built(tmp_path, capsys)
    (project / "zephyr" / "stubs.csv").write_bytes(_template_bytes(row=["", "Заглушка", "АС-1", "Да", "Другое", "Команда Бета", "Low", "Черновик", "5"]))
    assert _state(project, run_root, bundle)["state"] == "set"


def test_another_template_in_the_settings_after_the_build_makes_the_file_not_built(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, bundle = _built(tmp_path, capsys)
    (project / "zephyr" / "other.csv").write_bytes(_template_bytes())
    settings = json.loads((project / ".skillsrc").read_text(encoding="utf-8"))
    settings["projection"] = {"zephyr": {"template": "zephyr/other.csv"}}
    (project / ".skillsrc").write_text(json.dumps(settings), encoding="utf-8")
    found = _state(project, run_root, bundle)
    assert found["state"] == "set" and found["template"] == "zephyr/other.csv"


def test_the_file_without_the_record_of_the_export_is_not_built(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, bundle = _built(tmp_path, capsys)
    (run_root / "zephyr-import.json").unlink()
    assert _state(project, run_root, bundle)["state"] == "set"


def test_the_record_without_the_file_is_not_built(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, bundle = _built(tmp_path, capsys)
    bundle.with_name(bundle.name.replace(".zephyr-scale.csv", ".zephyr-import.csv")).unlink()
    assert _state(project, run_root, bundle)["state"] == "set"


def test_a_path_in_the_record_is_not_the_path_of_the_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, bundle = _built(tmp_path, capsys)
    record = json.loads((run_root / "zephyr-import.json").read_text(encoding="utf-8"))
    (run_root / "zephyr-import.json").write_text(json.dumps({**record, "output": str(project / "elsewhere.csv")}), encoding="utf-8")
    assert _state(project, run_root, bundle)["file"] == _rel(project, bundle).replace(".zephyr-scale.csv", ".zephyr-import.csv")


def test_a_template_path_that_looks_like_a_secret_is_not_named(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, bundle = _cases_only_run(tmp_path, capsys)
    token = "gh" + "p_" + "A1b2C3d4E5f6G7h8J9k0L1m2"  # a token by its signature, built in pieces
    (project / "zephyr" / f"{token}.csv").write_bytes(_template_bytes())
    settings = json.loads((project / ".skillsrc").read_text(encoding="utf-8"))
    settings["projection"] = {"zephyr": {"template": f"zephyr/{token}.csv"}}
    (project / ".skillsrc").write_text(json.dumps(settings), encoding="utf-8")
    found = _state(project, run_root, bundle)
    assert found["state"] == "set" and found["template"] is None and token not in json.dumps(found) + _said(WHOLE, found)


def test_settings_that_do_not_read_say_nothing_about_the_fields(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, bundle = _cases_only_run(tmp_path, capsys)
    (project / ".skillsrc").write_text("{not json", encoding="utf-8")
    assert _state(project, run_root, bundle) is None


# --- finish, status and the export ----------------------------------------------------------------------------------------------------------------

def _command(capsys: pytest.CaptureFixture[str], *argv: str) -> dict:
    run_pipeline.main(list(argv))
    return json.loads(capsys.readouterr().out)


def _reviewed(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, tuple[str, ...]]:
    run = _generated_run(tmp_path)
    _open(run, monkeypatch)
    _select(run, _answer(run, "ПРИНЯТО"))
    capsys.readouterr()
    project, root = run["run_root"].parents[1], run["run_root"]
    return project, root, ("--project", str(project), "--run", root.name)


def _put_template(project: Path) -> None:
    (project / "zephyr").mkdir(exist_ok=True)
    (project / "zephyr" / "stubs.csv").write_bytes(_template_bytes())
    settings = json.loads((project / ".skillsrc").read_text(encoding="utf-8"))
    settings["projection"] = {"zephyr": {"template": "zephyr/stubs.csv"}}
    (project / ".skillsrc").write_text(json.dumps(settings), encoding="utf-8")


def test_finish_without_a_template_gives_the_state_and_the_words(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    project, root, where = _reviewed(tmp_path, capsys, monkeypatch)
    finish = _command(capsys, "finish", *where)
    assert finish["zephyr_file"] == {"state": "none", "file": f".pilot-runs/{root.name}/published/TCDOC-pilot.r1.zephyr-scale.csv"}
    assert finish["human_summary"].endswith(f"zephyr-scale.csv. {NONE_WORDS} {LOOK_FIRST}")


def test_a_template_put_in_after_finish_gives_the_command_in_the_key_and_not_in_the_words(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    project, root, where = _reviewed(tmp_path, capsys, monkeypatch)
    _command(capsys, "finish", *where)  # with the template set before it finish builds the file itself (test_finish_zephyr)
    _put_template(project)
    status = _command(capsys, "status", *where)
    found = status["zephyr_file"]
    assert found["state"] == "set" and "-m tools.zephyr_template_export --project" in found["command"] and f"--run {root.name}" in found["command"]
    assert found["command"] not in status["human_summary"] and "агент соберёт его следующим шагом" in status["human_summary"]


def test_status_gives_the_same_key_and_words_as_finish(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    project, root, where = _reviewed(tmp_path, capsys, monkeypatch)
    _put_template(project)
    finish = _command(capsys, "finish", *where)
    status = _command(capsys, "status", *where)
    assert status["zephyr_file"] == finish["zephyr_file"] and status["human_summary"] == finish["human_summary"]


def test_a_template_put_in_after_finish_is_said_by_status_and_the_export_says_the_built_file(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.zephyr_template_export import export_import_csv

    project, root, where = _reviewed(tmp_path, capsys, monkeypatch)
    finish = _command(capsys, "finish", *where)
    assert finish["zephyr_file"]["state"] == "none"
    _put_template(project)
    status = _command(capsys, "status", *where)
    assert status["zephyr_file"]["state"] == "set" and "агент соберёт его следующим шагом" in status["human_summary"]
    bundle = root / "published" / "TCDOC-pilot.r1.zephyr-scale.csv"
    result = export_import_csv(project, root.name, bundle)
    built = f".pilot-runs/{root.name}/published/TCDOC-pilot.r1.zephyr-import.csv"
    assert result["zephyr_file"] == {"state": "built", "template": "zephyr/stubs.csv", "file": built}
    assert result["human_summary"] == f"Кейсы приняты (2 из 2), файл для Zephyr готов: {built} (поля — из шаблона zephyr/stubs.csv). {LOOK_FIRST}"
    assert _command(capsys, "status", *where)["human_summary"] == result["human_summary"]


def test_the_key_is_there_in_the_mode_with_autotests_where_no_line_is_made(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import pilot_state
    from tools.zephyr_template_export import run_outcome_facts

    project, root, where = _reviewed(tmp_path, capsys, monkeypatch)
    _command(capsys, "finish", *where)
    _put_template(project)
    attempt_id = str(pilot_state.derive_state(root)["attempts"][-1]["attempt_id"])
    facts = run_outcome_facts(project, root, attempt_id, {"policy_profile": "local-pilot-v1"}, closed=True)
    assert "human_summary" not in facts and facts["zephyr_file"]["state"] == "set"


def test_a_run_without_a_verdict_has_no_key(tmp_path: Path) -> None:
    from tools import pilot_state
    from tools.zephyr_template_export import run_outcome_facts

    run = _generated_run(tmp_path)
    attempt_id = str(pilot_state.derive_state(run["run_root"])["attempts"][-1]["attempt_id"])
    assert run_outcome_facts(run["run_root"].parents[1], run["run_root"], attempt_id, {"policy_profile": "cases-only-v1"}) == {}


# --- the report -----------------------------------------------------------------------------------------------------------------------------------

def _acceptance(**changes) -> dict:
    base = {"verdict_given": "ТРЕБУЕТ ДОРАБОТКИ", "outcome": "PARTIAL", "reason": None, "generated": 66, "accepted": 65, "removed": 1, "share": 20,
            "rejected_by_findings": 1, "rejected_with_group": 0, "coverage_gaps": [], "rejected_cases": [],
            "files": {"csv": "published/TCDOC-x.r2.zephyr-scale.csv", "set": "published/TCDOC-x.r2.html, .md", "rejected": "published/TCDOC-x.r2.REJECTED-CASES.html, .md"}}
    return base | changes


def _lines(acceptance: dict, zephyr: dict | None) -> list[str]:
    from tools.run_report import _acceptance_lines

    report = {"acceptance": acceptance, "review_canaries": None, "reviewer_isolation_state": "verified", "counts": {"completion": "COMPLETE"}}
    return _acceptance_lines({**report, **({"zephyr_file": zephyr} if zephyr else {})})


R_NONE = {"state": "none", "file": ".pilot-runs/r/published/TCDOC-x.r2.zephyr-scale.csv"}
R_SET = {"state": "set", "template": "zephyr/stubs.csv", "file": R_NONE["file"], "import_file": ".pilot-runs/r/published/TCDOC-x.r2.zephyr-import.csv", "command": "py -m tools.zephyr_template_export --run r"}
R_BUILT = {"state": "built", "template": "zephyr/stubs.csv", "file": ".pilot-runs/r/published/TCDOC-x.r2.zephyr-import.csv"}
WHOLE_66 = {"outcome": "ACCEPTED_WHOLE", "accepted": 66, "removed": 0, "verdict_given": "ПРИНЯТО"}


def test_the_report_of_a_whole_set_names_the_file_for_zephyr_and_the_empty_fields() -> None:
    assert _lines(_acceptance(**WHOLE_66), R_NONE)[3:] == ["", "Файлы для работы:", "- Набор для импорта в Zephyr: published/TCDOC-x.r2.zephyr-scale.csv (66 кейсов)", f"- {NONE_WORDS}", ""]


def test_the_report_of_a_whole_set_with_a_template_not_built_gives_the_command() -> None:
    assert _lines(_acceptance(**WHOLE_66), R_SET)[5:] == [
        "- Набор для импорта в Zephyr: published/TCDOC-x.r2.zephyr-import.csv (66 кейсов; поля — из шаблона zephyr/stubs.csv). "
        "Его ещё нет: соберите командой `py -m tools.zephyr_template_export --run r`. Файл published/TCDOC-x.r2.zephyr-scale.csv не грузите: поля в нём пустые.", ""]


def test_the_report_names_the_built_file_and_not_the_scale_file() -> None:
    text = "\n".join(_lines(_acceptance(**WHOLE_66), R_BUILT))
    assert "- Набор для импорта в Zephyr: published/TCDOC-x.r2.zephyr-import.csv (66 кейсов; поля — из шаблона zephyr/stubs.csv)" in text and "zephyr-scale.csv" not in text


def test_the_files_of_a_partial_set_say_the_same_in_their_own_block() -> None:
    text = "\n".join(_lines(_acceptance(), R_NONE))
    assert "- Набор для импорта в Zephyr: published/TCDOC-x.r2.zephyr-scale.csv (65 кейсов)\n" in text and f"- {NONE_WORDS}\n" in text
    built = "\n".join(_lines(_acceptance(), R_BUILT))
    assert "- Набор для импорта в Zephyr: published/TCDOC-x.r2.zephyr-import.csv (65 кейсов; поля — из шаблона zephyr/stubs.csv)" in built
    assert "- Не принятые кейсы — не импортировать: published/TCDOC-x.r2.REJECTED-CASES.html, .md" in built


def test_a_set_that_review_sent_back_has_no_files_block_even_with_the_key() -> None:
    assert "Файлы для работы" not in "\n".join(_lines(_acceptance(outcome="REWORK", reason="NO_CASES", accepted=0), R_NONE))


def test_the_report_of_a_real_run_carries_the_key_and_the_words(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.run_report import write_report

    project, root, where = _reviewed(tmp_path, capsys, monkeypatch)
    _command(capsys, "finish", *where)
    write_report(project, root.name)
    report = json.loads((root / "report.json").read_text(encoding="utf-8"))
    assert report["zephyr_file"]["state"] == "none" and f"- {NONE_WORDS}" in (root / "report.md").read_text(encoding="utf-8")


# --- the page of the acceptance ----------------------------------------------------------------------------------------------------------------------

def _page_data(root: Path) -> dict:
    [page] = sorted((root / "published").glob("*.priemka.html"))
    text = page.read_text(encoding="utf-8")
    return json.loads(text.split('<script type="application/json" id="data">', 1)[1].split("</script>", 1)[0])


def test_the_page_names_the_file_for_zephyr_in_the_words_of_the_report_for_each_state(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.run_report import write_report
    from tools.zephyr_template_export import export_import_csv

    project, root, where = _reviewed(tmp_path, capsys, monkeypatch)
    _command(capsys, "finish", *where)
    write_report(project, root.name)
    main = "Набор для импорта в Zephyr: published/TCDOC-pilot.r1.zephyr-scale.csv (2 кейса)"
    assert _page_data(root)["zephyr"] == [main, NONE_WORDS]
    _put_template(project)
    write_report(project, root.name)
    said = _page_data(root)["zephyr"]
    assert said == ["Набор для импорта в Zephyr: published/TCDOC-pilot.r1.zephyr-import.csv (2 кейса; поля — из шаблона zephyr/stubs.csv). "
                    "Его ещё нет: агент соберёт его следующим шагом. Файл published/TCDOC-pilot.r1.zephyr-scale.csv не грузите: поля в нём пустые."]
    export_import_csv(project, root.name, root / "published" / "TCDOC-pilot.r1.zephyr-scale.csv")
    write_report(project, root.name)
    assert _page_data(root)["zephyr"] == ["Набор для импорта в Zephyr: published/TCDOC-pilot.r1.zephyr-import.csv (2 кейса; поля — из шаблона zephyr/stubs.csv)"]


def test_the_page_says_that_the_file_by_the_template_is_not_there_before_the_rows_that_name_it() -> None:
    """The header said «грузите <файл>» and only at its end that there is no such file yet (external review 27.12)."""
    report = {"acceptance": {**WHOLE, "files": {"csv": CSV}}, "zephyr_file": SET, "load": {"rows": ["Первая строка.", "Вторая строка."], "after": []}}
    [line] = run_report.zephyr_lines(report)
    assert line.startswith("Набор для импорта в Zephyr: published/x.zephyr-import.csv (12 кейсов; поля — из шаблона zephyr/stubs.csv). Его ещё нет: "), line
    assert line.index(" не грузите: поля в нём пустые. ") < line.index("Что грузить в Zephyr"), line


@pytest.mark.parametrize("asked", [("--drop", "1"), ("--keep-all",)], ids=["a case taken out", "every case back"])
def test_select_offers_no_file_by_the_template_that_is_not_built(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, asked: tuple[str, ...]) -> None:
    project, root, where = _reviewed(tmp_path, capsys, monkeypatch)
    _command(capsys, "finish", *where)
    _put_template(project)

    def refuse(*_given: object) -> None:
        raise OSError("not built")

    monkeypatch.setattr("tools.zephyr_template_export.export_import_csv", refuse)
    monkeypatch.setattr("tools.run_pipeline._said_of_a_repeat", lambda *_given: None)  # the words of finish do not read: select says the file in its own
    if asked == ("--keep-all",):
        _command(capsys, "select", *where, "--drop", "1", "--yes")
    said = _command(capsys, "select", *where, *asked, "--yes")["human_summary"]
    assert "грузите published" not in said and "— грузите" not in said, said
    assert "Набор для импорта в Zephyr: .pilot-runs/" in said and "ещё нет: " in said.partition("Набор для импорта в Zephyr: ")[2], said


def test_the_page_shows_what_the_data_carries_in_its_header_and_in_its_print_view() -> None:
    html = (Path(__file__).resolve().parents[1] / "tools" / "pult_page.html").read_text(encoding="utf-8")
    assert "const ZEPHYR = D.zephyr || [];" in html
    assert '.map(lines => lines.map(line => line.replace(/\\.$/, "")).join(". "))' in html  # the header of the page: a full stop between the lines
    assert 'fields.slice(0, cut)' in html and 'fields.slice(cut + 1) + "."' in html  # the warning in sight, what to do under «Что сделать»: both halves are on the page
    assert '...ZEPHYR.map(line => el("p", {}, line)), el("p", {}, RUNSAY' in html  # the print view


# --- ready ----------------------------------------------------------------------------------------------------------------------------------------

READY_ROW = {"id": "zephyr", "block": "cases", "level": "WARN",
             "message": "Поля Zephyr не заданы: АС, Команда и другие обязательные поля в файле будут пустыми, и Zephyr может его не принять.",
             "fix": ("создайте в Zephyr пустой тест-кейс с заполненными обязательными полями, выгрузите его в CSV и положите в проект до прогона, а когда прогон закончится, скажите агенту: "
                     "«возьми поля Zephyr из файла <путь к выгрузке>». Прогон уже идёт — положите файл после его конца: новый файл в проекте посреди прогона останавливает автотесты.")}


def test_ready_says_before_the_run_that_the_fields_of_zephyr_are_not_set(tmp_path: Path) -> None:
    from tools import ready

    assert ready.zephyr_rows(tmp_path) == [READY_ROW]


def test_the_check_of_ready_carries_the_row_of_the_fields(tmp_path: Path) -> None:
    from tests.test_requirement_labels import DOC, _project
    from tools import ready

    rows = {row["id"]: row for row in ready.check(_project(tmp_path, "# Требования\n\nREQ-1 Платёж принимается.\n"), [DOC], "cases-only-v1")["checks"]}
    assert rows["zephyr"] == READY_ROW, rows


def test_ready_says_nothing_where_a_template_is_set(tmp_path: Path) -> None:
    from tools import ready

    (tmp_path / ".skillsrc").write_bytes(Path("tests/fixtures/projects/python-pytest/.skillsrc").read_bytes())
    _put_template(tmp_path)
    assert ready.zephyr_rows(tmp_path) == []


def test_ready_says_nothing_where_the_settings_do_not_read(tmp_path: Path) -> None:
    from tools import ready

    (tmp_path / ".skillsrc").write_text("{not json", encoding="utf-8")
    assert ready.zephyr_rows(tmp_path) == []


# --- the template changed after the file by it was built ---------------------------------------------------------------------------------------------

STALE = "Лежащий там файл собран по прежнему шаблону — не грузите его: агент заменит его следующим шагом."
STALE_KEPT = "Лежащий там файл записан не пакетом или изменён после записи — не грузите его: удалите или переименуйте его, тогда агент соберёт новый."


def _built_then_template_changed(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, tuple[str, ...], Path]:
    """A closed run with its file by the template built; then the person exports the template again — the same name, other values."""
    from tests.test_zephyr_template import TEMPLATE_ROW
    from tools.zephyr_template_export import export_import_csv

    project, root, where = _reviewed(tmp_path, capsys, monkeypatch)
    _command(capsys, "finish", *where)
    _put_template(project)
    bundle = root / "published" / "TCDOC-pilot.r1.zephyr-scale.csv"
    export_import_csv(project, root.name, bundle)
    (project / "zephyr" / "stubs.csv").write_bytes(_template_bytes(row=[*TEMPLATE_ROW[:2], "АС-9999", *TEMPLATE_ROW[3:]]))
    return project, root, where, bundle


def test_a_template_changed_after_the_build_is_the_state_set_and_the_file_that_lies_is_not_to_load(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    project, root, where, _bundle = _built_then_template_changed(tmp_path, capsys, monkeypatch)
    status = _command(capsys, "status", *where)
    assert status["zephyr_file"]["state"] == "set" and status["zephyr_file"]["stale"] == "replace"
    assert f"Набор для импорта в Zephyr: .pilot-runs/{root.name}/published/TCDOC-pilot.r1.zephyr-import.csv (поля — из шаблона zephyr/stubs.csv). {STALE}" in status["human_summary"]


def test_the_report_and_the_page_say_the_same_of_the_file_that_lies(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.run_report import write_report

    project, root, _where, _bundle = _built_then_template_changed(tmp_path, capsys, monkeypatch)
    write_report(project, root.name)
    assert "Лежащий там файл собран по прежнему шаблону — не грузите его: замените его командой `" in (root / "report.md").read_text(encoding="utf-8")  # the report carries the command; the page, like finish, does not
    assert any(STALE in line for line in _page_data(root)["zephyr"])


def test_the_export_replaces_the_file_the_package_wrote_itself_after_the_template_changed(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.zephyr_template_export import export_import_csv

    project, root, where, bundle = _built_then_template_changed(tmp_path, capsys, monkeypatch)
    target = bundle.with_name(bundle.name.replace(".zephyr-scale.", ".zephyr-import."))
    old = target.read_bytes()
    assert export_import_csv(project, root.name, bundle)["status"] == "ok"
    assert target.read_bytes() != old and "АС-9999".encode("utf-8") in target.read_bytes() and "АС-4242".encode("utf-8") not in target.read_bytes()
    key = _command(capsys, "status", *where)["zephyr_file"]
    assert key["state"] == "built" and "stale" not in key


def test_the_export_leaves_a_file_a_person_changed_and_says_so(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.zephyr_template_export import ZephyrTemplateError, export_import_csv

    project, root, where, bundle = _built_then_template_changed(tmp_path, capsys, monkeypatch)
    target = bundle.with_name(bundle.name.replace(".zephyr-scale.", ".zephyr-import."))
    edited = target.read_bytes() + "\r\nправка человека\r\n".encode("utf-8")
    target.write_bytes(edited)
    with pytest.raises(ZephyrTemplateError) as refused:
        export_import_csv(project, root.name, bundle)
    assert refused.value.code == "ZEPHYR_EXPORT_CONFLICT" and "который записал не пакет или который вы изменили: пакет его не трогает" in refused.value.hint
    assert target.read_bytes() == edited
    key = _command(capsys, "status", *where)["zephyr_file"]
    assert key["state"] == "set" and key["stale"] == "keep"
    assert STALE_KEPT in _command(capsys, "status", *where)["human_summary"]


def test_a_record_that_names_no_digest_of_the_file_proves_nothing_and_the_file_is_not_replaced(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.zephyr_template_export import ZephyrTemplateError, export_import_csv

    project, root, _where, bundle = _built_then_template_changed(tmp_path, capsys, monkeypatch)
    record = json.loads((root / "zephyr-import.json").read_text(encoding="utf-8"))
    assert record["output_sha256"].startswith("sha256:")  # what the package wrote is named by its digest
    (root / "zephyr-import.json").write_text(json.dumps({key: value for key, value in record.items() if key != "output_sha256"}), encoding="utf-8")  # a record of the release before
    with pytest.raises(ZephyrTemplateError) as refused:
        export_import_csv(project, root.name, bundle)
    assert refused.value.code == "ZEPHYR_EXPORT_CONFLICT"


EMPTY_WORDS = ("В шаблоне Zephyr пусты поля: АС, Команда — в файле они тоже пустые, и Zephyr такой файл не примет. Заполните их в кейсе-образце, выгрузите его в CSV заново и скажите агенту: "
               "«возьми поля Zephyr из файла <путь>».")


def _with_empty_fields(project: Path, empty: str = "") -> None:
    (project / "zephyr" / "stubs.csv").write_bytes(_template_bytes(row=["", "Заглушка", empty, "Да", "Функциональное", "", "High", "Черновик", "3"]))


@pytest.mark.parametrize("empty", ["", "  "], ids=["empty", "spaces"])
def test_a_template_with_empty_fields_is_told_with_the_names_of_the_fields(tmp_path: Path, capsys: pytest.CaptureFixture[str], empty: str) -> None:
    """R&D No. 258 (p06): the stub of the template had no «АС» and no «Команда», the words said «the fields are from the template», and the import of Zephyr refused the file."""
    project, run_root, bundle = _cases_only_run(tmp_path, capsys)
    _with_empty_fields(project, empty)
    found = _state(project, run_root, bundle)
    assert found["state"] == "set" and found["empty"] == ["АС", "Команда"]


def test_ready_says_before_the_run_which_fields_of_the_template_are_empty(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tools import ready

    project, _run_root, _bundle = _cases_only_run(tmp_path, capsys)
    assert ready.zephyr_rows(project) == []
    _with_empty_fields(project)
    [row] = ready.zephyr_rows(project)
    assert (row["level"], row["message"]) == ("WARN", "В шаблоне Zephyr пусты поля: АС, Команда — в файле они тоже будут пустыми, и Zephyr такой файл не примет."), row


@pytest.mark.parametrize("zephyr", [SET, BUILT], ids=["set", "built"])
def test_the_empty_fields_of_the_template_are_said_in_the_chat_and_in_the_report(zephyr: dict) -> None:
    found = {**zephyr, "empty": ["АС", "Команда"]}
    assert EMPTY_WORDS in _said(WHOLE, found)
    assert f"- {EMPTY_WORDS}" in run_report._zephyr_bullets({"zephyr_file": found}, WHOLE)
    assert "пусты поля" not in _said(WHOLE, zephyr) + " ".join(run_report._zephyr_bullets({"zephyr_file": zephyr}, WHOLE))
