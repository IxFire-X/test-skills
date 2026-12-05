"""«Мягкий приём ответа» (handoff/v08/soft-accept-plan.md, campaign v0.8): the code accepts what is right in an answer and says what it cannot —
a bare «<…>» of a JSON template is put into quotes by the code, a block that is there and is no JSON is named with its place, the one retry of a stage is
spent only by a refusal that follows a refusal, the fix of a check is kept in the file of the dry run."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tests.helpers import prepare_stage
from tests.test_answer_bindings import _fragment, _stage
from tests.test_cases_import import _to_generator
from tests.test_http_mechanics import _body, _laid, _step
from tests.helpers_run import shared_generator_run
from tools import pilot_state
from tools.answer_normalizer import quote_bare_placeholders
from tools.canonical_document import validate_canonical_document
from tools.json_cli import error_fields, record_refusal

BARE = 'Ответ.\n\nHTTP 200 OK\n\n[\n  {\n    "id": <id владельца>,\n    "lastName": "<фамилия>"\n  }\n]'


def test_a_bare_placeholder_of_a_value_and_of_an_element_is_quoted() -> None:
    assert quote_bare_placeholders('Тело:\n{\n  "id": <ID из шага 1>,\n  "tags": [<a>, <b>]\n}') == 'Тело:\n{\n  "id": "<ID из шага 1>",\n  "tags": ["<a>", "<b>"]\n}'


def test_a_block_that_is_json_is_not_touched() -> None:
    assert quote_bare_placeholders('{\n  "id": "<x>",\n  "n": 1\n}') is None


def test_a_less_than_sign_inside_a_string_stays() -> None:
    assert quote_bare_placeholders('{\n  "a": "1 < 2 > 0",\n  "b": <x>\n}') == '{\n  "a": "1 < 2 > 0",\n  "b": "<x>"\n}'


def test_a_block_the_quotes_do_not_mend_is_left_as_it_is() -> None:
    assert quote_bare_placeholders('{\n  "a": 5 <x>\n}') is None


def _assertions() -> list[dict]:
    return [_body("/0/id"), _body("/2/id")]  # a gap in the array: the code lays out no example, the text of the model stays


def _text(document: dict) -> str:
    return document["test_cases"][0]["steps"][0]["expectations"][0]["text"]


def test_the_code_quotes_the_response_template_and_says_so() -> None:
    template = 'Ответ.\n\nHTTP 200 OK\n\n[\n  {"id": <a>},\n  {"id": <b>},\n  {"id": <c>}\n]'
    document, summary = _laid(_step("/owners", *_assertions(), text=template))
    assert "http_body_quoted ×1" in summary and '"<a>"' in _text(document)
    assert [item["code"] for item in validate_canonical_document(document)] == []


def test_the_code_quotes_the_request_body() -> None:
    step = _step("/owners", text="Ответ.\n\nHTTP 200 OK")
    step["operation"]["method"] = "POST"
    step["test_data"] = '{\n  "name": <имя>\n}'
    step["inputs"] = [{"target": {"location": "body", "pointer": "/name"}, "source": {"kind": "literal", "value": "Rex"}}]
    document, summary = _laid(step)
    assert "http_body_quoted ×1" in summary and document["test_cases"][0]["steps"][0]["test_data"] == '{\n  "name": "<имя>"\n}'
    assert "SEMANTIC_HUMAN_BODY_MISSING" not in [item["code"] for item in validate_canonical_document(document)]


def test_an_imported_case_keeps_its_text() -> None:
    template = 'Ответ.\n\nHTTP 200 OK\n\n[\n  {"id": <a>},\n  {"id": <b>},\n  {"id": <c>}\n]'
    document, summary = _laid(_step("/owners", *_assertions(), text=template), key="PC-T1")
    assert "http_body_quoted" not in " ".join(summary) and _text(document) == template


def test_a_block_that_is_no_json_is_named_with_its_place() -> None:
    document, _summary = _laid(_step("/owners", *_assertions(), text='Ответ.\n\nHTTP 200 OK\n\n[\n  {"id": 5 <a>}\n]'))
    rows = [item for item in validate_canonical_document(document) if item["code"] == "SEMANTIC_HUMAN_EXPECTATION_BODY_MISSING"]
    assert rows and "is there but is not valid JSON (line 6, column" in rows[0]["message"], rows


def test_a_text_without_a_block_still_says_the_block_is_missing() -> None:
    document, _summary = _laid(_step("/owners", *_assertions(), text="Ответ.\n\nHTTP 200 OK"))
    rows = [item for item in validate_canonical_document(document) if item["code"] == "SEMANTIC_HUMAN_EXPECTATION_BODY_MISSING"]
    assert rows and "is there" not in rows[0]["message"], rows


# --- the one retry of a stage -----------------------------------------------------------------------------------------------------

def _refused(run: dict, **kwargs: Any) -> dict[str, Any]:
    wrong = dict(_fragment(run), header_digest=run["plan_digest"])
    with pytest.raises(ValueError) as refusal:
        pilot_state.publish_model_stage_artifact(run["root"], run["attempt_id"], _stage(run), wrong, **kwargs)
    return error_fields(refusal.value)


def _generator(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    run = _to_generator(tmp_path, monkeypatch)
    assert prepare_stage(run["root"], _stage(run))[0] == 0
    return run


def test_the_first_answer_given_with_the_flag_is_a_first_answer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # R4 of the campaign
    fields = _refused(_generator(tmp_path, monkeypatch), transport_attempts=2)
    assert not fields["fix"].startswith("повтор стадии исчерпан"), fields


def test_a_refusal_of_a_check_then_a_refused_answer_with_the_flag_spends_the_retry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = _generator(tmp_path, monkeypatch)
    record_refusal(run["root"], "submit", "MODEL_RESPONSE_DIGEST_MISMATCH", _stage(run), dry_run=True)
    assert _refused(run, transport_attempts=2)["fix"].startswith("повтор стадии исчерпан")


def test_a_refusal_of_a_submit_then_a_refused_answer_with_the_flag_spends_the_retry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = _generator(tmp_path, monkeypatch)
    record_refusal(run["root"], "submit", "MODEL_RESPONSE_DIGEST_MISMATCH", _stage(run))
    assert _refused(run, transport_attempts=2)["fix"].startswith("повтор стадии исчерпан")


# --- the file of the dry run ------------------------------------------------------------------------------------------------------

def test_the_line_of_a_dry_run_keeps_the_fix_without_paths_and_values(tmp_path: Path) -> None:
    from tests.test_run_lock import _run

    root = _run(tmp_path)
    fix = (f"исправь по {root} и {str(root).replace(chr(92), '/')}; файл C:\\Users\\someone\\secret.txt и \\\\server\\share\\x; "
           "ссылка https://example.org/a; указатель /test_cases/0/steps/1; значение VALUE-OF-THE-ANSWER")
    record_refusal(root, "submit", "BATCH_SEMANTIC_CONFLICT", "plan", dry_run=True, fix=fix.replace("VALUE-OF-THE-ANSWER", "дальше"), codes=["A_CODE", "B_CODE", "A_CODE"], rows=3)
    line = json.loads((root / "dry-run-refusals.jsonl").read_bytes())
    assert line["fix"] == ("исправь по <run> и <run>; файл <path> и <path>; ссылка https://example.org/a; указатель /test_cases/0/steps/1; значение дальше")
    assert line["codes"] == ["A_CODE", "B_CODE"] and line["rows"] == 3


def test_a_real_refusal_keeps_no_fix(tmp_path: Path) -> None:
    from tests.test_run_lock import _run

    root = _run(tmp_path)
    record_refusal(root, "submit", "INVALID_ARGUMENT", "plan", fix="the way out", codes=["A_CODE"], rows=1)
    assert "fix" not in json.loads((root / "refusals.jsonl").read_bytes())


def test_the_report_counts_the_diagnostics_beside_the_codes(tmp_path: Path) -> None:
    from tests.test_run_lock import _run
    from tools.run_report import refusals

    root = _run(tmp_path)
    record_refusal(root, "submit", "BATCH_SEMANTIC_CONFLICT", codes=["A_CODE"], rows=30)
    record_refusal(root, "submit", "BATCH_SEMANTIC_CONFLICT", codes=["A_CODE", "B_CODE"], rows=5, dry_run=True)
    summary = refusals(root)
    assert summary["row_codes"] == {"A_CODE": 1} and summary["rows_total"] == 30
    assert summary["dry_run"]["rows_total"] == 5 and summary["dry_run"]["row_codes"] == {"A_CODE": 1, "B_CODE": 1}


def test_a_refusal_for_an_unknown_stage_names_the_next_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = _to_generator(tmp_path, monkeypatch)
    code, out = prepare_stage(run["root"], "tc-generator:nope")
    assert code == 2 and out["code"] == "STAGE_UNKNOWN" and _stage(run) in out["fix"] and out["fix"].count("BATCH-") == 1, out


def test_a_value_of_the_answer_does_not_reach_the_file_of_the_dry_run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The fix a dry run keeps is the words of the code: a value the answer carries is in the message at most, never in the line."""
    from tests.test_stage_steps import _call, _put

    run = shared_generator_run(tmp_path)
    _call(capsys, "prepare", run["root"], run["stages"][0])
    marker = "VALUE-OF-THE-ANSWER-7731"
    _put(run["root"], run["stages"][0], {**{key: value for key, value in run["values"][0].items() if key != "digest"}, "namespace": marker})
    code, out = _call(capsys, "submit", run["root"], run["stages"][0], "--dry-run")
    kept = (run["root"] / "dry-run-refusals.jsonl").read_text(encoding="utf-8")
    assert code == 2 and '"fix"' in kept and marker not in kept, kept


