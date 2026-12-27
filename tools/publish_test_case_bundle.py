"""Publish canonical JSON/HTML/CSV bundles with a derived Markdown companion."""

from __future__ import annotations

import copy
import html
import os
import sys
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Collection, Sequence

from tools.canonical_document import CanonicalDocumentError, canonical_bytes, document_sha256, require_valid_canonical_document
from tools.digests import digest_bytes as _digest
from tools.names import TITLED, VERDICT_REJECTED, plural, with_titles
from tools.schema_validation import classify_version
from tools.zephyr_csv import without_keys
from tools.case_projections import (
    DEFAULT_PROFILE as _PROFILE,
    PUBLISHABLE_PROFILES as _CURRENT_PROFILES,
    escape_human,
    reject_unknown_profile as _reject_projection_profile,
    render_html_preview_validated as _render_html_preview_validated,
    render_markdown_validated as _render_markdown_validated,
    render_zephyr_csv_validated as _render_zephyr_csv_validated,
    requirement_label,
    restored_csv,
    LINES_COUNTED,  # noqa: F401  # handed on to the review, which is above this module
    MARKS_KEPT,  # noqa: F401  # as above
    NUMBERS_FOLDED,  # noqa: F401  # as above
    PARTS_SHOWN,
    PRINTED_NOW,  # noqa: F401  # as above
    section_labels,
    shown_groups,
)


_ORDER = ("json", "preview", "csv", "markdown")
_MESSAGES = {
    "OUTPUT_DIRECTORY_ERROR": "Output directory is unavailable.",
    "HARDLINK_UNAVAILABLE": "Atomic hard-link publication is unavailable.",
    "TEMPORARY_WRITE_FAILED": "Temporary bundle payload could not be written.",
    "TARGET_INSTALL_FAILED": "Bundle target could not be installed.",
    "TARGET_READ_FAILED": "Bundle target could not be read.",
    "INPUT_JSON_UNREADABLE": "Input must be strict UTF-8 canonical JSON.",
}


@dataclass(frozen=True)
class BundlePayloads:
    json_bytes: bytes
    preview_bytes: bytes
    csv_bytes: bytes
    warnings: tuple[str, ...]
    markdown_bytes: bytes = b""


@dataclass(frozen=True)
class Receipt:
    document_id: str
    revision: int
    csv_profile: str
    json_path: str
    preview_path: str
    csv_path: str
    document_sha256: str
    preview_sha256: str
    csv_sha256: str
    mode_b: bool = False  # canonical 1.2.0: a set of a run of mode B — its precondition lines an autotest prepares carry the tail
    naming: tuple[str, str] | None = None  # v7: the setting of the name of a case (template, system) the CSV was built by; the receipt describes how its file is built
    setup_shown: bool = False  # the .md and the CSV show the data of a setup the words of its case do not say; without the mark a set keeps the bytes it was published with


class BundleMismatchError(ValueError):
    """One or more bundle targets are not precisely the expected payload."""

    def __init__(self, mismatches: tuple[str, ...] | list[str]) -> None:
        self._mismatches = tuple(mismatches)
        super().__init__("bundle targets do not match expected payloads: " + ", ".join(self._mismatches))

    @property
    def mismatches(self) -> tuple[str, ...]:
        return self._mismatches


class BundlePublicationError(OSError):
    """A filesystem primitive failed without exposing filesystem details."""

    def __init__(self, code: str) -> None:
        self._code = code
        self._safe_message = _MESSAGES[code]
        super().__init__(self._safe_message)

    @property
    def code(self) -> str:
        return self._code


def _reject_unknown_profile(csv_profile: str, *, allow_historical: bool = False) -> None:
    _reject_projection_profile(csv_profile)
    if not allow_historical and csv_profile not in _CURRENT_PROFILES:
        raise ValueError("historical Zephyr profiles are verification-only and require an explicit receipt profile")


