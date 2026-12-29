"""0.10.1, I6-b: one decision of which file to load into Zephyr, and the four places that say it — ``finish``/``status`` (``human_summary``), «Файлы для работы» of the report,
«Что делать в Zephyr» of the report and the header of the page of the acceptance — name the same files, in every state of the template and in every kind of run.

{first run, repeat with new cases, repeat with none, the whole set taken} x {no template, template set, file built}, by the real commands: ``finish``, ``status``, the export, the report."""
from __future__ import annotations

import contextlib
import csv
import io
import json
import re
from pathlib import Path
from typing import Callable

import pytest

from tests import test_profile_flows as flows
from tests.test_carry_flow import _accepted_by_review, _all_carried, _answered, pack  # noqa: F401  (the fixture of the flow, taken by its name)
from tests.test_zephyr_template import _template_bytes
from tools import run_pipeline, run_report, zephyr_template_export

FILE = re.compile(r"[\w.\-]+?\.zephyr-(?:scale|import)(?:\.новые-\d+)?\.csv")
KINDS = ("first", "repeat", "empty", "whole")
STATES = ("none", "set", "built")
PLACES = ("summary", "files", "todo", "page")
# the files each place must name, by the kind of the run: W — the file of the whole set, N — the file of the cases written anew
WANT = {("first", "summary"): "W", ("first", "files"): "W", ("first", "todo"): "", ("first", "page"): "W",
        ("repeat", "summary"): "WN", ("repeat", "files"): "W", ("repeat", "todo"): "WN", ("repeat", "page"): "WN",
        ("empty", "summary"): "W", ("empty", "files"): "W", ("empty", "todo"): "W", ("empty", "page"): "W",
        ("whole", "summary"): "W", ("whole", "files"): "W", ("whole", "todo"): "W", ("whole", "page"): "W"}


def _settings(project: Path) -> None:
    (project / "zephyr").mkdir(exist_ok=True)
    (project / "zephyr" / "stubs.csv").write_bytes(_template_bytes())
    path = project / ".skillsrc"
    settings = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    path.write_bytes(json.dumps({**settings, "projection": {"zephyr": {"template": "zephyr/stubs.csv"}}}).encode("utf-8"))


def _json(main: Callable[[list[str]], int], *argv: str) -> dict:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        main(list(argv))
    return json.loads(out.getvalue())


def _section(text: str, head: str) -> str:
    """The lines of the report from *head* to the next heading («Что делать в Zephyr») or to the blank line that ends the list («Файлы для работы»)."""
    lines = text.splitlines()
    start = next((index for index, line in enumerate(lines) if line.startswith(head)), None)
    if start is None:
        return ""
    ends = (lambda line: line.startswith("## ")) if head.startswith("## ") else (lambda line: line == "")
    return "\n".join(lines[start:next((index for index in range(start + 1, len(lines)) if ends(lines[index])), len(lines))])


def _page_data(root: Path) -> dict:
    [page] = sorted((root / "published").glob("*.priemka.html"))
    return json.loads(page.read_text(encoding="utf-8").split('<script type="application/json" id="data">', 1)[1].split("</script>", 1)[0])


def _page_lines(root: Path) -> list[str]:
    """What the page says of Zephyr: the lines of the files and, where there is one, the advice as it lays it out."""
    data = _page_data(root)
    advice = data.get("advice") or {}
    rows = [text for row in advice.get("rows") or () for text in (row["title"], row["summary"], *(part[1] for part in row["parts"]))]
    return [*(data.get("zephyr") or []), *advice.get("above", []), *rows, *advice.get("second", []), *([advice["below"]] if advice.get("below") else [])]


def _places(project: Path, root: Path, summary: dict) -> dict[str, str]:
    """What the four places say now: the line of ``finish`` or ``status`` (*summary*), the two parts of the report, the header of the page."""
    run_report.write_report(project, root.name)
    report = (root / "report.md").read_text(encoding="utf-8")
    return {"summary": summary.get("human_summary", ""), "key": json.dumps(summary.get("zephyr_file"), ensure_ascii=False), "files": _section(report, "Файлы для работы:"),
            "todo": _section(report, "## Что делать в Zephyr"), "page": "\n".join(_page_lines(root))}


