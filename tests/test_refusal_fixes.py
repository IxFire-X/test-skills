"""FaT-AU1 (audit C7): frequent refusals name their condition, carry a code and a fix; the checks themselves are unchanged."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_review_requested import _generated_run
from tests.helpers_run import shared_parts_run
from tools import pilot_state, stage_steps
from tools.canonical_document import with_digest
from tools.fixes import fix_for
from tools.json_cli import error_fields
from tools.pilot_state import ModelRequestDuplicate, ModelRequestInvalid, ModelStageArtifactInvalid
from tools.pilot_state import publish_model_request, publish_model_stage_artifact


def _request(run: dict, **extra):
    from tools.pilot_state import publish_model_request

    arguments = dict(model_id="model-generator", invocation_id="invoke-x", input_digests=["sha256:" + "1" * 64])
    arguments.update(extra)
    return publish_model_request(run["run_root"], run["attempt_id"], extra.pop("stage", "tc-generator:BATCH-x"), **arguments)


@pytest.mark.parametrize(("extra", "named"), [
    ({"input_digests": ["sha256:" + "1" * 64, "sha256:" + "1" * 64]}, "an --input-digest is repeated"),
    ({"input_digests": ["sha256:short"]}, "an --input-digest is not sha256:<64 hex>"),
    ({"invocation_id": "bad id with spaces"}, "--invocation-id is not a safe label"),
    ({"invocation_id": "session:gen-1"}, "--invocation-id is not a safe label"),  # the boundary of the review takes no «:»: the cases would be written and never reviewed
    ({"invocation_id": "g" * 65}, "--invocation-id is not a safe label"),
    ({"invocation_id": "AKIA" + "IOSFODNN7EXAMPLE"}, "--invocation-id is not a safe label"),  # a key by the rule of the model's name, a label by the rule of the review
    ({"invocation_id": "g" * 65, "model_id": None}, "--invocation-id is not a safe label"),  # a host need not name its model
])
def test_an_invalid_model_request_names_its_condition(tmp_path: Path, extra: dict, named: str) -> None:
    run = _generated_run(tmp_path, generated=False)
    arguments = {"model_id": "model-generator", "invocation_id": "invoke-x", "input_digests": ["sha256:" + "1" * 64], **extra}
    with pytest.raises(ModelRequestInvalid) as refused:
        publish_model_request(run["run_root"], run["attempt_id"], "tc-generator:BATCH-x", **arguments)
    assert str(refused.value).startswith("invalid model request: ") and named in str(refused.value)
    assert refused.value.code == "MODEL_REQUEST_INVALID"


def test_a_stage_outside_the_registry_is_named(tmp_path: Path) -> None:
    run = _generated_run(tmp_path, generated=False)
    with pytest.raises(ModelRequestInvalid, match="stage 'tc-unknown:x' is not <stage>:<instance>"):
        publish_model_request(run["run_root"], run["attempt_id"], "tc-unknown:x", model_id="m", invocation_id="i",
                              input_digests=["sha256:" + "1" * 64])


def test_a_repeated_request_says_the_answer_goes_to_model_response(tmp_path: Path) -> None:
    run = _generated_run(tmp_path, generated=True)  # the generator requests are published
    stage = next(event["stage_instance_id"] for event in __import__("tools.pilot_state", fromlist=["derive_state"]).derive_state(run["run_root"])["events"]
                 if event["event_type"] == "MODEL_REQUESTED" and str(event.get("stage_instance_id")).startswith("tc-generator:"))
    before = (run["run_root"] / "events.jsonl").read_bytes()
    with pytest.raises(ModelRequestDuplicate) as refused:
        publish_model_request(run["run_root"], run["attempt_id"], stage, model_id="m", invocation_id="again",
                              input_digests=["sha256:" + "1" * 64])
    assert "a repeated prepare gives the same request" in str(refused.value) and "--transport-attempts 2" in str(refused.value)
    assert (run["run_root"] / "events.jsonl").read_bytes() == before


def test_a_schema_refusal_of_an_answer_carries_diagnostics_and_the_retry_prompt(tmp_path: Path) -> None:
    root, attempt_id, baseline, receipts = shared_parts_run(tmp_path, files=1)
    publish_model_request(root, attempt_id, "context-marker:baseline", model_id="m", invocation_id="marker",
                          input_digests=[baseline["requirements"]["digest"], baseline["inventory_digest"], receipts[0]["digest"]])
    before = (root / "events.jsonl").read_bytes()
    with pytest.raises(ModelStageArtifactInvalid) as refused:
        publish_model_stage_artifact(root, attempt_id, "context-marker:baseline", {"schema_version": "5.0.0", "stage": "context-marker"})
    assert (root / "events.jsonl").read_bytes() == before
    text = str(refused.value)
    assert text.startswith("invalid model stage artifact: context-marker:baseline does not pass context-marker-output.schema.json")
    assert "retry_prompt:" in text and "Ответ не прошёл проверку схемы" in text and "--transport-attempts 2" in text


def test_an_answer_without_its_request_names_the_missing_request(tmp_path: Path) -> None:
    run = _generated_run(tmp_path, generated=False)
    fragment = json.loads(Path(run["fragments"][0]).read_bytes())
    with pytest.raises(ValueError) as refused:
        publish_model_stage_artifact(run["run_root"], run["attempt_id"], f"tc-generator:{fragment['batch_id']}", with_digest(
            {key: value for key, value in fragment.items() if key != "digest"}))
    assert str(refused.value).startswith("MODEL_STAGE_NOT_REQUESTED") and "prepare for this stage first" in str(refused.value)


@pytest.mark.parametrize(("stage", "extra", "fixed"), [
    # audit U2: without --input-digest a later stage takes the journal's inputs; a stage the journal does not fix still needs them
    ("context-marker:baseline", {"input_digests": []}, "--input-digest на каждый вход"),
    ("tc-generator:BATCH-x", {"input_digests": ["sha256:" + "1" * 64, "sha256:" + "1" * 64]}, "каждый вход один раз"),
    ("tc-generator:BATCH-x", {"input_digests": ["sha256:short"]}, "sha256:<64 hex>"),
    ("tc-generator:BATCH-x", {"invocation_id": "bad id with spaces"}, "--invocation-id — метка"),
    ("tc-generator:BATCH-x", {"model_id": "sk-live-0123456789abcdefABCDEF0123456789"}, "--model-id — метка"),
    ("tc-generator:BATCH-x", {"model_id": "Qwen3-Coder-30B-A3B-Instruct"}, "напиши имя короче"),
    ("tc-unknown:x", {}, "--stage <stage>:<instance>, например context-marker:baseline"),
])
def test_every_invalid_model_request_carries_a_fix_field(tmp_path: Path, stage: str, extra: dict, fixed: str) -> None:
    """FaT-H4b (hunt 4, 4.2): each branch of MODEL_REQUEST_INVALID ends in «; fix: …», which error_fields gives apart."""
    run = _generated_run(tmp_path, generated=False)
    arguments = {"model_id": "model-generator", "invocation_id": "invoke-x", "input_digests": ["sha256:" + "1" * 64], **extra}
    with pytest.raises(ModelRequestInvalid) as refused:
        publish_model_request(run["run_root"], run["attempt_id"], stage, **arguments)
    fields = error_fields(refused.value)
    assert fields["code"] == "MODEL_REQUEST_INVALID" and fixed in fields["fix"], fields
    assert "sk-live" not in fields["fix"], "a secret-like value is never echoed in the fix"


@pytest.mark.parametrize("stage", ["context-marker:baseline", "tc-reviewer:canonical"])
def test_prepare_refuses_a_label_no_review_takes(tmp_path: Path, stage: str) -> None:
    run = _generated_run(tmp_path, generated=False)
    before = (run["run_root"] / "events.jsonl").read_bytes()
    with pytest.raises(ModelRequestInvalid, match="--invocation-id is not a safe label") as refused:
        stage_steps.prepare(run["run_root"], stage, model_id="m", invocation_id="session:rev-1", fresh_context=True)
    assert "например gen-1" in error_fields(refused.value)["fix"] and (run["run_root"] / "events.jsonl").read_bytes() == before


def test_a_closed_attempt_names_the_scan_of_a_new_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = _generated_run(tmp_path, generated=False)
    root = Path(run["run_root"])
    real = pilot_state.derive_state
    monkeypatch.setattr(pilot_state, "derive_state", lambda path: {**real(path), "attempts": [
        {**attempt, "state": "TERMINAL"} for attempt in real(path)["attempts"]]})
    with pytest.raises(pilot_state.ModelRequestInvalid) as refused:
        pilot_state.publish_model_request(root, run["attempt_id"], "tc-generator:BATCH-x", model_id="m", invocation_id="i",
                                          input_digests=["sha256:" + "1" * 64])
    fix = str(refused.value).split("; fix: ", 1)[1]
    assert "--new-run" in fix and ("run_pipeline scan" in fix or "scan с теми же" in fix), fix


def test_the_body_missing_fix_names_what_the_code_could_not_lay_out_and_asks_for_one_block() -> None:
    fix = fix_for("SEMANTIC_HUMAN_EXPECTATION_BODY_MISSING")
    assert "строит код" in fix and "корневой указатель" in fix and "ОДИН блок" in fix and 'Пример тела:\n"Pet deleted"' in fix
