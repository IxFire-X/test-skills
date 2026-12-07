"""pm2a: the answer of the automation generator that names a path the project already holds is refused at ``submit``, not after two stages at ``materialize``."""
from __future__ import annotations

from pathlib import Path

from tests.helpers import prepare_stage, put_in_slot, submit_stage
from tests.test_autotest_cycle import GENERATOR, autotest_run
from tests.test_first_run import _args, _python_project
from tests.test_stage_steps import _events
from tools import generated_delta, pilot_state, run_pipeline
from tools.generated_delta import GeneratedDeltaError
from tools.json_cli import error_fields


def _held_run(tmp_path: Path) -> dict:
    """The project holds the file that the answer of the fixture generator writes — a test an earlier run left."""
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_products.py").write_text("def test_old():\n    pass\n", encoding="utf-8")
    return autotest_run(tmp_path)


def _answer(run: dict, path: str | None = None) -> dict:
    from tests.test_automation_revision_budget import automation

    artifact = automation(run["document"], effective_bundle_receipt_digest=run["bundle"])
    if path is not None:
        artifact["artifacts"]["generated_files"][0]["path"] = path
    return artifact


def test_a_path_the_project_holds_is_refused_at_submit_with_both_ways_out(tmp_path: Path) -> None:
    run = _held_run(tmp_path)
    prepare_stage(run["root"], GENERATOR)
    put_in_slot(run["root"], GENERATOR, _answer(run))
    before = _events(run["root"])
    code, out = submit_stage(run["root"], GENERATOR, None)
    assert code == 2 and out["code"] == "MODEL_STAGE_ARTIFACT_INVALID" and "/artifacts/generated_files/0/path MATERIALIZATION_CONFLICT" in out["message"], out
    assert "другой путь" in out["fix"] and "scan --new-run" in out["fix"] and _events(run["root"]) == before
    assert (tmp_path / "tests" / "test_products.py").read_text(encoding="utf-8") == "def test_old():\n    pass\n"


def test_a_path_that_differs_from_the_held_one_only_in_case_is_refused_at_submit(tmp_path: Path) -> None:
    """On Windows ``Test_Products.py`` is the held file: ``materialize`` refuses it, so ``submit`` must too."""
    run = _held_run(tmp_path)
    prepare_stage(run["root"], GENERATOR)
    put_in_slot(run["root"], GENERATOR, _answer(run, "tests/Test_Products.py"))
    code, out = submit_stage(run["root"], GENERATOR, None)
    assert code == 2 and "/artifacts/generated_files/0/path MATERIALIZATION_CONFLICT" in out["message"], out


def test_another_path_beside_the_held_one_is_taken(tmp_path: Path) -> None:
    run = _held_run(tmp_path)
    prepare_stage(run["root"], GENERATOR)
    code, _out = submit_stage(run["root"], GENERATOR, _answer(run, "tests/test_products_again.py"))
    assert code == 0 and _events(run["root"])[-2:] == [f"MODEL_RESPONSE_RECEIVED:{GENERATOR}", f"CANDIDATE_PUBLISHED:{GENERATOR}"]


def test_the_held_paths_of_a_module_are_told_in_the_namespace_of_its_test_root() -> None:
    baseline = {"module": "services/api", "inputs": [{"project_path": "services/api/tests/test_a.py"}, {"project_path": "other/tests/test_b.py"}]}
    generated = [{"path": "tests/test_a.py"}, {"path": "tests/test_b.py"}, {"path": "tests\\test_a.py"}]
    assert generated_delta.held_indexes(baseline, generated) == [0, 2]


def test_removing_the_old_test_and_a_new_scan_free_the_path(tmp_path: Path, monkeypatch) -> None:
    """The second way out of the fix: the baseline is frozen by ``scan``, so only a new scan sees the project without the old test."""
    project = _python_project(tmp_path, runtime=True)
    old = project / "services" / "api" / "tests" / "test_products.py"
    old.parent.mkdir()
    old.write_text("def test_old():\n    pass\n", encoding="utf-8")
    payloads: list[dict] = []
    monkeypatch.setattr(run_pipeline, "_print", payloads.append)

    def held() -> list[int]:
        assert run_pipeline.cmd_scan(args) == 0, payloads[-1]
        run_root = Path(payloads[-1]["run_root"])
        frozen = pilot_state.frozen_baseline(run_root, pilot_state.derive_state(run_root)["attempts"][-1])
        return generated_delta.held_indexes(frozen, [{"path": "tests/test_products.py"}])

    args = _args(project)
    assert held() == [0]
    old.unlink()
    args.new_run = True
    assert held() == []


def test_another_refusal_of_the_same_code_does_not_advise_a_new_path() -> None:
    """``MATERIALIZATION_CONFLICT`` has many causes: its fix is no row of the table, so none of them is told «name another path»."""
    assert "fix" not in error_fields(GeneratedDeltaError("MATERIALIZATION_CONFLICT", "generated file content digest does not bind UTF-8 source bytes"))


