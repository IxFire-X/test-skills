"""c10, junction with c3: what a person wrote in ``.skillsrc`` — a module id, an interpreter, a wrapper, a line of an older YAML, the text of an error of its parse — is printed only where the
rules of the secrets do not read it as a password or a token; at the place that reads it, the message names the file and the field or the line, never the value.  Ordinary words stand as they stood.

Every test is built with a token (by its signature) and a password (by its word), the two forms the rules read, in pieces: no source line holds one."""
from __future__ import annotations

import csv
import io
import json
import types
from pathlib import Path
from typing import Any, Callable

import pytest

from tests.helpers_project import csv_project, csv_row
from tools import command_text, execution_gate, init_skillsrc, module_ids, ready, run_pipeline, run_scan, run_status, scan_plan, skillsrc_manifest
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
@pytest.mark.parametrize("said, change", [
    ("нет настроек автотестов модуля", lambda document, form: (document["modules"][0].update(id=form), document["modules"][0].pop("test"))),
    ("замена уберёт", lambda document, form: document["modules"].append({**document["modules"][0], "id": form, "root": "left"}))], ids=["gets", "leaves"])
def test_a_module_that_leaves_or_gets_its_tests_does_not_print_its_id_that_is_a_secret(tmp_path: Path, form: str, said: str, change: Callable[[dict[str, Any], str], Any]) -> None:
    project = _project(tmp_path, lambda document: change(document, form))
    if said == "замена уберёт":  # a replacement is offered where the build tells everything
        (project / "pyproject.toml").write_text("[project]\nname = 'x'\ndependencies = ['pytest']\n", encoding="utf-8")
    rows = _ready(project, "python-pytest" if said == "замена уберёт" else None)
    assert said in rows and _clean(rows), rows


def test_the_module_to_name_for_code_after_the_file_does_not_print_a_secret(tmp_path: Path) -> None:
    documents = {"id": "root", "root": ".", "stack": {"language": "documents"}, "detected_from": ["docs/req.md"]}
    project = _project(tmp_path, lambda document: document.update(modules=[documents]))
    (project / TOKEN / "src").mkdir(parents=True)
    (project / TOKEN / "pyproject.toml").write_text("[project]\nname = 'x'\n", encoding="utf-8")
    (project / TOKEN / "src" / "m.py").write_text("X = 1\n", encoding="utf-8")
    [row] = scan_plan.foreign_stack_rows(documents, ["pyproject.toml", f"{TOKEN}/src/m.py"], project, f"{TOKEN}/src")
    assert "только документы" in row["message"] and _clean(_said(row)), row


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
@pytest.mark.parametrize("interpreter", [".venv/Scripts/python.exe", ".venv/bin/python"], ids=["windows", "linux"])  # of the other system: the file is offered anew, with a command
def test_a_module_named_on_the_command_line_that_is_a_secret_is_not_said_back(tmp_path: Path, form: str, interpreter: str) -> None:
    assert _clean(_ready(_project(tmp_path, lambda document: document["modules"][0]["test"].update(interpreter=interpreter)), module=form))


@pytest.mark.parametrize("form", FORMS)
def test_a_refusal_of_scan_over_the_levels_of_a_module_does_not_print_its_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str) -> None:
    project, out = _project(tmp_path, lambda document: document["modules"][0].update(id=form, test={**document["modules"][0]["test"], "level": "stand"})), []
    monkeypatch.setattr(run_pipeline, "_print", out.append)
    args = types.SimpleNamespace(project=str(project), module=None, target=None, docs=["docs/req.md"], profile="local-pilot-v1", new_run=True)
    assert run_pipeline.cmd_scan(args) == 2 and _clean(_said(out)) and "test_level_conflict" in _said(out)


@pytest.mark.parametrize("form", FORMS)
def test_the_question_about_a_module_does_not_print_its_id(form: str) -> None:
    said = [scan_plan._question_text([{"field": f"modules.{form}.{tail}", "options": [{"id": "pytest"}]}]) for tail in ("paths.source", "test.framework", "test.level")]
    assert _clean(_said(said))


