"""``status`` compares an open attempt with its baseline without running the content scanner again over the bytes it passed at ``scan``
(v0.9 B1).  The baseline names the scanner that froze it (``scanner_digest``); only then, and only for a file of the module's walk whose
path is an input of the baseline and whose bytes still have the frozen digest, are the rules of the content skipped — every new, changed
or moved file, every file the scan left out and every baseline of another scanner is judged whole.  The rules of the name and the place
always run; ``scan`` and ``materialize``/``ingest`` judge every byte."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from tools.digests import digest_bytes

_SCANNER_MODULES = ("project_inventory.py", "scan_rules.py", "secret_rules.py")  # the rules that decide whether a file holds a secret are theirs


def scanner_digest() -> str:
    """SHA-256 of the modules of this package whose rules judge the content of a file, each with its name and length."""
    parts = []
    for name in _SCANNER_MODULES:
        data = (Path(__file__).resolve().parent / name).read_bytes()
        parts.append(f"{name} {len(data)}\n".encode("ascii") + data)
    return digest_bytes(b"".join(parts))


def passed_inputs(baseline: Mapping[str, Any]) -> list[Mapping[str, Any]] | None:
    """The inputs of ``baseline`` when this very scanner froze it — the bytes it passed; None: nothing of it is taken as passed."""
    return baseline["inputs"] if baseline.get("scanner_digest") == scanner_digest() else None
