"""The page of the acceptance (``tools.pult_page``): one HTML file with the data of the run in a block of JSON.  It has no address of a network and starts nothing; what the project
wrote is text on it, never markup.  The look is the owner's (``tools/pult_page.html``); these tests keep what must not change under it."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tests.test_pult_data import _facts
from tools import pack_registry
from tools.pult_page import page

TEMPLATE = Path(__file__).resolve().parents[1] / "tools" / "pult_page.html"
HOSTILE = 'Он сказал: "стоп" </script><script>alert(1)</script> <!-- \u2028 \u2029 */ /*DATA*/ \\ \x01'


def _block(data: bytes) -> tuple[str, dict]:
    text = data.decode("utf-8")
    head, _, rest = text.partition('<script type="application/json" id="data">')
    body, _, tail = rest.partition("</script>")
    return head + tail, json.loads(body)


def test_the_template_has_one_place_for_the_data() -> None:
    assert TEMPLATE.read_text(encoding="utf-8").count("/*DATA*/") == 1


@pytest.mark.parametrize("name", ["pult_page.html", "check_page.html"])
def test_the_script_of_a_page_runs_in_strict_mode(name: str) -> None:
    """A directive after a statement is a mere string: «"use strict"» must open the script (live review 27.12)."""
    script = TEMPLATE.with_name(name).read_text(encoding="utf-8").split("\n<script>\n", 1)[1]
    assert script.startswith('"use strict";\n')


def test_the_template_reaches_no_address_and_starts_nothing() -> None:
    text = TEMPLATE.read_text(encoding="utf-8")
    found = [word for word in ("://", "src=", "href=", "url(", "@import", "<link", "<iframe", "<object", "<embed", "<form", "innerHTML", "outerHTML", "insertAdjacentHTML", "document.write",
                               "eval(", "new Function", "setTimeout(\"", "fetch(", "XMLHttpRequest", "WebSocket", "sendBeacon", "import(", "importScripts", "window.open") if word in text]
    assert found == []


def test_the_template_allows_nothing_but_its_own_style_and_script() -> None:
    assert 'content="default-src \'none\'; style-src \'unsafe-inline\'; script-src \'unsafe-inline\'"' in TEMPLATE.read_text(encoding="utf-8")


def test_the_template_has_no_show_and_no_path_of_a_machine() -> None:
    text = TEMPLATE.read_text(encoding="utf-8")
    assert ("const STORY = null;" in text, [word for word in ("ПОКАЗ", "C:\\", "D:\\", "/Users/", "/home/") if word in text]) == (True, [])


def test_the_block_of_the_page_is_the_data_whatever_the_text_in_it() -> None:
    data = _facts()["data"]
    data["title"] = HOSTILE
    data["requirements"][0]["lead"] = HOSTILE
    _outside, back = _block(page(data))
    assert back == data


def test_the_data_is_the_only_thing_that_changes() -> None:
    other = _facts()["data"]
    other["title"] = HOSTILE
    assert _block(page(_facts()["data"]))[0] == _block(page(other))[0] == TEMPLATE.read_text(encoding="utf-8").replace('<script type="application/json" id="data">/*DATA*/</script>', "")


def test_the_text_of_the_project_cannot_close_the_block() -> None:
    data = _facts()["data"]
    data["title"] = HOSTILE
    assert page(data).decode("utf-8").count("</script>") == TEMPLATE.read_text(encoding="utf-8").count("</script>")


def test_the_same_data_is_the_same_page() -> None:
    assert page(_facts()["data"]) == page(_facts()["data"])


def test_the_page_carries_the_first_words_of_the_report() -> None:
    facts = _facts()
    _outside, back = _block(page(facts["data"]))
    assert back["says"]["line"] == facts["summary"]["trust"]["line"]


@pytest.mark.parametrize("profile", ["mode-b", "cases-only"])
def test_the_page_and_its_template_are_files_of_every_delivery(profile: str) -> None:
    paths = [row["path"] for row in pack_registry.registry_rows(TEMPLATE.parents[1])]
    assert {"tools/pult.py", "tools/pult_page.py", "tools/pult_page.html"} <= set(pack_registry.profile_paths(paths, profile))


def test_the_template_puts_no_invisible_sign_into_the_text_a_person_copies() -> None:
    template = TEMPLATE.read_text(encoding="utf-8")
    assert "\\u2060" not in template and "\u2060" not in template


def test_the_template_does_not_count_the_state_of_the_run_from_the_tests() -> None:
    template = TEMPLATE.read_text(encoding="utf-8")
    assert "Прогон принят" not in template and "Прогон не принят" not in template and "Прогон ещё не закончен" not in template


def test_the_template_keys_a_card_by_its_case_and_not_by_its_label() -> None:
    template = TEMPLATE.read_text(encoding="utf-8")
    assert re.search(r"\.(?:get|set|has|delete|add)\((?:c|left\[0\])\.id\b", template) is None and '"c-" + c.id' not in template


def test_the_page_says_a_requirement_is_a_quote() -> None:
    text = TEMPLATE.read_text(encoding="utf-8")
    assert 'r.quote ? " · цитата" : ""' in text  # beside the place: «строка 18 · цитата»
    assert "g.quote ? el(" in text and "Эта строка в документе оформлена цитатой — например, пересказ письма. Проверьте, что это действующее требование." in text


def test_the_page_has_words_for_a_result_that_is_not_shown() -> None:
    text = TEMPLATE.read_text(encoding="utf-8")
    wanted = ['D.tests_state === "hidden"', "Что делает код — по чтению, результат запуска не показан", "запуск тестов был, но его результат здесь не показан", "результат запуска не показан"]
    assert [words for words in wanted if words not in text] == []
    assert text.count("без автотестов") == 1  # said once, by the constant that a result not shown does not take: the run has autotests