def _validate_once(document: dict[str, Any], csv_profile: str, *, allow_historical: bool = False) -> None:
    _reject_unknown_profile(csv_profile, allow_historical=allow_historical)
    version = classify_version(document)
    if version["code"] == "V2_1_BREAKING_CHANGE":
        raise CanonicalDocumentError(({
            "path": "/schema_version",
            "code": "V2_1_BREAKING_CHANGE",
            "message": version["message"],
        },))
    require_valid_canonical_document(document)


def build_bundle(document: dict[str, Any], csv_profile: str = _PROFILE, *, _allow_historical: bool = False, partial: dict[str, Any] | None = None,
                 mode_b: bool = False, naming: tuple[str, str] | None = None, setup_shown: bool = False, stays: Collection[str] = ()) -> BundlePayloads:
    """Build all exact bytes after one canonical validation pass.  *partial* (``partial_context``): the set is a subtraction of the reviewer's set —
    its cases keep the numbers they had there, its header and its last section say what was taken out and which requirements are left without a case."""
    _validate_once(document, csv_profile, allow_historical=_allow_historical)
    extras = None if partial is None else {"labels": partial["labels"]}
    if mode_b:  # the tail «готовит автотест» of a line a setup prepares: only a run of mode B has the autotest that does it
        extras = {**(extras or {}), "setup_by_autotest": True}
    if setup_shown:
        extras = {**(extras or {}), "setup_shown": setup_shown}
    preview = _render_html_preview_validated(document, csv_profile, extras) if csv_profile in _CURRENT_PROFILES else _render_markdown_validated(document, csv_profile)
    csv = _render_zephyr_csv_validated(document, csv_profile, naming, setup_shown=setup_shown, mode_b=mode_b)
    markdown = _render_markdown_validated(document, csv_profile, extras).payload if csv_profile in _CURRENT_PROFILES else b""
    if partial is not None:
        warnings, preview, markdown = preview.warnings, _partial_html(preview.payload, partial), _partial_markdown(markdown, partial)
        tail = restored_csv([item["row"] for item in partial.get("restored", []) if not item.get("stays")])  # the human's cases the set left out, as the CSV had them: after the accepted ones
        return BundlePayloads(canonical_bytes(document), preview, without_keys(csv.payload + tail, stays), warnings + csv.warnings, markdown)
    return BundlePayloads(canonical_bytes(document), preview.payload, without_keys(csv.payload, stays), preview.warnings + csv.warnings, markdown)


def _resolved_output_directory(output_dir: str | os.PathLike[str], create: bool) -> Path:
    try:
        directory = Path(output_dir).resolve()
        if directory.exists():
            if not directory.is_dir():
                raise OSError
        elif create:
            directory.mkdir(parents=True, exist_ok=True)
        return directory
    except OSError:
        raise BundlePublicationError("OUTPUT_DIRECTORY_ERROR") from None


def _targets(document: dict[str, Any], directory: Path, csv_profile: str = _PROFILE) -> tuple[tuple[str, Path], ...]:
    prefix = f"{document['document_id']}.r{document['revision']}"
    return (
        ("json", directory / f"{prefix}.json"),
        ("preview", directory / f"{prefix}.{'html' if csv_profile in _CURRENT_PROFILES else 'md'}"),
        ("csv", directory / f"{prefix}.zephyr-scale.csv"),
    )


def _payloads(bundle: BundlePayloads) -> tuple[tuple[str, bytes], ...]:
    return tuple(zip(_ORDER, (bundle.json_bytes, bundle.preview_bytes, bundle.csv_bytes, bundle.markdown_bytes)))


def _preflight(targets: tuple[tuple[str, Path], ...], bundle: BundlePayloads) -> tuple[str, ...]:
    missing: list[str] = []
    mismatches: list[str] = []
    expected = dict(_payloads(bundle))
    for label, target in targets:
        try:
            if not os.path.lexists(target):
                missing.append(label)
            elif not target.is_file() or target.read_bytes() != expected[label]:
                mismatches.append(label)
        except OSError:
            mismatches.append(label)
    if mismatches:
        raise BundleMismatchError(mismatches)
    return tuple(missing)


def _unlink_current(path: Path) -> bool:
    try:
        path.unlink()
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True


