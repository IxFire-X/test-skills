"""v0.11 В13: the answers of the human stand in a file beside the document, not in the document.  The round of questions knows the file, its lines are no numbers of requirements, a
forgotten one is said, cases written anew for it say why, and the file is offered only where the agent can append to it without leaving the project."""
from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tests.helpers_project import junction
from tests.helpers_run import api_with_capsys
from tests.test_c12_pause import DOC, STATUS_1, TEXT, TEXT_3, _mark, _scope
from tests.test_carry import LONG_PAGE, PAGE, TEXT_OF_PAGE, _accepted, _document, _follow, _found, _read, _requirement
from tools import carry, pause_text, run_pipeline, run_report, scope_pause
from tools.pause_text import answer_head
from tools.build_context import document_label_counts, numbering_view

ANSWERS = "docs/otvety.md"
ANSWER = "Ответ к FR-01 (docs/requirements.md, строка 3): статус ответа — 400.\n"
ASKED = [STATUS_1, TEXT_3]
VALUE = "Qw" + "erty" + "-9137x"
OFFER = f"Не хотите править документ — запишу ответы в {ANSWERS} рядом с ним, пакет прочитает их вместе с документом."
FORGOTTEN = f"Рядом с документом лежит {ANSWERS}, а в --docs его нет: ответы не учтены. Повторите тот же scan с --docs {ANSWERS} и --new-run."
LINKED = f"Рядом с документом лежит ссылка {ANSWERS}: пакет по ней не ходит, ответы из неё не учтены."


def _scan(project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], docs: tuple[str, ...] = (DOC,), files: dict[str, str] | None = None) -> tuple[int, dict]:
    (project / "docs").mkdir(parents=True, exist_ok=True)
    for path, text in {DOC: TEXT, **(files or {})}.items():
        (project / path).write_bytes(text.encode("utf-8"))
    payloads: list[dict] = []
    monkeypatch.setattr(run_pipeline, "_print", payloads.append)
    args = SimpleNamespace(project=str(project), module=None, target=None, docs=list(docs), profile="cases-only-v1", new_run=True, cases=None, pause=False, no_pause=False)
    code = run_pipeline.cmd_scan(args)
    monkeypatch.undo()
    capsys.readouterr()
    return code, payloads[-1]


def _run(project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], docs: tuple[str, ...] = (DOC,), files: dict[str, str] | None = None) -> Path:
    code, said = _scan(project, monkeypatch, capsys, docs, files)
    assert code == 0, said
    root = Path(said["run_root"])
    _mark(capsys, root, TEXT, ASKED)
    return root


def test_an_added_answers_file_goes_on_after_the_stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    first = _run(tmp_path, monkeypatch, capsys)
    assert _scope(first)["pending"] is True
    scope = _scope(_run(tmp_path, monkeypatch, capsys, (DOC, ANSWERS), {ANSWERS: ANSWER}))
    assert scope["pending"] is False and scope["round"] == first.name


def test_go_on_answers_for_the_run_with_the_answers_not_for_the_stop_before_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    first = _run(tmp_path, monkeypatch, capsys)
    assert run_pipeline._continue_result(tmp_path)["run_id"] == first.name
    second = _run(tmp_path, monkeypatch, capsys, (DOC, ANSWERS), {ANSWERS: ANSWER})
    said = run_pipeline._continue_result(tmp_path)
    assert said.get("run_id") == second.name, said


def test_an_unset_requirement_answered_in_the_file_does_not_stop_the_next_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """The document keeps «TBD», the answer lies beside it; another line of the document is edited: the run stops at the answered requirement no more and gives it its cases."""
    from tests import test_c12_pause as pause

    lines = TEXT.splitlines()
    text = "\n".join([*lines[:2], lines[2] + " Срок — TBD.", *lines[3:]]) + "\n"
    rows = pause._rows
    monkeypatch.setattr(pause, "_rows", lambda source: [{**row, **({"text": "Срок — 30 дней.", "provenance": [*row["provenance"], f"{ANSWERS}:1"]} if number == 0 else {})} for number, row in enumerate(rows(source))])
    keep = monkeypatch.undo
    monkeypatch.undo = lambda: None  # type: ignore[method-assign]  # the helper drops its own patch of the printer: this one stays
    code, said = _scan(tmp_path, monkeypatch, capsys, (DOC, ANSWERS), {DOC: text + "Новая строка.\n", ANSWERS: "Ответ к FR-01 (docs/requirements.md, строка 3): 30 дней.\n"})
    root = Path(said["run_root"])
    _mark(capsys, root, text, [])
    scope = _scope(root)
    keep()
    assert code == 0 and scope["pending"] is False and scope["reasons"] == [], scope
    written = (root / "requirements.md").read_text(encoding="utf-8")
    assert "В SREQ-0001 разметка вписала ответы из файла ответов." in written and "не теми словами" not in written, written


