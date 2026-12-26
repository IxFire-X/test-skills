"""The one seam between the core and the code that builds, runs tests and contacts the stand.

Everything that starts a build or a test process, or opens a connection to the stand, lives in the four ``tools/exec_*.py``
files; the core never imports them.  The profile of a delivery is the presence of those files — a file cannot be "enabled"
without copying the code — so a delivery without them is cases-only, and ``local-pilot-v1`` is not offered by it.

The modules of mode B (generation and run of automated tests) are the same kind of thing: a delivery of cases does not carry
them, and the core reaches one only through ``load_mode_b`` — the module, or ``ModeBMissing`` with a code and a fix.

The owners of the kinds of receipts (``RECEIPT_OWNERS``) are in every delivery; they are loaded here because the journal, which asks
them, stands below them and imports none of them.

This module is the only place that loads a module by name (``find_spec`` and ``import_module``), and only ``tools.<name>`` for
a name in a closed list (``EXEC_MODULES``, ``MODE_B_MODULES``, ``RECEIPT_OWNERS``).
"""

from __future__ import annotations

import importlib
import importlib.util
from types import ModuleType
from typing import Any

from tools.names import PROFILE_CASES_ONLY, PROFILE_LOCAL_PILOT

EXEC_MODULES = ("exec_commands", "exec_runner")
MODE_B_MODULES = ("run_tests", "generated_delta", "automation_validation", "execution_adapters", "autotest_hints", "trace_check",
                  "build_trace_document", "quarantine", "code_slices", "automation_text", "execution_journal", "automation_acceptance", "autotest_guard", "repair_circle", "repair_shown", "failure_triage", "defect_source")
# the modules above the journal that check a kind of receipt (their ``RECEIPT_CHECKS``), in the order they are asked
RECEIPT_OWNERS = ("effective_canonical", "run_closure", "model_inputs", "carry")
LOCAL_PILOT = PROFILE_LOCAL_PILOT
CASES_ONLY = PROFILE_CASES_ONLY
NOT_OFFERED = "в этой поставке нет файлов исполнения (tools/exec_*.py): режим «Кейсы и автотесты» она не предлагает"


class ModeBMissing(RuntimeError):
    """A module of mode B was asked for in a delivery that does not carry it."""

    code = "MODE_B_NOT_IN_PACKAGE"


def _present(name: str) -> bool:
    try:
        return importlib.util.find_spec("tools." + name) is not None
    except (ImportError, ValueError):
        return False


def execution_available() -> bool:
    """Whether the package has all of its execution files."""
    return all(_present(name) for name in EXEC_MODULES)


def default_profile() -> str:
    """The profile a delivery runs by default: what its files can do."""
    return LOCAL_PILOT if execution_available() else CASES_ONLY


def resolve_profile(requested: str | None) -> tuple[str, str | None]:
    """The profile a request runs by: no profile is what the delivery can do (``default_profile``); ``local-pilot-v1`` asked of a
    delivery without its execution files is refused — ``(cases-only-v1, the reason)``; any other profile is taken as asked."""
    if requested is None:
        return default_profile(), None
    if requested == LOCAL_PILOT and not execution_available():
        return CASES_ONLY, NOT_OFFERED
    return requested, None


def mode_b_available() -> bool:
    """Whether the package has all the modules of mode B."""
    return all(_present(name) for name in MODE_B_MODULES)


def _load_closed(name: str, allowed: tuple[str, ...], what: str) -> ModuleType | None:
    if name not in allowed:
        raise ValueError(f"not {what}: {name!r}")
    if not _present(name):
        return None
    return importlib.import_module("tools." + name)


def load(name: str) -> ModuleType | None:
    """The execution module ``name`` (one of ``EXEC_MODULES``), or None when this delivery does not have the file."""
    return _load_closed(name, EXEC_MODULES, "an execution module")


def load_mode_b(name: str) -> ModuleType:
    """The module ``name`` of mode B (one of ``MODE_B_MODULES``); ``ModeBMissing`` when this delivery does not have the file."""
    module = _load_closed(name, MODE_B_MODULES, "a module of mode B")
    if module is None:
        raise ModeBMissing(f"в этой поставке нет модуля автотестов tools/{name}.py")
    return module


def from_mode_b(name: str, *attributes: str) -> tuple[Any, ...]:
    """What ``from tools.<name> import a, b`` would give, for a module of mode B: ``a, b = from_mode_b("<name>", "a", "b")``."""
    module = load_mode_b(name)
    return tuple(getattr(module, attribute) for attribute in attributes)


def receipt_owners() -> tuple[ModuleType, ...]:
    """The modules of ``RECEIPT_OWNERS``, loaded at the call: a name that is no module is an ``ImportError``, never a receipt called bad."""
    return tuple(importlib.import_module("tools." + name) for name in RECEIPT_OWNERS)


def acceptance_rows(moment: str, root: Any, stage: str, value: Any, *, fresh: bool = True) -> list[dict[str, Any]]:
    """The rows of the table of acceptance (``tools.automation_acceptance``) of an answer of the automation at a moment of its flow; *fresh* False: a recorded answer."""
    return load_mode_b("automation_acceptance").rows(moment, root, stage, value, fresh=fresh)
