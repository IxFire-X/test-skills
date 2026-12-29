"""v1.0: what the advice for Zephyr reads of the earlier runs (``load_advice``), and what a person is told through the commands.

The fates of the earlier cases are held by the table and the histories of ``tests/test_zephyr_fates``, the words by ``tests/test_zephyr_words``."""
from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.test_reuse_cases import _all, _follow, _source
from tools import run_report
from tools.load_advice import about, earlier_sets, loaded_from, not_carried_said, renamed_sets


def test_a_carried_case_taken_out_as_a_double_is_not_sent_to_the_archive(tmp_path: Path, capsys: pytest.CaptureFixture[str], one_document: None) -> None:
    second = _follow(_source(tmp_path))  # a run of its own: the runs of a shared fixture are the earlier sets of its other tests
    _all(second)
    _finish(second, capsys)
    said = _select(second, capsys, "--drop", "1:дубль")
    assert _row(said, "- по прогону ").endswith(": убрать в архив лишние копии: 1, загружать нечего: новых кейсов нет;"), said


def test_a_carried_case_brought_back_is_named_to_be_taken_out_of_the_archive(tmp_path: Path, capsys: pytest.CaptureFixture[str], one_document: None) -> None:
    """The reviewer's story C2 (27.12): archived by the advice, then «верни все кейсы» — the row said only «загружать нечего»."""
    second = _follow(_source(tmp_path))
    _all(second)
    _finish(second, capsys)
    _select(second, capsys, "--drop", "1:неверный")
    said = _select(second, capsys, "--keep-all")
    for start in ("- по прогону ", "- этот файл уже грузили"):
        assert "вернуть из архива, если убирали: 1" in _row(said, start), said


def test_every_case_the_choice_holds_out_is_named_with_why(tmp_path: Path, capsys: pytest.CaptureFixture[str], one_document: None) -> None:
    from tools.case_selection import held_out
    from tools.run_journal import derive_state

    second = _follow(_source(tmp_path))
    _all(second)
    _finish(second, capsys)
    _select(second, capsys, "--drop", "1:неверный")
    [(name, why)] = held_out(second["project"], second["run_root"], derive_state(second["run_root"])).items()
    assert name.startswith("ТК-1 «") and why == "неверный"


def _set(*requirements: str, title: str = "Проверка") -> dict[str, Any]:
    return {"source_requirements": [{"source_requirement_id": name, "text": f"{name}. Текст.", "provenance": ["docs/a.md:1"]} for name in requirements],
            "source_to_canonical_mappings": [{"source_requirement_id": name, "canonical_requirement_ids": [f"C-{name}"]} for name in requirements],
            "test_cases": [{"case_id": f"TC-{name}", "title": f"{title} {name}", "requirement_ids": [f"C-{name}"]} for name in requirements]}


def _run(project: Path, name: str, docs: list[str], *, csv: bool = True, cases: str | None = None) -> Path:
    root = project / ".pilot-runs" / (name * 32)
    (root / "published").mkdir(parents=True)
    (root / "events.jsonl").write_bytes(b"not a journal\n")  # the journal of an earlier run is not read
    (root / "run-manifest.json").write_text(json.dumps({"scan_request": {"docs": docs, **({"cases": cases} if cases else {})}}), encoding="utf-8")
    if csv:
        (root / "published" / "TCDOC-a.r1.zephyr-scale.csv").write_bytes(b"x")
    return root


@pytest.mark.parametrize(("docs", "found"), [(["docs/a.md"], True), (["docs/a.md#Вход"], True), (["docs/b.md", "docs/a.md"], True), (["docs/b.md"], False)],
                         ids=["the same", "its section", "one of two", "another"])
def test_a_set_of_the_same_document_is_found(tmp_path: Path, docs: list[str], found: bool) -> None:
    root = _run(tmp_path, "a", ["docs/a.md"])
    _run(tmp_path, "b", docs)
    assert [row.run_id for row in earlier_sets(tmp_path, root)] == (["b" * 32] if found else [])


_TEXTS = ("FR-01. Имя клиники не длиннее 50 знаков.", "FR-02. Телефон — ровно 10 цифр.", "FR-03. Список владельцев по пять на странице.")


def _set_of(project: Path, name: str, docs: list[str], texts: tuple[str, ...]) -> Path:
    root = _run(project, name, docs)
    (root / "published" / "TCDOC-a.r1.json").write_text(json.dumps(_texts(texts)), encoding="utf-8")
    return root