def _probe_hardlink(directory: Path) -> None:
    source: Path | None = None
    destination: Path | None = None
    failed_cleanup = False
    try:
        with tempfile.NamedTemporaryFile("wb", delete=False, dir=directory) as temporary:
            source = Path(temporary.name)
            temporary.write(b"probe")
            temporary.flush()
        destination = directory / f".bundle-link-probe-{uuid.uuid4().hex}"
        os.link(source, destination)
    except OSError:
        raise BundlePublicationError("HARDLINK_UNAVAILABLE") from None
    finally:
        if destination is not None:
            failed_cleanup = not _unlink_current(destination) or failed_cleanup
        if source is not None:
            failed_cleanup = not _unlink_current(source) or failed_cleanup
        if failed_cleanup:
            raise BundlePublicationError("HARDLINK_UNAVAILABLE") from None


def _write_temps(directory: Path, missing: tuple[str, ...], bundle: BundlePayloads) -> dict[str, Path]:
    expected = dict(_payloads(bundle))
    temporary_paths: dict[str, Path] = {}
    try:
        for label in missing:
            with tempfile.NamedTemporaryFile("wb", delete=False, dir=directory) as temporary:
                temporary_paths[label] = Path(temporary.name)
                temporary.write(expected[label])
                temporary.flush()
        return temporary_paths
    except OSError:
        for path in temporary_paths.values():
            _unlink_current(path)
        raise BundlePublicationError("TEMPORARY_WRITE_FAILED") from None


def _read_final(targets: tuple[tuple[str, Path], ...], bundle: BundlePayloads) -> tuple[bytes, ...]:
    expected = dict(_payloads(bundle))
    values: list[bytes] = []
    mismatches: list[str] = []
    for label, target in targets:
        try:
            payload = target.read_bytes()
        except (FileNotFoundError, IsADirectoryError):
            mismatches.append(label)
            continue
        except OSError:
            raise BundlePublicationError("TARGET_READ_FAILED") from None
        if payload != expected[label]:
            mismatches.append(label)
        values.append(payload)
    if mismatches:
        raise BundleMismatchError(mismatches)
    return tuple(values)  # type: ignore[return-value]


def _receipt(document: dict[str, Any], csv_profile: str, targets: tuple[tuple[str, Path], ...], payloads: tuple[bytes, ...], mode_b: bool = False,
             naming: tuple[str, str] | None = None, setup_shown: bool = False) -> Receipt:
    return Receipt(
        document_id=document["document_id"], revision=document["revision"], csv_profile=csv_profile,
        json_path=str(targets[0][1]), preview_path=str(targets[1][1]), csv_path=str(targets[2][1]),
        document_sha256=_digest(payloads[0]), preview_sha256=_digest(payloads[1]), csv_sha256=_digest(payloads[2]), mode_b=mode_b, naming=naming, setup_shown=setup_shown,
    )


def publish_bundle(document: dict[str, Any], output_dir: str | os.PathLike[str], csv_profile: str = _PROFILE, partial: dict[str, Any] | None = None,
                   mode_b: bool = False, naming: tuple[str, str] | None = None, setup_shown: bool = False, stays: Collection[str] = ()) -> Receipt:
    """Recoverably publish a bundle by hard-linking complete local temporary files."""
    bundle = build_bundle(document, csv_profile, partial=partial, mode_b=mode_b, naming=naming, setup_shown=setup_shown, stays=stays)
    directory = _resolved_output_directory(output_dir, create=True)
    targets = _targets(document, directory, csv_profile)
    # Markdown is a derived companion; existing authoritative receipt fields stay unchanged.
    targets += (("markdown", directory / f"{document['document_id']}.r{document['revision']}.md"),)
    missing = _preflight(targets, bundle)
    if not missing:
        return _receipt(document, csv_profile, targets, _read_final(targets, bundle), mode_b, naming, setup_shown)
    _probe_hardlink(directory)
    temporary_paths = _write_temps(directory, missing, bundle)
    expected = dict(_payloads(bundle))
    try:
        for label, target in targets:
            if label not in temporary_paths:
                continue
            temporary = temporary_paths[label]
            try:
                os.link(temporary, target)
            except FileExistsError:
                try:
                    installed = target.read_bytes()
                except OSError:
                    raise BundleMismatchError((label,)) from None
                if installed != expected[label]:
                    raise BundleMismatchError((label,))
            except OSError:
                raise BundlePublicationError("TARGET_INSTALL_FAILED") from None
            else:
                if not _unlink_current(temporary):
                    raise BundlePublicationError("TARGET_INSTALL_FAILED")
                temporary_paths.pop(label, None)
        return _receipt(document, csv_profile, targets, _read_final(targets, bundle), mode_b, naming, setup_shown)
    finally:
        cleanup_failed = False
        for temporary in temporary_paths.values():
            cleanup_failed = not _unlink_current(temporary) or cleanup_failed
        if cleanup_failed and sys.exc_info()[0] is None:
            raise BundlePublicationError("TARGET_INSTALL_FAILED") from None


