"""v1.0: what to load into Zephyr (``load_advice``) — the twelve histories of a set.

The package does not know what lies in Zephyr, so it gives a row for each case.  A row is right when a person who does what it says has exactly the set of this run
there: no case twice, none lost.  ``_after`` plays that: Zephyr is a count of names."""
from __future__ import annotations

import json
import os
import re
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from tests.test_reuse_cases import _all, _follow, _source
from tools import run_report
from tools.load_advice import ADDED, BASE, NEVER, OTHER, SAME, _loaded_from, about, closing, earlier_sets, load_advice, put_back, renamed_sets, rows_of_run

A = "aaaaaaaa, 17.12.2026"


def _after(there: Counter[str], now: set[str], new: set[str], row: Any, archive: set[str] = frozenset()) -> Counter[str]:
    left = Counter() if row.archive == "all" else Counter({name: count for name, count in there.items() if name not in archive or not row.archive})
    restored = re.findall(r"«(\w)»", row.text.partition("из архива")[2])  # the cases the row says to bring back from the archive, as «b»
    return left + Counter({"whole": now, "new": new, None: set()}[row.load]) + Counter(restored)


# name: (the arguments, the set of this run, its new cases, {the case of a person → what lay in Zephyr, what the row takes to the archive})
F, N = "F.csv", "N.csv"
HISTORIES: dict[str, tuple[dict[str, Any], set[str], set[str], dict[str, tuple[set[str], set[str]]]]] = {
    "1 first run": ({}, {"a", "b"}, set(), {NEVER: (set(), set())}),
    "2 a repeat that carries": ({"base": A, "new": (N, 1)}, {"a", "c"}, {"c"}, {NEVER: (set(), set()), BASE: ({"a"}, set())}),
    "3 a repeat that carried nothing": ({"others": True}, {"a", "c"}, set(), {NEVER: (set(), set()), OTHER: ({"a", "b"}, set())}),
    "4 a choice before the load": ({"taken_out": ["ТК-2 «b»"]}, {"a"}, set(), {NEVER: (set(), set())}),
    "5 a choice after the load": ({"taken_out": ["ТК-2 «b»"]}, {"a"}, set(), {SAME: ({"a", "b"}, {"b"})}),
    "5a every case back after the load": ({"returned": True}, {"a", "b"}, set(), {NEVER: (set(), set()), OTHER: ({"a"}, set())}),
    "6 a choice carried in part": ({"base": A, "new": (N, 1)}, {"a", "c"}, {"c"}, {BASE: ({"a"}, set())}),
    "7 a carried case taken out here": ({"base": A, "new": (N, 1), "taken_out": ["ТК-2 «b»"], "to_archive": ["ТК-2 «b»"]}, {"a", "c"}, {"c"},
                                        {NEVER: (set(), set()), BASE: ({"a", "b"}, {"b"}), SAME: ({"a", "b", "c"}, {"b"})}),
    "8 the document is back": ({"base": A, "others": True}, {"a", "b"}, set(), {BASE: ({"a", "b"}, set()), OTHER: ({"a", "c"}, set())}),
    "9 the run before was not loaded": ({"base": A, "new": (N, 1), "others": True}, {"b", "c", "d"}, {"d"}, {BASE: ({"b", "c"}, set()), OTHER: ({"a"}, set())}),
    "10 a third run with nothing new": ({"base": A, "others": True}, {"b", "c"}, set(), {NEVER: (set(), set()), BASE: ({"b", "c"}, set()), OTHER: ({"a"}, set())}),
    "11 a set added to": ({"base": A, "new": (N, 1)}, {"a", "b", "c"}, {"c"}, {NEVER: (set(), set()), BASE: ({"a", "b"}, set())}),
    "12 a case back after it went to the archive": ({"returned": True, "back": ["ТК-2 «b»"]}, {"a", "b"}, set(), {NEVER: (set(), set()), SAME: ({"a"}, set()), OTHER: ({"a"}, set())}),
    "13 a carried case back after it went to the archive": ({"base": A, "new": (N, 1), "returned": True, "back": ["ТК-2 «b»"], "back_held": ["ТК-2 «b»"]}, {"a", "b", "c"}, {"c"},
                                                          {NEVER: (set(), set()), BASE: ({"a"}, set()), SAME: ({"a", "c"}, set())}),
    "14 cases taken out last time are written anew, their copies lie there by an older run": ({"base": A, "new": (N, 2), "others": True, "written_again": "ТК-2 «b»"}, {"a", "b", "c"}, {"b", "c"},
                                                                                              {BASE: ({"a", "b"}, {"b"}), NEVER: (set(), set())}),
}


@pytest.mark.parametrize("name", HISTORIES)
def test_who_does_as_the_row_says_has_the_set_of_this_run(name: str) -> None:
    given, now, new, cases = HISTORIES[name]
    rows = {row.when: row for row in load_advice(F, **given)}
    for when, (there, archive) in cases.items():
        assert _after(Counter(there), now, new, rows[when], archive) == Counter(now), when


@pytest.mark.parametrize("name", [name for name, history in HISTORIES.items() if "back" not in history[0]])
def test_nothing_is_brought_back_from_the_archive_where_no_case_is_back(name: str) -> None:
    assert not any("из архива" in row.text for row in load_advice(F, **HISTORIES[name][0]))


@pytest.mark.parametrize("returns", ["no case back", "some back", "every case back"])
@pytest.mark.parametrize("when", [BASE, NEVER, SAME])
@pytest.mark.parametrize("why", ["неверный", "дубль", None], ids=["wrong", "a double", "no reason"])
def test_a_case_taken_out_or_back_is_neither_lost_nor_archived_by_mistake(why: str | None, when: str, returns: str) -> None:
    """The nine cells of the reasons and the loads, and the third side of them: a return (live review 27.12)."""
    b, c = "ТК-2 «b»", "ТК-3 «c»"
    out, back = {"no case back": ([b], []), "some back": ([b], [c]), "every case back": ([], [b])}[returns]
    rows = {row.when: row for row in load_advice(F, base=A, taken_out=out, to_archive=out, reasons={b: why} if out else {}, returned=bool(back), back=back, back_held=back)}
    if when == SAME and not (out or back):
        return
    text = rows[when].text
    before, restore, after = text.partition("из архива")
    assert bool(restore) == (bool(back) and when != NEVER), text
    assert not restore or all(name in after for name in back) and not any(name in before for name in back), text
    if out and when == BASE:
        assert {"неверный": "уберите в архив", "дубль": "их не трогайте", None: "пока не проверите"}[why] in before + after, text
    if when == NEVER:
        assert "в архив" not in text, text


def test_the_cases_taken_out_last_time_and_written_anew_are_named_in_the_first_row() -> None:
    """Live run r51 (28.12): 40 of 42 were taken out for the ones already in Zephyr, 21 of them were written anew, and «грузите только новое: 24 кейса» would have made 21 copies."""
    again = "ТК-2 «b»"
    row = load_advice(F, base=A, new=(N, 2), others=True, written_again=again)[0]
    assert "которые вы снимали в прошлый раз" in row.text and "ТК-2 «b»" in row.text and row.text.endswith("уберите те копии в архив.") and row.archive == "named"
    assert load_advice(F, base=A, new=(N, 2), written_again=again)[0].archive is None, "no older run: its copies are nowhere"