def _texts(texts: tuple[str, ...]) -> dict[str, Any]:
    return {"test_cases": [], "source_to_canonical_mappings": [], "source_requirements": [{"source_requirement_id": f"SREQ-{n}", "text": text, "provenance": [f"x.md:{n}"]} for n, text in enumerate(texts)]}


@pytest.mark.parametrize("ours, theirs, name", [
    (_TEXTS, _TEXTS, "docs/requirements.md"),
    ((*_TEXTS, "FR-04. Новое правило о визитах."), (_TEXTS[0], "Телефон состоит из ровно 10 цифр (FR-02).", "FR-09. Совсем другое правило прежнего документа."), "docs/requirements.md"),
    (_TEXTS, ("FR-01. Визит создаётся по дате.", "FR-02. Описание визита обязательно.", "FR-03. Дату визита менять нельзя."), None),
    (_TEXTS, (_TEXTS[0], "FR-08. Описание визита обязательно.", "FR-09. Дату визита менять нельзя."), None),
    (_TEXTS, (_TEXTS[0], "FR-08. Описание визита обязательно."), None),
    (_TEXTS, (*_TEXTS[:2], "FR-08. Описание визита обязательно.", "FR-09. Дату визита менять нельзя."), "docs/requirements.md"),
    (_TEXTS, ("Телефон состоит из ровно 10 цифр.",), None),
    (_TEXTS, _TEXTS[1:], "docs/requirements.md"),
    (_TEXTS, (_TEXTS[1],), "docs/requirements.md"),
    (_TEXTS[1:2], ("Телефон состоит из ровно 10 цифр.",), None),
], ids=["renamed", "a new version told otherwise", "another document with the same numbers", "one common rule", "one of two", "half", "one rule told otherwise among many",
        "merged whole into a bigger one", "one requirement word for word", "one requirement told otherwise"])
def test_a_set_of_the_document_under_another_name_is_told_by_its_requirements(tmp_path: Path, ours: tuple[str, ...], theirs: tuple[str, ...], name: str | None) -> None:
    root = _run(tmp_path, "a", ["docs/trebovaniya.md"])
    _set_of(tmp_path, "b", ["docs/requirements.md"], theirs)
    assert [names for _set, names in renamed_sets(tmp_path, root, _texts(ours))] == ([[name]] if name else [])


def test_two_former_rules_like_one_of_ours_make_no_former_version(tmp_path: Path) -> None:
    root = _run(tmp_path, "a", ["docs/trebovaniya.md"])
    _set_of(tmp_path, "b", ["docs/requirements.md"], ("Пароль не короче 8 символов.", "Логин не короче 3 символов."))
    assert renamed_sets(tmp_path, root, _texts((*_TEXTS, "Пароль не короче 8 символов."))) == []


def test_a_document_that_grew_under_another_name_is_still_the_former_one(tmp_path: Path) -> None:
    """The share is of the former requirements alone: fifteen new ones beside them take nothing away."""
    fields = ("имя", "телефон", "адрес", "город", "почта", "сайт", "логин", "фамилия", "отчество", "паспорт")
    old = tuple(f"Поле «{field}» клиента хранится в карточке." for field in fields)
    new = tuple(f"Отчёт номер {word} выгружается бухгалтером ежемесячно." for word in "первый второй третий пятый шестой седьмой восьмой девятый десятый сотый малый новый общий годовой сводный".split())
    root = _run(tmp_path, "a", ["docs/trebovaniya.md"])
    _set_of(tmp_path, "b", ["docs/requirements.md"], old)
    assert [names for _set, names in renamed_sets(tmp_path, root, _texts((*old, *new)))] == [["docs/requirements.md"]]


def test_a_set_of_the_same_document_or_one_that_does_not_read_is_no_renamed_one(tmp_path: Path) -> None:
    root = _run(tmp_path, "a", ["docs/a.md"])
    _set_of(tmp_path, "b", ["docs/a.md"], _TEXTS)  # ``earlier_sets`` has it
    _run(tmp_path, "c", ["docs/b.md"])  # no document of the set
    assert renamed_sets(tmp_path, root, _texts(_TEXTS)) == []


