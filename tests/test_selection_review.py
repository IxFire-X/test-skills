"""v0.11 В1, review of the lead: the files of a choice stay the package's own across «keep all», a second choice, a held file and a write cut short (items 1, 2, 7);
the line of the whole set is «keep all» (3); the report is written again after a choice (4); the assembly of the sections takes the file of the choice (5); the words of a
repeat stay beside the words of a choice (6); a choice that does not carry is said, and a re-saved CSV of the source does not lose it (8).  The cases differ here.
Seams of the first wave: a write that fails says why, held open or not; a moved project offers no command of a choice; a run that carries nothing says the choice left behind."""
from __future__ import annotations

import contextlib
import errno
import io
import json
import os
import shutil
from pathlib import Path

import pytest

from tests import test_carry_flow as carry_flow
from tests import test_profile_flows as flows
from tests.helpers_canon import refresh_digest
from tests.helpers_run import published_plan_of
from tests.test_batch_assembly import _fragment
from tests.test_carry_flow import _accepted_by_review, _all_carried, _answered, pack  # noqa: F401  (the fixture of the flow, taken by its name)
from tests.test_zephyr_template import _template_bytes
from tests.test_zephyr_what_to_load import _settings
from tools import assemble_sections, case_selection, confined_output, run_facts, run_pipeline, run_report, zephyr_template_export
from tools.pilot_state import read_context_selection
from tools.selection_line import line_code


def _command(*argv: str) -> tuple[int, dict]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = run_pipeline.main(list(argv))
    return code, json.loads(out.getvalue())


def _select(run: dict, *argv: str) -> tuple[int, dict]:
    return _command("select", "--project", str(run["project"]), "--run", run["run_root"].name, *argv)


def _distinct(pack: Path, folder: Path) -> dict:  # noqa: F811  (the fixture of the flow)
    """A closed run whose three cases differ by their titles."""
    run = flows._front(pack, folder, "cases-only-v1", requirements=3)
    for number, path in enumerate(run["fragments"], 1):
        fragment = json.loads(Path(path).read_bytes())
        for case in fragment["test_cases"]:
            case["title"] = f"Проверка {number}"
        refresh_digest(fragment)
        Path(path).write_bytes(json.dumps(fragment, ensure_ascii=False).encode("utf-8"))
    flows._cases_to_effective(pack, run)
    _code, said = _command("finish", "--project", str(run["project"]), "--run", run["run_root"].name)
    assert said["status"] == "ok", said
    return run


@pytest.fixture(scope="module")
def closed(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:  # noqa: F811  (the fixture of the flow)
    return _distinct(pack, tmp_path_factory.mktemp("review"))


def _files(root: Path) -> dict[str, bytes]:
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}


@pytest.fixture
def run(closed: dict):
    """The closed run of the module with its project as found."""
    root, project = closed["run_root"], closed["project"]
    before, skillsrc = _files(root), project / ".skillsrc"
    settings = skillsrc.read_bytes() if skillsrc.is_file() else None
    yield closed
    for name in set(_files(root)) - set(before):
        (root / name).unlink()
    for name, data in before.items():
        (root / name).write_bytes(data)
    shutil.rmtree(project / "zephyr", ignore_errors=True)
    skillsrc.unlink(missing_ok=True) if settings is None else skillsrc.write_bytes(settings)


@pytest.fixture
def templated(run: dict) -> dict:
    _settings(run["project"])
    return run


def _chosen(run: dict) -> list[Path]:
    return sorted((run["run_root"] / "published").glob("*выбор*"))


def _titles(path: Path) -> set[str]:
    text = path.read_bytes().decode("utf-8-sig")
    return {f"Проверка {number}" for number in (1, 2, 3) if f"Проверка {number}" in text}


def _turned_off(run: dict) -> bool:
    """The record holds no case and no source: what «keep all» leaves."""
    record = json.loads((run["run_root"] / "selection.json").read_bytes())
    return record["dropped"] == [] and record["source"] is None


def _twin(run: dict) -> Path:
    [path] = (run["run_root"] / "published").glob("*.zephyr-import.выбор.csv")
    return path


def test_keeping_all_leaves_no_file_of_the_choice(templated: dict) -> None:
    _select(templated, "--drop", "1", "--yes")
    assert _twin(templated).is_file()
    _code, said = _select(templated, "--keep-all", "--yes")
    assert said["written"] and not _chosen(templated) and _turned_off(templated), (said, _chosen(templated))


