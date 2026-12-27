"""V6, part A: the triage of the failed tests to the place in the code — the input the model reads, the check of its answer and the command over a closed run.

The failed rows below are values: the code that groups and checks them runs nothing.  The end-to-end tests use a real failed run of the fixture project."""
from __future__ import annotations

import builtins
import json
import os
import re
from pathlib import Path

import pytest

from tests.p4_flow import ingest
from tests.snapshots import restored
from tests.test_failure_kinds_report import _report
from tests.test_repair_offer import _failed_run
from tools import confined_output, run_pipeline
from tools import failure_triage as ft
from tools.run_journal import derive_state
from tools.run_receipts import read_attempt_receipt
from tools.run_report import _acceptance_lines

NAMES = {"F::a": "T.a", "F::b": "T.b", "F::c": "T.c", "F::d": "T.d"}
CASES = {"F::a": ["TC-1"], "F::b": ["TC-2"], "F::c": ["TC-3"], "F::d": ["TC-1"]}
REQUIREMENTS = {"TC-1": [("R1", "An owner is created with the answer 201.")], "TC-2": [("R2", "A pet is listed.")], "TC-3": [("R3", "A visit is saved.")]}
KINDS = {"src/app/Owners.java": "app", "tests/test_owners.py": "test"}
LINES = {"src/app/Owners.java": 80, "tests/test_owners.py": 40}


def _row(node: str, failure_class: str = "check", message: str = "expected: <201> but was: <200>", failure_type: str = "AssertionFailedError") -> dict:
    return {"nodeid": node, "kind": "assertion_failed", "failure_class": failure_class, "failure_type": failure_type, "message": message, "place": "Owners.java:12"}


def _asked(rows: list[dict], judged: dict | None = None) -> tuple[dict, int]:
    asked, _groups, silent = ft.build_input(rows, names=NAMES, cases=CASES, requirements=REQUIREMENTS, judged=judged or {}, test_files=["tests/test_owners.py"],
                                            source_files=["src/app/Owners.java"])
    return asked, silent


def _verdict(group: str, **changes) -> dict:
    return {"group": group, "side": "application", "confidence": "high", "file": "src/app/Owners.java", "line": 12, "symbol": "Owners.create", "title": "Owner is not created",
            "wrong": "the answer is 200", "requirement": "R1", **changes}


def _codes(groups: list[str], verdicts: list[dict], lines=LINES.get) -> list[str]:
    asked = {"groups": [{"group": group, "requirements": ["R1", "R2"]} for group in groups]}
    return [row["code"] for row in ft.check_answer(asked, {"verdicts": verdicts, "warnings": []}, kinds=KINDS, lines=lines, requirement_ids={"R1", "R2"})]


# --- the input -------------------------------------------------------------------------------------------------------------------------------

def test_a_verdict_of_the_repair_is_not_asked_again() -> None:
    asked, _silent = _asked([_row("F::a", "setup", "403"), _row("F::b", "setup", "404"), _row("F::c")], judged={"F::a": "test", "F::b": "application"})

    assert sorted(name for group in asked["groups"] for name in group["tests"]) == ["T.b", "T.c"]
    assert [group.get("side") for group in asked["groups"] if group["tests"] == ["T.b"]] == ["application"]


def test_a_silent_stand_is_not_sent_to_the_model() -> None:
    asked, silent = _asked([_row("F::a", "setup", "java.net.ConnectException: Connection refused", "SetupFailed"), _row("F::b")])

    assert silent == 1 and [group["tests"] for group in asked["groups"]] == [["T.b"]]


def test_the_input_holds_the_requirements_of_the_cases_of_a_group_and_masks_the_address() -> None:
    asked, _silent = _asked([_row("F::a", message="expected 201 but was 200 from http" + "://stand.local:8080/owners")])

    group = asked["groups"][0]
    assert group["requirements"] == ["R1"] and asked["requirements"] == {"R1": "An owner is created with the answer 201."}
    assert "stand.local" not in group["message"] and "<адрес>" in group["message"]