def test_two_sections_are_two_documents(tmp_path: Path) -> None:
    root = _run(tmp_path, "a", ["docs/a.md#Вход"])
    _run(tmp_path, "b", ["docs/a.md#Выход"])
    assert earlier_sets(tmp_path, root) == []


@pytest.mark.parametrize("ours, theirs, found", [("Глава", "Подраздел", True), ("Подраздел", "Глава", True), ("Подраздел", "Другая", False), ("Глава", "Нет такого", False)],
                         ids=["a part of ours", "a chapter around ours", "another chapter", "a section the document has no more"])
def test_a_chapter_and_its_part_have_a_common_part(tmp_path: Path, ours: str, theirs: str, found: bool) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "a.md").write_text("\ufeff# Док\n\n## Глава\n\n### Подраздел\n\nТекст.\n\n## Другая\n\nТекст.\n", encoding="utf-8")
    root = _run(tmp_path, "a", [f"docs/a.md#{ours}"])
    _run(tmp_path, "b", [f"docs/a.md#{theirs}"])
    assert [row.run_id for row in earlier_sets(tmp_path, root)] == (["b" * 32] if found else [])


def test_a_run_with_no_file_is_no_set(tmp_path: Path) -> None:
    root = _run(tmp_path, "a", ["docs/a.md"])
    _run(tmp_path, "b", ["docs/a.md"], csv=False)
    assert earlier_sets(tmp_path, root) == []


def test_a_run_by_the_export_is_told_apart(tmp_path: Path) -> None:
    root = _run(tmp_path, "a", ["docs/a.md"])
    _run(tmp_path, "b", ["docs/a.md"], cases="export.csv")
    assert [row.by_export for row in earlier_sets(tmp_path, root)] == [True]


def test_a_run_that_does_not_read_is_passed_by(tmp_path: Path) -> None:
    root = _run(tmp_path, "a", ["docs/a.md"])
    (_run(tmp_path, "b", ["docs/a.md"]) / "run-manifest.json").write_bytes(b"[")
    assert earlier_sets(tmp_path, root) == []


@pytest.mark.parametrize(("docs", "words"), [(["docs/a.md"], "по этому документу"), (["docs/a.md#Вход"], "по разделу «Вход»"),
                                             (["docs/a.md#Вход", "docs/a.md#Выход"], "по этим разделам"), (["docs/a.md", "docs/b.md"], "по этим документам")])
def test_the_archive_is_of_what_this_run_covers(docs: list[str], words: str) -> None:
    """A set of the whole document may lie there: only the cases of this section make way for the new ones."""
    assert about(docs) == words


def _named(monkeypatch: pytest.MonkeyPatch, documents: Callable[[Path, Path], list[str]]) -> None:
    for place in ("tools.load_advice.requested_documents", "tools.zephyr_fates.requested_documents"):
        monkeypatch.setattr(place, documents)


@pytest.fixture
def one_document(monkeypatch: pytest.MonkeyPatch) -> None:
    """The runs of the fixtures are made without a scan, so their manifest names no document: all are of one."""
    _named(monkeypatch, lambda _project, _run: ["docs/a.md"])


def _report_text(run: dict) -> str:
    """The text of ``report.md`` as the run builds it: the section of the advice is handed beside the data of ``report.json``."""

    handed: dict[str, Any] = {}
    report = run_report.build_report(run["project"], run["run_root"].name, handed=handed)[0]
    return run_report.render_markdown({**report, "zephyr_said": handed.get("zephyr_said")})


def _row(said: str, start: str) -> str:
    [row] = [line for line in said.splitlines() if line.startswith(start)]
    return row


def _finish(run: dict, capsys: pytest.CaptureFixture[str]) -> list[str]:
    from tools import run_pipeline

    capsys.readouterr()
    run_pipeline.main(["finish", "--project", str(run["project"]), "--run", run["run_root"].name])
    return json.loads(capsys.readouterr().out)["human_summary"].splitlines()


def test_finish_of_a_third_run_tells_of_the_set_it_did_not_take(accepted: dict, capsys: pytest.CaptureFixture[str], one_document: None) -> None:
    second = _follow(accepted)
    _all(second)
    assert "загружать нечего" in _row("\n".join(_finish(second, capsys)), "- по прогону ")
    third = _follow(second)
    _all(third)
    assert _row("\n".join(_finish(third, capsys)), "- по другому или не помните: ").partition(": ")[2].startswith("убрать в архив все 2 кейса прогона ")