@pytest.mark.parametrize(("answer", "stops"), [("Срок — 30 дней.\n", True), ("Ответ к FR-01 (docs/requirements.md, строка 3): не знаю.\n", False), ("FR-01: 30 дней.\n", False)])
def test_an_answer_that_is_not_understood_stops_again_and_says_how_to_write_it(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], answer: str, stops: bool) -> None:
    """The run went on in silence and the requirement had no case, though the person had answered; «не знаю» is a decision and goes on as before."""
    from tests import test_c12_pause as pause

    lines = TEXT.splitlines()
    text = "\n".join([*lines[:2], lines[2] + " Срок — TBD.", *lines[3:]]) + "\n"
    rows = pause._rows
    keep = monkeypatch.undo
    monkeypatch.undo = lambda: None  # type: ignore[method-assign]  # as in the test above
    first = Path(_scan(tmp_path, monkeypatch, capsys, files={DOC: text})[1]["run_root"])
    _mark(capsys, first, text, [])
    assert _scope(first)["pending"] is True
    monkeypatch.setattr(pause, "_rows", lambda source: [{**row, **({"provenance": [*row["provenance"], f"{ANSWERS}:1"]} if number == 0 else {})} for number, row in enumerate(rows(source))])
    second = Path(_scan(tmp_path, monkeypatch, capsys, (DOC, ANSWERS), {DOC: text, ANSWERS: answer})[1]["run_root"])
    _mark(capsys, second, text, [])
    scope = _scope(second)
    keep()
    assert scope["pending"] is stops, scope
    if stops:
        [gap] = scope["fresh_gaps"]
        assert "docs/otvety.md (строка 1) не засчитан" in gap["missing"] and f"«{pause_text.answer_head(DOC, 3, lines[2] + ' Срок — TBD.')}…»" in gap["question"], gap


