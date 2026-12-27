"""v0.11 В19, step 2: the file of the collection beside the accepted set, what the report says of it, and the words that keep the agent from running it."""
from __future__ import annotations

import copy
from pathlib import Path

import pytest

from tests import test_profile_flows as flows
from tests import test_rework_stage as rework
from tests.helpers_project import junction
from tests.test_collection_postman import _at, _case, _doc, _from, _out, _step
from tests.test_pack_profile import copy_profile
from tools import collection_file, confined_output, model_inputs, model_records, run_report
from tools import review_steps
from tools.collection_file import collection, file_name, lines
from tools.collection_postman import ONLY_STAND, WARNING, build, render

PACK = Path(__file__).resolve().parents[1]


def _manual(order: int) -> dict:
    return {**_step(order, "GET", "/x"), "operation": None, "manual_only": True, "test_data": "—"}


def _document(requests: int, manual: int, *, method: str = "GET") -> dict:
    steps = [_step(order, method, f"/p{order}") for order in range(1, requests + 1)]
    steps += [_manual(order) for order in range(requests + 1, requests + manual + 1)]
    return _doc(_case(1, *steps))


@pytest.fixture
def run(tmp_path: Path) -> tuple[Path, Path, Path]:
    """``(project, the folder of a run, its published folder)``."""
    root = tmp_path / "project" / ".pilot-runs" / "run1"
    (root / "published").mkdir(parents=True)
    return tmp_path / "project", root, root / "published"


def _files(published: Path) -> list[str]:
    return sorted(path.name for path in published.iterdir())


# ---- the file -----------------------------------------------------------------------------------------------------------------------------


def test_the_file_is_written_where_two_steps_of_five_have_a_request(run) -> None:
    document = _document(2, 3)
    found = collection(*run, document)
    assert found["file"] == file_name(document) and (found["requests"], found["steps"]) == (2, 5)
    assert (run[2] / found["file"]).read_bytes() == render(build(document)[0])


def test_under_the_share_no_file_is_written_and_the_numbers_are_said(run) -> None:
    assert collection(*run, _document(1, 2)) == {"share": [1, 3]}
    assert _files(run[2]) == []
    assert lines({"share": [1, 3]}) == ["- Файл для Postman и Insomnia не создан: запрос есть у 1 шага из 3."]


def test_a_set_without_a_request_has_no_file_and_no_word(run) -> None:
    assert collection(*run, _document(0, 2)) == {} and _files(run[2]) == []
    assert lines(None) == []


def test_two_builds_of_one_document_are_the_same_bytes() -> None:
    document = _document(2, 0)
    assert render(build(document)[0]) == render(build(copy.deepcopy(document))[0])


def test_other_bytes_under_the_name_are_left_and_named_and_not_offered(run) -> None:
    document = _document(2, 0)
    (run[2] / file_name(document)).write_bytes(b'{"info": {}}\n')
    assert collection(*run, document) == {"foreign": file_name(document)}
    assert (run[2] / file_name(document)).read_bytes() == b'{"info": {}}\n'
    assert "не тот, что строит пакет" in lines({"foreign": "a.postman.json"})[0] and "не импортируйте" in lines({"foreign": "a.postman.json"})[0]


def test_a_file_that_appears_just_before_the_write_is_left_as_it_is(run, monkeypatch: pytest.MonkeyPatch) -> None:
    document = _document(2, 0)
    path = run[2] / file_name(document)
    write = confined_output.create_confined_bytes_exclusive

    def late(*arguments):
        path.write_bytes(b"the person's")
        return write(*arguments)

    monkeypatch.setattr(confined_output, "create_confined_bytes_exclusive", late)
    assert collection(*run, document) == {"foreign": path.name}
    assert path.read_bytes() == b"the person's" and _files(run[2]) == [path.name]


def test_a_second_call_names_its_own_file_again(run) -> None:
    document = _document(2, 0)
    assert collection(*run, document) == collection(*run, document)
    assert _files(run[2]) == [file_name(document)]


def test_a_junction_under_the_name_is_not_followed(run, tmp_path: Path) -> None:
    document = _document(2, 0)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    junction(run[2] / file_name(document), elsewhere)
    assert collection(*run, document) == {"foreign": file_name(document)}
    assert list(elsewhere.iterdir()) == []


def test_a_write_that_fails_is_a_code_without_its_words(run, monkeypatch: pytest.MonkeyPatch) -> None:
    def refused(*_arguments):
        raise PermissionError("C:/secret/place")

    monkeypatch.setattr(confined_output, "create_confined_bytes_exclusive", refused)
    document = _document(2, 0)
    found = collection(*run, document)
    assert found == {"failed": file_name(document), "code": "PermissionError"}
    assert "PermissionError" in lines(found)[0] and "secret" not in lines(found)[0]


def test_a_builder_that_fails_does_not_raise(run) -> None:
    broken = {"document_id": "d", "revision": 1, "test_cases": [{}]}
    assert collection(*run, broken) == {"failed": "d.r1.postman.json", "code": "KeyError"}


# ---- the words of the report -----------------------------------------------------------------------------------------------------------------


def test_the_lines_of_a_file_say_where_it_is_and_what_running_it_does(run) -> None:
    deleting = _doc(_case(1, _step(1, "GET", "/a"), _step(2, "DELETE", "/a/1")))
    said = "\n".join(lines(collection(*run, deleting)))
    assert f"published/{file_name(deleting)}" in said and "запросы у 2 из 2 шагов" in said and "base_url" in said
    assert "Импортируй" in said and ONLY_STAND in said and WARNING in said
    assert "Запросов, которые удаляют данные: 1 (ТК-1), из них 1 — по готовому адресу" in said
    assert "остальные" not in said and "auth_scheme" not in said


