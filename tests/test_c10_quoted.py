"""c10, junction with c3: what a person wrote in ``.skillsrc`` — a module id, an interpreter, a wrapper, a line of an older YAML, the text of an error of its parse — is printed only where the
rules of the secrets do not read it as a password or a token; at the place that reads it, the message names the file and the field or the line, never the value.  Ordinary words stand as they stood.

Every test is built with a token (by its signature) and a password (by its word), the two forms the rules read, in pieces: no source line holds one."""
from __future__ import annotations

import json
import types
from pathlib import Path
from typing import Any, Callable

import pytest

from tools import execution_gate, ready, run_pipeline, run_scan, scan_plan, skillsrc_manifest
from tools.secret_rules import shown_word

TOKEN, VALUE = "gh" + "p_" + "A1b2C3d4E5f6G7h8J9k0L1m2", "Qw" + "erty" + "-9137x"
FORMS = [pytest.param(TOKEN, id="token"), pytest.param("password=" + VALUE, id="password")]
BASE = {"schema_version": "5.0.0", "version": "3.0", "project": {"name": "fixture"}, "discovery": {"on_missing": "automatic", "conflict_policy": "ask_user"},
        "modules": [{"id": "python-pytest", "root": ".", "stack": {"language": "python", "build_tool": "pip"}, "paths": {"source": ["src"], "tests": ["tests"]},
                     "test": {"framework": "pytest", "adapter_id": "pytest:selected-symbols-v1", "interpreter": ".venv/Scripts/python.exe", "build_profile": "default",
                              "adapter_parameters": {}}, "detected_from": ["pyproject.toml"]}]}


def _project(tmp_path: Path, patch: Callable[[dict[str, Any]], None] | None = None, raw: str | None = None) -> Path:
    project = tmp_path / "project"
    for folder in ("src", "tests", "docs"):
        (project / folder).mkdir(parents=True)
    (project / "pyproject.toml").write_text("[project]\nname = 'x'\n", encoding="utf-8")
    (project / "src" / "m.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    (project / "docs" / "req.md").write_text("# Сумма\n\nR01. f возвращает 1.\n", encoding="utf-8")
    document = json.loads(json.dumps(BASE))
    if patch:
        patch(document)
    (project / ".skillsrc").write_text(json.dumps(document) if raw is None else raw, encoding="utf-8")
    return project


def _said(rows: Any) -> str:
    return json.dumps(rows, ensure_ascii=False)


def _clean(said: str) -> bool:
    return TOKEN not in said and VALUE not in said


def _ready(project: Path, module: str | None = None) -> str:
    return _said(ready.check(project, ["docs/req.md"], "local-pilot-v1", module)["checks"])


def _with(**fields: Any) -> Callable[[dict[str, Any]], None]:
    return lambda document: document["modules"][0].update(fields)


# ---- the one check -------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("form", FORMS)
def test_a_word_the_rules_read_as_a_secret_is_named_by_its_place(form: str) -> None:
    said = shown_word(form, ".skillsrc: id модуля")
    assert said == "<.skillsrc: id модуля: значение скрыто>" and _clean(said)


@pytest.mark.parametrize("word", ["python-pytest", ".venv/Scripts/python.exe", "limits:", "  max_files: 5", "service_url_env: STAND_URL"])
def test_an_ordinary_word_stands_as_it_was(word: str) -> None:
    assert shown_word(word, "место") == word


# ---- the id of a module ----------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("form", FORMS)
def test_an_id_of_a_module_that_is_a_secret_is_in_no_row_of_ready(tmp_path: Path, form: str) -> None:
    assert _clean(_ready(_project(tmp_path, _with(id=form))))


@pytest.mark.parametrize("form", FORMS)
def test_ids_that_are_secrets_are_not_listed_when_the_module_is_not_named(tmp_path: Path, form: str) -> None:
    def two(document: dict[str, Any]) -> None:
        document["modules"].append({**document["modules"][0], "id": form})

    assert _clean(_ready(_project(tmp_path, two)))


@pytest.mark.parametrize("form", FORMS)
def test_ids_that_are_secrets_are_not_listed_when_the_module_is_unknown(tmp_path: Path, form: str) -> None:
    def two(document: dict[str, Any]) -> None:
        document["modules"].append({**document["modules"][0], "id": form})

    assert _clean(_ready(_project(tmp_path, two), module="nope"))


@pytest.mark.parametrize("form", FORMS)
def test_a_module_named_on_the_command_line_that_is_a_secret_is_not_said_back(tmp_path: Path, form: str) -> None:
    assert _clean(_ready(_project(tmp_path), module=form))


@pytest.mark.parametrize("form", FORMS)
def test_a_refusal_of_scan_over_the_levels_of_a_module_does_not_print_its_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str) -> None:
    project, out = _project(tmp_path, lambda document: document["modules"][0].update(id=form, test={**document["modules"][0]["test"], "level": "stand"})), []
    monkeypatch.setattr(run_pipeline, "_print", out.append)
    args = types.SimpleNamespace(project=str(project), module=None, target=None, docs=["docs/req.md"], profile="local-pilot-v1", new_run=True)
    assert run_pipeline.cmd_scan(args) == 2 and _clean(_said(out)) and "test_level_conflict" in _said(out)


