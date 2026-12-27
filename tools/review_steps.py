"""The steps of the review that write (``prepare``, ``submit`` and ``finish`` call them): the review opened, its answer taken and the accepted set chosen and published
with everything that goes beside it, the rework closed, a review given up.

Not here: how a review is judged — the session, the binding of the package, the decision, the rounds of the rework and the files of a set — it is in
``orchestrate_test_case_revision``, below this module."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any, Mapping, Sequence

from tools.canonical_document import CanonicalDocumentError, canonical_bytes, document_sha256, require_valid_canonical_document
from tools.collection_file import collection
from tools.names import VERDICT_REJECTED, new_session
from tools.orchestrate_test_case_revision import (
    abort_reviewer_session, answer_outcome, blocking_notes as _blocking_notes, complete_reviewer_session, diagnosis as _diag, frozen as _freeze,
    generator_label as _generator_label, journal_assembly, journal_evidence_receipts, journal_review_artifact, open_reviewer_session, OrchestrationError,
    OrchestrationResult, plain as _plain, PROFILE as _PROFILE, PROFILES as _PROFILES, publish_command, published_dir, receipt_copy as _receipt_copy,
    receipt_rows as _receipt_rows, receipt_value as _receipt_value, reject_share, review_decision, review_inputs, review_package, REVIEW_STAGE, reviewer_session_start,
    ReviewRefused, rework_independent, rework_label, rework_round_data, rework_rounds, rework_state, run_imported as _run_imported, run_mode_b as _mode_b,
    run_setting as _run_setting, safe_rows as _safe, select_output, stays_in_zephyr, validate_reviewer_session, write_status_files,
)
from tools.publish_test_case_bundle import Receipt, partial_context, planned_receipt, publish_bundle, rejected_cases, verify_bundle
from tools.revision_selection import REWORK_REVIEW_STAGE, REWORK_STAGE, candidate_rows, review_outcome, rework_final, rework_review_view_path
from tools.run_journal import closure_cached as _closure_cached


def _validate_profile(profile: str) -> None:
    if profile not in _PROFILES:
        raise OrchestrationError("ORCHESTRATION_INPUT", [_diag("/csv_profile", "ORCHESTRATION_PROFILE")])


def open_rework_review(run_root: Path, attempt_id: str, *, model_id: str | None, invocation_id: str | None, fresh_context: bool | None) -> dict[str, Any]:
    """``prepare --stage tc-reviewer:rework-1``: the label is the host's and carries its statement, there being no stored boundary: ``--fresh-context yes`` names a session
    other than the generator's of the rework; ``no`` is that same session (a label of its own with ``no`` is refused, no label is the generator's label); the same
    label is SELF, refused where the run does not admit it.  The review of the answer is requested here; the request of the model follows (``prepare``)."""
    from tools.review_ledger import IndependenceUnverified, self_review_accepted
    from tools.run_journal import request_review  # the owner, taken where it is read
    from tools.stages import slot

    with _closure_ctx():
        _require_open_attempt(run_root, attempt_id)
        data = rework_round_data(run_root, attempt_id, need_answer=True)
        generator = rework_label(run_root, attempt_id, REWORK_STAGE)
        mismatch = ("REVIEW_FRESH_CONTEXT_MISMATCH", "--fresh-context no говорит «та же сессия, что у генератора доработки», а --invocation-id называет другую; "
                    f"fix: либо --fresh-context yes --invocation-id <метка новой сессии>, либо --fresh-context no без метки (метка генератора доработки — {generator})")
        if fresh_context is False and invocation_id not in (None, generator):  # said before the rule of the run about a statement of «no»: the label is the host's own word
            raise ReviewRefused(*mismatch)
        fresh = _resolve_fresh_context(run_root, fresh_context)
        if fresh and invocation_id is None:
            raise ReviewRefused("REVIEW_INVOCATION_REQUIRED", "--fresh-context yes без --invocation-id: независимость заявляет хост, назвав сессию ревьюера; "
                                "fix: --invocation-id <метка сессии ревьюера> (не метка генератора доработки) или --fresh-context no, если ревью в той же сессии")
        if not fresh and invocation_id not in (None, generator):
            raise ReviewRefused(*mismatch)
        label = invocation_id or generator
        if label == generator and not self_review_accepted(Path(run_root)):
            raise IndependenceUnverified("INDEPENDENCE_UNVERIFIED: метка ревьюера та же, что у генератора доработки, а прогон не принял SELF; fix: ревью доработки — отдельной "
                                         "сессией: --fresh-context yes --invocation-id <метка новой сессии>; только если человек согласен на ревью в той же сессии, повтори prepare с --fresh-context no --accept-self-review")
        prior = rework_label(run_root, attempt_id, REWORK_REVIEW_STAGE)
        if prior is not None and prior != label:
            raise ReviewRefused("REVIEW_ALREADY_OPEN", f"ревью доработки уже открыто с ревьюером {prior}; второй сессии нет; fix: повтори prepare с тем же --invocation-id")
        request_review(Path(run_root), attempt_id, REWORK_REVIEW_STAGE, data["answer_digest"])
        view = rework_review_view_path(Path(run_root), data["answer_digest"])
        where = f"вид доработанных кейсов {view}, проверь только их (названное замечанием должно быть исправлено) и запиши ответ в {slot(Path(run_root), REWORK_REVIEW_STAGE)}"
        return {"reviewer_view": str(view), "label": label,
                "for_human": (f"Ревью доработки в этой же сессии (SELF; результат не называется независимым): прочти {where}. Затем `submit` этой стадии." if label == generator else
                              f"Ревью доработки в новой сессии: открой её (/clear или новое окно), в ней — {new_session(f'Проведи ревью доработки прогона {Path(run_root).name}')}: она прочтёт {where}. "
                              "Вернись в рабочую сессию — `submit` этой стадии.")}


def _write_collection(run_root: Path, receipt: Receipt, document: Mapping[str, Any]) -> None:
    """The collection of the requests of the accepted set beside its CSV; the report says what became of it (``collection_file``)."""
    collection(Path(run_root).parent.parent, Path(run_root), Path(receipt.csv_path).parent, document, receipt.setup_shown)


def _carry_choice(run_root: Path, attempt_id: str) -> None:
    """The choice of cases of the run whose cases this one took (``case_selection.carry_over``)."""
    from tools.case_selection import carry_over  # above this module: up the layers only inside a function

    carry_over(Path(run_root), attempt_id)


def _write_new_only(run_root: Path, attempt_id: str, effective: Mapping[str, Any], profile: str, naming: tuple[str, str] | None, setup_shown: bool = False) -> dict[str, str]:
    """The second CSV of a repeat that carries: what was written anew, beside the CSV of the set (``carry.write_new_only_bound``); nothing for a run that carries nothing.  The digest of its bytes,
    as the key ``new_only_sha256`` the bundle receipt of the effective set takes where there is a second file (``{}`` where there is none)."""
    from tools.carry import write_new_only_bound  # the carry is above this module: up the layers only inside a function

    written = write_new_only_bound(Path(run_root), attempt_id, effective, profile, naming, setup_shown)
    return {} if written is None else {"new_only_sha256": written[1]}


def _closure_ctx():
    from contextlib import ExitStack

    from tools.run_journal import closure_cache
    from tools.project_inventory import inventory_cache

    stack = ExitStack()
    stack.enter_context(closure_cache())
    stack.enter_context(inventory_cache())
    return stack


def _publish_final(run_root: Path, attempt_id: str, data: Mapping[str, Any], final: Mapping[str, Any] | None) -> list[str]:
    """The set of the rework's end, once: ``final`` is ``rework_final`` of the answer and its review, or ``None`` for the rework nobody reviewed (r2, the rejected cases as r1 had
    them).  Every case came back: the set alone (r3), no file of the rejected; else the set, ``REJECTED-CASES`` and the effective canonical."""
    from tools.effective_canonical import publish_effective_canonical
    from tools.review_ledger import read_reviewer_session_ledger  # the owner, taken where it is read

    ledger = read_reviewer_session_ledger(Path(run_root), attempt_id)
    candidate, outcome, published = data["candidate"], data["outcome"], published_dir(run_root)
    effective = final["effective"] if final else outcome["effective"]
    mode_b = _mode_b(run_root, attempt_id)
    profile, naming, setup_shown = _run_setting(run_root, candidate, published, (ledger.get("package_binding") or {}).get("candidate_receipt_digest"), mode_b, attempt_id)  # the set the review was opened for, not the one of today
    partial = None if final and final["kind"] == "ALL" else partial_context(candidate, outcome, {"state": "reviewed", "final": final} if final else {"state": rework_state(run_root, attempt_id)},
                                                                              _run_imported(run_root, attempt_id), setup_shown)
    built = {"partial": partial, "mode_b": mode_b, "naming": naming, "setup_shown": setup_shown, "stays": stays_in_zephyr(run_root, attempt_id, setup_shown)}
    receipt = publish_bundle(effective, published, profile, **built)
    if verify_bundle(effective, published, profile, **built) != receipt:
        raise OrchestrationError("ORCHESTRATION_RECEIPT", [_diag("/receipt", "ORCHESTRATION_VERIFY_RECEIPT")])
    files = []
    if partial is not None:
        shown, extras, intro = rejected_cases(candidate, partial, Path(run_root).name)
        files = write_status_files(run_root, shown, published, profile, "REJECTED-CASES", extras=extras, intro=intro, mode_b=mode_b, setup_shown=setup_shown)
    second = _write_new_only(run_root, attempt_id, effective, profile, naming, setup_shown)
    publish_effective_canonical(Path(run_root), attempt_id, effective, {**_receipt_value(receipt), **(second or {})}, str(ledger["digest"]))
    _write_collection(run_root, receipt, effective)
    _carry_choice(run_root, attempt_id)
    return files


def close_pending_rework(run_root: Path, attempt_id: str) -> list[str]:
    """``finish`` of a run whose first review sent cases back and whose rework did not come to the end (not asked, refused twice, answered, nobody reviewed it): the set is r2,
    the rejected cases are in ``REJECTED-CASES`` as r1 had them with the reviewer's words — a rework nobody reviewed is not shown — and the effective canonical is published, once.
    Where the second round has its answer the set is what ``rework_final`` makes of it.  Nothing happens for a run that is not waiting for the rework (or already published)."""
    from tools.accepted_set import read_effective_canonical_if_present
    from tools.model_records import rework_round_if_present  # the owner, taken where it is read

    if rework_round_if_present(Path(run_root), attempt_id) is None or read_effective_canonical_if_present(Path(run_root), attempt_id) is not None:
        return []
    data = rework_round_data(run_root, attempt_id)
    return _publish_final(run_root, attempt_id, data, None if data["report2"] is None else rework_final(data["candidate"], data["outcome"], data["answer"], data["report2"]))


def select_rework_review(run_root: Path, attempt_id: str, *, review: Mapping[str, Any] | None = None, dry_run: bool = False) -> dict[str, Any]:
    """``submit``'s end of the second round: the set ``rework_final`` makes of the answer of the rework and its review (``review``: the answer of a dry run, not recorded yet),
    published once; what the agent is told of it.  The same call again finishes what a refusal left."""
    from tools.accepted_set import read_effective_canonical_if_present

    with _closure_ctx():
        _require_open_attempt(run_root, attempt_id)
        data = rework_round_data(run_root, attempt_id, need_answer=True)
        report = _plain(review)["artifacts"]["validation_report"] if review is not None else data["report2"]
        final = rework_final(data["candidate"], data["outcome"], data["answer"], report)
        told = {"outcome": "ACCEPTED_WHOLE" if final["kind"] == "ALL" else "PARTIAL",
                "rework": {"accepted": len(final["accepted_after"]), "not_accepted": len(final["rejected"]) + len(final["with_group"]), "ignored": final["ignored"]},
                "independence": "verified" if rework_independent(run_root, attempt_id) else "independence_unverified"}
        if dry_run:
            return {**told, "would_publish": {"revision": final["effective"]["revision"], "cases": len(final["effective"]["test_cases"])}}
        if read_effective_canonical_if_present(Path(run_root), attempt_id) is None:
            _publish_final(run_root, attempt_id, data, final)
        published = published_dir(run_root)
        return {**told, "files": sorted(path.name for path in published.iterdir()) if published.is_dir() else []}


def abort_rework(run_root: Path, attempt_id: str, reason: str, dry_run: bool) -> dict[str, Any]:
    """``submit --stage tc-generator:rework-1 --abort``: the agent gives the rework up; the set is published as for a rework nobody finished («Доработка не завершена.»), the attempt stays
    open and ``status`` names what follows a partial acceptance.  Not after the answer of the rework is recorded: the second round (or its ``--abort``) follows."""
    if reason != "REWORK_UNUSABLE":
        raise ValueError(f"REVIEWER_ABORT_REASON_INVALID: {reason}; fix: --abort REWORK_UNUSABLE (доработку не удалось сделать)")
    _require_open_attempt(run_root, attempt_id)
    data = rework_round_data(run_root, attempt_id)
    if data["answer"] is not None:
        raise ValueError("REWORK_ANSWERED: the answer of the rework is recorded; fix: дальше второй круг — prepare tc-reviewer:rework-1 (или submit --abort у него)")
    if not dry_run:
        close_pending_rework(run_root, attempt_id)
    return {"outcome": "ABORTED", "rework": {"accepted": 0, "not_accepted": len(data["outcome"]["rejected"]) + len(data["outcome"]["with_group"]), "ignored": 0}}


def abort_rework_review(run_root: Path, attempt_id: str, reason: str, dry_run: bool) -> dict[str, Any]:
    """``submit --abort`` of the second round: no verdict is coming; the set closes as for a rework nobody finished («Доработка не завершена.»); ``finish`` follows."""
    if reason not in ("REVIEW_CONTEXT_LIMIT", "REVIEW_UNUSABLE"):
        raise ValueError(f"REVIEWER_ABORT_REASON_INVALID: {reason}; fix: --abort REVIEW_CONTEXT_LIMIT или REVIEW_UNUSABLE")
    _require_open_attempt(run_root, attempt_id)
    data = rework_round_data(run_root, attempt_id, need_answer=True)
    if data["report2"] is not None:
        raise ValueError("REVIEW_CLOSED: the review of the rework has its answer; fix: submit без --abort довершает итог")
    if not dry_run:
        close_pending_rework(run_root, attempt_id)
    return {"outcome": "ABORTED", "independence": "independence_unverified",
            "rework": {"accepted": 0, "not_accepted": len(data["outcome"]["rejected"]) + len(data["outcome"]["with_group"]), "ignored": 0}}


@_closure_cached
def orchestrate_revision(candidate: Mapping[str, Any], candidate_receipt: Receipt, package_binding: Mapping[str, Any], reviewer_session: Mapping[str, Any], review_artifact: Mapping[str, Any] | None, output_dir: str | os.PathLike[str], csv_profile: str = _PROFILE, *, run_root: Path, attempt_id: str, reviewer_evidence_receipts: Sequence[Mapping[str, Any]] = (), publisher=publish_bundle, verifier=verify_bundle, dry_run: bool = False) -> OrchestrationResult:
    """Select the published r1 and publish reviewer-produced r2 only when needed.

    ``dry_run`` runs every check of the decision and of the session and publishes nothing — no ledger, no r2 bundle, no
    effective canonical; the result is the selection the real call would make (receipts of what is not published are None)."""
    _validate_profile(csv_profile)
    candidate_value, review_value = _plain(candidate), None if review_artifact is None else _plain(review_artifact)
    try:
        require_valid_canonical_document(candidate_value)
    except CanonicalDocumentError as error:
        raise OrchestrationError("ORCHESTRATION_INPUT", _safe(error.diagnostics, "ORCHESTRATION_CANDIDATE")) from None
    if candidate_rows(candidate_value):
        raise OrchestrationError("ORCHESTRATION_INPUT", [_diag("/revision", "CANDIDATE_REVISION")])
    rows = _receipt_rows(candidate_receipt, candidate_value, output_dir, csv_profile)
    built = {} if rows else {"mode_b": candidate_receipt.mode_b, "naming": candidate_receipt.naming, "setup_shown": candidate_receipt.setup_shown,  # how the files of this run are built
                             "stays": stays_in_zephyr(run_root, attempt_id, candidate_receipt.setup_shown)}
    if rows or planned_receipt(_plain(candidate_value), output_dir, csv_profile, **built) != candidate_receipt:  # no file before the verdict
        raise OrchestrationError("ORCHESTRATION_RECEIPT", rows or [_diag("/receipt", "ORCHESTRATION_VERIFY_RECEIPT")])
    candidate_receipt = _receipt_copy(candidate_receipt)
    if review_value is None:
        facts = validate_reviewer_session(reviewer_session, package_binding, None, run_root=run_root, attempt_id=attempt_id, evidence_receipts=reviewer_evidence_receipts)
        if facts.get("attempt_state") == "WAITING_FOR_MODEL":
            return OrchestrationResult(_freeze(candidate_value), candidate_receipt, "UNREVIEWED", None, None, None, None, "WAITING_FOR_MODEL", _freeze(facts), ())
        if facts.get("completion") == "PARTIAL":  # closed without a verdict: ``finish`` leaves the UNREVIEWED file
            return OrchestrationResult(_freeze(candidate_value), candidate_receipt, "UNREVIEWED", None, None, None, None, str(facts.get("reason_code", "REWORK")), _freeze(facts), ())
        raise OrchestrationError("ORCHESTRATION_INPUT", [_diag("/review_artifact", "REVIEWER_PROTOCOL")], candidate_receipt)
    # every deterministic check of the decision before validate_reviewer_session publishes the COMPLETED ledger
    from tools.review_canaries import verify as _verify_canaries

    canaries, share = _verify_canaries(run_root, attempt_id), reject_share(run_root, attempt_id)
    successor, effective = review_decision(candidate_value, review_value, imported=_run_imported(run_root, attempt_id), candidate_receipt=candidate_receipt,
                                           canaries=canaries, share=share)
    report = review_value["artifacts"]["validation_report"]
    verdict = report["verdict"]
    second = effective is not None and _plain(effective)["revision"] > 1  # AUTO_FIX or a subtraction: a second bundle beside the candidate's
    # a subtraction: its files say so, number the cases as the reviewer read them and say which requirements are left without a case
    extra = {"partial": partial_context(candidate_value, review_outcome(candidate_value, _plain(report), canaries or (), share), None, _run_imported(run_root, attempt_id), candidate_receipt.setup_shown)} if second and verdict == "ТРЕБУЕТ ДОРАБОТКИ" else {}
    facts = validate_reviewer_session(
        reviewer_session, package_binding, review_value,
        run_root=run_root, attempt_id=attempt_id,
        evidence_receipts=reviewer_evidence_receipts,
        effective_canonical=effective is not None, dry_run=dry_run,
    )
    if not facts["acceptance_eligible"]:
        raise OrchestrationError("ORCHESTRATION_SELECTION", [_diag("/reviewer_session", "INDEPENDENCE_UNVERIFIED")], candidate_receipt)
    if second and verdict == "ТРЕБУЕТ ДОРАБОТКИ" and rework_rounds(run_root, attempt_id) == 1:  # the rejected cases go back once: the set is published when the rework is over
        if not dry_run:
            from tools.model_inputs import publish_rework_round

            publish_rework_round(Path(run_root), attempt_id, document_sha256(candidate_value), "sha256:" + hashlib.sha256(canonical_bytes(report)).hexdigest())
        return OrchestrationResult(_freeze(candidate_value), candidate_receipt, "UNREVIEWED", None, None, None, None, "REWORK_PENDING",
                                   _freeze({"reviewer_session_digest": facts["reviewer_session_digest"]}), ())
    successor_receipt = None
    if effective is not None and not dry_run:  # the accepted set — the files of the bundle, the import CSV among them — is written now
        try:
            published_set = publisher(_plain(effective), output_dir, csv_profile, **extra, **built)
        except Exception:
            raise OrchestrationError("ORCHESTRATION_PUBLICATION", [_diag("", "ORCHESTRATION_PUBLICATION")], candidate_receipt) from None
        if second:
            successor_receipt = _receipt_copy(published_set) if type(published_set) is Receipt else None
        rows = _receipt_rows(published_set, effective, output_dir, csv_profile)
        if rows:
            raise OrchestrationError("ORCHESTRATION_RECEIPT", rows, candidate_receipt, successor_receipt) from None
        if extra:  # the cases taken out, whole, with what the reviewer said of them — never a CSV
            shown, extras, intro = rejected_cases(candidate_value, extra["partial"], Path(run_root).name)
            write_status_files(run_root, shown, output_dir, csv_profile, "REJECTED-CASES", extras=extras, intro=intro, mode_b=candidate_receipt.mode_b, setup_shown=candidate_receipt.setup_shown)
    if effective is None:
        if not dry_run:  # the rejected set with the blocking findings beside it — what the person has after a rejection
            write_status_files(run_root, candidate_value, output_dir, csv_profile, VERDICT_REJECTED, _blocking_notes(report, run_root, attempt_id, candidate_value, candidate_receipt.setup_shown), mode_b=candidate_receipt.mode_b, setup_shown=candidate_receipt.setup_shown)
        rework_facts = {"attempt_state": "TERMINAL", "completion": "PARTIAL", "verification": "NOT_APPLICABLE", "coverage": None, "reason_code": "REWORK", "accepted": False, "reviewer_session_digest": facts["reviewer_session_digest"]}
        return OrchestrationResult(_freeze(candidate_value), candidate_receipt, "UNREVIEWED", None, None, None, None, "REWORK", _freeze(rework_facts), ())
    if dry_run and second:  # the successor is not published: its bundle is checked when it is
        return OrchestrationResult(_freeze(candidate_value), candidate_receipt, "UNREVIEWED", None if successor is None else _freeze(successor), None, _freeze(effective), None, "EFFECTIVE_SELECTED", _freeze({"reviewer_session_digest": facts["reviewer_session_digest"]}), ())
    try:
        verified = (planned_receipt(_plain(effective), output_dir, csv_profile, **extra, **built) if dry_run
                    else verifier(_plain(effective), output_dir, csv_profile, **extra, **built))  # a dry run has no files to read
    except Exception:
        raise OrchestrationError("ORCHESTRATION_VERIFICATION", [_diag("", "ORCHESTRATION_VERIFICATION")], candidate_receipt, successor_receipt) from None
    rows = _receipt_rows(verified, effective, output_dir, csv_profile)
    publication_receipt = successor_receipt if successor_receipt is not None else candidate_receipt
    if rows or verified != publication_receipt:
        raise OrchestrationError("ORCHESTRATION_RECEIPT", rows or [_diag("/receipt", "ORCHESTRATION_VERIFY_RECEIPT")], candidate_receipt, successor_receipt) from None
    if dry_run:  # the effective canonical is not published
        return OrchestrationResult(_freeze(candidate_value), candidate_receipt, "UNREVIEWED", None if successor is None else _freeze(successor), None, _freeze(effective), _receipt_copy(publication_receipt), "EFFECTIVE_SELECTED", _freeze({"reviewer_session_digest": facts["reviewer_session_digest"]}), ())
    try:
        from tools.effective_canonical import publish_effective_canonical

        second = _write_new_only(run_root, attempt_id, _plain(effective), csv_profile, candidate_receipt.naming, candidate_receipt.setup_shown)  # before the set is effective: no accepted set without its second file
        published_effective = publish_effective_canonical(
            Path(run_root), attempt_id, _plain(effective), {**_receipt_value(publication_receipt), **(second or {})}, str(facts["reviewer_session_digest"]),
        )
        if published_effective["record"].get("document") != _plain(effective):
            raise ValueError("effective canonical read-back mismatch")
    except (KeyError, TypeError, ValueError) as error:
        raise OrchestrationError("ORCHESTRATION_SELECTION", [_diag("/effective_canonical", "ORCHESTRATION_EFFECTIVE_RECEIPT")], candidate_receipt, successor_receipt) from error
    _write_collection(run_root, publication_receipt, _plain(effective))
    _carry_choice(run_root, attempt_id)
    return OrchestrationResult(_freeze(candidate_value), candidate_receipt, "UNREVIEWED", None if successor is None else _freeze(successor), successor_receipt, _freeze(effective), _receipt_copy(publication_receipt), "EFFECTIVE_SELECTED", _freeze({"reviewer_session_digest": facts["reviewer_session_digest"]}), ())


def _require_open_attempt(run_root: Path, attempt_id: str) -> None:
    """A review command on a closed attempt answers ATTEMPT_TERMINAL at once (the refusal envelope), before it assembles anything."""
    from tools.run_journal import derive_state

    attempt = next((row for row in derive_state(Path(run_root))["attempts"] if row["attempt_id"] == attempt_id), None)
    if attempt is not None and attempt["state"] == "TERMINAL":
        raise ValueError(f"ATTEMPT_TERMINAL: the attempt {attempt_id} is closed; its review is over")


def review_step(run_root: Path, attempt_id: str, *, output_dir: Path, **values: Any) -> Any:
    """The selection of ``submit`` over the journal inputs (the receipts and the candidate come from the journal; the agent passes no file).

    The whole command runs in one ``closure_cache()`` and ``inventory_cache()`` — the journal, the receipts and the canon
    are read and checked once per process, not once per function; ``dry_run=True`` publishes nothing."""
    from tools.run_journal import closure_cache
    from tools.project_inventory import inventory_cache

    with closure_cache(), inventory_cache():
        _require_open_attempt(run_root, attempt_id)
        inputs = review_inputs(run_root, attempt_id, output_dir=output_dir)
        package = review_package(run_root, attempt_id, inputs)
        session = values["reviewer_session"]
        review = values.get("review")
        review = review if review is not None else journal_review_artifact(run_root, attempt_id, session)
        return select_output(orchestrate_revision(
            inputs["candidate"], inputs["candidate_receipt"], package, session, review, output_dir, inputs["candidate_receipt"].csv_profile,
            run_root=run_root, attempt_id=attempt_id, reviewer_evidence_receipts=journal_evidence_receipts(run_root, attempt_id, session),
            dry_run=bool(values.get("dry_run"))))


def _resolve_fresh_context(run_root: Path, fresh_context: bool | None) -> bool:
    """``fresh_context`` is the host's statement.  A run that admitted SELF at scan (``--accept-self-review``,
    ``.skillsrc`` ``review.self``) needs none — the code says ``no`` itself; any other run must state it."""
    from tools.review_ledger import require_fresh_context_statement, self_review_accepted

    if fresh_context is None:
        if not self_review_accepted(Path(run_root)):
            raise ReviewRefused("FRESH_CONTEXT_REQUIRED", "prepare без --fresh-context: прогон не принимал ревью в той же сессии; "
                                "fix: --fresh-context yes — ревьюер отдельный субагент или вызов без истории генерации; ревью в той же "
                                "сессии — человек согласен: --fresh-context no --accept-self-review (или review.self: true в .skillsrc)")
        fresh_context = False
    require_fresh_context_statement(Path(run_root), fresh_context)
    return fresh_context


def review_open_step(run_root: Path, attempt_id: str, *, output_dir: Path, model_id: str | None = None, invocation_id: str | None = None,
                     fresh_context: bool | None = None, reuse_from: str | None = None) -> dict[str, Any]:
    """Everything before the reviewer's call (``prepare --stage tc-reviewer:canonical``): the candidate published (assemble → validate-canonical, when it
    is not yet), the session start, the package and the boundary, REVIEW_REQUESTED, MODEL_REQUESTED.  It records and computes; the
    model is called by the agent afterwards.  The same call again changes nothing; another reviewer is REVIEW_ALREADY_OPEN."""
    from tools.model_records import read_model_request
    from tools.model_steps import publish_model_request  # the owner, taken where it is read
    from tools.review_ledger import read_reviewer_session_ledger  # the owner, taken where it is read
    from tools.run_journal import (  # the owner, taken where it is read
        closure_cache,
        derive_state,
        request_review,
    )
    from tools.run_receipts import read_attempt_receipt  # the owner, taken where it is read
    from tools.project_inventory import inventory_cache
    with closure_cache(), inventory_cache():
        _require_open_attempt(run_root, attempt_id)
        fresh = _resolve_fresh_context(run_root, fresh_context)
        events = [event for event in derive_state(Path(run_root))["events"] if event.get("attempt_id") == attempt_id]
        published = None
        if not any(event["event_type"] == "CANDIDATE_PUBLISHED" and event.get("stage_instance_id") == "assembly" for event in events):
            published = publish_command(journal_assembly(run_root, attempt_id)[0], output_dir, _PROFILE, run_root=run_root, attempt_id=attempt_id)
        from tools.run_store import run_root_of as _pilot_run_root
        from tools.review_view import ensure_reviewer_view

        view = ensure_reviewer_view(*_pilot_run_root(Path(run_root)), journal_assembly(run_root, attempt_id)[0])  # the reviewer's view with canaries
        try:
            boundary = dict(read_attempt_receipt(Path(run_root), attempt_id, "reviewer-session-boundary", "ARTIFACT_PUBLISHED")["record"])
        except (KeyError, TypeError, ValueError, OSError):
            boundary = None
        if boundary is not None:
            isolation = boundary.get("host_isolation", {})
            if boundary.get("reviewer_invocation_id") != invocation_id or (fresh_context is not None and isolation.get("fresh_context") != fresh):
                raise ReviewRefused("REVIEW_ALREADY_OPEN", f"ревью уже открыто с ревьюером {boundary.get('reviewer_invocation_id')} "
                                    f"(fresh_context={isolation.get('fresh_context')}); второй сессии нет; "
                                    "fix: повтори prepare с теми же --invocation-id и --fresh-context или иди дальше: ответ в слот и submit")
            try:  # an opening cut short between the boundary and the ledger: the boundary is there, the ledger is not — open it again
                package = _plain(read_reviewer_session_ledger(Path(run_root), attempt_id)["package_binding"])  # a ledger the journal does not stand behind is finished by the opening below
            except (KeyError, TypeError, ValueError, OSError):
                boundary = None
        if boundary is None:
            inputs = review_inputs(run_root, attempt_id, output_dir=output_dir)
            start = reviewer_session_start(
                run_root, attempt_id, candidate=inputs["candidate"], candidate_receipt=inputs["candidate_receipt"],
                assembly_receipt=inputs["assembly_receipt"], inventory_receipt=inputs["inventory_receipt"],
                context_receipts=inputs["context_receipts"], context_marker_output=inputs["context_marker_output"],
                generator_fragments=inputs["generator_fragments"], fresh_context=fresh, reviewer_invocation_id=invocation_id)
            package = review_package(run_root, attempt_id, inputs)
            boundary = open_reviewer_session(run_root, attempt_id, package, start)
        requested = request_review(Path(run_root), attempt_id, REVIEW_STAGE, str(boundary["canonical_branch_digest"]))
        recorded = next((event for event in derive_state(Path(run_root))["events"] if event.get("attempt_id") == attempt_id
                         and event["event_type"] == "MODEL_REQUESTED" and event.get("stage_instance_id") == REVIEW_STAGE), None)
        if recorded is None:
            request = publish_model_request(Path(run_root), attempt_id, REVIEW_STAGE, model_id=model_id, invocation_id=invocation_id,
                                            input_digests=[str(boundary["canonical_branch_digest"]), str(boundary["package_digest"])], reuse_from=reuse_from)
        else:
            request = read_model_request(Path(run_root), attempt_id, REVIEW_STAGE, str(recorded["artifact_digest"]))
            if request.get("invocation_id") != invocation_id or request.get("model_id") != model_id:
                raise ReviewRefused("REVIEW_ALREADY_OPEN", f"запрос ревьюера уже записан (модель {request.get('model_id')}, вызов "
                                    f"{request.get('invocation_id')}); fix: повтори prepare с теми же --model-id и --invocation-id")
        result: dict[str, Any] = {
            "package_binding": package, "reviewer_session_boundary": boundary, "review_requested": dict(requested),
            "model_request": dict(request), "reviewer_view": str(view["path"]),
            "canaries": {"seeded": view["canaries"], "note": "канарейки — сигнал качества ревью, не защита; классы и кейсы здесь не печатаются"},
            "for_human": review_for_human(run_root, view["path"], fresh)}
        if published is not None:
            result.update(candidate_bundle_receipt=published["candidate_bundle_receipt"])
        return result


def open_review(run_root: Path, attempt_id: str, *, model_id: str | None, invocation_id: str | None, fresh_context: bool | None, reuse_from: str | None = None) -> dict[str, Any]:
    """``prepare --stage tc-reviewer:canonical``: the whole opening of the review (``review_open_step``) into ``<run>/published``.  The label is the
    host's: ``--fresh-context yes`` names the reviewer's session or is refused; a session that says «the same» (``no``) takes the generator's label —
    that is the truth, and the comparison of the labels counts it as SELF.  SELF, where the run did not admit it, is refused before anything is written."""
    from tools.review_ledger import IndependenceUnverified, self_review_accepted

    fresh = _resolve_fresh_context(run_root, fresh_context)
    if fresh and invocation_id is None:
        raise ReviewRefused("REVIEW_INVOCATION_REQUIRED", "--fresh-context yes без --invocation-id: независимость заявляет хост, назвав сессию ревьюера; "
                            "fix: --invocation-id <метка сессии ревьюера> (не метка генератора) или --fresh-context no, если ревью в той же сессии")
    generator = _generator_label(run_root, attempt_id, invocation_id)
    label = invocation_id or generator
    if not (fresh and label != generator) and not self_review_accepted(Path(run_root)):
        raise IndependenceUnverified("INDEPENDENCE_UNVERIFIED: метка ревьюера та же, что у генератора, а прогон не принял SELF; fix: вызови ревьюера отдельной сессией "
                                     "и назови её --invocation-id; только если человек согласен на ревью в той же сессии, повтори prepare с --fresh-context no --accept-self-review")
    return review_open_step(run_root, attempt_id, output_dir=published_dir(run_root), model_id=model_id, invocation_id=label, fresh_context=fresh, reuse_from=reuse_from)


def review_for_human(run_root: Path, view: Path | str, fresh: bool) -> str:
    """What a person does to have the review made: INDEPENDENT (``fresh``) in a new session, SELF in this one; the answer goes to the slot.  Printed text only."""
    from tools.stages import slot

    answer, run_id = slot(Path(run_root), REVIEW_STAGE), Path(run_root).name
    codeword = "В ответе поле codeword_seen: контрольное слово из задачи генератора, если оно есть в контексте сессии, иначе null."
    if not fresh:
        return (f"Ревью кейсов в этой же сессии (SELF; результат не называется независимым): прочти вид кейсов {view}, проверь кейсы по требованиям "
                f"и запиши ответ в {answer}. {codeword} Затем `submit` этой стадии.")
    return ("Ревью кейсов в свежей сессии (руками): открой новую сессию агента или выполни /clear — в ней не должно быть истории генерации; "
            f"вставь {new_session(f'Проведи ревью прогона {run_id}')}: модель прочтёт вид кейсов {view} и запишет ответ в {answer}. {codeword} "
            "Вернись в рабочую сессию — `submit` этой стадии.")


def select_review(run_root: Path, attempt_id: str, *, review: Mapping[str, Any] | None = None, session: Mapping[str, Any] | None = None,
                  dry_run: bool = False) -> dict[str, Any]:
    """``submit``'s selection: the session closed with the recorded answer (``review``: the answer of a dry run, not recorded yet; ``session``: an aborted one),
    the ledger, the set in ``<run>/published``; what the agent is told of it.  The same call again finishes what a refusal left (nothing is written twice)."""
    from tools.run_journal import closure_cache
    from tools.project_inventory import inventory_cache

    with closure_cache(), inventory_cache():
        _require_open_attempt(run_root, attempt_id)
        session = session if session is not None else _last_reviewer_session(run_root, attempt_id, review)
        published = published_dir(run_root)
        selected = review_step(run_root, attempt_id, output_dir=published, reviewer_session=session, review=review, dry_run=dry_run)
        selected = {**selected, **_canary_report(run_root, attempt_id, review)}
        answer = review if review is not None else journal_review_artifact(run_root, attempt_id, session)
        report = (_plain(answer or {}).get("artifacts") or {}).get("validation_report") or {}
        outcome = "ABORTED" if not report else answer_outcome(run_root, attempt_id, report)["kind"] if report.get("verdict") == "ТРЕБУЕТ ДОРАБОТКИ" else "ACCEPTED_WHOLE"
        isolation = _plain(session)["host_isolation"]
        told = {key: selected[key] for key in ("status", "effective_source", "review_canaries", "codeword", "review_warnings")}
        told.update(outcome=outcome, independence="verified" if isolation["fresh_context"] and isolation["distinct_invocations"] and selected["codeword"]["state"] != "named"
                    else "independence_unverified")
        if dry_run:  # a trial run does not say what the canaries caught or whether the word was named: the answer would be fitted to it
            return {**{key: told[key] for key in ("status", "effective_source", "outcome")}, "would_publish": {"reviewer_ledger": {"status": _plain(session).get("status")}, "effective_source": selected["effective_source"]}}
        return {**told, "files": sorted(path.name for path in published.iterdir()) if published.is_dir() else []}


def abort_review(run_root: Path, attempt_id: str, reason: str, dry_run: bool) -> dict[str, Any]:
    """``submit --abort``: the review that cannot end in a verdict is closed; ``finish`` follows."""
    return select_review(run_root, attempt_id, session=abort_reviewer_session(run_root, attempt_id, reason), dry_run=dry_run)


def _last_reviewer_session(run_root: Path, attempt_id: str, review: Mapping[str, Any] | None) -> dict[str, Any]:
    """The session ``select`` works on when the agent names none — the last revision of the attempt's ledger: an aborted or
    completed one as it is, a waiting one completed with the recorded answer (or the answer of a dry run)."""
    from tools.review_ledger import read_reviewer_session_ledger

    try:
        ledger = dict(_plain(read_reviewer_session_ledger(Path(run_root), attempt_id)))
    except (KeyError, TypeError, ValueError, OSError) as error:
        raise ReviewRefused("REVIEW_NOT_OPEN", "у попытки нет журнала сессии ревьюера; fix: сначала tools.api prepare --stage tc-reviewer:canonical "
                            "--fresh-context yes|no") from error
    if ledger.get("status") in {"ABORTED", "COMPLETED"}:
        return ledger
    return complete_reviewer_session(run_root, attempt_id, review=review)


def _ledger_status(run_root: Path, attempt_id: str) -> str | None:
    """The status of the last revision of the attempt's reviewer ledger, or None when there is none to read."""
    from tools.review_ledger import read_reviewer_session_ledger

    try:
        return _plain(read_reviewer_session_ledger(Path(run_root), attempt_id)).get("status")
    except (KeyError, TypeError, ValueError, OSError):
        return None


