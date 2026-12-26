"""A token in a header of HTTP (Authorization, X-Api-Key, Cookie) and «Bearer <token>» in quotes: a secret of code, of settings and of a text a person is
shown; a document that shows such a line as an example stays in the inventory; what the journal of a run holds is read by the rules it was written by."""
from __future__ import annotations

import base64
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.test_exec_prepares import _project
from tests.test_p4_ingest import REPORT, _ingest, _junit, _materialize, _word, _write
from tests.test_repair_offer import _as_setup, _failed_run
from tools import repair_circle, run_pipeline, secret_rules
from tools.quarantine import masked_failure_text
from tools.run_tests import _durable_execution_artifacts
from tools.secret_rules import assigned_spans, quoted_line_rule, secret_rule, token_signature_rule

RULE = "token-assignment-v1"
TOKEN = "Zk3q9" + "Lm2Xv" * 6  # invented
BASIC = base64.b64encode(("user:" + "Pa55" + "w0rd9").encode()).decode()
LINES = {
    "bearer": f"Authorization: Bearer {TOKEN}",
    "equals": f"curl -H Authorization=Bearer {TOKEN}",
    "basic": f"Authorization: Basic {BASIC}",
    "cookie": f"Cookie: theme=dark; JSESSIONID={TOKEN}",
    "set-cookie": f"Set-Cookie: sid={TOKEN}; Path=/; Domain=example.com; HttpOnly",
    "x-api-key": f'.header("X-Api-Key", "{TOKEN}")',
    "json": f'{{"Authorization": "Bearer {TOKEN}"}}',
}
CODE = {
    "src/Api.java": f'request.addHeader("Authorization", "Bearer {TOKEN}");',
    "src/api.py": f"headers = {{'Cookie': 'JSESSIONID={TOKEN}'}}",
    "src/Client.java": f'.header("X-Api-Key", "{TOKEN}")',
    "config.yml": f"headers:\n  Authorization: Bearer {TOKEN}\n",
    "run.sh": f'curl -H "Authorization: Basic {BASIC}" https://stand',
    "collection.json": f'{{"key": "Authorization", "value": "Bearer {TOKEN}"}}',
}
PLACEHOLDERS = ("<token>", "<your-token>", "${TOKEN}", "$TOKEN", "{{token}}", "{{ token }}", "{token}", "%s", "xxx", "xxxxxxxxxxxx", "...", "***")


def _rule(name: str, text: str) -> str | None:
    found = secret_rule(Path(name), text.encode("utf-8"), name)
    return found[0] if found else None


@pytest.mark.parametrize("line", LINES.values(), ids=LINES)
def test_a_token_in_a_header_is_hidden_from_a_text_for_a_person(line: str) -> None:
    assert quoted_line_rule(".log", line) == RULE and quoted_line_rule("", line) == RULE


@pytest.mark.parametrize("name", CODE)
def test_a_token_in_a_header_leaves_code_and_settings_out(name: str) -> None:
    assert _rule(name, CODE[name]) == RULE


@pytest.mark.parametrize("name", ["docs/api.md", "docs/api.txt", "docs/api.adoc", "api/openapi.yaml"])
def test_a_header_example_of_a_document_stays_in_the_inventory(name: str) -> None:
    head = "openapi: 3.0.0\n" if name.endswith(".yaml") else ""
    assert _rule(name, f"{head}{LINES['bearer']}\n") is None


@pytest.mark.parametrize("value", PLACEHOLDERS)
def test_a_placeholder_in_a_header_is_no_secret(value: str) -> None:
    for line in (f"Authorization: Bearer {value}", f"Authorization: Basic {value}", f"Cookie: JSESSIONID={value}"):
        assert quoted_line_rule("", line) is None, line


@pytest.mark.parametrize("line", ["Authorization: Bearer token-authentication", "Authorization: Basic authentication", "Cookie: theme=dark-mode",
                                  "Set-Cookie: sid=1; Path=/api/v1/users; Expires=Wed, 21 Oct 2026 07:28:00 GMT"])
def test_a_word_or_an_attribute_of_a_header_is_no_secret(line: str) -> None:
    assert quoted_line_rule("", line) is None


def test_a_header_in_a_comment_of_a_source_stays_in_the_inventory() -> None:
    assert _rule("src/Api.java", f"// {LINES['cookie']}\n") is None
    assert quoted_line_rule(".java", f"// {LINES['cookie']}") == RULE  # and is hidden where the line is shown


@pytest.mark.parametrize("name, text", [
    ("src/Api.java", f'String AUTH = "Bearer {TOKEN}";'),
    ("collection.json", f'{{"key": "Authorization", "value": "Bearer {TOKEN}"}}'),
    ("src/api.ts", f"const auth = 'Bearer {TOKEN}'"),
])
def test_a_bearer_literal_without_the_header_name_is_a_secret(name: str, text: str) -> None:
    assert _rule(name, text) == RULE and quoted_line_rule("", f"+ {text}") == RULE