def test_a_choice_carried_with_no_reason_holds_the_archive_of_the_earlier_cases() -> None:
    held = {"ТК-1 «a»": None}
    rows = {row.when: row.text for row in load_advice(F, base=A, new=(N, 2), others=True, removed=held)}
    assert "снятых без причины, сначала проверьте" in rows[OTHER], rows[OTHER]
    assert "снятых без причины" not in {row.when: row.text for row in load_advice(F, base=A, new=(N, 2), others=True, removed={"ТК-1 «a»": "неверный"})}[OTHER]


def _said(**given: Any) -> list[str]:
    return [row.text for row in load_advice(F, **given)]


def test_a_first_run_has_one_row() -> None:
    assert _said() == ["Грузите весь набор: F.csv."]


def test_a_repeat_names_the_run_the_new_file_goes_after() -> None:
    assert _said(base=A, new=(N, 3)) == [
        "Последний раз грузили по прогону aaaaaaaa от 17.12.2026 — грузите только новое: N.csv (3 кейса).",
        "Кейсы по этому документу в Zephyr ещё не грузили — загрузите этот файл целиком: F.csv. Загруженное раньше он не заменяет."]


def test_nothing_new_is_nothing_to_load() -> None:
    assert _said(base=A)[0] == "Последний раз грузили по прогону aaaaaaaa от 17.12.2026 — загружать нечего."


def test_cases_the_earlier_set_alone_holds_are_named_by_the_report() -> None:
    assert _said(base=A, left_over=True)[0].endswith("— загружать нечего. Какие прежние кейсы убрать в архив, сказано в report.md, раздел «Что делать в Zephyr».")


def test_what_is_new_and_not_known_is_in_the_report() -> None:
    first = load_advice(F, base=A, new=(None, None))[0]
    assert first.load == "report" and "report.md" in first.text


def test_another_run_is_the_whole_set_and_the_archive() -> None:
    assert _said(others=True)[1] == ("Грузили по другому прогону или не помните — грузите тот же файл, что строкой выше, "
                                     "а прежние кейсы Камертона по этому документу уберите в архив.")


def test_where_doubles_were_taken_out_no_row_gives_the_earlier_cases_for_a_part_of_a_set() -> None:
    """Live run 84 (27.12): 61 cases of 68 were taken out as doubles of the loaded ones, and the report sent the 56 loaded to the archive in exchange for a file of 7."""
    rows = {row.when: row for row in load_advice(F, others=True, doubles=61, total=68, taken_out=["ТК-1 «a»"], stale=())}
    assert (rows[ADDED].load, rows[ADDED].archive) == ("whole", None) and "Прежние кейсы не трогайте" in rows[ADDED].text
    assert "сначала скажите агенту «верни все кейсы»" in rows[OTHER].text
    after_a_carry = load_advice(F, base=A, new=(N, 4), others=True, doubles=61, total=72)
    assert [row.when for row in after_a_carry] == [BASE, NEVER, OTHER] and "верни все кейсы" in after_a_carry[-1].text


def test_a_double_inside_the_set_is_not_taken_for_one_of_an_earlier_case() -> None:
    """Found by k1 (27.12): one case taken out as a double of its neighbour, and the advice was to load the file beside the earlier set, twice the cases."""
    rows = {row.when: row.text for row in load_advice(F, others=True, doubles=1, total=42)}
    assert ADDED not in rows and "верни все кейсы" not in rows[OTHER] and "этот прежний оставьте" in rows[OTHER]


@pytest.mark.parametrize(("stale", "words"), [
    ((), "Прежние кейсы не трогайте."),
    (("P02",), "Требование P02 записано иначе, чем в прежнем наборе. Если вы меняли его в документе, прежние кейсы по нему могли устареть — проверьте их."),
    (("P02", "P07"), "Требования P02, P07 записаны иначе, чем в прежнем наборе. Если вы меняли их в документе, прежние кейсы по ним могли устареть — проверьте их."),
    (None, "Пакет не сверял прежние кейсы с этим документом: если требования менялись, прежние кейсы по ним могли устареть — проверьте их."),
], ids=["as it was", "one changed", "two changed", "not compared"])
def test_the_earlier_cases_stay_only_where_no_requirement_of_theirs_changed(stale: tuple[str, ...] | None, words: str) -> None:
    """Live run r05b (27.12): a limit of 120 became 150, and the row kept the earlier cases that check 121."""
    rows = {row.when: row.text for row in load_advice(F, others=True, doubles=61, total=68, stale=stale)}
    assert rows[ADDED].endswith(f"грузите только этот файл: F.csv. {words}")


def _requirements_of(*texts: str) -> dict[str, Any]:
    names = [text.partition(".")[0] for text in texts]
    return {"source_requirements": [{"source_requirement_id": name, "text": text, "provenance": ["docs/a.md:1"]} for name, text in zip(names, texts)],
            "source_to_canonical_mappings": [], "test_cases": []}


LIMIT, NAME = "P01. Название — до 120 знаков.", "P02. Название обязательно."


@pytest.mark.parametrize(("now", "there", "documents", "words"), [
    ((LIMIT, NAME), (LIMIT, NAME), ["docs/a.md"], "Прежние кейсы не трогайте."),
    ((LIMIT, NAME, "P03. Новое."), (LIMIT, NAME), ["docs/a.md"], "Прежние кейсы не трогайте."),
    ((LIMIT.replace("120", "150"), NAME), (LIMIT, NAME), ["docs/a.md"], "Требование P01 записано иначе, чем в прежнем наборе."),
    ((NAME,), (LIMIT, NAME), ["docs/a.md"], "Требование P01 записано иначе, чем в прежнем наборе."),
    ((NAME,), (LIMIT, NAME), ["docs/a.md#Название"], "Прежние кейсы не трогайте."),
    ((NAME, "P03. Новое."), (LIMIT, NAME), ["docs/a.md#Название"], "Пакет не сверял"),
    ((LIMIT, NAME), None, ["docs/a.md"], "Пакет не сверял"),
], ids=["as it was", "one added", "one changed", "one gone", "a section of it", "a section with one the set has not", "a set that does not read"])
def test_the_rows_compare_the_requirements_with_the_earlier_set(tmp_path: Path, now: tuple[str, ...], there: tuple[str, ...] | None, documents: list[str], words: str) -> None:
    root = _run(tmp_path, "a", documents)
    earlier = _run(tmp_path, "b", ["docs/a.md"]) / "published" / "TCDOC-a.r1.json"
    earlier.write_text("[" if there is None else json.dumps(_requirements_of(*there)), encoding="utf-8")
    zephyr = {"state": "none", "file": F, "choice": {"state": "applied", "file": F, "doubles": 2, "total": 3, "kept": 1, "carried": False, "new": 0}}
    rows = {row.when: row.text for row in rows_of_run(tmp_path, root, "attempt", {}, _requirements_of(*now), {}, zephyr, None)}
    assert words in rows[ADDED], rows


def test_the_cases_of_a_requirement_that_names_the_changed_one_are_to_be_checked_too(tmp_path: Path) -> None:
    """Live run r01 (28.12): the limit of A01 was edited, the cases «101 знак → отказ» of A04, which says «по правилам A01», were in no list."""
    along = ("P04. Правка — по правилам P01.", "P05. Импорт — как в P04.")
    root = _run(tmp_path, "a", ["docs/a.md"])
    (_run(tmp_path, "b", ["docs/a.md"]) / "published" / "TCDOC-a.r1.json").write_text(json.dumps(_requirements_of(LIMIT, NAME, *along)), encoding="utf-8")
    zephyr = {"state": "none", "file": F, "choice": {"state": "applied", "file": F, "doubles": 2, "total": 3, "kept": 1, "carried": False, "new": 0}}
    rows = {row.when: row.text for row in rows_of_run(tmp_path, root, "attempt", {}, _requirements_of(LIMIT.replace("120", "150"), NAME, *along), {}, zephyr, None)}
    assert "Требование P01 записано иначе, чем в прежнем наборе, а P04, P05 на него ссылаются. Если вы меняли его в документе, прежние кейсы по этим требованиям могли устареть" in rows[ADDED], rows


