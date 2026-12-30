"""v0.9, A1: the format of a run folder — a run of another one is refused, its tests stay the package's own, and a changed schema of a
run asks for the number."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Sequence

import pytest

from tests.helpers_project import junction
from tools import run_store
from tools.digests import json_digest
from tools.existing_tests import own_files
from tools.fixes import FIXES, human_for
from tools.run_journal import create_scan_run
from tools.run_lock import JournalRefusal
from tools.run_receipts import may_have_written, written_files
from tools.run_scan import _open_run_of

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"
RUN = "a" * 32
ATTEMPT = "b" * 32
WRITTEN = "sha256:" + "c" * 64
REQUEST = {"module": None, "docs": ["docs/req.md"], "target": None, "profile": "cases-only-v1", "accept_self_review": False,
           "disposition_policy": None}


def _put(path: Path, value: dict[str, Any]) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = run_store.canonical_bytes(run_store.sealed(value))
    path.write_bytes(data)
    return data


def _earlier_run(project: Path, events: Sequence[str]) -> Path:
    """A run as v0.8 keeps what the ownership of files needs: the manifest without ``run_format``, the journal with its copies, the
    receipt of the written file; ``events`` after ``RUN_CREATED``, ``READ_BACK`` the one of the receipt."""
    root = project / ".pilot-runs" / RUN
    _put(root / "run-manifest.json", {"schema_version": "1.0.0", "run_id": RUN, "project": str(project.resolve()), "scan_request": REQUEST})
    manifest = json.loads((root / "run-manifest.json").read_bytes())
    _put(root / "materialization-ownership" / f"{ATTEMPT}.json",
         {"payload": {"module": ".", "test_root": "tests", "files": [{"path": "tests/test_x.py", "content_digest": WRITTEN}]}})
    receipt = json.loads((root / "materialization-ownership" / f"{ATTEMPT}.json").read_bytes())["digest"]
    lines, previous = [], None
    for seq, name in enumerate(("RUN_CREATED", *events), 1):
        digest = {"RUN_CREATED": manifest["digest"], "ARTIFACT_READ_BACK": receipt}.get(name)
        line = _put(root / "events" / f"{seq:010d}.json", {"seq": seq, "run_id": RUN, "event_type": name, "attempt_id": None if seq == 1 else ATTEMPT,
                                                           "batch_id": None, "artifact_digest": digest, "prev_digest": previous})
        lines, previous = [*lines, line], json.loads(line)["digest"]
    (root / "events.jsonl").write_bytes(b"".join(lines))
    return root


def test_a_run_of_another_format_is_refused_with_the_scan_of_its_request(tmp_path: Path) -> None:
    run = create_scan_run(tmp_path, "cases-only-v1", {"request_id": "r", "execution_requested": False}, REQUEST)
    manifest = dict(run["manifest"])
    del manifest["run_format"], manifest["digest"]
    _put(Path(run["run_root"]) / "run-manifest.json", manifest)
    with pytest.raises(JournalRefusal) as refused:
        run_store.read_run(Path(run["run_root"]))
    assert refused.value.code == "RUN_FORMAT_OLD"
    assert " scan " in refused.value.fix and "--docs \"docs/req.md\"" in refused.value.fix and refused.value.fix.endswith("--new-run")


@pytest.mark.parametrize("number", [1, 4, "3", None], ids=["an earlier one", "a later one", "not a number", "none"])
def test_a_format_that_is_not_read_is_refused_as_before(tmp_path: Path, number: object) -> None:
    run = create_scan_run(tmp_path, "cases-only-v1", {"request_id": "r", "execution_requested": False}, REQUEST)
    manifest = {**run["manifest"], "run_format": number}
    del manifest["digest"]
    _put(Path(run["run_root"]) / "run-manifest.json", manifest)
    with pytest.raises(JournalRefusal) as refused:
        run_store.read_run(Path(run["run_root"]))
    assert refused.value.code == "RUN_FORMAT_OLD"


def test_a_new_run_is_written_in_format_three_and_one_of_format_two_is_read(tmp_path: Path) -> None:
    run = create_scan_run(tmp_path, "cases-only-v1", {"request_id": "r", "execution_requested": False}, REQUEST)
    assert run["manifest"]["run_format"] == 3
    root = Path(run["run_root"])
    manifest = {**run["manifest"], "run_format": 2}
    del manifest["digest"]
    _put(root / "run-manifest.json", manifest)
    journal = sorted((root / "events").glob("*.json"))[0]
    first = json.loads(journal.read_bytes())
    first["artifact_digest"] = json.loads((root / "run-manifest.json").read_bytes())["digest"]
    del first["digest"]
    (root / "events.jsonl").write_bytes(_put(journal, first))
    assert run_store.read_run(root)["manifest"]["run_format"] == 2


def test_the_words_of_a_run_of_another_format_are_the_approved_ones(tmp_path: Path) -> None:
    root = _earlier_run(tmp_path, ("ATTEMPT_CREATED",))
    _put(root / "attempts" / f"{ATTEMPT}.json", {"attempt_id": ATTEMPT})
    with pytest.raises(JournalRefusal) as refused:
        run_store.read_run(root)
    assert str(refused.value) == "RUN_FORMAT_OLD: прогон сделан другой версией пакета, эта его не открывает"
    assert refused.value.fix.startswith("новый прогон того же запроса: ")
    assert FIXES["RUN_FORMAT_OLD"] == ("прогон сделан другой версией пакета: начни новый прогон — scan с теми же --module, --docs и --profile "
                                       "и --new-run; этот прогон не правь и не удаляй")
    assert human_for("RUN_FORMAT_OLD") == ("Этот прогон сделан другой версией пакета, эта его не открывает. "
                                           "Откройте его той версией или скажите агенту начать новый прогон.")
    assert _open_run_of(tmp_path.resolve(), REQUEST)[1] == [f"{RUN} (сделан другой версией пакета: не продолжается и для повтора не предлагается)"]


def test_a_test_an_earlier_run_wrote_is_no_test_of_the_project(tmp_path: Path) -> None:
    _earlier_run(tmp_path, ("ATTEMPT_CREATED", "ARTIFACT_READ_BACK"))
    inventory = {"files": [{"project_path": "tests/test_x.py", "content_digest": WRITTEN, "kind": "test"}]}
    assert own_files(tmp_path.resolve(), inventory) == ({"tests/test_x.py": RUN[:8]}, [])


@pytest.mark.parametrize("events", [("ARTIFACT_READ_BACK", "ATTEMPT_CREATED"), ("ATTEMPT_CREATED", "ATTEMPT_TERMINAL", "ARTIFACT_READ_BACK")],
                         ids=["before its attempt", "after its attempt closed"])
def test_a_receipt_read_back_out_of_order_is_not_counted(tmp_path: Path, events: tuple[str, ...]) -> None:
    with pytest.raises(ValueError, match="unbound materialization-ownership"):
        written_files(_earlier_run(tmp_path, events))


def test_an_earlier_journal_cut_at_the_end_is_not_read(tmp_path: Path) -> None:
    root = _earlier_run(tmp_path, ("ATTEMPT_CREATED", "ARTIFACT_READ_BACK", "ATTEMPT_TERMINAL"))
    journal = root / "events.jsonl"
    journal.write_bytes(b"".join(journal.read_bytes().splitlines(keepends=True)[:-1]))
    with pytest.raises(ValueError, match="invalid event journal"):
        written_files(root)


@pytest.mark.parametrize("closed", [False, True], ids=["unfinished", "finished"])
def test_scan_names_an_unfinished_earlier_run_of_the_same_request(tmp_path: Path, closed: bool) -> None:
    root = _earlier_run(tmp_path, ("ATTEMPT_CREATED",))
    _put(root / "attempts" / f"{ATTEMPT}.json", {"attempt_id": ATTEMPT})
    if closed:
        _put(root / "terminal-results" / f"{ATTEMPT}.json", {"attempt_id": ATTEMPT})
    blocking, left = _open_run_of(tmp_path.resolve(), REQUEST)
    assert blocking is None and [line.split()[0] for line in left] == ([] if closed else [RUN])


def _link_out(folder: Path, outside: Path) -> None:
    """*folder* moved to *outside* (made empty when there is none), a link left in its place."""
    if folder.exists():
        folder.rename(outside)
    else:
        outside.mkdir()
    try:
        junction(folder, outside)
    except (OSError, subprocess.CalledProcessError) as error:
        pytest.skip(f"no link to a folder can be made here: {error}")


@pytest.mark.parametrize("folder", ["events", "pending-events", "materialization-ownership"])
def test_an_earlier_run_with_a_linked_folder_is_unread(tmp_path: Path, folder: str) -> None:
    root = _earlier_run(tmp_path, ("ATTEMPT_CREATED", "ARTIFACT_READ_BACK"))
    _link_out(root / folder, tmp_path / "outside")
    inventory = {"files": [{"project_path": "tests/test_x.py", "content_digest": WRITTEN, "kind": "test"}]}
    assert own_files(tmp_path.resolve(), inventory) == ({}, [RUN[:8]])


@pytest.mark.parametrize("folder", ["receipts", "materialization-ownership"])
def test_a_linked_receipt_folder_goes_to_the_strict_read_unlisted(tmp_path: Path, folder: str) -> None:
    _link_out(tmp_path / folder, tmp_path / "outside")
    assert may_have_written(tmp_path)


@pytest.mark.parametrize("folder", ["attempts", "terminal-results"])
def test_scan_names_an_earlier_run_with_a_linked_folder(tmp_path: Path, folder: str) -> None:
    root = _earlier_run(tmp_path, ("ATTEMPT_CREATED",))
    for name in ("attempts", "terminal-results"):
        _put(root / name / f"{ATTEMPT}.json", {"attempt_id": ATTEMPT})
    _link_out(root / folder, tmp_path / "outside")
    assert [line.split()[0] for line in _open_run_of(tmp_path.resolve(), REQUEST)[1]] == [RUN]


# the schemas that are of no file of a run (the pack, the project's settings); the digest of all the others under the number of the format
NOT_OF_A_RUN = {"pipeline", "release-manifest", "skillsrc", "skillsrc-init-output", "project-discovery-output"}
HELD = {2: "sha256:ef9eedbc4d09209620e1e1ef6b9151e9d10a9077ca178fdfcdd0e908f34c4386"}


def test_a_changed_schema_of_a_run_asks_for_its_format() -> None:
    names = sorted(path.name for path in SCHEMAS.glob("*.schema.json") if path.name.removesuffix(".schema.json") not in NOT_OF_A_RUN)
    held = json_digest({name: json.loads((SCHEMAS / name).read_text(encoding="utf-8")) for name in names})
    assert HELD.get(run_store.RUN_FORMAT) == held, (
        f"схема файлов прогона изменилась ({held}): подними run_store.RUN_FORMAT (один раз на выпуск) и запиши его отпечаток в HELD; "
        "номер этого выпуска уже поднят — замени только отпечаток")