@pytest.mark.parametrize("text", ['request.header("Authorization", "Bearer " + token)', 'String a = "Bearer token-for-the-test-case";',
                                  'String a = "Bearer ${ACCESS_TOKEN}";', 'String a = "Bearer short1";'])
def test_a_bearer_literal_that_is_no_token_is_no_secret(text: str) -> None:
    assert _rule("src/Api.java", text) is None and quoted_line_rule("", text) is None


def test_the_guards_of_the_journal_read_a_header_as_before() -> None:
    for line in LINES.values():
        if not line.startswith((".header", '{"')):
            assert token_signature_rule(line.encode()) is None, line


@pytest.mark.parametrize("kind", ["cookie", "set-cookie", "basic"])
def test_a_header_in_a_failure_message_is_hidden(kind: str) -> None:
    assert masked_failure_text(f"AssertionError: {LINES[kind]}") == "<redacted>"


def test_a_header_of_the_output_of_a_run_is_hidden_in_the_file_of_the_run(tmp_path: Path) -> None:
    project, run_root, attempt_id = _project(tmp_path)
    outcome = SimpleNamespace(stdout=f"> GET /x\n{LINES['cookie']}\n", stderr="")
    _reports, artifacts = _durable_execution_artifacts({}, project, {}, outcome, run_root, attempt_id)
    [row] = artifacts
    assert (run_root / row["path"]).read_text(encoding="utf-8").split() == [">", "GET", "/x", "<redacted>"]


def test_a_header_in_a_text_of_the_stand_is_hidden_from_the_input_of_a_repair(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    _as_setup(monkeypatch)
    monkeypatch.setattr(repair_circle, "REPAIR_OFFERED", True)
    cleaners, real = [], repair_circle.repair_input
    monkeypatch.setattr(repair_circle, "repair_input", lambda rows, **kwargs: (cleaners.append(kwargs["clean"]), real(rows, **kwargs))[1])
    project, run_root, _attempt_id = _failed_run(tmp_path, capsys)
    code, got = _ingest(project, run_root, capsys)
    assert code == 0 and "repair" in got and cleaners[0](LINES["cookie"]) == "<redacted>", got


def test_a_header_value_of_a_cell_of_cases_is_hidden_as_a_password() -> None:
    text = f"curl -H 'Authorization: Bearer {TOKEN}' https://stand"
    assert any(text[start:end] == TOKEN for start, end in assigned_spans(text))


def _run_with_a_header_in_a_test_name(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> tuple[Path, Path, tuple[int, dict]]:
    project, run_root, _attempt = _project(tmp_path)
    printed = _materialize(project, run_root, capsys)
    name = "test_selected[" + LINES["cookie"] + "]"
    _write(project / REPORT, _junit([("tests.test_generated", name)], suite=_word(printed)))
    return project, run_root, _ingest(project, run_root, capsys)


def _said(project: Path, run_root: Path, capsys: pytest.CaptureFixture[str]) -> tuple[dict, str]:
    """``(report.json, everything the person is shown: the answers of status and report and the report files)``."""
    said = []
    for command in ("status", "report"):
        capsys.readouterr()
        assert run_pipeline.main([command, "--project", str(project), "--run", run_root.name]) == 0
        said.append(capsys.readouterr().out)
    said += [(run_root / name).read_text(encoding="utf-8") for name in ("report.md", "report.json")]
    return json.loads((run_root / "report.json").read_text(encoding="utf-8")), "\n".join(said)


def test_a_header_in_a_test_name_is_ingested_and_shown_hidden(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, run_root, (code, got) = _run_with_a_header_in_a_test_name(tmp_path, capsys)
    assert (code, got.get("verdict")) == (0, "PASS"), got
    report, said = _said(project, run_root, capsys)
    assert report["counts"].get("execution") == "PASS" and TOKEN not in said + json.dumps(got, ensure_ascii=False)


def test_a_closed_run_of_0_10_1_with_a_header_in_a_test_name_keeps_its_result(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    with monkeypatch.context() as old:  # the run is taken and closed by the rules of 0.10.1: none of the rules of v0.11
        old.setattr(secret_rules, "_header_in", lambda *_args, **_kwargs: False)
        project, run_root, (code, got) = _run_with_a_header_in_a_test_name(tmp_path, capsys)
        assert (code, got.get("verdict")) == (0, "PASS"), got
        before, _said_before = _said(project, run_root, capsys)
    after, _said_after = _said(project, run_root, capsys)
    assert after["execution_stats"] == before["execution_stats"] and after["execution_stats"] and after["counts"] == before["counts"]