def test_a_requirement_written_down_another_way_is_not_said_to_be_a_changed_document(tmp_path: Path) -> None:
    """One document to the byte, two runs (27.12): the marker wrote A01 another way, and the row said the document had changed."""
    root = _run(tmp_path, "a", ["docs/a.md"])
    (_run(tmp_path, "b", ["docs/a.md"]) / "published" / "TCDOC-a.r1.json").write_text(json.dumps(_requirements_of("P01. Длина названия — не больше 120.")), encoding="utf-8")
    zephyr = {"state": "none", "file": F, "choice": {"state": "applied", "file": F, "doubles": 2, "total": 3, "kept": 1, "carried": False, "new": 0}}
    rows = {row.when: row.text for row in rows_of_run(tmp_path, root, "attempt", {}, _requirements_of(LIMIT), {}, zephyr, None)}
    assert "Документ с тех пор изменён" not in rows[ADDED] and "Если вы меняли его в документе" in rows[ADDED], rows


def test_the_row_of_the_return_takes_the_cases_the_applied_choice_holds_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _run(tmp_path, "a", ["docs/a.md"])
    _run(tmp_path, "b", ["docs/a.md"])
    monkeypatch.setattr("tools.load_advice.held_out", lambda *_given: {"ТК-1 «a»": "неверный", "ТК-2 «b»": "дубль", "ТК-3 «c»": "дубль"})
    zephyr = {"state": "none", "file": F, "choice": {"state": "applied", "file": F, "doubles": 2, "total": 3, "kept": 0, "carried": True, "new": 0}}
    rows = {row.when: row.text for row in rows_of_run(tmp_path, root, "attempt", {}, _requirements_of(LIMIT), {}, zephyr, None)}
    assert "Снятые не как повторы после этого снимите снова: ТК-1 «a»." in rows[OTHER], rows


def test_doubles_of_a_set_by_another_document_keep_that_set() -> None:
    """Live run r04b (27.12): the new version of the document lay under another name, 99 cases of 133 were taken out as doubles, and no row kept the earlier set."""
    rows = {row.when: row for row in load_advice(F, elsewhere=True, doubles=99, total=133, taken_out=["ТК-1 «a»"])}
    assert (rows[ADDED].load, rows[ADDED].archive, rows[ADDED].text) == ("whole", None, "Прежний набор уже в Zephyr, а здесь вы сняли повторы его кейсов — "
                                                                       "грузите только этот файл: F.csv. Пакет не сверял прежние кейсы с этим документом: если требования менялись, "
                                                                       "прежние кейсы по ним могли устареть — проверьте их.")
    assert OTHER not in rows and ADDED not in {row.when for row in load_advice(F, elsewhere=True, doubles=1, total=133)}


def test_a_choice_after_the_load_loads_nothing() -> None:
    assert _said(taken_out=["ТК-5 «Вход»"])[1] == ("Файл этого прогона уже загрузили, а потом сняли кейсы — ничего не грузите, "
                                                   "уберите в архив: ТК-5 «Вход».")


ONE = "ТК-5 «Вход»"
LAST = "Последний раз грузили по прогону aaaaaaaa от 17.12.2026 — грузите только новое: N.csv (1 кейс)."
LOADED = "Файл этого прогона уже загрузили, а потом сняли кейсы — ничего не грузите, "


@pytest.mark.parametrize(("why", "words", "archive"), [
    ("неверный", "Снятые кейсы уберите в архив: ТК-5 «Вход».", "named"),
    ("лишний", "Снятые кейсы уберите в архив: ТК-5 «Вход».", "named"),
    ("дубль", "Снятые как повторы уже лежат в Zephyr с прошлой загрузки, их не трогайте: ТК-5 «Вход».", None),
    (None, "Снятые без причины тоже лежат в Zephyr с прошлой загрузки: в архив не убирайте, пока не проверите: ТК-5 «Вход».", None),
], ids=["wrong", "not needed", "a double", "no reason"])
def test_after_the_earlier_load_only_a_case_taken_out_as_wrong_or_not_needed_goes_to_the_archive(why: str | None, words: str, archive: str | None) -> None:
    """Live run r20 (27.12): 7 carried cases taken out as doubles of the loaded ones, and the row sent them to the archive — the only copies."""
    row = load_advice(F, base=A, new=(N, 1), taken_out=[ONE], to_archive=[ONE], reasons={ONE: why})[0]
    assert (row.text, row.archive) == (f"{LAST} {words}", archive)


@pytest.mark.parametrize(("why", "words"), [
    ("неверный", "уберите в архив: ТК-5 «Вход»."),
    ("дубль", "у снятых как повторы уберите в архив только лишнюю копию, одну оставьте: ТК-5 «Вход»."),
    (None, "снятые без причины проверьте, прежде чем убирать в архив: ТК-5 «Вход»."),
], ids=["wrong", "a double", "no reason"])
def test_after_the_load_of_this_file_a_double_keeps_one_copy(why: str | None, words: str) -> None:
    row = load_advice(F, taken_out=[ONE], reasons={ONE: why})[1]
    assert (row.when, row.text) == (SAME, f"{LOADED}{words}")


def test_the_reasons_of_a_choice_stand_each_in_its_own_words() -> None:
    two, three = "ТК-6 «Выход»", "ТК-7 «Поиск»"
    rows = {row.when: row.text for row in load_advice(F, base=A, new=(N, 1), taken_out=[ONE, two, three], to_archive=[ONE, two, three],
                                                      reasons={ONE: "неверный", two: "дубль", three: None})}
    assert rows[BASE] == (f"{LAST} Снятые кейсы уберите в архив: ТК-5 «Вход». Снятые как повторы уже лежат в Zephyr с прошлой загрузки, их не трогайте: ТК-6 «Выход». "
                          "Снятые без причины тоже лежат в Zephyr с прошлой загрузки: в архив не убирайте, пока не проверите: ТК-7 «Поиск».")
    assert rows[SAME] == (f"{LOADED}уберите в архив: ТК-5 «Вход». У снятых как повторы уберите в архив только лишнюю копию, одну оставьте: ТК-6 «Выход». "
                          "Снятые без причины проверьте, прежде чем убирать в архив: ТК-7 «Поиск».")


@pytest.mark.parametrize(("why", "said"), [(None, True), ("неверный", False)], ids=["no reason", "a reason"])
def test_the_row_of_another_run_keeps_an_eye_on_a_case_taken_out_without_a_reason(why: str | None, said: bool) -> None:
    rows = {row.when: row.text for row in load_advice(F, others=True, taken_out=[ONE], reasons={ONE: why})}
    assert ("Прежние копии кейсов, снятых без причины, сначала проверьте: это могли быть повторы." in rows[OTHER]) is said, rows[OTHER]


