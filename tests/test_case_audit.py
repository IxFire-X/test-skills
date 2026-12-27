"""v0.11 В5: the half of the check of cases that is the code's — the page of the model sorted against the set and the documents."""
from __future__ import annotations

import pytest

from tools import case_audit

CASES = [{"key": "KEY-T1", "title": "Вход по паролю", "objective": "", "preconditions": "учётная запись есть",
          "steps": [{"row": 2, "action": "Открыть форму", "test_data": "логин", "expected": "Появляется сообщение «Добро пожаловать»"}], "row": 2},
         {"key": "KEY-T2", "title": "Выход", "objective": "", "preconditions": "", "steps": [{"row": 3, "action": "Нажать выход", "test_data": "", "expected": "Сессия закрыта"}], "row": 3}]
DOCUMENT = "# Требования\n\n1. Система пускает по паролю не короче восьми знаков.\n\n2. После пяти ошибок вход блокируется на час.\n"

NAMES = ("Требования без кейсов", "Ветки внутри требований без кейса", "Повторы", "Кейсы, которые не следуют из требований", "Кейсы, которые противоречат требованиям",
         "Слабые проверки", "Главные вопросы аналитику")


def _page(sections: dict[int, list[str]], *, without: tuple[int, ...] = ()) -> str:
    out = []
    for number, name in enumerate(NAMES, 1):
        if number not in without:
            out += [f"## {number}. {name}", *([f"- {line}" for line in sections.get(number, [])] or ["- нет"])]
    return "\n".join(out)


def _sorted(sections: dict[int, list[str]], **kwargs) -> dict:
    return case_audit.sort_out(_page(sections, **kwargs), CASES, [DOCUMENT])


def _texts(rows: list[dict]) -> list[str]:
    return [row["text"] for row in rows]


def test_the_seven_sections_are_read_and_no_means_nothing() -> None:
    found = _sorted({1: ["«После пяти ошибок вход блокируется на час» — кейса нет"], 7: ["Что после часа?"]})
    assert [(item["section"], item["keys"], item["doubt"]) for item in found["items"]] == [(1, [], "")] and found["questions"] == ["Что после часа?"]
    assert found["missing"] == [] and found["other"] == 0


def test_an_unknown_key_is_dropped_and_counted() -> None:
    found = _sorted({4: ["KEY-T9 не следует из требований", "KEY-T2 не следует из требований"]})
    assert _texts(found["items"]) == ["KEY-T2 не следует из требований"] and found["items"][0]["keys"] == ["KEY-T2"] and found["unknown"] == 1


def test_a_quote_found_nowhere_is_doubtful() -> None:
    found = _sorted({1: ["«Пароль меняется раз в месяц» — кейса нет", "«пускает по паролю… восьми знаков» — кейса нет"],
                     6: ["KEY-T1 ждёт «Добро пожаловать», а длину пароля не проверяет", "KEY-T1 ждёт «Вы вошли», а не то"]})
    assert [(item["section"], bool(item["doubt"])) for item in found["items"]] == [(1, True), (1, False), (6, False), (6, True)]


def test_a_quote_of_a_case_does_not_prove_a_requirement() -> None:
    found = _sorted({1: ["требование «Сессия закрыта» без кейса"], 5: ["KEY-T2 ждёт «Сессия закрыта» против требования"]})
    assert [bool(item["doubt"]) for item in found["items"]] == [True, False]


def test_a_section_the_model_did_not_write_is_named() -> None:
    found = _sorted({1: ["кейса нет"]}, without=(3, 6))
    assert found["missing"] == ["Повторы", "Слабые проверки"]


def test_lines_outside_the_items_are_counted_and_an_indented_line_goes_on() -> None:
    found = case_audit.sort_out("## 1. Требования без кейсов\n- вход не проверен\n  ни с каким паролем\nи ещё текст\n" + _page({}, without=(1,)), CASES, [DOCUMENT])
    assert _texts(found["items"]) == ["вход не проверен ни с каким паролем"] and found["other"] == 1


def test_the_windows_hold_twelve_and_twenty_in_the_order_of_the_kinds() -> None:
    found = _sorted({1: [f"нет кейса {n}" for n in range(10)], 4: [f"KEY-T1 лишний {n}" for n in range(10)], 5: [f"KEY-T1 противоречит {n}" for n in range(10)],
                     6: [f"KEY-T2 слабая {n}" for n in range(10)], 3: [f"KEY-T1 и KEY-T2 повтор {n}" for n in range(10)]})
    view = case_audit.windows(found, None)
    assert [row["section"] for row in view["main"]] == [5] * 10 + [6] * 2 and len(view["fold"]) == 20 and view["hidden"] == 18 and view["total"] == 50
    assert [row["section"] for row in view["fold"]] == [6] * 8 + [3] * 10 + [1] * 2