def test_finish_of_a_run_that_took_nothing_names_the_way_without_duplicates(tmp_path: Path, capsys: pytest.CaptureFixture[str], one_document: None) -> None:
    alone = _source(tmp_path)
    assert len(_finish(alone, capsys)) == 1
    _run(alone["project"], "b", ["docs/a.md"])  # the set of a run the package took nothing from, and it does not read
    said = "\n".join(_finish(alone, capsys))
    row = _row(said, "- грузили прошлые кейсы: ")  # a set that does not read: how much it covers is not known, nothing goes to the archive
    assert row.endswith("«сравни с прежним набором и оставь только новое» и загрузить только оставшиеся;") and "убрать в архив" not in row, said


def test_the_report_of_a_run_that_took_nothing_has_the_section_too(tmp_path: Path, one_document: None) -> None:
    alone = _source(tmp_path)
    assert "## Что делать в Zephyr" not in _report_text(alone)
    _run(alone["project"], "b", ["docs/a.md"])
    text = _report_text(alone)
    section = text.split("## Что делать в Zephyr")[1].split("## О прогоне")[0]
    assert "Прежние кейсы не убирайте" in section and "прежний набор не прочитался" in section and "Сравнить не с чем" in section, section


def test_the_renamed_document_does_not_double_the_set_in_zephyr(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Live (№ 258, story 7): the file of the document was renamed, the run said nothing of the set by the old name, and every case would have been loaded twice."""
    run = _source(tmp_path)
    texts = tuple(row["text"] for row in json.loads(next((run["run_root"] / "published").glob("*.json")).read_text(encoding="utf-8"))["source_requirements"])
    _set_of(run["project"], "b", ["docs/old-name.md"], texts)
    _named(monkeypatch, lambda _project, root: ["docs/old-name.md" if root.name == "b" * 32 else "docs/a.md"])  # the run of the fixture is made without a scan
    text = _report_text(run).split("## Что делать в Zephyr")[1].split("## О прогоне")[0]
    assert "По файлу `docs/old-name.md` в проекте есть набор. Это прежняя версия этого документа, и она больше не действует?" in text, text


def _select(run: dict, capsys: pytest.CaptureFixture[str], *asked: str) -> str:
    from tools import run_pipeline

    capsys.readouterr()
    run_pipeline.main(["select", "--project", str(run["project"]), "--run", run["run_root"].name, *asked, "--yes"])
    return json.loads(capsys.readouterr().out)["human_summary"]


def test_a_choice_says_what_to_do_where_the_file_was_loaded_before_it(tmp_path: Path, capsys: pytest.CaptureFixture[str], one_document: None) -> None:
    run = _source(tmp_path)
    _finish(run, capsys)
    said = _select(run, capsys, "--drop", "1")
    assert _row(said, "- этот файл уже грузили") == "- этот файл уже грузили, потом сняли кейсы: ничего не грузить, проверить 1.", said
    assert "грузили прошлые кейсы" not in said and said.splitlines()[1:] == _finish(run, capsys)[1:]  # select and finish say the same rows


@pytest.mark.parametrize(("asked", "other"), [(("--keep-all",), "убрать в архив 1, загрузить весь файл (2);"), (("--drop", "2"), "загрузить ваш выбор (1), проверить 1, или заменить набор целиком («верни все кейсы»);")], ids=["every case back", "another case out"])
def test_a_case_brought_back_is_not_lost_where_the_file_without_it_was_loaded(tmp_path: Path, capsys: pytest.CaptureFixture[str], one_document: None, asked: tuple[str, ...], other: str) -> None:
    run = _source(tmp_path)
    _finish(run, capsys)
    _select(run, capsys, "--drop", "1")
    said = _select(run, capsys, *asked)
    assert _row(said, "- грузили без возвращённых или прошлые кейсы: ") == f"- грузили без возвращённых или прошлые кейсы: {other}", said
    assert "вернуть из архива, если убирали: 1" in _row(said, "- этот файл уже грузили"), said


def test_the_journal_of_a_run_that_took_no_case_of_another_is_not_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = _run(tmp_path, "b", ["docs/a.md"])
    (run / "model-requests" / "x").mkdir(parents=True)
    (run / "model-requests" / "x" / "y.json").write_bytes(b'{"stage": "tc-reviewer"}')  # asked of a model
    monkeypatch.setattr("tools.load_advice.derive_state", lambda _run_root: pytest.fail("the journal is read"))
    assert loaded_from(tmp_path, "b" * 32) == "b" * 32


@pytest.mark.parametrize(("added", "loaded"), [(False, "c"), (True, "b")], ids=["a complement that added nothing", "one that added a case"])
def test_the_last_load_is_of_a_run_that_had_a_file_to_load(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, added: bool, loaded: str) -> None:
    """History walk (27.12): «дополни набор» twice — the first added nothing and said there is nothing to load, and the second named it as the last load: the person, who had loaded the
    run before it, fell into «another run» and sent the unchanged cases to the archive."""
    between = _run(tmp_path, "b", ["docs/a.md"])
    _run(tmp_path, "c", ["docs/a.md"])
    if added:
        (between / "published" / "TCDOC-a.r1.zephyr-scale.новые-1.csv").write_bytes(b"x")
    (between / "receipts").mkdir()
    (between / "receipts" / "x.carried-cases.json").write_bytes(b"{}")
    monkeypatch.setattr("tools.load_advice.derive_state", lambda _run_root: {"attempts": [{"attempt_id": "x"}]})
    monkeypatch.setattr("tools.load_advice.carried_from", lambda run, *_given: ("c" * 32, {}) if run.name == "b" * 32 else None)
    assert loaded_from(tmp_path, "b" * 32) == loaded * 32


WHY_NOT = "код не тот, что у источника: zametka.txt"


def _why_not(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reason: str | None) -> tuple[str | None, str] | None:
    """What is said of why nothing of run ``b`` is in the set of run ``a``; *reason* is what the search of the plan says."""
    root = _run(tmp_path, "a", ["docs/a.md"])
    os.utime(_run(tmp_path, "b", ["docs/a.md"]) / "run-manifest.json", (1_000_000, 1_000_000))  # made before run ``a``
    monkeypatch.setattr("tools.load_advice.plan_source", lambda *_given, **_kwargs: (None, reason))
    return not_carried_said(tmp_path, root, {"b" * 32})


@pytest.mark.parametrize(("reason", "said"), [(f"прогон {'b' * 32}: {WHY_NOT}", ("b" * 32, WHY_NOT)), (f"{WHY_NOT}.", (None, WHY_NOT)), (f"{WHY_NOT}; fix: command", (None, WHY_NOT)), (None, None)],
                         ids=["of a named run", "of no named run", "without the part for the agent", "nothing to say"])
def test_why_nothing_was_carried_is_the_word_of_the_plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reason: str | None, said: tuple[str | None, str] | None) -> None:
    """№ 257 (7.2): a folder renamed or a stray file put in the project — every case was written anew and sent the earlier ones to the archive, and no word said why."""
    assert _why_not(tmp_path, monkeypatch, reason) == said


def test_why_is_asked_of_the_runs_made_before_this_one_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, older, newer = (_run(tmp_path, name, ["docs/a.md"]) for name in "abc")
    for run, made in ((older, 1_000_000), (root, 2_000_000), (newer, 3_000_000)):
        os.utime(run / "run-manifest.json", (made, made))
    asked: list[list[str]] = []
    monkeypatch.setattr("tools.load_advice.plan_source", lambda _run_root, **kwargs: asked.append([run.name[0] for run in kwargs["runs"]]) or (None, None))
    not_carried_said(tmp_path, root, {"b" * 32, "c" * 32})
    assert asked == [["b"]]


def test_why_is_asked_of_the_two_newest_runs_of_the_same_document_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A month of a tester is thirty runs, and each one asked costs a reading of its journal (measured: 6 s more for every ``status``): the person needs the reason of the last."""
    root = _run(tmp_path, "a", ["docs/a.md"])
    for name, ago in (("b", 400), ("c", 300), ("d", 200), ("e", 100)):
        run = _run(tmp_path, name, ["docs/a.md"])
        for file in ("run-manifest.json", "events.jsonl"):
            os.utime(run / file, (file_time := (root / "run-manifest.json").stat().st_mtime - ago, file_time))
    asked: list[list[str]] = []
    monkeypatch.setattr("tools.load_advice.plan_source", lambda _run_root, **kwargs: asked.append([run.name[0] for run in kwargs["runs"]]) or (None, None))
    not_carried_said(tmp_path, root, {name * 32 for name in "bcd"})
    assert asked == [["d", "c"]]