def test_a_carried_case_taken_out_as_a_double_is_not_sent_to_the_archive(tmp_path: Path, capsys: pytest.CaptureFixture[str], one_document: None) -> None:
    second = _follow(_source(tmp_path))  # a run of its own: the runs of a shared fixture are the earlier sets of its other tests
    _all(second)
    _finish(second, capsys)
    said = _select(second, capsys, "--drop", "1:дубль")
    assert "Снятые как повторы уже лежат в Zephyr с прошлой загрузки, их не трогайте: ТК-1 «" in said and "Снятые кейсы уберите в архив" not in said, said


def test_a_carried_case_brought_back_is_named_to_be_taken_out_of_the_archive(tmp_path: Path, capsys: pytest.CaptureFixture[str], one_document: None) -> None:
    """The reviewer's story C2 (27.12): archived by the advice, then «верни все кейсы» — the row said only «загружать нечего»."""
    second = _follow(_source(tmp_path))
    _all(second)
    _finish(second, capsys)
    _select(second, capsys, "--drop", "1:неверный")
    said = _select(second, capsys, "--keep-all")
    assert "загружать нечего. Возвращённые кейсы верните из архива Zephyr, если убирали их туда: ТК-1 «" in said, said
    assert "верните из архива Zephyr" in said.partition("Файл этого прогона")[2], said


def test_every_case_the_choice_holds_out_is_named_with_why(tmp_path: Path, capsys: pytest.CaptureFixture[str], one_document: None) -> None:
    from tools.case_selection import held_out
    from tools.run_journal import derive_state

    second = _follow(_source(tmp_path))
    _all(second)
    _finish(second, capsys)
    _select(second, capsys, "--drop", "1:неверный")
    [(name, why)] = held_out(second["project"], second["run_root"], derive_state(second["run_root"])).items()
    assert name.startswith("ТК-1 «") and why == "неверный"


def test_a_case_of_this_run_alone_goes_to_the_archive_only_where_this_run_was_loaded() -> None:
    """ТК-5 lay in the set of the earlier run, ТК-9 was written here and taken out at once: after the earlier set it was never there."""
    rows = {row.when: row.text for row in load_advice(F, base=A, new=(N, 1), taken_out=["ТК-5 «Вход»", "ТК-9 «Выход»"], to_archive=["ТК-5 «Вход»"])}
    assert "ТК-5" in rows[BASE] and "ТК-9" not in rows[BASE] and "ТК-9" in rows[SAME]


# --- a run by the export of the person ----------------------------------------------------------------------------------------

def test_the_cases_of_the_person_never_go_to_the_archive() -> None:
    rows = load_advice(F, by_export=3, others=True, taken_out=["ТК-2 «b»"])
    assert not any(row.archive for row in rows) and "архив" not in " ".join(row.text for row in rows)
    assert rows[0].text == "После этой выгрузки ещё ничего не грузили — грузите весь набор: F.csv. Кейсы с Key обновятся, без Key (3) — новые."


def test_a_file_without_one_key_is_no_export_and_its_cases_would_be_copies() -> None:
    """Live run (28.12): the agent gave the CSV the package itself had made for the load; «грузите весь набор… без Key (45) — новые» would have put 37 copies into Zephyr."""
    new, there = load_advice(F, by_export=3, keyless=True)
    assert new.text == "Кейсов из вашего файла в Zephyr ещё нет — грузите весь набор: F.csv. Все они создадутся как новые."
    assert there.load is None and "уже лежат в Zephyr — не грузите" in there.text and "копии" in there.text


@pytest.mark.parametrize(("keys", "restored", "stayed", "keyless"), [((None, None), [], None, True), ((None, "T-1"), [], None, False), ((None,), [{"key": "T-1"}], None, False), ((None,), [{"key": ""}], None, True),
                                                                   ((None,), [], 2, False)], ids=["no key", "one has it", "one that came back", "came back without", "some stay in Zephyr"])
def test_a_run_by_a_file_without_a_key_is_told_so(tmp_path: Path, keys: tuple[str | None, ...], restored: list[dict[str, str]], stayed: int | None, keyless: bool) -> None:
    root = _run(tmp_path, "a", ["docs/a.md"], cases="cases/z.csv")
    cases = [{"case_id": f"TC-{n}", "management": {"external_keys": {"zephyr_scale": key} if key else {}}} for n, key in enumerate(keys)]
    zephyr = {"state": "none", "file": F, **({"stayed": stayed, "in_file": 1} if stayed else {})}
    text = " ".join(row.text for row in rows_of_run(tmp_path, root, "attempt", {}, {"test_cases": cases}, {"restored": restored}, zephyr, None))
    assert ("создадутся как новые" in text) is keyless and ("Кейсы с Key обновятся" in text) is not keyless, text


def test_an_ordinary_run_after_one_by_the_export_archives_nothing() -> None:
    other = next(row for row in load_advice(F, base=A, others=True, after_export=True) if row.when == OTHER)
    assert other.load is None and not other.archive and "свежую выгрузку" in other.text


RETURN = ("Грузили по другому прогону или не помните — сначала скажите агенту «верни все кейсы»: среди снятых есть повторы прежних.{} Потом грузите весь набор, "
          "а прежние кейсы Камертона по этому документу уберите в архив.")


@pytest.mark.parametrize("reasons, after", [
    (("дубль", "дубль", "дубль"), ""),
    (("неверный", "дубль", "дубль"), " Снятые не как повторы после этого снимите снова: ТК-1 «a»."),
    (("лишний", "дубль", None), " Снятые не как повторы после этого снимите снова: ТК-1 «a». Снятые без причины проверьте и, если это не повторы, тоже снимите снова: ТК-3 «c»."),
    ((None, "дубль", "дубль"), " Снятые без причины проверьте после возврата и, если это не повторы, снимите снова: ТК-1 «a»."),
], ids=["all doubles", "one wrong", "a wrong one and one with no reason", "one with no reason"])
def test_the_return_of_the_doubles_takes_out_again_what_was_no_double(reasons: tuple[str | None, ...], after: str) -> None:
    """A case taken out as wrong came back with «верни все кейсы» and went to Zephyr with the whole set (external review 27.12)."""
    cases = ["ТК-1 «a»", "ТК-2 «b»", "ТК-3 «c»"]
    given = dict(zip(cases, reasons))
    for said in ({"taken_out": cases, "reasons": given}, {"removed": given}):  # of a choice made in this run, and of one carried from an earlier run
        rows = {row.when: row.text for row in load_advice(F, others=True, doubles=3, total=4, **said)}
        assert rows[OTHER] == RETURN.format(after), rows[OTHER]


def test_many_cases_to_take_out_again_are_all_named_by_their_numbers() -> None:
    given = {f"ТК-{at} «название»": "неверный" for at in range(1, 15)}
    [row] = [row.text for row in load_advice(F, others=True, doubles=20, total=27, removed=given) if row.when == OTHER]
    assert "снимите снова: " + ", ".join(f"ТК-{at}" for at in range(1, 15)) + "." in row, row


FIRST = "Кейсы по этому документу в Zephyr ещё не грузили — загрузите этот файл целиком: F.csv. Загруженное раньше он не заменяет."


