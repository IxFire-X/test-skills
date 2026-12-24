"""v0.11, after the first runs: the list of files a new session loses, the cleanup that cleans nothing, «todo» read as a mark, the run label of a curl line,
the phrase for a new session, one place said twice, a precondition in the words of the code."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from tests.helpers_run import durable_status, shared_generator_run, stage_call as call, write_slot as put
from tools import next_step, pause_text, scope_pause
from tools.case_projections import request_block

PACK = Path(__file__).resolve().parents[1]


def _role_files(found: dict) -> list[str]:
    return [Path(path).as_posix().split("/skills/", 1)[1] for path in found["read"]["role_files"]]


def test_status_leads_a_new_session_to_the_list_of_an_unwritten_answer(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    _code, first = call(capsys, "prepare", run["root"], run["stages"][0])
    status = durable_status(run["root"])  # the session was cut: nothing in the slot
    assert status["next"] == {"verb": "prepare", "stage": run["stages"][0]} and " -m tools.api prepare " in status["next_command"]
    _code, again = call(capsys, "prepare", run["root"], run["stages"][0])
    assert "tc-generator/modes/shared-data.md" in _role_files(again["result"])
    assert again["result"]["request_digest"] == first["result"]["request_digest"] and again["result"]["answer_slot"] == first["result"]["answer_slot"]


def test_status_leads_to_submit_once_the_answer_is_written(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    call(capsys, "prepare", run["root"], run["stages"][0])
    put(run["root"], run["stages"][0], run["values"][0])
    assert durable_status(run["root"])["next"] == {"verb": "submit", "stage": run["stages"][0]}


def test_status_of_an_unwritten_review_gives_the_files_of_the_role(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = shared_generator_run(tmp_path)
    for index in (0, 1):
        call(capsys, "prepare", run["root"], run["stages"][index])
        put(run["root"], run["stages"][index], run["values"][index])
        call(capsys, "submit", run["root"], run["stages"][index])
    call(capsys, "prepare", run["root"], "tc-reviewer:canonical", "--fresh-context", "yes", "--invocation-id", "reviewer-1")
    status = durable_status(run["root"])
    assert status["next"]["verb"] == "submit" and "tc-reviewer/modes/shared-data.md" in _role_files(status)


def test_a_record_with_no_delete_has_no_cleanup_step_at_all() -> None:
    raw = (PACK / "skills" / "tc-generator" / "modes" / "shared-data.md").read_bytes().replace(b"\r\n", b"\n")
    text = " ".join(raw.decode("utf-8").split())
    assert "A `GET` is no cleanup." in text and "A record the system can delete but without (a) or (b)" in text and len(raw) <= 1600


@pytest.mark.parametrize("text", ["Добавить todo в список", "src/todo/app.jsx", "Todo-список"])
def test_a_word_todo_is_no_mark(text: str) -> None:
    assert scope_pause._MARK.search(text) is None


@pytest.mark.parametrize("text", ["TODO: срок", "срок TBD", "срок tbc"])
def test_the_marks_stay(text: str) -> None:
    assert scope_pause._MARK.search(text) is not None


def _http(value: str) -> dict:
    inputs = [{"display_order": at, "target": {"location": where, "name": name, "sensitive": False}, "source": {"kind": "literal", "value": value},
               "semantic_type": {"kind": "json", "type": "string"}} for at, (where, name) in enumerate((("path", "name"), ("query", "q")), 1)]
    return {"operation": {"kind": "http", "binding_profile": "http-binding-v1", "method": "GET", "path": "/pets/{name}",
                          "base_url_source": {"kind": "environment", "name": "URL", "provenance": ["README"]}}, "inputs": inputs}


def test_a_curl_line_keeps_the_run_label_and_encodes_the_rest() -> None:
    line = request_block(_http("a b <метка прогона>"), {}, {"setup": []}, marks=True).splitlines()[1]
    assert line == "curl -X GET '{{URL}}/pets/a%20b%20<метка прогона>?q=a+b+<метка прогона>'"


def test_a_set_of_an_earlier_build_keeps_its_curl_line() -> None:
    assert "<метка" not in request_block(_http("<метка прогона>"), {}, {"setup": []})


def test_the_phrase_for_a_new_session_names_the_skill_of_the_package() -> None:
    skill = (PACK / "skills" / "orchestrate" / "SKILL.md").as_posix()
    assert f"«Выполни {skill}. Продолжай abc»" in next_step.session_phrase("abc")


def test_two_requirements_of_one_line_are_one_place() -> None:
    line = "Счётчик показывает число задач."
    rows = [{"source_requirement_id": f"SREQ-{at:04d}", "display_order": at, "text": line, "provenance": ["docs/a.md:1"],
             "digest": "sha256:" + hashlib.sha256(line.encode()).hexdigest()} for at in (1, 2)]
    marker = {"artifacts": {"analytics_documentation": {"requirements": rows}},
              "warnings": ["SREQ-0001, SREQ-0002: счётчик — по документу: a; по коду: b (почему: c; src/A.js:1)"]}
    said = pause_text.differences(marker, {"docs/a.md": line.encode()}, [], None)
    assert said.count("строка 1") == 1


def test_a_precondition_names_no_class_or_test_context() -> None:
    contract = (PACK / "skills" / "tc-generator" / "references" / "case-generation-contract.md").read_text(encoding="utf-8")
    assert "No implementation facts (source path, setting name, class, repository, test context)" in contract
    assert "A question the marking already asks" in contract