def test_the_lines_name_the_steps_without_a_request_and_the_scheme_of_the_token(run) -> None:
    login = _step(1, "POST", "/login", outputs=[_out("token", "/token")])
    reading = _step(2, "GET", "/a", _at(1, "header", "Authorization", _from("STEP-1", "token")))
    said = "\n".join(lines(collection(*run, _doc(_case(1, login, reading, _manual(3))))))
    assert "запросы у 2 из 3 шагов; остальные" in said
    assert "в auth_scheme — слово перед токеном с пробелом, как в документе (бывает «Bearer » или «Token »)" in said


@pytest.mark.parametrize(("pack", "other"), [("sha256:" + "a" * 64, True), (None, False), ("today", False)], ids=["another version", "not recorded", "the same version"])
def test_a_collection_of_another_version_is_not_called_foreign(run, monkeypatch: pytest.MonkeyPatch, pack: str | None, other: bool) -> None:
    """Live (28.12): after an update of the package its own untouched file was «не тот, что строит пакет: удалите»."""
    project, root, published = run
    document = _document(2, 0)
    (published / file_name(document)).write_bytes(b'{"info": {}}\n')
    (published / f"{document['document_id']}.r{document['revision']}.zephyr-scale.csv").write_bytes(b"x")
    monkeypatch.setattr(model_inputs, "skill_pack_digest", lambda: "today")
    monkeypatch.setattr(model_records, "run_pack", lambda _root, _attempt: pack)
    monkeypatch.setattr(run_report, "_print_rule", lambda *_given: False)
    said = " ".join(run_report._collection_bullets(run_report._collection_key(project, root, document, {"outcome": "ACCEPTED"}, "attempt", {})))
    assert ("другая версия пакета" in said) is ("Запускайте только на тестовом стенде" in said) is other and ("Удалите" in said) is not other, said


def test_a_choice_of_cases_does_not_touch_the_collection_and_the_line_says_so() -> None:
    found = {"file": "a.postman.json", "requests": 1, "steps": 1, "deletes": 0, "ready_deletes": 0, "delete_cases": [], "scheme": False}
    assert "выбор кейсов на неё не действует" in "\n".join(lines(found, chosen=True))
    assert "выбор" not in "\n".join(lines(found))


def test_the_report_tells_the_collection_apart_from_the_applied_choice() -> None:
    found = {"file": "a.postman.json", "requests": 1, "steps": 1, "deletes": 0, "ready_deletes": 0, "delete_cases": [], "scheme": False}
    applied = {"collection": found, "zephyr_file": {"choice": {"state": "applied"}}}
    assert "выбор кейсов на неё не действует" in run_report._collection_bullets(applied)[-1]
    assert "выбор" not in "\n".join(run_report._collection_bullets({"collection": found, "zephyr_file": {}}))


# ---- a run ------------------------------------------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def pack(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return copy_profile(tmp_path_factory.mktemp("collection-pack") / "pack", "cases-only")


def test_the_accepted_set_of_a_run_has_its_collection_and_the_report_names_it(pack: Path, tmp_path: Path) -> None:
    run = flows._front(pack, tmp_path, "cases-only-v1", requirements=1)
    path = Path(run["fragments"][0])
    path.write_bytes(flows.json.dumps(flows._automated(flows.json.loads(path.read_bytes())), ensure_ascii=False).encode("utf-8"))
    flows._cases_to_effective(pack, run)
    [found] = (run["run_root"] / "published").glob("*.postman.json")  # written where the set is published, before any finish
    assert b'"url": "{{base_url}}/products"' in found.read_bytes()
    flows._status(pack, run["project"], run["run_root"].name, "closure", "finish")
    report = run_report.write_report(run["project"], run["run_root"].name)
    assert f"published/{found.name}" in (run["run_root"] / "report.md").read_text(encoding="utf-8"), report


def test_a_set_published_after_a_rework_gets_its_collection_and_the_line_of_a_partial_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    made: list[dict] = []
    run, _said = rework._reviewed(tmp_path, monkeypatch)
    monkeypatch.setattr(review_steps, "collection", lambda _project, _root, _published, document, _mark: made.append(document) or {})
    rework._closed(run, capsys)
    assert [document["revision"] for document in made] == [2]
    monkeypatch.setattr(collection_file, "collection", lambda *_arguments: {"share": [1, 9]})
    run_report.write_report(run["run_root"].parent.parent, run["run_root"].name)
    assert "запрос есть у 1 шага из 9" in (run["run_root"] / "report.md").read_text(encoding="utf-8")


# ---- the agent does not run it -----------------------------------------------------------------------------------------------------------------


def test_the_skill_forbids_the_agent_to_run_or_import_the_collection() -> None:
    text = (PACK / "skills" / "orchestrate" / "SKILL.md").read_text(encoding="utf-8")
    [line] = [line for line in text.splitlines() if "postman.json" in line]
    assert "never run or import it" in line and all(word in line for word in ("newman", "postman", "npx", "curl", "browser"))
    assert "импортируй" not in text.lower()


def test_the_how_to_tells_the_person_what_the_file_is() -> None:
    [line] = [line for line in (PACK / "HOW-TO-USE.md").read_text(encoding="utf-8").splitlines() if "postman.json" in line]
    assert "Postman" in line and "Insomnia" in line and "тестовой среде" in line