def test_a_new_choice_after_keeping_all_is_built_by_the_template(templated: dict) -> None:
    _select(templated, "--drop", "1", "--yes")
    _select(templated, "--keep-all", "--yes")
    code, said = _select(templated, "--drop", "1,2", "--yes")
    assert code == 0 and "записан не пакетом" not in said["human_summary"], said
    assert _titles(_twin(templated)) == {"Проверка 3"}


def test_an_export_of_the_whole_set_between_two_choices_does_not_hold_back_the_second(templated: dict) -> None:
    _select(templated, "--drop", "1", "--yes")
    [full] = (templated["run_root"] / "published").glob("*.zephyr-scale.csv")
    assert _export(templated, full)["status"] == "ok"
    code, said = _select(templated, "--drop", "2", "--yes")
    assert code == 0 and "записан не пакетом" not in said["human_summary"], said
    assert _titles(_twin(templated)) == {"Проверка 1", "Проверка 3"}


def _export(run: dict, cases: Path) -> dict:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        zephyr_template_export.main(["--project", str(run["project"]), "--run", run["run_root"].name, "--cases", str(cases)])
    return json.loads(out.getvalue())


def test_a_changed_template_rewrites_the_file_of_a_choice_after_an_export_of_the_whole_set(templated: dict) -> None:
    _select(templated, "--drop", "1", "--yes")
    [full] = (templated["run_root"] / "published").glob("*.zephyr-scale.csv")
    assert _export(templated, full)["status"] == "ok"  # the record of the export names the file of the whole set now
    (templated["project"] / "zephyr" / "stubs.csv").write_bytes(_template_bytes(row=["", "Заглушка", "АС-4242", "Да", "Функциональное", "Команда Бета", "High", "Черновик", "3"]))
    [chosen] = (templated["run_root"] / "published").glob("*.zephyr-scale.выбор.csv")
    said = _export(templated, chosen)
    assert said["status"] == "ok" and "Команда Бета" in _twin(templated).read_text(encoding="utf-8-sig"), said


@pytest.mark.skipif(os.name != "nt", reason="a file held open cannot be removed or replaced on Windows only")
def test_a_file_held_open_keeps_the_choice_and_a_repeat_finishes_it(templated: dict) -> None:
    _select(templated, "--drop", "1", "--yes")
    [chosen] = (templated["run_root"] / "published").glob("*.zephyr-scale.выбор.csv")
    with chosen.open("rb"):
        code, said = _select(templated, "--keep-all", "--yes")
        assert code == 0 and said["written"] is False and "занят" in said["human_summary"], said
        assert (templated["run_root"] / "selection.json").is_file() and chosen.is_file() and _twin(templated).is_file()
        busy_code, busy = _select(templated, "--drop", "2", "--yes")
        assert (busy_code, busy["code"]) == (2, "SELECTION_FILE_BUSY"), busy
    code, said = _select(templated, "--keep-all", "--yes")
    assert said["written"] and not _chosen(templated) and _turned_off(templated), said


@pytest.mark.skipif(os.name != "nt", reason="a file held open cannot be removed or replaced on Windows only")
def test_a_file_by_the_template_held_open_refuses_the_new_choice_and_changes_nothing(templated: dict) -> None:
    _select(templated, "--drop", "1", "--yes")
    root = templated["run_root"]
    before = {path.name: path.read_bytes() for path in [*_chosen(templated), root / "selection.json"]}
    with _twin(templated).open("rb"):
        code, said = _select(templated, "--drop", "2", "--yes")
    assert (code, said["code"]) == (2, "SELECTION_FILE_BUSY"), said
    record = json.loads((root / "selection.json").read_bytes())
    assert [row["case_id"] for row in record["dropped"]] == [row["case_id"] for row in json.loads(before["selection.json"])["dropped"]]
    assert {path.name: path.read_bytes() for path in _chosen(templated)} == {name: data for name, data in before.items() if name != "selection.json"}


def _cut_before_the_record(monkeypatch: pytest.MonkeyPatch, root: Path) -> None:
    """The write of a choice ends after its CSV and before its record."""
    real = confined_output.atomic_write_confined_bytes_at_root

    def write(project: Path, confined: Path, target: Path, data: bytes) -> None:
        if target.name == "selection.json" and list((root / "published").glob("*.zephyr-scale.выбор.csv")):
            raise OSError("cut short")
        real(project, confined, target, data)

    monkeypatch.setattr(confined_output, "atomic_write_confined_bytes_at_root", write)


