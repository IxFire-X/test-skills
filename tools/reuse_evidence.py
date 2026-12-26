"""A review that read files of the project (its evidence) may be reused when the new run holds those very files: the check, apart from ``model_inputs``.

``said`` is the refusal text of ``model_inputs._cases_refusal`` for a source whose review asked for files, or None when every file the review
was given is in the frozen inventory of the new run with the fingerprint it had (``content_digest``; none — not the same).  The receipts it read are
put on ``source["evidence_receipts"]``: the request of the reused review names them, so the new run tells what the review read without the source.
In a carry the documents of the task its receipt of blocks names (``source["aside"]``) are not compared: the carry proves their blocks.
A receipt of the source that does not read is the source invalid (``ReuseSourceInvalid``), as any other file of the source."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence

REFUSED = "ревью источника запрашивало файлы (evidence) — такой набор не берётся"


def said(project: Path, root: Path, state: Mapping[str, Any], attempt_id: str, source: dict[str, Any], events: Sequence[Mapping[str, Any]]) -> str | None:
    from tools.model_records import ReuseSourceInvalid  # at the call: ``model_inputs`` imports this module, and the journal imports it
    from tools.model_records import read_context_selection
    from tools.run_journal import frozen_baseline, frozen_inventory  # the owner, taken where it is read

    receipts = [str(event["provided_digest"]) for event in events if event.get("event_type") == "EVIDENCE_PROVIDED"]
    if not receipts:  # files were asked for and none given: nothing to compare
        return REFUSED
    aside = source.get("aside", ())  # the documents of the task a carry proves by the receipt of the blocks: its files are read, not compared
    attempt = next(row for row in state["attempts"] if row["attempt_id"] == attempt_id)
    here = {str(row["project_path"]): row.get("content_digest") for row in frozen_inventory(project, root, str(frozen_baseline(root, attempt)["inventory_digest"]))["files"]}
    for digest in receipts:
        try:
            files = read_context_selection(source["root"], str(source["attempt"]["attempt_id"]), digest, live=False)["files"]
        except (ValueError, OSError, KeyError, TypeError) as error:
            raise ReuseSourceInvalid(f"REUSE_SOURCE_INVALID: context-selections (evidence) прогона {source['run_id']}: {str(error)[:200]}") from error
        for row in files:
            if row["project_path"] not in aside and (not row.get("content_digest") or here.get(str(row["project_path"])) != row["content_digest"]):
                return f"ревью источника читало файл «{row['project_path']}», а в новом прогоне его нет или он иной — такой набор не берётся"
    source["evidence_receipts"] = receipts
    return None
