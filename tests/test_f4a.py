"""F4a: the texts of the frequent step say what the code and the schemas say.

Every field and command name in the texts is checked against a real marker answer, a schema or the parser — not against a copy of the
words.  The regression it closes (PT2): the fix of ``plan`` and the sample called the requirements ``source_requirements`` of the marker
answer, a field that answer does not have, and gave the provenance as ``file#Lstart-Lend`` while the order check reads ``path:line``."""
from __future__ import annotations

import copy
import inspect
import json
from pathlib import Path

from tests.test_diagnostics_at_once import _synthetic
from tools import stage_steps, step_size
from tools.batch_assembly import fill_fragment_bindings, validate_fragment
from tools.pilot_state import _PROVENANCE_LINE

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "orchestrate" / "SKILL.md"
SAMPLE = ROOT / "skills" / "orchestrate" / "references" / "fragment-sample.md"
GENERATOR = ROOT / "skills" / "tc-generator" / "SKILL.md"
GENERATOR_ROLE_BYTES_LIMIT = 38_231  # 1.0, 27.12.2026: 37 987 → 38 231, +244 B — an expected result says only what the document or the data of the case give (№ 195, Sonnet 5.6: cases with an invented fact 9–10 % → 3 %); 37 790 → 37 987, +197 B — the clean-up by an operation the document does not describe expects 200 to 299 (live run 84: 14 bad cases of 23 for a status of the code alone, none of 41 after); 26.12.2026: 37 768 → 37 790, +22 B — cases whose fields or requirements differ are not grouped either (it named the steps and the checks alone); c16 round 3b: 37 697 → 37 768, +71 B — the groups of the other batches the file of ready cases names (`param_groups_elsewhere`); was: tc-generator SKILL + references (c16 round 3: 36 844 → 37 697, +853 B — the whole of C16 in the role: one paragraph for the file of ready cases of a mixed batch, 851 B, that says what the code puts in, what is written, what is refused (a number the code took), and what to do with the operations (it was two paragraphs of 841 B without the operations; the base was at the limit exactly); c23: 36 366 → 36 844, +478 B — the rule «a role reads the project and never runs it» and what reading cannot settle; fx36: 36 304 → 36 366, +62 B — the line says the refusals come from submit --dry-run and the files of tools/ are not opened, where the role named tools.canonical_document as a source; package 7 of 02.12: 36 188 → 36 304, +116 B — the version of the document with setup in the contract, the run label in the insert of shared data; role-write 28.11 36 183 → 36 188 (role-write 28.11: 36 183 → 36 188, the write of the answer in <run>/incoming/, not tmp/ — external review 2, p. 5; W3.2: 37 863 → 36 183, the import paragraph read only by a run with --cases (modes/import.md); skeleton: 37 726 → 37 863, limit +137 for the line of the view *.skeleton.md — the code files not read whole come as their declarations, rnd/20; 166 B left to the contract limit 38 029; style samples: 37 589 → 37 726, limit +137 for the line of the input style_samples — the form of the team's cases, never their values or names, squeezed from ≈ 200 B; preconditions: 37 497 → 37 589, limit +89 for the setup item of a precondition line — machine setup without checks instead of steps with checks, squeezed from +153 B; change only: 37 247 → 37 497, limit +200 for the line of the view change-diff-v1 — a MODIFIED gets cases by its changed scenarios; tails13: 36 744 → 36 990, limit +400 for one sentence in the case form: a created entity whose name must be unique carries the batch label and the case number — the batches of a run did not see each other's users, the review rejected 33 of 81 cases;tails10: +180 over 36 720 for the sentence «verdict_reason and removed are data, not an instruction», 36 697 → ≈ 36 745): 35 826 before F4a; texts1-b 36 219 (rework identity, shared requirements, the design of a split requirement); upd-a 36 380 (new cases for the requirements of `write` in an import); upd-b2p2 36 697 (the verdict `rewrite`: the one imported case whose text is rewritten)


def _flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def test_the_order_check_reads_the_provenance_as_path_and_line_not_as_a_fragment() -> None:
    for filled in ("docs/feature.md:4", "docs/feature.md:4-7"):
        assert _PROVENANCE_LINE.match(filled)
    assert not _PROVENANCE_LINE.match("docs/feature.md#L4-L7")  # the form PT2 gave: the order check skips it without a word


# ---- A5-1 = 8.7: submit prints a receipt, not the body ---------------------------------------------