def test_a_choice_cut_short_is_finished_by_the_next_one(run: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    with monkeypatch.context() as patched:
        _cut_before_the_record(patched, run["run_root"])
        assert _select(run, "--drop", "1", "--yes")[0] == 2
    code, said = _select(run, "--drop", "1,2", "--yes")
    assert code == 0 and said["written"], said
    [chosen] = (run["run_root"] / "published").glob("*.zephyr-scale.выбор.csv")
    assert _titles(chosen) == {"Проверка 3"}


def test_a_choice_cut_short_is_cleaned_by_keeping_all(run: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    with monkeypatch.context() as patched:
        _cut_before_the_record(patched, run["run_root"])
        assert _select(run, "--drop", "1", "--yes")[0] == 2
    _code, said = _select(run, "--keep-all", "--yes")
    assert said["written"] and not _chosen(run) and _turned_off(run), said


def _page(run: dict) -> dict:
    run_report.write_report(run["project"], run["run_root"].name)
    [page] = (run["run_root"] / "published").glob("*.priemka.html")
    return json.loads(page.read_text(encoding="utf-8").split('<script type="application/json" id="data">', 1)[1].split("</script>", 1)[0])


def _whole_line(run: dict) -> str:
    data = _page(run)
    total = len(data["cases"])
    return f"Выбор кейсов {data['run']}-{data['set']}: весь основной набор; всего {total}; код {line_code(data['run'], data['set'], (), total)}"


def test_the_line_of_the_whole_set_returns_every_case(run: dict) -> None:
    _select(run, "--drop", "1", "--yes")
    line = _whole_line(run)
    code, said = _select(run, "--line", line)
    assert code == 0 and "вернуть все кейсы" in said["human_summary"] and "снять ." not in said["human_summary"], said
    code, said = _select(run, "--line", line, "--yes")
    assert said["written"] and not _chosen(run), said


def test_the_line_of_the_whole_set_without_a_choice_says_every_case_is_in(run: dict) -> None:
    _code, said = _select(run, "--line", _whole_line(run), "--yes")
    assert said["written"] is False and "и так в файле" in said["human_summary"] and not (run["run_root"] / "selection.json").exists(), said


def test_the_answer_of_a_choice_names_the_report_to_write_again(run: dict) -> None:
    run_report.write_report(run["project"], run["run_root"].name)
    assert "выбор" not in (run["run_root"] / "report.md").read_text(encoding="utf-8")
    _code, said = _select(run, "--drop", "1", "--yes")
    command = said["next_command"]
    assert " report " in command and run["run_root"].name in command, said
    _command("report", "--project", str(run["project"]), "--run", run["run_root"].name)
    report = (run["run_root"] / "report.md").read_text(encoding="utf-8")
    assert "zephyr-scale.выбор.csv" in report and ".zephyr-scale.csv" not in report.split("Файлы для работы:", 1)[1].split("\n\n", 1)[0]


def test_the_instructions_of_the_agent_write_the_report_after_a_choice() -> None:
    step = (Path(__file__).resolve().parents[1] / "skills" / "orchestrate" / "references" / "select.md").read_text(encoding="utf-8")
    third = next(line for line in step.splitlines() if line.startswith("3. "))
    assert "next_command" in third and "report" in third, third


def test_the_assembly_of_the_sections_takes_the_file_of_the_choice_and_says_who_is_out(run: dict) -> None:
    _select(run, "--drop", "1", "--yes")
    made = assemble_sections.assemble(run["project"], [run["run_root"].name])
    assert made["cases"] == 2 and _titles(Path(made["output"])) == {"Проверка 2", "Проверка 3"}, made
    assert "ТК-1" in made["chosen"] and "2 из 3" in made["chosen"], made


def test_the_assembly_refuses_a_choice_that_does_not_read(run: dict) -> None:
    (run["run_root"] / "selection.json").write_bytes(b"not json")
    with pytest.raises(assemble_sections.AssembleRefused):
        assemble_sections.assemble(run["project"], [run["run_root"].name])


def _summary(*, new_only: tuple[str | None, int] | None, whole_taken: bool, new: bool) -> str:
    choice = {"state": "applied", "words": "Как в прошлый раз, сняты: ТК-1.", "carried": True, "kept": 2, "total": 3, "new": int(new), "new_file": "n.csv" if new else None}
    zephyr = {"state": "built", "template": "t.csv", "file": "p/x.zephyr-import.выбор.csv", **({"new_file": "p/x.zephyr-import.выбор-нов.csv"} if new else {}), "choice": choice}
    acceptance = {"generated": 3, "accepted": 3, "outcome": "ACCEPTED_WHOLE"}
    return run_facts.human_summary(acceptance, "p/x.zephyr-scale.csv", True, new_only, "abcd1234, 01.01.2026", zephyr, whole_taken)


def test_a_repeat_with_a_choice_keeps_the_words_of_both_files() -> None:
    said = _summary(new_only=("p/y.csv", 2), whole_taken=False, new=True)
    assert "ТК-1" in said and "уже там" in said and "Оба файла сразу не грузите" in said and "x.zephyr-import.выбор-нов.csv" in said, said
    none_left = _summary(new_only=("p/y.csv", 2), whole_taken=False, new=False)
    assert "новых кейсов в файле нет" in none_left and "y.csv" not in none_left, none_left


def test_a_repeat_of_the_whole_set_with_a_choice_keeps_the_word_of_duplicates() -> None:
    said = _summary(new_only=None, whole_taken=True, new=False)
    assert "ТК-1" in said and "будут дубли" in said and "x.zephyr-import.выбор.csv" in said, said


def _finished(project: Path, root: Path) -> tuple[str, str]:
    _code, said = _command("finish", "--project", str(project), "--run", root.name)
    run_report.write_report(project, root.name)
    return said["human_summary"], (root / "report.md").read_text(encoding="utf-8")


def _source(pack: Path, folder: Path, drop: str) -> dict:  # noqa: F811  (the fixture of the flow)
    source = _distinct(pack, folder)
    _code, said = _select(source, "--drop", drop, "--yes")
    assert said["written"], said
    return source


def test_a_choice_carries_though_the_whole_csv_of_the_source_was_saved_again(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (the fixture of the flow)
    source = _source(pack, tmp_path_factory.mktemp("resaved"), "1")
    [full] = (source["run_root"] / "published").glob("*.zephyr-scale.csv")
    full.write_bytes(full.read_bytes().replace(b"\r\n", b"\n"))
    root, attempt_id = _all_carried(pack, source)
    _accepted_by_review(pack, root, attempt_id)
    said, _report = _finished(source["project"], root)
    assert said.startswith("Как в прошлый раз") and "ТК-1" in said, said


def test_a_choice_that_does_not_carry_is_said_first(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (the fixture of the flow)
    source = _source(pack, tmp_path_factory.mktemp("rewritten"), "2")
    root, attempt_id = _answered(pack, source)  # requirement 2 is edited: the one case taken out is written anew
    _accepted_by_review(pack, root, attempt_id)
    said, report = _finished(source["project"], root)
    assert said.startswith("Выбор прошлого прогона") and "не перенесён" in said, said
    [first] = [line for line in report.splitlines()[1:] if line][:1]
    assert first.startswith("Выбор прошлого прогона"), first


def test_a_full_disk_is_not_said_as_a_busy_file(run: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    real = confined_output._replace_output

    def replace(target, temporary, handle) -> None:
        if target.name.endswith(".выбор.csv"):
            raise OSError(errno.ENOSPC, "No space left on device")
        real(target, temporary, handle)

    monkeypatch.setattr(confined_output, "_replace_output", replace)
    code, said = _select(run, "--drop", "1", "--yes")
    assert (code, said["code"]) == (2, "RUN_WRITE_FAILED") and "No space left on device" in said["message"] and "выбор.csv" in said["message"], said


@contextlib.contextmanager
def _read_only(path: Path):
    path.chmod(0o444)
    try:
        yield
    finally:
        path.chmod(0o666)


@pytest.mark.skipif(os.name != "nt", reason="a read-only file is replaced and removed by its folder's rights on POSIX")
def test_a_forbidden_write_is_not_said_as_a_busy_file(run: dict) -> None:
    _select(run, "--drop", "1", "--yes")
    [chosen] = (run["run_root"] / "published").glob("*.zephyr-scale.выбор.csv")
    with _read_only(chosen):
        code, said = _select(run, "--drop", "2", "--yes")
    assert (code, said["code"]) == (2, "RUN_WRITE_FAILED") and chosen.name in said["message"], said


@pytest.mark.skipif(os.name != "nt", reason="a read-only file is replaced and removed by its folder's rights on POSIX")
@pytest.mark.parametrize("argv", [("--keep-all",), ("--drop", "2")], ids=["keep all", "a new choice"])
def test_a_forbidden_removal_is_not_said_as_a_busy_file(templated: dict, argv: tuple) -> None:
    _select(templated, "--drop", "1", "--yes")
    before = {path.name: path.read_bytes() for path in _chosen(templated)}
    with _read_only(_twin(templated)):
        code, said = _select(templated, *argv, "--yes")
    assert (code, said.get("code")) == (2, "RUN_WRITE_FAILED") and {path.name: path.read_bytes() for path in _chosen(templated)} == before, said


@pytest.fixture
def moved(run: dict, tmp_path: Path) -> dict:
    """The closed run with a choice, its project copied to another folder."""
    _select(run, "--drop", "1", "--yes")
    shutil.copytree(run["project"], tmp_path / "moved")
    return {"project": tmp_path / "moved", "run_root": tmp_path / "moved" / ".pilot-runs" / run["run_root"].name}


@pytest.mark.parametrize("argv", [("--keep-all", "--yes"), ("--drop", "2", "--yes"), ("--drop", "2")], ids=["keep all", "a new choice", "a question"])
def test_a_moved_project_with_no_run_named_refuses_in_the_same_words(moved: dict, argv: tuple) -> None:
    code, said = _command("select", "--project", str(moved["project"]), *argv)
    assert (code, said["code"]) == (2, "SELECTION_PROJECT_MOVED"), said


@pytest.mark.parametrize("argv", [("--keep-all", "--yes"), ("--drop", "2", "--yes"), ("--drop", "2")], ids=["keep all", "a new choice", "a question"])
def test_a_moved_project_refuses_a_choice_in_words_of_its_own(moved: dict, argv: tuple) -> None:
    before = _files(moved["run_root"])
    code, said = _select(moved, *argv)
    assert (code, said["code"]) == (2, "SELECTION_PROJECT_MOVED") and "в новом прогоне" in said["human"] and _files(moved["run_root"]) == before, said


def _told(run: dict) -> str:
    """What status and the report of the run say."""
    _code, status = _command("status", "--project", str(run["project"]), "--run", run["run_root"].name)
    _code, said = _command("report", "--project", str(run["project"]), "--run", run["run_root"].name)
    assert said["status"] == "ok", said
    return status["human_summary"] + (run["run_root"] / "report.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("damage", ["none", "the file", "the record"])
def test_status_and_report_of_a_moved_project_offer_no_command_of_a_choice(moved: dict, damage: str) -> None:
    if damage == "the file":
        [chosen] = (moved["run_root"] / "published").glob("*.zephyr-scale.выбор.csv")
        chosen.write_bytes(b"mine")
    if damage == "the record":
        (moved["run_root"] / "selection.json").write_bytes(b"not a record")
    text = _told(moved)
    assert "в новом прогоне" in text and not any(words in text for words in ("верни все кейсы", "ыберите кейсы заново", "назовите кейсы")), text


def test_the_report_of_a_moved_project_is_written_by_a_delivery_of_cases_too(moved: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import execution_gate

    monkeypatch.setattr(execution_gate, "mode_b_available", lambda: False)  # it reads the run once more, before the command does
    assert "Кейсы приняты" in _told(moved)


def _anew(pack: Path, source: dict) -> tuple[str, str]:  # noqa: F811  (the fixture of the flow)
    """A new run on a document of the project of *source* that carries nothing: its plan is asked without --reuse-from, the model writes every batch; finished."""
    root, attempt_id = carry_flow._repeat(pack, source, carry_flow._lines(2))
    _code, asked = carry_flow._prepare(pack, root, "plan")
    flows._put(Path(asked["result"]["answer_slot"]), {"subject": "Фикстура"})
    _code, planned = flows._api(pack, "submit", "--run-root", str(root), "--stage", "plan")
    assert planned["status"] == "ok", planned
    plan = published_plan_of(root, attempt_id)
    context = read_context_selection(root, attempt_id, plan["batches"][0]["context_receipt_digest"])
    (root / "tmp").mkdir(exist_ok=True)
    fragments = [flows._put(root / "tmp" / f"fragment-{index}.json", _fragment(plan, context, index)) for index in range(len(plan["batches"]))]
    flows._cases_to_effective(pack, {"run_root": root, "attempt_id": attempt_id, "project": source["project"], "tmp": root / "tmp",
                                     "plan": flows._put(root / "tmp" / "plan.json", plan), "fragments": fragments})
    return _finished(source["project"], root)


@pytest.mark.parametrize("folder", ["the same folder", "a moved project"])
def test_a_run_that_carries_nothing_says_the_choice_left_behind(pack: Path, tmp_path_factory: pytest.TempPathFactory, folder: str) -> None:  # noqa: F811  (the fixture of the flow)
    source = _source(pack, tmp_path_factory.mktemp("refused"), "1")
    if folder == "a moved project":
        moved_to = tmp_path_factory.mktemp("elsewhere") / "project"
        shutil.copytree(source["project"], moved_to)
        source = {"project": moved_to, "run_root": moved_to / ".pilot-runs" / source["run_root"].name}
    said, report = _anew(pack, source)
    words = f"Выбор прошлого прогона ({carry_flow._earlier(source)}) в этот набор не перенесён"
    [first] = [line for line in report.splitlines()[1:] if line][:1]
    assert said.startswith(words) and first.startswith(words), (said, first)


def test_a_run_with_autotests_is_not_told_to_name_the_cases(tmp_path: Path) -> None:
    root = tmp_path / ".pilot-runs" / ("b" * 32)
    root.mkdir(parents=True)
    record = {"schema_version": "1.0.0", "run": root.name, "document_sha256": "x", "dropped": [], "unloaded": [], "source": "a" * 32, "files": {}}
    (root / "selection.json").write_text(json.dumps(record), encoding="utf-8")
    said = {}
    for profile in ("cases-only-v1", "local-pilot-v1"):
        (root / "run-manifest.json").write_text(json.dumps({"policy_profile": profile}), encoding="utf-8")
        said[profile] = case_selection.words(case_selection.applied(tmp_path, root))
    head = "Выбор прошлого прогона (aaaaaaaa) в этот набор не перенесён: в файле все кейсы. "
    assert said == {"cases-only-v1": head + "Чтобы убрать их снова, назовите кейсы.", "local-pilot-v1": head + "Снимать кейсы можно только в прогоне «Только кейсы»."}


def test_a_choice_left_behind_is_told_where_a_file_of_answers_was_added(pack: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811  (the fixture of the flow)
    source = _source(pack, tmp_path_factory.mktemp("answers"), "1")
    (source["project"] / "docs" / "otvety.md").write_text("R1: 30 дней\n", encoding="utf-8")
    scan = flows._scan
    monkeypatch.setattr(flows, "_scan", lambda pack, *argv: scan(pack, *argv, "--docs", "docs/otvety.md"))
    said, _report = _anew(pack, source)
    assert said.startswith(f"Выбор прошлого прогона ({source['run_root'].name[:8]}, "), said


def test_a_choice_newer_than_the_set_a_repeat_took_is_told(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (the fixture of the flow)
    first = flows._front(pack, tmp_path_factory.mktemp("rollback"), "cases-only-v1", requirements=3)
    flows._cases_to_effective(pack, first)
    second, attempt_id = carry_flow._all_carried(pack, first)
    carry_flow._accepted_by_review(pack, second, attempt_id)
    _finished(first["project"], second)
    _select({"project": first["project"], "run_root": second}, "--drop", "1", "--yes")
    third, attempt_id = carry_flow._all_carried(pack, first)  # the set is taken from the first run again
    carry_flow._accepted_by_review(pack, third, attempt_id)
    said, _report = _finished(first["project"], third)
    assert said.startswith(f"Выбор прошлого прогона ({second.name[:8]}, "), said


def test_a_choice_left_behind_is_told_by_the_run_after_next(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (the fixture of the flow)
    source = _source(pack, tmp_path_factory.mktemp("twice"), "1")
    _anew(pack, source)  # its record only says that the choice did not carry
    said, _report = _anew(pack, source)
    assert said.startswith(f"Выбор прошлого прогона ({source['run_root'].name[:8]}, "), said


def test_a_choice_made_for_a_document_of_another_name_is_told_where_its_requirement_stands(pack: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811  (the fixture of the flow)
    source = _source(pack, tmp_path_factory.mktemp("renamed"), "1")
    monkeypatch.setattr(carry_flow, "DOCUMENT", "docs/requirements-1.4.md")
    said, _report = _anew(pack, source)
    assert said.startswith(f"Выбор прошлого прогона ({source['run_root'].name[:8]}, "), said


def test_a_choice_made_in_an_older_run_after_the_repeat_is_told_by_the_next_one(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (the fixture of the flow)
    first = flows._front(pack, tmp_path_factory.mktemp("late"), "cases-only-v1", requirements=3)
    flows._cases_to_effective(pack, first)
    _finished(first["project"], first["run_root"])
    second, attempt_id = _all_carried(pack, first)
    _accepted_by_review(pack, second, attempt_id)
    _finished(first["project"], second)
    _select(first, "--drop", "1", "--yes")  # the page of the first run was still open
    repeat = {"project": first["project"], "run_root": second}
    third, attempt_id = _all_carried(pack, repeat)
    _accepted_by_review(pack, third, attempt_id)
    said, _report = _finished(first["project"], third)
    assert said.startswith(f"Выбор прошлого прогона ({first['run_root'].name[:8]}, "), said
    _select(repeat, "--drop", "2", "--yes")
    _select(first, "--drop", "3", "--yes")
    fourth, attempt_id = _all_carried(pack, repeat)
    _accepted_by_review(pack, fourth, attempt_id)
    said, _report = _finished(first["project"], fourth)
    assert said.startswith("Как в прошлый раз") and f"Выбор в прогоне {first['run_root'].name[:8]}" in said and "сделан позже и здесь не применён" in said, said


def test_a_record_of_before_names_no_moment_and_is_read_as_it_was(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (the fixture of the flow)
    source = _source(pack, tmp_path_factory.mktemp("old-record"), "1")
    path = source["run_root"] / "selection.json"
    record = json.loads(path.read_bytes())
    assert record.pop("written").endswith("Z")
    path.write_text(json.dumps(record), encoding="utf-8")
    assert case_selection.applied(source["project"], source["run_root"])["kept"] == 2
    path.write_text(json.dumps({**record, "written": "вчера"}), encoding="utf-8")
    assert "не читается" in case_selection.applied(source["project"], source["run_root"])["ignored"]


def test_a_choice_of_another_document_is_not_told(pack: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811  (the fixture of the flow)
    source = _source(pack, tmp_path_factory.mktemp("another"), "1")
    monkeypatch.setattr(carry_flow, "DOCUMENT", "docs/other.md")
    monkeypatch.setattr(carry_flow, "_lines", lambda *_changed: [f"REQ-{number} " + "Пользователь видит другой экран. " * 60 for number in (1, 2, 3)])
    said, report = _anew(pack, source)
    assert "Выбор прошлого прогона" not in said + report, said


def test_a_choice_turned_off_is_not_told(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (the fixture of the flow)
    source = _source(pack, tmp_path_factory.mktemp("off"), "1")
    _select(source, "--keep-all", "--yes")
    said, report = _anew(pack, source)
    assert "Выбор прошлого прогона" not in said + report, said


def test_a_choice_turned_off_in_a_repeat_hides_the_older_one(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (the fixture of the flow)
    source = _source(pack, tmp_path_factory.mktemp("repeat-off"), "1")
    root, attempt_id = _all_carried(pack, source)
    _accepted_by_review(pack, root, attempt_id)
    said, _report = _finished(source["project"], root)
    assert said.startswith("Как в прошлый раз"), said
    _select({"project": source["project"], "run_root": root}, "--keep-all", "--yes")
    said, report = _anew(pack, source)
    assert "Выбор прошлого прогона" not in said + report, said


def test_keeping_all_answers_the_word_of_a_choice_left_behind(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:  # noqa: F811  (the fixture of the flow)
    source = _source(pack, tmp_path_factory.mktemp("answered"), "1")
    _anew(pack, source)
    [root] = [path for path in (source["project"] / ".pilot-runs").iterdir() if (path / "events.jsonl").is_file() and path.name != source["run_root"].name]
    later = {"project": source["project"], "run_root": root}
    _code, said = _select(later, "--keep-all", "--yes")
    assert said["written"] and "Выбор прошлого прогона" not in _told(later), said