@pytest.mark.parametrize("form", FORMS)
def test_the_question_about_a_module_does_not_print_its_id(form: str) -> None:
    said = [scan_plan._question_text([{"field": f"modules.{form}.{tail}", "options": [{"id": "pytest"}]}]) for tail in ("paths.source", "test.framework")]
    assert _clean(_said(said))


@pytest.mark.parametrize("form", FORMS)
def test_the_derived_level_of_a_module_does_not_print_its_id(monkeypatch: pytest.MonkeyPatch, form: str) -> None:
    monkeypatch.setattr(execution_gate, "execution_available", lambda: True)
    module = {"id": form, "root": ".", "test": {"framework": "pytest"}}
    assert _clean(_said([skillsrc_manifest.level_derived_note(module), run_scan._module_warnings(module, None)]))


@pytest.mark.parametrize("form", FORMS)
def test_the_framework_taken_by_default_does_not_print_the_id_or_the_framework(tmp_path: Path, form: str) -> None:
    said = run_scan._skillsrc_defaults(tmp_path, {"id": form, "test": {"framework": form}})
    assert said and _clean(_said(said))


def test_the_rows_of_an_ordinary_module_stand_as_they_stood(tmp_path: Path) -> None:
    rows = {row["id"]: row["message"] for row in ready.check(_project(tmp_path), ["docs/req.md"], "local-pilot-v1")["checks"]}
    assert rows["module"] == "модуль python-pytest (.)"
    assert rows["test:level"].startswith("TEST_LEVEL_DERIVED: уровень автотестов модуля python-pytest выведен (in-process: paths.context нет)")


# ---- the build of a module --------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("form", FORMS)
def test_an_interpreter_that_is_a_secret_is_not_in_the_row_of_the_build(tmp_path: Path, form: str) -> None:
    project = _project(tmp_path, lambda document: document["modules"][0]["test"].update(interpreter=form))
    said = _ready(project)
    assert _clean(said) and "execution:build" in said


@pytest.mark.parametrize("adapter, key", [("maven-wrapper:selected-symbols-v1", "wrapper"), ("gradle-wrapper:selected-symbols-v1", "wrapper")])
@pytest.mark.parametrize("form", FORMS)
def test_a_wrapper_that_is_a_secret_is_not_in_the_facts_of_the_build(tmp_path: Path, adapter: str, key: str, form: str) -> None:
    facts = scan_plan.execution_facts(tmp_path, {"id": "app", "root": ".", "stack": {"language": "python"}, "test": {"adapter_id": adapter, key: form}})
    assert not facts["ready"] and _clean(_said(facts))


def test_the_missing_interpreter_is_said_as_it_was(tmp_path: Path) -> None:
    facts = scan_plan.execution_facts(tmp_path, BASE["modules"][0])
    assert facts["reason"] == "интерпретатор модуля .venv/Scripts/python.exe не найден"


# ---- an older YAML .skillsrc ------------------------------------------------------------------------------------------------------------------

YAML = "limits:\n  max_files: 5\n  note: {line}\nreview:\n  self: true\nservice_url_env: {line}\n"


@pytest.mark.parametrize("form", FORMS)
def test_a_line_of_an_older_yaml_that_is_a_secret_is_named_by_its_place(tmp_path: Path, form: str) -> None:
    keys = scan_plan.legacy_yaml_keys(_project(tmp_path, raw=YAML.format(line=f"x {form}")))
    assert _clean(_said(keys)) and keys[0] == "limits (строка 1): limits:" and keys[1] == "    max_files: 5"
    assert keys[2] == "  <.skillsrc, строка 3: значение скрыто>" and keys[-1] == "service_url_env (строка 6): <.skillsrc: значение скрыто>"


@pytest.mark.parametrize("form", FORMS)
def test_the_row_of_an_older_yaml_does_not_print_a_secret_of_it(tmp_path: Path, form: str) -> None:
    assert _clean(_ready(_project(tmp_path, raw=YAML.format(line=f"x {form}"))))


def test_an_older_yaml_without_a_secret_is_listed_as_it_was(tmp_path: Path) -> None:
    keys = scan_plan.legacy_yaml_keys(_project(tmp_path, raw=YAML.format(line="STAND_URL")))
    assert keys == ["limits (строка 1): limits:", "    max_files: 5", "    note: STAND_URL", "review (строка 4): review:", "    self: true", "service_url_env (строка 6): service_url_env: STAND_URL"]


# ---- the texts of the parse of .skillsrc -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("form", FORMS)
def test_a_conflict_of_levels_names_the_module_by_its_place(form: str) -> None:
    document = {"modules": [{"id": form, "test": {"level": "stand"}}]}
    with pytest.raises(skillsrc_manifest.SkillsrcError) as caught:
        skillsrc_manifest._validate_test_levels(document)
    assert _clean(_said([str(caught.value), caught.value.fix]))


@pytest.mark.parametrize("form", FORMS)
def test_a_module_that_is_unknown_is_not_said_back_when_it_is_a_secret(form: str) -> None:
    with pytest.raises(skillsrc_manifest.SkillsrcError) as caught:
        skillsrc_manifest.select_module({"modules": [{"id": "app"}, {"id": "lib"}]}, form)
    assert _clean(str(caught.value))
