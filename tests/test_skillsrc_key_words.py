"""0.10.1, F12: a key of ``.skillsrc`` with a value of the wrong kind is refused with its own words — the key, what stands in it, what must stand there, and a request to correct that key — not with the
general «failed schema validation» and the advice to rename the whole file and lose the other settings.  A value goes into the words only through ``shown_word``."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from tools.skillsrc_manifest import SkillsrcError, parse_skillsrc_bytes

ROOT = Path(__file__).resolve().parents[1]
BASE = json.loads((ROOT / "tests" / "fixtures" / "projects" / "python-pytest" / ".skillsrc").read_text(encoding="utf-8"))

# the key, the wrong value, what is said of the key and of what stands in it, what must stand there
TABLE = [
    (("limits", "parts_at_once"), "3", "limits.parts_at_once: стоит строка «3»", "нужно целое число от 1 до 10"),
    (("limits", "parts_at_once"), True, "limits.parts_at_once: стоит значение true", "нужно целое число от 1 до 10"),
    (("limits", "parts_at_once"), None, "limits.parts_at_once: стоит пусто (null)", "нужно целое число от 1 до 10"),
    (("limits", "parts_at_once"), 2.5, "limits.parts_at_once: стоит дробное число 2.5", "нужно целое число от 1 до 10"),
    (("limits", "parts_at_once"), [1], "limits.parts_at_once: стоит список", "нужно целое число от 1 до 10"),
    (("limits", "step_input_bytes"), "1000", "limits.step_input_bytes: стоит строка «1000»", "нужно целое число от 1000 до 100000000"),
    (("limits", "step_window_bytes"), False, "limits.step_window_bytes: стоит значение false", "нужно целое число от 0 до 100000000"),
    (("limits", "rework_rounds"), "1", "limits.rework_rounds: стоит строка «1»", "нужно целое число от 0 до 1"),
    (("limits", "generator_context"), 5, "limits.generator_context: стоит число 5", 'нужна строка, одна из: "all", "own" (в кавычках)'),
    (("review", "self"), "yes", "review.self: стоит строка «yes»", "нужно true или false"),
    (("review", "self"), 1, "review.self: стоит число 1", "нужно true или false"),
    (("disposition_policy",), 5, "disposition_policy: стоит число 5", 'нужна строка, одна из: "quarantine", "cleanup" (в кавычках)'),
    (("project", "name"), 5, "project.name: стоит число 5", "нужна непустая строка"),
    (("projection", "zephyr", "template"), 5, "projection.zephyr.template: стоит число 5", "нужна строка от 1 до 500 знаков"),
    (("projection", "zephyr", "template"), {"a": 1}, "projection.zephyr.template: стоит объект", "нужна строка от 1 до 500 знаков"),
    (("style", "samples"), ["a.md"], "style.samples: стоит список", "нужна строка от 1 до 500 знаков"),
    (("resolution", "analytics_vs_code"), "maybe", "resolution.analytics_vs_code: стоит строка «maybe»", "нужно одно из: analytics_wins, code_wins, ask_user, strict"),
    (("modules", 0, "service_url_env"), 5, "modules[0].service_url_env: стоит число 5", "нужна строка"),
    (("modules", 0, "shared_data"), "yes", "modules[0].shared_data: стоит строка «yes»", "нужно true или false"),
    (("modules", 0, "paths", "source"), "src", "modules[0].paths.source: стоит строка «src»", "нужен список строк"),
    (("modules", 0, "root"), 5, "modules[0].root: стоит число 5", "нужна непустая строка"),
]


def _with(path: tuple[Any, ...], value: Any) -> bytes:
    document = copy.deepcopy(BASE)
    node = document
    for step in path[:-1]:
        if isinstance(step, str):
            node = node.setdefault(step, {})
        else:
            node = node[step]
    node[path[-1]] = value
    return json.dumps(document, ensure_ascii=False).encode("utf-8")


@pytest.mark.parametrize(("path", "value", "said", "wanted"), TABLE, ids=[".".join(map(str, row[0])) + f"={row[1]!r}" for row in TABLE])
def test_a_key_of_the_wrong_kind_is_refused_with_the_key_what_stands_in_it_and_what_must_stand(path: tuple[Any, ...], value: Any, said: str, wanted: str) -> None:
    with pytest.raises(SkillsrcError) as caught:
        parse_skillsrc_bytes(_with(path, value))
    error = caught.value
    assert error.code == "schema_invalid" and said in str(error) and wanted in str(error)
    assert said in error.fix and wanted in error.fix and "исправьте" in error.fix.lower()
    assert "переименуйте" not in error.fix and ".bak" not in error.fix  # one key is wrong: the other settings stay where they are


def test_a_value_that_reads_as_a_password_is_not_printed() -> None:
    with pytest.raises(SkillsrcError) as caught:
        parse_skillsrc_bytes(_with(("limits", "parts_at_once"), "password=Qwerty12345"))
    shown = f"{caught.value} {caught.value.fix} {caught.value.details}"
    assert "Qwerty12345" not in shown and "значение скрыто" in shown and "limits.parts_at_once" in shown


def test_a_long_value_is_cut_after_the_rules_of_the_secrets_read_it_whole() -> None:
    with pytest.raises(SkillsrcError) as long_one:
        parse_skillsrc_bytes(_with(("limits", "parts_at_once"), "x" * 100_000))
    assert "x" * 79 + "…»" in str(long_one.value) and len(str(long_one.value)) < 300 and len(long_one.value.fix) < 600
    with pytest.raises(SkillsrcError) as secret:  # the password stands past the cut: the value is hidden whole, not shown by its beginning
        parse_skillsrc_bytes(_with(("limits", "parts_at_once"), "note " * 40 + "password=Qwerty12345"))
    assert "note" not in str(secret.value) and "значение скрыто" in str(secret.value)


def test_the_first_key_that_is_wrong_is_the_one_said_and_the_file_with_a_wrong_shape_keeps_the_general_refusal() -> None:
    document = copy.deepcopy(BASE)
    document["unknown_key"] = 1  # not a key of the file: the shape is wrong, no value of a key is
    with pytest.raises(SkillsrcError) as caught:
        parse_skillsrc_bytes(json.dumps(document).encode("utf-8"))
    assert caught.value.code == "schema_invalid" and "переименуйте" in caught.value.fix and "стоит" not in str(caught.value)
