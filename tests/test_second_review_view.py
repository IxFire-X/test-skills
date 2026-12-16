"""C18, the second review of the automation reads what changed: the files that did not are named by their digests; the view and the tables hold the cases that did.
Where the code cannot tell what the reader may skip, the view is whole, as it was."""
from __future__ import annotations

import copy
import hashlib
import re

import pytest

from tests.helpers_short import full_rows, generated, shaped_document
from tools.automation_text import render

DIGEST = "sha256:" + "0" * 64
LEGEND = ("остальные файлы первое ревью читало, с тех пор не менялись; в `reviewed_files` назови и их, в `reviewed_symbol_pairs` — все пары таблицы «символы». "
          "Ниже связи и кейсы, которые изменились или названы первым ревью; к остальным у него блокирующих замечаний нет")
FILES = {f"FILE-{n}": f"def test_{n}():\n    assert {n} == {n}\n" for n in range(1, 5)}
METHODS = {f"TC-batch-a-00{n}": (f"FILE-{n}", f"SYMBOL-00{n}") for n in range(1, 5)}


def _pair(*, files: dict[str, str] | None = None) -> tuple[dict, dict, dict]:
    """(document, r1, r2): four cases, four files, one method each; r2 is r1 with the text of FILE-2 changed."""
    document = shaped_document(*({"steps": [2, 1]} for _ in METHODS))
    first = generated(document, dict(files or FILES), METHODS)
    first["artifacts"]["implementation_relations"] = full_rows(document, METHODS)
    second = copy.deepcopy(first)
    second["artifacts"]["automation_revision"] = 2
    _edit(second, "FILE-2", lambda text: text + "// corrected\n")
    return document, first, second


def _edit(answer: dict, file_id: str, change) -> None:
    row = next(row for row in answer["artifacts"]["generated_files"] if row["file_id"] == file_id)
    row["content"] = change(row["content"])
    row["content_digest"] = "sha256:" + hashlib.sha256(row["content"].encode("utf-8")).hexdigest()


def _review(*, blocking: tuple[list[str], ...] = (), corrections: tuple[list[str], ...] = (), warning: list[str] | None = None) -> dict:
    findings = [{"severity": "BLOCKING", "code": "X", "message": "m", "evidence": ["e"], "related_ids": ids} for ids in blocking]
    if warning is not None:
        findings.append({"severity": "WARNING", "code": "W", "message": "m", "evidence": ["e"], "related_ids": warning})
    return {"artifacts": {"autotest_review": {"verdict": "ТРЕБУЕТ ДОРАБОТКИ" if blocking else "AUTO_FIX_APPLIED", "findings": findings,
                                              "corrections": [{"id": f"FIX-{n}", "related_ids": ids, "description": "d"} for n, ids in enumerate(corrections, 1)]}}}


def _render(document: dict, first: dict | None, second: dict, review: dict | None = None) -> list[tuple[str, str, bytes]]:
    return render(second, DIGEST, document, predecessor=first, review=review)


def _code(rows) -> list[str]:
    return sorted(re.search(r"\.(FILE-[^.]+)", name).group(1) for name, basis, _data in rows if basis == "код")


def _text(rows, basis: str) -> str:
    return "\n".join(data.decode("utf-8") for _name, found, data in rows if found == basis)


def _cases(rows) -> list[str]:
    return sorted(set(re.findall(r"^### (TC-\S+)", _text(rows, "вид кейсов"), re.M)))


def test_a_file_that_did_not_change_is_not_read_but_named_by_its_digest() -> None:
    document, first, second = _pair()
    rows = _render(document, first, second, _review(corrections=(["TC-batch-a-002"],)))
    assert _code(rows) == ["FILE-2"]
    tables = _text(rows, "таблицы")
    for file_id in ("FILE-1", "FILE-3", "FILE-4"):
        digest = next(row["content_digest"] for row in second["artifacts"]["generated_files"] if row["file_id"] == file_id)
        assert re.search(rf"{file_id}\b.*{digest}.*не менялся с r1", tables)


def test_the_legend_tells_the_review_to_name_the_unchanged_files_too() -> None:
    document, first, second = _pair()
    assert LEGEND in _text(_render(document, first, second, _review(corrections=(["TC-batch-a-002"],))), "таблицы")


