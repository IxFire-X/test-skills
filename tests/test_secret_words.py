"""What a person is told of a secret: the lines of the document that stopped a scan, the files left out, a token in a header of a task document — never
the value."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_phase2_scan import _project
from tests.test_scan_exclusions import _write
from tests.test_task_docs_context import _scan
from tools import run_pipeline, run_scan
from tools.secret_rules import secret_rule

V = "Qw3rty" + "Zx9"  # invented
TOKEN = "Zk3q9" + "Lm2Xv" * 6
DOC = "services/api/docs/to_do/T1/spec.md"


def _lines(name: str, text: str) -> list[int]:
    from tools.secret_rules import secret_lines

    return secret_lines(Path(name), text.encode("utf-8"), name)


@pytest.mark.parametrize("name, text, lines", [
    ("docs/a.md", f'x\n\npassword="{V}"\ny\n\n\ntoken="{V}"\n', [3, 7]),
    ("src/A.java", f'class A {{\n  String password =\n      "{V}";\n}}\n', [3]),
    ("src/A.java", f'a\nb\nds.setPassword("{V}");\n', [3]),
    ("app.yml", f"a: 1\ndb:\n  pass: {V}\n", [3]),
    ("build.gradle", f"\npassword '{V}'\n", [2]),
    ("app.properties", f"a=1\nspring.password={V}\n", [2]),
    ("config.yml", f"a: 1\nAuthorization: Bearer {TOKEN}\n", [2]),
    ("src/A.java", f'// x\nString a = "Bearer {TOKEN}";\n', [2]),
    ("src/A.java", "".join(f'String password = "{V}{n}";\n' for n in range(9)), [1, 2, 3]),
], ids=["document", "value-on-the-next-line", "call", "pass", "gradle", "properties", "header", "bearer", "three-at-most"])
def test_the_lines_of_a_secret_are_numbered(name: str, text: str, lines: list[int]) -> None:
    assert _lines(name, text) == lines


@pytest.mark.parametrize("name, text", [(".netrc", f"machine x password {V}"), ("conf/credentials.yml", "a: 1\n"), ("docs/a.md", "plain text\n")])
def test_a_file_left_out_by_its_name_or_not_at_all_has_no_line(name: str, text: str) -> None:
    assert _lines(name, text) == []


def _stopped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str, relative: str = "docs/to_do/T1/spec.md") -> dict:
    project, module = _project(tmp_path)
    _write(module, "src/app.py", "X = 1\n")
    _write(module, relative, text)
    return _scan(project, monkeypatch, ["services/api/" + relative], expect=2)


def test_the_refusal_of_a_document_names_the_line_and_not_the_value(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stop = _stopped(tmp_path, monkeypatch, f'Задача.\n\npassword="{V}"\n\ntoken="{V}"\n')
    assert stop["reason"] == "TASK_DOC_OUTSIDE_CONTEXT" and stop["rule"] == "token-assignment-v1"
    assert stop["detail"] == (f"Документ задачи {DOC} модель не получит: в строках 3 и 5 значение похоже на пароль или токен. "
                              "Уберите значения и повторите команду")
    assert V not in json.dumps(stop, ensure_ascii=False)


def test_the_refusal_of_one_line_says_it_in_the_singular(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stop = _stopped(tmp_path, monkeypatch, f'Задача. password="{V}"\n')
    assert "в строке 1 значение похоже на пароль или токен. Уберите значение и повторите команду" in stop["detail"]


def test_a_file_left_out_for_a_secret_is_named_in_the_warnings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, module = _project(tmp_path)
    _write(module, "src/app.py", "X = 1\n")
    for name in ("src/a.py", "src/b.py", "src/c.py"):
        _write(module, name, f'password = "{V}"\n')
    _write(module, "conf/credentials.yml", "a: 1\n")
    _write(module, ".env", f"PASSWORD={V}\n")
    _write(module, "docs/to_do/T1/spec.md", "Задача.\n")
    scan = _scan(project, monkeypatch, [DOC])
    [said] = [line for line in scan["warnings"] if line.startswith("Модели не пойдут файлы")]
    assert said == ("Модели не пойдут файлы, где значение похоже на пароль или токен: 4 — services/api/src/a.py (строка 1), services/api/src/b.py (строка 1), "
                    "services/api/src/c.py (строка 1), ещё 1. Нужен такой файл — уберите из него значение.")
    assert V not in json.dumps(scan, ensure_ascii=False) and ".env" not in said


def test_a_file_name_that_reads_as_a_password_is_not_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, module = _project(tmp_path)
    _write(module, "src/app.py", "X = 1\n")
    _write(module, f"src/password={V}.py", f'token = "{V}"\n')
    _write(module, "docs/to_do/T1/spec.md", "Задача.\n")
    scan = _scan(project, monkeypatch, [DOC])
    [said] = [line for line in scan["warnings"] if line.startswith("Модели не пойдут файлы")]
    assert V not in said and "значение скрыто" in said and "\n" not in said


def test_a_token_in_a_header_of_a_task_document_is_said_and_does_not_stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, module = _project(tmp_path)
    _write(module, "src/app.py", "X = 1\n")
    _write(module, "docs/to_do/T1/spec.md", f"Задача.\n\nAuthorization: Bearer {TOKEN}\n")
    _write(module, "docs/to_do/T2/spec.md", "Задача.\n\nAuthorization: Bearer <token>\n")
    scan = _scan(project, monkeypatch, [DOC, "services/api/docs/to_do/T2/spec.md"])
    said = [line for line in scan["warnings"] if "заголовка" in line]
    assert said == [f"В документе {DOC}, строка 3, значение заголовка похоже на настоящий токен; модель его увидит. "
                    "Если он настоящий — замените заглушкой и повторите команду"]
    assert TOKEN not in json.dumps(scan, ensure_ascii=False)


def test_a_content_secret_of_settings_and_documents_is_a_suspicious_exclusion() -> None:
    from tools.scan_rules import exclusion_summary

    rows = [{"project_path": path, "reason_code": "SECRET_SUSPECTED", "scanner_rule_id": "password-assignment-v1", "safe_label": "token-signature"}
            for path in ("app/application.yml", "docs/a.md", "src/A.java")]
    assert exclusion_summary(rows)["suspicious"] == {"secret_content": ["app/application.yml", "docs/a.md"], "source_secret_content": ["src/A.java"]}


def test_a_header_outside_the_named_section_of_a_document_is_not_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, module = _project(tmp_path)
    _write(module, "src/app.py", "X = 1\n")
    _write(module, "docs/to_do/T1/spec.md", f"# Задача\n\nТекст.\n\n# Прочее\n\nAuthorization: Bearer {TOKEN}\n")
    scan = _scan(project, monkeypatch, [DOC + "#Задача"])
    assert not [line for line in scan["warnings"] if "заголовка" in line]


def test_only_the_header_of_the_named_section_is_numbered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, module = _project(tmp_path)
    _write(module, "src/app.py", "X = 1\n")
    _write(module, "docs/to_do/T1/spec.md", f"# Задача\n\nAuthorization: Bearer {TOKEN}\n\n# Прочее\n\nAuthorization: Bearer {TOKEN[::-1]}\n")
    scan = _scan(project, monkeypatch, [DOC + "#Задача"])
    [said] = [line for line in scan["warnings"] if "заголовка" in line]
    assert "строка 3," in said


def test_a_refusal_with_a_rule_of_secrets_carries_it_into_the_answer() -> None:
    stop = run_scan.HostStop("TASK_DOC_OUTSIDE_CONTEXT", "документ не получен")
    stop.rule = "token-assignment-v1"
    assert run_pipeline._cause_of(stop) == {"rule": "token-assignment-v1"}


# ---- a line of code of a document: the value is asked of the program, not written ------------------------------------------------------------

_CODE_LINES = ["token = s.dumps(data)", "token = s.dumps(data).", "secret = os.environ['SECRET']", "password = request.form['password']", 'password = os.environ.get("DB_PASSWORD")', "token = jwt.encode(payload, key)",
               "password = getpass.getpass()", "String password = config.getProperty(\"db.password\");", "`token = s.dumps(data)` — так подписан токен"]
_KEPT_LINES = ["password = Qwerty12345!", "password = Pa(ss)w0rd", "password = Secret(word)", "password = my.hash(\"Qwerty12345\")", "password = my.hash('QwertySecret')", "token = s.dumps(data) Qwerty12345",
               "token = s.dumps(data) + 'Qwerty12345'", "secret = os.environ.get('SECRET', 'Qwerty12345')", "password = admin.Qwerty(abc)1", "password = admin.Qwerty2(abc)", "password = admin.QwertySecret",
               "password = s.dumps(data), password = Qwerty12345!", "password = settings['Qwerty12345']",
               "password: Winter.Is(Coming)", "password = Winter.Is(Coming)", "password: s.dumps(data)", "| password | s.dumps(data) |", "password = winter.is(Coming)"]


@pytest.mark.parametrize("suffix", [".md", ".rst", ".txt", ".adoc"])
@pytest.mark.parametrize("line", _CODE_LINES)
def test_a_line_of_code_that_asks_for_the_value_is_no_secret_of_a_document(line: str, suffix: str) -> None:
    """Live (blueprints.rst, № 259): the document of a library stopped the run for «token = s.dumps(data)»."""
    text = f"# Doc\n\n{line}\n".encode()
    assert secret_rule(Path("doc" + suffix), text) is None
    assert secret_rule(Path("doc" + suffix), text, former=True) is not None, "a run of an earlier version keeps its list"


@pytest.mark.parametrize("line", _KEPT_LINES)
def test_a_value_written_beside_or_inside_the_code_keeps_the_document_out(line: str) -> None:
    assert secret_rule(Path("doc.md"), f"# Doc\n\n{line}\n".encode()) is not None


def test_the_line_of_code_is_judged_so_in_a_document_alone() -> None:
    assert secret_rule(Path("app.properties"), b"password=conf.get(name)\n") is not None