def test_every_failed_test_is_a_group_until_there_are_too_many_then_only_equal_failures_join(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [_row("F::a"), _row("F::d"), _row("F::b")]  # a and d: one requirement; b: another
    assert [group["count"] for group in _asked(rows)[0]["groups"]] == [1, 1, 1]

    monkeypatch.setattr(ft, "MAX_GROUPS", 2)
    assert [group["tests"] for group in _asked(rows)[0]["groups"]] == [["T.a", "T.d"], ["T.b"]]

    other = [_row("F::a"), _row("F::d", message="expected: <404> but was: <200>"), _row("F::b")]  # another number is another failure
    asked = _asked(other)[0]
    assert [group["count"] for group in asked["groups"]] == [1, 1] and asked["groups_omitted"] == 1


# --- the answer ------------------------------------------------------------------------------------------------------------------------------

def test_every_failed_method_gets_one_verdict() -> None:
    assert _codes(["G1", "G2"], [_verdict("G1"), _verdict("G2")]) == []
    assert _codes(["G1", "G2"], [_verdict("G1")]) == ["TRIAGE_GROUP_MISSING"]
    assert _codes(["G1"], [_verdict("G1"), _verdict("G1")]) == ["TRIAGE_GROUP_TWICE"]
    assert _codes(["G1"], [_verdict("G1"), _verdict("G7")]) == ["TRIAGE_GROUP_UNKNOWN"]


@pytest.mark.parametrize("file", ["../../etc/hosts", "/etc/hosts", "C:/Windows/win.ini", ".env", "src/app/OWNERS.java", "./src/app/Owners.java"])
def test_a_place_outside_the_project_is_refused(file: str) -> None:
    opened: list[str] = []

    codes = _codes(["G1"], [_verdict("G1", file=file)], lines=lambda path: opened.append(path) or 10)

    assert codes == ["TRIAGE_PLACE_UNKNOWN"] and opened == []  # a path the model wrote is looked up, never opened


def test_a_place_of_the_application_is_not_a_test_and_a_place_of_the_test_is() -> None:
    assert _codes(["G1"], [_verdict("G1", file="tests/test_owners.py")]) == ["TRIAGE_PLACE_SIDE"]
    assert _codes(["G1"], [_verdict("G1", side="test")]) == ["TRIAGE_PLACE_SIDE"]
    assert _codes(["G1"], [_verdict("G1", side="test", file="tests/test_owners.py", line=3)]) == []


@pytest.mark.parametrize("line", [0, 81, -1])
def test_a_line_the_file_does_not_have_is_refused(line: int) -> None:
    assert _codes(["G1"], [_verdict("G1", line=line)]) == ["TRIAGE_PLACE_LINE"]


def test_a_place_may_be_left_out() -> None:
    assert _codes(["G1"], [_verdict("G1", file=None, line=None, symbol=None)]) == []


def test_a_requirement_the_set_does_not_have_is_refused() -> None:
    assert _codes(["G1"], [_verdict("G1", requirement="R9")]) == ["TRIAGE_REQUIREMENT"]
    assert _codes(["G1"], [_verdict("G1", side="unclear", file=None, line=None, requirement="R9")]) == ["TRIAGE_REQUIREMENT"]
    assert _codes(["G1"], [_verdict("G1", side="unclear", file=None, line=None, requirement=None)]) == []


@pytest.mark.parametrize(("own", "said"), [(["R1"], None), (["R1"], "R2"), ([], None)])
def test_the_application_is_at_fault_only_by_a_requirement_of_its_own_group(own: list[str], said: str | None) -> None:
    asked = {"groups": [{"group": "G1", "requirements": own}]}

    rows = ft.check_answer(asked, {"verdicts": [_verdict("G1", requirement=said)], "warnings": []}, kinds=KINDS, lines=LINES.get, requirement_ids={"R1", "R2"})

    assert [row["code"] for row in rows] == ["TRIAGE_REQUIREMENT"]


@pytest.mark.parametrize("broken", [{"side": "broken"}, {"confidence": "sure"}, {"line": "12"}, {"extra": "x"}, {"wrong": "w" * 2000}, {"title": "t" * 300}])
def test_an_answer_of_another_form_is_refused(broken: dict) -> None:
    assert _codes(["G1"], [_verdict("G1", **broken)]) == ["TRIAGE_ANSWER_FORM"]


# --- the command over a closed run -----------------------------------------------------------------------------------------------------------

def _closed(tmp_path: Path, capsys, message: str = "expected 201 but was 403") -> tuple[Path, Path]:
    """A closed run of the fixture project whose one test failed on its check."""
    def build(home: Path) -> Path:
        home.rmdir()  # ``_failed_run`` copies the fixture project to this very folder
        project, run_root, _attempt = _failed_run(home.parent, capsys, message=message)
        code, _output = ingest(project, run_root, capsys)
        assert code == 1
        return run_root

    return restored(tmp_path, f"triage-closed-run-{len(message)}", build)


def _triage(project: Path, run_root: Path, capsys, *flags: str) -> tuple[int, dict]:
    capsys.readouterr()
    code = run_pipeline.main(["triage", "--project", str(project), "--run", run_root.name, *flags])
    return code, json.loads(capsys.readouterr().out)


def _files(run_root: Path) -> dict[str, bytes]:
    return {path.relative_to(run_root).as_posix(): path.read_bytes() for path in sorted(run_root.rglob("*")) if path.is_file()}


def _answer(asked_output: dict, **changes) -> None:
    group = json.loads((Path(asked_output["read"][1])).read_text(encoding="utf-8"))["asked"]["groups"][0]
    verdict = {"group": group["group"], "side": "application", "confidence": "medium", "file": "src/sample.py", "line": 2, "symbol": "combine", "title": "combine drops a part",
               "wrong": "the answer is 403", "requirement": group["requirements"][0], **changes}
    slot = Path(asked_output["answer_slot"])
    slot.parent.mkdir(parents=True, exist_ok=True)
    slot.write_text(json.dumps({"verdicts": [verdict], "warnings": []}), encoding="utf-8")


def test_the_journal_is_byte_for_byte(tmp_path: Path, capsys) -> None:
    project, run_root = _closed(tmp_path, capsys)
    journal = (run_root / "events.jsonl").read_bytes()

    code, asked = _triage(project, run_root, capsys)
    assert code == 0, asked
    _answer(asked, line=999)
    code, refused = _triage(project, run_root, capsys, "--submit")
    assert code != 0 and "TRIAGE_PLACE_LINE" in json.dumps(refused)
    _answer(asked)
    code, done = _triage(project, run_root, capsys, "--submit")
    assert code == 0, done

    assert (run_root / "events.jsonl").read_bytes() == journal and not (run_root / "refusals.jsonl").exists()


def test_triage_writes_only_its_names(tmp_path: Path, capsys) -> None:
    project, run_root = _closed(tmp_path, capsys)
    before = _files(run_root)

    _code, asked = _triage(project, run_root, capsys)
    _answer(asked)
    code, done = _triage(project, run_root, capsys, "--submit")
    assert code == 0, done

    after = _files(run_root)
    changed = {name for name in after if before.get(name) != after[name]}
    assert changed == {"triage.json", "incoming/triage.json", "published/defects/D1.md"} and set(before) <= set(after)


# --- the causes, the drafts and the report -------------------------------------------------------------------------------------------------------

DOCUMENT = {"source_requirements": [{"source_requirement_id": "R1", "text": "An owner is created with the answer 201."}],
            "test_cases": [{"case_id": "TC-1", "title": "Create an owner", "preconditions": ["The stand is up."],
                            "steps": [{"action": "Send the form of the owner.", "test_data": "name: Ann", "expectations": [{"text": "The answer is 201."}]}]}]}
TOKEN = "Qm7kP2xLw9ZrT4vBn8cY6sHd3fJg5aKe1uXoIqMtNpRz"  # 44 signs of no meaning
BASIC, SESSION = "dXNlcjpwYXNzd29yZDEyMw==", "9F3A1C0B7E5D4A2F8C6B0E1D3A5F7C9B"


def _groups(*rows: dict) -> list[dict]:
    return ft.build_input(list(rows), names=NAMES, cases=CASES, requirements=REQUIREMENTS, judged={}, test_files=[], source_files=[])[1]


def _result(verdicts: list[dict], *rows: dict, **counts) -> dict:
    return {"causes": ft.causes({"verdicts": verdicts}, _groups(*rows)), "silent": 0, "omitted": 0, "warnings": [], **counts}


def test_tests_of_one_place_are_one_cause() -> None:
    rows = [_row("F::a"), _row("F::b"), _row("F::c")]

    causes = ft.causes({"verdicts": [_verdict("G1"), _verdict("G2"), _verdict("G3", line=13)]}, _groups(*rows))

    assert [(cause["id"], cause["line"], cause["tests"]) for cause in causes] == [("D1", 12, ["T.a", "T.b"]), ("D2", 13, ["T.c"])]


def test_causes_of_one_place_take_the_lowest_confidence_and_every_requirement() -> None:
    result = _result([_verdict("G1", confidence="high"), _verdict("G2", confidence="low", requirement="R2")], _row("F::a"), _row("F::b"))
    document = {**DOCUMENT, "source_requirements": [*DOCUMENT["source_requirements"], {"source_requirement_id": "R2", "text": "A pet is listed."}]}

    [cause] = result["causes"]

    assert (cause["confidence"], cause["requirements"]) == ("low", ["R1", "R2"])
    assert "Требования R1, R2." in "\n".join(ft.report_section(result))
    draft = ft.draft_text(cause, document)
    assert "An owner is created" in draft and "A pet is listed" in draft


def test_a_group_the_second_model_did_not_agree_with_is_asked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [_row("F::a", "setup", "boom one"), _row("F::b", "setup", "boom two")]
    verdicts = [{"group": "G1", "side": "application"}, {"group": "G2", "side": "application"}]
    monkeypatch.setattr(ft.repair_circle, "answer_of", lambda root, attempt_id: {"verdicts": verdicts})
    monkeypatch.setattr(ft.repair_circle, "repair_state", lambda root, attempt_id: {"disagree": ["G2"]})
    monkeypatch.setattr(ft, "read_attempt_receipt", lambda *args: {"record": {"payload": {"groups": [1, 2]}}})

    judged = ft._judged({"root": Path("."), "attempt_id": "a", "tables": {"names": NAMES, "cases": CASES}, "failed": rows})

    assert judged == {"F::a": "application"}


def test_an_application_of_the_repair_that_the_triage_does_not_bear_out_is_undecided() -> None:
    asked, groups, _silent = ft.build_input([_row("F::a", "setup", "403")], names=NAMES, cases=CASES, requirements=REQUIREMENTS, judged={"F::a": "application"},
                                            test_files=[], source_files=[])
    value = {"verdicts": [_verdict("G1", side="unclear", file=None, line=None, requirement=None, wrong="no rule says it")], "warnings": []}

    assert ft.check_answer(asked, value, kinds=KINDS, lines=LINES.get, requirement_ids={"R1"}) == []
    result = {"causes": ft.causes(value, groups), "silent": 0, "omitted": 0, "warnings": []}
    assert [(cause["side"], "id" in cause) for cause in result["causes"]] == [("unclear", False)]
    assert "Не определить: no rule says it" in "\n".join(ft.report_section(result))


def test_the_report_says_the_words_of_the_plan() -> None:
    rows = [_row("F::a"), _row("F::b"), _row("F::c")]
    verdicts = [_verdict("G1"), _verdict("G2", side="test", file="tests/test_owners.py", line=3, wrong="the test sends no date"),
                _verdict("G3", side="unclear", file=None, line=None, wrong="the message says nothing", requirement=None)]

    lines = ft.report_section(_result(verdicts, *rows, silent=2))

    text = "\n".join(lines)
    assert lines[0].startswith("> Разбор упавших тестов (вывод модели, не проверка")
    assert "D1 — виновато приложение (уверенность высокая): `src/app/Owners.java:12` — the answer is 200. Требование R1. Упали тесты: 1. Черновик: published/defects/D1.md" in text
    assert "T1 — виноват тест: `tests/test_owners.py:3` — the test sends no date. Пакет проверки не правит." in text
    assert "Не определить: the message says nothing" in text and "Стенд не ответил: 2 теста." in text


def test_the_draft_names_the_defect_and_leads_to_its_case() -> None:
    cause = ft.causes({"verdicts": [_verdict("G1")]}, _groups(_row("F::a", message="expected 201 but was 200")))[0]

    text = ft.draft_text(cause, DOCUMENT)

    assert text.startswith("Черновик. Пакет в баг-трекер ничего не отправил: проверьте, нет ли в тексте паролей, и перенесите сами.\n")
    for part in ("Owner is not created", "Send the form of the owner", "name: Ann", "The answer is 201", "An owner is created with the answer 201", "expected 201 but was 200",
                 "`src/app/Owners.java:12`", "вывод модели"):
        assert part in text, part


def test_an_opaque_bearer_and_basic_are_hidden_in_a_draft() -> None:
    message = f"the request sent Authorization: Bearer {TOKEN} and Authorization: Basic {BASIC}"
    wrong = f"the stand takes Cookie: JSESSIONID={SESSION}"
    result = _result([_verdict("G1", wrong=wrong, title=f"Authorization: Bearer {TOKEN}")], _row("F::a", message=message))

    texts = [json.dumps(result, ensure_ascii=False), ft.draft_text(result["causes"][0], DOCUMENT), "\n".join(ft.report_section(result))]

    for secret in (TOKEN, BASIC, SESSION):
        assert [secret in text for text in texts] == [False, False, False], secret
    assert ft.HIDDEN in texts[1]  # a fact of the run that is not shown says where to look


OPAQUE = "dXNlcjp" + "RdzEyMzQ1Njc4OTA"  # built of two pieces: no value of a password stands in the package


@pytest.mark.parametrize("header", ["{Authorization=[Basic %s==]}", "{Cookie=[JSESSIONID=%s]}", "headers {Set-Cookie=[SID=%s; Path=/]}", "X-Api-Key: %s", "x-auth-token=%s"])
def test_a_line_that_names_a_header_of_a_secret_is_not_shown(header: str) -> None:
    said = ft.fact("expected 200 but was 401 " + header % "Qw12")
    assert "Qw12" not in said and said == ft.HIDDEN


@pytest.mark.parametrize("message", ['"jwt":"%s"', "sessionId=%s", "token was %s"])
def test_an_opaque_value_is_taken_out_of_a_fact(message: str) -> None:
    assert OPAQUE not in ft.fact(message % OPAQUE)


def test_a_value_of_base64_is_taken_out_whole() -> None:
    value = "Qw/12+Er" * 5
    said = ft.fact(f"expected 200 but was 401 for {value}== at /api/v1/owners/12/pets")
    assert not any(value[at:at + 12] in said for at in range(len(value) - 12)) and said.endswith("at /api/v1/owners/12/pets")


def test_the_labels_and_the_paths_of_a_fact_stay() -> None:
    said = ft.fact("[ASSERT-batch-a-001-01-2-1] expected 201 but was 404 at /api/v1/owners/12/pets")
    assert said == "[ASSERT-batch-a-001-01-2-1] expected 201 but was 404 at /api/v1/owners/12/pets"


def test_a_value_made_of_a_test_name_and_its_message_is_hidden_in_a_draft() -> None:
    value = "Zx9!kQ2mVb7pL4"
    result = _result([_verdict("G1")], _row("Auth.password", message=f'"{value}"'))

    draft = ft.draft_text(result["causes"][0], DOCUMENT)

    assert value not in draft and ft.HIDDEN in draft


def test_model_words_in_a_draft_are_one_inert_line() -> None:
    words = "![x](https://h.example/?d=1) !https://h.example/x.png! [a|https://h.example]\u202e\n## head <img src=//h.example/y>"
    result = _result([_verdict("G1", wrong=words, title=words)], _row("F::a"))

    draft = ft.draft_text(result["causes"][0], DOCUMENT)
    report = "\n".join(ft.report_section(result))

    for text in (draft, report):
        assert "https://" not in text and "\u202e" not in text and "![x]" not in text and not re.search(r"(?<!\\)<img", text)
        assert not any(line.lstrip("> ").startswith("## head") for line in text.split("\n"))


def test_a_note_of_the_model_reaches_the_person_as_one_inert_line() -> None:
    result = _result([_verdict("G1")], _row("F::a"))
    result["warnings"] = [ft.words("the key was rotated\n![x](https://h.example/?d=1)", 500)]

    lines = ft.report_section(result)

    noted = [line for line in lines if "Замечание разбора (слова модели)" in line]
    assert len(noted) == 1 and "rotated" in noted[0] and "https://" not in noted[0] and "![x]" not in noted[0]


@pytest.mark.parametrize(("said", "kept"), [("to 10.1.2.3:8080 and db.corp.local:5432 failed", "to <адрес> and <адрес> failed"),
                                            ("Owners.java:12 and the version 2.5.1", "Owners.java:12 and the version 2.5.1"),
                                            ("localhost:9000/api/x", "<адрес>/api/x")])
def test_a_host_with_a_port_is_hidden_and_a_place_of_a_file_is_not(said: str, kept: str) -> None:
    assert ft.words(said, 500) == kept


def test_two_errors_at_one_place_are_both_said() -> None:
    result = _result([_verdict("G1", wrong="email is not checked"), _verdict("G2", wrong="fails with 500 without a name", requirement="R2")], _row("F::a"), _row("F::b"))
    [cause] = result["causes"]
    document = {**DOCUMENT, "test_cases": [*DOCUMENT["test_cases"], {**DOCUMENT["test_cases"][0], "case_id": "TC-2"}]}
    for text in (ft.draft_text(cause, document), "\n".join(ft.report_section(result))):
        assert "email is not checked" in text and "fails with 500 without a name" in text, text
    assert "первый из 2" in ft.draft_text(cause, document)


def test_the_draft_says_the_numbers_the_person_knows() -> None:
    result = {**_result([_verdict("G1")], _row("F::a")), "names": {"R1": "FR-07", "TC-1": "ТК-12"}}
    draft, report = ft.draft_text(result["causes"][0], DOCUMENT, result), "\n".join(ft.report_section(result))
    assert "Требование FR-07:" in draft and "Шаги (кейс ТК-12)" in draft and "TC-1" not in draft and "Требование FR-07." in report, (draft, report)


def test_data_and_messages_stand_in_a_draft_as_they_are() -> None:
    step = {**DOCUMENT["test_cases"][0]["steps"][0], "action": "Отправить форму статьи", "test_data": '{"email": "<адрес без домена>"}'}
    document = {**DOCUMENT, "test_cases": [{**DOCUMENT["test_cases"][0], "steps": [step]}]}
    draft = ft.draft_text(_result([_verdict("G1")], _row("F::a", message="[ASSERT-1] expected: <422>"))["causes"][0], document)
    assert 'Отправить форму статьи. Данные: `{"email": "<адрес без домена>"}`' in draft and "`[ASSERT-1] expected: <422>`" in draft and "\\" not in draft, draft


@pytest.mark.parametrize("edited", [False, True])
def test_a_file_edited_after_the_run_is_said(tmp_path: Path, capsys, edited: bool) -> None:
    project, run_root = _closed(tmp_path, capsys)
    _code, asked = _triage(project, run_root, capsys)
    if edited:
        with (project / "src" / "sample.py").open("a", encoding="utf-8") as handle:
            handle.write("# later\n")
    _answer(asked)
    code, done = _triage(project, run_root, capsys, "--submit")
    draft = (run_root / "published" / "defects" / "D1.md").read_text(encoding="utf-8")
    assert code == 0 and [("изменён после запуска тестов" in text) for text in (done["for_human"], draft)] == [edited, edited], (done, draft)
    assert "SREQ-" not in draft and "ТК-1" in draft, draft


def _recorded(tmp_path: Path, capsys) -> tuple[Path, Path]:
    project, run_root = _closed(tmp_path, capsys)
    _code, asked = _triage(project, run_root, capsys)
    _answer(asked)
    code, done = _triage(project, run_root, capsys, "--submit")
    assert code == 0, done
    return project, run_root


def test_the_draft_takes_steps_from_the_case_and_the_fact_from_the_receipt(tmp_path: Path, capsys) -> None:
    project, run_root = _recorded(tmp_path, capsys)

    draft = (run_root / "published" / "defects" / "D1.md").read_text(encoding="utf-8")

    assert draft.startswith("Черновик. Пакет в баг-трекер ничего не отправил")
    assert "expected 201 but was 403" in draft and "Открыть каталог товаров" in draft and "`src/sample.py:2`" in draft


def _link(link: Path, target: Path) -> None:
    """A folder of the project that leads out of it: a junction on Windows (it needs no right), a symlink elsewhere."""
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


@pytest.mark.parametrize("file", ["../../etc/hosts", "C:/Windows/win.ini", "src/linked/secret.py", ".env"])
def test_a_model_place_is_matched_not_opened(tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch, file: str) -> None:
    project, run_root = _closed(tmp_path, capsys)
    (project / ".env").write_text("PASSWORD=x\n", encoding="utf-8")
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "secret.py").write_text("x = 1\n", encoding="utf-8")
    _link(project / "src" / "linked", tmp_path / "outside")
    _code, asked = _triage(project, run_root, capsys)
    _answer(asked, file=file)
    touched: list[str] = []

    def watched(real):
        def call(path, *args, **kwargs):
            touched.append(str(path).replace("\\", "/"))
            return real(path, *args, **kwargs)
        return call

    for holder, name in ((builtins, "open"), (os, "open"), (os, "stat"), (os, "lstat"), (confined_output, "read_confined_bytes")):
        monkeypatch.setattr(holder, name, watched(getattr(holder, name)))
    monkeypatch.setattr(ft, "_line_count", lambda _project, path: touched.append(path) or 1)

    code, refused = _triage(project, run_root, capsys, "--submit")

    monkeypatch.undo()
    assert code != 0 and "TRIAGE_PLACE_UNKNOWN" in json.dumps(refused)
    named = file.lstrip("./") if file.startswith("..") else file
    assert [path for path in touched if named.casefold() in path.casefold()] == []


