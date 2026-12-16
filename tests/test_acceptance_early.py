"""С19: what a later moment refuses for good, because of the answer, is refused at ``submit`` while the answer can be given again — nothing is written, the one retry is kept."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from tests.helpers import prepare_stage, submit_stage
from tests.helpers_mode_b import add_second_file, automation, shared_autotest_run
from tests.test_cut_review import _crash_event
from tests.test_stage_steps import _events
from tools import stage_steps
from tools.pilot_state import ModelStageArtifactInvalid

GENERATOR = "tc-to-autotest:r1"
FILE, FOLDER = "tests/test_products.py", "tests/test_products.py/test_second.py"


def _digest(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _answer(run: dict, *, paths: tuple[str, str] | None = None) -> dict:
    """The answer of the generator with a second file; *paths* are the paths of the two files."""
    artifact = automation(run["document"], effective_bundle_receipt_digest=run["bundle"])
    add_second_file(artifact)
    if paths:
        for row, path in zip(artifact["artifacts"]["generated_files"], paths):
            row["path"] = path
    return artifact


def _prepared(tmp_path: Path) -> dict:
    run = shared_autotest_run(tmp_path)
    assert prepare_stage(run["root"], GENERATOR, "--model-id", "model-automation")[0] == 0
    return run


# --- components: a path that is the folder of another path ----------------------------------------------------------------

@pytest.mark.parametrize("paths", [(FILE, FOLDER), (FOLDER, FILE), (FILE, "tests/Test_Products.py/test_second.py")], ids=["file-first", "folder-first", "folder-in-another-case"])
def test_a_file_that_is_the_folder_of_another_is_refused_at_submit_and_nothing_is_written(tmp_path: Path, paths: tuple[str, str]) -> None:
    run = _prepared(tmp_path)
    before = _events(run["root"])
    code, out = submit_stage(run["root"], GENERATOR, _answer(run, paths=paths), "--dry-run")
    assert code == 2 and out["code"] == "MODEL_STAGE_ARTIFACT_INVALID" and "MATERIALIZATION_CONFLICT" in out["message"], out
    assert "каталог для файла" in out["fix"] and _events(run["root"]) == before


# --- one refusal for the layers that do not depend on each other; the row of a path is seen among many -----------------------

def test_a_token_and_a_path_outside_the_test_root_are_one_refusal(tmp_path: Path) -> None:
    run = _prepared(tmp_path)
    artifact = _answer(run, paths=(FILE, "other/test_second.py"))
    file = artifact["artifacts"]["generated_files"][0]
    file["content"] += "# <метка прогона>\n"
    file["content_digest"] = _digest(file["content"])
    code, out = submit_stage(run["root"], GENERATOR, artifact, "--dry-run")
    assert code == 2 and "AUTOMATION_PLACEHOLDER_LITERAL" in out["message"] and "MATERIALIZATION_CONFLICT" in out["message"], out


def test_a_path_row_is_seen_beside_four_rows_of_the_relations(tmp_path: Path) -> None:
    run = _prepared(tmp_path)
    artifact = _answer(run, paths=(FILE, "other/test_second.py"))
    for row in artifact["artifacts"]["implementation_relations"]:
        row["case_id"] = "TC-unknown"
    code, out = submit_stage(run["root"], GENERATOR, artifact, "--dry-run")
    assert code == 2 and "MATERIALIZATION_CONFLICT" in out["message"] and "вне корня тестов" in out["fix"], out


def test_a_refusal_shows_the_first_row_of_each_code_and_then_the_rest() -> None:
    rows = [{"path": f"/artifacts/implementation_relations/{index}", "code": "AUTOMATION_UNKNOWN_CASE", "message": "case_id is not declared"} for index in range(4)]
    rows.append({"path": "/artifacts/generated_files/1/path", "code": "MATERIALIZATION_CONFLICT", "fix": "ПУТЬ-ФРАЗА"})
    with pytest.raises(ModelStageArtifactInvalid) as refused:
        stage_steps._refuse_rows("tc-to-autotest:r1", rows)
    text = str(refused.value)
    assert "MATERIALIZATION_CONFLICT" in text and "ПУТЬ-ФРАЗА" in text and "and 2 more" in text, text


# --- a recorded answer is not judged by the rows of a new one --------------------------------------------------------------

def test_a_recorded_answer_is_checked_once_more_without_the_new_rows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = _prepared(tmp_path)
    fresh: list[bool] = []
    real = stage_steps._automation_check
    monkeypatch.setattr(stage_steps, "_automation_check", lambda *args, **kwargs: (fresh.append(kwargs.get("fresh", True)), real(*args, **kwargs))[1])
    with monkeypatch.context() as cut:
        _crash_event(cut, "CANDIDATE_PUBLISHED")  # the answer is recorded, its candidate is not
        assert submit_stage(run["root"], GENERATOR, _answer(run))[0] != 0
    assert submit_stage(run["root"], GENERATOR, None)[0] == 0
    assert fresh == [True, False], fresh
