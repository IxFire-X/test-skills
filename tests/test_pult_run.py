"""The page of the acceptance beside the document of cases (C22): ``report`` writes it from the one structure of the run, and the report says where it is, or why it is not."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests import test_profile_flows as flows
from tests.test_pack_profile import copy_profile

PAGE = "Страница приёмки: published/{stem}.priemka.html — откройте в браузере. В ней тексты вашего документа: за пределы компании не отправляйте."


def _finished(tmp_path: Path) -> tuple[Path, dict, tuple[str, ...]]:
    pack = copy_profile(tmp_path / "pack", "cases-only")
    run = flows._front(pack, tmp_path, "cases-only-v1")
    flows._cases_to_effective(pack, run)
    coordinates = ("--project", str(run["project"]), "--run", run["run_root"].name)
    code, finished = flows._cli(pack, "tools.run_pipeline", "finish", *coordinates)
    assert code in (0, 1), finished
    return pack, run, coordinates


def _report(pack: Path, coordinates: tuple[str, ...]) -> None:
    code, reported = flows._cli(pack, "tools.run_pipeline", "report", *coordinates)
    assert code == 0, reported


def _pages(run: dict) -> list[Path]:
    return sorted((run["run_root"] / "published").glob("*.priemka.html"))


def _data(page: Path) -> dict:
    text = page.read_text(encoding="utf-8")
    return json.loads(text.split('<script type="application/json" id="data">', 1)[1].split("</script>", 1)[0])


def _markdown(run: dict) -> list[str]:
    return (run["run_root"] / "report.md").read_text(encoding="utf-8").splitlines()


def test_the_report_of_a_finished_run_writes_the_page_beside_the_cases(tmp_path: Path) -> None:
    pack, run, coordinates = _finished(tmp_path)
    _report(pack, coordinates)
    [page] = _pages(run)
    [document] = (run["run_root"] / "published").glob("*.r*.json")
    assert page.name == document.name.removesuffix(".json") + ".priemka.html" and _data(page)["run"] == run["run_root"].name[:8]


def test_the_report_leads_to_the_page(tmp_path: Path) -> None:
    pack, run, coordinates = _finished(tmp_path)
    _report(pack, coordinates)
    [page] = _pages(run)
    assert PAGE.format(stem=page.name.removesuffix(".priemka.html")) in _markdown(run)


def test_a_second_report_writes_the_same_page(tmp_path: Path) -> None:
    pack, run, coordinates = _finished(tmp_path)
    _report(pack, coordinates)
    [page] = _pages(run)
    first = page.read_bytes()
    _report(pack, coordinates)
    assert page.read_bytes() == first


def test_the_page_has_the_requirements_and_the_cases_of_the_document(tmp_path: Path) -> None:
    pack, run, coordinates = _finished(tmp_path)
    _report(pack, coordinates)
    [page] = _pages(run)
    data = _data(page)
    assert data["requirements"] and data["cases"] and all(case["id"].startswith("ТК-") for case in data["cases"])


def test_a_run_with_no_accepted_set_has_no_page_and_says_so(tmp_path: Path) -> None:
    pack = copy_profile(tmp_path / "pack", "cases-only")
    run = flows._front(pack, tmp_path, "cases-only-v1")
    _report(pack, ("--project", str(run["project"]), "--run", run["run_root"].name))
    assert (_pages(run), "Страницы приёмки нет: набор ещё не проверен." in _markdown(run)) == ([], True)


def test_a_page_that_cannot_be_built_is_one_line_and_the_report_stays(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import orchestrate_test_case_revision as revision
    from tools.run_report import write_report

    pack, run, coordinates = _finished(tmp_path)
    monkeypatch.setattr(revision, "shown_numbers", lambda *_args: {})
    write_report(run["project"], run["run_root"].name)
    assert (_pages(run), "Страница приёмки не собрана: NO_NUMBER." in _markdown(run), (run["run_root"] / "report.json").is_file()) == ([], True, True)


def test_a_failure_of_the_build_is_a_code_and_not_a_traceback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import pult
    from tools.run_report import write_report

    pack, run, coordinates = _finished(tmp_path)

    def broken(*_args, **_given):
        raise KeyError("x")

    monkeypatch.setattr(pult, "build", broken)
    write_report(run["project"], run["run_root"].name)
    assert "Страница приёмки не собрана: BUILD_ERROR." in _markdown(run)


def test_an_old_page_is_not_left_behind_a_page_that_failed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import pult
    from tools.run_report import write_report

    pack, run, coordinates = _finished(tmp_path)
    _report(pack, coordinates)

    def broken(*_args, **_given):
        raise KeyError("x")

    monkeypatch.setattr(pult, "build", broken)
    write_report(run["project"], run["run_root"].name)
    assert _pages(run) == []


def test_what_the_marker_and_the_generator_ask_reaches_the_build_in_its_form(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import orchestrate_test_case_revision as revision
    from tools import pult, run_report

    document = {"source_requirements": [{"source_requirement_id": "SREQ-1"}], "document_id": "TCDOC-x", "revision": 3}
    seen: dict = {}
    monkeypatch.setattr(revision, "shown_numbers", lambda *_args: {})
    monkeypatch.setattr(run_report, "receipt_documents", lambda *_args: {})
    monkeypatch.setattr(pult, "build", lambda *args, **_given: seen.update(args=args) or {"data": None, "reason": "NO_NUMBER"})
    unclear = [{"source_requirement_id": "SREQ-1", "source": "SREQ-1 вопрос", "unclear": "что со статусом", "question": "Какой статус?", "warning": "w"},
               {"source_requirement_id": "SREQ-1", "source": "SREQ-1", "mark": "TBD", "text": "слова"}]
    generated = [{"requirement_ids": ["CREQ-1"], "question": "Сколько живёт токен?"}]
    pair = "SREQ-1: вход — по документу: отказ; по коду: пускает"
    question = "SREQ-1 вопрос (docs/a.md:3) — что неясно — какой статус?"
    name, data, said = run_report._page(Path("."), {}, [pair, "SREQ-9: чужое — по документу: а; по коду: б", question], "a", {"events": []}, unclear, generated, {"document": document, "unreadable": False})
    notes, asked = seen["args"][4], seen["args"][5]
    assert (name, data, said) == (None, None, {"error": "NO_NUMBER"})
    assert asked == [{"source_requirement_id": "SREQ-1", "what": "что со статусом", "ask": "Какой статус?"},
                     {"source_requirement_id": "SREQ-1", "what": "в тексте требования отмечена неясность («TBD»)", "ask": "Какое поведение требуется?"},
                     {"requirement_ids": ["CREQ-1"], "what": "", "ask": "Сколько живёт токен?"}]
    assert [(note["kind"], note["number"]) for note in notes] == [("pair", "SREQ-1"), ("pair", "SREQ-9"), ("question", "SREQ-1")]  # every line of the marker is a note, in its order; a question is one of a known requirement


def test_a_set_that_cannot_be_read_is_a_code_of_its_own(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import run_report

    assert run_report._page(Path("."), {}, [], "a", {"events": []}, [], [], {"document": None, "unreadable": True})[2] == {"error": "UNREADABLE"}


def _built(monkeypatch: pytest.MonkeyPatch, report: dict) -> tuple:
    from tools import orchestrate_test_case_revision as revision
    from tools import pult, run_report

    seen: dict = {}
    document = {"source_requirements": [{"source_requirement_id": "SREQ-1"}], "document_id": "TCDOC-x", "revision": 3}
    monkeypatch.setattr(revision, "shown_numbers", lambda *_args: {})
    monkeypatch.setattr(run_report, "receipt_documents", lambda *_args: {})
    monkeypatch.setattr(run_report, "read_attempt_receipt", lambda *_args: {"record": {"payload": {"receipt": 1}}})
    monkeypatch.setattr(run_report, "automation_artifact", lambda *_args: {"automation": 1})
    monkeypatch.setattr(pult, "build", lambda *args, **_given: seen.update(args=args) or {"data": None, "reason": "NO_NUMBER"})
    run_report._page(Path("."), report, [], "a", {"events": []}, [], [], {"document": document, "unreadable": False})
    return seen["args"][6:8]


def test_the_receipt_and_the_automation_of_the_tests_reach_the_build_when_the_tests_ran(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _built(monkeypatch, {"execution_stats": {"total": 3}}) == ({"receipt": 1}, {"automation": 1})


def test_no_receipt_is_read_for_a_run_without_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _built(monkeypatch, {"execution_stats": None}) == (None, None)


def test_the_report_hands_the_set_and_the_answer_of_the_review_to_the_page_instead_of_reading_them_again(tmp_path: Path) -> None:
    from tools.run_report import build_report

    pack, run, coordinates = _finished(tmp_path)
    handed: dict = {}
    build_report(run["project"], run["run_root"].name, None, handed)
    assert handed["document"]["document_id"].startswith("TCDOC-") and handed["unreadable"] is False and handed["answer"]["artifacts"]["validation_report"]


def test_a_run_with_no_accepted_set_hands_no_set(tmp_path: Path) -> None:
    from tools.run_report import build_report

    pack = copy_profile(tmp_path / "pack", "cases-only")
    run = flows._front(pack, tmp_path, "cases-only-v1")
    handed: dict = {}
    build_report(run["project"], run["run_root"].name, None, handed)
    assert (handed["document"], handed["unreadable"]) == (None, False)


def test_the_numbers_of_the_cases_take_the_answer_of_the_review_that_the_caller_has(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import review_canaries
    from tools.orchestrate_test_case_revision import shown_numbers

    monkeypatch.setattr(review_canaries, "recorded_answer", lambda *_args: pytest.fail("the answer is read again"))
    assert shown_numbers(Path("."), "a", {"test_cases": []}, {"artifacts": {}}) == {}


def test_a_candidate_the_review_has_not_accepted_is_no_set_for_the_page(tmp_path: Path) -> None:
    from tests.helpers_review import opened_review
    from tools.run_report import build_report, write_report

    run = opened_review(tmp_path)
    handed: dict = {}
    assert build_report(run["project"], run["run_root"].name, None, handed)[0]["counts"]["canon_basis"] and handed["document"] is None
    write_report(run["project"], run["run_root"].name)
    assert (_pages(run), "Страницы приёмки нет: набор ещё не проверен." in _markdown(run)) == ([], True)


def test_an_effective_file_that_cannot_be_read_is_handed_as_unreadable(tmp_path: Path) -> None:
    from tests.helpers_review import opened_review
    from tools.run_report import build_report

    run = opened_review(tmp_path)
    planted = Path(run["run_root"]) / "receipts" / f"{run['attempt_id']}.effective-canonical.json"
    planted.parent.mkdir(exist_ok=True)
    planted.write_text("{не json", encoding="utf-8")
    handed: dict = {}
    build_report(run["project"], run["run_root"].name, None, handed)
    assert (handed["document"], handed["unreadable"]) == (None, True)


def test_the_answer_of_the_report_names_three_files_and_the_page_is_none_of_them(tmp_path: Path) -> None:
    from tools.run_report import write_report

    pack, run, coordinates = _finished(tmp_path)
    assert sorted(Path(path).name for path in write_report(run["project"], run["run_root"].name)) == ["questions-for-analyst.md", "report.json", "report.md"]
    assert len(_pages(run)) == 1


def test_the_tests_of_a_run_are_tied_to_their_cases_by_the_relations_of_the_automation() -> None:
    from tools.automation_validation import automation_sha256
    from tools.quarantine import cases_of_tests

    symbol = {"file_id": "FILE-1", "locator": {"kind": "python_module_function"}}
    automation = {"artifacts": {
        "generated_files": [{"file_id": "FILE-1", "path": "tests/t.py"}],
        "generated_symbols": [{**symbol, "symbol_id": "S0", "locator": {**symbol["locator"], "function_name": "helper"}}, {**symbol, "symbol_id": "S1", "locator": {**symbol["locator"], "function_name": "test_a"}},
                              {**symbol, "symbol_id": "S2", "locator": {**symbol["locator"], "function_name": "test_b"}}],
        "implementation_relations": [{"case_id": "TC-1", "file_id": "FILE-1", "symbol_id": "S1", "kind": "assertion"}, {"case_id": "TC-2", "file_id": "FILE-1", "symbol_id": "S1", "kind": "operation"},
                                     {"case_id": "TC-2", "file_id": "FILE-1", "symbol_id": "S2", "kind": "assertion"}, {"case_id": "TC-1", "file_id": "FILE-1", "symbol_id": "S0", "kind": "setup"}]}}
    assert cases_of_tests({"automation_sha256": automation_sha256(automation)}, automation) == {("tests/t.py", "test_a"): ["TC-1", "TC-2"], ("tests/t.py", "test_b"): ["TC-2"]}


def test_the_tests_of_an_automation_that_is_not_the_one_the_run_executed_are_tied_to_nothing() -> None:
    from tools.quarantine import cases_of_tests

    automation = {"artifacts": {"generated_files": [], "generated_symbols": [], "implementation_relations": []}}
    assert cases_of_tests({"automation_sha256": "sha256:other"}, automation) == {}


def test_a_requirement_the_marker_has_and_the_plan_has_not_is_left_out_for_the_words_the_report_gives() -> None:
    from tools.run_report import left_out

    rows = [{"source_requirement_id": f"SREQ-{n}", "display_order": n, "text": f"Слова {n}", "provenance": []} for n in range(1, 6)]
    report = {"unconfirmed": {"without_case": ["SREQ-3"], "cut_marks": {"SREQ-3": "TBD"}}, "scope": {"out_of_scope": [{"source_requirement_id": "SREQ-4", "reason": "не наше"}]}}
    assert [(row["source_requirement_id"], row["why"]) for row in left_out(report, rows, {"SREQ-1", "SREQ-2"})] == [("SREQ-3", "в тексте «TBD»"), ("SREQ-4", "исключено по решению человека: не наше")]


def test_a_requirement_that_the_plan_has_is_not_left_out_whatever_the_report_says() -> None:
    from tools.run_report import left_out

    rows = [{"source_requirement_id": "SREQ-1", "display_order": 1, "text": "Слова", "provenance": []}]
    assert left_out({"unconfirmed": {"without_case": ["SREQ-1"], "cut_marks": {}}}, rows, {"SREQ-1"}) == []


def test_a_requirement_cut_for_a_mark_that_has_no_words_is_cut_for_an_unclear_text() -> None:
    from tools.run_report import left_out

    rows = [{"source_requirement_id": "SREQ-3", "display_order": 3, "text": "Слова", "provenance": []}]
    assert left_out({"unconfirmed": {"without_case": ["SREQ-3"], "cut_marks": {"SREQ-3": ""}}}, rows, set())[0]["why"] == "в тексте помечено неясным"


def test_the_marker_the_report_cannot_read_gives_a_code_and_no_page(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import run_report, scope_pause

    def refuse(*_args):
        raise scope_pause.ScopeRefused("SCOPE_MARKER_UNREADABLE", "x")

    monkeypatch.setattr(scope_pause, "marker_of", refuse)
    handed = {"document": {"source_requirements": [], "document_id": "x", "revision": 1}, "unreadable": False}
    report = {"unconfirmed": {"without_case": ["SREQ-3"], "cut_marks": {}}}
    assert run_report._page(Path("."), report, [], "a", {"events": []}, [], [], handed)[2] == {"error": "SCOPE_UNREADABLE"}


def test_a_report_with_nothing_left_out_does_not_read_the_marker(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import orchestrate_test_case_revision, pult, run_report, scope_pause

    monkeypatch.setattr(scope_pause, "marker_of", lambda *_args: pytest.fail("the marker is read for nothing"))
    monkeypatch.setattr(run_report, "receipt_documents", lambda *_args: {})
    monkeypatch.setattr(orchestrate_test_case_revision, "shown_numbers", lambda *_args, **_given: {})
    monkeypatch.setattr(pult, "build", lambda *_args, **_given: {"data": None, "reason": "NO_NUMBER"})
    handed = {"document": {"source_requirements": [], "document_id": "x", "revision": 1}, "unreadable": False}
    assert run_report._page(Path("."), {}, [], "a", {"events": []}, [], [], handed)[2] == {"error": "NO_NUMBER"}


def test_the_page_is_given_what_the_report_knows_of_the_tests_the_state_and_the_requirements_left_out(monkeypatch: pytest.MonkeyPatch) -> None:
    from tools import orchestrate_test_case_revision, pause_text, pult, run_report, scope_pause
    from tools.automation_validation import automation_sha256

    automation = {"artifacts": {"generated_files": [{"file_id": "FILE-1", "path": "tests/t.py"}],
                                "generated_symbols": [{"file_id": "FILE-1", "symbol_id": "S1", "locator": {"kind": "python_module_function", "function_name": "test_a"}}],
                                "implementation_relations": [{"case_id": "TC-1", "file_id": "FILE-1", "symbol_id": "S1", "kind": "assertion"}]}}
    given: dict = {}
    monkeypatch.setattr(run_report, "read_attempt_receipt", lambda *_args: {"record": {"payload": {"automation_sha256": automation_sha256(automation)}}})
    monkeypatch.setattr(run_report, "automation_artifact", lambda *_args: automation)
    monkeypatch.setattr(run_report, "receipt_documents", lambda *_args: {})
    monkeypatch.setattr(orchestrate_test_case_revision, "shown_numbers", lambda *_args, **_given: {})
    monkeypatch.setattr(scope_pause, "marker_of", lambda *_args: {"marker": True})
    monkeypatch.setattr(pause_text, "requirements_of", lambda _marker: [{"source_requirement_id": "SREQ-3", "display_order": 3, "text": "Слова", "provenance": []}])
    monkeypatch.setattr(pult, "build", lambda *args, **_given: given.update(notes=args[4], tied=args[8], result=args[9], out=args[10]) or {"data": None, "reason": "NO_NUMBER"})
    handed = {"document": {"source_requirements": [], "document_id": "x", "revision": 1}, "unreadable": False}
    report = {"execution_stats": {"total": 1, "passed": 1, "failed": 0, "errors": 0}, "acceptance": {"outcome": "REWORK"}, "counts": {"completion": "COMPLETE", "accepted": True, "automation": True, "execution": "PASS"},
              "unconfirmed": {"without_case": ["SREQ-3"], "cut_marks": {"SREQ-3": "TBD"}}}
    warnings = ["SREQ-3 вопрос (docs/feature.md:3) — не сказано, какой код вернёт отказ — какой код ответа должен вернуть отказ?"]  # a question only for a requirement the marker has
    run_report._page(Path("."), report, warnings, "a", {"events": []}, [], [], handed)
    assert (given["tied"], given["result"]["state"], [(row["source_requirement_id"], row["why"]) for row in given["out"]], [(note["kind"], note["number"]) for note in given["notes"]]) == (
        {("tests/t.py", "test_a"): ["TC-1"]}, "not_accepted", [("SREQ-3", "в тексте «TBD»")], [("question", "SREQ-3")])


def test_a_closing_that_does_not_read_is_said_by_the_report_and_by_its_last_words(tmp_path: Path) -> None:
    pack, run, coordinates = _finished(tmp_path)
    [closing] = (run["run_root"] / "closure").glob("*/terminal.json")
    closing.write_text("{}", encoding="utf-8")
    code, said = flows._cli(pack, "tools.run_pipeline", "report", *coordinates)
    why = "Прогон не принят: запись о его закрытии не сходится, начните новый прогон."
    assert code == 0 and said["ask"].startswith(why) and any(why in line for line in _markdown(run)[:6]), (said, _markdown(run)[:6])


def test_a_set_whose_file_for_zephyr_is_gone_says_so_everywhere(tmp_path: Path) -> None:
    pack, run, coordinates = _finished(tmp_path)
    [csv] = (run["run_root"] / "published").glob("*.zephyr-scale.csv")
    csv.unlink()
    _code, said = flows._cli(pack, "tools.run_pipeline", "report", *coordinates)
    _code, status = flows._cli(pack, "tools.run_pipeline", "status", *coordinates)
    path = f".pilot-runs/{run['run_root'].name}/published/{csv.name}"
    gone = f"Файла для Zephyr в прогоне нет: его удалили или перенесли. Верните {path} на место; набор для чтения — {path.removesuffix('.zephyr-scale.csv')}.html."
    [page] = _pages(run)
    data, report = _data(page), "\n".join(_markdown(run))
    assert gone in report and gone in status["human_summary"] and data["says"]["line"] == gone and data["pick"] is False
    assert "можно загружать" not in report and "Набор для импорта" not in report
    assert said["ask"] == status["ask"] and said["ask"].startswith("Кейсы приняты, но файла для Zephyr в прогоне нет. Отчёт: ")


def test_the_report_says_the_version_of_the_package(tmp_path: Path) -> None:
    pack, run, coordinates = _finished(tmp_path)
    _report(pack, coordinates)
    version = json.loads((pack / "contracts" / "pipeline.json").read_text(encoding="utf-8"))["release_qualification"]["package_version"]
    assert f"- Версия пакета: {version}" in _markdown(run)
