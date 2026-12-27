"""FaT-P3: ``--docs путь#Раздел`` — the inventory and the marker get one section of a Markdown file, with the line numbers
of the source file; no such heading is TASK_DOC_SECTION_MISSING with the headings of the file."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tests.test_first_run import _python_project
from tests.test_scan_guard import DOCS, _scan
from tools import doc_sections, run_scan

SPEC = (
    "# Аналитика\n"                   # 1
    "\n"                              # 2
    "вводный текст\n"                 # 3
    "\n"                              # 4
    "## Функциональные требования\n"  # 5
    "\n"                              # 6
    "REQ-1 Оплата картой.\n"          # 7
    "\n"                              # 8
    "```\n"                           # 9
    "## не заголовок, а код\n"        # 10
    "```\n"                           # 11
    "\n"                              # 12
    "### Возвраты\n"                  # 13
    "\n"                              # 14
    "REQ-2 Возврат средств.\n"        # 15
    "\n"                              # 16
    "## Нефункциональные требования\n"  # 17
    "\n"                              # 18
    "REQ-3 Ответ быстрее секунды.\n"  # 19
)
FUNCTIONAL = "Функциональные требования"


def test_a_section_runs_to_the_next_heading_of_the_same_or_a_higher_level() -> None:
    section = doc_sections.find_section(SPEC, FUNCTIONAL, "docs/a.md")
    assert (section.first, section.last, section.level) == (5, 16, 2)  # the ### subsection and the fenced "##" stay inside
    nested = doc_sections.find_section(SPEC, "Возвраты")
    assert (nested.first, nested.last) == (13, 16)
    top = doc_sections.find_section(SPEC, "Аналитика")
    assert (top.first, top.last) == (1, 19)


def test_the_view_keeps_the_source_line_numbers_and_empties_the_rest() -> None:
    section = doc_sections.find_section(SPEC, FUNCTIONAL)
    lines = doc_sections.view(SPEC, section, "docs/a.md").splitlines()
    source = SPEC.splitlines()
    assert len(lines) == len(source)
    assert all(lines[number - 1] == source[number - 1] for number in range(5, 17))  # the section line for line, same numbers
    assert lines[0].startswith("<!-- раздел «Функциональные требования» файла docs/a.md, строки 5–16")
    assert all(line == "" for line in lines[1:4]) and all(line == "" for line in lines[16:])
    assert "REQ-3" not in "".join(lines) and "вводный" not in "".join(lines)
    plain = doc_sections.view(SPEC, section, "docs/a.md", note=False).splitlines()
    assert plain[0] == "" and plain[4:16] == source[4:16]


def test_a_missing_heading_names_the_headings_of_the_file() -> None:
    with pytest.raises(doc_sections.SectionMissing) as stopped:
        doc_sections.find_section(SPEC, "Интеграции", "docs/a.md")
    message = str(stopped.value)
    assert stopped.value.code == "TASK_DOC_SECTION_MISSING" and message.startswith("TASK_DOC_SECTION_MISSING:")
    for title in ("Аналитика", FUNCTIONAL, "Возвраты", "Нефункциональные требования"):
        assert title in message
    assert "не заголовок" not in message  # a line inside a code fence is no heading
    assert doc_sections.find_section(SPEC, "  Функциональные   требования ").first == 5  # whitespace is not part of the title


def test_a_document_with_no_heading_the_package_reads_is_named_whole() -> None:  # № 171: an RST file has headings of its own, «заголовков нет» was not true
    with pytest.raises(doc_sections.SectionMissing) as stopped:
        doc_sections.find_section("Usage\n=====\n\nText.\n", "Usage", "docs/usage.rst")
    message, _, fix = str(stopped.value).partition("; fix: ")
    assert "разделы видны только в Markdown" in message and "заголовков нет" not in message
    assert fix == "назовите документ целиком — тот же путь в --docs, без #раздела"


def test_a_spec_splits_at_the_hash_unless_the_file_really_has_one(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "c#.md").write_text("x\n", encoding="utf-8")
    assert doc_sections.resolve_spec(tmp_path, "docs/a.md#Раздел  один") == ("docs/a.md", "Раздел один")
    assert doc_sections.resolve_spec(tmp_path, "docs/a.md") == ("docs/a.md", None)
    assert doc_sections.resolve_spec(tmp_path, "docs/c#.md") == ("docs/c#.md", None)


def _project_with_sections(tmp_path: Path) -> Path:
    project = _python_project(tmp_path, runtime=False)
    (project / DOCS).write_text(SPEC, encoding="utf-8")
    return project


def test_the_entry_of_a_section_holds_only_the_section_and_binds_it(tmp_path: Path) -> None:
    from tools.build_context import build_context
    from tools.run_scan import _docs_entries, _docs_projection

    project = _project_with_sections(tmp_path)
    whole, = _docs_entries(project, [DOCS])
    part, = _docs_entries(project, [f"{DOCS}#{FUNCTIONAL}"])
    assert part["path"] == whole["path"] == DOCS and part["section"] == FUNCTIONAL and part["lines"] == "5-16"
    assert part["sha256"] == "sha256:" + hashlib.sha256(part["content"].encode("utf-8")).hexdigest() != whole["sha256"]
    assert "REQ-3" not in part["content"] and "REQ-2" in part["content"]
    assert _docs_projection([part]) != _docs_projection([whole]) and _docs_projection([part])[0]["section"] == FUNCTIONAL
    # the code's inventory of the documents: only the section
    texts = [row["text"] for row in build_context(project, docs_snapshot=[part])["artifacts"]["analytics_documentation"]["requirements"]]
    assert any("REQ-1" in text for text in texts) and any("REQ-2" in text for text in texts)
    assert not any("REQ-3" in text or "вводный" in text for text in texts)


def test_a_file_with_two_different_sections_is_one_entry_and_with_the_whole_file_is_refused(tmp_path: Path) -> None:
    from tools.run_pipeline import HostStop, _docs_entries

    project = _project_with_sections(tmp_path)
    (both,) = _docs_entries(project, [f"{DOCS}#{FUNCTIONAL}", f"{DOCS}#Нефункциональные требования"])  # sections: several sections of one file are one entry
    assert "REQ-1" in both["content"] and "REQ-3" in both["content"]
    with pytest.raises(HostStop) as stopped:
        _docs_entries(project, [DOCS, f"{DOCS}#{FUNCTIONAL}"])
    assert stopped.value.code == "TASK_DOC_SECTION_CONFLICT"
    assert len(_docs_entries(project, [f"{DOCS}#{FUNCTIONAL}", f"{DOCS}#{FUNCTIONAL}"])) == 1


CODE_IN_A_LINE = "# Документ\n\n## Вход\n\n```GET /login```\n\nREQ-1 Вход.\n\n## Выход\n\nREQ-2 Выход.\n"


@pytest.mark.parametrize(("text", "found"), [
    (CODE_IN_A_LINE, ["Документ", "Вход", "Выход"]),
    ("# А\n```\n```js\n# код\n```\n# Б\n", ["А", "Б"]),  # a fence with a word closes nothing
    ("# А\n````\n```\n# код\n````\n# Б\n", ["А", "Б"]),
    ("# А\n~~~ a`b\n# код\n~~~\n# Б\n", ["А", "Б"]),
    ("# Doc\n## Sec1\n```json\n{}\n```python\n# Fake\nx = 1\n```\n## RealSec2\n", ["Doc", "Sec1", "RealSec2"]),
    ("# А\n- пункт\n    ```\n# код\n    ```\n# Б\n", ["А", "Б"]),
    ("# А\n1. ```sh\n   # код\n   ```\n# Б\n- пункт\n  ```\n  x\n  ```\n# В\n", ["А", "Б", "В"]),
    ("# А\n```\nкод\n# Б\n", ["А", "Б"])], ids=["code in a line", "a word after the fence", "a longer fence", "tildes", "another block inside", "in a list", "on the line of an item", "never closed"])
def test_the_headings_outside_the_blocks_of_code(text: str, found: list[str]) -> None:
    assert [title for _line, _level, title in doc_sections.headings(text)] == found


def test_a_block_of_code_ends_at_one_place_for_a_document_and_for_openspec() -> None:
    from tools import openspec_headings

    text = "## Requirements\n```json\n### Requirement: А\n```js\n### Requirement: Б\n```\n### Requirement: В\n```\n### Requirement: Г\n"
    plain = [line for line, _level, title in doc_sections.headings(text) if title.startswith("Requirement:")]
    assert plain == [item.line for item in openspec_headings.headings(text) if item.kind == "requirement"] == [7, 9]


@pytest.mark.parametrize(("text", "said"), [("# А\n\nREQ-1 Один.\n\n```\nкод\n\n# Б\n\nREQ-2 Два.\n", True), (CODE_IN_A_LINE, False)], ids=["never closed", "closed"])
def test_ready_and_scan_say_a_block_of_code_that_is_not_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str, said: bool) -> None:
    from tools.ready import check

    project = _project_with_sections(tmp_path)
    (project / DOCS).write_text(text, encoding="utf-8")
    rows = [row for row in check(project, [DOCS], "cases-only-v1")["checks"] if row["id"] == "docs:fence"]
    assert [(row["level"], row["message"]) for row in rows] == ([("WARN", f"В документе {DOCS}, строка 5, блок кода не закрыт: строки после него прочитаны как текст")] if said else [])
    code, payload = _scan(project, monkeypatch, docs=[DOCS])
    assert code == 0 and sum("блок кода не закрыт" in line for line in payload.get("warnings", [])) == said, payload.get("warnings")


LOST = "# Док\n\n## Sec1\n\n```json\n{}\n\n## Real2\n\nREQ-2 Два.\n\n```python\nx = 1\n```\n\n## Real3\n\nREQ-3 Три.\n"
HIDDEN = f"В документе {DOCS} блок кода со строки 5, похоже, не закрыт: внутри него остались заголовки «Real2» (строка 8), как разделы они не видны"


@pytest.mark.parametrize(("text", "said"), [
    (LOST, [HIDDEN]),
    (LOST.replace("```python", "```"), [HIDDEN, f"В документе {DOCS}, строка 14, блок кода не закрыт: строки после него прочитаны как текст"]),
    ("# Док\n\n## А\n\n```sh\n# ставим\n## и запускаем\nrun\n```\n\n## Б\n\nREQ-1 Один.\n", []),
    ("# Док\n\n## А\n\n````md\n## Пример\n```js\nx\n```\n````\n\n## Б\n\nREQ-1 Один.\n", []),
    (LOST.replace("## Real2", "# комментарий"), [])], ids=["another block inside", "a block of no word", "a closed example", "an example of a block", "a comment of the code"])
def test_the_headings_an_unclosed_block_took_are_named(tmp_path: Path, text: str, said: list[str]) -> None:
    from tools.ready import check

    project = _project_with_sections(tmp_path)
    (project / DOCS).write_text(text, encoding="utf-8")
    assert [row["message"] for row in check(project, [DOCS], "cases-only-v1")["checks"] if row["id"] == "docs:fence"] == said


@pytest.mark.parametrize("name", ["docs/blueprints.rst", "docs/BLUEPRINTS.RST"])
def test_a_title_underlined_with_backticks_in_restructuredtext_opens_no_block(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    """Live (№ 257, story 7): the document of Flask is right, and every scan asked the person to close a block of code in it."""
    from tools.ready import check

    project = _project_with_sections(tmp_path)
    (project / "docs").mkdir(exist_ok=True)
    (project / name).write_text("Blueprints\n==========\n\nREQ-1 One.\n\nStatic Files\n````````````\n\nREQ-2 Two.\n\nFolder\n``````\n\nREQ-3 Three.\n", encoding="utf-8")
    assert [row["message"] for row in check(project, [name], "cases-only-v1")["checks"] if row["id"] == "docs:fence"] == []
    code, payload = _scan(project, monkeypatch, docs=[name])
    assert code == 0 and not [line for line in payload.get("warnings", []) if "блок кода" in line], payload.get("warnings")


def test_code_in_a_line_opens_no_block_for_the_other_readers() -> None:
    from tools import doc_pictures, pause_text

    lines = CODE_IN_A_LINE.splitlines()
    assert pause_text._block_end(lines, 7, 7) is None and pause_text._block_end(["```", "a", "```js", "b", "```", "c"], 2, 2) == 5
    assert [line for _number, line in doc_pictures._visible("```\na\n```js\nb\n```\nв тексте")] == ["в тексте"]


def test_a_run_begun_by_the_former_reading_keeps_its_section(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.model_records import run_sections

    project = _project_with_sections(tmp_path)
    (project / DOCS).write_text(CODE_IN_A_LINE, encoding="utf-8")
    with monkeypatch.context() as patched:
        patched.setattr(doc_sections, "headings", lambda text, former=False, _read=doc_sections.headings: _read(text, True))
        code, begun = _scan(project, patched, docs=[f"{DOCS}#Вход"])
    assert code == 0, begun
    code, now = _scan(project, monkeypatch, docs=[f"{DOCS}#Вход"], new_run=True)
    assert code == 0, now
    ranges = [[(item.first, item.last) for item in run_sections(project, Path(scan["run_root"]), DOCS, CODE_IN_A_LINE, ["Вход"])] for scan in (begun, now)]
    assert ranges == [[(3, 11)], [(3, 8)]]


@pytest.mark.parametrize(("text", "named", "others"), [
    ("# Док\n## Глава\n### Раздел А\n#### А1\nR01\n#### А2\nR02\n", ["А1"], [(6, "А2", "Раздел А")]),
    ("# Док\n## Г1\n### А\n#### А1\n##### а\nR\n##### б\nR\n#### А2\nR\n### Б\nR\n## Г2\nR\n", ["а"], [(7, "б", "А1"), (9, "А2", "А"), (11, "Б", "Г1"), (13, "Г2", None)]),
    ("# Док\n## Г1\n### А\n#### А1\nR\n#### А2\nR\n", ["А"], [])], ids=["the fourth level", "at every level", "taken whole"])
def test_the_neighbours_of_a_section_are_named_at_every_level(text: str, named: list[str], others: list[tuple]) -> None:
    assert doc_sections.left_out_parts(text, [doc_sections.find_section(text, name) for name in named])[1] == others


@pytest.mark.parametrize(("pattern", "why"), [("[", "не читается как регулярное выражение, символ 1"), ("x?", "подходит к пустой строке")])
def test_a_bad_id_pattern_stops_ready_and_scan_before_a_run_exists(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pattern: str, why: str) -> None:
    from tools.ready import check

    project = _project_with_sections(tmp_path)
    settings = json.loads((project / ".skillsrc").read_text(encoding="utf-8"))
    (project / ".skillsrc").write_text(json.dumps({**settings, "requirements": {"id_pattern": pattern}}), encoding="utf-8")
    [row] = [row for row in check(project, [DOCS], "cases-only-v1")["checks"] if row["level"] == "STOP" and row["id"] != "pack"]  # the package of the tree has an older manifest
    assert row["id"] == "skillsrc" and "requirements.id_pattern" in row["message"] and why in row["message"] and "уберите ключ" in row["fix"], row
    code, payload = _scan(project, monkeypatch, docs=[DOCS])
    assert code == 2 and why in payload["detail"], payload
    assert not [path for path in (project / ".pilot-runs").glob("*") if len(path.name) == 32]


def test_a_missing_section_stops_the_scan_before_a_run_exists(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project_with_sections(tmp_path)
    code, payload = _scan(project, monkeypatch, docs=[f"{DOCS}#Интеграции"])
    assert code == 2 and payload["reason"] == "TASK_DOC_SECTION_MISSING", payload
    assert FUNCTIONAL in payload["detail"] and "fix" in payload
    assert not (project / ".pilot-runs").exists() or not any((project / ".pilot-runs").iterdir())


@pytest.mark.parametrize("second, said", [("Функциональные требования", True), ("Прочее", False)])
def test_the_scan_says_that_the_first_of_two_headings_of_one_title_is_taken(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, second: str, said: bool) -> None:
    project = _project_with_sections(tmp_path)
    document = project / DOCS
    text = document.read_text(encoding="utf-8").rstrip("\n")
    document.write_text(f"{text}\n\n## {second}\n\nREQ-9 Другое.\n", encoding="utf-8")
    code, payload = _scan(project, monkeypatch, docs=[f"{DOCS}#{FUNCTIONAL}"])
    again = len(text.split("\n")) + 2
    warnings = [text for text in payload.get("warnings", []) if "несколько заголовков" in text]
    assert code == 0 and warnings == ([f"В документе {DOCS} несколько заголовков «{FUNCTIONAL}», строки 5 и {again}: взят раздел со строки 5 (строки 5–16). "
                                       "Нужен другой — сделайте названия разными."] if said else []), payload.get("warnings")  # no chapter of its own over the second


TWINS = "# Документ\n\n## Заказ\n\n### Ошибки\n\nREQ-1 Один.\n\n## Оплата\n\n### Ошибки\n\nREQ-2 Два.\n\n## Возврат\n\n### Ошибки\n\nREQ-3 Три.\n"


def test_the_other_of_two_headings_is_reached_by_the_chapter_over_it(tmp_path: Path) -> None:
    from tools.ready import check

    project = _project_with_sections(tmp_path)
    (project / DOCS).write_text(TWINS, encoding="utf-8")
    [said] = run_scan.twin_heading_warnings(project, [f"{DOCS}#Ошибки"])
    assert said == (f"В документе {DOCS} несколько заголовков «Ошибки», строки 5, 11 и 17: взят раздел со строки 5 (строки 5–8). Нужен другой — назовите главу над ним: "
                    f'--docs "{DOCS}#Оплата" (строки 9–14), --docs "{DOCS}#Возврат" (строки 15–19); или сделайте названия разными.')
    [row] = [row for row in check(project, [f"{DOCS}#Ошибки"], "cases-only-v1")["checks"] if row["id"] == "docs:twin"]
    assert row["level"] == "WARN" and f"{row['message'].rstrip('.')}. {row['fix']}" == said, row
    assert not [row for row in check(project, [f"{DOCS}#Оплата"], "cases-only-v1")["checks"] if row["id"] == "docs:twin"]


def test_a_chapter_that_is_a_twin_itself_or_holds_the_first_too_is_not_advised(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text("## Заказ\n### Ошибки\nодин\n## Заказ\n### Ошибки\nдва\n", encoding="utf-8")
    (tmp_path / "b.md").write_text("## Заказ\n### Ошибки\nодин\n### Ошибки\nдва\n", encoding="utf-8")
    for name in ("a.md", "b.md"):
        [said] = run_scan.twin_heading_warnings(tmp_path, [f"{name}#Ошибки"])
        assert said.endswith("Нужен другой — сделайте названия разными."), said


def test_a_heading_that_reads_as_a_password_is_not_said(tmp_path: Path) -> None:
    title = "password: Qx7vRt9pLm2"
    (tmp_path / "spec.md").write_text(f"## {title}\n\nREQ-1 Один.\n\n## {title}\n\nREQ-2 Два.\n", encoding="utf-8")
    said = " ".join(run_scan.twin_heading_warnings(tmp_path, [f"spec.md#{title}"]))
    assert "<заголовок: значение скрыто>" in said and "Qx7vRt9pLm2" not in said

def test_the_scan_gives_the_model_the_view_as_the_requirements_and_the_file_whole_as_context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import pilot_state, step_size

    project = _project_with_sections(tmp_path)
    code, whole = _scan(project, monkeypatch)
    assert code == 0, whole
    whole_digest = json.loads((Path(whole["run_root"]) / "baselines" / next((Path(whole["run_root"]) / "baselines").iterdir()).name)
                              .read_text(encoding="utf-8"))["requirements"]["digest"]
    code, scan = _scan(project, monkeypatch, docs=[f"{DOCS}#{FUNCTIONAL}"], new_run=True)
    assert code == 0, scan
    run_root = Path(scan["run_root"])
    rows = scan["context_summary"]["document_sections"]
    assert [(row["path"], row["section"], row["lines"]) for row in rows] == [(DOCS, FUNCTIONAL, "5-16")]
    view = project / rows[0]["view"]
    assert view.is_file() and view.relative_to(run_root).parts[0] == "doc-sections"
    assert view.read_text(encoding="utf-8").splitlines()[6] == "REQ-1 Оплата картой."  # line 7 of the source file
    # the requirements step reads the view and the file beside it (the rest of the document is context: a question is not asked about what the next section says)
    assert step_size.journal_files(project, run_root.name, "context-marker:requirements", None) == [view, project / DOCS]
    state = pilot_state.derive_state(run_root)
    attempt_id = state["attempts"][-1]["attempt_id"]
    receipts = [pilot_state.read_context_selection(run_root, attempt_id, str(event["artifact_digest"]))
                for event in state["events"] if event["event_type"] == "CONTEXT_SELECTED"]
    assert DOCS in [item["project_path"] for receipt in receipts for item in receipt["files"]]
    baseline = json.loads(next((run_root / "baselines").iterdir()).read_text(encoding="utf-8"))
    assert baseline["requirements"]["digest"] != whole_digest  # the requirement digest binds the section
    manifest = json.loads((run_root / "run-manifest.json").read_text(encoding="utf-8"))
    assert manifest["scan_request"]["docs"] == [f"{DOCS}#{FUNCTIONAL}"]


def test_a_whole_file_scan_is_unchanged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project_with_sections(tmp_path)
    code, scan = _scan(project, monkeypatch)
    assert code == 0 and scan["context_summary"]["document_sections"] == []
    run_root = Path(scan["run_root"])
    from tools import step_size

    assert step_size.journal_files(project, run_root.name, "context-marker:requirements", None) == [project / DOCS]


def test_ready_checks_the_section_of_a_doc(tmp_path: Path) -> None:
    from tools.ready import check

    project = _project_with_sections(tmp_path)
    ok, = [row for row in check(project, [f"{DOCS}#{FUNCTIONAL}"], "cases-only-v1")["checks"] if row["id"].startswith("docs:") and row["id"] != "docs:section"]  # the row of the intro has its own tests
    assert ok["level"] == "OK" and "5–16" in ok["message"]
    missing, = [row for row in check(project, [f"{DOCS}#Интеграции"], "cases-only-v1")["checks"] if row["id"].startswith("docs:")]
    assert missing["level"] == "STOP" and FUNCTIONAL in missing["message"]


@pytest.mark.parametrize(("text", "named"), [
    ('# Требования\n```json\n{"a":1}\n## Вход\nREQ-1\n## Заказы\n```json\n{"id":1}\n```\n', ["Вход", "Заказы"]),  # no section is left outside: the levels of a title alone say nothing
    ("# Док\n```python\nx=1\n## Вход\n~~~markdown\n```\n~~~\n## Выход\n", ["Вход"]),  # the closing fence stands inside a block of the other sign
    ("# Док\n\n```sh\n## ставим\nrun\n```\n", []),  # as before: a closed example of a document with a title alone
    ("# Док\n\n```text\n~~~\n```\n\n## Вход\n", []),  # a line of the other sign is content where nothing below is left open
    ("# Док\n\n## А\n\n```text\n~~~\n## не раздел\n~~~\n```\n\n## Б\n", []),  # a closed block inside a block is content
], ids=["all sections inside", "closed inside the other sign", "a closed example", "a sign as content", "an example of a block"])
def test_a_heading_taken_by_a_doubted_block_is_named(text: str, named: list[str]) -> None:
    assert [title for _first, inside in doc_sections.hidden_headings(text) for _line, title in inside] == named


@pytest.mark.parametrize(("text", "found"), [
    ("# А\n<!--\n## Б\n-->\n## В\n", ["А", "В"]),  # a heading in a comment is none
    ("# А\n<!-- прим. -->\n## В\n", ["А", "В"]),  # as before
    ("# А\n<!-- черновик\n## Б\n", ["А", "Б"]),  # a comment no line closes is none
    ("# А\n```\n<!--\n```\n## Б\n-->\n", ["А", "Б"]),
    ("# А\nЗнак `<!--` открывает комментарий.\n## Б\n-->\n", ["А", "Б"]),
], ids=["in a comment", "below a comment", "never closed", "a sign in code", "a sign in the words"])
def test_a_heading_in_a_comment_is_no_section(text: str, found: list[str]) -> None:
    assert [title for _line, _level, title in doc_sections.headings(text)] == found