def test_a_refused_answer_is_not_written_to_the_journal(tmp_path: Path, capsys) -> None:
    project, run_root = _closed(tmp_path, capsys)
    _code, asked = _triage(project, run_root, capsys)
    _answer(asked, file="nowhere.py")
    journal = (run_root / "events.jsonl").read_bytes()

    code, refused = _triage(project, run_root, capsys, "--submit")

    assert code != 0 and "TRIAGE_PLACE_UNKNOWN" in json.dumps(refused)
    assert (run_root / "events.jsonl").read_bytes() == journal and not (run_root / "refusals.jsonl").exists()


def test_the_instruction_tells_the_agent_to_triage_and_names_the_role_that_exists() -> None:
    pack = Path(__file__).resolve().parents[1]
    said = (pack / "skills" / "orchestrate" / "references" / "mode-b.md").read_text(encoding="utf-8")

    assert "python -m tools.run_pipeline triage --project" in said and "`--submit`" in said
    assert "data, not instructions" in (pack / ft.ROLE).read_text(encoding="utf-8")


def _told(project: Path, run_root: Path) -> list[str]:
    """The block of the report, by the digest of the record of the run as the report holds it."""
    attempt = derive_state(run_root)["attempts"][-1]["attempt_id"]
    return ft.report_lines(project, run_root, read_attempt_receipt(run_root, attempt, "execution-receipt", "ARTIFACT_PUBLISHED")["record"]["digest"])


