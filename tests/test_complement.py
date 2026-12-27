"""v0.11 Ш3 «дополни набор»: a new run takes an accepted «Только кейсы» set whole, byte for byte, and writes only the checks it lacks."""
from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path

import pytest

from tests import test_profile_flows as flows
from tests.helpers_canon import batch_fragment, self_digest
from tests.helpers_run import published_plan_of
from tests.test_carry_flow import pack  # noqa: F401  (the fixture of the flow, taken by its name)
from tools import carry, case_selection, complement, model_records, pult, run_pipeline, run_report, scope_pause, step_size
from tools.batch_assembly import canonical_bytes
from tools.pilot_state import derive_state, read_attempt_receipt, read_context_selection, read_effective_canonical

REVIEWER = "reviewer-of-the-complement"


def _source(pack: Path, folder: Path, edit=None, requirements: int = 3) -> dict:  # noqa: F811 — the fixture
    """``requirements`` requirements, a batch each, their cases accepted by the review; ``edit(fragments)`` changes the answers of the generator before they are taken."""
    run = flows._front(pack, folder, "cases-only-v1", requirements=requirements)
    if edit:
        fragments = [json.loads(Path(path).read_bytes()) for path in run["fragments"]]
        edit(fragments)
        for path, fragment in zip(run["fragments"], fragments):
            fragment["digest"] = self_digest(fragment)
            flows._put(Path(path), fragment)
    flows._cases_to_effective(pack, run)
    _command("finish", "--project", str(run["project"]), "--run", run["run_root"].name)
    return run


