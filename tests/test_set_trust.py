"""Why an accepted set is not said to be ready: one list of reasons (``set_trust``) for the report, the page, ``status`` and ``finish``."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests import test_profile_flows as flows
from tests.test_carry_flow import pack  # noqa: F401  (the fixture of the flow, taken by its name)
from tests.test_complement import _done, _new_case, _source
from tests.test_pult_data import FOUR, _document, _facts, _report
from tests.test_pult_run import _data, _finished, _markdown, _pages
from tools import run_facts, run_outcome, run_report, set_trust

READY, LOOK, HOLD = "Кейсы можно загружать в Zephyr: ", "Кейсы можно загружать в Zephyr после просмотра: ", "Кейсы пока не загружайте: "
ADDED = {"from": "a" * 32, "base_review": "fresh", "base_canaries": {"status": "ALL_CAUGHT", "seeded": 4, "caught": 4}, "review": "—"}
SAME_LINE = {"SREQ-1": 4, "SREQ-2": 4}


def _line(**given) -> str:
    facts = _facts(**given)
    assert facts["data"]["says"]["line"] == facts["summary"]["trust"]["line"]  # the page and the report say one line
    return facts["summary"]["trust"]["line"]


def test_a_set_with_no_reason_is_ready() -> None:
    assert _line().startswith(READY) and _line(report=_report(complement=ADDED)).startswith(READY)


@pytest.mark.parametrize(("facts", "why"), [
    ({"complement": {**ADDED, "base_notes": ["ТК-2: Нужна доработка."]}}, "у ревью есть замечания к прежним кейсам"),
    ({"complement": {**ADDED, "base_canaries": {"status": "UNRELIABLE", "seeded": 4, "caught": 1}}}, "ревьюер прежних кейсов нашёл только 1 из 4 нарочно подложенных ошибок"),
    ({"complement": {key: value for key, value in ADDED.items() if key != "base_canaries"}}, "как проверены прежние кейсы, неизвестно"),
    ({"requirement_labels": {"documents": [{"path": "docs/a.md", "labels": 20}], "requirements": 12}}, "номеров в документе 20, а требований взято 12"),
    ({"openspec_scope": ["Объём неполный: применено 3 из 4 требований изменения add-search; остальные не взяты"]}, "взяты не все требования изменения"),
], ids=["notes-to-the-base", "base-reviewed-weakly", "base-of-an-old-run", "numbers-not-taken", "change-in-part"])
def test_a_reason_is_said_before_the_loading(facts: dict, why: str) -> None:
    assert _line(report=_report(**facts)) == f"{LOOK}{why}."


@pytest.mark.parametrize(("facts", "why"), [
    ({"counts": {**_report()["counts"], "completion": "FATAL"}}, "запись о закрытии прогона не сходится, начните новый прогон"),
    ({"stops": {"reason_code": "FINALIZATION_INVALID"}}, "запись о закрытии прогона не сходится, начните новый прогон"),
    ({"changed_files": [".pilot-runs/r/published/a.zephyr-scale.csv"]}, "файл .pilot-runs/r/published/a.zephyr-scale.csv изменён после записи"),
], ids=["closing-does-not-read", "closing-invalid", "file-changed"])
def test_a_broken_record_or_file_holds_the_loading(facts: dict, why: str) -> None:
    assert _line(report=_report(**facts)) == f"{HOLD}{why}."


def test_a_requirement_without_a_case_is_seen_beside_another_of_its_line() -> None:
    document = _document(FOUR, lines=SAME_LINE)
    document["test_cases"].pop(1)
    facts = _facts(document=document, numbers={"TC-1": 1, "TC-3": 2, "TC-4": 3})
    assert facts["summary"]["trust"]["line"] == f"{LOOK}частично без кейса — U01." and facts["summary"]["scope"]["part"] == ["U01"]


def test_a_case_taken_out_as_wrong_is_seen_beside_another_of_its_line() -> None:
    said = _line(document=_document(FOUR, lines=SAME_LINE), chosen={"named": {"TC-2": "неверный"}, "mark": "m", "removed": [], "kept": 3, "total": 4})
    assert said == f"{LOOK}часть требования U01 осталась без кейса, вы сняли его как неверный."


def test_every_reason_is_said() -> None:
    report = _report(reviewer_isolation_state="self", review_canaries={"seeded": 4, "caught": 1, "status": "UNRELIABLE"}, openspec_scope=["Объём неполный: …"],
                     complement={**ADDED, "base_notes": ["ТК-2: …"]})
    assert _line(report=report).count(";") == 3


def _partial(**more) -> str:
    acceptance = {"outcome": "PARTIAL", "reason": None, "generated": 4, "accepted": 3, "removed": 1, "share": 20, "coverage_gaps": [], "files": {"set": "a.html", "rejected": "b.html", "csv": "a.csv"}, "rework": None}
    return "\n".join(run_report._acceptance_lines({**_report(acceptance=acceptance), **more}))


@pytest.mark.parametrize("facts", [{"unconfirmed": {"count": 1, "requirements": ["SREQ-9"], "without_case": ["SREQ-9"]}},
                                   {"scope": {"gaps": 0, "answer": "исключены", "out_of_scope": [{"source_requirement_id": "SREQ-9", "reason": "не в этом выпуске"}]}}], ids=["by-the-code", "by-the-human"])
def test_a_requirement_left_out_is_not_said_to_have_a_case(facts: dict) -> None:
    assert "У каждого требования остался принятый кейс" in _partial()
    assert "Из-за ревью ни одно требование без кейса не осталось" in _partial(**facts) and "У каждого требования остался" not in _partial(**facts)


def _said(pack: Path, project: Path, run: str) -> tuple[str, dict, dict]:  # noqa: F811 — the fixture
    where = ("--project", str(project), "--run", run)
    _code, finished = flows._cli(pack, "tools.run_pipeline", "finish", *where)
    _code, reported = flows._cli(pack, "tools.run_pipeline", "report", *where)
    _code, status = flows._cli(pack, "tools.run_pipeline", "status", *where)
    assert finished["human_summary"].startswith(status["human_summary"].split(" Перед загрузкой")[0]) if "human_summary" in status else True
    return reported.get("ask", ""), status, finished


def test_status_and_finish_say_the_reasons_of_the_report(pack: Path, tmp_path: Path) -> None:  # noqa: F811 — the fixture
    run = _source(pack, tmp_path)
    root, attempt_id = _done(pack, run, None)
    _ask, status, finished = _said(pack, run["project"], root.name)
    heads = (LOOK, "Набор стоит просмотреть: ")  # the second where the section on Zephyr gives the person a choice of what to load
    line = next(line for line in (root / "report.md").read_text(encoding="utf-8").splitlines() if line.startswith(heads))
    why = line.removeprefix(heads[0]).removeprefix(heads[1]).split(". Это проверка")[0].rstrip(".")
    assert f"Перед загрузкой просмотрите кейсы: {why}." in status["human_summary"] and f"Перед загрузкой просмотрите кейсы: {why}." in finished["human_summary"], (line, status["human_summary"])


def test_a_note_of_the_review_to_the_base_reaches_status(pack: Path, tmp_path: Path) -> None:  # noqa: F811 — the fixture
    from tests.test_complement import _begin, _reviewed, _written

    run = _source(pack, tmp_path)
    root, attempt_id = _begin(pack, run)
    _written(pack, root, attempt_id, {0: [_new_case(root, attempt_id, 0, 2)]})
    _reviewed(pack, root, attempt_id, [["TC-B2-0002"]])
    assert "у ревью есть замечания к прежним кейсам" in _said(pack, run["project"], root.name)[1]["human_summary"]


def test_a_set_the_review_accepted_stays_accepted_when_another_record_does_not_read(tmp_path: Path) -> None:
    pack, run, coordinates = _finished(tmp_path)  # noqa: F811 — a pack of its own
    [plan] = (run["run_root"] / "receipts").glob("*.batch-plan.json")
    plan.unlink()
    ask, status, _finished_again = _said(pack, run["project"], run["run_root"].name)
    text, record = "\n".join(_markdown(run)), f"receipts/{plan.name}"
    assert ask.startswith(f"Набор принят ревью, но не читается запись прогона {record}. Отчёт: ") and status["ask"] == ask, (ask, status.get("ask"))
    assert f"Набор принят ревью, но не читается запись прогона {record}." in text and "не принят ревью" not in text
    for page in _pages(run):
        assert "ещё не закончен" not in _data(page)["result"]["line"] and "не принят" not in _data(page)["says"]["line"]


def test_a_whole_run_has_no_record_that_does_not_read(pack: Path, tmp_path: Path) -> None:  # noqa: F811 — the fixture
    from tools.pilot_state import derive_state
    from tools.run_facts import unread_record

    run = _source(pack, tmp_path)
    assert unread_record(run["run_root"], run["attempt_id"], derive_state(run["run_root"])) is None


def test_a_file_that_lost_its_cases_is_not_said_to_be_loaded(tmp_path: Path) -> None:
    pack, run, _coordinates = _finished(tmp_path)  # noqa: F811 — a pack of its own
    [csv] = (run["run_root"] / "published").glob("*.zephyr-scale.csv")
    csv.write_bytes(b"".join(csv.read_bytes().splitlines(keepends=True)[:1]))
    _ask, status, _again = _said(pack, run["project"], run["run_root"].name)
    held = f"{HOLD}файл {csv.relative_to(run['project']).as_posix()} изменён после записи."
    assert held in "\n".join(_markdown(run)) and all(_data(page)["says"]["line"] == held for page in _pages(run))
    assert "не грузите его" in status["human_summary"] and "Перед загрузкой" not in status["human_summary"]


def test_an_accepted_verdict_is_never_a_refusal() -> None:
    report = {"counts": {"completion": "COMPLETE", "review_verdict": "ACCEPTED"}, "stops": {}, "unread_record": "receipts/x.json"}
    assert run_outcome.no_set(report) == "unread" and run_outcome.no_set({**report, "counts": {"completion": "PARTIAL", "review_verdict": "REJECTED"}}) == "rejected"


def test_the_report_names_a_part_of_a_line_the_review_left_without_a_case() -> None:
    document = _document(FOUR, lines=SAME_LINE)
    document["test_cases"].pop(1)
    facts = _facts(document=document, numbers={"TC-1": 1, "TC-3": 2, "TC-4": 3})
    lost = {**_report()["acceptance"], "coverage_gaps": [{"requirement": "CREQ-2"}]}  # the record of the review that took TC-2
    [line, _blank] = run_report._scope_headline({**_report(), "acceptance": lost, "page": {"facts": facts}})
    assert line == "Кейсы есть у 3 из 3 требований документа. Без кейса: часть U01 — кейсы не прошли ревью."


def test_a_file_gone_does_not_hide_the_file_changed_beside_it() -> None:
    gone = {"code": "FILE_GONE", "gone": {"csv": "p/x.csv", "read": True}}
    head, why = set_trust.said([gone, {"code": "FILE_CHANGED", "files": ["p/y.csv"]}], {})
    assert head == set_trust.HOLD and "p/y.csv изменён после записи" in why and set_trust.GONE[1:] in why, (head, why)
    assert set_trust.said([gone], {})[0] == set_trust.GONE  # alone it is said as before


def test_where_the_requirements_are_not_named_the_whole_and_the_part_are_one_phrase() -> None:
    found = [{"code": "NO_CASE", "sids": ["SREQ-1"]}, {"code": "PART_CUT", "sids": ["SREQ-2"]}]
    assert set_trust.said(found, {})[1] == "не у всех требований есть кейсы (каких нет — в report.md)"


@pytest.mark.parametrize(("codes", "told"), [(["NOT_WHOLE"], ""), (["NOT_WHOLE", "SELF"], " Перед загрузкой просмотрите кейсы: их проверяла та же сессия, что писала.")], ids=["said-already", "another-reason"])
def test_the_summary_does_not_say_twice_that_a_part_was_taken(codes: list[str], told: str) -> None:
    assert run_facts.reasons_tail([{"code": code} for code in codes]) == told


@pytest.mark.parametrize("lost", ["receipts/*.effective-canonical.json", "model-stage-artifacts/*/*.json"])
def test_the_summary_of_a_set_that_cannot_be_read_says_what_the_last_words_say(tmp_path: Path, lost: str) -> None:
    pack, run, _coordinates = _finished(tmp_path)  # noqa: F811 — a pack of its own
    for path in run["run_root"].glob(lost):
        path.unlink()
    ask, _status, _finished_again = _said(pack, run["project"], run["run_root"].name)
    said, record = ask.partition(". Отчёт: ")[0], ask.partition("запись прогона ")[2].partition(". Отчёт: ")[0]
    summary = "\n".join(_markdown(run)).partition("## Итог")[2].partition("\n## ")[0]
    assert record and f"{said}." in summary and "Страницы приёмки нет: запись прогона не читается." in summary and "UNREADABLE" not in summary, (ask, summary)