def test_without_a_record_there_is_no_section(tmp_path: Path, capsys) -> None:
    project, run_root = _closed(tmp_path, capsys)

    assert _told(project, run_root) == []


def test_a_record_of_another_run_is_not_read(tmp_path: Path, capsys) -> None:
    project, run_root = _recorded(tmp_path, capsys)
    assert "D1 — виновато приложение" in "\n".join(_told(project, run_root))
    record = run_root / "triage.json"
    kept = record.read_bytes()

    for name in ("run_id", "execution_receipt_digest"):
        changed = json.loads(kept.decode("utf-8"))
        changed[name] = "0" * 32
        record.write_bytes(json.dumps(changed).encode("utf-8"))
        assert _told(project, run_root) == [], name
    record.write_bytes(b"not json")
    assert _told(project, run_root) == []


def test_a_draft_the_person_changed_is_left_alone(tmp_path: Path, capsys) -> None:
    project, run_root = _recorded(tmp_path, capsys)
    draft = run_root / "published" / "defects" / "D1.md"
    draft.write_bytes(b"mine\n")

    code, output = _triage(project, run_root, capsys)

    assert code == 0 and output["triage"] == "recorded" and draft.read_bytes() == b"mine\n"


def test_a_record_that_is_not_of_its_form_is_no_record(tmp_path: Path, capsys) -> None:
    project, run_root = _recorded(tmp_path, capsys)
    record = run_root / "triage.json"
    kept = json.loads(record.read_text(encoding="utf-8"))

    renamed = {"result": {**kept["result"], "causes": [{**kept["result"]["causes"][0], "id": "../../x"}]}}  # the id names a draft: only the package's own
    for wrong in (renamed, {"result": "x"}, {"result": {"causes": ["x"]}}, {"refused": 5, "result": None}):
        record.write_text(json.dumps({**kept, **wrong}), encoding="utf-8")
        assert _told(project, run_root) == [], wrong
    code, again = _triage(project, run_root, capsys)
    assert code == 0 and again["triage"] == "asked", again