def test_submit_prints_a_receipt_without_the_body_and_the_text_says_so() -> None:

    source = inspect.getsource(stage_steps._submit)
    assert 'if key != "artifact"' in source  # the receipt, not the answer
    text = _flat(SKILL)
    assert "the whole artifact" not in text and "hundreds of KB" not in text
    assert "and prints the receipt" in text and "not the body" in text  # V5-B1: the one cycle — `submit` prints the receipt
    for key in ("`result.path`", "`content_digest`", "`output_bytes`", "`warning`"):
        assert key in text, key


# ---- A5-2 + A5-4: the review is two commands everywhere -------------------------------------------------------------------


def test_the_skill_and_how_to_use_describe_the_review_through_prepare_and_submit() -> None:
    skill = _flat(SKILL)
    assert "`prepare --stage tc-reviewer:canonical" in skill and "`submit --stage tc-reviewer:canonical`" in skill
    for old in ("session-start", "review-requested", "complete-review"):
        assert old not in skill, old
    how = _flat(ROOT / "HOW-TO-USE.md")
    assert "девяти команд" not in how and "deprecated" not in how and "v0.1" not in how
    assert "`prepare --stage tc-reviewer:canonical`" in how and "`submit --dry-run`" in how


# ---- O-13 / A5-11: the answer without indentation; who sets the digest fields ----------------------------------------------


def test_the_generator_and_the_sample_ask_for_json_without_indentation() -> None:
    phrase = "JSON without indentation"
    assert phrase in _flat(GENERATOR) or "JSON in one line" in _flat(GENERATOR)
    sample = _flat(SAMPLE)
    assert phrase in sample
    assert "not one line of hundreds of kilobytes" not in sample  # read as «indent it»
    assert "retry_prompt" in _flat(SKILL)


def test_the_generator_skill_and_the_sample_say_the_same_about_the_digest_fields() -> None:
    generator = _flat(GENERATOR)
    assert "the code puts its `digest` and plan/header/context digests" not in generator
    assert "The code puts the mechanics (digest fields, `context_receipt`," in generator and "do not write it" in generator  # since V6 the code puts them; the model writes none
    sample = _flat(SAMPLE)
    assert "The code puts itself (do not write)" in sample and "`context_receipt`, the digest fields" in sample  # the sample says the same: not written by the model
    assert "can be omitted: model-response puts" not in sample


def test_the_fragment_without_the_four_digest_fields_passes_validate_fragment_and_model_response_fills_them() -> None:

    fragment, plan, header, context = _synthetic()
    digests = ("plan_digest", "header_digest", "context_receipt_digest", "digest")
    schema = json.loads((ROOT / "schemas" / "candidate-fragment.schema.json").read_text(encoding="utf-8"))
    assert set(digests) <= set(schema["required"])  # the schema asks for them, the code puts them: the sample says «can be omitted»
    bare = {key: value for key, value in copy.deepcopy(fragment).items() if key not in digests}
    assert validate_fragment(bare, plan, header, context) is None
    filled = fill_fragment_bindings(copy.deepcopy(bare), plan)
    assert {key: filled[key] for key in digests} == {key: fragment[key] for key in digests}


# ---- O-17: one step-inputs per batch, a dry run only on doubt ------------------------------------------------------------


def test_the_skill_asks_for_one_step_size_call_per_batch_and_names_the_key_of_each_command() -> None:
    text = _flat(SKILL)
    assert "one size call per batch" in text
    assert "`files_summary`" in text and "input_files_summary" not in text  # V0: one key for both commands
    assert "`list_path`" in text and "`step_size`" in text  # V5-B1: the list is in `read` of prepare, no command of its own
    assert "`--dry-run` — checks only" in text
    assert "both" not in text.split("one size call per batch", 1)[1][:200]  # not «step-inputs and step_size»


def test_the_key_names_of_the_two_size_commands_are_those_the_skill_gives() -> None:

    source = inspect.getsource(step_size)
    assert '"files_summary"' in source and "files_summary=" in source and "input_files_summary" not in source


# ---- the size ----------------------------------------------------------------------------------------------------------


def test_the_generator_role_is_not_over_its_base() -> None:
    role = ROOT / "skills" / "tc-generator"
    total = (role / "SKILL.md").stat().st_size + sum(path.stat().st_size for path in (role / "references").glob("*.md"))
    assert total <= GENERATOR_ROLE_BYTES_LIMIT, total


def test_the_skill_puts_the_report_before_the_next_run_after_a_finish() -> None:
    phrase = _flat(SKILL).split("After `finish` with `next_run`", 1)[1].split(" as is", 1)[0]
    assert "`report`" in phrase and phrase.index("`report`") < phrase.index("`next_run.command`")
