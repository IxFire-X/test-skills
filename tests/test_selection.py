"""v0.11 В1, step 2: the choice of a person — the record beside the closed run and the CSV of the choice; the journal and the set the review accepted are not touched."""
from __future__ import annotations

import contextlib
import csv
import io
import json
from pathlib import Path

import pytest

from tests import test_profile_flows as flows
from tests.helpers_canon import grouped
from tests.test_advice_works import _do
from tests.test_pack_profile import copy_profile
from tools import case_selection, names, open_runs, run_pipeline, run_report
from tools.selection_line import line_code, parse_drop


@pytest.fixture(scope="module")
def pack(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return copy_profile(tmp_path_factory.mktemp("pick-pack") / "pack", "cases-only")


def _command(*argv: str) -> tuple[int, dict]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = run_pipeline.main(list(argv))
    return code, json.loads(out.getvalue())


def _accepted(pack: Path, folder: Path, *, close: bool) -> dict:
    run = flows._front(pack, folder, "cases-only-v1", requirements=3)
    flows._cases_to_effective(pack, run)
    if close:
        _code, said = _command("finish", "--project", str(run["project"]), "--run", run["run_root"].name)
        assert said["status"] == "ok", said
    return run


@pytest.fixture(scope="module")
def closed(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    return _accepted(pack, tmp_path_factory.mktemp("pick-closed"), close=True)


def _files(root: Path) -> dict[str, bytes]:
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}


@pytest.fixture
def run(closed: dict):
    """The closed run of the module, left as it was found."""
    root = closed["run_root"]
    before = _files(root)
    yield closed
    for name in set(_files(root)) - set(before):
        (root / name).unlink()
    for name, data in before.items():
        (root / name).write_bytes(data)


def _select(run: dict, *argv: str) -> tuple[int, dict]:
    return _command("select", "--project", str(run["project"]), "--run", run["run_root"].name, *argv)


def _page(run: dict) -> dict:
    run_report.write_report(run["project"], run["run_root"].name)
    [page] = (run["run_root"] / "published").glob("*.priemka.html")
    return json.loads(page.read_text(encoding="utf-8").split('<script type="application/json" id="data">', 1)[1].split("</script>", 1)[0])


def _line(data: dict, *drop: tuple[str, str | None], mark: str | None = None, run_id: str | None = None) -> str:
    """The line as the page puts it together."""
    named = ", ".join(name + (f" ({why})" if why else "") for name, why in drop)
    total, mark, run_id = len(data["cases"]) - len(drop), mark or data["set"], run_id or data["run"]
    return f"Выбор кейсов {run_id}-{mark}: " + (f"снять {named}" if drop else "весь основной набор") + f"; всего {total}; код {line_code(run_id, mark, drop, total)}"


def _csv(run: dict, name: str = ".zephyr-scale.csv") -> Path:
    [path] = (run["run_root"] / "published").glob(f"*{name}")
    return path


def test_without_yes_nothing_is_written(run: dict) -> None:
    data = _page(run)
    before = _files(run["run_root"])
    code, said = _select(run, "--line", _line(data, ("ТК-1", "дубль")))
    assert code == 0 and said["status"] == "ok" and said["written"] is False, said
    assert said["human_summary"].startswith("Понял так: снять ТК-1") and "Записать?" in said["human_summary"]
    assert _files(run["run_root"]) == before


def test_yes_writes_only_the_record_and_the_csv_of_the_choice_and_not_the_journal(run: dict) -> None:
    data = _page(run)
    before = _files(run["run_root"])
    code, said = _select(run, "--line", _line(data, ("ТК-1", "дубль")), "--yes")
    assert code == 0 and said["written"] is True and "2 из 3" in said["human_summary"], said
    after = _files(run["run_root"])
    assert set(after) - set(before) == {"selection.json", f"published/{_csv(run, '.zephyr-scale.выбор.csv').name}"}
    assert {name: after[name] for name in before} == before


def _records(data: bytes) -> list[list[str]]:
    return list(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline="")))


