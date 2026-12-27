"""One password in every word the model writes in a real run of cases, and neither the report, the questions, the list of requirements nor an answer of a command
shows it.  The cases are the artefact, a value in a test is the test's: the files of the set hold it, and the page of the acceptance shows the cases as those files do."""
from __future__ import annotations

import contextlib
import csv
import io
import json
from pathlib import Path

import pytest

from tests import helpers_review, test_profile_flows as flows
from tests.helpers_canon import refresh_digest
from tests.test_asked_without_case import _batch
from tools import cases_import, run_pipeline

WORD = "Qwerty" + "123!x"
SAID = f"password={WORD}"


def _poisoned_marker(value: object) -> object:
    if isinstance(value, dict) and value.get("stage") == "context-marker":
        value["warnings"] = [f"REQ-1 {SAID} (docs/requirements.md:3) — нет срока {SAID} — блокирует проверку {SAID} — какой срок {SAID}?", f"Замечание разметки — {SAID}",
                             f"SREQ-0002: расхождение кода и документа: срок {SAID} — по документу: {SAID}; по коду: {SAID}; почему: {SAID}; места: src/sample.py {SAID}"]
    return value


def _poisoned_case(case: dict) -> None:
    case["title"] += f" {SAID}"
    case["objective"] += f" {SAID}"
    case["preconditions"] = [f"Пользователь создан, {SAID}."]
    for step in case["steps"]:
        step["action"] += f" {SAID}"


@pytest.fixture(scope="module")
def seen(cases_only_pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict[str, str]:
    """``{where: text}`` of everything a person reads of the run."""
    with pytest.MonkeyPatch.context() as patch:
        put, verdict = flows._put, helpers_review.verdict_file
        patch.setattr(flows, "_put", lambda path, value: put(path, _poisoned_marker(value)))

        def noted(run: dict, *more: object) -> str:
            path = verdict(run, *more)
            answer = json.loads(Path(path).read_bytes())
            answer["artifacts"]["validation_report"]["findings"] = [helpers_review.finding("INFO", run["noted"], f"Проверьте {SAID} в шаге.")]
            Path(path).write_text(json.dumps(answer, ensure_ascii=False), encoding="utf-8")
            return path

        patch.setattr(helpers_review, "verdict_file", noted)
        run = flows._front(cases_only_pack, tmp_path_factory.mktemp("said"), "cases-only-v1", requirements=5, gap=True)
        plan, context = (json.loads(Path(run[key]).read_bytes()) for key in ("plan", "context"))
        for index, path in enumerate(run["fragments"]):
            fragment = _batch(plan, context, index, canon=2, cased=[1], asked=[(2,)], question=f"Что вернуть при {SAID}?") if index == 0 else json.loads(Path(path).read_bytes())
            for case in fragment["test_cases"]:
                _poisoned_case(case)
            refresh_digest(fragment)
            Path(path).write_bytes(json.dumps(fragment, ensure_ascii=False).encode("utf-8"))
            run.setdefault("noted", [fragment["test_cases"][0]["case_id"]])
        flows._cases_to_effective(cases_only_pack, run)
    project, root = run["project"], run["run_root"]
    found = {}
    for command in ("status", "finish", "report", "status"):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            run_pipeline.main([command, "--project", str(project), "--run", root.name])
        found[f"{command} {len(found)}"] = out.getvalue()
    for path in [*root.glob("*.md"), root / "report.json", *root.glob("*.html")]:
        found[path.name] = path.read_text(encoding="utf-8")
    [page], [table] = (root / "published").glob("*.priemka.html"), (root / "published").glob("*.zephyr-scale.csv")
    found["page"], found["csv"] = page.read_text(encoding="utf-8"), table.read_bytes().decode("utf-8-sig")
    return found


def test_no_password_in_what_a_person_reads(seen: dict[str, str]) -> None:
    said = {name: text for name, text in seen.items() if name not in ("page", "csv")}
    assert {"report.md", "questions-for-analyst.md", "requirements.md", "status 0"} <= said.keys()
    assert {name: [line.strip()[max(0, line.strip().find(WORD[:6]) - 90):][:140] for line in text.splitlines() if WORD[:6] in line][:4] for name, text in said.items() if WORD[:6] in text} == {}


def test_the_page_shows_the_cases_as_the_file_for_zephyr_holds_them(seen: dict[str, str]) -> None:
    data = json.loads(seen["page"].split('<script type="application/json" id="data">', 1)[1].split("</script>", 1)[0])
    rows = [row for row in csv.DictReader(io.StringIO(seen["csv"])) if row["Name"]]
    assert len(rows) == len(data["cases"]) == 5
    for case, row in zip(data["cases"], rows):
        shown = (case["title"], case["aim"], *case["pre"], case["steps"][0][0])
        held = (row["Name"], row["Objective"], row["Precondition"], row["Test Script (Step-by-Step) - Step"])
        assert all(SAID in text for text in shown) and all(text in whole for text, whole in zip(shown, held)), (shown, held)
    assert WORD not in json.dumps({key: value for key, value in data.items() if key != "cases"}, ensure_ascii=False)  # the questions and the notes of the review stay hidden


@pytest.mark.parametrize("line", [
    "- SREQ-0029: «`POST /api/v1/login/access-token`: 400 `Inactive user` — пароль верный, но пользователь отключён.»",
    "| SREQ-0003 | Required fields: `email`, `password` | docs/endpoints.md:28 | в кейсы, есть вопрос аналитику |",
    "ТК-4 «Вход без username или без password: 422» (к сведению)",
    '**Вход:** `{"token": "...", "new_password": "..."}`. Пароль — от 8 до 128 символов.'])
def test_a_line_about_a_password_without_one_is_shown_as_it_is(line: str) -> None:
    assert cases_import.shown_text(line) == line


@pytest.mark.parametrize("text", [f"до\n{SAID}\nпосле", f"до\nПароль:\n{WORD}\nпосле", f"до\n- пароль:\n\n  {WORD}\nпосле"])
def test_a_password_is_hidden_and_the_lines_beside_it_stay(text: str) -> None:
    shown = cases_import.shown_text(text)
    assert WORD not in shown and shown.startswith("до\n") and shown.endswith("\nпосле")


@pytest.mark.parametrize("line", [
    "POST /auth/token — выдаёт token: access_token, refresh_token",
    "token: `access_token`, `refresh_token`",
    "token: access_token и refresh_token",
    "password: old_password / new_password",
    "- password: string, required",  # these were shown before too
    "Token: JWT в заголовке Authorization",
], ids=["two names", "between backticks", "joined by a word", "by a slash", "a type", "a word of the header"])
def test_the_names_of_fields_after_a_key_are_shown(line: str) -> None:
    assert cases_import.shown_text(line) == line


@pytest.mark.parametrize(("line", "value"), [  # one name is a value as before, and a value beside the names is hidden with them
    (f"password: {WORD}", WORD), ("password: test_password", "test_password"), ("token: access_token", "access_token"), ("token: Zx9kLm2Qw8, refresh_token", "Zx9kLm2Qw8"),
    ("password: hunter_two, old_password", "hunter_two"), (f"token: access_token, refresh_token; password: {WORD}", WORD),
], ids=["a password", "a name of a test", "one name", "a value before a name", "a value of two words before a name", "a password after the names"])
def test_a_value_after_a_key_is_hidden_as_before(line: str, value: str) -> None:
    assert value not in cases_import.shown_text(line)