@pytest.mark.parametrize(("reasons", "after"), [
    (("дубль", "дубль", "дубль"), ""),
    (("неверный", "дубль", "дубль"), " Снятые не как повторы после этого снимите снова: ТК-1 «a»."),
], ids=["all doubles", "one wrong"])
def test_doubles_taken_out_of_a_set_never_loaded_are_returned_before_the_load(reasons: tuple[str, ...], after: str) -> None:
    """«Load this file» gave 13 cases of 62: the doubles lie nowhere where nothing was loaded (live run 27.12)."""
    cases = ["ТК-1 «a»", "ТК-2 «b»", "ТК-3 «c»"]
    [row] = [row.text for row in load_advice(F, others=True, doubles=3, total=4, taken_out=cases, reasons=dict(zip(cases, reasons))) if row.when == NEVER]
    assert row == ("Кейсы по этому документу в Zephyr ещё не грузили — сначала скажите агенту «верни все кейсы»: снятые как повторы больше нигде не лежат."
                   f"{after} Потом грузите весь набор. Загруженное раньше он не заменяет."), row


@pytest.mark.parametrize("given", [{}, {"taken_out": ["ТК-1 «a»"], "reasons": {"ТК-1 «a»": "неверный"}}], ids=["nothing taken out", "one wrong"])
def test_the_row_of_a_set_never_loaded_stays_where_no_case_is_a_double(given: dict[str, Any]) -> None:
    [row] = [row.text for row in load_advice(F, others=True, **given) if row.when == NEVER]
    assert row == FIRST, row


def test_the_report_names_the_whole_set_and_what_of_it_is_in_the_file_of_the_choice() -> None:
    """«The whole set of this run: … (13 cases)» of a set of 62 (live run 27.12)."""
    choice = {"state": "applied", "carried": False, "kept": 13, "total": 62, "doubles": 49, "words": "Сняты 49 кейсов."}
    report = {"zephyr_file": {"state": "none", "filled": True, "file": "p/x.zephyr-scale.csv", "choice": choice}, "load": {"rows": ["первая", "вторая"], "after": []}}
    [line, *_] = run_report._zephyr_bullets(report, {"outcome": "ACCEPTED_WHOLE", "accepted": 62, "generated": 62, "files": {}}, ())
    assert line.startswith("- Весь набор этого прогона — 62 кейса, в файле после вашего выбора 13: published/x.zephyr-scale.csv. Что из него грузить — ниже"), line


# --- a requirement left out and taken back ------------------------------------------------------------------------------------

def _set(*requirements: str, title: str = "Проверка") -> dict[str, Any]:
    return {"source_requirements": [{"source_requirement_id": name, "text": f"{name}. Текст.", "provenance": ["docs/a.md:1"]} for name in requirements],
            "source_to_canonical_mappings": [{"source_requirement_id": name, "canonical_requirement_ids": [f"C-{name}"]} for name in requirements],
            "test_cases": [{"case_id": f"TC-{name}", "title": f"{title} {name}", "requirement_ids": [f"C-{name}"]} for name in requirements]}


def _published_sets(project: Path, **sets: dict[str, Any]) -> None:
    for name, document in sets.items():
        (_run(project, name, ["docs/a.md"]) / "published" / "TCDOC-a.r1.json").write_text(json.dumps(document), encoding="utf-8")


def test_the_old_cases_of_a_requirement_taken_back_are_named(tmp_path: Path) -> None:
    """A checked P02 and was loaded, B left it out, C wrote its cases anew: after B the cases of A are still there."""
    _published_sets(tmp_path, a=_set("P01", "P02", title="Прежняя"), b=_set("P01"))
    said = put_back(tmp_path, "b" * 32, ["a" * 32], _set("P01", "P02"), ["TC-P02"])
    assert said == ("Требование P02 проверял и прогон aaaaaaaa, теперь кейсы по нему написаны заново. "
                    "Если прежние ещё в Zephyr, уберите их в архив: «Прежняя P02».")
    assert said in _said(base=A, new=(N, 1), put_back=said)[0]


def test_an_old_case_is_named_though_a_case_in_force_of_another_requirement_has_its_title(tmp_path: Path) -> None:
    earlier, mine = _set("P01", "P02"), _set("P01", "P02")
    for case in (*earlier["test_cases"], *mine["test_cases"]):
        case["title"] = "Вход"
    _published_sets(tmp_path, a=earlier, b=_set("P01"))
    said = put_back(tmp_path, "b" * 32, ["a" * 32], mine, ["TC-P02"])
    assert said.endswith("уберите их в архив: «Вход» (P02)."), said


def test_five_names_stand_in_the_row_and_the_rest_in_the_report(tmp_path: Path) -> None:
    earlier = _set("P01", "P02")
    earlier["test_cases"] += [{"case_id": f"TC-{at}", "title": f"Ещё {at}", "requirement_ids": ["C-P02"]} for at in range(6)]
    _published_sets(tmp_path, a=earlier, b=_set("P01"))
    said = put_back(tmp_path, "b" * 32, ["a" * 32], _set("P01", "P02", title="Новая"), ["TC-P02"])
    assert said.endswith("«Ещё 3» и ещё 2 — в report.md, раздел «Что делать в Zephyr».") and "«Ещё 4»" not in said, said


@pytest.mark.parametrize("spoil", [
    lambda document: document["source_requirements"][1].pop("provenance"),
    lambda document: document["source_requirements"][1].update(provenance=7),
    lambda document: document["source_requirements"].append("text"),
    lambda document: document["source_to_canonical_mappings"].append({}),
    lambda document: document["test_cases"].append(None),
    lambda document: document["test_cases"][1].update(title=["a"]),
    lambda document: document.update(test_cases={}),
], ids=["no provenance", "a number for it", "a text for a requirement", "an empty link", "no case", "a list for a title", "no list of cases"])
@pytest.mark.parametrize("run", ["a", "b"], ids=["the older set", "the base"])
def test_a_spoilt_file_of_an_earlier_set_costs_its_words_and_no_more(tmp_path: Path, spoil: Any, run: str) -> None:
    """A person may have edited the file: ``finish`` and ``status`` read it for words alone."""
    sets = {"a": _set("P01", "P02"), "b": _set("P01", "P03")}
    spoil(sets[run])
    _published_sets(tmp_path, **sets)
    assert isinstance(put_back(tmp_path, "b" * 32, ["a" * 32], _set("P01", "P02"), ["TC-P02"]), str)


def test_every_earlier_run_that_checked_a_requirement_taken_back_is_named(tmp_path: Path) -> None:
    """Two earlier runs hold their own cases of it: the words stopped at the first (external review 27.12)."""
    _published_sets(tmp_path, a=_set("P01", "P02", title="Прежняя"), c=_set("P01", "P02", title="Старая"), b=_set("P01"))
    said = put_back(tmp_path, "b" * 32, ["a" * 32, "c" * 32], _set("P01", "P02"), ["TC-P02"])
    assert "прогон aaaaaaaa" in said and "«Прежняя P02»" in said and "прогон cccccccc" in said and "«Старая P02»" in said, said


def test_one_name_in_two_earlier_runs_is_said_once(tmp_path: Path) -> None:
    _published_sets(tmp_path, a=_set("P01", "P02", title="Прежняя"), c=_set("P01", "P02", title="Прежняя"), b=_set("P01"))
    said = put_back(tmp_path, "b" * 32, ["a" * 32, "c" * 32], _set("P01", "P02"), ["TC-P02"])
    assert said.count("«Прежняя P02»") == 1 and "cccccccc" not in said, said


def test_a_requirement_the_run_before_checked_too_is_told_by_the_report(tmp_path: Path) -> None:
    _published_sets(tmp_path, a=_set("P01", "P02"), b=_set("P01", "P02"))
    assert put_back(tmp_path, "b" * 32, ["a" * 32], _set("P01", "P02"), ["TC-P02"]) == ""