def test_the_view_and_the_tables_hold_the_cases_of_the_changed_file_only() -> None:
    document, first, second = _pair()
    rows = _render(document, first, second, _review(corrections=(["TC-batch-a-002"],)))
    assert _cases(rows) == ["TC-batch-a-002"]
    tables = _text(rows, "таблицы")
    assert "TC-batch-a-002" in tables and not any(f"TC-batch-a-00{n} " in tables.split("## связи")[1] for n in (1, 3, 4))
    assert all(case in _text(rows, "вид кейсов") for case in ("TC-batch-a-001", "TC-batch-a-003", "TC-batch-a-004"))  # the cases left out are named in one line


def test_the_tables_keep_every_file_and_every_symbol_for_the_review_to_list() -> None:
    document, first, second = _pair()
    tables = _text(_render(document, first, second, _review(corrections=(["TC-batch-a-002"],))), "таблицы")
    for row in second["artifacts"]["generated_files"]:
        assert row["file_id"] in tables and row["content_digest"] in tables
    for row in second["artifacts"]["generated_symbols"]:
        assert row["symbol_id"] in tables


def test_a_case_whose_method_moved_is_shown_though_neither_file_changed() -> None:
    document, first, second = _pair()
    relations = second["artifacts"]["implementation_relations"]
    relations += [{**row, "file_id": "FILE-3", "symbol_id": "SYMBOL-003"} for row in relations if row["case_id"] == "TC-batch-a-004"]  # the case 4 is tested by a method of FILE-3 too
    rows = _render(document, first, second, _review(corrections=(["TC-batch-a-002"],)))
    assert _cases(rows) == ["TC-batch-a-002", "TC-batch-a-004"] and _code(rows) == ["FILE-2", "FILE-3", "FILE-4"]


# ---- the whole view, as before ----------------------------------------------------------------------------------------------------------------

def _no_predecessor(document, first, second):
    return None, second


def _file_removed(document, first, second):
    second["artifacts"]["generated_files"].pop(3)
    second["artifacts"]["generated_symbols"].pop(3)
    second["artifacts"]["implementation_relations"] = [row for row in second["artifacts"]["implementation_relations"] if row["case_id"] != "TC-batch-a-004"]
    return first, second


def _changed_file_named_by_an_unchanged_one(document, first, second):
    for answer in (first, second):
        _edit(answer, "FILE-3", lambda text: text + "# uses test_2 of FILE-2\n")
    return first, second


def _excluded_cases_changed(document, first, second):
    second["artifacts"]["excluded_cases"] = [{"case_id": "TC-batch-a-004"}]
    return first, second


def _manual_dispositions_changed(document, first, second):
    second["artifacts"]["manual_dispositions"] = [{"case_id": "TC-batch-a-001", "step_id": "STEP-batch-a-001-01"}]
    return first, second


def _tables_that_code_cannot_read(document, first, second):
    second["artifacts"]["implementation_relations"][0]["kind"] = "unheard-of"
    return first, second


@pytest.mark.parametrize("spoil", [_no_predecessor, _file_removed, _changed_file_named_by_an_unchanged_one,
                                   _excluded_cases_changed, _manual_dispositions_changed, _tables_that_code_cannot_read], ids=lambda f: f.__name__.strip("_"))
def test_where_the_code_cannot_tell_what_to_skip_the_view_is_whole_as_it_was(spoil) -> None:
    document, first, second = _pair()
    first, second = spoil(document, first, second)
    assert _render(document, first, second, _review(corrections=(["TC-batch-a-002"],))) == render(second, DIGEST, document)


