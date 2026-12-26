"""c10, step 2, round 2: what the review of the stack found in the second step — a heading with a value like a password, the rows of ``ready`` that read what lies outside the project, the pause of
a run begun before the update, the answers the human has at a pause by a mark, the advice of ``docs:section`` that undid the one of ``docs:size``, and the small things.

Each test is red on the tip of round 1 (``aaa5f284``), but the few that guard what must stay (the refusals of a wrong form of the answer, a heading that is no secret, the section of terms as the advice)."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from tests.helpers_project import write
from tests.helpers_run import published_plan_of, record_scope, submit_plan, submit_scope
from tests.test_c10_ready_rows import GRADLE, PYTEST, _env, _rows
from tests.test_requirement_labels import DOC, _project
from tests.test_sections import _doc
from tests.test_unclear_questions import FIRST, _marked_run
from tools import ready, scope_pause
from tools.run_report import write_report

try:
    import _winapi  # the junction of Windows: no right is asked for it
except ImportError:
    _winapi = None

VALUE = "Zq9xK2mWp1"
TBD = "REQ-1 Размер страницы — TBD."
WHOLE_FILE = f"если там определения или общие условия, перенесите их в названный раздел или назовите файл целиком: --docs {DOC}"


def _section(tmp_path: Path, text: str, *specs: str) -> tuple[dict, list[dict]]:
    report = ready.check(_project(tmp_path, text), list(specs), "cases-only-v1")
    return report, [row for row in report["checks"] if row["id"] == "docs:section"]


def _link(link: Path, target: Path) -> None:
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        if _winapi is not None:
            _winapi.CreateJunction(str(target), str(link))
        else:
            os.symlink(target, link, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"no link can be made here: {error}")


# ---- blocker 1: a heading with a value like a password ---------------------------------------------------------------------------------------

def test_a_defining_heading_with_a_value_like_a_password_is_named_by_its_line_and_never_shown(tmp_path: Path) -> None:
    report, [row] = _section(tmp_path, f"# Сервис\n\nВступление.\n\n## Определения: password={VALUE}\n\nx\n\n## Сумма\n\nREQ-1 Сумма.\n", f"{DOC}#Сумма")
    assert VALUE not in json.dumps(report, ensure_ascii=False), row
    assert "заголовок в строке 5" in row["message"] and row["fix"] == WHOLE_FILE, row


def test_a_named_heading_with_a_value_like_a_password_is_not_put_in_the_form_of_the_advice(tmp_path: Path) -> None:
    _report, [row] = _section(tmp_path, f"# Сервис\n\n## Сумма password={VALUE}\n\nREQ-1 Сумма.\n\n## Общие правила\n\nA01. Ошибка.\n", f"{DOC}#Сумма password={VALUE}")  # the docs row says the heading the person typed
    assert VALUE not in json.dumps(row, ensure_ascii=False), row
    assert "«Общие правила»" in row["message"] and row["fix"] == WHOLE_FILE, row


def test_a_title_with_a_value_like_a_password_is_not_the_section_the_advice_names(tmp_path: Path) -> None:
    report, [row] = _section(tmp_path, f"# Сервис password: {VALUE}\n\nВступление.\n\n## Сумма\n\nREQ-1 Сумма.\n", f"{DOC}#Сумма")
    assert VALUE not in json.dumps(report, ensure_ascii=False), row


# ---- blocker 2: the row of xdist reads nothing outside the project --------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["outside.pth", "__editable__.app-1.0.pth", "pywin32.pth"])
def test_a_pth_file_of_the_environment_is_not_read_and_the_row_says_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    write(tmp_path, "pyproject.toml", '[tool.pytest.ini_options]\naddopts = "-n auto"\n')
    _env(tmp_path)
    write(tmp_path, f".venv/Lib/site-packages/{name}", "src\n")
    real = Path.read_text

    def spy(self: Path, *args: object, **kwargs: object) -> str:
        assert self.suffix != ".pth", f"{self} was read"
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", spy)
    assert _rows(tmp_path, PYTEST, "xdist_rows") == []


@pytest.mark.parametrize("name", ["distutils-precedence.pth", "_virtualenv.pth"])
def test_the_service_pth_files_every_venv_has_do_not_silence_the_row(tmp_path: Path, name: str) -> None:
    write(tmp_path, "pyproject.toml", '[tool.pytest.ini_options]\naddopts = "-n auto"\n')
    _env(tmp_path)
    write(tmp_path, f".venv/Lib/site-packages/{name}", "import _virtualenv\n")
    assert len(_rows(tmp_path, PYTEST, "xdist_rows")) == 1


def test_an_environment_reached_through_a_link_says_nothing(tmp_path: Path) -> None:
    project, outside = tmp_path / "project", tmp_path / "outside"
    write(project, "pyproject.toml", '[tool.pytest.ini_options]\naddopts = "-n auto"\n')
    write(project, ".venv/pyvenv.cfg", "include-system-site-packages = false\n")
    write(outside, "site-packages/pytest/__init__.py", "")
    _link(project / ".venv" / "Lib", outside)
    assert _rows(project, PYTEST, "xdist_rows") == []


def test_nothing_below_a_link_to_the_environment_is_touched_to_say_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, outside = tmp_path / "project", tmp_path / "outside"
    write(project, "pyproject.toml", '[tool.pytest.ini_options]\naddopts = "-n auto"\n')
    write(outside, "pyvenv.cfg", "include-system-site-packages = false\n")
    write(outside, "Lib/site-packages/pytest/__init__.py", "")
    link = project / ".venv"
    _link(link, outside)
    seen: list[str] = []
    for owner, name in ((os.path, "lexists"), (Path, "read_text"), (Path, "glob"), (Path, "is_dir"), (Path, "exists")):
        real = getattr(owner, name)
        monkeypatch.setattr(owner, name, lambda *args, _real=real, **kwargs: (seen.append(str(args[0])), _real(*args, **kwargs))[1])
    assert _rows(project, PYTEST, "xdist_rows") == []
    assert [path for path in seen if path.startswith(str(link) + os.sep)] == []  # the link itself is looked at (lstat); what lies behind it is not


def test_a_part_of_the_path_that_is_dotdot_is_refused_before_it_is_looked_at(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = tmp_path / "project"
    (project / "a").mkdir(parents=True)
    looked: list[str] = []
    real = Path.lstat
    monkeypatch.setattr(Path, "lstat", lambda self, *args, **kwargs: (looked.append(self.name), real(self, *args, **kwargs))[1])
    assert ready._plain(project / "a" / ".." / ".." / "x", project) is False
    assert ".." not in looked and looked == ["a"], looked


def test_an_environment_whose_config_is_not_text_says_nothing_and_does_not_fail(tmp_path: Path) -> None:
    write(tmp_path, "pyproject.toml", '[tool.pytest.ini_options]\naddopts = "-n auto"\n')
    _env(tmp_path)
    (tmp_path / ".venv" / "pyvenv.cfg").write_bytes(b"home = \xff\xfe\x80\n")
    assert _rows(tmp_path, PYTEST, "xdist_rows") == []


def test_an_environment_that_cannot_be_read_says_nothing_and_does_not_fail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, "pyproject.toml", '[tool.pytest.ini_options]\naddopts = "-n auto"\n')
    _env(tmp_path)

    def refuse(self: Path, *args: object, **kwargs: object) -> None:
        raise PermissionError(13, "no logon", str(self))

    monkeypatch.setattr(Path, "glob", refuse)
    assert _rows(tmp_path, PYTEST, "xdist_rows") == []


# ---- 7, 9: the file pytest reads, and a file that is no table ------------------------------------------------------------------------------------

@pytest.mark.parametrize("files", [
    {"pytest.ini": "[pytest]\nminversion = 7\n", "pyproject.toml": '[tool.pytest.ini_options]\naddopts = "-n auto"\n'},  # pytest.ini wins, even where it has no addopts
    {"pyproject.toml": '[tool.pytest.ini_options]\nminversion = "7"\n', "tox.ini": "[pytest]\naddopts = -n 2\n"},
    {"tox.ini": "[pytest]\nminversion = 7\n", "setup.cfg": "[tool:pytest]\naddopts = -n 2\n"},
])
def test_the_first_file_that_has_the_section_of_pytest_decides_even_without_addopts(tmp_path: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        write(tmp_path, name, text)
    _env(tmp_path)
    assert _rows(tmp_path, PYTEST, "xdist_rows") == []


@pytest.mark.parametrize("files, taken", [
    ({"pyproject.toml": '[project]\nname = "a"\n', "tox.ini": "[pytest]\naddopts = -n 2\n"}, "tox.ini"),  # no section of pytest in pyproject
    ({"tox.ini": "[tox]\nenvlist = py\n", "setup.cfg": "[tool:pytest]\naddopts = -n 2\n"}, "setup.cfg"),
])
def test_a_file_without_the_section_of_pytest_is_passed_over(tmp_path: Path, files: dict[str, str], taken: str) -> None:
    for name, text in files.items():
        write(tmp_path, name, text)
    _env(tmp_path)
    assert f"({taken}: addopts)" in _rows(tmp_path, PYTEST, "xdist_rows")[0]["message"]


@pytest.mark.parametrize("text", ["tool = 5\n", "[tool]\npytest = 'x'\n", "[tool.pytest]\nini_options = 5\n", '[tool.pytest.ini_options]\naddopts = 5\n'])
def test_a_pyproject_whose_pytest_is_no_table_has_no_section_and_does_not_fail(tmp_path: Path, text: str) -> None:
    write(tmp_path, "pyproject.toml", text)
    _env(tmp_path)
    assert _rows(tmp_path, PYTEST, "xdist_rows") == []


def test_a_settings_file_that_is_a_link_is_not_read_and_stops_the_search(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, "pytest.ini", "[pytest]\naddopts = -n auto\n")
    write(tmp_path, "pyproject.toml", '[tool.pytest.ini_options]\naddopts = "-n auto"\n')
    _env(tmp_path)
    assert len(_rows(tmp_path, PYTEST, "xdist_rows")) == 1  # the same settings, plain files: the row
    real = ready._plain
    monkeypatch.setattr(ready, "_plain", lambda path, project: path.name != "pytest.ini" and real(path, project))
    assert _rows(tmp_path, PYTEST, "xdist_rows") == []  # pytest.ini is a link: not read, and the file after it is not the one pytest reads


def test_an_environment_named_by_a_path_that_leaves_the_project_says_nothing(tmp_path: Path) -> None:
    project = tmp_path / "project"
    write(project, "pyproject.toml", '[tool.pytest.ini_options]\naddopts = "-n auto"\n')
    write(tmp_path, "outside/pyvenv.cfg", "include-system-site-packages = false\n")
    write(tmp_path, "outside/Lib/site-packages/pytest/__init__.py", "")
    module = {**PYTEST, "test": {"framework": "pytest", "interpreter": "../outside/Scripts/python.exe"}}
    assert _rows(project, module, "xdist_rows") == []


# ---- 10: the JDK ------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("build", [
    "kotlin {\n    // jvmToolchain(17)\n}\n",
    "kotlin {\n    /* jvmToolchain(17) */\n}\n",
    "/*\nkotlin {\n    jvmToolchain(17)\n}\n*/\n",
])
def test_a_toolchain_in_a_comment_is_no_setting(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, build: str) -> None:
    write(tmp_path, "build.gradle.kts", build)
    monkeypatch.setenv("JAVA_HOME", str(tmp_path / "jdk-24"))
    assert _rows(tmp_path, GRADLE, "jdk_rows") == []


def test_a_toolchain_after_a_comment_of_the_same_file_is_still_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, "build.gradle.kts", "/* the old one: jvmToolchain(11) */\nkotlin {\n    jvmToolchain(17) // now\n}\n")
    monkeypatch.setenv("JAVA_HOME", str(tmp_path / "jdk-24"))
    assert _rows(tmp_path, GRADLE, "jdk_rows")[0]["message"].startswith("сборка просит JDK 17 (build.gradle.kts: jvmToolchain(17))")


@pytest.mark.parametrize("folder, major", [("v11-temurin-17", 17), ("build-3-jdk-21", 21), ("amazon-corretto-17.0.9_8", 17), ("zulu17.44.17-ca-jdk17.0.8", 17), ("17", 17)])
def test_the_number_of_the_jdk_is_the_one_after_the_word_of_a_jdk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, folder: str, major: int) -> None:
    write(tmp_path, "build.gradle.kts", "kotlin { jvmToolchain(11) }\n")
    monkeypatch.setenv("JAVA_HOME", str(tmp_path / folder))
    assert f"а в JAVA_HOME — JDK {major} (" in _rows(tmp_path, GRADLE, "jdk_rows")[0]["message"]


@pytest.mark.parametrize("folder", ["app-8-17", "build-17-2", "tools-11-21-x"])
def test_several_numbers_and_no_word_of_a_jdk_say_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, folder: str) -> None:
    write(tmp_path, "build.gradle.kts", "kotlin { jvmToolchain(11) }\n")
    monkeypatch.setenv("JAVA_HOME", str(tmp_path / folder))
    assert _rows(tmp_path, GRADLE, "jdk_rows") == []


def test_a_toolchain_without_brackets_is_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, "build.gradle", "kotlin {\n    jvmToolchain 17\n}\n")
    monkeypatch.setenv("JAVA_HOME", str(tmp_path / "jdk-24"))
    assert _rows(tmp_path, GRADLE, "jdk_rows")[0]["message"].startswith("сборка просит JDK 17 (build.gradle: jvmToolchain 17)")


# ---- 6: the advice of docs:section does not undo the one of docs:size -----------------------------------------------------------------------------

def test_the_advice_never_names_a_section_that_holds_the_named_one(tmp_path: Path) -> None:
    _report, [row] = _section(tmp_path, _doc(5, 5, 5), f"{DOC}#1. Глава 1")
    assert row["message"] == f"из {DOC} требования возьмутся только из названных разделов; не вошли: вступление (строка 3), «2. Глава 2», «3. Глава 3»", row  # the title of the document is not one of them
    assert "«Требования»" not in row["message"] and row["fix"].startswith("если в них есть нужные требования"), row


def test_the_chapters_of_the_first_level_have_no_intro_but_the_text_before_the_first_heading(tmp_path: Path) -> None:
    chapters = "".join(f"# Раздел {number}\n\n{number}.1. Действие.\n\n{number}.2. Действие.\n\n" for number in (1, 2, 3, 4))
    [row] = _section(tmp_path, chapters, f"{DOC}#Раздел 2")[1]
    assert row["message"] == f"из {DOC} требования возьмутся только из названных разделов; не вошли: «Раздел 1», «Раздел 3», «Раздел 4»", row
    (tmp_path / "second").mkdir()
    [row] = _section(tmp_path / "second", "Версия 1.2\n\n" + chapters, f"{DOC}#Раздел 2")[1]
    assert row["message"] == f"из {DOC} требования возьмутся только из названных разделов; не вошли: вступление (строка 1), «Раздел 1», «Раздел 3», «Раздел 4»", row


# ---- 11: the archive ---------------------------------------------------------------------------------------------------------------------------

def test_the_advice_of_an_archive_without_cases_has_the_second_way_out() -> None:
    from tools import fixes

    assert fixes.fix_for("OPENSPEC_SOURCE_CONFLICT", "archive-without-cases") == "добавьте --cases <CSV кейсов этого изменения>, остальные --docs оставьте, или уберите архив из --docs"


# ---- 3, 8: a run begun before the update ---------------------------------------------------------------------------------------------------------

def _published_before_the_update(root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    """The plan of a package that did not cut a requirement for its TBD: published with no answer of the human and no cut."""
    with monkeypatch.context() as patch:
        patch.setattr(scope_pause, "cut_rows", lambda *args, **kwargs: [])
        assert submit_plan(capsys, root)[0] == 0


def test_a_published_plan_closes_the_question_of_the_scope(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import run_status

    root, attempt_id = _marked_run(tmp_path, TBD)
    assert scope_pause.scope_state(root, attempt_id)["pending"] is True and run_status._scope_pause(root, attempt_id) is not None  # no plan: the pause
    _published_before_the_update(root, capsys, monkeypatch)
    state = scope_pause.scope_state(root, attempt_id)
    assert state["pending"] is False and len(state["gaps"]) == 1, state
    assert run_status._scope_pause(root, attempt_id) is None  # what the next step of status is taken from: the batches, not a scope no answer can reach


def test_the_report_of_a_plan_published_before_the_update_says_the_pause_was_not_set(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    root, _attempt = _marked_run(tmp_path, TBD)
    _published_before_the_update(root, capsys, monkeypatch)
    write_report(root.parent.parent, root.name)
    text = (root / "report.md").read_text(encoding="utf-8")
    assert "ответ человека: пауза не ставилась: план опубликован до обновления пакета" in text and "scan --no-pause" not in text, text


def test_the_report_says_the_flag_only_where_the_flag_was_given(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    root, _attempt = _marked_run(tmp_path, TBD)
    monkeypatch.setattr(scope_pause, "_request", lambda _root: {"no_pause": True})
    assert submit_plan(capsys, root)[0] == 0
    write_report(root.parent.parent, root.name)
    assert "ответ человека: без остановки (scan --no-pause)" in (root / "report.md").read_text(encoding="utf-8")


def test_the_line_of_the_unclear_requirements_does_not_say_the_run_did_not_stop_beside_the_answer_of_the_human(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, attempt_id = _marked_run(tmp_path, TBD)
    record_scope(root, attempt_id, excluded=[], reason=None, proceed=True)
    assert submit_plan(capsys, root)[0] == 0
    write_report(root.parent.parent, root.name)
    text = (root / "report.md").read_text(encoding="utf-8")
    assert f"- без кейса: 1 требование ({FIRST}) — ожидаемый результат не задан; строка документа не прочитана у {FIRST}; вопросы аналитику — questions-for-analyst.md\n" in text, text
    assert "прогон не останавливался" not in text


# ---- 4: no answer hides the question of the analyst -----------------------------------------------------------------------------------------------

def test_a_requirement_the_human_left_out_keeps_its_question_and_its_place_on_the_first_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, attempt_id = _marked_run(tmp_path, TBD)
    record_scope(root, attempt_id, excluded=[FIRST], reason="не в этом релизе", proceed=False)
    assert submit_plan(capsys, root)[0] == 0
    write_report(root.parent.parent, root.name)
    assert "TBD" in (root / "questions-for-analyst.md").read_text(encoding="utf-8")
    assert f"Охват 1 из 2 записей разметки: {FIRST} вынесено — в записи разметки «TBD» (строки документа не прочитаны)." in (root / "report.md").read_text(encoding="utf-8").splitlines()[:6]


def test_a_requirement_with_no_mark_the_human_left_out_is_not_on_the_line_of_the_marks(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, attempt_id = _marked_run(tmp_path, "REQ-1 Размер страницы — 10.")
    record_scope(root, attempt_id, excluded=[FIRST], reason="не в этом релизе", proceed=False)
    assert submit_plan(capsys, root)[0] == 0
    write_report(root.parent.parent, root.name)
    assert "Охват" not in "\n".join((root / "report.md").read_text(encoding="utf-8").splitlines()[:6])


# ---- 5: the third answer: the word of the product -----------------------------------------------------------------------------------------------

ASKED = (f"{FIRST}: в записи разметки «TBD» (строка документа не прочитана) — похоже, результат не задан, кейса не будет. "
         "Так и оставить, уточнить в документе или это слово продукта и кейс нужен?")
KEEP = {"decision": "continue", "keep": [FIRST]}


def test_the_question_of_a_pause_by_a_mark_offers_the_word_of_the_product(tmp_path: Path) -> None:
    root, attempt_id = _marked_run(tmp_path, TBD)
    assert [row["warning"] for row in scope_pause.scope_state(root, attempt_id)["gaps"]] == [ASKED]
    assert "keep" in scope_pause.FORMS and "keep" in scope_pause.pending_fix()


def test_a_kept_requirement_is_not_cut_and_the_pause_is_answered(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, attempt_id = _marked_run(tmp_path, TBD)
    code, out = submit_scope(capsys, root, KEEP)
    assert code == 0 and out["result"]["keep"] == [FIRST], out
    state = scope_pause.scope_state(root, attempt_id)
    assert state["pending"] is False and state["gaps"] == [], state
    assert submit_plan(capsys, root)[0] == 0
    plan = published_plan_of(root, attempt_id)
    assert "out_of_scope" not in plan and FIRST in [item for batch in plan["batches"] for item in batch["owned_source_requirement_ids"]], plan
    write_report(root.parent.parent, root.name)
    assert f"ответ человека: продолжить как есть; слово продукта, кейс нужен: {FIRST}" in (root / "report.md").read_text(encoding="utf-8")


def test_the_keep_of_a_requirement_the_code_did_not_cut_or_does_not_know_is_refused_with_a_code(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, _attempt = _marked_run(tmp_path, TBD)
    for ids in (["SREQ-batch-a-002"], ["SREQ-9999"], [FIRST, "SREQ-9999"]):
        code, refused = submit_scope(capsys, root, {"decision": "continue", "keep": ids})
        assert code != 0 and refused["code"] == "SCOPE_UNKNOWN_REQUIREMENT", refused
    assert scope_pause.scope_state(root, _attempt)["decision"] is None


@pytest.mark.parametrize("answer", [
    {"decision": "continue", "keep": []},
    {"decision": "continue", "keep": FIRST},
    {"decision": "continue", "keep": [FIRST], "reason": "x"},
    {"decision": "exclude", "excluded": ["SREQ-batch-a-002"], "reason": "x", "keep": [FIRST]},
])
def test_the_third_form_is_only_continue_with_a_list_of_requirements(tmp_path: Path, capsys: pytest.CaptureFixture[str], answer: dict) -> None:
    root, _attempt = _marked_run(tmp_path, TBD)
    code, refused = submit_scope(capsys, root, answer)
    assert code != 0 and refused["code"] == "SCOPE_ANSWER_INVALID", refused


def test_the_kept_requirement_is_in_the_file_of_requirements_as_one_in_cases_with_a_question(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.test_requirements_file import _marked, _table
    from tools import requirements_file

    root, _said = _marked(tmp_path, monkeypatch, capsys)
    assert submit_scope(capsys, root, {"decision": "continue", "keep": ["SREQ-0002"]})[0] == 0
    assert _table(root)["SREQ-0002"][2] == requirements_file.ASKED  # it has its cases; no answer hides the question of the analyst


@pytest.mark.parametrize("text", ["Код TBD-12 отображается в карточке.", "Задача TBC-7 закрыта.", "Номер TBD-0 не меняется."])
def test_a_number_of_a_ticket_with_the_letters_of_a_mark_is_no_mark(text: str) -> None:
    assert scope_pause._cut_mark(text) is None and scope_pause.mark_of(text) is None


@pytest.mark.parametrize("text, mark", [("Размер страницы — TBD.", "TBD"), ("Размер — TBC, уточнить позже.", "TBC"), ("Размер TBD - уточнить.", "TBD"), ("Размер (TBD-)", "TBD")])
def test_the_letters_of_a_mark_with_no_digit_right_after_a_hyphen_are_still_a_mark(text: str, mark: str) -> None:
    assert scope_pause._cut_mark(text) == mark


# ---- 12: the words of the pause --------------------------------------------------------------------------------------------------------------------

def test_the_refusal_of_the_pause_says_the_code_cut_the_requirement(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, _attempt = _marked_run(tmp_path, TBD)
    code, refusal = submit_plan(capsys, root)
    assert code != 0 and refusal["code"] == "SCOPE_PENDING", refusal
    assert "код вынес из плана требований: 1" in refusal["message"] and "разметка оставила" not in refusal["message"], refusal["message"]


def test_a_gap_of_the_marker_is_still_said_as_the_marker_left_it(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    gap = "REQ-2 сценарий (docs/feature.md#pay) — нет наблюдаемого канала — блокирует проверку оплаты — как проверить оплату?"
    root, _attempt = _marked_run(tmp_path, "REQ-1 Размер страницы — 10.", warnings=[gap.replace("REQ-2", "SREQ-batch-a-002")])
    code, refusal = submit_plan(capsys, root)
    assert code != 0 and "разметка оставила 1 требований без наблюдаемого канала или другого пробела" in refusal["message"], refusal["message"]


def test_the_file_of_requirements_marks_the_row_the_pause_asks_about(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.test_requirements_file import _marked, _table
    from tools import requirements_file

    root, _said = _marked(tmp_path, monkeypatch, capsys)
    assert _table(root)["SREQ-0002"][2] == requirements_file.WAITING_CUT, _table(root)
    assert requirements_file.WAITING_CUT.startswith("ждёт вашего решения")