def test_a_requirement_no_run_checked_is_only_new(tmp_path: Path) -> None:
    _published_sets(tmp_path, a=_set("P01"), b=_set("P01"))
    assert put_back(tmp_path, "b" * 32, ["a" * 32], _set("P01", "P02"), ["TC-P02"]) == ""


# --- the earlier sets of the project ------------------------------------------------------------------------------------------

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


# --- finish -------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def one_document(monkeypatch: pytest.MonkeyPatch) -> None:
    """The runs of the fixtures are made without a scan, so their manifest names no document: all are of one."""
    monkeypatch.setattr("tools.load_advice.requested_documents", lambda _project, _run: ["docs/a.md"])


def _finish(run: dict, capsys: pytest.CaptureFixture[str]) -> list[str]:
    from tools import run_pipeline

    capsys.readouterr()
    run_pipeline.main(["finish", "--project", str(run["project"]), "--run", run["run_root"].name])
    return json.loads(capsys.readouterr().out)["human_summary"].splitlines()


def test_finish_of_a_third_run_tells_of_the_set_it_did_not_take(accepted: dict, capsys: pytest.CaptureFixture[str], one_document: None) -> None:
    second = _follow(accepted)
    _all(second)
    assert [line for line in _finish(second, capsys) if "загружать нечего" in line] and not [line for line in _finish(second, capsys) if "другому прогону" in line]
    third = _follow(second)
    _all(third)
    assert [line for line in _finish(third, capsys) if line.startswith("- Грузили по другому прогону или не помните — грузите тот же файл, что строкой выше, ")]


def test_finish_of_a_run_that_took_nothing_names_the_way_without_duplicates(tmp_path: Path, capsys: pytest.CaptureFixture[str], one_document: None) -> None:
    alone = _source(tmp_path)
    assert len(_finish(alone, capsys)) == 1
    _run(alone["project"], "b", ["docs/a.md"])  # the set of a run the package took nothing from
    said = _finish(alone, capsys)
    assert said[2].startswith("- Кейсы по этому документу в Zephyr ещё не грузили") and "уберите в архив" in said[3], said


