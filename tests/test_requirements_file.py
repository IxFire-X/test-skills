"""``<run>/requirements.md``: after an accepted markup — one row per requirement with the line of the user's own document, cut by code, and what the run
does with it.  The runs here go by the public commands; the file only shows."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tests.helpers_project import BASE, openspec_entries, openspec_project
from tests.helpers_run import CSV, api_with_capsys, csv_project, csv_scan, marker_answer, openspec_scan, parts_run, submit_plan, submit_scope
from tools import pilot_state, requirement_lines, requirements_file, run_pipeline, scope_pause, stage_steps
from tools.build_context import build_context
from tools.context_marker_merge import REQUIREMENTS_PLACEHOLDER
from tools.requirement_lines import requirement_source, run_documents
from tools.run_journal import derive_state
from tools.run_report import write_report

DOC = "docs/requirements.md"
TEXT = ("# Требования\n\n"
        "FR-01. Телефон владельца — 10 цифр.\n"
        "FR-02. Поиск по фамилии должен работать корректно, TBD.\n"
        "FR-03. Список визитов —\nпо 5 на странице.\n\n"
        "## Вход\n\n"
        "Вход по паролю.\n")
ROWS = [("FR-01. Телефон владельца — 10 цифр.", f"{DOC}:3"), ("FR-02. Поиск по фамилии должен работать корректно, TBD.", f"{DOC}:4"),
        ("FR-03. Список визитов — по 5 на странице.", f"{DOC}:5"), ("Входить можно только по паролю.", f"{DOC}:8")]
GAP = "FR-03 — порядок визитов — сортировка списка — по какому полю сортировать?"
NO_SOURCES = "(none) — no authorized source files"

WHOLE = """# Требования, взятые в прогон

Строки ниже взяты кодом из ваших документов, какими они были в начале прогона (пароль в ячейке CSV с кейсами заменён на <пароль>), — это не пересказ модели. Файл только показывает разметку: прогон его не читает, правка файла ничего не меняет.

Что дальше: прогон ждёт вашего ответа — в части требований пробелы. Назовите агенту, какие исключить, или скажите «продолжай».

| Код | Строка документа | Где | Дальше |
|---|---|---|---|
| SREQ-0001 | FR-01. Телефон владельца — 10 цифр. | docs/requirements.md:3 | в кейсы |
| SREQ-0002 | FR-02. Поиск по фамилии должен работать корректно, TBD. | docs/requirements.md:4 | ждёт вашего решения: ожидаемый результат помечен неясным |
| SREQ-0003 | FR-03. Список визитов — по 5 на странице. | docs/requirements.md:5–6 | в кейсы |
| SREQ-0004 | Вход — Вход по паролю. | docs/requirements.md:8–10 | в кейсы |

Сверьте SREQ-0004: разметка записала требование не теми словами, что в документе, а кейсы пишутся по записи разметки.