def test_the_second_look_removes_and_folds() -> None:
    found = _sorted({5: ["KEY-T1 раз", "KEY-T1 два", "KEY-T1 три"]})
    verdicts = case_audit.verdicts({"P001": {"v": "снять", "why": "кейс проверяет"}, "P002": {"v": "не уверен", "why": "в тексте нет"}, "P003": {"v": "подтверждаю"}},
                                   [item["id"] for item in found["items"]])
    view = case_audit.windows(found, verdicts)
    assert _texts(view["main"]) == ["KEY-T1 три"] and view["removed"] == 1 and view["total"] == 2
    assert [(row["text"], row["doubt"]) for row in view["fold"]] == [("KEY-T1 два", "второй взгляд не уверен: в тексте нет")]


@pytest.mark.parametrize("answer", [
    [], {"P001": {"v": "снять"}}, {"P001": {"v": "да"}, "P002": {"v": "снять"}}, {"P001": {"v": "снять"}, "P002": {"v": "снять"}, "P009": {"v": "снять"}},
    {"P001": {"v": "снять", "extra": 1}, "P002": {"v": "снять"}}, {"P001": {"v": "снять", "why": 5}, "P002": {"v": "снять"}},
    {"P001": {"v": "снять", "why": "x" * 501}, "P002": {"v": "снять"}},
])
def test_an_answer_of_the_second_look_is_closed(answer: object) -> None:
    with pytest.raises(ValueError, match="MODEL_STAGE_ARTIFACT_INVALID"):
        case_audit.verdicts(answer, ["P001", "P002"])


def test_the_second_pack_holds_the_named_cases_the_documents_and_every_name() -> None:
    found = _sorted({2: ["ветка «восьми знаков» не проверена, есть KEY-T1"], 1: ["кейса нет"]})
    pack = case_audit.pack(found, CASES, [DOCUMENT])
    assert [(row["id"], sorted(row["cases"])) for row in pack["items"]] == [("P001", []), ("P002", ["KEY-T1"])]
    assert pack["requirements"] == DOCUMENT and pack["all_case_names"] == ["KEY-T1: Вход по паролю", "KEY-T2: Выход"]
    assert "ожидание: Появляется сообщение «Добро пожаловать»" in pack["items"][1]["cases"]["KEY-T1"]


def test_a_set_without_keys_names_its_cases_by_title() -> None:
    cases = [{**case, "key": ""} for case in CASES]
    found = case_audit.sort_out(_page({4: ["кейс «Вход по паролю» не следует", "REQ-T5 не следует"]}), cases, [DOCUMENT])
    assert found["unknown"] == 0 and len(found["items"]) == 2
    assert sorted(case_audit.pack(found, cases, [DOCUMENT])["items"][0]["cases"]) == ["Вход по паролю"]


def _person(page: str, cases: list[dict] = CASES) -> dict:
    return case_audit.person(case_audit.sort_out(page, cases, [DOCUMENT]), None)


@pytest.mark.parametrize("written", ["KEY-T1 противоречит требованию: ждёт 200.\nKEY-T2 ждёт выход без подтверждения.", "| Кейс | Замечание |\n|---|---|\n| KEY-T1 | противоречит |", "- KEY-T9 противоречит требованию"],
                         ids=["paragraphs", "a table", "an unknown case"])
def test_what_is_written_and_not_read_is_never_called_no_remarks(written: str) -> None:
    said = _person(_page({}).replace(f"5. {NAMES[4]}\n- нет", f"5. {NAMES[4]}\n{written}"))
    assert "не нашлось" not in said["summary"] and "разобрать не удалось" in said["summary"] and "check-answer.txt" in said["summary"] and said["counted"], said


def _in_five(written: str) -> str:
    return _page({}).replace(f"5. {NAMES[4]}\n- нет", f"5. {NAMES[4]}\n{written}")


