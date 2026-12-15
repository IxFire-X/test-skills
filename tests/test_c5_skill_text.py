"""C5, the lines of the skill of the controller: the folder of a run is evidence, and the advice of a new session is the sentence of the package, not a sum of the agent."""
from __future__ import annotations

from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills" / "orchestrate" / "SKILL.md"


def _text() -> str:
    return SKILL.read_text(encoding="utf-8")


def test_run_folder_is_evidence() -> None:
    text = _text()
    assert "You may write only to `<project>/.pilot-runs/`, `.skillsrc` and `<run>/published`." not in text
    assert ("You write only answers at the path of `answer_slot` (in `<run>/incoming/`), other files only at paths the package names (`<run>/tmp/`, "
            "`<project>/.pilot-runs/init/`), and `.skillsrc`. `<project>/.pilot-runs/<run_id>/` is evidence: never edit, move, rename or delete anything in it by hand "
            "or by script — the package writes it. A file there blocks you — tell the human, do not fix it. Only the human's request for a rollback "
            "(`rollback` above) deletes the folder of a run.") in text


def test_the_advice_of_a_new_session_is_passed_not_summed() -> None:
    text = _text()
    assert "The sum of `budget.bytes`" not in text and "more than 250 000" not in text
    assert ("If the answer has `session_advice`, pass it to the human word for word before your next model step; do not sum `budget.bytes` yourself. "
            "In the new session first run `python -m tools.run_pipeline status") in text
    assert ("Pass `--invocation-id` — the label of your session — on every `prepare` (not with `--reuse-from` and not for a review in the same session): "
            "the package counts the size of a session by it; no label — no advice.") in text