# ---- the findings of the first review: always whole -------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("ids", "cases", "files"), [
    (["TC-batch-a-003"], ["TC-batch-a-002", "TC-batch-a-003"], ["FILE-2", "FILE-3"]),  # a case: itself and the file of its method
    (["SYMBOL-004"], ["TC-batch-a-002", "TC-batch-a-004"], ["FILE-2", "FILE-4"]),  # a symbol: its file and the cases that point to it
    (["STEP-batch-a-001-02"], ["TC-batch-a-001", "TC-batch-a-002"], ["FILE-1", "FILE-2"]),  # a step: its case
    (["ASSERT-batch-a-003-01-1"], ["TC-batch-a-002", "TC-batch-a-003"], ["FILE-2", "FILE-3"]),  # an assertion: its case
    (["FILE-1"], ["TC-batch-a-001", "TC-batch-a-002"], ["FILE-1", "FILE-2"]),  # a file: itself and its cases
])
def test_what_a_blocking_finding_or_a_correction_names_is_shown_whole_though_it_did_not_change(ids: list[str], cases: list[str], files: list[str]) -> None:
    document, first, second = _pair()
    for review in (_review(blocking=(ids,)), _review(corrections=(ids,))):
        rows = _render(document, first, second, review)
        assert _cases(rows) == cases and _code(rows) == files


def test_a_warning_names_nothing_the_view_must_show() -> None:
    document, first, second = _pair()
    rows = _render(document, first, second, _review(blocking=(["TC-batch-a-002"],), warning=["TC-batch-a-004"]))
    assert _cases(rows) == ["TC-batch-a-002"] and _code(rows) == ["FILE-2"]


@pytest.mark.parametrize("ids", [["NOTHING-KNOWN"], ["REVIEW-1"]])
def test_a_finding_that_names_no_case_and_no_file_makes_the_view_whole(ids: list[str]) -> None:
    document, first, second = _pair()
    assert _render(document, first, second, _review(blocking=(ids,))) == render(second, DIGEST, document)


def test_without_the_review_of_the_first_the_view_is_whole() -> None:
    document, first, second = _pair()
    assert _render(document, first, second, None) == render(second, DIGEST, document)


# ---- an unchanged file that a changed one names, or that has no test of its own: whole -----------------------------------------------------------

JAVA = {"FILE-1": "package app;\nclass Helper {\n    static class Inner {}\n    static String address() { return \"x\"; }\n    @Test void a() {}\n}\n",
        "FILE-2": "package app;\nclass Test2 {\n    @Test void b() { String x = Helper.address(); }\n}\n",
        "FILE-3": "package app;\nclass Test3 {\n    @Test void c() {}\n}\n", "FILE-4": "package app;\nclass Test4 {\n    @Test void d() {}\n}\n"}


def _java(files: dict[str, str]) -> tuple[dict, dict, dict]:
    """The four cases of ``METHODS`` in Java files; r2 is r1 with FILE-2 (the file of the case 2) changed."""
    document = shaped_document(*({"steps": [2, 1]} for _ in METHODS))
    first = generated(document, files, METHODS, java=True)
    first["artifacts"]["implementation_relations"] = full_rows(document, METHODS)
    second = copy.deepcopy(first)
    second["artifacts"]["automation_revision"] = 2
    _edit(second, "FILE-2", lambda text: text + "// corrected\n")
    return document, first, second


def test_an_unchanged_helper_named_by_a_changed_java_file_is_shown_whole() -> None:
    document, first, second = _java(JAVA)
    rows = _render(document, first, second, _review(corrections=(["TC-batch-a-002"],)))
    assert _code(rows) == ["FILE-1", "FILE-2"] and _cases(rows) == ["TC-batch-a-002"]


@pytest.mark.parametrize("named", ["Inner", "Fixtures"])
def test_the_names_of_an_inner_class_and_of_a_second_class_of_the_file_count_as_the_name_of_the_file(named: str) -> None:
    files = dict(JAVA, **{"FILE-1": JAVA["FILE-1"] + "class Fixtures {}\n", "FILE-2": JAVA["FILE-2"].replace("Helper.address()", f"new {named}()")})
    document, first, second = _java(files)
    assert _code(_render(document, first, second, _review(corrections=(["TC-batch-a-002"],)))) == ["FILE-1", "FILE-2"]


def test_a_name_only_a_shown_helper_holds_is_not_followed_further() -> None:
    files = dict(JAVA, **{"FILE-1": JAVA["FILE-1"] + "// uses Test3\n"})
    document, first, second = _java(files)
    assert _code(_render(document, first, second, _review(corrections=(["TC-batch-a-002"],)))) == ["FILE-1", "FILE-2"]