def refuse_closed_review(run_root: Path, attempt_id: str) -> None:
    """``submit`` with an answer of the review: a closed attempt is ATTEMPT_TERMINAL, a session that ``--abort`` (or a verdict) ended takes no answer — REVIEW_CLOSED; both before any write."""
    _require_open_attempt(run_root, attempt_id)
    if _ledger_status(run_root, attempt_id) in {"ABORTED", "COMPLETED"}:
        raise ReviewRefused("REVIEW_CLOSED", "сессия ревьюера уже закрыта (прервана или завершена), ответ в неё не добавить; ничего не записано; "
                            "fix: ревью закрыто — закрой попытку командой finish (она напечатает next_run); новое ревью — новый прогон (scan --new-run)")


def _canary_report(run_root: Path, attempt_id: str, pending: Mapping[str, Any] | None) -> dict[str, Any]:
    """What ``submit`` of the review says of the canaries (the outcome of the answer) and of the control word."""
    from tools import review_canaries

    summary = review_canaries.summary(run_root, attempt_id, pending)
    answer = pending if pending is not None else review_canaries.recorded_answer(run_root, attempt_id)
    state = review_canaries.codeword_state(run_root, attempt_id, answer)
    warnings = [code for code in (summary.get("warning"), "REVIEWER_NAMED_CODEWORD" if state == "named" else None) if code]
    return {"review_canaries": summary, "codeword": {"state": state, "note": review_canaries.CODEWORD_NOTES[state]}, "review_warnings": warnings}
