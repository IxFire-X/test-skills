"""0.10.1 I6: the two questions people ask — where to put the package and why Zephyr does not take the file — are answered in the words the people and the agent read."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLACE = "Ниже путь `.tools/test-skills`. Положили в другое место — подставьте свой: готовую фразу с вашим путём печатает `doctor`."


def _text(*parts: str) -> str:
    return (ROOT.joinpath(*parts)).read_text(encoding="utf-8")


def test_the_quickstart_says_any_place_and_names_the_phrase_of_doctor_before_the_first_command() -> None:
    text = _text("QUICKSTART.md")
    assert "в любое место, например в `.tools/`" in text and "запомните путь" in text
    assert text.index(PLACE) < text.index("python -m tools.doctor") and "готовую фразу для агента" in text


def test_the_guides_say_the_example_path_may_be_another_before_their_requests() -> None:
    assert PLACE in _text("HOW-TO-USE.md") and PLACE in _text("HOW-TO-USE-MODE-B.md")
    assert "в любое место" in _text("HOW-TO-USE.md") and "любое внутри проекта" in _text("USAGE.md") and "не модуль проекта" in _text("USAGE.md")


def test_the_quickstart_says_in_one_line_which_folder_goes_to_gitignore() -> None:
    assert "В `.gitignore` проекта добавьте эту папку (например `.tools/`), а также `.pilot-runs/` и `.skillsrc*`." in _text("QUICKSTART.md")


def test_the_quickstart_gives_the_three_steps_for_the_fields_of_zephyr() -> None:
    assert ("Создайте в Zephyr пустой кейс с заполненными обязательными полями, выгрузите его в CSV, положите в проект и скажите агенту: «возьми поля Zephyr из файла <путь>»."
            in _text("QUICKSTART.md"))


def test_the_agent_runs_the_command_of_the_key_before_the_report_and_may_write_one_key_of_the_settings() -> None:
    skill = _text("skills", "orchestrate", "SKILL.md")
    assert "`zephyr_file`" in skill and "Where it has `command`" in skill and "run it once before `report`" in skill
    assert "(and the second one of a repeat: `new_file`)" in skill  # the same call builds the file of the cases written anew too: the agent does not run it twice
    assert "the one key projection.zephyr.template" in skill.split("---", 2)[1]


def test_the_agent_understands_the_phrase_that_gives_the_template_and_waits_for_the_end_of_an_open_run() -> None:
    requests = _text("skills", "orchestrate", "references", "requests.md")
    assert "«возьми поля Zephyr из файла <X>»" in requests and "an edit of it stops the run" in requests and "the words about the fields of Zephyr from `human_summary`" in requests


def test_the_quickstart_gives_the_fingerprint_a_place_to_be_compared_with() -> None:
    text = _text("QUICKSTART.md")
    assert "сверьте его с отпечатком в `README.md` там, откуда взяли папку" in text and "совпасть с отпечатком на странице" not in text


def test_the_quickstart_has_a_request_for_a_plain_document_beside_the_one_for_a_change() -> None:
    text = _text("QUICKSTART.md")
    assert "Проверь документ docs/feature.md: только ready, кейсы не пиши." in text and "Проверь изменение OpenSpec <имя>: только ready, кейсы не пиши." in text


def test_the_request_for_the_cases_has_a_code_line_that_can_be_pasted_as_it_is() -> None:
    text = _text("QUICKSTART.md").split("## 4. Написать тест-кейсы", 1)[1].split("## 5.", 1)[0]
    assert "Напиши тест-кейсы по изменению OpenSpec <имя>. Код: src/main" in text and "Код (по желанию)" not in text.split("```", 2)[1]
    assert "уберите слова «Код: …» из строки" in text



def test_the_request_for_the_cases_of_the_guide_has_the_same_code_line_and_the_words_that_it_can_be_removed() -> None:
    text = _text("HOW-TO-USE.md")
    assert "Напиши тест-кейсы по изменению OpenSpec <имя>. Код: src/main" in text and "Код (по желанию)" not in text
    assert "кода нет или называть его не хотите — уберите слова «Код: …» из строки" in text