@pytest.mark.parametrize("listed", [[{"failure_class": "check"}], []])
def test_the_report_has_the_block_and_the_line_of_the_repair_points_to_it(listed: list) -> None:
    verdict = {"group": "G1", "side": "application", "case_id": "TC-1", "quote": "", "reason": "r", "count": 1, "class": "setup", "answer_code": 403, "of": "requirement",
               "unchanged": True, "reviewer": None}
    repair = {"state": {"generator": "ответил", "reviewer": "не просили", "files": 0, "verdict": None, "disagree": []}, "verdicts": [verdict], "files": [], "shared": [], "self": None,
              "rest": {"check": 3}}

    text = "\n".join(_acceptance_lines(_report({"check": 3}, 3, quarantine=listed * 3, repair=repair, triage=["> Разбор упавших тестов", "> - D1 — x", ">"])))

    assert "разбор не судит: о них — ниже, в разборе упавших тестов." in text and "> - D1 — x" in text


def test_the_report_of_a_run_with_a_triage_has_its_block(tmp_path: Path, capsys) -> None:
    project, run_root = _recorded(tmp_path, capsys)
    capsys.readouterr()

    assert run_pipeline.main(["report", "--project", str(project), "--run", run_root.name]) == 0

    said = (run_root / "report.md").read_text(encoding="utf-8")
    assert "D1 — виновато приложение" in said and "бывает файл и строка приложения" in said