@pytest.mark.parametrize("form", FORMS)
def test_the_derived_level_of_a_module_does_not_print_its_id(monkeypatch: pytest.MonkeyPatch, form: str) -> None:
    monkeypatch.setattr(execution_gate, "execution_available", lambda: True)
    module = {"id": form, "root": ".", "test": {"framework": "pytest"}}
    assert _clean(_said([skillsrc_manifest.level_derived_note(module), run_scan._module_warnings(module, None)]))


@pytest.mark.parametrize("form", FORMS)
def test_the_framework_taken_by_default_does_not_print_the_id_or_the_framework(tmp_path: Path, form: str) -> None:
    said = run_status._skillsrc_defaults(tmp_path, {"id": form, "stack": {"language": "python"}, "test": {"framework": form}})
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


@pytest.mark.parametrize("form", FORMS)
def test_an_id_a_person_asked_for_that_is_a_secret_is_not_said_back_by_the_check_of_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str) -> None:
    project = _project(tmp_path)
    asked = {"status": "preview", "_appended": form}
    monkeypatch.setattr(init_skillsrc, "ensure_skillsrc", lambda *_args, **_kwargs: asked)
    appended = scan_plan.check_skillsrc(project, form)
    monkeypatch.setattr(init_skillsrc, "ensure_skillsrc", lambda *_args, **_kwargs: {**asked, "status": "needs_input", "questions": [{"field": f"modules.{form}.paths.source"}]})
    assert _clean(_said([row["message"] for row in [*appended, *scan_plan.check_skillsrc(project, form)]]))


@pytest.mark.parametrize("form", FORMS)
def test_the_text_of_an_error_of_the_file_is_not_said_when_it_holds_a_secret(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str) -> None:
    project = _project(tmp_path)
    monkeypatch.setattr(init_skillsrc, "ensure_skillsrc", lambda *_args, **_kwargs: {"status": "error", "errors": ["source_root_invalid"], "_message": f"корень {form}", "_fix": "поправьте"})
    rows = scan_plan.check_skillsrc(project)
    assert _clean(_said(rows)) and rows[0]["message"].startswith(".skillsrc невалиден: <.skillsrc: текст ошибки разбора")


@pytest.mark.parametrize("form", FORMS)
def test_the_questions_of_a_file_that_is_not_there_are_not_said_when_they_hold_a_secret(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str) -> None:
    project = _project(tmp_path)
    (project / ".skillsrc").unlink()
    monkeypatch.setattr(init_skillsrc, "ensure_skillsrc", lambda *_args, **_kwargs: {"status": "error", "errors": [], "questions": [{"field": f"modules.{form}.x"}]})
    assert _clean(_said(scan_plan.check_skillsrc(project)))


@pytest.mark.parametrize("form", FORMS)
def test_an_error_of_the_file_that_scan_meets_is_not_said_when_it_holds_a_secret(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str) -> None:
    def boom(*_args: object, **_kwargs: object) -> None:
        raise ValueError(f"корень {form}")

    project = _project(tmp_path)
    monkeypatch.setattr(scan_plan, "check_skillsrc", boom)
    assert _clean(_ready(project))
    monkeypatch.undo()
    monkeypatch.setattr(scan_plan, "check_module", boom)
    assert _clean(_ready(project))


@pytest.mark.parametrize("form", FORMS)
def test_a_module_whose_root_is_no_folder_is_named_by_its_place_when_its_id_is_a_secret(tmp_path: Path, form: str) -> None:
    said = _ready(_project(tmp_path, _with(id=form, root="no-such-folder")))
    assert _clean(said) and "MODULE_ROOT_INVALID" in said


@pytest.mark.parametrize("form", FORMS)
def test_an_old_form_of_the_id_does_not_print_the_id_that_is_a_secret(tmp_path: Path, form: str) -> None:
    project = _project(tmp_path, _with(id=form, root="sub"))
    (project / "sub").mkdir()
    old = module_ids.legacy_module_id("sub")
    assert _clean(_ready(project, module=old))