def planned_receipt(document: dict[str, Any], output_dir: str | os.PathLike[str], csv_profile: str = _PROFILE, partial: dict[str, Any] | None = None,
                    mode_b: bool = False, naming: tuple[str, str] | None = None, setup_shown: bool = False, stays: Collection[str] = ()) -> Receipt:
    """The receipt of the bundle ``publish_bundle`` writes once the set is accepted — computed, nothing read or written."""
    bundle = build_bundle(document, csv_profile, _allow_historical=True, partial=partial, mode_b=mode_b, naming=naming, setup_shown=setup_shown, stays=stays)
    targets = _targets(document, _resolved_output_directory(output_dir, create=False), csv_profile)
    return _receipt(document, csv_profile, targets, tuple(payload for _label, payload in _payloads(bundle)[:3]), mode_b, naming, setup_shown)


_STATUS_HEADERS = {VERDICT_REJECTED: "ОТКЛОНЁН РЕВЬЮЕРОМ", "UNREVIEWED": "НЕ ПРОВЕРЕН РЕВЬЮЕРОМ", "REJECTED-CASES": "НЕ ПРИНЯТЫ РЕВЬЮЕРОМ"}


def status_payloads(document: dict[str, Any], csv_profile: str, status: str, notes: Sequence[str] = (), *, extras: dict[str, Any] | None = None,
                    intro: str = "", mode_b: bool = False, setup_shown: bool = False) -> tuple[tuple[str, bytes], ...]:
    """The ``.html`` and ``.md`` of a set that is not accepted, with a header that says so: ``(suffix, bytes)``.  Never a CSV.
    The notes are model text: HTML-escaped, one line each, markdown signs escaped — they cannot reach the markup around them.
    ``REJECTED-CASES``: the cases the review did not accept — a title and an introduction, with the numbers and notes of *extras*."""
    title = f"{_STATUS_HEADERS[status]} — не импортировать в Zephyr"
    lines = [" ".join(html.escape(note).split()) for note in notes]
    if status == "REJECTED-CASES":
        header_html = f'<div style="border:3px solid #b00;background:#fee;padding:1rem;margin:0 0 1.5rem"><h1 style="margin:0 0 .5rem">{title}</h1><p>{html.escape(intro)}</p></div>'
        header_md = f"# {title}\n\n{escape_human(intro)}\n\n"
    else:
        header_html = ('<div style="border:3px solid #b00;background:#fee;padding:1rem;margin:0 0 1.5rem"><strong>' + title + "</strong>"
                       + ("<ul>" + "".join(f"<li>{line}</li>" for line in lines) + "</ul>" if lines else "") + "</div>")
        header_md = f"> **{title}**\n" + "".join("> - " + escape_human(" ".join(note.split())) + "\n" for note in notes) + "\n"  # from the words of the note, not from its HTML: no «&lt;»
    _validate_once(document, csv_profile)
    if mode_b:
        extras = {**(extras or {}), "setup_by_autotest": True}
    if setup_shown:
        extras = {**(extras or {}), "setup_shown": setup_shown}
    page = _render_html_preview_validated(document, csv_profile, extras).payload.decode("utf-8")
    if "<body>" not in page:  # the header is the whole point of the file: a template without the tag is a refusal, not a file without it
        raise ValueError("STATUS_HEADER_NOT_PLACED: the HTML preview has no <body> tag to put the status header after")
    return (("html", page.replace("<body>", "<body>" + header_html, 1).encode("utf-8")),
            ("md", header_md.encode("utf-8") + _render_markdown_validated(document, csv_profile, extras).payload))


