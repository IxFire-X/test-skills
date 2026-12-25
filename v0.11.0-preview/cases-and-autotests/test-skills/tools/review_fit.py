"""B33: the size of a review is known only after its open, when the cases are written — a set over the window then has no review and no CSV.  The view the
reviewer reads is built from the candidate the completing answer assembles, so a dry run of that answer says it before the answer is written.  Never a
refusal — an entry of ``quality``; the limit and the stop of the review are as they are."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from tools import review_view, step_size
from tools.batch_assembly import WINDOW_SHARE  # the share of the window the stop of the review keeps to
from tools.design_hints import size_entry
from tools.run_store import project_of

STAGE, ROLE = "tc-reviewer:canonical", "tc-reviewer"
# ``prepare`` adds to the view one more input of about 1 KB, the control errors of the review and, for a set with groups, the 0.5 KB of the role on them: the estimate
# is taken a little above, so a set at the boundary is named too
MARGIN_SHARE, MARGIN_BYTES = 200, 2048


def window_note(root: Path, state: Mapping[str, Any], attempt_id: str, document: Mapping[str, Any]) -> dict[str, Any] | None:
    """The entry of ``quality`` where the review of *document* is over the window the run froze; None where it fits, the window is 0 or the view
    cannot be built (a hint, never a stop)."""
    project = project_of(root)
    limits, _note = step_size.run_limits(project, root, state, attempt_id)
    window = step_size.step_window(project, limits)
    if not window:
        return None
    try:
        view = len(review_view.candidate_view(root, state, document))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    role = step_size.measure(project, [], ROLE, modes=step_size.step_modes(root, STAGE, attempt_id, state), limits=limits)["role_bytes"]
    step = view + view // MARGIN_SHARE + MARGIN_BYTES + role
    if step_size.window_refusal(project, limits, ROLE, step, role) is None:
        return None
    return size_entry(step + step_size.REVIEW_ANSWER_BYTES[ROLE], int(window * WINDOW_SHARE))
