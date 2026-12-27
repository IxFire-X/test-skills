"""0.10.1 I6: the two questions people ask — where to put the package and why Zephyr does not take the file — are answered in the words the people and the agent read."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PLACE = "Ниже путь `.tools/test-skills`. Положили в другое место — подставьте свой"


def _text(*parts: str) -> str:
    return (ROOT.joinpath(*parts)).read_text(encoding="utf-8")


def test_the_quickstart_says_any_place_before_the_first_request() -> None:
    text = _text("QUICKSTART.md")
    assert "в любое место, например в `.tools/`" in text and "запомните путь" in text and text.index(PLACE) < text.index("Выполни ")


def test_the_first_request_of_the_quickstart_writes_the_cases() -> None:
    first = _text("QUICKSTART.md").split("```text", 1)[1].split("```", 1)[0]
    assert "Напиши тест-кейсы" in first
    assert "show the human the table, fix every `СТОП`" in _text("skills", "orchestrate", "SKILL.md")  # the lead checks the readiness before the run by itself


def test_the_quickstart_asks_the_person_for_no_command_of_the_terminal() -> None:
    """The lead runs ``doctor`` before work and ``ready`` checks the pack again: a step of the person's own only stopped people."""
    assert "tools.doctor" not in _text("QUICKSTART.md") and "проверит агент" in _text("QUICKSTART.md")
    assert "Before work — `python -m tools.doctor --root <pack-root>`" in _text("skills", "orchestrate", "SKILL.md")


def test_the_guides_say_the_example_path_may_be_another_before_their_requests() -> None:
    assert PLACE in _text("HOW-TO-USE.md") and PLACE in _text("HOW-TO-USE-AUTOTESTS.md")
    assert "в любое место" in _text("HOW-TO-USE.md") and "любое внутри проекта" in _text("USAGE.md") and "не модуль проекта" in _text("USAGE.md")


def test_the_quickstart_says_in_one_line_which_folder_goes_to_gitignore() -> None:
    assert "В `.gitignore` проекта добавьте эту папку (например `.tools/`), а также `.pilot-runs/` и `.skillsrc*`." in _text("QUICKSTART.md")


def test_the_quickstart_gives_the_three_steps_for_the_fields_of_zephyr() -> None:
    assert ("Создайте в Zephyr пустой кейс с заполненными обязательными полями, выгрузите его в CSV, положите в проект и скажите агенту: «возьми поля Zephyr из файла <путь>»."
            in _text("QUICKSTART.md"))


def test_the_agent_runs_the_command_of_the_key_before_the_report_and_may_write_one_key_of_the_settings() -> None:
    skill = _text("skills", "orchestrate", "SKILL.md")
    assert "`zephyr_file`" in skill and "Where `command` is still there (it was not built), run it once before `report`" in skill
    assert "(and the second one of a repeat: `new_file`)" in skill  # the same call builds the file of the cases written anew too: the agent does not run it twice
    assert "the one key projection.zephyr.template" in skill.split("---", 2)[1]


def test_the_agent_understands_the_phrase_that_gives_the_template_and_waits_for_the_end_of_an_open_run() -> None:
    requests = _text("skills", "orchestrate", "references", "requests.md")
    assert "«возьми поля Zephyr из файла <X>»" in requests and "an edit of it stops the run" in requests and "the words about the fields of Zephyr from `human_summary`" in requests


def test_the_quickstart_asks_to_hold_the_fingerprint_of_the_table_against_the_source_of_the_pack() -> None:
    from tools import ready

    row = ready.check_pack()
    assert re.search(r"отпечаток поставки: [0-9a-f]{16}\b", row["message"]), row
    assert "отпечаток поставки — сверьте его с отпечатком в `README.md` там, откуда взяли папку" in _text("QUICKSTART.md")


def test_the_guide_gives_the_fingerprint_a_place_to_be_compared_with() -> None:
    text = _text("HOW-TO-USE.md")
    assert "сверьте его с отпечатком в `README.md` там, откуда взяли папку" in text and "совпасть с отпечатком на странице" not in text


def test_the_quickstart_has_a_request_for_a_plain_document_beside_the_one_for_a_change() -> None:
    text = _text("QUICKSTART.md")
    assert "Проверь готовность по документу docs/feature.md: только ready, кейсы не пиши." in text and "Проверь готовность по изменению OpenSpec <имя>: только ready, кейсы не пиши." in text


def test_the_request_for_the_cases_has_a_code_line_that_can_be_pasted_as_it_is() -> None:
    text = _text("QUICKSTART.md").split("## 1. Написать тест-кейсы", 1)[1].split("## 2.", 1)[0]
    assert "Напиши тест-кейсы по изменению OpenSpec <имя>. Код: src/main" in text and "Код (по желанию)" not in text.split("```", 2)[1]
    assert "уберите слова «Код: …» из строки" in text



def test_the_request_for_the_cases_of_the_guide_has_the_same_code_line_and_the_words_that_it_can_be_removed() -> None:
    text = _text("HOW-TO-USE.md")
    assert "Напиши тест-кейсы по изменению OpenSpec <имя>. Код: src/main" in text and "Код (по желанию)" not in text
    assert "кода нет или называть его не хотите — уберите слова «Код: …» из строки" in text


BEFORE_THE_RUN = "Файл положите в проект заранее, до прогона, а фразу скажите, когда прогон закончится."


def test_the_guides_say_the_file_goes_before_the_run_and_the_phrase_after_it() -> None:
    for name in ("QUICKSTART.md", "HOW-TO-USE.md"):
        assert BEFORE_THE_RUN in _text(name), name
    assert "there is no `.skillsrc` yet — it appears with the first run: do this after it" in _text("skills", "orchestrate", "references", "requests.md")


def test_no_text_of_the_package_tells_to_put_the_file_into_the_project_while_the_agent_writes_the_cases() -> None:
    """A new file in the project after ``scan`` stops the run of cases and autotests (BASELINE_DRIFT): the advice is never «meanwhile»."""
    names = [*ROOT.glob("*.md"), *ROOT.joinpath("skills").rglob("*.md"), *ROOT.joinpath("tools").glob("*.py")]
    assert [path.name for path in names if "пока агент пишет" in path.read_text(encoding="utf-8").lower()] == []


def test_after_the_fields_are_taken_the_agent_runs_the_report_again() -> None:
    for parts in (("skills", "orchestrate", "references", "requests.md"), ("skills", "orchestrate", "references", "import.md")):
        assert "`report` again" in _text(*parts), parts


@pytest.mark.parametrize("name", ["HOW-TO-USE.md", "QUICKSTART.md"])
def test_the_fingerprint_is_not_looked_for_in_the_readme_of_the_package(name: str) -> None:
    """Run No. 185 (r02a, r08, r10, r16, r19, r24): the fingerprint was looked for in ``README.md`` inside the folder of the package, which has none."""
    assert "там, откуда взяли папку (не в `README.md` внутри самой папки пакета: там его нет)" in _text(name)