def verify_bundle(document: dict[str, Any], output_dir: str | os.PathLike[str], csv_profile: str = _PROFILE, partial: dict[str, Any] | None = None,
                  mode_b: bool = False, naming: tuple[str, str] | None = None, setup_shown: bool = False, stays: Collection[str] = ()) -> Receipt:
    """Read and verify the immutable bundle without creating or modifying anything."""
    bundle = build_bundle(document, csv_profile, _allow_historical=True, partial=partial, mode_b=mode_b, naming=naming, setup_shown=setup_shown, stays=stays)
    directory = _resolved_output_directory(output_dir, create=False)
    targets = _targets(document, directory, csv_profile)
    expected = dict(_payloads(bundle))
    values: list[bytes] = []
    mismatches: list[str] = []
    for label, target in targets:
        try:
            if not target.is_file():
                mismatches.append(label)
                continue
            payload = target.read_bytes()
        except OSError:
            mismatches.append(label)
            continue
        if payload != expected[label]:
            mismatches.append(label)
        values.append(payload)
    if mismatches:
        raise BundleMismatchError(mismatches)
    return _receipt(document, csv_profile, targets, tuple(values), mode_b, naming, setup_shown)  # type: ignore[arg-type]


# --- partial acceptance: the files of a set the code took cases out of ----------------------------------------------------------


def partial_context(candidate: dict[str, Any], outcome: dict[str, Any], rework: dict[str, Any] | None = None, imported: dict[str, Any] | None = None,
                    mark: Any = False) -> dict[str, Any]:
    """What the files and the report of a ``PARTIAL`` outcome say, a function of the reviewer's set r1 and the outcome (nothing is stored):
    the numbers of r1, the cases taken out with what the reviewer said of them, and the requirements left without a case.  ``rework`` — what became of
    the rework: ``{"state": "not_started" | "unfinished"}`` or ``{"state": "reviewed", "final": rework_final(...)}`` (the cases not accepted are shown in the
    last reworked version, with the findings of both rounds).  ``imported``: the skeleton of an import run — its cases left out stay in the CSV (``restored``)."""
    from tools.cases_import import restored_rows
    from tools.revision_selection import coverage_gaps

    final = (rework or {}).get("final")
    if final:
        outcome = {**outcome, "rejected": [*final["rejected"]], "with_group": final["with_group"], "effective": final["effective"]}
    labels, out = section_labels(candidate, mark), {*outcome["rejected"], *outcome["with_group"]}
    variants = {group["group_id"]: [case["case_id"] for case in group["cases"]] for group in shown_groups(candidate, mark)}  # the groups shown as one section

    def by_place(ids: list[str], among: set[str]) -> dict[str, str]:
        """The variants of such a group share one section number: when two or more of them are in *among*, each is named by its place, «42 (вариант 2)»."""
        return {} if len(among & set(ids)) < 2 else {item: f"{labels[item]} (вариант {place})" for place, item in enumerate(ids, 1) if item in among}

    named = {item: label for ids in variants.values() for item, label in by_place(ids, out).items()}
    rejected = [{"case_id": case["case_id"], "label": named.get(case["case_id"], labels[case["case_id"]]), "title": case["title"], "requirements": case["requirement_ids"],
                 "said": [[row["code"], row["message"]] for row in outcome["said"].get(case["case_id"], [])], "with_group": case["case_id"] in outcome["with_group"],
                 **({"said2": [[row["code"], row["message"]] for row in final["said"].get(case["case_id"], [])]} if final and case["case_id"] in final["reworked"] else {})}
                for case in candidate["test_cases"] if case["case_id"] in out]
    kept, folded = {case["case_id"] for case in outcome["effective"]["test_cases"]}, {group["group_id"] for group in shown_groups(outcome["effective"], mark)}
    for group_id, ids in variants.items():  # a group the rework made vary more: its variants stay under its number, each named by its place
        if group_id not in folded:
            labels.update(by_place(ids, kept))
    gaps = [{"requirement": item, "shown": requirement_label(candidate, item), "labels": [row["label"] for row in rejected if item in row["requirements"]],
             "said": list(dict.fromkeys(text for row in rejected if item in row["requirements"] for _code, text in row["said"]))} for item in coverage_gaps(outcome["effective"])]
    keyed_stay = (mark or 0) >= PARTS_SHOWN  # the case of a Key as the CSV had it is no change: it stays in Zephyr, no file holds it (№ 198)
    restored = [{"case_id": case_id, "row": row, **({"stays": True} if keyed_stay and row["key"] else {})} for case_id, row in restored_rows(candidate, out, imported)] if imported else []
    return {**({"titled": True} if (mark or 0) >= PARTS_SHOWN else {}), "total": len(candidate["test_cases"]), "kept": len(outcome["effective"]["test_cases"]), "labels": labels, "rejected": rejected, "gaps": gaps,
            **({"restored": restored} if restored else {}), "rework": (rework or {}).get("state"), "versions": final["reworked"] if final else {}, "revision": outcome["effective"]["revision"],
            "file": f"{candidate['document_id']}.r{outcome['effective']['revision']}.REJECTED-CASES.md"}