def _walk(project: Path, root: Path) -> dict[str, dict[str, str]]:
    """One run through the three states of the template: closed with no template, the template put in the project, the export run."""
    walked = {"none": _places(project, root, _json(run_pipeline.main, "finish", "--project", str(project), "--run", root.name))}
    _settings(project)
    walked["set"] = _places(project, root, _json(run_pipeline.main, "status", "--project", str(project), "--run", root.name))
    [bundle] = sorted((root / "published").glob("*.zephyr-scale.csv"))
    made = _json(zephyr_template_export.main, "--project", str(project), "--run", root.name, "--cases", str(bundle))
    assert made["status"] == "ok", made
    walked["built"] = _places(project, root, _json(run_pipeline.main, "status", "--project", str(project), "--run", root.name))
    return walked


def _fresh(pack: Path, tmp_path_factory: pytest.TempPathFactory, label: str) -> dict:  # noqa: F811  (the fixture of the flow)
    run = flows._front(pack, tmp_path_factory.mktemp(label), "cases-only-v1", requirements=3)
    flows._cases_to_effective(pack, run)
    return run


def _built_run(kind: str, pack: Path, tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:  # noqa: F811  (the fixture of the flow)
    """``(project, run folder)`` of a run of *kind*, its cases accepted by the review, not yet closed."""
    if kind == "whole":
        from tests.test_reuse_cases import _all, _follow, _source

        source = _source(tmp_path_factory.mktemp("whole"))
        followed = _follow(source)
        _all(followed)
        return source["run_root"].parents[1], followed["run_root"]
    source = _fresh(pack, tmp_path_factory, kind)
    if kind == "first":
        return source["project"], source["run_root"]
    root, attempt_id = _answered(pack, source) if kind == "repeat" else _all_carried(pack, source)
    _accepted_by_review(pack, root, attempt_id)
    return source["project"], root


@pytest.fixture(scope="module", params=KINDS)
def walked(request: pytest.FixtureRequest, pack: Path, tmp_path_factory: pytest.TempPathFactory) -> tuple[str, Path, Path, dict[str, dict[str, str]]]:  # noqa: F811  (the fixture of the flow)
    project, root = _built_run(request.param, pack, tmp_path_factory)
    return request.param, project, root, _walk(project, root)


def _expected(root: Path, state: str) -> dict[str, str | None]:
    """The names of the file of the whole set and of the file of the cases written anew that the state says to load: the file the export wrote where there is no template, the file by it where there is."""
    [scale] = [path.name for path in (root / "published").glob("*.zephyr-scale.csv")]
    second = next((path.name for path in (root / "published").glob("*.zephyr-scale.новые-*.csv")), None)
    return {"W": scale if state == "none" else scale.replace(".zephyr-scale.", ".zephyr-import."),
            "N": None if second is None else second if state == "none" else second.replace(".zephyr-scale.", ".zephyr-import."),
            "scale": scale, "new_scale": second}


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("state", STATES)
def test_each_place_names_the_files_to_load_and_loads_no_other(walked: tuple, state: str, place: str) -> None:
    kind, _project, root, said = walked
    text, names = said[state][place], _expected(root, state)
    wanted = WANT[(kind, place)]
    assert (text != "") == (wanted != ""), (kind, state, place, text)
    text = re.sub(r"`[^`]*-m tools\.[^`]*`", "", text)  # the command that builds the file has its own paths (the file of the export it reads): it advises nothing
    found = set(FILE.findall(text))
    if place == "summary" and kind != "first":  # where the advice has rows, the chat counts and sends to the report: no file is named to load there
        assert "Что делать в Zephyr — по тому, что вы грузили" in said[state][place] and "раздел «Что делать в Zephyr»" in said[state][place], (kind, state, text)
        wanted = ""
    for letter in wanted:
        assert names[letter] in found, (kind, state, place, text)
    for stray in found - {names["W"], names["N"]}:  # the file the export wrote where the template is set: named only to say it is not to load
        assert state == "set" and stray in (names["scale"], names["new_scale"]), (kind, state, place, stray, text)
        assert "не грузите" in text[text.index(stray):text.index(stray) + 160], (kind, state, place, stray, text)


@pytest.mark.parametrize("state", STATES)
def test_a_repeat_that_took_the_whole_set_says_the_same_in_every_place(walked: tuple, state: str) -> None:
    kind, _project, _root, said = walked
    if kind != "whole":
        pytest.skip("only the repeat of the whole set")
    for place in ("summary", "todo", "page"):  # «Файлы для работы» only sends to the part that says it
        assert "загружать нечего" in said[state][place].lower(), (state, place, said[state][place])
        assert place == "summary" or "повторная загрузка создаёт дубли" in said[state][place], (state, place, said[state][place])


def test_the_key_names_both_files_in_each_state_and_is_built_only_with_both(walked: tuple) -> None:
    kind, _project, root, said = walked
    keys = {state: json.loads(said[state]["key"]) for state in STATES}
    names = _expected(root, "none")
    second = names["new_scale"]
    assert [keys[state]["state"] for state in STATES] == ["none", "set", "built"]
    if second is None:
        assert not any(key for state in STATES for key in keys[state] if key.startswith("new_"))
        return
    assert Path(keys["none"]["new_file"]).name == second
    assert Path(keys["set"]["new_file"]).name == second and Path(keys["set"]["new_import_file"]).name == second.replace(".zephyr-scale.", ".zephyr-import.")
    assert Path(keys["built"]["new_file"]).name == second.replace(".zephyr-scale.", ".zephyr-import.") and "new_import_file" not in keys["built"]


def _cases(path: Path) -> list[list[list[str]]]:
    """The cases of a CSV in order: each is the row that has a Name and the rows of its steps after it."""
    rows = list(csv.reader(io.StringIO(path.read_bytes().decode("utf-8-sig"), newline="")))
    name, found = rows[0].index("Name"), []
    for row in rows[1:]:
        if row[name]:
            found.append([])
        found[-1].append(row)
    return found


def test_the_second_file_by_the_template_holds_the_rows_the_whole_file_has_for_the_same_cases(walked: tuple) -> None:
    kind, _project, root, _said = walked
    if kind != "repeat":
        pytest.skip("only a repeat that wrote cases anew has a second file")
    whole, second = (next((root / "published").glob(pattern)) for pattern in ("*.zephyr-import.csv", "*.zephyr-import.новые-*.csv"))
    only, everything = _cases(second), _cases(whole)
    assert only and len(only) < len(everything)
    assert all(case in everything for case in only)  # the fields of the template, «Автоматизирован», the steps: the rows the whole file has for them

    def header(path: Path) -> list[str]:
        return next(csv.reader(io.StringIO(path.read_bytes().decode("utf-8-sig"))))

    assert header(second) == header(whole)


def _status(project: Path, root: Path) -> dict:
    return _json(run_pipeline.main, "status", "--project", str(project), "--run", root.name)


def _export(project: Path, root: Path) -> dict:
    [bundle] = sorted((root / "published").glob("*.zephyr-scale.csv"))
    return _json(zephyr_template_export.main, "--project", str(project), "--run", root.name, "--cases", str(bundle))


def test_the_export_of_a_repeat_says_where_the_second_file_is_and_how_many_rows(walked: tuple) -> None:
    kind, project, root, _said = walked
    if kind != "repeat":
        pytest.skip("only a repeat that wrote cases anew has a second file")
    made = _export(project, root)
    second = next((root / "published").glob("*.zephyr-import.новые-*.csv"))
    assert Path(made["new_output"]) == second and made["new_rows"] == len(_cases(second)) + sum(len(case) - 1 for case in _cases(second)) and "new_not_built" not in made
    assert json.loads((root / "zephyr-import.json").read_text(encoding="utf-8"))["new_output"] == str(second)
    assert Path(made["zephyr_file"]["new_file"]).name == second.name  # the line of the export is the line of status
    assert made["human_summary"] == _status(project, root)["human_summary"]


def test_the_state_is_built_only_while_both_files_by_the_template_are_there(walked: tuple) -> None:
    kind, project, root, _said = walked
    if kind != "repeat":
        pytest.skip("only a repeat that wrote cases anew has a second file")
    second = next((root / "published").glob("*.zephyr-import.новые-*.csv"))
    kept = second.read_bytes()
    try:
        second.unlink()
        key = _status(project, root)["zephyr_file"]
        assert key["state"] == "set" and Path(key["new_import_file"]).name == second.name and Path(key["import_file"]).name.endswith(".zephyr-import.csv")
    finally:
        second.write_bytes(kept)
    assert _status(project, root)["zephyr_file"]["state"] == "built"


def test_the_second_file_of_a_run_made_before_is_built_and_named_under_its_name(walked: tuple) -> None:
    kind, project, root, _said = walked
    if kind != "repeat":
        pytest.skip("only a repeat that wrote cases anew has a second file")
    scale, built = (next((root / "published").glob(pattern)) for pattern in ("*.zephyr-scale.новые-*.csv", "*.zephyr-import.новые-*.csv"))
    former = scale.with_name(scale.name.replace(".новые-", ".только-новые-"))  # the name of the versions before v0.11
    twin = former.name.replace(".zephyr-scale.", ".zephyr-import.")
    scale.rename(former)
    built.unlink()
    try:
        assert Path(_export(project, root)["new_output"]).name == twin
        status = _status(project, root)
        assert status["zephyr_file"]["state"] == "built" and Path(status["zephyr_file"]["new_file"]).name == twin, status
        assert twin in _places(project, root, status)["todo"]
    finally:
        former.rename(scale)
        former.with_name(twin).unlink(missing_ok=True)
        _export(project, root)


def test_a_second_file_that_is_not_the_one_the_package_wrote_is_not_made_into_a_file_by_the_template(walked: tuple) -> None:
    kind, project, root, _said = walked
    if kind != "repeat":
        pytest.skip("only a repeat that wrote cases anew has a second file")
    scale = next((root / "published").glob("*.zephyr-scale.новые-*.csv"))
    kept, built = scale.read_bytes(), next((root / "published").glob("*.zephyr-import.новые-*.csv"))
    try:
        built.unlink()
        scale.write_bytes(kept + b"\r\nplanted,row\r\n")
        made = _export(project, root)
        assert made["status"] == "ok" and made["new_not_built"] == f"Файл {scale.name} изменён после записи пакета — не загружайте его." and "new_output" not in made
        assert not built.exists() and "new_file" not in made.get("zephyr_file", {})  # no file by the template for it, and no word of loading it
    finally:
        scale.write_bytes(kept)
    assert _export(project, root)["new_output"] == str(built)  # the file the package wrote is back: the second file by the template is made


@pytest.mark.parametrize(("place", "words"), (("summary", "Что делать в Zephyr — по тому, что вы грузили"), ("todo", "| Что вы грузили в прошлый раз |"),
                                              ("data", '"title": "')))
def test_a_repeat_says_the_advice_of_the_one_calculation(walked: tuple, place: str, words: str) -> None:
    kind, _project, root, places = walked
    if kind != "repeat":
        return
    if place == "data":
        assert words in json.dumps(_page_data(root).get("advice"), ensure_ascii=False)
    else:
        assert words in places["built"][place]


def test_report_json_holds_the_advice_as_data(walked: tuple) -> None:
    kind, _project, root, _places_of = walked
    if kind != "repeat":
        return
    load = json.loads((root / "report.json").read_text(encoding="utf-8"))["load"]
    assert {column["loaded"] for column in load["columns"]} >= {"nothing", "source"} and "Что делать в Zephyr" not in json.dumps(load, ensure_ascii=False)