def test_a_receipt_of_the_carry_that_does_not_read_leaves_the_row_that_is_always_right(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def spoilt(*_args: Any) -> None:
        raise ValueError("unread")

    root = _run(tmp_path, "a", ["docs/a.md"])
    monkeypatch.setattr("tools.load_advice.whole_set_source", spoilt)
    rows = rows_of_run(tmp_path, root, "attempt", {}, _set("P01"), {}, {"state": "none", "file": F}, None)
    assert [row.when for row in rows] == [NEVER, OTHER]


def test_the_report_of_a_run_that_took_nothing_has_the_section_too(tmp_path: Path, one_document: None) -> None:
    from tools import run_report

    alone = _source(tmp_path)
    assert "## Что делать в Zephyr" not in run_report.render_markdown(run_report.build_report(alone["project"], alone["run_root"].name)[0])
    _run(alone["project"], "b", ["docs/a.md"])
    text = run_report.render_markdown(run_report.build_report(alone["project"], alone["run_root"].name)[0])
    assert "- Грузили по другому прогону или не помните — " in text.split("## Что делать в Zephyr")[1].split("## О прогоне")[0]


def test_the_renamed_document_does_not_double_the_set_in_zephyr(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Live (№ 258, story 7): the file of the document was renamed, the run said nothing of the set by the old name, and every case would have been loaded twice."""
    run = _source(tmp_path)
    texts = tuple(row["text"] for row in json.loads(next((run["run_root"] / "published").glob("*.json")).read_text(encoding="utf-8"))["source_requirements"])
    _set_of(run["project"], "b", ["docs/old-name.md"], texts)
    monkeypatch.setattr("tools.load_advice.requested_documents", lambda _project, root: ["docs/old-name.md" if root.name == "b" * 32 else "docs/a.md"])  # the run of the fixture is made without a scan
    text = run_report.render_markdown(run_report.build_report(run["project"], run["run_root"].name)[0]).split("## Что делать в Zephyr")[1].split("## О прогоне")[0]
    assert "по этому документу и по docs/old-name.md (большинство требований там те же) в Zephyr ещё не грузили" in text, text
    assert "а прежние кейсы Камертона по этому документу и по docs/old-name.md (большинство требований там те же) уберите в архив" in text, text


def test_the_report_keeps_the_set_of_a_document_of_another_name_where_most_were_taken_out_as_its_doubles(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    from tests import test_profile_flows as flows
    from tests.test_pack_profile import copy_profile

    pack = copy_profile(tmp_path / "pack", "cases-only")
    run = flows._front(pack, tmp_path, "cases-only-v1", requirements=3)  # three cases: two of them are most of the set
    flows._cases_to_effective(pack, run)
    _run(run["project"], "b", ["docs/schema.md"])
    monkeypatch.setattr("tools.load_advice.requested_documents", lambda _project, root: ["docs/schema.md" if root.name == "b" * 32 else "docs/schema-v2.md"])
    _finish(run, capsys)
    said = _select(run, capsys, "--drop", "1:дубль,2:дубль")
    assert "- Прежний набор уже в Zephyr, а здесь вы сняли повторы его кейсов — грузите только этот файл: " in said, said


# --- a choice, and the load before it ------------------------------------------------------------------------------------------

def _select(run: dict, capsys: pytest.CaptureFixture[str], *asked: str) -> str:
    from tools import run_pipeline

    capsys.readouterr()
    run_pipeline.main(["select", "--project", str(run["project"]), "--run", run["run_root"].name, *asked, "--yes"])
    return json.loads(capsys.readouterr().out)["human_summary"]


def test_a_choice_says_what_to_do_where_the_file_was_loaded_before_it(tmp_path: Path, capsys: pytest.CaptureFixture[str], one_document: None) -> None:
    run = _source(tmp_path)
    _finish(run, capsys)
    said = _select(run, capsys, "--drop", "1")
    assert "- Файл этого прогона уже загрузили, а потом сняли кейсы — ничего не грузите, снятые без причины проверьте, прежде чем убирать в архив: ТК-1 «" in said, said
    assert "без возвращённых" not in said and said.splitlines()[1:] == _finish(run, capsys)[1:]  # select and finish say the same rows


@pytest.mark.parametrize("asked", [("--keep-all",), ("--drop", "2")], ids=["every case back", "another case out"])
def test_a_case_brought_back_is_not_lost_where_the_file_without_it_was_loaded(tmp_path: Path, capsys: pytest.CaptureFixture[str], one_document: None, asked: tuple[str, ...]) -> None:
    run = _source(tmp_path)
    _finish(run, capsys)
    _select(run, capsys, "--drop", "1")
    said = _select(run, capsys, *asked)
    assert "- Грузили этот набор без возвращённых кейсов, по другому прогону или не помните — грузите тот же файл, что строкой выше" in said
    head = "- Файл этого прогона уже загрузили, а потом "
    [row] = [line for line in said.splitlines() if line.startswith(head)]
    assert "ТК-1 «" in row.partition("из архива")[2], row


@pytest.mark.parametrize(("numbers", "named"), [({"T1": 7, "T2": 8}, "ТК-7 «Название в 121 знак: отказ»"), (None, "«Название в 121 знак: отказ»")], ids=["by number and title", "the journal does not read"])
def test_the_row_names_the_earlier_cases_of_a_rewritten_requirement(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, numbers: dict[str, int] | None, named: str) -> None:
    """Live repeat (№ 144, r01): a limit of 100 became 120, two cases «101 знак → отказ» were wrong now, and the row named the requirements alone."""
    root = _run(tmp_path, "a", ["docs/a.md"])
    there = _requirements_of(LIMIT, NAME)
    there["source_to_canonical_mappings"] = [{"source_requirement_id": name, "canonical_requirement_ids": [f"C-{name}"]} for name in ("P01", "P02")]
    there["test_cases"] = [{"case_id": "T1", "title": "Название в 121 знак: отказ", "requirement_ids": ["C-P01"]}, {"case_id": "T2", "title": "Пустое название", "requirement_ids": ["C-P02"]}]
    (_run(tmp_path, "b", ["docs/a.md"]) / "published" / "TCDOC-a.r1.json").write_text(json.dumps(there), encoding="utf-8")
    if numbers:
        monkeypatch.setattr("tools.load_advice.derive_state", lambda _run_root: {"attempts": [{"attempt_id": "x"}]})
        monkeypatch.setattr("tools.orchestrate_test_case_revision.shown_numbers", lambda *_given: numbers)
    zephyr = {"state": "none", "file": F, "choice": {"state": "applied", "file": F, "doubles": 2, "total": 3, "kept": 1, "carried": False, "new": 0}}
    rows = {row.when: row.text for row in rows_of_run(tmp_path, root, "attempt", {}, _requirements_of(LIMIT.replace("120", "150"), NAME), {}, zephyr, None)}
    assert rows[ADDED].endswith(f"прежние кейсы по нему могли устареть — проверьте их: {named}."), rows[ADDED]


@pytest.mark.parametrize(("added", "loaded"), [(False, "cccccccc"), (True, "bbbbbbbb")], ids=["a complement that added nothing", "one that added a case"])
def test_the_last_load_is_of_a_run_that_had_a_file_to_load(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, added: bool, loaded: str) -> None:
    """History walk (27.12): «дополни набор» twice — the first added nothing and said there is nothing to load, and the second named it as the last load: the person, who had loaded the
    run before it, fell into «another run» and sent the unchanged cases to the archive."""
    root, between = _run(tmp_path, "a", ["docs/a.md"]), _run(tmp_path, "b", ["docs/a.md"])
    _run(tmp_path, "c", ["docs/a.md"])
    if added:
        (between / "published" / "TCDOC-a.r1.zephyr-scale.новые-1.csv").write_bytes(b"x")
    sources = {"a" * 32: "b" * 32, "b" * 32: "c" * 32}
    for run in (root, between):
        (run / "receipts").mkdir()
        (run / "receipts" / "x.carried-cases.json").write_bytes(b"{}")
    monkeypatch.setattr("tools.load_advice.derive_state", lambda _run_root: {"attempts": [{"attempt_id": "x"}]})
    monkeypatch.setattr("tools.load_advice.carried_from", lambda run, *_given: (sources[run.name], {}) if run.name in sources else None)
    monkeypatch.setattr("tools.load_advice.whole_set_source", lambda *_given: None)
    rows = {row.when: row.text for row in rows_of_run(tmp_path, root, "attempt", {}, _requirements_of(LIMIT), {}, {"state": "none", "file": F}, ("published/n.csv", 1))}
    assert rows[BASE].startswith(f"Последний раз грузили по прогону {loaded}"), rows


OLD_STAYS = "Прежний набор был по другому файлу — docs/old.md, он ещё в проекте. Старый документ больше не нужен — прежние кейсы по нему уберите в архив; ещё действует — не трогайте их."
OLD_IN_FORCE = "Прежний набор был по другому файлу — docs/old.md, он ещё в проекте. Если он действует вместе с новым, не убирайте в архив ни одного прежнего кейса, даже если отчёт это советует."


@pytest.mark.parametrize(("theirs", "lies", "said"), [("docs/old.md", True, True), ("docs/old.md#Вход", True, True), ("docs/old.md", False, False), ("docs/a.md", True, False),
                                                      ("docs/a.md#Вход", True, False)], ids=["old file there", "its section", "old file gone", "the same document", "a section of it"])
def test_a_set_carried_from_another_file_says_when_its_cases_go_to_the_archive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, theirs: str, lies: bool, said: bool) -> None:
    """№ 257 (7.3): a new version was put beside the old one and the cases were carried — the report sent the replaced one to the archive, though the old document may still be in force."""
    root = _run(tmp_path, "a", ["docs/a.md"])
    _run(tmp_path, "b", [theirs])
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "a.md").write_text("# Вход\n", encoding="utf-8")
    if lies:
        (tmp_path / "docs" / "old.md").write_text("# Вход\n", encoding="utf-8")
    monkeypatch.setattr("tools.load_advice.derive_state", lambda _run_root: {"attempts": [{"attempt_id": "x"}]})
    monkeypatch.setattr("tools.load_advice.carried_from", lambda *_given: ("b" * 32, {}))
    rows = rows_of_run(tmp_path, root, "attempt", {}, _requirements_of(LIMIT), {}, {"state": "none", "file": F}, ("published/n.csv", 1))
    assert (OLD_IN_FORCE in closing(rows)) is said and OLD_STAYS not in closing(rows), closing(rows)  # the carried cases lie in Zephyr alone: the file holds the new ones


def test_a_third_run_that_carries_does_not_send_the_first_set_of_the_old_file_to_the_archive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run b carried the cases of run c, made by the old file, and only its new ones were loaded: the rest of what this run carries are cases of run c."""
    root = _run(tmp_path, "a", ["docs/a.md"])
    _set_of(tmp_path, "c", ["docs/old.md"], _TEXTS)
    _run(tmp_path, "b", ["docs/a.md"])
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "old.md").write_text("x", encoding="utf-8")
    monkeypatch.setattr("tools.load_advice.derive_state", lambda _run_root: {"attempts": [{"attempt_id": "x"}]})
    monkeypatch.setattr("tools.load_advice.carried_from", lambda run, *_given: ("b" * 32, {}) if run.name == root.name else None)
    monkeypatch.setattr("tools.load_advice.whole_set_source", lambda *_given: None)
    rows = rows_of_run(tmp_path, root, "attempt", {}, _texts(_TEXTS), {}, {"state": "none", "file": F}, ("published/n.csv", 1))
    assert OLD_IN_FORCE in closing(rows) and OLD_STAYS not in closing(rows), closing(rows)


def test_a_set_of_another_file_told_by_its_requirements_says_the_same_condition(tmp_path: Path) -> None:
    root = _run(tmp_path, "a", ["docs/a.md"])
    _set_of(tmp_path, "b", ["docs/old.md"], _TEXTS)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "old.md").write_text("x", encoding="utf-8")
    rows = rows_of_run(tmp_path, root, "attempt", {}, _texts(_TEXTS), {}, {"state": "none", "file": F}, None)
    assert closing(rows)[0] == OLD_STAYS, closing(rows)


def test_the_journal_of_a_run_that_took_no_case_of_another_is_not_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = _run(tmp_path, "b", ["docs/a.md"])
    (run / "model-requests" / "x").mkdir(parents=True)
    (run / "model-requests" / "x" / "y.json").write_bytes(b'{"stage": "tc-reviewer"}')  # asked of a model
    monkeypatch.setattr("tools.load_advice.derive_state", lambda _run_root: pytest.fail("the journal is read"))
    assert _loaded_from(tmp_path, "b" * 32) == "b" * 32


WHY_NOT = "Из прогона bbbbbbbb ничего не перенесено, все кейсы написаны заново: код не тот, что у источника: zametka.txt."