# --- the review of the stack (f9855aae): paths of every kind, the attempt of a refusal, the place of a broken block -----------------

def _scrub(text: str) -> str:
    from tools.json_cli import _scrubbed_fix

    return _scrubbed_fix(text) or ""


@pytest.mark.parametrize("path", ["/home/alice/project/x.py", "/opt/app/data", "/var/tmp/run-1/answer.json", "/Users/ivan/Documents/x", "/private/tmp/x",
                                  "/srv/ci/builds/42/src", "/mnt/c/Users/Ivan/x", "/some-unknown-root/with/parts"])
def test_a_posix_absolute_path_is_cut_out_of_the_line_of_a_dry_run(path: str) -> None:
    kept = _scrub(f"смотри {path} и пробуй снова; ещё слова")
    assert kept == "смотри <path> и пробуй снова; ещё слова", kept


def test_a_path_with_a_space_goes_whole_when_it_is_quoted_or_continues_with_a_separator() -> None:
    assert _scrub(r'файл "C:\Users\Ivan Petrov\x" не найден') == "файл <path> не найден"
    assert _scrub(r"файл C:\Users\Ivan Petrov\x не найден") == "файл <path> не найден"
    assert _scrub("файл `/home/Ivan Petrov/x` не найден") == "файл <path> не найден"
    assert _scrub("файл /home/Ivan Petrov/x не найден") == "файл <path> не найден"


