"""0.10.1, review 0101 № 2 and № 9: a module of ``.skillsrc`` is «one of» the kinds (pip, gradle with a wrapper, maven with a wrapper, maven of the system), and the refusal of a key reads only the kind the
module is.  A fault in the ``test`` of a pip module must not tell the person «build_tool: нужно только maven» (the agent then spoils the right setting); where the kind cannot be told, the refusal is the
general one and names no key — a wrong key is worse than none.  A string that a number or a truth value stands for is said to be a string in quotes («3.0» is not 3.0)."""
from __future__ import annotations

import copy
import json
from typing import Any

import pytest

from tools.skillsrc_manifest import SkillsrcError, parse_skillsrc_bytes


def _module(language: str, build_tool: str, test: dict[str, Any], detected: str) -> dict[str, Any]:
    return {"id": "m", "root": ".", "stack": {"language": language, "build_tool": build_tool}, "detected_from": [detected], "paths": {"source": ["src"], "tests": ["tests"]},
            "test": {**test, "build_profile": "default", "adapter_parameters": {}}}


KINDS = {
    "pip": _module("python", "pip", {"framework": "pytest", "adapter_id": "pytest:selected-symbols-v1", "interpreter": "python"}, "pyproject.toml"),
    "gradle-wrapper": _module("java", "gradle", {"framework": "junit5", "adapter_id": "gradle-wrapper:selected-symbols-v1", "wrapper": "gradlew"}, "build.gradle"),
    "maven-wrapper": _module("java", "maven", {"framework": "junit5", "adapter_id": "maven-wrapper:selected-symbols-v1", "wrapper": "mvnw"}, "pom.xml"),
    "maven-system": _module("java", "maven", {"framework": "junit5", "adapter_id": "maven:selected-symbols-v1", "executable": "mvn"}, "pom.xml"),
}
FRAME = {"schema_version": "5.0.0", "version": "3.0", "project": {"name": "x"}, "discovery": {"on_missing": "automatic", "conflict_policy": "ask_user"}}


def _document(kind: str, path: tuple[Any, ...], value: Any) -> bytes:
    document = {**copy.deepcopy(FRAME), "modules": [copy.deepcopy(KINDS[kind])]}
    node: Any = document
    for step in path[:-1]:
        node = node.setdefault(step, {}) if isinstance(step, str) else node[step]
    node[path[-1]] = value
    return json.dumps(document, ensure_ascii=False).encode("utf-8")


def _refusal(data: bytes) -> SkillsrcError:
    with pytest.raises(SkillsrcError) as caught:
        parse_skillsrc_bytes(data)
    return caught.value


# the place of the wrong value, the value, the key that is said (the only one)
SECTIONS = [
    (("modules", 0, "stack", "framework"), "", "modules[0].stack.framework"),
    (("modules", 0, "stack", "language"), "Python", "modules[0].stack.language"),
    (("modules", 0, "paths", "source"), "src", "modules[0].paths.source"),
    (("modules", 0, "test", "framework"), "Wrong", "modules[0].test.framework"),
    (("modules", 0, "test", "build_profile"), "", "modules[0].test.build_profile"),
    (("limits", "parts_at_once"), "3", "limits.parts_at_once"),
]


@pytest.mark.parametrize("kind", KINDS)
def test_the_four_kinds_of_a_module_are_valid_as_they_stand(kind: str) -> None:
    assert parse_skillsrc_bytes(_document(kind, ("project", "name"), "x"))["modules"][0]["stack"]["language"] in ("python", "java")


@pytest.mark.parametrize(("path", "value", "key"), SECTIONS, ids=[row[2] for row in SECTIONS])
@pytest.mark.parametrize("kind", KINDS)
def test_a_wrong_value_in_a_section_of_a_module_names_that_key_and_no_other(kind: str, path: tuple[Any, ...], value: Any, key: str) -> None:
    error = _refusal(_document(kind, path, value))
    assert error.code == "schema_invalid" and str(error).startswith(f".skillsrc: {key}: стоит"), str(error)
    assert [row["path"] for row in error.details] == ["/" + "/".join(map(str, path))]
    assert f"Исправьте ключ {key} в .skillsrc" in error.fix and "только maven" not in error.fix and "только gradle" not in error.fix


# a module whose kind cannot be told from the file: the general refusal, no key
UNTOLD = [
    (("modules", 0, "test", "adapter_id"), "pytest:selected-symbols-v2"),  # no kind has this adapter
    (("modules", 0, "stack", "build_tool"), "poetry"),  # a build tool that no kind of module with this test has
]


@pytest.mark.parametrize(("path", "value"), UNTOLD, ids=[".".join(map(str, row[0])) for row in UNTOLD])
@pytest.mark.parametrize("kind", ["pip", "gradle-wrapper", "maven-wrapper", "maven-system"])
def test_where_the_kind_of_a_module_cannot_be_told_the_refusal_names_no_key(kind: str, path: tuple[Any, ...], value: Any) -> None:
    if kind == "pip" and path[-1] == "build_tool":
        pytest.skip("a pip module with another build tool is still a python one")
    error = _refusal(_document(kind, path, value))
    assert error.code == "schema_invalid" and "стоит" not in str(error) and "Исправьте ключ" not in error.fix and "переименуйте" in error.fix, error.fix


# a string that a number or a truth value stands for: said to be a string in quotes
QUOTED = [
    (("version",), 3.0, "version: стоит дробное число 3.0, а нужна строка \"3.0\" (в кавычках)"),
    (("schema_version",), 5, "schema_version: стоит число 5, а нужна строка \"5.0.0\" (в кавычках)"),
    (("limits", "generator_context"), 5, "limits.generator_context: стоит число 5, а нужна строка, одна из: \"all\", \"own\" (в кавычках)"),
    (("disposition_policy",), True, "disposition_policy: стоит значение true, а нужна строка, одна из: \"quarantine\", \"cleanup\" (в кавычках)"),
    (("schema_version",), "5.0.1", "schema_version: стоит строка «5.0.1», а нужно только 5.0.0"),  # a string that is wrong stays as it was said
]


@pytest.mark.parametrize(("path", "value", "said"), QUOTED, ids=[".".join(map(str, row[0])) + f"={row[1]!r}" for row in QUOTED])
def test_a_string_that_stands_as_a_number_is_said_to_be_a_string_in_quotes(path: tuple[Any, ...], value: Any, said: str) -> None:
    assert said in str(_refusal(_document("pip", path, value)))


def _without_adapter(kind: str, path: tuple[Any, ...], value: Any) -> bytes:
    document = json.loads(_document(kind, path, value))
    del document["modules"][0]["test"]["adapter_id"]  # a maven module with no adapter: the wrapper and the system one both fit it
    return json.dumps(document).encode("utf-8")


def test_where_two_kinds_fit_the_faults_both_have_are_said_and_the_one_of_a_single_kind_is_not() -> None:
    both = _refusal(_without_adapter("maven-wrapper", ("modules", 0, "test", "framework"), "Wrong"))
    assert str(both).startswith(".skillsrc: modules[0].test.framework: стоит строка «Wrong»")  # junit5 is wanted by both
    one = _refusal(_without_adapter("maven-wrapper", ("modules", 0, "test", "wrapper"), 5))  # a wrapper that is no string: of the one kind only, the person may have meant the other
    assert "стоит" not in str(one) and "Исправьте ключ" not in one.fix