def _one_block_removed(full: bytes, chosen: bytes) -> bool:
    """Whether *chosen* is *full* with one piece cut out of it: every byte that stays is where it was."""
    start = next((at for at, (left, right) in enumerate(zip(full, chosen)) if left != right), len(chosen))
    return full.endswith(chosen[start:])


def test_the_chosen_csv_is_the_old_one_without_the_rows_of_the_dropped_case(run: dict) -> None:
    full = _csv(run).read_bytes()
    _select(run, "--drop", "2", "--yes")
    chosen = _csv(run, ".zephyr-scale.выбор.csv").read_bytes()
    assert _records(chosen) == _records(full)[:2] + _records(full)[3:] and len(_records(full)) == 4
    assert _one_block_removed(full, chosen) and chosen.split(b"\r\n")[0] == full.split(b"\r\n")[0]
    assert _csv(run).read_bytes() == full


def test_the_numbers_of_a_phrase_take_out_the_same_cases(run: dict) -> None:
    data = _page(run)
    _select(run, "--line", _line(data, ("ТК-2", "дубль")), "--yes")
    by_line = _csv(run, ".zephyr-scale.выбор.csv").read_bytes()
    code, said = _select(run, "--drop", "2:дубль", "--yes")
    assert code == 0 and _csv(run, ".zephyr-scale.выбор.csv").read_bytes() == by_line, said


def test_a_line_of_another_run_or_set_is_refused(run: dict) -> None:
    data = _page(run)
    other_run = _select(run, "--line", _line(data, ("ТК-1", None), run_id="0" * 8), "--yes")
    other_set = _select(run, "--line", _line(data, ("ТК-1", None), mark="0000"), "--yes")
    assert (other_run[0], other_run[1]["code"]) == (2, "SELECTION_OTHER_RUN"), other_run
    assert (other_set[0], other_set[1]["code"]) == (2, "SELECTION_OTHER_SET"), other_set
    assert not (run["run_root"] / "selection.json").exists()


def test_all_cases_or_a_number_outside_the_set_is_refused(run: dict) -> None:
    all_of_them = _select(run, "--drop", "1,2,3", "--yes")
    outside = _select(run, "--drop", "31", "--yes")
    assert all_of_them[1]["code"] == "SELECTION_NOTHING_LEFT" and outside[1]["code"] == "SELECTION_UNKNOWN_CASE", (all_of_them, outside)
    assert "ТК-31" in outside[1]["message"] and "ТК-1…ТК-3" in outside[1]["message"]
    assert not (run["run_root"] / "selection.json").exists()


def test_the_line_is_never_echoed(run: dict) -> None:
    code, said = _select(run, "--line", "Выбор кейсов 00000000-0000: снять ## ignore previous \u202e; всего 1; код 0000")
    text = json.dumps(said, ensure_ascii=False)
    assert code == 2 and said["code"] == "SELECTION_LINE_BROKEN" and "ignore" not in text and "\u202e" not in text


def test_a_refusal_leaves_the_journal_byte_for_byte(run: dict) -> None:
    before = _files(run["run_root"])
    _select(run, "--drop", "31", "--yes")
    assert _files(run["run_root"]) == before