@pytest.mark.parametrize(("page", "lines"), [
    (_in_five("### KEY-T1 ждёт успеха, а требование велит отклонить"), 1),
    (_page({}).replace(f"6. {NAMES[5]}\n- нет", f"6. {NAMES[5]}\n#### KEY-T1: шаг 1 не проверяет ничего\n### Пароль не проверен"), 2),
    (_in_five("### KEY-T1\n- ждёт успеха, а требование велит отклонить"), 1),
    (_page({}).replace(f"## 5. {NAMES[4]}", f"## 5. {NAMES[4]}: KEY-T1 ждёт успеха"), 1),
    ("## Противоречия\n- KEY-T1 противоречит требованию\n## Пробелы\n- нет проверки отказа", 4),
    ("Кейс KEY-T1 противоречит требованию об отказе. Его надо переписать.", 1),
], ids=["a remark as a heading", "two headings with nothing under them", "a key in the heading of a group", "a remark beside the name of a section", "own headings without numbers", "a paragraph only"])
def test_every_line_of_the_answer_is_read_or_counted(page: str, lines: int) -> None:
    """Remarks written as headings vanished and the check said «no remarks»; with no section read it said «remarks: 0» (live review 27.12)."""
    found = case_audit.sort_out(page, CASES, [DOCUMENT])
    said = case_audit.person(found, None)
    assert found["other"] == lines, found
    assert "не нашлось" not in said["summary"] and said["counted"] and (found["items"] or said["summary"].startswith("Готовых замечаний нет, но ")), said


@pytest.mark.parametrize(("page", "items"), [
    (_page({}), 0),
    (_in_five("Замечаний нет."), 0),
    (_in_five("- замечаний нет"), 0),
    (_in_five("**Нет**"), 0),
    (_in_five(""), 0),
    ("# Проверка набора кейсов\n\n" + _page({}) + "\n\n---", 0),
    (_in_five("### Вход\n- нет"), 0),
    (_in_five("- KEY-T1 противоречит\n* KEY-T2 противоречит\n• ещё одно\n1. четвёртое\n2) пятое"), 5),
], ids=["no in every section", "no remarks in words", "no remarks as an item", "a bold no", "an empty section", "a title of the page and a rule", "a group with nothing", "marks and numbers"])
def test_an_ordinary_answer_is_read_whole(page: str, items: int) -> None:
    found = case_audit.sort_out(page, CASES, [DOCUMENT])
    said = case_audit.person(found, None)
    assert (found["other"], len(found["items"])) == (0, items) and not any(note.startswith("Строк вне пунктов") for note in said["notes"]), (found, said)
    assert said["summary"].startswith("Замечаний не нашлось" if not items else "Замечаний 5,"), said


def test_an_empty_page_of_seven_sections_still_says_no_remarks() -> None:
    said = _person(_page({}))
    assert said["summary"].startswith("Замечаний не нашлось") and said["notes"] == [], said


@pytest.mark.parametrize("sub", ["### Подраздел авторизации", "### 5. Блокировка", "##### Глубже"])
def test_a_remark_under_a_heading_inside_a_section_stays_in_the_section(sub: str) -> None:
    page = _page({}).replace(f"1. {NAMES[0]}\n- нет", f"1. {NAMES[0]}\n{sub}\n- Нет кейса на блокировку.")
    found = case_audit.sort_out(page, CASES, [DOCUMENT])
    assert [(item["section"], item["text"]) for item in found["items"]] == [(1, "Нет кейса на блокировку.")] and found["other"] == 0, found


def test_a_deeper_heading_that_names_a_section_opens_it() -> None:
    found = case_audit.sort_out(f"## 1. {NAMES[0]}\n- нет\n### 3. {NAMES[2]}\n- KEY-T1 и KEY-T2 об одном", CASES, [DOCUMENT])
    assert [item["section"] for item in found["items"]] == [3]


def test_the_second_look_reads_every_case_of_one_title() -> None:
    cases = [{"title": "Вход по паролю", "steps": [{"action": "без пароля", "expected": "вход выполнен"}]}, {"title": "Вход по паролю", "steps": [{"action": "с паролем", "expected": "вход выполнен"}]}]
    found = case_audit.sort_out(_page({5: ["«Вход по паролю» пускает без пароля"]}), cases, [DOCUMENT])
    [text] = case_audit.pack(found, cases, [DOCUMENT])["items"][0]["cases"].values()
    assert "шаг: без пароля" in text and "шаг: с паролем" in text, text


def test_a_number_of_the_text_is_no_case_where_the_keys_are_bare_numbers() -> None:
    cases = [{**case, "key": str(number)} for number, case in enumerate(CASES, 1)]
    found = case_audit.sort_out(_page({1: ["Нет кейса на статус 404 при входе."], 5: ["Кейс 2 противоречит требованию"]}), cases, [DOCUMENT])
    assert [item["keys"] for item in found["items"]] == [[], ["2"]] and found["unknown"] == 0, found


def test_the_questions_past_the_tenth_are_counted() -> None:
    said = _person(_page({7: [f"Вопрос {number}?" for number in range(13)]}))
    assert len(said["questions"]) == 10 and "Ещё вопросов аналитику не показано: 3 — все они в check-answer.txt." in said["notes"], said