def test_a_word_that_is_only_a_part_of_a_name_names_nothing() -> None:
    files = dict(JAVA, **{"FILE-2": JAVA["FILE-2"].replace("Helper.address()", "HelperOfOthers.address()")})
    document, first, second = _java(files)
    assert _code(_render(document, first, second, _review(corrections=(["TC-batch-a-002"],)))) == ["FILE-2"]


def test_two_cases_on_one_parameterized_method_are_shown_with_it() -> None:
    methods = {"TC-batch-a-001": ("FILE-2", "SYMBOL-002"), "TC-batch-a-002": ("FILE-2", "SYMBOL-002"), "TC-batch-a-003": ("FILE-3", "SYMBOL-003")}
    document = shaped_document(*({"steps": [1]} for _ in methods))
    files = {"FILE-2": "class P {\n    @ParameterizedTest @MethodSource(\"rows\") void rows(String id) {}\n}\n", "FILE-3": "class Q {\n    @Test void q() {}\n}\n"}
    first = generated(document, files, methods, java=True)
    first["artifacts"]["implementation_relations"] = full_rows(document, methods)
    second = copy.deepcopy(first)
    _edit(second, "FILE-2", lambda text: text + "// corrected\n")
    rows = _render(document, first, second, _review(corrections=(["TC-batch-a-001"],)))
    assert _cases(rows) == ["TC-batch-a-001", "TC-batch-a-002"] and _code(rows) == ["FILE-2"]


def test_a_conftest_is_always_shown_whole_changed_or_not() -> None:
    files = dict(FILES, **{"FILE-1": "import pytest\n\n@pytest.fixture\ndef client():\n    return 1\n"})
    document, first, second = _pair(files=files)
    for answer in (first, second):
        next(row for row in answer["artifacts"]["generated_files"] if row["file_id"] == "FILE-1")["path"] = "tests/conftest.py"
    assert _code(_render(document, first, second, _review(corrections=(["TC-batch-a-002"],)))) == ["FILE-1", "FILE-2"]


def test_a_file_none_of_whose_symbols_is_a_test_is_always_shown_whole() -> None:
    methods = {"TC-batch-a-001": ("FILE-2", "SYMBOL-002"), "TC-batch-a-002": ("FILE-3", "SYMBOL-003"), "TC-batch-a-003": ("FILE-4", "SYMBOL-004")}
    document = shaped_document(*({"steps": [1], "setups": 1} for _ in methods))
    helper = {(case["case_id"], case["setup"][0]["setup_id"]): ("FILE-1", "SYMBOL-SETUP") for case in document["test_cases"]}
    first = generated(document, dict(FILES), methods, extra_symbols=(("FILE-1", "SYMBOL-SETUP", "prepare_all"),))
    first["artifacts"]["implementation_relations"] = full_rows(document, methods, helper)
    second = copy.deepcopy(first)
    _edit(second, "FILE-3", lambda text: text + "# corrected\n")
    assert _code(_render(document, first, second, _review(corrections=(["TC-batch-a-002"],)))) == ["FILE-1", "FILE-3"]


# ---- through the commands of the agent --------------------------------------------------------------------------------------------------------