def _partial_header(partial: dict[str, Any]) -> tuple[str, str]:
    """``(bold, rest)``: the sentence that says the set is partial and the one that says where the rest is."""
    rows, count = partial["rejected"], len(partial["rejected"])
    names = ", ".join(f"ТК-{row['label']}" + (f" «{row['title']}»" if count <= (TITLED if partial.get("titled") else 5) else "") for row in rows)  # a set built before ``PARTS_SHOWN`` keeps its words
    where = (f"Кейс {names} ревью не прошёл и в этот набор не входит. Он лежит" if count == 1
             else f"Кейсы {names} ревью не прошли и в этот набор не входят. Они лежат") + f" в файле {partial['file']} вместе с замечаниями ревьюера."
    gaps = len(partial["gaps"])
    left = (f" Без принятого кейса {plural(gaps, 'осталось', 'остались', 'остались')} {gaps} {plural(gaps, 'требование', 'требования', 'требований')}"
            " — см. раздел «Пробелы покрытия» в конце.") if gaps else ""
    return f"Принят частично: {partial['kept']} из {partial['total']} кейсов.", where + left + restored_sentence(partial)


def restored_sentence(partial: dict[str, Any]) -> str:
    """The words about the human's cases the export keeps as the CSV had them («» when there are none): Key and row of each."""
    names = ", ".join((f"Key {item['row']['key']}" if item["row"]["key"] else "Key нет") + f" (строка {item['row']['row']})" for item in partial.get("restored", []))
    return f" В файл для Zephyr из них вошли прежним текстом из CSV: {names}." if names else ""


def gap_rows(partial: dict[str, Any]) -> list[tuple[str, str, str]]:
    titles = {f"ТК-{row['label']}": row["title"] for row in partial["rejected"]} if partial.get("titled") else None  # as the header: by the rule of the set
    return [(row["shown"], "Его покрывали только отклонённые кейсы: " + ", ".join(with_titles([f"ТК-{label}" for label in row["labels"]], titles)) + ("; отклонён дважды" if partial["rework"] == "reviewed" else ""), "; ".join(" ".join(text.split()) for text in row["said"]) or "—")
            for row in partial["gaps"]]