def test_a_pointer_a_url_and_a_relative_path_are_not_paths() -> None:
    text = ("ответ /test_cases/0/steps/1/expectations/0/text; поле \"/test_cases/0/steps/0/inputs/2/source\"; корень «/»; https://example.org/a/b; "
            "http" + "://localhost:8080/x/y; tools/json_cli.py; ./run/x; и/или; retry_prompt")
    assert _scrub(text) == text.replace("retry_prompt", "retry_prompt")


def _line(root: Path, name: str, **row: Any) -> None:
    with (root / name).open("ab") as handle:
        handle.write(json.dumps({"at": "2026-12-02T00:00:00Z", "command": "submit", "code": "X", **row}).encode("utf-8") + b"\n")


def test_a_refusal_of_an_earlier_attempt_does_not_make_the_first_answer_of_the_new_one_a_retry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.json_cli import spent_stages, stage_refused

    run = _generator(tmp_path, monkeypatch)
    stage = _stage(run)
    for name in ("refusals.jsonl", "dry-run-refusals.jsonl"):
        _line(run["root"], name, stage=stage, attempt="a" * 32, spent=True)
    assert not stage_refused(run["root"], stage, run["attempt_id"]) and stage not in spent_stages(run["root"], run["attempt_id"])
    assert not _refused(run, transport_attempts=2)["fix"].startswith("повтор стадии исчерпан")