def test_a_stop_is_still_asked_beside_a_run_of_another_document(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    first = _run(tmp_path, monkeypatch, capsys)
    _run(tmp_path, monkeypatch, capsys, (DOC, "docs/second.md"), {"docs/second.md": "# Второй документ\n"})
    assert first.name in {row["run_id"] for row in run_pipeline._continue_result(tmp_path)["runs"]}


def test_another_added_document_stops_as_before(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _run(tmp_path, monkeypatch, capsys)
    assert _scope(_run(tmp_path, monkeypatch, capsys, (DOC, "docs/second.md"), {"docs/second.md": "# Второй документ\n"}))["pending"] is True


def test_its_lines_are_no_numbers(tmp_path: Path) -> None:
    answers = "".join(f"FR-{n:02d} (docs/r.md, строка {n}): 409.\n" for n in range(1, 9))
    documents = {"docs/r.md": "".join(f"FR-{n:02d}. Правило {n}.\n" for n in range(1, 11)), ANSWERS: answers, "docs/r.otvety.md": answers}
    assert list(document_label_counts(documents, tmp_path)) == ["docs/r.md"]
    assert "otvety" not in (numbering_view(documents, tmp_path) or "otvety")


def test_a_forgotten_one_is_said_by_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    said = _scan(tmp_path, monkeypatch, capsys, files={ANSWERS: ANSWER})[1]
    assert FORGOTTEN in said["warnings"]
    said = _scan(tmp_path, monkeypatch, capsys, (DOC, ANSWERS), {ANSWERS: ANSWER})[1]
    assert not any("otvety.md" in text for text in said.get("warnings", []))


def test_the_answers_of_another_document_are_not_offered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    # FR numbers of two documents often coincide: the answers to the one would fall on the requirements of the other
    files = {"docs/a.md": TEXT, "docs/b.md": TEXT, "docs/a.otvety.md": ANSWER}
    said = _scan(tmp_path, monkeypatch, capsys, ("docs/b.md",), files)[1]
    assert not any("otvety.md" in text for text in said.get("warnings", []))
    said = _scan(tmp_path, monkeypatch, capsys, ("docs/a.md",), files)[1]
    assert any("docs/a.otvety.md" in text for text in said["warnings"])


def test_a_password_in_it_stops_the_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, said = _scan(tmp_path, monkeypatch, capsys, (DOC, ANSWERS), {ANSWERS: ANSWER + f'password = "{VALUE}"\n'})
    text = json.dumps(said, ensure_ascii=False)
    assert code != 0 and "TASK_DOC_OUTSIDE_CONTEXT" in text and VALUE not in text


def test_the_pause_offers_the_answers_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _run(tmp_path, monkeypatch, capsys)
    code, out = api_with_capsys(capsys, ["prepare", "--run-root", str(root), "--stage", "scope"])
    result = out["result"]
    assert code == 0 and result["answers_file"] == ANSWERS and OFFER in result["pause_text"]
    assert result["pause_items"][0]["answer_head"] == "Ответ к FR-01 (docs/requirements.md, строка 3, «Телефон владельца — 10 цифр.»): "
    assert result["assumption_head"] == "Допущение (не ответ аналитика): "


def test_the_file_is_offered_beside_the_first_plain_document(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / DOC).write_text("x", encoding="utf-8")
    assert pause_text.answers_slot(tmp_path, [DOC]) == ANSWERS and pause_text.answers_slot(tmp_path, [ANSWERS, DOC]) == ANSWERS
    (tmp_path / ANSWERS).write_text("x", encoding="utf-8")
    assert pause_text.answers_slot(tmp_path, [DOC]) == ANSWERS
    assert pause_text.answers_slot(tmp_path, ["openspec/specs/a/spec.md"]) is None


@pytest.mark.parametrize("case", ["the name is a link", "the name is a dangling link", "the folder is a link"])
def test_no_answers_file_is_offered_over_a_link(tmp_path: Path, case: str) -> None:
    project, outside = tmp_path / "p", tmp_path / "outside"
    project.mkdir()
    outside.mkdir()
    if case == "the folder is a link":
        (outside / "requirements.md").write_text("x", encoding="utf-8")
        junction(project / "docs", outside)
    else:
        (project / "docs").mkdir()
        (project / DOC).write_text("x", encoding="utf-8")
        target = outside / "gone"
        target.mkdir()
        junction(project / ANSWERS, target)
        if "dangling" in case:
            target.rmdir()
    before = sorted(outside.iterdir())
    assert pause_text.answers_slot(project, [DOC]) == "" and sorted(outside.iterdir()) == before


def test_a_linked_one_is_named_and_not_followed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project, outside = tmp_path / "p", tmp_path / "outside"
    (project / "docs").mkdir(parents=True)
    outside.mkdir()
    junction(project / ANSWERS, outside)
    followed, real = [], os.stat

    def stat(path, *args, **kwargs):
        if str(path).replace("\\", "/").endswith(ANSWERS) and kwargs.get("follow_symlinks", True):
            followed.append(str(path))
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", stat)
    said = _scan(project, monkeypatch, capsys)[1]
    assert LINKED in said["warnings"] and followed == []


def test_cases_written_anew_for_the_answers_say_so(tmp_path: Path) -> None:
    source = {"documents": [{"path": DOC, "rest": "a"}]}
    added = {"documents": [*source["documents"], {"path": ANSWERS, "rest": "b"}]}
    changed = {"documents": [{"path": DOC, "rest": "a"}, {"path": ANSWERS, "rest": "c"}]}
    for blocks, before in ((added, source), (changed, added)):
        refused = carry._outside_differs(before, blocks, 27)
        assert refused.code == "ANSWERS_CHANGED"
        assert carry.say(refused) == "изменён файл ответов: все кейсы пишутся заново (в прошлом наборе их 27); CSV того прогона остаётся на месте"
    other = {"documents": [*source["documents"], {"path": "docs/second.md", "rest": "b"}]}
    assert carry._outside_differs(source, other).code == "DOCS_SET"


def test_a_run_with_the_answers_says_how_many_cases_are_written_anew(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _accepted(tmp_path, monkeypatch)
    run_root = _follow(source, reuse_marker=False)["run_root"]
    monkeypatch.setattr(carry, "run_documents", lambda *_run: {PAGE: "Оплата.\nВозврат.\n".encode(), ANSWERS: ANSWER.encode()})
    assert _found(source, run_root)["reason"].count("изменён файл ответов: все кейсы пишутся заново (в прошлом наборе их 2); CSV того прогона остаётся на месте") == 1
    rows, blocks = _read(TEXT_OF_PAGE)
    added = {**blocks, "documents": [*blocks["documents"], {"path": ANSWERS, "rest": "x", "order": []}]}
    chosen = carry.carry_choice({**_document(["", "", ""], [(1,), (2,), (3,)]), "source_requirements": rows}, blocks, rows, added)
    assert chosen["carried"] == [] and "(в прошлом наборе их 3)" in chosen["reason"]


TOLD = "Поиск по фамилии, не больше 20 строк."
SAID = "Ответ к FR-2: не больше 20 строк.\n"


def _answered(text: str = TEXT_OF_PAGE, told: str = TOLD, said: str = SAID, item: int = 1) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The markup of the page where the marking wrote the answer of the file into a requirement: its own words, the line of the file as a second place."""
    rows, _blocks = _read(text)
    rows[item] = {**rows[item], "text": told, "provenance": [*rows[item]["provenance"], f"{ANSWERS}:1 — ответ"]}
    return rows, carry.requirement_blocks(rows, {PAGE: text.encode("utf-8"), ANSWERS: said.encode("utf-8")})


def _chosen_again(*read: Any, **more: Any) -> dict[str, Any]:
    rows, blocks = _answered()
    source = {**_document(["", "", ""], [(1,), (2,), (3,)]), "source_requirements": rows}
    return carry.carry_choice(source, blocks, *(read or _answered()), **more)


def test_an_answered_requirement_worded_anew_is_the_same_one() -> None:
    """Live run 84 (27.12): two edited lines of a document, and the three answers of the file counted as changes too, so that all 58 cases were written anew."""
    edited = TEXT_OF_PAGE.replace("Список по 5", "Список по 7")
    chosen = _chosen_again(*_answered(edited, told="FR-2: поиск фамилии, строк — не больше 20."))
    assert (chosen["affected"], chosen["changed"], chosen["answered"]) == (["SREQ-0003"], ["SREQ-0003"], ["SREQ-0002"])
    assert [case for group in chosen["carried"] for case in group["case_ids"]] == ["TC-1", "TC-2"]


@pytest.mark.parametrize("read", [
    {"text": TEXT_OF_PAGE.replace("по фамилии", "по имени"), "told": "Поиск по имени, не больше 20 строк."},
    {"said": "Ответ к FR-2: не больше 20 строк на странице.\n"},
    {"told": "Поиск по фамилии, не больше 25 строк."},
    {"told": "Поиск по фамилии."},
    {"told": "Поиск по фамилии, не больше 20 строк, пробелы запрещены."},
], ids=["the-line-of-the-document", "the-answer", "another-number-in-the-record", "the-answer-left-out", "a-part-the-earlier-record-left-out"])
def test_an_answered_requirement_is_changed_where_its_ground_is_or_a_doubt_stands(read: dict[str, str]) -> None:
    assert "SREQ-0002" in _chosen_again(*_answered(**read))["changed"]


@pytest.mark.parametrize(("was", "now"), [
    ("Не больше 20 строк, пробелы запрещены.", "Не меньше 20 строк, пробелы разрешены."), ("Поиск: 5 попыток за 10 минут.", "Поиск: 10 попыток за 5 минут."),
    ("Поиск без имени: отказ HTTP-404.", "Поиск без имени: отказ HTTP-409."), ("Поиск: до 20 строк.", "Поиск: от 20 строк."), ("Поиск: ответ за 30 мин.", "Поиск: ответ за 30 сек."),
    ("Поиск не больше 20 строк, пробелы разрешены.", "Поиск не больше 20 строк, пробелы не разрешены."), ("Поиск: пробелы не разрешены.", "Поиск: пробелы разрешены."),
    ("Поиск по имени и почте.", "Поиск по имени или почте."), ("Администратор видит всё, пользователь своё.", "Пользователь видит всё, администратор своё."),
    ("Заказ можно отменить.", "Заказ можно отметить."), ("Ожидание < 10 секунд.", "Ожидание >= 10 секунд."), ("Сдвиг курса -1 за шаг.", "Сдвиг курса 1 за шаг."),
    ("Администратор видит всё, а пользователь только своё.", "Пользователь видит всё, администратор видит своё."),
    ("Статус = 200.", "Статус != 200."), ("Сдвиг +1 за шаг.", "Сдвиг 1 за шаг."), ("Скидка 10% на заказ.", "Скидка 10 на заказ."), ("Погрешность ±2 секунды.", "Погрешность 2 секунды."),
], ids=["another-sense", "the-numbers-changed-places", "a-number-beside-letters", "a-short-word", "a-unit", "one-more-denial", "a-denial-less", "and-or", "the-same-words-in-another-order",
        "a-word-that-begins-alike", "a-comparison-sign", "a-minus", "roles-swapped-and-a-word-said-twice", "not-equal", "a-plus", "a-percent", "plus-minus"])
def test_two_records_that_say_different_things_are_two_requirements(was: str, now: str) -> None:
    """Found by k1 (27.12): one of the two markings is wrong, and the package cannot tell which."""
    assert carry.answered_again(*_answered(told=was), *_answered(told=now)) == {} and carry.answered_again(*_answered(told=was), *_answered(told=was)) == {"SREQ-0002": "SREQ-0002"}


@pytest.mark.parametrize(("was", "now"), [
    ("Поиск по фамилии, не больше 20 строк.", "FR-2: поиск фамилии, строк — не больше 20."), ("Ответ: поиск идёт по фамилиям.", "Ответ: поиск идёт по фамилии."),
    ("Заказ можно отменить.", "Заказ можно отменять."), ("Система возвращает ошибку 404.", "Система возвращала ошибку 404."),
    ("Пользователь удаляет запись.", "Пользователи удаляют записи."), ("Отчёт за 1-5 дней, код HTTP-404.", "Отчёт — за 1-5 дней; код HTTP-404."),
    ("Ожидание < 10 секунд.", "Ожидание: < 10 секунд."), ("Сдвиг курса -1 за шаг.", "Сдвиг курса: -1 за шаг."), ("Пауза - 5 секунд.", "Пауза 5 секунд."),
    ("**Не** больше 20 строк!", "Не больше 20 строк."), ("Скидка 10% на заказ.", "Заказ: скидка 10%."),
], ids=["words-moved", "another-ending", "another-aspect", "another-tense", "the-plural", "punctuation", "the-sign-kept", "the-minus-kept", "a-dash-that-is-no-minus", "bold-and-an-exclamation", "the-percent-kept"])
def test_two_wordings_of_one_answer_are_one_requirement(was: str, now: str) -> None:
    assert carry.answered_again(*_answered(told=was), *_answered(told=now)) == {"SREQ-0002": "SREQ-0002"}


def test_a_line_that_was_two_requirements_and_is_one_now_is_not_told() -> None:
    """Found by k1 (27.12): the line itself and the line with its answer became one requirement, and the case of the line was sent to the archive though the line stood in the document."""
    rows, blocks = _answered()
    line = {"source_requirement_id": "SREQ-0004", "text": "FR-2. Поиск по фамилии.", "provenance": rows[1]["provenance"][:1]}
    twice = carry.requirement_blocks([*rows, line], {PAGE: TEXT_OF_PAGE.encode("utf-8"), ANSWERS: SAID.encode("utf-8")})
    assert carry.answered_again([*rows, line], twice, rows, blocks) == {} == carry.answered_again(rows, blocks, [*rows, line], twice)


def test_two_requirements_on_the_same_places_are_not_told_apart() -> None:
    rows, blocks = _answered()
    twice = {**blocks, "requirements": [*blocks["requirements"], {**blocks["requirements"][1], "source_requirement_id": "SREQ-0004"}]}
    assert carry.answered_again(rows, blocks, [*rows, {**rows[1], "source_requirement_id": "SREQ-0004"}], twice) == {}


@pytest.mark.parametrize("added", ["Ответ к FR-3: сообщение «Пусто».\n", "FR-3: сообщение «Пусто».\n", "\nОтвет к FR-3: не знаю.\n"], ids=["by-the-head", "by-the-number", "not-known"])
def test_an_answer_no_requirement_is_taken_from_changes_its_own_one_and_not_the_one_above(added: str) -> None:
    assert _chosen_again(*_answered(said=SAID + added))["affected"] == ["SREQ-0003"]


def _copied_file(second: str, third: str = "") -> str:
    """The file of questions copied, with what the analyst wrote into its ready lines; the last block is left empty."""
    blocks = [line for number, at, said in ((2, 11, second), (3, 13, third), (1, 7, ""))
              for line in (f"### FR-{number} — {PAGE}, строка {at}", "- Что неясно: не сказано.", "  - Вопрос: что должно быть?", f"  - {answer_head(PAGE, at, TEXT_OF_PAGE.splitlines()[at - 1])}{said}", "")]
    return "\n".join(["# Вопросы аналитику", "", "## Главные вопросы — по требованиям FR-2, FR-3, FR-1", "", *blocks, "## Неясности в требованиях", "",
                      f"- Требование и источник: FR-2 ({PAGE}:11)", "  - Что неясно: не сказано.", "  - Вопрос: что должно быть?"])


@pytest.mark.parametrize(("third", "affected"), [("сообщение «Пусто».", ["SREQ-0003"]), ("не знаю", ["SREQ-0003"]), ("", [])], ids=["answered", "not known", "nothing added"])
def test_an_answer_added_in_the_same_copied_file_writes_anew_only_its_own_requirement(third: str, affected: list[str]) -> None:
    rows, _blocks = _read(TEXT_OF_PAGE)
    rows[1] = {**rows[1], "text": TOLD, "provenance": [*rows[1]["provenance"], f"{ANSWERS}:8 — ответ"]}
    first, second = (carry.requirement_blocks(rows, {PAGE: TEXT_OF_PAGE.encode("utf-8"), ANSWERS: _copied_file("не больше 20 строк.", said).encode("utf-8")}) for said in ("", third))
    source = {**_document(["", "", ""], [(1,), (2,), (3,)]), "source_requirements": rows}
    chosen = carry.carry_choice(source, first, rows, second)
    assert chosen["affected"] == affected, chosen


def test_an_answer_of_no_one_requirement_added_carries_nothing() -> None:
    chosen = _chosen_again(*_answered(said=SAID + "\nСообщение о пустом списке: «Пусто».\n"))
    assert chosen["carried"] == [] and "изменён файл ответов" in chosen["reason"]


def test_a_line_that_goes_on_an_answer_is_a_part_of_it() -> None:
    assert _chosen_again(*_answered(said=SAID + "Пробелы вокруг фамилии отбрасываются.\n"))["affected"] == ["SREQ-0002"]


def test_a_receipt_of_before_divides_the_file_of_answers_as_it_did() -> None:
    """A run of an earlier version stops and goes on: its receipt is read by the division it was written with."""
    rows, _blocks = _answered()
    said = SAID + "Ответ к FR-3: сообщение «Пусто».\n"
    former = [carry.requirement_blocks(rows, {PAGE: TEXT_OF_PAGE.encode("utf-8"), ANSWERS: text.encode("utf-8")}, former=True)["requirements"] for text in (SAID, said)]
    assert [first["blocks"] == second["blocks"] for first, second in zip(*former)] == [True, False, True]


@pytest.mark.parametrize(("retold", "said"), [
    (None, "кейсы только тех требований, где появился ответ"), ({"verbatim": 1, "total": 4}, "через файл ответов otvety.md — столько же"),
], ids=["a-document-taken-word-for-word", "a-retold-document"])
def test_the_price_of_an_answer_is_said_as_it_is(retold: dict[str, int] | None, said: str) -> None:
    assert said in run_report.answer_price(retold)


def test_a_receipt_of_before_counts_an_answered_requirement_as_changed() -> None:
    chosen = _chosen_again(*_answered(told="Не больше 20 строк по фамилии."), answers_told=False)
    assert "SREQ-0002" in chosen["changed"] and "answered" not in chosen


def test_the_instructions_name_the_file_and_the_write() -> None:
    skill = Path("skills/orchestrate/SKILL.md").read_text(encoding="utf-8")
    assert "the answers file `otvety.md` / `<name>.otvety.md` next to a document of the run, at the path the package names, lines appended" in skill
    step = skill.split("2. **Pause.**", 1)[1].split("3. **Plan**", 1)[0]
    assert "`answers_file`" in step and "`answer_head`" in step and "never a password or a token" in step
    assert "your own guess after `assumption_head`" in step
    role = Path("skills/context-marker/SKILL.md").read_text(encoding="utf-8")
    assert "Файл ответов — не список требований: каждый ответ впиши в текст названного требования, строку файла — вторым местом." in role


@pytest.mark.parametrize(("lies", "right"), [("docs/Otvety.md", ANSWERS), ("docs/otvety.md.txt", ANSWERS), ("docs/ответы.md", ANSWERS),
                                             ("docs/requirements.otvety.md.txt", "docs/requirements.otvety.md")],
                         ids=["a capital letter", "a hidden txt", "in Russian", "named after the document"])
def test_a_misnamed_answers_file_is_told_its_right_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], lies: str, right: str) -> None:
    code, said = _scan(tmp_path, monkeypatch, capsys, files={lies: ANSWER})
    hint = f"Рядом с документом лежит {lies} — ответы из него не учтены: пакет читает файл ответов только под именем {right}. Переименуйте его и повторите тот же scan с --docs {right} и --new-run."
    assert code == 0 and hint in said["warnings"], said.get("warnings")


def test_other_files_beside_the_document_say_nothing_as_before(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    others = {"docs/notes.txt": ANSWER, "docs/otvety_old.md": ANSWER, "docs/otvety.docx": ANSWER, "docs/other.otvety.md.txt": ANSWER}
    code, said = _scan(tmp_path, monkeypatch, capsys, files=others)
    assert code == 0 and not [line for line in said.get("warnings", []) if "ответ" in line.lower()], said.get("warnings")


def test_beside_the_rightly_named_file_the_old_copy_says_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, said = _scan(tmp_path, monkeypatch, capsys, files={ANSWERS: ANSWER, "docs/otvety.md.txt": ANSWER})
    assert code == 0 and FORGOTTEN in said["warnings"] and not [line for line in said["warnings"] if "только под именем" in line], said["warnings"]


# ---- the first file of answers is no other document (order of 27.12) ------------------------------------------------------------------------

def _first_answers(said: str = SAID, was: str = LONG_PAGE, now: str = LONG_PAGE, item: int = 1, more: dict[str, str] | None = None,
                   extra: str | None = None) -> dict[str, Any]:
    """What a run of the page *now* with its first file of answers — *said*, its line 1 said of requirement *item* — carries from the run of *was* without one, a case a requirement.
    *extra*: a last line of both pages with no number, the requirement the answer is of."""
    pages = [text + (f"\n{extra}\n" if extra else "") for text in (was, now)]
    read = [_read(text)[0] for text in pages]
    if extra:
        read = [[*rows, _requirement(len(rows) + 1, extra, f"{PAGE}:{len(text.splitlines())} — x")] for rows, text in zip(read, pages)]
        item = len(read[1]) - 1
    before, rows = read
    rows[item] = {**rows[item], "text": f"{rows[item]['text']} Ответ: не больше 20 строк.", "provenance": [*rows[item]["provenance"], f"{ANSWERS}:1 — ответ"]}
    documents = {PAGE: pages[1].encode("utf-8"), ANSWERS: said.encode("utf-8"), **{path: words.encode("utf-8") for path, words in (more or {}).items()}}
    source = {**_document([""] * len(before), [(number,) for number in range(1, len(before) + 1)]), "source_requirements": before}
    blocks = carry.requirement_blocks(before, {PAGE: pages[0].encode("utf-8")})
    return carry.carry_choice(source, blocks, rows, carry.requirement_blocks(rows, documents), pages=lambda: (rows, documents, None))


def test_the_first_file_of_answers_writes_anew_only_what_it_answers() -> None:
    assert _first_answers()["affected"] == ["SREQ-0002"]


def test_a_line_of_the_answers_no_requirement_is_recognised_in_writes_all_anew_and_is_named() -> None:
    chosen = _first_answers(said=SAID + "\nСообщение о пустом списке: «Пусто».\n")
    assert chosen["carried"] == [] and chosen["code"] == "ANSWERS_CHANGED" and f"Строка 3 файла {ANSWERS} не отнесена ни к одному требованию" in chosen["reason"], chosen["reason"]


def test_the_file_of_answers_and_an_edit_of_the_document_write_anew_what_each_touches() -> None:
    assert _first_answers(now=LONG_PAGE.replace("Список по 5", "Список по 7"))["affected"] == ["SREQ-0002", "SREQ-0003"]


def test_a_second_document_beside_the_file_of_answers_is_another_set() -> None:
    chosen = _first_answers(more={"docs/second.md": "# Второй\n"})
    assert chosen["carried"] == [] and chosen["code"] == "DOCS_SET"


def test_a_requirement_that_names_an_answered_one_by_its_number_is_written_anew_too() -> None:
    page = LONG_PAGE.replace("Список по 5.", "Список по правилам FR-2.")
    chosen = _first_answers(was=page, now=page)
    assert (chosen["affected"], chosen["referring"]) == (["SREQ-0002", "SREQ-0003"], ["SREQ-0003"])


def test_an_answer_said_by_the_line_of_the_document_is_recognised_without_a_number() -> None:
    plain = "Пароль не короче 8 знаков."
    number = len((LONG_PAGE + f"\n{plain}\n").splitlines())
    chosen = _first_answers(said=f"Ответ ({PAGE}, строка {number}, «{plain[:-1]}»): заглавные не нужны.\n", extra=plain)
    assert chosen["affected"] == [f"SREQ-{len(_read(LONG_PAGE)[0]) + 1:04}"], chosen


@pytest.mark.parametrize("above, below", [
    ("Коллеги, отвечаю на вопросы.\n\n", ""),
    ("", "\nИванов, 27.12.2026\n"),
    ("Сколько строк на странице?\n", ""),
    ("## Поиск\n\n", ""),
], ids=["a greeting above the answers", "a signature with a date under them", "the question repeated above its answer", "a heading of its own"])
def test_a_greeting_a_signature_and_a_repeated_question_are_no_answers(above: str, below: str) -> None:
    said = _first_answers(above + "Ответ к FR-3: в списке не больше 20.\n" + below)
    assert not said.get("reason") and said["carried"], said


@pytest.mark.parametrize(("below", "signature"), [
    ("С уважением, Анна Смирнова, аналитик, 27.12.2026", 1),
    ("С уважением,\nАнна Смирнова", 2),
    ("С уважением\nАнна Смирнова, старший аналитик\n27.12.2026", 3),
    ("Анна Смирнова, аналитик, 27.12.2026", 1),
    ("Анна Смирнова, 27 декабря 2026", 1),
    ("Спасибо!\nАнна Смирнова, 2026-12-27", 2),
    ("С уважением, Анна.\nA05: 90 дней.", 1),
    ("С уважением, Анна.\nВезде код 400.", 1),
    ("С уважением, по A05: 90 дней.", 0),
    ("Релиз, бета, 15.01.2027\nA05: 90 дней.", 0),
    ("Анна Смирнова одобряет до 27.12.2026", 0),
    ("С уважением к читателю показываем ошибку", 0),
], ids=["regards, a post and a date", "the name on the next line", "the post and the date below", "no regards", "a month in words", "thanks and another date", "an answer below", "a rule below",
        "an answer in the same line", "a rule with a date", "a sentence with a name", "a rule about regard"])
def test_a_signature_is_no_part_of_the_answer_above_it(below: str, signature: int) -> None:
    """Live run r51 (28.12): «A04 — „…статья не меняется. С уважением, Анна Смирнова, аналитик, 27.12.2026“», and a new date would have been a new answer."""
    lines = ("A01: ошибка 422.\nA04: статья не меняется.\n" + below).split("\n")
    assert scope_pause.no_answers(lines) == set(range(3, 3 + signature))


@pytest.mark.parametrize("line", [
    "Ответ: 90 дней.",
    "Везде при ошибке отвечать кодом 400.",
    "Коллеги, везде отвечаем кодом 400.",
    "Весной, 1.05",
    "Ответ: может быть, 90 дней?",
    "За день.",
    "## Везде код 400",
], ids=["an answer without a number", "a common rule", "a rule after a greeting", "no signature without a year", "an answer that doubts", "words a greeting also has", "a heading with a value"])
def test_a_line_that_may_say_something_of_a_requirement_stops_the_carry_and_is_named(line: str) -> None:
    said = _first_answers("Ответ к FR-3: в списке не больше 20.\n\n" + line + "\n")
    assert said["carried"] == [] and "Строка 3 файла docs/otvety.md" in said["reason"], said


# ---- the same file of answers at the next run --------------------------------------------------------------------------------------------------

GREETING, QUESTION = "Коллеги, отвечаю на вопросы.\n\n", "Сколько строк на странице?\n"
ANSWERED, SIGNED = "Ответ к FR-3: в списке не больше 20.\n", "\nИванов И. И., 27.12.2026\n"
FIRST_FILE = GREETING + QUESTION + ANSWERED + SIGNED
UNTOLD = "\nВезде при ошибке отвечать кодом 400.\n"


def _next_run(second: str, first: str = FIRST_FILE, old: bool = False) -> dict[str, Any]:
    """What a run of the page with the file of answers *second* carries from the run of the same page with *first*, a case a requirement; *old*: a receipt of before, the rest alone."""
    rows = _read(LONG_PAGE)[0]
    reads = [{PAGE: LONG_PAGE.encode("utf-8"), ANSWERS: said.encode("utf-8")} for said in (first, second)]
    before, after = (carry.requirement_blocks(rows, documents) for documents in reads)
    if old:
        before = {**before, "documents": [{key: value for key, value in row.items() if key not in ("said", "asked")} for row in before["documents"]]}
    source = {**_document([""] * len(rows), [(number,) for number in range(1, len(rows) + 1)]), "source_requirements": rows}
    return carry.carry_choice(source, before, rows, after, pages=lambda: (rows, reads[1], None))


@pytest.mark.parametrize("second", [
    FIRST_FILE.replace("27.12", "28.12"),
    FIRST_FILE + "Петров, 28.12.2026\n",
    FIRST_FILE.replace(GREETING, "Добрый день!\n\n"),
], ids=["another date under the name", "a second signature below the first", "another greeting"])
def test_lines_that_answer_nothing_may_change_from_run_to_run(second: str) -> None:
    said = _next_run(second)
    assert not said.get("reason") and said["carried"] and said["affected"] == [], said


def test_a_heading_put_over_an_answer_writes_anew_only_the_requirement_under_it() -> None:
    assert _next_run(FIRST_FILE.replace(GREETING, "## Поиск\n\n"))["affected"] == ["SREQ-0003"]


def test_an_answer_put_in_with_its_question_and_a_new_date_writes_anew_only_its_requirement() -> None:
    second = FIRST_FILE.replace(SIGNED, "\nКто видит список?\nОтвет к FR-2: только администратор.\n" + SIGNED.replace("27.12", "28.12"))
    said = _next_run(second)
    assert said["affected"] == ["SREQ-0002"], said


def test_an_answer_moved_to_another_requirement_writes_both_anew() -> None:
    assert _next_run(FIRST_FILE.replace("FR-3:", "FR-2:"))["affected"] == ["SREQ-0002", "SREQ-0003"]


@pytest.mark.parametrize("first, second", [
    (FIRST_FILE, FIRST_FILE + UNTOLD),
    (FIRST_FILE + UNTOLD, FIRST_FILE.replace("27.12", "28.12")),
    (FIRST_FILE + UNTOLD, FIRST_FILE + UNTOLD.replace("400", "404")),
    (FIRST_FILE, FIRST_FILE.replace("Сколько строк на странице?", "Сколько строк в выгрузке?")),
    (FIRST_FILE, FIRST_FILE.replace(QUESTION, "")),
], ids=["an unread line came", "it left", "it changed", "the question above an answer worded anew", "the question gone"])
def test_a_line_that_may_change_what_an_answer_says_stops_the_carry(first: str, second: str) -> None:
    said = _next_run(second, first)
    assert said["carried"] == [] and said["code"] == "ANSWERS_CHANGED", said
    assert (f"строка 8 файла {ANSWERS}" in said["reason"].casefold()) == ("Везде" in second), said["reason"]


def test_a_receipt_of_before_compares_the_whole_rest_as_it_did() -> None:
    assert _next_run(FIRST_FILE, old=True)["affected"] == []
    assert _next_run(FIRST_FILE.replace("27.12", "28.12"), old=True)["carried"] == []


RELEASE = "\nРелиз, 15.01.2027\n\n"  # a word with a date among the answers is a rule, not a name


@pytest.mark.parametrize("second", [FIRST_FILE.replace(SIGNED, RELEASE.replace("15", "20") + SIGNED), FIRST_FILE], ids=["its date changed", "it left"])
def test_a_word_with_a_date_among_the_answers_is_no_signature(second: str) -> None:
    said = _next_run(second, FIRST_FILE.replace(SIGNED, RELEASE + SIGNED))
    assert said["carried"] == [] and said["code"] == "ANSWERS_CHANGED", said


@pytest.mark.parametrize("below", ["\nИванов, 28.12.2026\n", "\nИванов, 28.12.2026\nСпасибо!\n"], ids=["signed again", "and thanks"])
def test_a_surname_alone_is_a_signature_where_the_file_ends_with_it(below: str) -> None:
    first = FIRST_FILE.replace(SIGNED, "\nИванов, 27.12.2026\n")
    said = _next_run(first + "\nОтвет к FR-2: только администратор.\n" + below, first)
    assert said["affected"] == ["SREQ-0002"], said