Как записала разметка (это пересказ модели):
- SREQ-0004: «Входить можно только по паролю.»
"""


def _submit_marker(capsys: pytest.CaptureFixture[str], root: Path, rows: list[dict], warnings: list[str], source: str = NO_SOURCES) -> dict:
    code, out = api_with_capsys(capsys, ["prepare", "--run-root", str(root), "--stage", "context-marker:baseline"])
    assert code == 0, out
    Path(out["result"]["answer_slot"]).write_text(json.dumps({"schema_version": "5.0.0", "stage": "context-marker", "warnings": warnings,
        "artifacts": {"analytics_documentation": {"requirements": rows}, "source_code_and_diff": {"sources": [source]}}}, ensure_ascii=False), encoding="utf-8")
    code, out = api_with_capsys(capsys, ["submit", "--run-root", str(root), "--stage", "context-marker:baseline"])
    assert code == 0, out
    return out["result"]


def _scan(project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Path:
    (project / "docs").mkdir(parents=True, exist_ok=True)
    (project / DOC).write_bytes(TEXT.encode("utf-8"))
    root = Path(openspec_scan(project, monkeypatch, [DOC])["run_root"])
    capsys.readouterr()
    return root


def _rows(project: Path, marks: list[tuple[str, str]]) -> list[dict]:
    digest = "sha256:" + hashlib.sha256((project / DOC).read_bytes()).hexdigest()
    return [{"source_requirement_id": f"SREQ-{n:04d}", "display_order": n, "text": text, "provenance": [mark], "digest": digest}
            for n, (text, mark) in enumerate(marks, start=1)]


def _marked(project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], marks: list[tuple[str, str]] = ROWS,
            warnings: tuple[str, ...] = ()) -> tuple[Path, dict]:
    root = _scan(project, monkeypatch, capsys)
    return root, _submit_marker(capsys, root, _rows(project, marks), list(warnings))


def _file(root: Path) -> str:
    return (root / "requirements.md").read_text(encoding="utf-8")


def _table(root: Path) -> dict[str, tuple[str, ...]]:
    """code -> (the line of the document, the place, what is next)."""
    return {cells[0]: tuple(cells[1:]) for cells in (line[2:-2].split(" | ") for line in _file(root).splitlines() if line.startswith("| SREQ-"))}


def test_the_whole_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root, said = _marked(tmp_path, monkeypatch, capsys)
    assert said["requirements_file"] == str(root / "requirements.md")
    assert (root / "requirements.md").read_bytes() == WHOLE.encode("utf-8")


def test_a_row_without_a_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root, _said = _marked(tmp_path, monkeypatch, capsys, [("Без строки.", DOC), ("Пустая строка.", f"{DOC}:2")])
    assert _table(root) == {"SREQ-0001": (requirements_file.MISSING["no_line"], DOC, requirements_file.IN_CASES),
                            "SREQ-0002": (requirements_file.MISSING["empty"], f"{DOC}:2", requirements_file.IN_CASES)}


def test_a_run_quotes_the_document_of_a_task(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    task, line = "docs/to_do/task.md", "FR-01. Телефон владельца — 10 цифр."
    (tmp_path / "docs" / "to_do").mkdir(parents=True)
    (tmp_path / task).write_text(f"# Задача\n\n{line}\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("# Проект\n", encoding="utf-8")  # a project: the scan reads nothing of to_do to find its module
    root = Path(openspec_scan(tmp_path, monkeypatch, [task])["run_root"])  # a scan without --docs is refused (DOCS_REQUIRED): the task is named
    capsys.readouterr()
    digest = "sha256:" + hashlib.sha256((tmp_path / task).read_bytes()).hexdigest()
    row = {"source_requirement_id": "SREQ-0001", "display_order": 1, "text": line, "provenance": [f"{task}:3"], "digest": digest}
    _submit_marker(capsys, root, [row], [])
    assert _table(root)["SREQ-0001"] == (line, f"{task}:3", requirements_file.IN_CASES)


def test_an_openspec_row(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    project = openspec_project(tmp_path)
    (project / "docs").mkdir(parents=True, exist_ok=True)
    (project / "docs" / "note.md").write_text("A note about the owners page.\n", encoding="utf-8")
    root = Path(openspec_scan(project, monkeypatch, [BASE, "docs/note.md"])["run_root"])
    capsys.readouterr()
    rows = build_context(project, docs_snapshot=openspec_entries(project, [BASE]))["artifacts"]["analytics_documentation"]["requirements"]
    _submit_marker(capsys, root, rows, [], BASE + " — spec")
    assert _table(root)["SREQ-0001"] == ("Requirement: Create — Create an owner.", f"{BASE}:2–3", requirements_file.IN_CASES)
    assert "Сверьте" not in _file(root)


def test_a_scenario_cited_first_does_not_move_where_a_neighbour_ends(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / DOC).write_bytes("Телефон — 10 цифр.\nПоиск по фамилии.\n\n## Вход\n".encode("utf-8"))
    root = Path(openspec_scan(tmp_path, monkeypatch, [DOC])["run_root"])
    capsys.readouterr()
    rows = _rows(tmp_path, [("Телефон — 10 цифр.", f"{DOC}:1"), ("Поиск по фамилии.", f"{DOC}:2")])
    rows[1]["provenance"].insert(0, f"{DOC}:4 — #### Scenario: вход")  # the neighbour is quoted from line 2, so that is where the first one ends
    _submit_marker(capsys, root, rows, [])
    assert _table(root)["SREQ-0001"][:2] == ("Телефон — 10 цифр.", f"{DOC}:1")


def test_a_csv_row(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, scan = csv_scan(csv_project(tmp_path, CSV), monkeypatch)  # local-pilot-v1; the other tests are cases-only-v1
    assert code == 0, scan
    root = Path(scan["run_root"])
    capsys.readouterr()
    for stage in ("context-marker:requirements", "context-marker:batch-001"):
        code, out = api_with_capsys(capsys, ["prepare", "--run-root", str(root), "--stage", stage])
        assert code == 0, out
    Path(out["result"]["answer_slot"]).write_text(json.dumps({"schema_version": "5.0.0", "stage": "context-marker", "warnings": [],
        "artifacts": {"analytics_documentation": {"requirements": []},
                      "source_code_and_diff": {"sources": ["src/sample.py — combine склеивает два значения"]}}}, ensure_ascii=False), encoding="utf-8")
    code, out = api_with_capsys(capsys, ["submit", "--run-root", str(root), "--stage", "context-marker:batch-001"])
    assert code == 0 and out["result"]["requirements_file"], out
    assert _table(root)["SREQ-0001"] == ("Проверить, что combine соединяет значения через двоеточие", "cases/zephyr.csv, запись 2", requirements_file.IN_CASES)


def _cell_of(text: str, path: str = DOC) -> str:
    return requirements_file._cell({"path": path, "missing": None, "text": text})


def test_a_line_like_a_secret_is_not_shown() -> None:
    line = "Ключ стенда: " + "AKIA" + "ABCDEFGHIJKLMNOP"
    assert _cell_of("x" * requirements_file.CELL_LIMIT + " " + line) == requirements_file.HIDDEN


EXAMPLE = "jake" + "jake"  # the password of an example of a request
SECRET_LINES = {"signs in quotes": (DOC, 'Вход на стенд: password = "{}".'.format("P@ssw" + "0rd!2024")),
                "a key in quotes the format hides": (DOC, "Тело запроса: {{&quot;password&quot;: &quot;{}&quot;}}.".format(EXAMPLE)),
                "a key in quotes of a settings file": ("docs/stand.json", '"password": "{}",'.format(EXAMPLE))}


@pytest.mark.parametrize("kind", list(SECRET_LINES))
def test_a_line_the_inventory_would_call_a_secret_is_not_shown(kind: str) -> None:
    path, line = SECRET_LINES[kind]
    assert _cell_of(line, path) == requirements_file.HIDDEN


def test_an_example_of_a_request_in_a_document_is_shown() -> None:
    assert EXAMPLE in _cell_of('Тело запроса: {{"password": "{}"}}.'.format(EXAMPLE))  # the inventory leaves such a document to the model


def test_a_line_that_only_speaks_of_a_password_is_shown() -> None:
    assert _cell_of("Пароль не короче 8 символов, token выдаётся при входе.").startswith("Пароль не короче 8 символов")


def test_the_file_follows_the_scope(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root, _said = _marked(tmp_path, monkeypatch, capsys, warnings=(GAP,))
    assert requirements_file.NEXT_PAUSE in _file(root) and _table(root)["SREQ-0003"][2] == requirements_file.WAITING
    code, out = submit_scope(capsys, root, {"decision": "exclude", "excluded": ["SREQ-0003"], "reason": "потом"})
    assert code == 0 and out["result"]["requirements_file"], out  # the answer of the human is in the file before any plan
    assert requirements_file.NEXT_GOING in _file(root) and _table(root)["SREQ-0003"][2] == requirements_file.EXCLUDED
    code, out = submit_plan(capsys, root)
    assert code == 0 and out["result"]["requirements_file"], out
    assert requirements_file.NEXT_PLANNED in _file(root)
    assert [row[2] for row in _table(root).values()] == [requirements_file.IN_CASES, requirements_file.UNCLEAR, requirements_file.EXCLUDED, requirements_file.IN_CASES]


def test_a_run_left_by_abandon_says_it_stopped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root, _said = _marked(tmp_path, monkeypatch, capsys, warnings=(GAP,))
    before, printed = _table(root), []
    monkeypatch.setattr(run_pipeline, "_print", printed.append)
    assert run_pipeline.main(["finish", "--project", str(root.parents[1]), "--run", root.name, "--abandon", "LEFT_BEFORE_REVIEW"]) == 0
    assert printed[-1]["requirements_file"] == str(root / "requirements.md"), printed
    assert requirements_file.NEXT_STOPPED in _file(root).splitlines() and _table(root) == before  # the column «Дальше» as at the stop


def test_the_file_changes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root, _said = _marked(tmp_path, monkeypatch, capsys)
    assert submit_scope(capsys, root, {"decision": "continue"})[0] == 0  # the requirement the code leaves out (TBD) holds the pause: the human lets it go on
    (root / "requirements.md").write_text("| SREQ-9999 | своё | — | в кейсы |\n", encoding="utf-8")
    (root / "incoming" / "plan.json").write_text(json.dumps({"subject": "Клиника"}, ensure_ascii=False), encoding="utf-8")
    code, out = api_with_capsys(capsys, ["submit", "--run-root", str(root), "--stage", "plan", "--dry-run"])
    assert code == 0 and "requirements_file" not in out["result"] and "SREQ-9999" in _file(root), out
    code, out = submit_plan(capsys, root)
    assert code == 0, out
    assert "SREQ-9999" not in _file(root) and set(_table(root)) == {f"SREQ-{n:04d}" for n in range(1, 5)}
    assert not any(b"SREQ-9999" in path.read_bytes() for path in root.rglob("*.json*"))


def test_a_file_that_cannot_be_written_stops_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = _scan(tmp_path, monkeypatch, capsys)
    (root / "requirements.md").mkdir()
    said = _submit_marker(capsys, root, _rows(tmp_path, ROWS), [])
    assert said["requirements_file_error"] and "requirements_file" not in said
    assert submit_scope(capsys, root, {"decision": "continue"})[0] == 0
    code, out = submit_plan(capsys, root)
    assert code == 0 and out["result"]["requirements_file_error"], out


def test_a_part_with_others_still_to_answer_builds_no_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = parts_run(tmp_path)[0]  # three context receipts: requirements, three parts, a merge
    built: list[Path] = []
    monkeypatch.setattr(stage_steps, "write_requirements_file", lambda run: built.append(run) or {})
    code, out = api_with_capsys(capsys, ["prepare", "--run-root", str(root), "--stage", "context-marker:requirements"])
    assert code == 0, out
    Path(out["result"]["answer_slot"]).write_text(json.dumps(marker_answer([REQUIREMENTS_PLACEHOLDER]), ensure_ascii=False), encoding="utf-8")
    code, out = api_with_capsys(capsys, ["submit", "--run-root", str(root), "--stage", "context-marker:requirements"])
    assert code == 0 and not built, out


def test_the_file_reads_the_markup_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root, _said = _marked(tmp_path, monkeypatch, capsys)
    real, read = pilot_state.read_model_stage_artifact, []
    monkeypatch.setattr(pilot_state, "read_model_stage_artifact", lambda *args: read.append(args[2]) or real(*args))
    assert requirements_file.write_requirements_file(root)["requirements_file"] and read == ["context-marker:baseline"]  # before the plan


def test_a_recorded_decision_reads_the_schema_of_its_numbers_at_most_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root, _said = _marked(tmp_path, monkeypatch, capsys, warnings=(GAP,))
    code, out = submit_scope(capsys, root, {"decision": "continue"})
    assert code == 0, out
    attempt_id, real, read = str(derive_state(root)["attempts"][-1]["attempt_id"]), Path.read_text, []
    monkeypatch.setattr(Path, "read_text", lambda path, *args, **kwargs: (path.name == "batch-plan.schema.json" and read.append(1)) or real(path, *args, **kwargs))
    assert all(scope_pause.read_decision(root, attempt_id)["decision"] == "continue" for _ in range(3)) and len(read) <= 1


def test_a_changed_document_is_not_quoted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root, _said = _marked(tmp_path, monkeypatch, capsys)
    (tmp_path / DOC).write_bytes(TEXT.replace("10 цифр", "12 цифр").encode("utf-8"))
    code, out = api_with_capsys(capsys, ["submit", "--run-root", str(root), "--stage", "context-marker:baseline"])
    assert code == 2, out
    assert requirements_file.write_requirements_file(root)["requirements_file_error"]
    assert (root / "requirements.md").read_bytes() == WHOLE.encode("utf-8")  # the lines of the beginning of the run stay
    state = derive_state(root)
    assert run_documents(root, str(state["attempts"][-1]["attempt_id"]), state) == {DOC: None}
    assert requirement_source({"provenance": [f"{DOC}:3"]}, {}, unread=[DOC])["missing"] == "unreadable"


def test_a_list_item_and_a_table_row_are_lines_of_their_own() -> None:
    lines = ["- пункт первый;", "- пункт второй.", "| поле | правило |", "| имя | не пустое |"]
    documents = {DOC: "\n".join(lines).encode("utf-8")}
    assert [requirement_source({"provenance": [f"{DOC}:{line}"]}, documents)["lines"] for line in (1, 3)] == [(1, 1), (3, 3)]


def test_the_breaks_of_a_document_are_found_once(monkeypatch: pytest.MonkeyPatch) -> None:
    documents = {DOC: "Телефон — 10 цифр, один раз на документ.\n\nПоиск по фамилии.\n\nВход по паролю.\n".encode("utf-8")}
    real, asked = requirement_lines.counted_labels, []
    monkeypatch.setattr(requirement_lines, "counted_labels", lambda text: asked.append(1) or real(text))
    lines = [requirement_source({"provenance": [f"{DOC}:{line}"]}, documents)["lines"] for line in (1, 3, 5)]
    assert lines == [(1, 1), (3, 3), (5, 5)] and len(asked) <= 1


def test_the_report_names_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root, _said = _marked(tmp_path, monkeypatch, capsys)
    write_report(tmp_path, root.name)
    assert requirements_file.REPORT_LINE in (root / "report.md").read_text(encoding="utf-8").splitlines()
    (root / "requirements.md").unlink()
    write_report(tmp_path, root.name)
    assert requirements_file.REPORT_LINE not in (root / "report.md").read_text(encoding="utf-8")