@pytest.mark.parametrize("form", FORMS)
def test_a_module_found_twice_is_not_said_back_when_it_is_a_secret(form: str) -> None:
    with pytest.raises(skillsrc_manifest.SkillsrcError) as caught:
        skillsrc_manifest.select_module({"modules": [{"id": form}, {"id": form}]}, form)
    assert _clean(str(caught.value)) and caught.value.code == "module_ambiguous"


@pytest.mark.parametrize("form", FORMS)
def test_the_lowering_over_a_stand_does_not_print_the_id_that_is_a_secret(tmp_path: Path, form: str) -> None:
    [found] = scan_plan.lowering(tmp_path, {"id": form, "paths": {"context": ["app"]}, "stack": {"language": "python"}, "test": {"adapter_id": "pytest:selected-symbols-v1", "interpreter": "i"}})[:1]
    assert _clean(_said(found)) and found["id"] == "test:level"


@pytest.mark.parametrize("form", FORMS)
def test_the_row_of_the_level_of_a_module_over_a_stand_does_not_print_the_id_that_is_a_secret(form: str) -> None:
    row = scan_plan.check_test_level({"id": form, "paths": {"context": ["app"]}, "test": {"framework": "pytest"}})
    assert _clean(_said(row)) and row["level"] == "WARN" and row["id"] == "test:level"


@pytest.mark.parametrize("form", FORMS)
def test_a_value_no_shell_takes_is_not_said_back_when_it_is_a_secret(form: str) -> None:
    with pytest.raises(run_scan.HostStop) as caught:
        command_text.command_token(f"{form} ;")
    assert _clean(str(caught.value))


def test_a_value_no_shell_takes_is_said_as_it_was() -> None:
    with pytest.raises(run_scan.HostStop) as caught:
        command_text.command_token("a;b")
    assert "(в «a;b»)" in str(caught.value)


def test_a_module_that_is_a_secret_is_left_out_of_the_command_that_writes_the_file(tmp_path: Path) -> None:
    command = scan_plan._init_command(tmp_path, TOKEN)
    assert TOKEN not in command and "--module" not in command and '--module "python-pytest"' in scan_plan._init_command(tmp_path, "python-pytest")


# ---- the files a request names: said by the carrier, hidden where they are judged ---------------------------------------------------------

STEPS = [f"Test Script (Step-by-Step) - {name}" for name in ("Step", "Test Data", "Expected Result")]


def _csv(rows: list[list[str]]) -> bytes:
    out = io.StringIO(newline="")
    csv.writer(out).writerows(rows)
    return out.getvalue().encode()


@pytest.mark.parametrize("form", FORMS)
def test_a_header_that_is_a_secret_is_not_said_by_the_samples_of_style(tmp_path: Path, form: str) -> None:
    project = _project(tmp_path, lambda document: document.update(style={"samples": "s.csv"}))
    (project / "s.csv").write_bytes(_csv([[form, *STEPS], ["Вход", "x", "—", "ok"]]))
    with pytest.raises(run_scan.HostStop) as caught:
        run_scan._style_samples(project)
    assert _clean(_said([str(caught.value), caught.value.fix]))


@pytest.mark.parametrize("form", FORMS)
def test_a_header_that_is_a_secret_is_not_said_by_the_reference(tmp_path: Path, form: str) -> None:
    project = _project(tmp_path)
    (project / "s.csv").write_bytes(_csv([[form, *STEPS], ["Вход", "x", "—", "ok"]]))
    with pytest.raises(run_scan.HostStop) as caught:
        run_scan._reference_cases(project, "s.csv")
    assert _clean(_said([str(caught.value), caught.value.fix]))


@pytest.mark.parametrize("form", FORMS)
def test_a_cell_of_the_cases_that_is_a_secret_is_not_said_by_the_row_of_the_cases(tmp_path: Path, form: str) -> None:
    project = csv_project(tmp_path, csv_row(data=f"пароль {form}"))
    said = _said(ready.check(project, ["docs/req.md"], "local-pilot-v1", None, None, "cases/zephyr.csv")["checks"])
    assert _clean(said) and '"id": "cases"' in said
