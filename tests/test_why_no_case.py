"""Why a requirement has no case: the report names a reason only by a record of the run — it waits for the analyst, the marker or the human left it out, the review took its cases
(``coverage_gaps``); what no record says is put on nobody.  A question of the generator says «no case written» only where the requirement it asks about truly has none."""
from __future__ import annotations

from typing import Any

import pytest

from tests.test_pult_data import DOC, TEXT
from tests.test_run_report import _finished_run
from tools import pult, run_report

NAMES = {f"SREQ-{number}": f"№ {number}" for number in range(1, 20)}
CANON = {"C-1": "№ 1", "C-2a": "№ 2", "C-2b": "№ 2, № 5", "C-3": "№ 3", "C-4": "№ 4", "C-5": "№ 5", "C-5b": "№ 5", "C-7": "№ 7"}


def _wait(requirement: str, source: str) -> dict:
    return {"requirement": requirement, "source": source, "number": None}


def _report(without: tuple = (), part: tuple = (), awaiting: tuple = (), gaps: tuple = (), **more: Any) -> dict:
    facts = {"summary": {"scope": {"requirements": 20, "without": list(without), "part": list(part)}}, "said": {"SREQ-": NAMES, "CREQ-": CANON}}
    return {"counts": {"requirements": 20}, "page": {"facts": facts},
            "acceptance": {"awaiting": list(awaiting), "coverage_gaps": [{"requirement": item} for item in gaps]}, **more}


TBD = {"unconfirmed": {"without_case": ["SREQ-19"], "cut_marks": {"SREQ-19": "TBD"}}}
HUMAN = {"scope": {"out_of_scope": [{"source_requirement_id": "SREQ-3", "reason": "не наше"}]}}


@pytest.mark.parametrize(("report", "said"), [  # the ordinary inputs first: they stay byte for byte
    (_report(without=("№ 5",), awaiting=(_wait("C-5", "SREQ-5"),)), "№ 5 — ждёт ответа аналитика"),
    (_report(without=("№ 5", "№ 7"), awaiting=(_wait("C-5", "SREQ-5"), _wait("C-7", "SREQ-7"))), "№ 5, № 7 — ждут ответа аналитика"),
    (_report(without=("№ 5",), awaiting=(_wait("C-5", "SREQ-5"), _wait("C-5b", "SREQ-5"))), "№ 5 — ждёт ответа аналитика"),  # two records that wait, one line
    (_report(without=("№ 4",), gaps=("C-4",)), "№ 4 — кейсы не прошли ревью"),
    (_report(part=("№ 2",), gaps=("C-2a",)), "часть № 2 — кейсы не прошли ревью"),
    (_report(without=("№ 3",), **HUMAN), "№ 3 — исключено по решению человека: не наше"),
    (_report(without=("№ 19",), **TBD), "№ 19 — в тексте «TBD»"),
    (_report(without=("№ 5", "№ 19", "№ 4"), awaiting=(_wait("C-5", "SREQ-5"),), gaps=("C-4",), **TBD),
     "№ 5 — ждёт ответа аналитика; № 19 — в тексте «TBD»; № 4 — кейсы не прошли ревью"),
    (_report(without=("№ 3", "№ 4"), gaps=("C-4",), **HUMAN), "№ 3 — исключено по решению человека: не наше; № 4 — кейсы не прошли ревью"),
    # a requirement the marker split in two waits on one canonical requirement: every line of it waits
    (_report(without=("№ 5", "№ 7"), part=("№ 2",), awaiting=(_wait("C-2b", "SREQ-5"), _wait("C-7", "SREQ-7"))), "№ 5, № 7 и часть № 2 — ждут ответа аналитика"),
    # no record says why: nothing is put on the review
    (_report(without=("№ 4",)), "№ 4 — причина в записях прогона не названа"),
    (_report(without=("№ 4", "№ 7"), gaps=("C-4",)), "№ 4 — кейсы не прошли ревью; № 7 — причина в записях прогона не названа"),
    # two records of one line: both are said
    (_report(part=("№ 2",), awaiting=(_wait("C-2a", "SREQ-2"),), gaps=("C-2b",)), "часть № 2 — ждёт ответа аналитика; часть № 2 — кейсы не прошли ревью"),
], ids=["waits one", "wait two", "one line waits twice", "review took whole", "review took part", "human", "marker", "three reasons", "human and review",
        "split waits", "no record", "review and no record", "waits and review"])
def test_the_headline_gives_a_reason_only_by_its_record(report: dict, said: str) -> None:
    assert run_report._scope_headline(report)[0] == f"Кейсы есть у {20 - len(report['page']['facts']['summary']['scope']['without'])} из 20 требований документа. Без кейса: {said}."


def test_the_headline_of_a_whole_set_says_nothing() -> None:
    assert run_report._scope_headline(_report()) == []


@pytest.fixture(scope="module")
def finished(tmp_path_factory: pytest.TempPathFactory) -> dict:
    run_root = _finished_run(tmp_path_factory.mktemp("why"))
    return run_report.build_report(run_root.parents[1], run_root.name)[0]