def test_the_review_of_the_second_revision_is_given_the_first_revision_and_its_review_and_the_first_review_is_not(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.helpers import prepare_stage
    from tests.helpers_mode_b import INDEPENDENT, run_generator, run_reviewer, shared_autotest_run
    from tools import automation_text, step_size

    run = shared_autotest_run(tmp_path)
    assert run_generator(run)[0] == 0
    seen: list[tuple] = []
    real = automation_text.render
    monkeypatch.setattr(automation_text, "render", lambda *args: (seen.append(args), real(*args))[1])
    assert prepare_stage(run["root"], "autotest-reviewer:r1", *INDEPENDENT)[0] == 0
    step_size.stage_inputs(run["root"], "autotest-reviewer:r1", write_views=False)
    assert seen and all(args[3] is None and args[4] is None for args in seen)
    assert run_reviewer(run, "ТРЕБУЕТ ДОРАБОТКИ")[0] == 0
    assert run_generator(run, 2)[0] == 0
    seen.clear()
    assert prepare_stage(run["root"], "autotest-reviewer:r2", "--invocation-id", "autotest-reviewer-subagent-2", "--fresh-context", "yes")[0] == 0
    step_size.stage_inputs(run["root"], "autotest-reviewer:r2", write_views=False)
    assert seen and seen[-1][3] == run["answers"][1][0] and seen[-1][4] == run["answers"][1][1]


# ---- a setup helper of a changed file: the cases it serves --------------------------------------------------------------------------------------

def test_a_setup_helper_in_a_changed_file_shows_the_cases_that_call_it_and_their_files() -> None:
    document = shaped_document(*({"steps": [1], "setups": 1 if number == 3 else 0} for number in range(1, 5)))
    helper = {("TC-batch-a-003", document["test_cases"][2]["setup"][0]["setup_id"]): ("FILE-2", "SYMBOL-SETUP")}
    first = generated(document, dict(FILES), METHODS, extra_symbols=(("FILE-2", "SYMBOL-SETUP", "prepare_two"),))
    first["artifacts"]["implementation_relations"] = full_rows(document, METHODS, helper)
    second = copy.deepcopy(first)
    second["artifacts"]["automation_revision"] = 2
    _edit(second, "FILE-2", lambda text: text + "# corrected\n")
    rows = _render(document, first, second, _review(corrections=(["TC-batch-a-002"],)))
    assert _cases(rows) == ["TC-batch-a-002", "TC-batch-a-003"] and _code(rows) == ["FILE-2", "FILE-3"]  # the case 3 is tested in FILE-3 and set up by FILE-2


def test_a_setup_symbol_that_a_blocking_finding_names_shows_the_cases_that_call_it_and_the_cases_of_its_file() -> None:
    document = shaped_document(*({"steps": [1], "setups": 1 if number == 3 else 0} for number in range(1, 5)))
    helper = {("TC-batch-a-003", document["test_cases"][2]["setup"][0]["setup_id"]): ("FILE-2", "SYMBOL-SETUP")}
    first = generated(document, dict(FILES), METHODS, extra_symbols=(("FILE-2", "SYMBOL-SETUP", "prepare_two"),))
    first["artifacts"]["implementation_relations"] = full_rows(document, METHODS, helper)
    second = copy.deepcopy(first)
    second["artifacts"]["automation_revision"] = 2
    _edit(second, "FILE-4", lambda text: text + "# corrected\n")
    rows = _render(document, first, second, _review(blocking=(["SYMBOL-SETUP"],)))
    assert _cases(rows) == ["TC-batch-a-002", "TC-batch-a-003", "TC-batch-a-004"] and _code(rows) == ["FILE-2", "FILE-3", "FILE-4"]


def test_a_new_file_is_a_changed_file_and_what_it_names_is_shown_whole() -> None:
    document, first, second = _pair()
    new = "def test_5():\n    assert test_1 is not None\n"  # the new file calls the method of FILE-1
    body = second["artifacts"]
    body["generated_files"].append({"file_id": "FILE-5", "path": "tests/test_5.py", "language": "python", "framework": "pytest", "content": new,
                                    "content_digest": "sha256:" + hashlib.sha256(new.encode("utf-8")).hexdigest()})
    body["generated_symbols"].append({"file_id": "FILE-5", "symbol_id": "SYMBOL-005", "locator": {"kind": "python_module_function", "function_name": "test_5"}})
    body["implementation_relations"] += [{**row, "file_id": "FILE-5", "symbol_id": "SYMBOL-005"} for row in body["implementation_relations"] if row["case_id"] == "TC-batch-a-004" and row["kind"] != "setup"]
    rows = _render(document, first, second, _review(corrections=(["TC-batch-a-002"],)))
    assert _code(rows) == ["FILE-1", "FILE-2", "FILE-4", "FILE-5"] and _cases(rows) == ["TC-batch-a-002", "TC-batch-a-004"]


def test_a_name_both_files_declare_is_no_reference_from_one_to_the_other() -> None:
    files = {key: text + "\nclass Resp:\n    pass\n" for key, text in FILES.items()}  # every module of a Java run carries a nested class of this kind
    document, first, second = _pair(files=files)
    assert _code(_render(document, first, second, _review(corrections=(["TC-batch-a-002"],)))) == ["FILE-2"]