def test_a_path_outside_the_test_root_is_refused_at_submit(tmp_path: Path) -> None:
    run = _held_run(tmp_path)
    prepare_stage(run["root"], GENERATOR)
    put_in_slot(run["root"], GENERATOR, _answer(run, "sample2.py"))
    before = _events(run["root"])
    code, out = submit_stage(run["root"], GENERATOR, None)
    assert code == 2 and "/artifacts/generated_files/0/path MATERIALIZATION_CONFLICT" in out["message"] and _events(run["root"]) == before, out


def test_a_file_that_lies_in_the_test_root_outside_the_inventory_is_refused_at_submit(tmp_path: Path) -> None:
    run = _held_run(tmp_path)
    (tmp_path / "tests" / "build").mkdir()
    (tmp_path / "tests" / "build" / "test_new.py").write_text("x = 1\n", encoding="utf-8")  # made after the scan: the frozen inventory does not hold it
    prepare_stage(run["root"], GENERATOR)
    put_in_slot(run["root"], GENERATOR, _answer(run, "tests/build/test_new.py"))
    code, out = submit_stage(run["root"], GENERATOR, None)
    assert code == 2 and "/artifacts/generated_files/0/path MATERIALIZATION_CONFLICT" in out["message"], out
    assert (tmp_path / "tests" / "build" / "test_new.py").read_text(encoding="utf-8") == "x = 1\n"


def test_a_path_that_materialize_cannot_write_has_its_own_fix_and_a_held_one_keeps_its_own(tmp_path: Path) -> None:
    from tools.fixes import HELD_PATH_FIX, OUTSIDE_PATH_FIX, UNWRITABLE_PATH_FIX

    for name, path, own, others in (("a", "sample2.py", OUTSIDE_PATH_FIX, (HELD_PATH_FIX, UNWRITABLE_PATH_FIX)), ("b", None, HELD_PATH_FIX, (OUTSIDE_PATH_FIX, UNWRITABLE_PATH_FIX))):
        (tmp_path / name).mkdir()
        run = _held_run(tmp_path / name)
        prepare_stage(run["root"], GENERATOR)
        fix = submit_stage(run["root"], GENERATOR, _answer(run, path))[1]["fix"]
        assert own.replace("{root}", "tests") in fix and not any(other.replace("{root}", "tests") in fix for other in others)


def test_a_folder_in_the_place_of_the_path_is_refused_at_submit_as_an_answer_to_mend(tmp_path: Path) -> None:
    run = _held_run(tmp_path)
    (tmp_path / "tests" / "sub.py").mkdir()
    prepare_stage(run["root"], GENERATOR)
    code, out = submit_stage(run["root"], GENERATOR, _answer(run, "tests/sub.py"))
    assert code == 2 and out["code"] == "MODEL_STAGE_ARTIFACT_INVALID" and "/artifacts/generated_files/0/path MATERIALIZATION_CONFLICT" in out["message"], out


def test_the_phrases_of_an_unwritable_path_name_every_cause_of_the_refusal() -> None:
    from tools.fixes import OUTSIDE_PATH_FIX, UNWRITABLE_PATH_FIX

    assert "вне корня тестов" in OUTSIDE_PATH_FIX and all(word in UNWRITABLE_PATH_FIX for word in ("ссылк", "папк", "файл"))


def _fix_of(tmp_path: Path, path: str) -> str:
    run = _held_run(tmp_path)
    (tmp_path / "tests" / "sub.py").mkdir()  # a folder in the place of ``tests/sub.py``
    prepare_stage(run["root"], GENERATOR)
    return submit_stage(run["root"], GENERATOR, _answer(run, path))[1]["fix"]


def test_a_path_outside_the_test_root_is_refused_with_the_root_and_the_form_of_the_path(tmp_path: Path) -> None:
    fix = _fix_of(tmp_path, "sample2.py")
    assert "`tests/`" in fix and "от каталога модуля" in fix and "sample2.py" not in fix
    assert "FQN" not in fix and "класса" not in fix  # the form is told for any stack: a pytest module has no class path


def test_a_folder_in_the_place_of_the_path_is_not_told_as_outside_the_root(tmp_path: Path) -> None:
    fix = _fix_of(tmp_path, "tests/sub.py")
    assert "вне корня" not in fix and "`tests/`" in fix


def test_the_refusal_tells_a_path_outside_the_test_root_from_a_path_that_cannot_be_written(tmp_path: Path) -> None:
    (tmp_path / "tests" / "sub.py").mkdir(parents=True)
    frozen = {"test_root": "tests", "inputs": [], "module": "."}
    refused = generated_delta.path_refusals(tmp_path, tmp_path, frozen, [{"path": "sample2.py"}, {"path": "tests/sub.py"}, {"path": "tests/new.py"}])
    assert refused == [(0, "outside"), (1, "unwritable")]