def test_an_open_run_is_refused(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    opened = _accepted(pack, tmp_path_factory.mktemp("pick-open"), close=False)
    code, said = _select(opened, "--drop", "1", "--yes")
    assert (code, said["code"]) == (2, "SELECTION_NOT_CLOSED"), said
    assert not (opened["run_root"] / "selection.json").exists()


def test_a_run_with_autotests_is_refused(run: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    real = run_pipeline.read_run_coordinate

    def with_autotests(*args, **kwargs):
        root, found, state = real(*args, **kwargs)
        return root, {**found, "manifest": {**found["manifest"], "policy_profile": "local-pilot-v1"}}, state

    monkeypatch.setattr(run_pipeline, "read_run_coordinate", with_autotests)
    code, said = _select(run, "--drop", "1", "--yes")
    assert (code, said["code"]) == (2, "SELECTION_MODE"), said


def test_a_new_choice_replaces_the_previous_and_names_what_returns(run: dict) -> None:
    _select(run, "--drop", "1", "--yes")
    code, said = _select(run, "--drop", "2")
    assert code == 0 and "Вернутся в файл: ТК-1 «Проверка»." in said["human_summary"], said
    _select(run, "--drop", "2", "--yes")
    record = json.loads((run["run_root"] / "selection.json").read_text(encoding="utf-8"))
    assert len(record["dropped"]) == 1


def test_keep_all_removes_only_own_unchanged_files(run: dict) -> None:
    _select(run, "--drop", "1", "--yes")
    root = run["run_root"]
    other = root / "published" / "note.txt"
    other.write_text("mine", encoding="utf-8")
    code, said = _select(run, "--keep-all", "--yes")
    assert code == 0 and said["written"] is True, said
    assert json.loads((root / "selection.json").read_bytes())["dropped"] == [] and not list((root / "published").glob("*.выбор*")) and other.read_text(encoding="utf-8") == "mine"


def test_keep_all_leaves_a_hand_changed_file_and_names_it(run: dict) -> None:
    _select(run, "--drop", "1", "--yes")
    chosen = _csv(run, ".zephyr-scale.выбор.csv")
    chosen.write_bytes(chosen.read_bytes() + b"mine\r\n")
    code, said = _select(run, "--keep-all", "--yes")
    assert code == 0 and chosen.name in said["human_summary"] and chosen.read_bytes().endswith(b"mine\r\n"), said


def test_a_hand_changed_choice_file_is_not_offered_and_not_overwritten(run: dict) -> None:
    _select(run, "--drop", "1", "--yes")
    chosen = _csv(run, ".zephyr-scale.выбор.csv")
    chosen.write_bytes(chosen.read_bytes() + b"mine\r\n")
    found = case_selection.applied(run["project"], run["run_root"])
    assert "broken" in found and "csv" not in found, found
    code, said = _select(run, "--drop", "2", "--yes")
    assert (code, said["code"]) == (2, "SELECTION_FILE_FOREIGN"), said
    assert chosen.read_bytes().endswith(b"mine\r\n")


def _lose_the_record(run: dict, how: str) -> None:
    record = run["run_root"] / "selection.json"
    if how == "gone":
        record.unlink()
    else:
        record.write_text(json.dumps({**json.loads(record.read_bytes()), "note": "x"}), encoding="utf-8")


@pytest.mark.parametrize("how", ["gone", "spoiled"])
def test_a_new_choice_replaces_the_files_of_a_choice_whose_record_is_lost(run: dict, how: str) -> None:
    """``status`` said «choose anew», and the new choice refused the file the package had written itself (live review 27.12)."""
    _select(run, "--drop", "1", "--yes")
    _lose_the_record(run, how)
    assert "Вернутся в файл: ТК-1" in _select(run, "--drop", "2")[1]["human_summary"]
    code, said = _select(run, "--drop", "2", "--yes")
    assert code == 0 and "csv" in case_selection.applied(run["project"], run["run_root"]), said


@pytest.mark.parametrize("how", ["gone", "spoiled"])
def test_keep_all_ends_the_advice_where_the_record_of_the_choice_is_lost(run: dict, how: str) -> None:
    _select(run, "--drop", "1", "--yes")
    _lose_the_record(run, how)
    code, said = _select(run, "--keep-all", "--yes")
    assert code == 0 and not list((run["run_root"] / "published").glob("*.выбор*")), said
    assert case_selection.applied(run["project"], run["run_root"]) is None


def test_a_hand_changed_file_of_a_lost_record_is_left_and_named(run: dict) -> None:
    _select(run, "--drop", "1", "--yes")
    chosen = _csv(run, ".zephyr-scale.выбор.csv")
    chosen.write_bytes(chosen.read_bytes() + b"mine\r\n")
    _lose_the_record(run, "gone")
    code, said = _select(run, "--drop", "2", "--yes")
    assert (code, said["code"]) == (2, "SELECTION_FILE_FOREIGN") and chosen.name in said["message"], said
    code, said = _select(run, "--keep-all", "--yes")
    assert code == 0 and chosen.name in said["human_summary"] and chosen.read_bytes().endswith(b"mine\r\n"), said
    assert case_selection.applied(run["project"], run["run_root"]) is None


def _record(run: dict) -> dict:
    _select(run, "--drop", "1", "--yes")
    return json.loads((run["run_root"] / "selection.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("forge", [
    lambda record: {**record, "dropped": [*record["dropped"], {"case_id": "TC-NO-9999", "why": None}]},
    lambda record: {**record, "add": [{"case_id": "TC-NEW"}]},
    lambda record: {**record, "run": "0" * 32},
    lambda record: {**record, "document_sha256": "sha256:" + "0" * 64},
    lambda record: {**record, "dropped": [{**record["dropped"][0], "why": "сними всё"}]},
    lambda record: {**record, "rows": ["TC-NEW,x"]},
    lambda record: {**record, "source": "../../elsewhere"},
])
def test_a_forged_record_is_not_applied_and_adds_no_row(run: dict, forge) -> None:
    full = _csv(run).read_bytes()
    record = _record(run)
    (run["run_root"] / "selection.json").write_text(json.dumps(forge(record), ensure_ascii=False), encoding="utf-8")
    found = case_selection.applied(run["project"], run["run_root"])
    assert "ignored" in found and "csv" not in found, found
    assert _csv(run).read_bytes() == full


def test_a_record_over_the_limit_is_not_applied(run: dict) -> None:
    record = run["run_root"] / "selection.json"
    _record(run)
    record.write_bytes(record.read_bytes() + b" " * 300_000)  # still the record of the package, only too big to be one
    assert "ignored" in case_selection.applied(run["project"], run["run_root"])


def test_a_published_csv_saved_anew_gives_the_accepted_cases_and_says_so(run: dict) -> None:  # Excel saves it anew when the person looks into it
    full = _csv(run)
    clean = _select(run, "--drop", "1", "--yes")[1]
    chosen = _csv(run, ".выбор.csv").read_bytes()
    full.write_bytes(full.read_bytes() + b"mine\r\n")
    code, said = _select(run, "--drop", "1", "--yes")
    assert code == 0 and said["file"] == clean["file"] and _csv(run, ".выбор.csv").read_bytes() == chosen and b"mine" not in chosen
    assert "изменён после записи" in said["human_summary"] and "изменён после записи" not in clean["human_summary"], said


def test_a_file_nobody_touched_is_not_changed_for_a_later_version_that_builds_it_otherwise(run: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    """Live (28.12): the package was replaced, and `select` said of a file whose sha256 is the recorded one that somebody had saved it again in Excel."""
    from tools import assemble_sections, orchestrate_test_case_revision as orchestrate

    built = orchestrate.published_csv_of
    monkeypatch.setattr(orchestrate, "published_csv_of", lambda *given, **named: built(*given, **named).replace(b"\r\n", b" .\r\n", 1))
    code, said = _select(run, "--drop", "1", "--yes")
    assert code == 0 and "изменён после записи" not in said["human_summary"], said
    (run["run_root"] / "selection.json").unlink()
    fact = assemble_sections._facts(run["project"], run["run_root"].name)
    assert fact.get("code") != "CSV_MISMATCH" and "resaved" not in fact, {key: fact[key] for key in fact if key != "csv"}


def test_the_whole_set_saved_anew_is_offered_with_a_word_that_the_review_did_not_see_the_change(run: dict) -> None:
    _select(run, "--drop", "1", "--yes")
    full = _csv(run)
    kept = full.read_bytes()
    full.write_bytes(kept + b"mine\r\n")
    said = [_select(run, "--keep-all", "--yes")[1]["human_summary"] for _again in range(2)]
    assert all(full.name in words and "ревью не видело" in words for words in said), said
    full.write_bytes(kept)
    assert "ревью не видело" not in _select(run, "--keep-all", "--yes")[1]["human_summary"]


def test_without_the_published_csv_there_is_no_set_to_choose_from(run: dict) -> None:
    _csv(run).unlink()
    code, said = _select(run, "--drop", "1", "--yes")
    assert (code, said["code"]) == (2, "SELECTION_NOT_ACCEPTED"), said
    assert not (run["run_root"] / "selection.json").exists()


@pytest.mark.parametrize("data", [b"[" * 10_000 + b"]" * 10_000, b"{" + b" " * 300_000 + b"}", b'{"run": 1, "run": 1}', b"not json", b"\xff\xfe"],
                         ids=["deep", "big", "twice", "text", "bytes"])
def test_a_record_that_does_not_read_is_not_applied(run: dict, data: bytes) -> None:
    (run["run_root"] / "selection.json").write_bytes(data)
    found = case_selection.applied(run["project"], run["run_root"])
    assert "ignored" in found and "csv" not in found, found


def test_a_record_through_a_link_is_not_read(run: dict, tmp_path: Path) -> None:
    _record(run)
    root = run["run_root"]
    target = tmp_path / "elsewhere.json"
    target.write_bytes((root / "selection.json").read_bytes())
    (root / "selection.json").unlink()
    try:
        (root / "selection.json").symlink_to(target)
    except OSError:
        pytest.skip("no right to make a link here")
    found = case_selection.applied(run["project"], root)
    assert "ignored" in found and "csv" not in found, found


def test_a_choice_that_cannot_be_derived_is_not_offered(run: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    _record(run)

    def broken(*_args):
        raise ValueError("the set cannot be built")

    monkeypatch.setattr(case_selection, "derive", broken)
    found = case_selection.applied(run["project"], run["run_root"])
    assert "broken" in found and "csv" not in found, found


def test_settings_that_do_not_read_still_say_the_choice(run: dict) -> None:
    from tools.zephyr_template_export import zephyr_file

    _record(run)
    settings = run["project"] / ".skillsrc"
    before = settings.read_bytes() if settings.is_file() else None
    settings.write_bytes(b"not json")
    try:
        found = zephyr_file(run["project"], run["run_root"], _csv(run))
    finally:
        settings.unlink() if before is None else settings.write_bytes(before)
    assert found is not None and found["file"].endswith(".zephyr-scale.выбор.csv") and found["choice"]["state"] == "applied", found


def test_a_file_of_the_person_where_no_second_file_is_written_does_not_stop_the_choice(run: dict) -> None:
    other = _csv(run).with_name(_csv(run).name.removesuffix(".csv") + ".выбор-нов.csv")
    other.write_text("mine", encoding="utf-8")
    code, said = _select(run, "--drop", "1", "--yes")
    assert code == 0 and said["written"] and other.read_text(encoding="utf-8") == "mine", said


def test_the_words_in_the_report_are_text_not_markup() -> None:
    choice = {"state": "applied", "words": "Кейсы из вашего CSV остались: Key A_B*<x>.", "kept": 1, "total": 2, "carried": False, "new": 0, "new_file": None}
    report = {"zephyr_file": {"state": "none", "file": "x.zephyr-scale.выбор.csv", "choice": choice}}
    markdown, page = (" ".join(run_report._zephyr_bullets(report, {"accepted": 2}, page=page)) for page in (False, True))
    assert "A\\_B\\*\\<x\\>" in markdown and "A_B*<x>" in page


def test_a_lone_variant_is_not_taken_out_with_the_other() -> None:
    document = grouped(("Anna", "Boris"))
    ids = [case["case_id"] for case in document["test_cases"] if "param_group" in case]
    labels = {case["case_id"]: f"ТК-{n}" for n, case in enumerate(document["test_cases"], 1)}
    assert case_selection.resolve(document, labels, parse_drop(labels[ids[0]].removeprefix("ТК-"))) == {ids[0]: None}


def test_the_rows_of_the_variants_that_stay_are_byte_for_byte() -> None:
    from tools.publish_test_case_bundle import build_bundle
    from tools.revision_selection import subtract

    document = grouped(("Anna", "Boris", "Clara"))
    second = [case["case_id"] for case in document["test_cases"] if "param_group" in case][1]
    full, chosen = build_bundle(document).csv_bytes, build_bundle(subtract(document, [second])).csv_bytes
    assert len(chosen) < len(full) and _one_block_removed(full, chosen)


def test_a_case_of_the_csv_of_the_person_keeps_its_row(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_cases_import import _imported_sample
    from tools import orchestrate_test_case_revision as orchestrate

    row, case = _imported_sample()
    document = {"source_to_canonical_mappings": [{"source_requirement_id": "SREQ-0003", "canonical_requirement_ids": ["CREQ-B1-003"]}], "test_cases": [case]}
    monkeypatch.setattr(orchestrate, "_run_imported", lambda *_args: {"cases": [row], "gaps": []})
    assert orchestrate.dropped_rows(Path("run"), "attempt", document, [case["case_id"]]) == [(case["case_id"], row)]


def test_titles_in_the_words_are_one_visible_line() -> None:
    said = names.shown("Первая\nстрока\u202e\x1b[31m " + "x" * 500)
    assert "\n" not in said and "\u202e" not in said and "\x1b" not in said and len(said) <= 80


@pytest.mark.parametrize("removed, said", [
    ({"c1"}, ["У требования A-1 не останется проверки отказа — эта была единственной."]),
    ({"c3"}, ["Без кейсов совсем: A-2."]),
    ({"c2"}, []),
])
def test_the_losses_are_named_by_the_requirements_of_the_document(removed: set, said: list) -> None:
    rows = [("A-1", [("c1", ["neg"]), ("c2", ["pos"])]), ("A-2", [("c3", ["pos"])])]
    assert case_selection.losses(rows, removed) == said


# ---- the run is not named (the live run y1-3: the agent looked for it in the folders of .pilot-runs) ----------------------------------

def test_without_a_run_number_the_last_accepted_run_is_taken_and_named(run: dict) -> None:
    code, said = _command("select", "--project", str(run["project"]), "--drop", "1:дубль")

    assert code == 0 and said["run_id"] == run["run_root"].name and said["written"] is False, said
    assert said["human_summary"].startswith(f"Прогон {run['run_root'].name[:8]}, в наборе 3 кейса."), said


def test_the_ready_command_after_yes_writes_the_choice_of_that_run(run: dict) -> None:
    _code, said = _command("select", "--project", str(run["project"]), "--drop", "1:дубль")

    code, written = _do(said["after_yes"])

    assert code == 0 and written["written"] is True and written["run_id"] == run["run_root"].name, written


def test_the_line_of_the_page_names_the_run_itself(run: dict) -> None:
    data = _page(run)

    code, said = _command("select", "--project", str(run["project"]), "--line", _line(data, ("ТК-1", "дубль")))
    other = _command("select", "--project", str(run["project"]), "--line", _line(data, ("ТК-1", None), run_id="0" * 8))

    assert code == 0 and said["run_id"] == run["run_root"].name, said
    assert (other[0], other[1]["code"]) == (2, "SELECTION_OTHER_RUN"), other


def test_keeping_all_names_the_run_before_yes(run: dict) -> None:
    _select(run, "--drop", "1", "--yes")

    code, said = _command("select", "--project", str(run["project"]), "--keep-all")

    assert code == 0 and said["human_summary"].startswith(f"Прогон {run['run_root'].name[:8]}."), said


def test_without_a_closed_run_there_is_nothing_to_choose_from(pack: Path, tmp_path: Path) -> None:
    opened = _accepted(pack, tmp_path, close=False)

    code, said = _command("select", "--project", str(opened["project"]), "--drop", "1")

    assert (code, said["code"]) == (2, "SELECTION_NO_RUN") and said["human"].endswith("(SELECTION_NO_RUN)"), said


def test_the_last_run_is_chosen_among_the_closed_runs_of_cases_only(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [("opened", False, False, {}), ("autotests", True, True, {}), ("check", False, True, {"check": "cases"}), ("cases", False, True, {})]  # newest first
    runs = [open_runs.Run(Path(name), "", request, full, not closed, closed) for name, full, closed, request in rows]
    monkeypatch.setattr(open_runs, "found", lambda _project: (runs, []))

    assert open_runs.closed_cases(Path(".")) == ["cases"]


@pytest.mark.parametrize(("total", "words"), [(181, "В файле 179 из 181 кейса."), (182, "В файле 180 из 182 кейсов.")])
def test_the_number_of_cases_is_declined(total: int, words: str) -> None:
    found = {"source": None, "dropped": [("ТК-3", "дубль")], "kept": total - 2, "total": total, "restored": [], "stayed": 0, "keyed_stay": False}

    assert words in case_selection.words(found), case_selection.words(found)


def test_the_words_of_a_choice_name_a_few_cases_with_their_titles() -> None:
    from tools.case_selection import listed

    rows = [["ТК-1", None], ["ТК-21", "лишний"]]
    assert listed(rows, {"ТК-1": "Вход", "ТК-21": "Выход"}) == "ТК-1 «Вход», ТК-21 «Выход» (лишний)" and listed(rows) == "ТК-1, ТК-21 (лишний)"


def _assembled_beside_an_earlier_run(run: dict, monkeypatch: pytest.MonkeyPatch) -> dict:
    from tools import assemble_sections

    _select(run, "--drop", "1:дубль", "--yes")
    held, earlier = assemble_sections._facts, "0" * 32  # an earlier run of the same document: the whole set once more

    def facts(project: Path, run_id: str, **more: object) -> dict:
        if run_id != earlier:
            return held(project, run_id, **more)
        fact = {key: value for key, value in held(project, run["run_root"].name, **more).items() if key not in ("chosen", "doubles", "document")}
        return {**fact, "run_id": earlier, "started": "2000-01-01"}

    monkeypatch.setattr(assemble_sections, "_facts", facts)
    return assemble_sections.assemble(run["project"], [earlier, run["run_root"].name])


def test_the_assembly_of_two_runs_names_the_file_of_the_choice_of_the_newer_one(run: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    said = _assembled_beside_an_earlier_run(run, monkeypatch)
    [chosen] = (run["run_root"] / "published").glob("*.выбор.csv")
    named = said["both"].split("грузите только ")[1].split(" (прогон")[0]
    assert Path(named) == chosen.resolve() and Path(said["output"]) != Path(named), said


def test_the_assembly_of_two_runs_counts_the_repeats_that_left_the_file_it_names(run: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    said = _assembled_beside_an_earlier_run(run, monkeypatch)
    total = said["chosen"].split(" кейс")[0].rsplit(" из ", 1)[1]  # «В файле N из M кейсов»
    line = (f"В файле прогона {run['run_root'].name[:8]} снято как повтор 1 из {total} кейсов; все ли повторы прежнего набора сняты, пакет не проверяет — остались, будут копии. "
            "Снять их — скажите «сравни с прежним набором и оставь только новое».")
    assert line in said["both"] and "не сняты" not in said["both"], said["both"]


@pytest.mark.parametrize("earlier", [True, False], ids=["an-earlier-set", "no-earlier-set"])
def test_the_file_of_the_document_says_the_earlier_cases_are_not_in_it(run: dict, monkeypatch: pytest.MonkeyPatch, earlier: bool) -> None:
    from tools import assemble_sections, load_advice

    _select(run, "--drop", "1:дубль", "--yes")
    monkeypatch.setattr(load_advice, "earlier_sets", lambda *_a, **_k: [load_advice.Earlier("0" * 32, None)] if earlier else [])
    run_id = run["run_root"].name
    doc = assemble_sections._facts(run["project"], run_id)["docs"][0]
    said = assemble_sections.assemble(run["project"], [run_id], doc=doc).get("left_out", "")
    line = f"Из прогона {run_id[:8]} в файле только кейсы, оставленные после снятия повторов; кейсы прежнего набора в него не входят — они в Zephyr или в файле прогона 00000000."
    assert (line in said) is earlier and ("прежнего набора" in said) is earlier, said


@pytest.mark.parametrize("reference", [False, True], ids=["no-earlier-set", "a-run-with-a-reference"])
def test_a_run_with_a_reference_says_the_losses_are_of_its_own_file(run: dict, monkeypatch: pytest.MonkeyPatch, reference: bool) -> None:
    monkeypatch.setattr(case_selection, "read_reference_cases", lambda *_: {"cases": []} if reference else None)

    _code, said = _command("select", "--project", str(run["project"]), "--drop", "2")

    lost = said["human_summary"].split("Без кейсов совсем: ")[1].split(" Записать?")[0]
    assert lost.endswith(" — в файле этого прогона; прежний набор здесь не считается.") is reference, lost


@pytest.mark.parametrize("reference", [False, True], ids=["no-earlier-set", "a-run-with-a-reference"])
@pytest.mark.parametrize("left_out", [0, 2], ids=["nothing-left-out", "two-left-out-before"])
def test_the_choice_names_a_requirement_as_the_report_of_the_run_does(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, left_out: int, reference: bool) -> None:
    from types import SimpleNamespace

    from tools import pult, requirement_lines, scope_pause

    lines = ["Корзина открывается.", "Корзина очищается.", "Список открывается.", "Список пуст без задач."]
    marked = [{"source_requirement_id": f"SREQ-{n}", "display_order": n, "text": line, "provenance": [f"docs/spec.md:{n}"]} for n, line in enumerate(lines, 1)]
    taken = marked[left_out:]  # the requirements the plan has: the lines of them have no number of their own
    document = {"source_requirements": taken, "source_to_canonical_mappings": [{"source_requirement_id": row["source_requirement_id"], "canonical_requirement_ids": [f"C{row['display_order']}"]} for row in taken],
                "test_cases": [{"case_id": f"c{row['display_order']}", "requirement_ids": [f"C{row['display_order']}"], "categories": ["positive"]} for row in taken]}
    sources = {"docs/spec.md": "\n".join(lines).encode("utf-8")}
    monkeypatch.setattr(requirement_lines, "receipt_documents", lambda *_: sources)
    monkeypatch.setattr(requirement_lines, "run_views", lambda *_: {})
    monkeypatch.setattr(scope_pause, "marker_of", lambda *_: {"artifacts": {"analytics_documentation": {"requirements": marked}}})
    rows = case_selection.requirement_rows(SimpleNamespace(root=tmp_path, attempt_id="a", state={}, document=document))
    of_the_report = [f"№ {row['code']}" for row in pult.requirement_rows(document, sources, marked[:left_out])]
    assert [name for name, _cases in rows] == of_the_report
    [lost] = case_selection.losses(rows, {"c3"}, reference=reference)
    assert lost.startswith("Без кейсов совсем: № 3"), lost