def _partial_html(page: bytes, partial: dict[str, Any]) -> bytes:
    bold, rest = _partial_header(partial)
    text = page.decode("utf-8")
    box = f'<div style="border:2px solid #c80;background:#fff8e5;padding:1rem;margin:0 0 1.5rem"><strong>{html.escape(bold)}</strong> {html.escape(rest)}</div>'
    table = ""
    if partial["gaps"]:
        rows = "".join("<tr>" + "".join(f"<td>{html.escape(cell)}</td>" for cell in row) + "</tr>" for row in gap_rows(partial))
        table = ("<section><h2>Пробелы покрытия</h2><table><thead><tr><th>Требование</th><th>Почему нет кейса</th><th>Что сказал ревьюер</th></tr></thead>"
                 f"<tbody>{rows}</tbody></table></section>")
    if "</h1>" not in text or "</body>" not in text:
        raise ValueError("PARTIAL_HEADER_NOT_PLACED: the HTML preview has no title or body tag")
    return text.replace("</h1>", "</h1>" + box, 1).replace("</body>", table + "</body>", 1).encode("utf-8")


def _partial_markdown(page: bytes, partial: dict[str, Any]) -> bytes:
    bold, rest = _partial_header(partial)
    head, _, tail = page.decode("utf-8").partition("\n\n")
    section = ""
    if partial["gaps"]:
        cell = lambda value: escape_human(value, cell=True)  # noqa: E731
        section = ("\n---\n\n## Пробелы покрытия\n\n| Требование | Почему нет кейса | Что сказал ревьюер |\n|---|---|---|\n"
                   + "".join("| " + " | ".join(cell(item) for item in row) + " |\n" for row in gap_rows(partial)))
    return (head + f"\n\n> **{bold}** {escape_human(rest)}\n\n" + tail + section).encode("utf-8")


REJECTED_WHY = {"not_started": "; доработка не запускалась.", "unfinished": "; доработка не завершена.", "reviewed": " после одного круга доработки."}  # the words of the intro, by what became of the rework


def rejected_cases(candidate: dict[str, Any], partial: dict[str, Any], run_id: str) -> tuple[dict[str, Any], dict[str, Any], str]:
    """``(document, extras, intro)`` of ``*.rN.REJECTED-CASES``: the rejected cases of r1 as a set of their own (a variant of a group stands alone, so its
    ``param_group`` is left out of this copy) with the numbers of r1 and, under each, its requirements and what the reviewer said."""
    ids = {row["case_id"] for row in partial["rejected"]}
    shown = copy.deepcopy(candidate)
    shown["revision"], shown["parent_sha256"] = partial["revision"], document_sha256(candidate)
    shown["test_cases"] = [{key: value for key, value in partial["versions"].get(case["case_id"], case).items() if key != "param_group"}
                           for case in shown["test_cases"] if case["case_id"] in ids]
    notes: dict[str, list[tuple[str, str]]] = {}
    for row in partial["rejected"]:
        alone = [gap["shown"] for gap in partial["gaps"] if gap["requirement"] in row["requirements"]]
        rounds = [(f"Замечание ревьюера (круг {number}, блокирующее, {code}):" if "said2" in row else f"Замечание ревьюера (блокирующее, {code}):", text)
                  for number, said in ((1, row["said"]), (2, row.get("said2", []))) for code, text in said]
        notes[row["case_id"]] = [*([("Без другого принятого кейса:", "; ".join(alone) + ".")] if alone else []),
                                 *([("Вынесен вместе с группой параметров:", "в ней остался один вариант, а группа из одного кейса невозможна.")] if row["with_group"] else []),
                                 *rounds]
    subject = candidate["metadata"]["subject"]
    name = subject["name"] if subject["kind"] != "http_endpoint" else f"{subject['method']} {subject['path']}"
    why = REJECTED_WHY[partial["rework"] or "not_started"]
    intro = (f"Прогон {run_id[:8]}…, набор «{name}». Эти кейсы не прошли ревью{why} "
             "Их можно доработать вручную или запросить новый прогон для этих требований." + restored_sentence(partial))
    return shown, {"labels": {**partial["labels"], **{row["case_id"]: row["label"] for row in partial["rejected"]}}, "notes": notes}, intro