ASKED = "- вопросов аналитику от генератора: "
REVIEWED = {"verdict_given": "ПРИНЯТ", "outcome": "ACCEPTED_WHOLE", "reason": None, "generated": 4, "accepted": 4, "removed": 0, "coverage_gaps": [], "rejected_cases": [], "files": None, "rework": None}


def _taken(*gaps: str) -> dict:
    return {"outcome": "PARTIAL", "accepted": 3, "removed": 1, "share": 20, "coverage_gaps": [{"requirement": item, "labels": ["1"], "codes": []} for item in gaps], "files": {"set": "s", "rejected": "r"}}


SENT_BACK = {"outcome": "REWORK", "accepted": 0, "reason": "SET_WIDE", "share": 20}
WAITS = "кейс не написан там, где требование ждёт ответа аналитика"
TAKEN = "кейс не прошёл ревью там, где требование названо в разделе «Пробелы покрытия»"


@pytest.mark.parametrize(("about", "awaiting", "record", "said"), [
    (["C-5", "C-7"], ["C-5", "C-7"], {}, "2 (исход не описан в документе, кейсы не написаны)"),  # ordinary: as before
    (["C-1", "C-4"], [], {}, "2 (вопрос задан, кейс написан)"),
    (["C-1", "C-5"], ["C-5"], {}, "2 (кейс не написан только там, где требование ждёт ответа аналитика; по остальным вопрос задан, кейс написан)"),
    (["C-5"], ["C-5"], None, "1"),  # no record of the review: nothing is said of the cases
    ([], ["C-5"], {}, "1"),  # a question about no requirement: nothing is said of the cases
    (["C-1"], [], _taken("C-4"), "1 (вопрос задан, кейс написан)"),  # the review took the cases of another requirement
    (["C-4"], [], _taken("C-4"), "1 (вопрос задан, кейс не прошёл ревью)"),
    (["C-1", "C-4"], [], _taken("C-4"), f"2 ({TAKEN}; по остальным вопрос задан, кейс написан)"),
    (["C-4", "C-5"], ["C-5"], _taken("C-4"), f"2 ({WAITS}; по остальным вопрос задан, кейс не прошёл ревью)"),
    (["C-1", "C-4", "C-5"], ["C-5"], _taken("C-4"), f"3 ({WAITS}; {TAKEN}; по остальным вопрос задан, кейс написан)"),
    (["C-4"], [], SENT_BACK, "1"),  # the set is not accepted: nothing is said of its cases
    (["C-5"], ["C-5"], SENT_BACK, "1"),
], ids=["all wait", "all written", "some wait", "no review record", "no requirement", "review took another", "review took it", "review took one", "waits and taken", "all three",
        "set sent back", "set sent back and waits"])
def test_a_question_of_the_generator_says_a_case_is_written_only_where_the_set_holds_it(finished: dict, about: list, awaiting: list, record: dict | None, said: str) -> None:
    acceptance = None if record is None else {**REVIEWED, **record, "awaiting": [_wait(item, "SREQ-1") for item in awaiting]}
    report = {**finished, "acceptance": acceptance, "generator_questions": {"count": len(about) or 1, "requirements": about}}
    assert f"{ASKED}{said} — questions-for-analyst.md" in run_report.render_markdown(report).splitlines()


def test_no_question_of_the_generator_no_section(finished: dict) -> None:
    report = {key: value for key, value in finished.items() if key != "generator_questions"}
    assert "## Вопросы генератора" not in run_report.render_markdown(report)


def _document(sids: tuple) -> dict:
    return {"source_requirements": [{"source_requirement_id": sid, "display_order": number, "text": f"Слова {sid}.", "digest": "d", "provenance": [f"{DOC}:{line} — абзац"]}
                                    for number, (sid, line) in enumerate(sids, 1)]}


def _asked(sid: str, line: int) -> dict:
    return {**_document(((sid, line),))["source_requirements"][0], "why": "ждёт ответа аналитика"}


def test_two_records_of_one_line_stay_one_row() -> None:
    [row] = pult.requirement_rows(_document((("SREQ-1", 4), ("SREQ-2", 4))), {DOC: TEXT})
    assert row["sids"] == ["SREQ-1", "SREQ-2"]


def test_a_requirement_that_waits_and_has_no_line_is_one_row_without_a_case() -> None:
    [row] = pult.requirement_rows({"source_requirements": []}, {}, [_asked("SREQ-1", 4)])
    assert row["cut"] == "ждёт ответа аналитика"


def test_a_requirement_that_waits_in_part_and_has_no_line_is_one_row_not_two() -> None:
    [row] = pult.requirement_rows(_document((("SREQ-1", 4),)), {}, [_asked("SREQ-1", 4)])  # the document changed since: no line to join them by
    assert (row["sids"], row["cut_part"], "cut" in row) == (["SREQ-1"], "ждёт ответа аналитика", False)