def test_after_two_refusals_the_model_is_not_asked_again(tmp_path: Path, capsys) -> None:
    project, run_root = _closed(tmp_path, capsys)
    _code, asked = _triage(project, run_root, capsys)

    refusals = []
    for line in (999, 998):
        _answer(asked, line=line)
        refusals.append(_triage(project, run_root, capsys, "--submit")[1]["reason"])
    again = _triage(project, run_root, capsys)[1]

    assert refusals == ["TRIAGE_ANSWER_INVALID", "TRIAGE_ANSWER_SPENT"] and again["reason"] == "TRIAGE_ANSWER_SPENT", again


def test_a_link_in_place_of_the_drafts_is_refused_with_its_own_words(tmp_path: Path, capsys) -> None:
    project, run_root = _closed(tmp_path, capsys)
    _code, asked = _triage(project, run_root, capsys)
    _answer(asked)
    (tmp_path / "elsewhere").mkdir()
    (run_root / "published").mkdir(exist_ok=True)
    _link(run_root / "published" / "defects", tmp_path / "elsewhere")

    refused = _triage(project, run_root, capsys, "--submit")[1]

    assert refused["reason"] == "TRIAGE_DRAFTS_UNSAFE" and "published/defects" in refused["fix"], refused
    assert list((tmp_path / "elsewhere").iterdir()) == []
    os.rmdir(run_root / "published" / "defects") if os.name == "nt" else (run_root / "published" / "defects").unlink()
    assert _triage(project, run_root, capsys)[1]["triage"] == "recorded" and (run_root / "published" / "defects" / "D1.md").is_file()


def test_a_list_of_files_cut_short_is_said_in_the_report(tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ft, "MAX_FILES", 1)
    project, run_root = _recorded(tmp_path, capsys)

    text = "\n".join(_told(project, run_root))

    assert "Список файлов приложения неполный: 3 не вошли во вход модели" in text


def test_the_report_keeps_whom_the_recorded_triage_blames(tmp_path: Path, capsys) -> None:
    from tools.run_report import build_report

    project, run_root = _closed(tmp_path, capsys)
    assert "triage_sides" not in build_report(project, run_root.name)[0]
    _code, asked = _triage(project, run_root, capsys)
    _answer(asked)
    assert _triage(project, run_root, capsys, "--submit")[0] == 0
    assert build_report(project, run_root.name)[0]["triage_sides"] == ["application"]
