"""v0.11 В19, step 2: the file of the collection beside the accepted set, what the report says of it, and the words that keep the agent from running it."""
from __future__ import annotations

import copy
from pathlib import Path

import pytest

from tests import test_profile_flows as flows
from tests.helpers_project import junction
from tests.test_collection_postman import _case, _check, _doc, _lit, _step
from tests.test_pack_profile import copy_profile
from tools import confined_output, run_report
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
    assert "не тот, что строит пакет" in lines({"foreign": "a.postman.json"})[0] and "не импортируй" in lines({"foreign": "a.postman.json"})[0]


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

    monkeypatch.setattr(confined_output, "atomic_write_confined_bytes_at_root", refused)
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
    token = _step(1, "GET", "/a", inputs=[_lit("body", "/x", "1")])
    token["inputs"] = [{"input_id": "INPUT-9", "display_order": 1, "target": {"location": "header", "name": "Authorization"}, "semantic_type": "string",
                        "source": {"kind": "secret_handle", "handle": "h", "safe_label": "токен"}, "type_provenance": ["a:1"]}]
    document = _doc(_case(1, token, _manual(2)), valid=False)
    said = "\n".join(lines(collection(*run, document)))
    assert "запросы у 1 из 2 шагов; остальные" in said and "auth_scheme" in said


def test_a_choice_of_cases_does_not_touch_the_collection_and_the_line_says_so() -> None:
    found = {"file": "a.postman.json", "requests": 1, "steps": 1, "deletes": 0, "ready_deletes": 0, "delete_cases": [], "scheme": False}
    assert "выбор кейсов на неё не действует" in "\n".join(lines(found, chosen=True))
    assert "выбор" not in "\n".join(lines(found))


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


# ---- the agent does not run it -----------------------------------------------------------------------------------------------------------------


def test_the_skill_forbids_the_agent_to_run_or_import_the_collection() -> None:
    text = (PACK / "skills" / "orchestrate" / "SKILL.md").read_text(encoding="utf-8")
    [line] = [line for line in text.splitlines() if "postman.json" in line]
    assert "never run or import it" in line and all(word in line for word in ("newman", "postman", "npx", "curl", "browser"))
    assert "импортируй" not in text.lower()


def test_the_how_to_tells_the_person_what_the_file_is() -> None:
    [line] = [line for line in (PACK / "HOW-TO-USE.md").read_text(encoding="utf-8").splitlines() if "postman.json" in line]
    assert "Postman" in line and "Insomnia" in line and "тестовом стенде" in line