def test_a_refusal_of_this_attempt_and_a_line_without_an_attempt_still_count(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.json_cli import spent_stages, stage_refused

    run = _generator(tmp_path, monkeypatch)
    stage = _stage(run)
    _line(run["root"], "refusals.jsonl", stage=stage, attempt=run["attempt_id"], spent=True)
    assert stage_refused(run["root"], stage, run["attempt_id"]) and stage in spent_stages(run["root"], run["attempt_id"])
    other = tmp_path / "other"
    other.mkdir()
    _line(other, "dry-run-refusals.jsonl", stage=stage)  # an old line: no attempt written, the attempt is not known
    assert stage_refused(other, stage, run["attempt_id"])


def test_a_refusal_line_names_the_attempt_it_was_met_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = _generator(tmp_path, monkeypatch)
    record_refusal(run["root"], "submit", "MODEL_RESPONSE_DIGEST_MISMATCH", _stage(run))
    record_refusal(run["root"], "submit", "MODEL_RESPONSE_DIGEST_MISMATCH", _stage(run), dry_run=True)
    for name in ("refusals.jsonl", "dry-run-refusals.jsonl"):
        assert json.loads((run["root"] / name).read_bytes().splitlines()[-1])["attempt"] == run["attempt_id"], name


def test_a_broken_block_is_named_by_its_place_not_by_a_line_of_prose_before_it() -> None:
    from tools.canonical_document import _broken_note

    text = 'Ответ.\n[1, 2 и 3] — порядок.\n\nHTTP 200 OK\n\n[\n  {"id": 5 <a>}\n]'
    note = _broken_note(text)
    assert "line 7, column" in note, note


def test_the_pointer_roots_hold_every_key_of_the_answers() -> None:
    """A key of an answer that is not a pointer root would have its pointer cut as a path: the roots follow the schemas the answers are checked by."""
    from tools.json_cli import _POINTER_ROOTS

    keys: set[str] = set()
    for name in ("canonical-test-document", "candidate-fragment", "batch-plan", "tc-generator-output", "tc-reviewer-output", "tc-to-autotest-output"):
        keys |= set(json.loads((Path(__file__).resolve().parents[1] / "schemas" / f"{name}.schema.json").read_text(encoding="utf-8")).get("properties", {})) - {"$schema"}
    assert keys - _POINTER_ROOTS == set(), sorted(keys - _POINTER_ROOTS)


def test_a_long_fix_of_paths_and_blanks_is_cut_in_a_moment() -> None:
    import time

    hostile = ("/a " * 20000) + ('"/x ' * 20000) + ("C:\a b " * 20000) + ("'/ " * 20000)
    start = time.perf_counter()
    _scrub(hostile)
    assert time.perf_counter() - start < 2.0


def test_a_text_of_thousands_of_brackets_is_looked_through_in_a_moment() -> None:
    import time

    from tools.canonical_document import _broken_note

    text = "[1, 2\n" * 50000 + "{\n" * 50000 + "]"
    start = time.perf_counter()
    _broken_note(text)
    assert time.perf_counter() - start < 2.0


def test_a_row_of_pointers_and_paths_is_cut_in_a_moment_without_a_recursion() -> None:
    import time

    pointers = " ".join(f"/test_cases/{n}/steps/0" for n in range(5000))
    mixed = " ".join(f"/test_cases/{n}/steps/0 /home/user{n}/x" for n in range(2500))
    start = time.perf_counter()
    kept, cut = _scrub("смотри " + pointers), _scrub("смотри " + mixed)
    assert time.perf_counter() - start < 2.0
    assert kept == ("смотри " + pointers)[:6000]  # the limit of the line
    assert cut == ("смотри " + " ".join(f"/test_cases/{n}/steps/0 <path>" for n in range(2500)))[:6000]
    assert _scrub("/test_cases/0 /home/x /test_cases/1") == "/test_cases/0 <path> /test_cases/1"


def test_a_line_that_cannot_be_built_never_changes_the_refusal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_run_lock import _run
    from tools import json_cli

    monkeypatch.setattr(json_cli, "_scrubbed_fix", lambda *_args, **_kw: (_ for _ in ()).throw(RecursionError("deep")))
    root = _run(tmp_path)
    record_refusal(root, "submit", "BATCH_SEMANTIC_CONFLICT", "plan", dry_run=True, fix="x")  # no exception
    assert not (root / "dry-run-refusals.jsonl").exists()
