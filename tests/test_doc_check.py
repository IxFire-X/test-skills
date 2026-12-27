"""v0.11 В18, step 1: «проверь документ» — the marking of a check of a document becomes a page of contradictions, of what cannot be checked and of the other
questions, and the next generation takes that marking without a call of a model."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tests.helpers_run import durable_status, marker_answer, stage_call, write_slot
from tests.test_check_page import _data
from tests.test_check_run import DOC, _command, _project, _scan
from tools import carry, model_inputs, pult, run_pipeline
from tools.carry import reason_for

SPEC = """# Заказы

R-1. Пустой заказ не создаётся.
R-2. Ответ на пустой заказ — понятная ошибка.
R-3. На странице 5 заказов.
R-4. На странице 10 заказов.
R-5. Скидка требует уточнения.
R-6. Заказ сохраняется быстро.
"""
CONTRADICTION = "SREQ-0003 вопрос (docs/spec.md:5) — противоречит SREQ-0004 — какое число верно?"
GAP = "R-6 сценарий (docs/spec.md:8) — нет порога времени — нечем проверить скорость — за сколько секунд сохраняется заказ?"
QUESTION = "SREQ-0002 вопрос текст (docs/spec.md:4) — не сказано, какой текст ошибки — какой текст ошибки вернуть?"
PAIR = "SREQ-0001: пустой заказ — по документу: не создаётся; по коду: создаётся (почему: нет проверки; src/sample.py:1)"
WARNINGS = (CONTRADICTION, GAP, QUESTION, PAIR)
NUMBERS = "противоречий 1, нечем проверить 2, других вопросов 1."
STAGE = "context-marker:baseline"


def _requirements(root: Path, lines: range, added: dict[int, str]) -> list[dict]:
    text = (root.parents[1] / "docs" / "spec.md").read_bytes()
    digest, rows = "sha256:" + hashlib.sha256(text).hexdigest(), text.decode("utf-8").splitlines()
    return [{"source_requirement_id": f"SREQ-{line - 2:04}", "display_order": line - 2, "text": rows[line - 1] + added.get(line, ""), "digest": digest, "provenance": [f"docs/spec.md:{line}"]}
            for line in lines]


def _marked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], warnings: tuple[str, ...] = WARNINGS, spec: str = SPEC,
            lines: range = range(3, 9), added: dict[int, str] | None = None) -> Path:
    root = _scan(_project(tmp_path, spec=spec), monkeypatch, *DOC)
    assert stage_call(capsys, "prepare", root, STAGE)[0] == 0
    write_slot(root, STAGE, marker_answer(["src — наблюдение"], list(warnings), requirements=_requirements(root, lines, added or {})))
    code, told = stage_call(capsys, "submit", root, STAGE)
    assert code == 0, told
    return root


def _finished(root: Path, capsys: pytest.CaptureFixture[str]) -> tuple[str, dict]:
    code, done = _command(capsys, "finish", root)
    assert code == 0, done
    return done["human_summary"], _data((root / "check.html").read_bytes())


def test_finish_of_a_check_of_a_document_names_the_file_of_answers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, done = _command(capsys, "finish", _marked(tmp_path, monkeypatch, capsys))
    assert code == 0 and done["answers_file"] == "docs/otvety.md", done


def test_a_difference_with_the_code_is_not_called_no_question(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    said, page = _finished(_marked(tmp_path, monkeypatch, capsys, warnings=(PAIR,), spec=SPEC.replace("требует уточнения", "не больше 10 %")), capsys)
    assert page["summary"] == "Противоречий 0, нечем проверить 0, других вопросов 0." and "Вопросов не нашлось" not in said and "эти места на странице сверху" in said, said


def _items(page: dict) -> dict[str, list[dict]]:
    return {group["title"]: group.get("items", []) for group in page["groups"]}


def test_the_page_puts_contradictions_first_and_names_both_requirements(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _said, page = _finished(_marked(tmp_path, monkeypatch, capsys, added={5: " (требует уточнения)", 6: " (требует уточнения)"}), capsys)
    assert page["title"] == "Проверка документа"
    assert [group["title"] for group in page["groups"]] == ["Код делает не так, как в документе", "Противоречия", "Нечем проверить", "Остальные вопросы"]
    found = _items(page)
    (both,) = found["Противоречия"]
    assert both["label"] == "R-3 (строка 5) и R-4 (строка 6)" and [quote.startswith(("На странице 5", "На странице 10")) for quote in both["quotes"]] == [True, True], both
    assert [row["label"] for row in found["Нечем проверить"]] == ["R-5 (строка 7)", "R-6 (строка 8)"] and [row["label"] for row in found["Остальные вопросы"]] == ["R-2 (строка 4)"]
    assert "какой текст ошибки вернуть?" in found["Остальные вопросы"][0]["text"] and "SREQ-" not in json.dumps(page, ensure_ascii=False)
    assert "по коду: создаётся" in page["groups"][0]["text"] and "прогон не останавливается" not in page["groups"][0]["text"]


def test_a_document_without_numbers_is_cited_by_its_lines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    plain = "".join(line.partition(". ")[2] if line.startswith("R-") else line for line in SPEC.splitlines(keepends=True))
    _said, page = _finished(_marked(tmp_path, monkeypatch, capsys, spec=plain), capsys)
    (both,) = _items(page)["Противоречия"]
    assert both["label"] == "строка 5 и строка 6" and both["text"] == "противоречит (стр. 6) — какое число верно?", both


def test_a_contradiction_asked_from_both_sides_is_one_item(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    back = "SREQ-0004 вопрос (docs/spec.md:6) — противоречит SREQ-0003 — сколько заказов на странице?"
    said, page = _finished(_marked(tmp_path, monkeypatch, capsys, warnings=(CONTRADICTION, back)), capsys)
    assert [row["label"] for row in _items(page)["Противоречия"]] == ["R-3 (строка 5) и R-4 (строка 6)"] and "противоречий 1" in said, (said, page)


@pytest.mark.parametrize("one, two", [("противоречит SREQ-0004 в числе заказов — 5 или 10?", "противоречит SREQ-0004 в сроке хранения — год или месяц?"),
                                      ("противоречит пункту 4 — какое число верно?", "противоречит приложению А — какой срок верен?")], ids=["the same pair", "no number of ours"])
def test_two_contradictions_of_one_requirement_are_two(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], one: str, two: str) -> None:
    said, page = _finished(_marked(tmp_path, monkeypatch, capsys, warnings=tuple(f"SREQ-0003 вопрос (docs/spec.md:5) — {text}" for text in (one, two))), capsys)
    assert len(_items(page)["Противоречия"]) == 2 and "противоречий 2" in said, (said, page)


def test_a_contradiction_asked_from_both_sides_keeps_the_words_of_both(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    back = "SREQ-0004 вопрос (docs/spec.md:6) — противоречит SREQ-0003 — сколько заказов на странице?"
    _said, page = _finished(_marked(tmp_path, monkeypatch, capsys, warnings=(CONTRADICTION, back)), capsys)
    [row] = _items(page)["Противоречия"]
    assert "какое число верно?" in row["text"] and "сколько заказов на странице?" in row["text"], row


def test_a_gap_beside_a_question_of_the_same_requirement_is_shown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    gap = "SREQ-0002 ошибка (docs/spec.md:4) — нет текста отказа — проверка отказа — какой текст показать?"
    said, page = _finished(_marked(tmp_path, monkeypatch, capsys, warnings=(QUESTION, gap)), capsys)
    assert any("какой текст показать?" in row["text"] for row in _items(page)["Нечем проверить"]) and "других вопросов 1" in said, (said, page)


def test_a_gap_of_an_unclear_requirement_stands_in_place_of_the_common_question(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    gap = "SREQ-0005 скидка (docs/spec.md:7) — нет размера скидки — проверка суммы — какая скидка?"
    _said, page = _finished(_marked(tmp_path, monkeypatch, capsys, warnings=(gap,)), capsys)
    assert ["какая скидка?" in row["text"] for row in _items(page)["Нечем проверить"]] == [True], page


def test_a_note_of_no_known_form_is_shown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    said, page = _finished(_marked(tmp_path, monkeypatch, capsys, warnings=("SREQ-0001 заметка — пустой заказ описан дважды — проверьте документ", "SREQ-0002 архив — не сказано о сроке — что делать с архивом?")), capsys)
    groups = _items(page)
    assert "описан дважды" in groups["Прочие пометки модели"][0]["text"] and "архивом?" in groups["Остальные вопросы"][0]["text"] and "Прочих пометок модели, не вопросов: 1" in said, (said, page)


def test_a_mark_of_the_document_is_told_from_a_mark_of_the_marking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _said, page = _finished(_marked(tmp_path, monkeypatch, capsys, warnings=(), added={4: " (требует уточнения)"}), capsys)
    said = {row["label"].split()[0]: row["said"] for row in _items(page)["Нечем проверить"]}
    assert said["R-2"].startswith("разметка пометила неясным") and said["R-5"].startswith("в тексте требования отмечена неясность"), said


def test_finish_says_the_counts_and_what_to_do_next(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _marked(tmp_path, monkeypatch, capsys)
    said, page = _finished(root, capsys)
    assert said == (f"Проверка готова: {NUMBERS} Откройте .pilot-runs/{root.name}/check.html. На ней тексты документа, за пределы компании не отправляйте. "
                    "Ответьте здесь — впишу в документ с вашего согласия или положу в файл ответов рядом, как удобнее. Когда понадобятся кейсы, скажите "
                    "«напиши кейсы по docs/spec.md»: разбирать документ заново не придётся. Код делает не так, как в документе — эти места на странице сверху."), said
    assert page["summary"] == "П" + NUMBERS[1:]
    code, told = _command(capsys, "report", root)
    report = Path(told["report_md"]).read_text(encoding="utf-8")
    assert code == 0 and page["summary"] in report and f"Страница проверки: .pilot-runs/{root.name}/check.html" in report, report


def test_no_question_is_said_plainly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    said, page = _finished(_marked(tmp_path, monkeypatch, capsys, warnings=(), spec=SPEC.replace("требует уточнения", "не больше 10 %"), ), capsys)
    nothing = "Вопросов не нашлось. Это не значит, что документ без дыр: проверка видит только то, что можно заметить по тексту."
    assert nothing in said and page["summary"] == nothing and page["groups"] == [] and "Ответьте здесь" not in said, (said, page)


def test_a_document_changed_since_the_scan_gets_no_promise(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _marked(tmp_path, monkeypatch, capsys)
    (root.parents[1] / "docs" / "spec.md").write_text(SPEC + "R-7. Новое.\n", encoding="utf-8")
    said, page = _finished(root, capsys)
    assert "разбирать документ заново не придётся" not in said and "о прежней версии" in said and "о прежней версии" in page["note"], said


def test_a_document_edited_after_the_check_keeps_its_questions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _marked(tmp_path, monkeypatch, capsys)
    _finished(root, capsys)
    assert _command(capsys, "report", root)[0] == 0
    asked, counts = (root / "questions-for-analyst.md").read_text(encoding="utf-8"), json.loads((root / "report.json").read_text(encoding="utf-8"))["counts"]
    with (root.parents[1] / "docs" / "spec.md").open("a", encoding="utf-8") as handle:
        handle.write("R-7. Новая строка.\n")
    assert _command(capsys, "report", root)[0] == 0
    report = json.loads((root / "report.json").read_text(encoding="utf-8"))
    kept = [line for line in asked.splitlines() if "вопрос:" in line.lower()]
    assert len(kept) > 1 and [line for line in (root / "questions-for-analyst.md").read_text(encoding="utf-8").splitlines() if "вопрос:" in line.lower()] == kept and report["counts"] == counts, kept
    assert "изменили после начала проверки" in (root / "report.md").read_text(encoding="utf-8")


def test_a_number_the_marking_left_out_is_said_on_top(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    numbered = SPEC + "R-7. Корзина очищается.\nR-8. Заказ можно отменить.\n"  # the numbers are counted from eight
    said, page = _finished(_marked(tmp_path, monkeypatch, capsys, warnings=(QUESTION,), spec=numbered, lines=range(3, 10)), capsys)
    note = "В разметке нет R-8 (строка 10): проверьте, что эти пункты документа не пропущены."
    assert note in said and page["notes"][0] == note, (said, page["notes"])


def test_the_words_of_the_marking_are_cleaned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    secret = "SREQ-0002 вопрос (docs/spec.md:4) — пароль: Qwerty123 в примере — оставить password: Qwerty123?"
    said, page = _finished(_marked(tmp_path, monkeypatch, capsys, warnings=(secret,)), capsys)
    assert "Qwerty123" not in said + json.dumps(page, ensure_ascii=False)


def test_a_quote_of_the_document_is_cleaned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _said, page = _finished(_marked(tmp_path, monkeypatch, capsys, spec=SPEC.replace("На странице 5", 'На странице 5 с телом {"password": "Qwerty123"}\u202e', 1)), capsys)
    shown = json.dumps(page, ensure_ascii=False)
    assert "На странице 5" in shown and "Qwerty123" not in shown and "\u202e" not in shown


def test_no_scope_pause_stops_a_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    status = durable_status(_marked(tmp_path, monkeypatch, capsys))
    assert (status["state"], status["next"]["verb"]) == ("closure", "finish") and "pause_text" not in status, status


def test_the_scan_of_a_check_of_a_document_says_what_it_does(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, printed = _project(tmp_path, spec=SPEC), []
    monkeypatch.setattr(run_pipeline, "_print", printed.append)
    assert run_pipeline.cmd_scan(run_pipeline.build_parser().parse_args(["scan", "--project", str(project), "--module", "python-pytest", *DOC])) == 0
    assert printed[-1]["human_summary"] == ("Проверяю документ docs/spec.md: что неясно, что противоречит и что нечем проверить. Кейсы не пишу, документ не меняю. "
                                            "Это займёт несколько минут."), printed[-1]


def test_a_check_of_a_document_writes_no_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _marked(tmp_path, monkeypatch, capsys)
    for stage in ("tc-generator:BATCH-001", "tc-reviewer:canonical", "plan"):
        code, told = stage_call(capsys, "prepare", root, stage)
        assert (code, told["code"]) == (2, "CHECK_RUN_STEP"), told


def _generation(monkeypatch: pytest.MonkeyPatch, project: Path) -> tuple[Path, dict]:
    printed: list[dict] = []
    with monkeypatch.context() as patched:
        patched.setattr(run_pipeline, "_print", printed.append)
        args = run_pipeline.build_parser().parse_args(["scan", "--project", str(project), "--module", "python-pytest", "--docs", "docs/spec.md", "--profile", "cases-only-v1"])
        assert run_pipeline.cmd_scan(args) == 0, printed[-1]
    return Path(printed[-1]["run_root"]), printed[-1]["reuse"]


def test_cases_after_a_check_take_its_marking_without_a_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    check = _marked(tmp_path, monkeypatch, capsys)
    _finished(check, capsys)
    root, reuse = _generation(monkeypatch, check.parents[1])
    assert reuse["run_id"] == check.name and [row["stage"] for row in reuse["stages"]] == [STAGE] and reuse["cases"]["code"] == "CHECK_NO_CASES", reuse
    code, told = stage_call(capsys, "prepare", root, STAGE, "--reuse-from", check.name)
    assert code == 0 and told["result"]["answered"] is True and told["result"]["model_call"] is False, told


def test_a_checked_document_is_no_source_of_anything_accepted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _marked(tmp_path, monkeypatch, capsys)
    _finished(root, capsys)
    code, refused = _command(capsys, "select", root, "--drop", "1")
    assert (code, refused["code"]) == (2, "SELECTION_NOT_ACCEPTED"), refused
    for command in ("status", "report", "finish"):
        code, told = _command(capsys, command, root)
        assert code == 0 and "zephyr_file" not in told and "принят" not in str(told.get("human_summary")), told
    report = json.loads((root / "report.json").read_text(encoding="utf-8"))
    assert not (root / "published").exists() and not pult.pickable(report) and "collection" not in report


def test_a_question_asked_after_a_check_goes_to_the_report_of_the_cases_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """A check of a document is a round of questions: the next run of the edited document stops no more, and what it asks anew is written, not lost."""
    check = _marked(tmp_path, monkeypatch, capsys)
    _finished(check, capsys)
    (check.parents[1] / "docs" / "spec.md").write_text(SPEC + "R-7. Корзина очищается.\n", encoding="utf-8")
    root, _reuse = _generation(monkeypatch, check.parents[1])
    assert stage_call(capsys, "prepare", root, STAGE)[0] == 0
    asked = "SREQ-0007 вопрос (docs/spec.md:9) — не сказано, когда очищается — когда очищается корзина?"
    write_slot(root, STAGE, marker_answer(["src — наблюдение"], [asked, GAP], requirements=_requirements(root, range(3, 10), {})))
    assert stage_call(capsys, "submit", root, STAGE)[0] == 0
    assert durable_status(root)["next"] == {"verb": "prepare", "stage": "plan"}  # no stop
    code, told = _command(capsys, "report", root)
    assert code == 0 and f"круг вопросов уже был в прогоне {check.name[:8]}" in Path(told["report_md"]).read_text(encoding="utf-8"), told
    assert "когда очищается корзина?" in (root / "questions-for-analyst.md").read_text(encoding="utf-8")


def test_an_open_check_of_a_document_gives_no_marking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    check = _marked(tmp_path, monkeypatch, capsys)
    _root, reuse = _generation(monkeypatch, check.parents[1])
    assert reuse["run_id"] is None, reuse


@pytest.mark.parametrize(("check", "family"), [("cases", "marker"), (None, "marker"), ("doc", "plan"), ("doc", "batch"), ("doc", "review")])
def test_only_the_marking_of_a_check_of_a_document_needs_no_review(check: str | None, family: str) -> None:
    source = {"attempt": {"module": "m"}, "verdict": None, "drift": False, "left": False}
    assert model_inputs.source_refusal({**source, "check": "doc"}, "m") is None
    assert model_inputs.source_refusal({**source, "check": check}, "m", family).code == "REVIEW_NOT_ACCEPTED"
    assert model_inputs.source_refusal({**source, "check": "doc", "drift": True}, "m").code == "DRIFT"


def test_an_accepted_run_is_taken_over_a_newer_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _scan(_project(tmp_path, spec=SPEC), monkeypatch, "--docs", "docs/spec.md", "--profile", "cases-only-v1")
    offers = {"checked": {"run_id": "checked", "source": {"check": "doc"}, "refusal": None, "rows": [], "flag": {"cases": reason_for("CHECK_NO_CASES")}},
              "accepted": {"run_id": "accepted", "source": {"check": None}, "refusal": None, "rows": [], "flag": {}}}
    monkeypatch.setattr(model_inputs, "marker_offer", lambda *asked: offers[asked[4]])
    assert carry.repeat_verdict(root, runs=[Path("checked"), Path("accepted")])["run_id"] == "accepted"
    assert carry.repeat_verdict(root, runs=[Path("checked")])["run_id"] == "checked"
    offers["left"] = {"run_id": "left", "source": {"left": True}, "refusal": None, "rows": [], "flag": {}}  # a run left before its review gives its batches too
    assert carry.repeat_verdict(root, runs=[Path("checked"), Path("left")])["run_id"] == "left"
    assert carry.repeat_verdict(root, runs=[Path("left"), Path("checked")])["run_id"] == "left"


def test_a_mark_of_a_requirement_asked_about_something_else_is_shown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    question = "SREQ-0005 вопрос (docs/spec.md:7) — не сказано, кому видна скидка — кому?"
    _said, page = _finished(_marked(tmp_path, monkeypatch, capsys, warnings=(question,)), capsys)
    groups = _items(page)
    assert [row["label"].split()[0] for row in groups["Нечем проверить"]] == ["R-5"] and "кому?" in groups["Остальные вопросы"][0]["text"], page
