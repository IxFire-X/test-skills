"""Records of a run forged by a test: written again under a valid seal, or published the way an older version of the code did.
What the package gives no public name is known here and nowhere else.  The journal itself is forged by ``tests/journal_helpers.py``."""
from __future__ import annotations

import contextlib
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest

from tools import pilot_state

PublicationUnknown = pilot_state._PublicationUnknown  # a publication nobody can tell the end of: a test raises it and catches it


def resealed(record: Mapping[str, Any], **changes: Any) -> dict[str, Any]:
    """``record`` with ``changes`` under a valid seal again (its old digest is dropped)."""
    return pilot_state.sealed({**{key: value for key, value in record.items() if key != "digest"}, **changes})


def write_sealed(path: Path, record: Mapping[str, Any], **changes: Any) -> dict[str, Any]:
    """``resealed(record, **changes)`` written over ``path`` in the canonical bytes of a run; returns what was written."""
    forged = resealed(record, **changes)
    Path(path).write_bytes(pilot_state.canonical_bytes(forged))
    return forged


def disposition_policy(patcher: pytest.MonkeyPatch, policy: str = "cleanup") -> None:
    """Every run reads as scanned with ``--disposition-policy <policy>``."""
    patcher.setattr(pilot_state, "_disposition_policy_at", lambda *_args: policy)


@contextlib.contextmanager
def generator_requests_before_dg() -> Iterator[None]:
    """FaT-DG: fixtures whose generator fragments carry no real plan publish their requests as runs did before
    FaT-DG — no published plan/header, so the request checks no inputs and the answer is checked only for coverage."""
    with pytest.MonkeyPatch.context() as old:
        old.setattr(pilot_state, "_expected_model_inputs", lambda *_args: None)
        yield