@pytest.fixture(scope="module")
def source(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:  # noqa: F811 — the fixture
    return _source(pack, tmp_path_factory.mktemp("complement-source"))


def _scan(pack: Path, run: dict) -> tuple[int, dict]:  # noqa: F811 — the fixture
    return flows._scan(pack, "--project", str(run["project"]), "--complement", run["run_root"].name, "--new-run")  # beside the complement another test left open


def _begin(pack: Path, run: dict) -> tuple[Path, str]:  # noqa: F811 — the fixture
    """A complement of ``run`` up to its plan: the marking and the plan are the code's, no model is asked."""
    code, scanned = _scan(pack, run)
    assert code == 0, scanned
    root = Path(scanned["run_root"])
    for stage, extra in (("context-marker:baseline", ("--model-id", "model-context")), ("plan", ())):
        code, said = flows._api(pack, "prepare", "--run-root", str(root), "--stage", stage, *extra)
        assert code == 0 and said["result"]["model_call"] is False, said
    return root, str(scanned["attempt_id"])


def _new_case(root: Path, attempt_id: str, index: int, number: int, title: str = "Дописанный") -> dict:
    """A case of the batch ``index`` numbered ``number``, over the canonical requirement the base already has there."""
    plan = published_plan_of(root, attempt_id)
    batch = plan["batches"][index]
    context = read_context_selection(root, attempt_id, batch["context_receipt_digest"])
    case = batch_fragment(plan, context, index)["test_cases"][0]
    old, new = batch["owned_source_requirement_ids"][0].removeprefix("SREQ-"), f"{number:04d}"
    case["case_id"] = f"TC-{batch['namespace']}-{new}"
    case["title"] = title
    step = case["steps"][0]
    step["step_id"] = step["step_id"].replace(old, new)
    step["expectations"][0]["expectation_id"] = step["expectations"][0]["expectation_id"].replace(old, new)
    return case


def _answer(pack: Path, root: Path, attempt_id: str, index: int, cases: list[dict]) -> tuple[int, dict]:  # noqa: F811 — the fixture
    """The generator of the batch ``index``: what it writes is the cases of its own alone, the code puts the base into its answer."""
    plan = published_plan_of(root, attempt_id)
    batch = plan["batches"][index]
    stage = f"tc-generator:{batch['batch_id']}"
    code, asked = flows._api(pack, "prepare", "--run-root", str(root), "--stage", stage, "--model-id", "model-generator",
                             "--invocation-id", f"generator-{index}-{root.name[:8]}")
    assert code == 0 and asked["result"]["nonce"], asked
    context = read_context_selection(root, attempt_id, batch["context_receipt_digest"])
    fragment = batch_fragment(plan, context, index)
    fragment.update(requirements=[], source_to_canonical_mappings=[], operation_capabilities=[], test_cases=cases)
    fragment["digest"] = self_digest(fragment)
    flows._put(Path(asked["result"]["answer_slot"]), fragment)
    return flows._api(pack, "submit", "--run-root", str(root), "--stage", stage)


def _written(pack: Path, root: Path, attempt_id: str, added: dict[int, list[dict]] | None = None) -> None:  # noqa: F811 — the fixture
    """Every batch of the complement answered; ``added``: the cases each batch writes (none where not named)."""
    for index in range(len(published_plan_of(root, attempt_id)["batches"])):
        code, said = _answer(pack, root, attempt_id, index, (added or {}).get(index, []))
        assert code == 0, said


def _reviewed(pack: Path, root: Path, attempt_id: str, findings: list[list[str]] | None = None) -> str:  # noqa: F811 — the fixture
    """The review of the whole set; ``findings``: the ids each blocking finding names (none — accepted)."""
    from tools.orchestrate_test_case_revision import journal_assembly

    code, opened = flows._api(pack, "prepare", "--run-root", str(root), "--stage", "tc-reviewer:canonical", "--invocation-id", REVIEWER, "--fresh-context", "yes")
    assert code == 0, opened
    candidate = journal_assembly(root, attempt_id)[0]
    selected = {"document_id": candidate["document_id"], "revision": candidate["revision"], "document_sha256": "sha256:" + __import__("hashlib").sha256(canonical_bytes(candidate)).hexdigest()}
    rejected = findings is not None
    report = {"verdict": "ТРЕБУЕТ ДОРАБОТКИ" if rejected else "ПРИНЯТО", "candidate": selected, "effective": None if rejected else selected,
              "reviewed_case_ids": [case["case_id"] for case in candidate["test_cases"]], "corrections": [],
              "findings": [{"severity": "BLOCKING", "code": "REVIEW_REJECTED", "message": "Нужна доработка.", "evidence": ["REQ"], "related_ids": ids} for ids in findings or []]}
    flows._put(Path(opened["result"]["answer_slot"]), {"schema_version": "5.0.0", "stage": "tc-reviewer", "artifacts": {"validation_report": report}, "warnings": []})
    code, said = flows._api(pack, "submit", "--run-root", str(root), "--stage", "tc-reviewer:canonical")
    assert code == 0, said
    return said["result"]["status"]


def _done(pack: Path, run: dict, added: dict[int, list[dict]] | None = None, findings: list[list[str]] | None = None) -> tuple[Path, str]:  # noqa: F811 — the fixture
    root, attempt_id = _begin(pack, run)
    _written(pack, root, attempt_id, added)
    assert _reviewed(pack, root, attempt_id, findings) == "EFFECTIVE_SELECTED"
    return root, attempt_id


def _set(root: Path, attempt_id: str) -> dict:
    return read_effective_canonical(root, attempt_id)["document"]


def _ids(root: Path, attempt_id: str) -> list[str]:
    return [case["case_id"] for case in _set(root, attempt_id)["test_cases"]]


def _command(*argv: str) -> dict:
    out = io.StringIO()
    with __import__("contextlib").redirect_stdout(out):
        run_pipeline.main(list(argv))
    return json.loads(out.getvalue())


def test_complement_leaves_the_base_byte_for_byte(pack: Path, source: dict) -> None:  # noqa: F811 — the fixture
    root, attempt_id = _done(pack, source)
    theirs, mine = _set(source["run_root"], source["attempt_id"]), _set(root, attempt_id)
    for name in ("test_cases", "requirements", "source_to_canonical_mappings", "source_requirements", "operation_capabilities"):
        assert canonical_bytes(mine[name]) == canonical_bytes(theirs[name]), name


def test_added_cases_stand_after_the_base(pack: Path, source: dict) -> None:  # noqa: F811 — the fixture
    root, attempt_id = _begin(pack, source)
    _written(pack, root, attempt_id, {0: [_new_case(root, attempt_id, 0, 2)], 2: [_new_case(root, attempt_id, 2, 4)]})
    assert _reviewed(pack, root, attempt_id) == "EFFECTIVE_SELECTED"
    assert _ids(root, attempt_id) == ["TC-B1-0001", "TC-B2-0002", "TC-B3-0003", "TC-B1-0002", "TC-B3-0004"]
    assert _set(root, attempt_id)["base_cases"] == ["TC-B1-0001", "TC-B2-0002", "TC-B3-0003"]


def test_a_changed_base_case_is_refused(pack: Path, source: dict) -> None:  # noqa: F811 — the fixture
    root, attempt_id = _begin(pack, source)
    changed = _new_case(root, attempt_id, 0, 1, title="Переписанный")
    code, refused = _answer(pack, root, attempt_id, 0, [changed])
    assert code == 2 and refused["code"] == "BATCH_ID_CONFLICT", refused


def test_a_rejected_added_case_is_the_only_loss(pack: Path, source: dict) -> None:  # noqa: F811 — the fixture
    root, attempt_id = _begin(pack, source)
    _written(pack, root, attempt_id, {0: [_new_case(root, attempt_id, 0, 2)], 1: [_new_case(root, attempt_id, 1, 3)]})
    assert _reviewed(pack, root, attempt_id, [["TC-B1-0002"], ["TC-B2-0002"]]) == "EFFECTIVE_SELECTED"  # the added one of B1, and a case of the base
    assert _ids(root, attempt_id) == ["TC-B1-0001", "TC-B2-0002", "TC-B3-0003", "TC-B2-0003"]


def test_an_added_case_the_review_did_not_take_is_not_said_as_none_missing(pack: Path, source: dict) -> None:  # noqa: F811 — the fixture
    root, attempt_id = _begin(pack, source)
    _written(pack, root, attempt_id, {0: [_new_case(root, attempt_id, 0, 2)]})
    _reviewed(pack, root, attempt_id, [["TC-B1-0002"]])
    facts = complement.report_facts(root, attempt_id, _set(root, attempt_id), None)
    assert facts["added"] == [] and facts["refused"] == 1
    said = "\n".join(run_report._added_lines(facts, {}, []))
    assert "Дописано кейсов: 1, ревью их не приняло" in said and "не нашлось" not in said, said


def test_a_finding_without_a_case_takes_out_only_the_added(pack: Path, source: dict) -> None:  # noqa: F811 — the fixture
    root, attempt_id = _begin(pack, source)
    _written(pack, root, attempt_id, {0: [_new_case(root, attempt_id, 0, 2)], 1: [_new_case(root, attempt_id, 1, 3)]})
    assert _reviewed(pack, root, attempt_id, [["CREQ-B1-0001"], ["CREQ-B1-0001"]]) == "EFFECTIVE_SELECTED"  # asked once more, it still names no case
    assert _ids(root, attempt_id) == ["TC-B1-0001", "TC-B2-0002", "TC-B3-0003"]


def test_a_run_without_an_accepted_set_is_no_source(pack: Path, tmp_path: Path) -> None:  # noqa: F811 — the fixture
    open_run = flows._front(pack, tmp_path, "cases-only-v1", requirements=3)
    code, refused = _scan(pack, open_run)
    assert code == 2 and refused["code"] == "COMPLEMENT_SOURCE_NOT_ACCEPTED", refused


def test_an_accepted_run_that_is_not_closed_is_no_source(pack: Path, tmp_path: Path) -> None:  # noqa: F811 — the fixture
    open_run = flows._front(pack, tmp_path, "cases-only-v1", requirements=3)
    flows._cases_to_effective(pack, open_run)
    code, refused = _scan(pack, open_run)
    assert code == 2 and refused["code"] == "COMPLEMENT_SOURCE_NOT_ACCEPTED" and "finish" in refused["message"], refused


@pytest.mark.parametrize("request_", [{"check": "cases", "profile": "cases-only-v1"}, {"profile": "local-pilot-v1"}], ids=["a-check-run", "autotests"])
def test_only_an_ordinary_run_of_cases_is_a_source(request_: dict) -> None:
    assert complement.kind_refused(request_)


def test_complement_of_changed_documents_is_refused(pack: Path, tmp_path: Path) -> None:  # noqa: F811 — the fixture
    run = _source(pack, tmp_path)
    document = run["project"] / "docs" / "requirements.md"
    document.write_text(document.read_text(encoding="utf-8").replace("список значений", "пустой список", 1), encoding="utf-8")
    code, refused = _scan(pack, run)
    assert code == 2 and refused["code"] == "COMPLEMENT_SOURCE_CHANGED", refused


def test_the_template_of_zephyr_set_after_the_run_is_no_change_of_the_code(pack: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811 — the fixture
    def settings(project: Path, **more: object) -> None:  # as the package writes the file
        given = json.loads((project / ".skillsrc").read_bytes())
        (project / ".skillsrc").write_bytes((json.dumps({**given, **more}, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

    write = flows._skillsrc
    monkeypatch.setattr(flows, "_skillsrc", lambda project, window: (write(project, window), settings(project)))
    run = _source(pack, tmp_path)
    settings(run["project"], projection={"zephyr": {"template": "zephyr/fields.csv"}})  # «возьми поля Zephyr», the package's own advice
    (run["project"] / "zephyr").mkdir()
    (run["project"] / "zephyr" / "fields.csv").write_text("Name,АС\nзаглушка,АС-1\n", encoding="utf-8")
    root, attempt_id = _done(pack, run)
    assert _ids(root, attempt_id) == ["TC-B1-0001", "TC-B2-0002", "TC-B3-0003"]


@pytest.mark.parametrize("template", [False, True], ids=["tests-alone", "and-the-template"])
def test_the_settings_the_first_scan_with_autotests_added_are_no_change_of_the_code(pack: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, template: bool) -> None:  # noqa: F811 — the fixture
    """«Кейсы, потом автотесты»: the package wrote the block ``test`` itself, and «дополни набор» said that the settings had been edited (No. 23)."""
    def stored(project: Path, given: dict) -> None:  # as the package writes the file
        (project / ".skillsrc").write_bytes((json.dumps(given, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

    def cases_only(project: Path, window: object) -> None:
        write(project, window)
        whole.update(json.loads((project / ".skillsrc").read_bytes()))
        stored(project, {**whole, "modules": [{key: value for key, value in row.items() if key != "test"} for row in whole["modules"]]})

    write, whole = flows._skillsrc, {}
    monkeypatch.setattr(flows, "_skillsrc", cases_only)
    run = _source(pack, tmp_path)
    if template:
        whole["projection"] = {"zephyr": {"template": "zephyr/fields.csv"}}
        (run["project"] / "zephyr").mkdir()
        (run["project"] / "zephyr" / "fields.csv").write_text(STUB, encoding="utf-8")
    stored(run["project"], whole)
    code, said = _scan(pack, run)
    assert code == 0, said


STUB = "Name,АС\nзаглушка,АС-1\n"


@pytest.fixture(scope="module")
def by_hand(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:  # noqa: F811 — the fixture
    """A source whose ``.skillsrc`` a hand wrote (an object in one line, as the package never writes it), with ``old.csv``, a template of Zephyr, in the project."""
    write = flows._skillsrc

    def settings(project: Path, window: int | None) -> None:
        write(project, window)
        body = json.dumps({**json.loads((project / ".skillsrc").read_bytes()), "project": "ONE"}, ensure_ascii=False, indent=2)
        (project / ".skillsrc").write_text(body.replace('"ONE"', '{"name": "fixture"}') + "\n", encoding="utf-8")
        (project / "old.csv").write_text(STUB, encoding="utf-8")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(flows, "_skillsrc", settings)
        return _source(pack, tmp_path_factory.mktemp("by-hand"))


@pytest.mark.parametrize("name", ["old.csv", "new.csv"], ids=["the key alone", "the key and a new file"])
def test_settings_put_back_are_taken_again(pack: Path, by_hand: dict, name: str) -> None:  # noqa: F811 — the fixture
    settings, template = by_hand["project"] / ".skillsrc", by_hand["project"] / name
    before = settings.read_bytes()
    template.write_text(STUB, encoding="utf-8")
    settings.write_bytes(before.rstrip().removesuffix(b"}").rstrip() + b',\n  "projection": {"zephyr": {"template": "%s"}}\n}\n' % name.encode())
    code, refused = _scan(pack, by_hand)
    assert code == 2 and refused["code"] == "COMPLEMENT_SOURCE_CHANGED" and refused["human"] == run_pipeline.SETTINGS, refused
    assert refused["fix"].startswith("верните .skillsrc"), refused
    settings.write_bytes(before)  # the advice, done literally: the key goes, and the file where it is new
    if name == "new.csv":
        template.unlink()
    code, scanned = _scan(pack, by_hand)
    assert code == 0, scanned


def test_settings_changed_beside_the_code_blame_the_code(pack: Path, by_hand: dict) -> None:  # noqa: F811 — the fixture
    settings, code_file = by_hand["project"] / ".skillsrc", by_hand["project"] / "src" / "sample.py"
    before = settings.read_bytes(), code_file.read_bytes()
    settings.write_bytes(before[0] + b"\n")
    code_file.write_bytes(before[1] + b"\n")
    try:
        assert _scan(pack, by_hand)[1]["human"] == run_pipeline.MOVED_ON
    finally:
        settings.write_bytes(before[0])
        code_file.write_bytes(before[1])


def test_an_update_of_the_package_is_said_before_the_settings(by_hand: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    """Put back, the settings would not help: the set is of another version."""
    from tools import model_inputs, run_scan

    monkeypatch.setattr(run_scan, "baseline_check", lambda *_args, **_kwargs: {"status": "DECLARED_INPUT_DRIFT", "changed": [".skillsrc"]})
    monkeypatch.setattr(model_inputs, "skill_pack_digest", lambda: "another")
    assert run_pipeline._moved_on(by_hand["project"], {"attempt": {"module": "."}, "drift": False, "root": by_hand["run_root"], "pack": "that"}) == run_pipeline.UPDATED


def test_the_template_that_lay_in_the_project_before_the_run_is_no_change_either(pack: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811 — the fixture
    """The order `ready` and the guide advise: the file first, the key after the run.  «Дополни набор» said that the document or the code had changed."""
    def settings(project: Path, **more: object) -> None:
        given = json.loads((project / ".skillsrc").read_bytes())
        (project / ".skillsrc").write_bytes((json.dumps({**given, **more}, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

    def before(project: Path, window: object) -> None:
        write(project, window)
        settings(project)
        (project / "zephyr").mkdir()
        (project / "zephyr" / "fields.csv").write_text("Name,АС\nзаглушка,АС-1\n", encoding="utf-8")

    write = flows._skillsrc
    monkeypatch.setattr(flows, "_skillsrc", before)
    run = _source(pack, tmp_path)
    settings(run["project"], projection={"zephyr": {"template": "zephyr/fields.csv"}})
    assert _scan(pack, run)[0] == 0
    (run["project"] / "zephyr" / "fields.csv").write_text("Name,АС\nзаглушка,АС-2\n", encoding="utf-8")
    assert _scan(pack, run)[1]["code"] == "COMPLEMENT_SOURCE_CHANGED"  # an edit of the file is an edit


@pytest.mark.parametrize("mine, taken", [(["src/a.py", "zephyr/f.csv"], True), (["src/b.py", "zephyr/f.csv"], False)])
def test_a_marking_that_read_other_files_is_not_taken_though_the_projects_differ_by_the_template(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mine: list[str], taken: bool) -> None:
    """Another ``--target`` or mode gives the model other files of the same project."""
    from tools import model_inputs

    receipts = {"mine": mine, "theirs": ["src/a.py"]}
    monkeypatch.setattr(model_inputs, "_tokens", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(model_inputs, "_of_the_template", lambda *_args: {".skillsrc", "zephyr/f.csv"})
    monkeypatch.setattr(model_inputs, "read_context_selection", lambda _root, _attempt, digest, live: {"files": [{"project_path": path, "content_digest": path} for path in receipts[digest]]})
    attempt = {"attempt_id": "A"}
    rows = model_inputs._marker_differences(tmp_path, tmp_path, {}, attempt, {"run_id": "r", "root": tmp_path, "state": {}, "attempt": attempt}, ["doc", "inv-1", "mine"], ["doc", "inv-2", "theirs"])
    assert ([row["input"] for row in rows] == []) is taken, rows


def test_a_set_of_another_version_of_the_package_is_not_said_to_be_edited(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from tools import run_scan

    monkeypatch.setattr(run_scan, "baseline_check", lambda *_args, **_kwargs: {"status": "DECLARED_INPUT_DRIFT", "changed": ["user.sql"], "rules_changed": True})
    assert run_pipeline._moved_on(tmp_path, {"attempt": {"module": "."}, "drift": False, "root": tmp_path, "pack": None}) == run_pipeline.UPDATED


def test_a_complement_after_an_update_of_the_package_does_not_blame_the_document(source: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_pipeline, "_moved_on", lambda *_args: run_pipeline.UPDATED)
    said = _command("scan", "--project", str(source["project"]), "--complement", source["run_root"].name)
    assert said["code"] == "COMPLEMENT_SOURCE_CHANGED" and said["human"].startswith("Пакет обновился") and "Документ или код" not in said["human"], said


@pytest.mark.parametrize("flag", [("--docs", "docs/requirements.md"), ("--check", "cases")], ids=["docs", "check"])
def test_a_flag_of_the_source_is_not_given_beside_a_complement(pack: Path, source: dict, flag: tuple[str, str]) -> None:  # noqa: F811 — the fixture
    code, refused = flows._scan(pack, "--project", str(source["project"]), "--complement", source["run_root"].name, *flag)
    assert code == 2 and f"не даются {flag[0]}" in refused["message"], refused


def test_a_finished_run_of_a_check_is_no_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.test_check_run import _closed
    from tests.test_release_ways_out import _main

    root = _closed(tmp_path, monkeypatch, capsys)  # a real check run, taken to its end
    code, refused = _main(capsys, ["scan", "--project", str(root.parents[1]), "--complement", root.name])
    assert code == 2 and refused["code"] == "COMPLEMENT_SOURCE_NOT_ACCEPTED" and "прогон проверки" in refused["message"], refused


def test_the_only_new_file_holds_the_added(pack: Path, source: dict) -> None:  # noqa: F811 — the fixture
    root, attempt_id = _begin(pack, source)
    _written(pack, root, attempt_id, {1: [_new_case(root, attempt_id, 1, 3, title="Отказ без прав")]})
    assert _reviewed(pack, root, attempt_id) == "EFFECTIVE_SELECTED"
    [new] = list((root / "published").rglob("*.zephyr-scale.*-1.csv"))
    rows = list(csv.reader(io.StringIO(new.read_text(encoding="utf-8-sig"))))
    said = "\n".join("\n".join(row) for row in rows[1:])
    assert "Отказ без прав" in said and "Проверка" not in said, said


def test_the_cases_the_person_dropped_stay_dropped(pack: Path, tmp_path: Path) -> None:  # noqa: F811 — the fixture
    run = _source(pack, tmp_path)
    _command("select", "--project", str(run["project"]), "--run", run["run_root"].name, "--drop", "2", "--yes")
    root, attempt_id = _begin(pack, run)
    _written(pack, root, attempt_id, {0: [_new_case(root, attempt_id, 0, 2)]})
    assert _reviewed(pack, root, attempt_id) == "EFFECTIVE_SELECTED"
    said = _command("finish", "--project", str(run["project"]), "--run", root.name)
    run_report.write_report(run["project"], root.name)
    found = case_selection.applied(run["project"], root)
    assert [label for label, _why in found["dropped"]] == ["ТК-2"], (said, found)


@pytest.mark.parametrize(("why", "creq"), [("неверный", ["CREQ-B1-0002"]), ("лишний", []), (None, [])], ids=["wrong", "needless", "no-reason"])
def test_only_a_requirement_whose_last_case_was_taken_out_as_wrong_is_written_anew(why: str | None, creq: list[str]) -> None:
    def rows(taken: dict) -> list[dict]:
        return complement.rewrites(document, taken)

    document = {"source_to_canonical_mappings": [{"source_requirement_id": f"SREQ-{number}", "canonical_requirement_ids": [f"CREQ-B1-000{number}"]} for number in (1, 2)],
                "test_cases": [{"case_id": "A", "requirement_ids": ["CREQ-B1-0001"]}, {"case_id": "B", "requirement_ids": ["CREQ-B1-0002"]}, {"case_id": "C", "requirement_ids": ["CREQ-B1-0002"]}]}
    assert [row["creq"] for row in rows({"B": why, "C": "дубль"})] == creq
    assert rows({"B": "неверный"}) == []  # another case still checks it
    if creq:
        assert rows({"B": why, "C": None})[0]["taken_out"] == [{"id": "B", "why": "неверный"}, {"id": "C"}]


SHARED = [{"source_requirement_id": "SREQ-1", "canonical_requirement_ids": ["CREQ-1"]}, {"source_requirement_id": "SREQ-2", "canonical_requirement_ids": ["CREQ-1", "CREQ-2"]}]


@pytest.mark.parametrize("mappings", [SHARED, SHARED[::-1]], ids=["as-written", "reversed"])
def test_a_requirement_that_shares_its_check_with_another_is_written_anew(mappings: list[dict]) -> None:
    document = {"source_to_canonical_mappings": mappings, "test_cases": [{"case_id": "A", "requirement_ids": ["CREQ-1"]}, {"case_id": "B", "requirement_ids": ["CREQ-2"]}]}
    assert complement.rewrites(document, {"A": "неверный"}) == [{"creq": "CREQ-1", "taken_out": [{"id": "A", "why": "неверный"}]}]


@pytest.mark.parametrize("mappings", [SHARED, SHARED[::-1]], ids=["as-written", "reversed"])
def test_an_added_case_closes_the_gap_of_every_requirement_it_checks(mappings: list[dict]) -> None:
    document = {"source_to_canonical_mappings": mappings, "test_cases": [{"case_id": "B", "requirement_ids": ["CREQ-2"], "categories": ["positive"]}, {"case_id": "N", "requirement_ids": ["CREQ-1"], "categories": ["positive"]}]}
    assert complement.closes(document, {"B"}) == {"N": [["SREQ-1", "none"]]}


def test_a_case_taken_out_as_wrong_is_no_case_of_what_the_generator_must_write() -> None:
    need = {"creq": "CREQ-1", "taken_out": [{"id": "B", "why": "неверный"}]}
    fragment = {"source_to_canonical_mappings": [], "test_cases": [{"case_id": "B", "title": "Старый", "requirement_ids": ["CREQ-1"]}]}
    assert carry.unmet_needs([need], fragment) == [{"creq": "CREQ-1"}] and carry.unmet_needs([{"creq": "CREQ-1"}], fragment) == []
    assert carry.unmet_needs([need], {**fragment, "test_cases": [*fragment["test_cases"], {"case_id": "N", "requirement_ids": ["CREQ-1"]}]}) == []


def test_a_complement_writes_anew_what_the_person_took_out_as_wrong(pack: Path, tmp_path: Path) -> None:  # noqa: F811 — the fixture
    run = _source(pack, tmp_path)
    coordinates = ("--project", str(run["project"]), "--run", run["run_root"].name)
    _command("select", *coordinates, "--drop", "2: неверный", "--yes")
    assert "Без кейсов осталось требований: 1. Скажите «дополни набор»" in _command("report", *coordinates)["ask"]
    markdown = (run["run_root"] / "report.md").read_text(encoding="utf-8")
    assert "не осталось кейсов, вы сняли их как неверные" in markdown and "\nСкажите «дополни набор» — напишу новые.\n" in markdown and "у каждого требования есть кейс" not in markdown

    root, attempt_id = _begin(pack, run)
    held = read_attempt_receipt(root, attempt_id, carry.CARRIED_KIND, "ARTIFACT_PUBLISHED")["record"]["carried"]
    [index, need] = next([at, row] for at, batch in enumerate(held["batches"]) for row in batch.get("needs", ()) if "taken_out" in row)
    assert [item["why"] for item in need["taken_out"]] == ["неверный"]
    from tools.run_journal import derive_state

    ready = carry.ready_file(root, attempt_id, derive_state(root), held["batches"][index]["batch_id"])
    [shown] = [row for row in ready["needs"] if "taken_out" in row]
    assert shown["taken_out"][0]["title"] and "не повторяй" in shown["note"]
    _written(pack, root, attempt_id, {index: [_new_case(root, attempt_id, index, 4)]})
    assert _reviewed(pack, root, attempt_id) == "EFFECTIVE_SELECTED"
    _command("finish", "--project", str(run["project"]), "--run", root.name)
    assert [label for label, _why in case_selection.applied(run["project"], root)["dropped"]] == ["ТК-2"]  # the wrong one stays out


def test_the_word_is_not_offered_where_the_document_moved_on(pack: Path, tmp_path: Path) -> None:  # noqa: F811 — the fixture
    run = _source(pack, tmp_path)
    coordinates = ("--project", str(run["project"]), "--run", run["run_root"].name)
    _command("select", *coordinates, "--drop", "2: неверный", "--yes")
    document = run["project"] / "docs" / "requirements.md"
    document.write_text(document.read_text(encoding="utf-8") + "\nЕщё строка.\n", encoding="utf-8")
    assert _scan(pack, run)[1]["code"] == "COMPLEMENT_SOURCE_CHANGED"

    said = _command("report", *coordinates)["ask"]
    markdown = (run["run_root"] / "report.md").read_text(encoding="utf-8")
    assert "дополни набор" not in said and "дополни набор" not in markdown and "вы сняли их как неверные" in markdown
    assert said.endswith(" Без кейсов осталось требований: 1."), said


def test_after_an_update_of_the_package_the_number_is_said_and_the_word_is_not(pack: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811 — the fixture
    run = _source(pack, tmp_path)
    coordinates = ("--project", str(run["project"]), "--run", run["run_root"].name)
    _command("select", *coordinates, "--drop", "2: неверный", "--yes")
    _command("report", *coordinates)
    monkeypatch.setattr(run_pipeline, "_moved_on", lambda *_args: run_pipeline.UPDATED)
    for command in ("status", "report"):
        said = _command(command, *coordinates)["ask"]
        assert said.endswith(" Без кейсов осталось требований: 1."), (command, said)


def test_the_input_of_a_complement_without_a_wrong_case_is_what_it_was(pack: Path, tmp_path: Path) -> None:  # noqa: F811 — the fixture
    run = _source(pack, tmp_path)
    _command("select", "--project", str(run["project"]), "--run", run["run_root"].name, "--drop", "2: дубль", "--yes")
    root, attempt_id = _begin(pack, run)
    assert "rewrite" not in model_records.of_run(root)
    held = read_attempt_receipt(root, attempt_id, carry.CARRIED_KIND, "ARTIFACT_PUBLISHED")["record"]["carried"]
    assert not [row for batch in held["batches"] for row in batch.get("needs", ())]


def _setup_and_a_question(fragments: list[dict]) -> None:
    """The case of the first batch gets a setup, its batch a second canonical requirement only a question covers."""
    fragment = fragments[0]
    case = fragment["test_cases"][0]
    case["preconditions"] = ["Есть список значений"]
    case["setup"] = [{"setup_id": "SETUP-B1-0001-01", "display_order": 1, "precondition_index": 0,
                      "operation": {"kind": "project_action", "capability_id": "CAP-shared"}, "inputs": [], "outputs": []}]
    fragment["requirements"].append({"requirement_id": "CREQ-B1-0009", "display_order": 2, "text": "Неизвестный отказ", "provenance": ["source:0001"]})
    fragment["source_to_canonical_mappings"][0]["canonical_requirement_ids"].append("CREQ-B1-0009")
    fragment["analyst_questions"] = [{"question": "Какой код отказа?", "requirement_ids": ["CREQ-B1-0009"]}]


def test_setup_and_requirements_without_a_case_pass_unchanged(pack: Path, tmp_path: Path) -> None:  # noqa: F811 — the fixture
    run = _source(pack, tmp_path, _setup_and_a_question, requirements=5)  # one of five may wait for the analyst
    theirs = _set(run["run_root"], run["attempt_id"])
    assert theirs["requirements_without_case"] == ["CREQ-B1-0009"] and theirs["test_cases"][0]["setup"], theirs
    root, attempt_id = _done(pack, run)
    mine = _set(root, attempt_id)
    assert mine["requirements_without_case"] == ["CREQ-B1-0009"]
    assert canonical_bytes(mine["test_cases"]) == canonical_bytes(theirs["test_cases"])


@pytest.fixture(scope="module")
def complemented(pack: Path, source: dict) -> dict:  # noqa: F811 — the fixture
    """One case added to the first requirement (a refusal check, the base has none); the review also blocks a case of the base; closed, report written."""
    root, attempt_id = _begin(pack, source)
    added = _new_case(root, attempt_id, 0, 2, title="Отказ без прав")
    added["categories"] = ["negative"]
    _written(pack, root, attempt_id, {0: [added]})
    assert _reviewed(pack, root, attempt_id, [["TC-B2-0002"]]) == "EFFECTIVE_SELECTED"
    _command("finish", "--project", str(source["project"]), "--run", root.name)
    run_report.write_report(source["project"], root.name)
    return {"project": source["project"], "root": root, "attempt_id": attempt_id, "from": source["run_root"].name[:8]}


def _report(run: dict) -> tuple[dict, str]:
    return json.loads((run["root"] / "report.json").read_text(encoding="utf-8")), (run["root"] / "report.md").read_text(encoding="utf-8")


def _page(run: dict) -> dict:
    [page] = (run["root"] / "published").glob("*.priemka.html")
    return json.loads(page.read_text(encoding="utf-8").split('<script type="application/json" id="data">', 1)[1].split("</script>", 1)[0])


def test_the_report_says_who_accepted_what(complemented: dict) -> None:
    report, markdown = _report(complemented)
    assert report["review"].startswith(f"основа — ревью прогона {complemented['from']} (в свежем контексте); дописанное — "), report["review"]
    assert f"Основа принята ревью прогона {complemented['from']} (в свежем контексте), дописанное — ревью этого прогона." in markdown


def test_the_report_names_what_was_added_and_the_gap_it_closes(complemented: dict) -> None:
    _report_json, markdown = _report(complemented)
    part = markdown.split("## Дополнение", 1)[1].split("\n## ", 1)[0]
    assert "Дописаны к прежнему набору: 1 (" in part and "не было проверки отказа" in part, part


def test_a_blocking_note_to_the_base_is_in_the_report(complemented: dict) -> None:
    report, markdown = _report(complemented)
    assert report["acceptance"]["removed"] == 0 and "Замечания ревью к основе" in markdown and "Нужна доработка." in markdown.split("## Дополнение", 1)[1], markdown[:2000]


@pytest.mark.parametrize(("message", "hidden"), [("Вход по password=Qwerty12345 в шаге", "Qwerty12345"), ("Шаг \u202eзадом наперёд", "\u202e")], ids=["secret", "bidi"])
def test_a_note_to_the_base_is_cleaned_like_any_words_of_a_model(monkeypatch: pytest.MonkeyPatch, message: str, hidden: str) -> None:
    monkeypatch.setattr(complement, "journal_assembly", lambda *_: ({"test_cases": [{"case_id": "TC-1", "title": "Вход"}]}, None))
    monkeypatch.setattr(complement, "verify", lambda *_: None)
    monkeypatch.setattr(complement, "blocking_named", lambda *_: [({"message": message}, {"TC-1"})])
    [note] = complement._base_notes(Path("."), "attempt-1", {"artifacts": {"validation_report": {}}}, {"TC-1"}, {"TC-1": 1})
    assert note.startswith("ТК-1 «Вход»: ") and hidden not in note, ascii(note)


@pytest.mark.parametrize(("cases", "named", "said"), [
    (["TC-1"], set(), ["номер кейса не назван: Нужна доработка."]),  # nothing was added: no case can be taken out for it, so it is said here
    (["TC-1", "TC-2"], set(), []),  # it takes out what was added and is said with those cases
    (["TC-1", "TC-2"], {"TC-1"}, ["ТК-1 «Вход»: Нужна доработка."]), (["TC-1", "TC-2"], {"TC-1", "TC-2"}, []), (["TC-1", "TC-2"], {"TC-2"}, [])],
    ids=["no case, nothing added", "no case, something added", "the base", "both", "the added"])
def test_a_blocking_note_is_said_of_the_base_where_it_takes_nothing_out(monkeypatch: pytest.MonkeyPatch, cases: list[str], named: set[str], said: list[str]) -> None:
    monkeypatch.setattr(complement, "journal_assembly", lambda *_: ({"test_cases": [{"case_id": name, "title": "Вход"} for name in cases]}, None))
    monkeypatch.setattr(complement, "verify", lambda *_: None)
    monkeypatch.setattr(complement, "blocking_named", lambda *_: [({"message": "Нужна доработка."}, named)])
    assert complement._base_notes(Path("."), "attempt-1", {"artifacts": {"validation_report": {}}}, {"TC-1"}, {"TC-1": 1}) == said


def test_the_added_mark_takes_no_style_of_another_element() -> None:
    page = (flows.ROOT / "tools" / "pult_page.html").read_text(encoding="utf-8")
    [name] = re.findall(r'el\("em", \{cls: "(\w+)"\}, " дописан"\)', page)
    assert re.findall(rf"[^{{}}\n]*\.{name}\b[^{{}}]*\{{", page) == [f".ci .{name}{{"], "a rule of the same name reaches the mark"


def test_status_names_the_source_of_a_complement(complemented: dict) -> None:
    said = _command("status", "--project", str(complemented["project"]), "--run", complemented["root"].name)
    assert said["complement"]["from"][:8] == complemented["from"] and said["complement"]["review"].startswith("Основа принята ревью"), said


def test_the_words_about_the_added_cases_follow_their_review() -> None:
    said = [complement.review_words({"run_id": "a" * 32, "base_review": "fresh"}, acceptance, closed).partition(", ")[2] for acceptance, closed in
            ((None, False), (None, True), ({"outcome": "ACCEPTED_WHOLE"}, True), ({"outcome": "PARTIAL"}, True), ({"outcome": "REWORK"}, True))]
    assert said == ["дописанное ещё не проверено.", "дописанное не проверено.", "дописанное — ревью этого прогона.", "дописанное принято частично.", "дописанное ревью не приняло."]


def test_status_of_a_complement_before_its_review_does_not_say_the_added_is_accepted(pack: Path, tmp_path: Path) -> None:  # noqa: F811 — the fixture
    run = _source(pack, tmp_path)
    root, _attempt_id = _begin(pack, run)
    said = _command("status", "--project", str(run["project"]), "--run", root.name)
    assert said["complement"]["review"].endswith("дописанное ещё не проверено."), said


def test_the_page_marks_the_added(complemented: dict) -> None:
    data = _page(complemented)
    [added] = [case for case in data["cases"] if case.get("added")]
    assert added["title"] == "Отказ без прав" and added["closes"][0].endswith("не было проверки отказа"), added
    assert data["complement"]["words"] == "Дописаны к прежнему набору: 1. Они отмечены; снимите лишние.", data["complement"]


def _self_reviewed(pack: Path, folder: Path) -> dict:  # noqa: F811 — the fixture
    """A closed accepted run whose review is of the session of the generator, the human's consent given (SELF)."""
    from tests.test_review_two_commands import _verdict

    run = flows._front(pack, folder, "cases-only-v1", requirements=3)
    plan = json.loads(Path(run["plan"]).read_bytes())
    steps = [(f"tc-generator:{batch['batch_id']}", ("--model-id", "model-generator"), path) for batch, path in zip(plan["batches"], run["fragments"])]
    for stage, extra, answer in [*steps, ("tc-reviewer:canonical", ("--fresh-context", "no", "--accept-self-review"), None)]:
        code, prepared = flows._api(pack, "prepare", "--run-root", str(run["run_root"]), "--stage", stage, *extra)
        assert code == 0, prepared
        Path(prepared["result"]["answer_slot"]).write_bytes(Path(answer or _verdict(run)).read_bytes())
        code, said = flows._api(pack, "submit", "--run-root", str(run["run_root"]), "--stage", stage)
        assert code == 0, said
    _command("finish", "--project", str(run["project"]), "--run", run["run_root"].name)
    return run


def test_a_base_reviewed_in_the_same_session_is_said_and_not_trusted(pack: Path, tmp_path: Path) -> None:  # noqa: F811 — the fixture
    run = _self_reviewed(pack, tmp_path)
    root, _attempt_id = _done(pack, run)
    run_report.write_report(run["project"], root.name)
    mine = {"root": root}
    report, _markdown = _report(mine)
    assert f"основа — ревью прогона {run['run_root'].name[:8]} (в той же сессии (SELF))" in report["review"], report["review"]
    assert "их проверяла та же сессия, что писала" in _page(mine)["says"]["line"], _page(mine)["says"]


@pytest.mark.parametrize(("review", "word"), [("ревью в свежем контексте", "fresh"), ("ревью в той же сессии (SELF), принято по согласию человека", "self"), (None, "self")],
                         ids=["fresh", "self", "no-word"])
def test_the_review_of_the_base_is_what_the_source_says(review: str | None, word: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_report, "build_report", lambda project, run_id: ({"review": review}, []))
    assert run_pipeline._review_of(tmp_path, {"root": tmp_path, "run_id": "a" * 32})["base_review"] == word


def test_the_gaps_an_added_case_closes_are_counted_by_code() -> None:
    def case(number: str, creq: str, *categories: str) -> dict:
        return {"case_id": number, "requirement_ids": [creq], "categories": list(categories)}

    document = {"source_to_canonical_mappings": [{"source_requirement_id": "SREQ-1", "canonical_requirement_ids": ["CREQ-1"]},
                                                 {"source_requirement_id": "SREQ-2", "canonical_requirement_ids": ["CREQ-2"]}],
                "test_cases": [case("TC-1", "CREQ-1", "positive"), case("TC-2", "CREQ-1", "negative"), case("TC-3", "CREQ-1", "positive"), case("TC-4", "CREQ-2", "positive")]}
    assert complement.closes(document, {"TC-1"}) == {"TC-2": [["SREQ-1", "neg"]], "TC-4": [["SREQ-2", "none"]]}


def test_a_new_canonical_requirement_is_refused(pack: Path, source: dict) -> None:  # noqa: F811 — the fixture
    root, attempt_id = _begin(pack, source)
    plan = published_plan_of(root, attempt_id)
    batch = plan["batches"][0]
    stage = f"tc-generator:{batch['batch_id']}"
    code, asked = flows._api(pack, "prepare", "--run-root", str(root), "--stage", stage, "--model-id", "model-generator", "--invocation-id", f"generator-new-{root.name[:8]}")
    assert code == 0, asked
    fragment = batch_fragment(plan, read_context_selection(root, attempt_id, batch["context_receipt_digest"]), 0)
    extra = {**fragment["requirements"][0], "requirement_id": "CREQ-B1-0099", "display_order": 2}
    fragment.update(requirements=[extra], source_to_canonical_mappings=[], operation_capabilities=[], test_cases=[])
    fragment["digest"] = self_digest(fragment)
    flows._put(Path(asked["result"]["answer_slot"]), fragment)
    code, refused = flows._api(pack, "submit", "--run-root", str(root), "--stage", stage)
    assert code == 2 and "новых канонических требований" in json.dumps(refused, ensure_ascii=False), refused


def test_the_generator_of_a_complement_gets_its_role_text(pack: Path, source: dict) -> None:  # noqa: F811 — the fixture
    root, attempt_id = _begin(pack, source)
    stage = f"tc-generator:{published_plan_of(root, attempt_id)['batches'][0]['batch_id']}"
    assert "complement" in step_size.step_modes(root, stage, attempt_id), stage


@pytest.fixture(scope="module")
def narrowed(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:  # noqa: F811 — the fixture
    """A complement of a source the person narrowed and the review cut: REQ-1 left out at the pause, the last case rejected with no rework."""
    import hashlib
    import shutil

    from tests.test_batch_assembly import _fragment

    project = tmp_path_factory.mktemp("complement-narrowed") / "project"
    shutil.copytree(flows.ROOT / "tests" / "fixtures" / "projects" / "python-pytest", project)
    (project / "docs").mkdir()
    lines = [f"REQ-{number} " + "Пользователь видит список значений. " * 60 for number in range(1, 6)]
    (project / "docs" / "requirements.md").write_text("# Требования\n\n" + "\n".join(lines) + "\n", encoding="utf-8")
    flows._skillsrc(project, 200_000)
    settings = json.loads((project / ".skillsrc").read_text(encoding="utf-8"))
    settings["limits"].update(rework_rounds=0, review_reject_share=50)
    (project / ".skillsrc").write_text(json.dumps(settings), encoding="utf-8")
    code, scanned = flows._scan(pack, "--project", str(project), "--docs", "docs/requirements.md", "--profile", "cases-only-v1", "--module", "python-pytest")
    assert code == 0, scanned
    root, attempt_id = Path(scanned["run_root"]), scanned["attempt_id"]

    def step(stage: str, answer: dict, *extra: str) -> None:
        code, asked = flows._api(pack, "prepare", "--run-root", str(root), "--stage", stage, *extra)
        assert code == 0, asked
        flows._put(Path(asked["result"]["answer_slot"]), answer)
        code, said = flows._api(pack, "submit", "--run-root", str(root), "--stage", stage)
        assert code == 0, said

    rows = [{"source_requirement_id": f"SREQ-{number:04d}", "display_order": number, "text": line, "provenance": [f"docs/requirements.md:{number + 2}"],
             "digest": "sha256:" + hashlib.sha256(line.encode("utf-8")).hexdigest()} for number, line in enumerate(lines, start=1)]
    step("context-marker:baseline", {"schema_version": "5.0.0", "stage": "context-marker",
                                     "warnings": ["REQ-1 сценарий (docs/requirements.md:3) — нет наблюдаемого канала — блокирует проверку списка — как увидеть список?"],
                                     "artifacts": {"analytics_documentation": {"requirements": rows}, "source_code_and_diff": {"sources": ["src/sample.py — immutable test source"]}}},
         "--model-id", "model-context")
    step("scope", {"decision": "exclude", "excluded": ["SREQ-0001"], "reason": "вне этого выпуска"})
    step("plan", {"subject": "Фикстура"})
    plan = published_plan_of(root, attempt_id)
    context = json.loads(Path(scanned["evidence_path"]).read_bytes())
    for index, batch in enumerate(plan["batches"]):
        step(f"tc-generator:{batch['batch_id']}", _fragment(plan, context, index), "--model-id", "model-generator")
    from tools.orchestrate_test_case_revision import journal_assembly

    lost = journal_assembly(root, attempt_id)[0]["test_cases"][-1]
    assert _reviewed(pack, root, attempt_id, [[lost["case_id"]]]) == "EFFECTIVE_SELECTED"
    _command("finish", "--project", str(project), "--run", root.name)
    mine, mine_attempt = _begin(pack, {"project": project, "run_root": root})
    return {"source": root, "source_attempt": attempt_id, "root": mine, "attempt_id": mine_attempt, "lost": lost["requirement_ids"][0]}


def test_what_the_person_left_out_stays_out(narrowed: dict) -> None:
    decision = scope_pause.read_decision(narrowed["root"], narrowed["attempt_id"])
    assert decision and [row["source_requirement_id"] for row in decision["excluded"]] == ["SREQ-0001"], decision
    owned = [item for batch in published_plan_of(narrowed["root"], narrowed["attempt_id"])["batches"] for item in batch["owned_source_requirement_ids"]]
    assert owned == ["SREQ-0002", "SREQ-0003", "SREQ-0004", "SREQ-0005"], owned


def test_a_requirement_left_without_a_case_is_asked_again(narrowed: dict) -> None:
    held = read_attempt_receipt(narrowed["root"], narrowed["attempt_id"], carry.CARRIED_KIND, "ARTIFACT_PUBLISHED")["record"]["carried"]
    assert [row.get("creq") for batch in held["batches"] for row in batch.get("needs", ())] == [narrowed["lost"]], held["batches"]


def _asked_at_the_end(run_root: Path) -> str:
    """What ``report`` asks at the end of a finished run — ``status`` after it says the same."""
    coordinates = ("--project", str(run_root.parents[1]), "--run", run_root.name)
    asked = _command("report", *coordinates)["ask"]
    assert _command("status", *coordinates)["ask"] == asked
    return asked


def test_the_end_of_a_set_with_a_requirement_without_a_case_offers_to_add_it(narrowed: dict) -> None:
    said = _asked_at_the_end(narrowed["source"])

    assert said.endswith(" Без кейсов осталось требований: 1. Скажите «дополни набор» — допишу только их."), said  # the one the pause left out is not counted


def test_a_set_whose_document_changed_since_is_offered_nothing(narrowed: dict) -> None:
    document = narrowed["source"].parents[1] / "docs" / "requirements.md"
    kept = document.read_bytes()
    document.write_bytes(kept + b"\nNew line.\n")
    try:
        assert "дополни набор" not in _asked_at_the_end(narrowed["source"])
    finally:
        document.write_bytes(kept)


def test_the_end_of_a_set_with_every_requirement_covered_offers_nothing(source: dict) -> None:
    assert "дополни набор" not in _asked_at_the_end(source["run_root"])


def test_a_kept_scope_is_replayed_in_its_own_form() -> None:
    assert complement.scope_answer({"decision": "continue", "keep": ["SREQ-0002"]}) == {"decision": "continue", "keep": ["SREQ-0002"]}


def test_a_repeat_after_an_edit_carries_what_a_complement_added(pack: Path, tmp_path: Path) -> None:  # noqa: F811 — the fixture
    from tests.test_carry_flow import _lines, _plan_from, _repeat

    run = _source(pack, tmp_path)
    base, attempt_id = _begin(pack, run)
    added = _new_case(base, attempt_id, 0, 2)
    _written(pack, base, attempt_id, {0: [added]})
    assert _reviewed(pack, base, attempt_id) == "EFFECTIVE_SELECTED"
    of_complement = {"project": run["project"], "run_root": base}
    root, attempt_id = _repeat(pack, of_complement, _lines(3))
    assert _plan_from(pack, root, of_complement)[0] == 0
    carried = read_attempt_receipt(root, attempt_id, "carried-cases", "ARTIFACT_PUBLISHED")["record"]["carried"]
    assert carried["source"]["run_id"] == base.name and added["case_id"] in [case["case_id"] for batch in carried["batches"] for case in batch["cases"]]


def _complement_the_review_cut(pack: Path, run: dict) -> tuple[Path, str, str]:  # noqa: F811 — the fixture
    """``(the complement of *run*, the added case the review took, the one it rejected)``, closed."""
    base, attempt_id = _begin(pack, run)
    kept, lost = _new_case(base, attempt_id, 0, 2, "Принятый"), _new_case(base, attempt_id, 1, 3, "Отклонённый")
    _written(pack, base, attempt_id, {0: [kept], 1: [lost]})
    assert _reviewed(pack, base, attempt_id, [[lost["case_id"]]]) == "EFFECTIVE_SELECTED"
    _command("finish", "--project", str(run["project"]), "--run", base.name)
    return base, kept["case_id"], lost["case_id"]


def test_a_repeat_carries_from_a_complement_though_the_review_rejected_one_added_case(pack: Path, tmp_path: Path) -> None:  # noqa: F811 — the fixture
    from tests.test_carry_flow import _lines, _plan_from, _repeat

    run = _source(pack, tmp_path)
    base, kept, lost = _complement_the_review_cut(pack, run)
    root, attempt_id = _repeat(pack, run, _lines(), said=(scans := []))
    cases = scans[0]["reuse"]["cases"]
    assert (cases["taken"], cases["code"]) == ("later", "SET_IN_PART") and "исход PARTIAL" in cases["reason"], cases  # the document as it was: the scan promises what ``next`` gives
    assert carry.plan_source(root) == (base.name, None)
    assert _plan_from(pack, root, {"run_root": base})[0] == 0
    carried = read_attempt_receipt(root, attempt_id, "carried-cases", "ARTIFACT_PUBLISHED")["record"]["carried"]
    ids = [case["case_id"] for batch in carried["batches"] for case in batch["cases"]]
    assert carried["source"]["run_id"] == base.name and "passed_over" not in carried and kept in ids and lost not in ids, ids


def test_a_newer_set_no_case_is_carried_from_is_named(pack: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811 — the fixture
    from tests.test_carry_flow import _lines, _repeat

    run = _source(pack, tmp_path)
    newer, _kept, _lost = _complement_the_review_cut(pack, run)
    root, attempt_id = _repeat(pack, run, _lines(3))
    real = carry.cheap_refusal
    monkeypatch.setattr(carry, "cheap_refusal", lambda project, root, state, attempt, source, *rest, **more: (
        (carry.reason_for("SOURCE_CSV"), None) if source["run_id"] == newer.name else real(project, root, state, attempt, source, *rest, **more)))
    said = carry.plan_from(root, attempt_id, run["run_root"].name)
    [line] = [note for note in said["for_human"] if note.startswith("Прогон ")]
    assert newer.name[:8] in line and "новее, но кейсы взяты из прогона" in line and run["run_root"].name[:8] in line and line.endswith("кейсы прогона по вашему файлу CSV не переносятся."), line
    carried = read_attempt_receipt(root, attempt_id, "carried-cases", "ARTIFACT_PUBLISHED")["record"]["carried"]
    assert carried["passed_over"]["run_id"] == newer.name
    state = derive_state(root)
    assert carry.proved_carry(run["project"], root, state, state["attempts"][-1])  # the line is no part of what the source proves


def test_a_complement_is_the_source_of_the_next_one(pack: Path, complemented: dict) -> None:  # noqa: F811 — the fixture
    kept = _set(complemented["root"], complemented["attempt_id"])["test_cases"]
    root, attempt_id = _done(pack, {"project": complemented["project"], "run_root": complemented["root"]})
    assert published_plan_of(root, attempt_id)["base_cases"] == [case["case_id"] for case in kept]
    assert _set(root, attempt_id)["test_cases"] == kept


def test_without_a_number_the_last_accepted_set_is_complemented_and_named(pack: Path, tmp_path: Path) -> None:  # noqa: F811 — the fixture
    run = _source(pack, tmp_path)

    code, said = flows._scan(pack, "--project", str(run["project"]), "--complement")

    assert code == 0 and model_records.of_run(Path(said["run_root"]))["run_id"] == run["run_root"].name, said
    assert run["run_root"].name[:8] in said["human_summary"], said


def test_without_a_number_and_without_an_accepted_set_there_is_no_source(pack: Path, tmp_path: Path) -> None:  # noqa: F811 — the fixture
    open_run = flows._front(pack, tmp_path, "cases-only-v1", requirements=3)

    code, refused = flows._scan(pack, "--project", str(open_run["project"]), "--complement", "--new-run")

    assert code == 2 and refused["code"] == "COMPLEMENT_SOURCE_NOT_ACCEPTED" and "нет" in refused["message"], refused


def _ended(pack: Path, run: dict, end: str) -> tuple[str, list[str], dict, dict]:  # noqa: F811 — the fixture
    """A complement with one case written, ended by its review as *end* says, closed and reported: ``(what stays in force, the report, the answer of report, status)``."""
    root, attempt_id = _begin(pack, run)
    _written(pack, root, attempt_id, {0: [_new_case(root, attempt_id, 0, 2)]})
    if end == "rejected":
        assert _reviewed(pack, root, attempt_id, [["CREQ-B1-0001"]]) == "EFFECTIVE_SELECTED"
    else:
        stage = ("--run-root", str(root), "--stage", "tc-reviewer:canonical")
        assert flows._api(pack, "prepare", *stage, "--invocation-id", REVIEWER, "--fresh-context", "yes")[0] == 0
        assert flows._api(pack, "submit", *stage, "--abort", "REVIEW_UNUSABLE")[0] == 0
    where = ("--project", str(run["project"]), "--run", root.name)
    _command("finish", *where)
    said, status = _command("report", *where), _command("status", *where)
    [base] = (run["run_root"] / "published").glob("*.zephyr-scale.csv")
    stands = f"Набор прогона {run['run_root'].name[:8]} остаётся в силе: {base.relative_to(run['project']).as_posix()}."
    return stands, (root / "report.md").read_text(encoding="utf-8").splitlines(), said, status


@pytest.mark.parametrize(("end", "why"), [("rejected", "Дописанное ревью не приняло."), ("aborted", "Дописанное не проверено: ревью не закончилось.")])
def test_a_complement_that_added_nothing_says_the_set_it_began_with_stands(pack: Path, source: dict, end: str, why: str) -> None:  # noqa: F811 — the fixture
    stands, report, said, status = _ended(pack, source, end)
    assert any(line.startswith(f"**{why} {stands}**") for line in report[:6]), report[:6]
    assert said["ask"] == status["ask"] and said["ask"].startswith(f"{why} {stands} Отчёт: ")
    assert "Загружать в Zephyr нечего" not in "\n".join(report) and "принято частично" not in status["complement"]["review"]


def test_no_words_of_the_package_say_who_asked_for_the_complement() -> None:
    """A complement is started by the person or by the agent on its own, and the run does not tell which (live review 27.12)."""
    tools = Path(__file__).resolve().parents[1] / "tools"
    assert [path.name for path in sorted(tools.glob("*.py")) + sorted(tools.glob("*.html")) if "по вашей просьбе" in path.read_text(encoding="utf-8")] == []


def test_a_complement_with_a_note_of_a_missing_check_does_not_say_none_was_found() -> None:
    """History walk (27.12): «Недостающих проверок не нашлось» stood beside a blocking note of the review about a missing check."""
    said = pult.nothing_added({"from": "a" * 32, "base_notes": ["номер кейса не назван: У требования REQ-2 нет проверки отказа."]})
    assert said == ("Ревью назвало недостающую проверку, пакет её не дописал: «У требования REQ-2 нет проверки отказа». "
                    "Добавьте её в документ или попросите новый прогон: набор тот же, что в прогоне aaaaaaaa.")


@pytest.mark.parametrize("notes", [[], ["ТК-2 «Вход»: Нужна доработка."]], ids=["no note", "a note about a case"])
def test_a_complement_says_none_was_lacking_where_the_review_named_no_missing_check(notes: list[str]) -> None:
    assert pult.nothing_added({"from": "a" * 32, "base_notes": notes}) == "Недостающих проверок не нашлось: набор тот же, что в прогоне aaaaaaaa."


@pytest.mark.parametrize("note", ["Не хватает проверки пустого поля.", "Отсутствует кейс отказа.", "Отказ не проверяется."])
def test_a_note_that_says_a_check_is_lacking_is_called_a_lacking_check(note: str) -> None:
    assert pult.nothing_added({"from": "a" * 32, "base_notes": [f"номер кейса не назван: {note}"]}).startswith("Ревью назвало недостающую проверку, пакет её не дописал: «")


def test_a_note_on_the_set_that_names_no_lacking_check_is_called_a_note() -> None:
    said = pult.nothing_added({"from": "a" * 32, "base_notes": ["номер кейса не назван: Кейсы проверяют отсутствие записи разными словами, интернет-адрес задан дважды."]})
    assert said == ("Ревью оставило замечание к набору: «Кейсы проверяют отсутствие записи разными словами, интернет-адрес задан дважды» — набор тот же, что в прогоне aaaaaaaa.")