def _why_not(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reason: str | None = "прогон " + "b" * 32 + ": код не тот, что у источника: zametka.txt", *, earlier: bool = True,
             carried: bool = False, whole: str | None = None) -> list[str]:
    """The lines after the rows of a run beside the set of run ``b``; *reason* is what the search of the plan says."""
    root = _run(tmp_path, "a", ["docs/a.md"])
    if earlier:
        os.utime(_run(tmp_path, "b", ["docs/a.md"]) / "run-manifest.json", (1_000_000, 1_000_000))  # made before run ``a``
    monkeypatch.setattr("tools.load_advice.derive_state", lambda _run_root: {"attempts": [{"attempt_id": "x"}]})
    monkeypatch.setattr("tools.load_advice.carried_from", lambda *_given: ("b" * 32, {}) if carried else None)
    monkeypatch.setattr("tools.load_advice.whole_set_source", lambda *_given: whole)
    monkeypatch.setattr("tools.load_advice.plan_source", lambda *_given, **_kwargs: (None, reason))
    return closing(rows_of_run(tmp_path, root, "attempt", {}, _requirements_of(LIMIT), {}, {"state": "none", "file": F}, ("published/n.csv", 1) if carried else None))


def test_a_run_that_carried_nothing_says_why_beside_the_earlier_set(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """№ 257 (7.2): a folder renamed or a stray file put in the project — every case was written anew and sent the earlier ones to the archive, and no word said why."""
    assert WHY_NOT in _why_not(tmp_path, monkeypatch)


def test_a_reason_that_names_no_run_is_said_of_the_earlier_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert "Из прошлых прогонов ничего не перенесено, все кейсы написаны заново: в запуске указан код другой папки." in _why_not(tmp_path, monkeypatch, "в запуске указан код другой папки")


@pytest.mark.parametrize("given", [{"reason": None}, {"earlier": False}, {"carried": True}, {"whole": "b" * 32}], ids=["nothing to say", "no earlier set", "cases carried", "set taken whole"])
def test_nothing_is_said_of_why_where_there_is_nothing_to_explain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, given: dict[str, Any]) -> None:
    assert not [line for line in _why_not(tmp_path, monkeypatch, **given) if "не перенесено" in line]


def test_why_is_asked_of_the_runs_made_before_this_one_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, older, newer = (_run(tmp_path, name, ["docs/a.md"]) for name in "abc")
    for run, made in ((older, 1_000_000), (root, 2_000_000), (newer, 3_000_000)):
        os.utime(run / "run-manifest.json", (made, made))
    asked: list[list[str]] = []
    monkeypatch.setattr("tools.load_advice.derive_state", lambda _run_root: {"attempts": [{"attempt_id": "x"}]})
    monkeypatch.setattr("tools.load_advice.whole_set_source", lambda *_given: None)
    monkeypatch.setattr("tools.load_advice.plan_source", lambda _run_root, **kwargs: asked.append([run.name[0] for run in kwargs["runs"]]) or (None, None))
    rows_of_run(tmp_path, root, "attempt", {}, _requirements_of(LIMIT), {}, {"state": "none", "file": F}, None)
    assert asked == [["b"]]


def test_why_is_asked_of_the_two_newest_runs_of_the_same_document_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A month of a tester is thirty runs, and each one asked costs a reading of its journal (measured: 6 s more for every ``status``): the person needs the reason of the last."""
    root = _run(tmp_path, "a", ["docs/a.md"])
    for name, docs, ago in (("b", ["docs/a.md"], 400), ("c", ["docs/a.md"], 300), ("d", ["docs/a.md"], 200), ("e", ["docs/other.md"], 100)):
        run = _run(tmp_path, name, docs)
        for file in ("run-manifest.json", "events.jsonl"):
            os.utime(run / file, (file_time := (root / "run-manifest.json").stat().st_mtime - ago, file_time))
    asked: list[list[str]] = []
    monkeypatch.setattr("tools.load_advice.derive_state", lambda _run_root: {"attempts": [{"attempt_id": "x"}]})
    monkeypatch.setattr("tools.load_advice.whole_set_source", lambda *_given: None)
    monkeypatch.setattr("tools.load_advice.plan_source", lambda _run_root, **kwargs: asked.append([run.name[0] for run in kwargs["runs"]]) or (None, None))
    rows_of_run(tmp_path, root, "attempt", {}, _requirements_of(LIMIT), {}, {"state": "none", "file": F}, None)
    assert asked == [["d", "c"]]


FEW = ("Кейсы по этому документу в Zephyr ещё не грузили. Сняли только лишние копии внутри набора — загрузите этот файл целиком: F.csv. "
       "Сняли повторы прежних кейсов — сначала скажите агенту «верни все кейсы»: они больше нигде не лежат.{} Потом грузите весь набор. Загруженное раньше он не заменяет.")


@pytest.mark.parametrize(("reasons", "after"), [(("дубль",), ""), (("дубль", "неверный"), " Снятые не как повторы после этого снимите снова: ТК-2 «b».")], ids=["a double", "and one wrong"])
def test_a_few_doubles_of_earlier_cases_are_returned_before_the_first_load(reasons: tuple[str, ...], after: str) -> None:
    """External review 27.12: 11 cases of 56 were taken out as repeats, less than half, and «load this file» left a requirement without a case in Zephyr."""
    cases = ["ТК-1 «a»", "ТК-2 «b»"][:len(reasons)]
    given = dict(zip(cases, reasons))
    for said in ({"taken_out": cases, "reasons": given}, {"taken_out": cases[:1], "reasons": given, "removed": given}):  # of this run's choice, and of one carried from an earlier run
        [row] = [row.text for row in load_advice(F, others=True, doubles=1, total=4, **said) if row.when == NEVER]
        assert row == FEW.format(after), row


def test_a_double_where_the_project_has_no_earlier_set_adds_nothing_to_the_row() -> None:
    """The most common person: a first run, one repeat inside the set taken out."""
    [row] = [row.text for row in load_advice(F, doubles=1, total=4, taken_out=["ТК-1 «a»"], reasons={"ТК-1 «a»": "дубль"}) if row.when == NEVER]
    assert row == FIRST, row


def test_a_few_doubles_are_asked_of_a_repeat_too() -> None:
    [row] = [row.text for row in load_advice(F, base=A, new=(N, 4), doubles=1, total=4, taken_out=["ТК-1 «a»"], reasons={"ТК-1 «a»": "дубль"}) if row.when == NEVER]
    assert row == FEW.format(""), row


def test_a_few_doubles_name_what_a_carried_choice_holds_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _run(tmp_path, "a", ["docs/a.md"])
    _run(tmp_path, "b", ["docs/a.md"])
    monkeypatch.setattr("tools.load_advice.derive_state", lambda _run_root: {"attempts": [{"attempt_id": "x"}]})
    monkeypatch.setattr("tools.load_advice.whole_set_source", lambda *_given: None)
    monkeypatch.setattr("tools.load_advice.plan_source", lambda _run_root, **_kwargs: (None, None))
    monkeypatch.setattr("tools.load_advice.held_out", lambda *_given: {"ТК-2 «b»": "неверный"})
    zephyr = {"state": "none", "file": F, "choice": {"state": "applied", "doubles": 1, "total": 4}}
    [row, *_] = [row.text for row in rows_of_run(tmp_path, root, "attempt", {}, _requirements_of(LIMIT), {}, zephyr, None) if row.when == NEVER]
    assert "снимите снова: ТК-2 «b»." in row, row
