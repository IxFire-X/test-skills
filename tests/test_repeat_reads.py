"""v0.9 ratchet of the repeats inside one command: how many times a command reads each of its input files from the disk.

The release condition of v0.9: no action of a run is repeated without need, and no check is lost for it.  These tests hold today's numbers
as ceilings, so a number can only go down: a change that reads an input once more turns them red; a change that reads it once less lowers
the ceiling in the same commit.  A ceiling above 1 carries the reason in a comment (who reads first, who reads again).

The commands run in this process, on the paths of ``tests/test_profile_flows.py`` (cases-only, ``ready`` → ``report``) and two short paths
of the inputs (``--reference`` with ``style.samples``; ``--cases``).  A read is an ``open`` for reading or a confined read of the file
(``confined_output._read_regular_confined``); the caches of the functions of ``tools`` are emptied before each command, as in a new process.
Only what happens inside a command counts, from its entry to its exit: the helpers of the paths between the commands count for none.
A ceiling is the largest number of one command name (the verb; for ``prepare`` / ``submit`` the verb and the stage before ``:``).
"""
from __future__ import annotations

import builtins
import collections
import contextlib
import functools
import hashlib
import importlib
import io
import json
import sys
import time
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
COUNTED = (("run_journal", "derive_state"), ("run_journal", "_derive_state"), ("project_inventory", "_build_inventory"), ("run_journal", "_events_full"),
           ("cases_import", "parse_zephyr_csv"), ("skillsrc_manifest", "load_skillsrc"), ("secret_rules", "secret_rule"))


class Tally:
    """What one command did: reads of a path, calls of a counted function, seconds in it (the outer call only), checks of one text."""

    def __init__(self) -> None:
        self.reads: collections.Counter[str] = collections.Counter()
        self.calls: collections.Counter[str] = collections.Counter()
        self.seconds: collections.Counter[str] = collections.Counter()
        self.secrets: collections.Counter[str] = collections.Counter()
        self.stacks: dict[str, list[str]] = collections.defaultdict(list)
        self.depth: collections.Counter[str] = collections.Counter()
        self.total = 0.0


class Counter:
    """Counting patches for the life of one ``with``: ``open`` / ``io.open``, the confined read and the functions of ``COUNTED``."""

    def __init__(self, project: Path, *, stacks: tuple[str, ...] = (), reads: bool = True, counted: tuple[tuple[str, str], ...] = COUNTED) -> None:
        self.project, self.stacks, self.now, self.reads, self.counted = project, stacks, Tally(), reads, counted
        self.names: dict[str, str | None] = {}  # a path as given -> the name it is counted under (a resolve costs more than the read)
        self.base = project.resolve()

    def name(self, path: Any) -> str | None:
        raw = path if isinstance(path, str) else str(path) if isinstance(path, Path) else None
        if raw is not None and raw in self.names:
            return self.names[raw]
        try:
            full = Path(path).resolve()
            relative = full.relative_to(self.base).as_posix()
        except (OSError, TypeError, ValueError):
            relative = None  # a file of the package (schemas, texts): not an input of the project
        if raw is not None:
            self.names[raw] = relative
        return relative

    def read(self, path: Any) -> None:
        name = self.name(path)
        if name is not None:
            self.now.reads[name] += 1
            if name in self.stacks or ("journal" in self.stacks and name.endswith("/events.jsonl")):
                import traceback

                frames = [f for f in traceback.extract_stack() if "tools" in Path(f.filename).parts and "confined_output" not in f.filename]
                self.now.stacks[name].append(" < ".join(f"{Path(f.filename).stem}:{f.name}:{f.lineno}" for f in frames[::-1][:7]))

    @contextlib.contextmanager
    def patched(self, monkeypatch: pytest.MonkeyPatch):
        for module, name in self.counted:
            self._wrap(monkeypatch, f"tools.{module}", name)
        if not self.reads:  # the times alone: no patch of the reads, which costs a resolve of each path
            yield self
            return
        real_open = io.open

        def counted_open(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
            if not isinstance(file, int) and not set(mode) & set("wax+"):
                self.read(file)
            return real_open(file, mode, *args, **kwargs)

        monkeypatch.setattr(builtins, "open", counted_open)
        monkeypatch.setattr(io, "open", counted_open)
        from tools import confined_output

        real_confined = confined_output._read_regular_confined

        def counted_confined(target: Any, *args: Any, **kwargs: Any) -> Any:
            self.read(Path(target.parent) / target.name)
            return real_confined(target, *args, **kwargs)

        monkeypatch.setattr(confined_output, "_read_regular_confined", counted_confined)
        yield self

    def _wrap(self, monkeypatch: pytest.MonkeyPatch, module: str, name: str) -> None:
        real = getattr(sys.modules[module], name)

        @functools.wraps(real)
        def counted(*args: Any, **kwargs: Any) -> Any:
            tally = self.now
            tally.calls[name] += 1
            if name == "secret_rule" and len(args) > 1:
                tally.secrets[f"{Path(args[0]).name}:{hashlib.sha256(bytes(args[1])).hexdigest()[:12]}"] += 1
            tally.depth[name] += 1
            start = time.perf_counter()
            try:
                return real(*args, **kwargs)
            finally:
                tally.depth[name] -= 1
                if not tally.depth[name]:
                    tally.seconds[name] += time.perf_counter() - start

        for loaded in list(sys.modules.values()):
            if getattr(loaded, "__name__", "").startswith("tools") and getattr(loaded, name, None) is real:
                monkeypatch.setattr(loaded, name, counted)


def _import_tools() -> None:
    """Every module of ``tools`` and the helpers of the paths, before the patches: a patch replaces each name a module took on import."""
    for helper in ("tests.test_profile_flows", "tests.test_exec_prepares", "tests.test_batch_assembly", "tests.test_review_two_commands", "tests.helpers_project"):
        importlib.import_module(helper)
    for path in sorted((ROOT / "tools").glob("*.py")):
        with contextlib.suppress(Exception):
            importlib.import_module(f"tools.{path.stem}")


def _forget_caches() -> None:
    """A command in a new process starts with empty caches: the ``lru_cache`` of the functions of ``tools`` are emptied before each."""
    for loaded in list(sys.modules.values()):
        if getattr(loaded, "__name__", "").startswith("tools"):
            for value in list(vars(loaded).values()):
                if callable(getattr(value, "cache_clear", None)):
                    value.cache_clear()


def label(module: str, argv: tuple[str, ...]) -> str:
    if module == "tools.ready":
        return "ready"
    verb = argv[0]
    if module == "tools.api" and "--stage" in argv:
        return f"{verb} {argv[argv.index('--stage') + 1].split(':')[0]}"
    return verb


class Recorder:
    """The commands of a path run in this process; each leaves its ``Tally`` under its name, in order."""

    def __init__(self, counter: Counter) -> None:
        self.counter = counter
        self.runs: list[tuple[str, Tally]] = []

    def run(self, module: str, *argv: str) -> tuple[int, str]:
        _forget_caches()
        self.counter.now = Tally()
        main = importlib.import_module(module).main
        out = io.StringIO()
        start = time.perf_counter()
        try:
            with contextlib.redirect_stdout(out):
                try:
                    code = main(list(argv))
                except SystemExit as stop:
                    code = stop.code if isinstance(stop.code, int) else 1
        except BaseException:
            self.counter.now = Tally()
            raise
        tally = self.counter.now
        self.counter.now = Tally()  # a sink: what the helpers of the test do between the commands is no command's
        tally.total = time.perf_counter() - start
        self.runs.append((label(module, argv), tally))
        return code, out.getvalue()

    def cli(self, pack: Path, module: str, *argv: str) -> tuple[int, dict]:
        code, text = self.run(module, *argv)
        text = text.strip()
        try:
            return code, json.loads(text) if text else {}
        except json.JSONDecodeError:
            return code, json.loads(text.splitlines()[-1])

    def scan(self, pack: Path, *argv: str) -> tuple[int, dict]:
        code, text = self.run("tools.run_pipeline", "scan", *argv)
        return code, json.loads(text.rsplit("\nrun_id: ", 1)[0])


def kind(path: str, inputs: dict[str, str]) -> str:
    """What a project path is: an input named in ``inputs``, the journal of the run, a frozen inventory, another file of the run or a file of the project."""
    if path in inputs:
        return inputs[path]
    if not path.startswith(".pilot-runs/"):
        return "project file"
    if path.endswith("/events.jsonl"):
        return "journal"
    return "inventory" if "/inventories/" in path else "run file"


def reads_by_kind(recorder: Recorder, inputs: dict[str, str]) -> dict[tuple[str, str], int]:
    """The largest number of reads of one command of a name: of each input, of the journal, of the inventories together, and of the one
    file of the project read most (a file of the project is read by each build of the inventory and by each check of a context file)."""
    found: dict[tuple[str, str], int] = {}
    for name, tally in recorder.runs:
        per: collections.Counter[str] = collections.Counter()
        for path, times in tally.reads.items():
            what = kind(path, inputs)
            if what == "project file":
                per[what] = max(per[what], times)
            elif what != "run file":
                per[what] += times
        for what, times in per.items():
            found[(name, what)] = max(found.get((name, what), 0), times)
    return found


def calls_of(recorder: Recorder) -> dict[tuple[str, str], int]:
    found: dict[tuple[str, str], int] = {}
    for name, tally in recorder.runs:
        for function, times in tally.calls.items():
            found[(name, function)] = max(found.get((name, function), 0), times)
        if tally.secrets:  # the same text checked for passwords again
            found[(name, "secret_rule same text")] = max(found.get((name, "secret_rule same text"), 0), max(tally.secrets.values()))
    return found


# ---- the paths ------------------------------------------------------------------------------------------------------------

def cases_only_path(tmp_path: Path, recorder: Recorder, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """``tests/test_profile_flows.py``: ``ready`` → ``scan`` → the marker → the pause → the plan → two batches → the review → ``finish`` → ``report``."""
    from tests import test_profile_flows as flows

    monkeypatch.setattr(flows, "_cli", recorder.cli)
    monkeypatch.setattr(flows, "_scan", recorder.scan)
    run = flows._front(ROOT, tmp_path, "cases-only-v1", requirements=2, gap=True)
    flows._cases_to_effective(ROOT, run)
    project, name = str(run["project"]), run["run_root"].name
    for command in ("status", "finish", "report"):
        code, answer = recorder.cli(ROOT, "tools.run_pipeline", command, "--project", project, "--run", name)
        assert code in (0, 1), (command, answer)
    return {".skillsrc": "skillsrc", "docs/requirements.md": "docs"}


def repeat_path(tmp_path: Path, recorder: Recorder, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """A repeat of a run that carries two of its three cases and writes one anew (``tests/test_carry_flow.py``), up to the accepted review — set up by a recorder of its own: it counts for no command — and then
    ``status``, ``finish`` and ``report`` of the repeat, which are the commands that name the earlier set (C16b: ``finish`` read the journal once more for its name)."""
    from tests import test_carry_flow as carried
    from tests import test_profile_flows as flows

    setup = Recorder(recorder.counter)
    monkeypatch.setattr(flows, "_cli", setup.cli)
    monkeypatch.setattr(flows, "_scan", setup.scan)
    source = flows._front(ROOT, tmp_path, "cases-only-v1", requirements=3)
    flows._cases_to_effective(ROOT, source)
    root, attempt_id = carried._answered(ROOT, source)
    carried._accepted_by_review(ROOT, root, attempt_id)
    for command in ("status", "finish", "report"):
        code, answer = recorder.cli(ROOT, "tools.run_pipeline", command, "--project", str(source["project"]), "--run", root.name)
        assert code in (0, 1), (command, answer)
    return {".skillsrc": "skillsrc", "docs/requirements.md": "docs"}


def inputs_path(tmp_path: Path, recorder: Recorder) -> dict[str, str]:
    """``ready`` and ``scan`` with ``--docs``, ``--reference`` and ``style.samples`` of ``.skillsrc``, then ``status``."""
    from tests.helpers_project import CSV, csv_project

    project = csv_project(tmp_path)
    manifest = json.loads((project / ".skillsrc").read_text(encoding="utf-8"))
    (project / ".skillsrc").write_text(json.dumps({**manifest, "style": {"samples": "qa/style.csv"}}, ensure_ascii=False), encoding="utf-8")
    (project / "qa").mkdir()
    (project / "qa" / "style.csv").write_bytes(CSV.encode("utf-8"))
    (project / "qa" / "ref.csv").write_bytes(CSV.encode("utf-8"))
    scope = ("--project", str(project), "--module", "python-pytest", "--docs", "docs/req.md", "--profile", "cases-only-v1", "--reference", "qa/ref.csv")
    code, ready = recorder.cli(ROOT, "tools.ready", *scope)
    assert code == 0, ready
    code, scanned = recorder.scan(ROOT, *scope)
    assert code == 0 and scanned.get("run_root"), scanned
    code, status = recorder.cli(ROOT, "tools.run_pipeline", "status", "--project", str(project), "--run", Path(scanned["run_root"]).name)
    assert code == 0, status
    return {".skillsrc": "skillsrc", "docs/req.md": "docs", "qa/ref.csv": "reference", "qa/style.csv": "style"}


def cases_path(tmp_path: Path, recorder: Recorder) -> dict[str, str]:
    """``scan --cases`` and ``prepare`` of the marker of the requirements (the CSV becomes requirements), twice, and ``status``."""
    from tests.helpers_project import csv_project

    project = csv_project(tmp_path)
    code, scanned = recorder.scan(ROOT, "--project", str(project), "--module", "python-pytest", "--cases", "cases/zephyr.csv", "--profile", "cases-only-v1")
    assert code == 0 and scanned["next"]["verb"] == "prepare", scanned
    run_root, stage = scanned["run_root"], scanned["next"]["stage"]
    for _ in range(2):  # the second is the repeat the code answers itself
        code, prepared = recorder.cli(ROOT, "tools.api", "prepare", "--run-root", run_root, "--stage", stage)
        assert code == 0, prepared
    code, status = recorder.cli(ROOT, "tools.run_pipeline", "status", "--project", str(project), "--run", Path(run_root).name)
    assert code == 0, status
    return {".skillsrc": "skillsrc", "cases/zephyr.csv": "cases"}


def measure(which: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **options: Any) -> tuple[Recorder, dict[str, str]]:
    _import_tools()
    counter = Counter(tmp_path / "project", **options)
    recorder = Recorder(counter)
    with counter.patched(monkeypatch):
        if which == "cases-only":
            inputs = cases_only_path(tmp_path, recorder, monkeypatch)
        elif which == "repeat":
            inputs = repeat_path(tmp_path, recorder, monkeypatch)
        elif which == "inputs":
            inputs = inputs_path(tmp_path, recorder)
        else:
            inputs = cases_path(tmp_path, recorder)
    return recorder, inputs


# ---- the ceilings: today's numbers (7e882039) -----------------------------------------------------------------------------

# A pair that is not here is 0.  'needed' marks the reads of a check of freshness: they stay when the others go.
# The reads of the journal by derive_state are left on purpose: a hit reads it, so a change of it inside a command is refused at the next step, not later.
READS_AT_MOST: dict[str, dict[tuple[str, str], int]] = {
    "cases": {
        ("prepare context-marker", "cases"): 1,
        ("prepare context-marker", "inventory"): 11,  # the frozen receipt is checked once for a command (_frozen_inventory); what is over one reads it for a view or a check of its own
        ("prepare context-marker", "journal"): 67,  # a confined read per derive_state (x51: the key of the cache) and the two full reads (needed)
        ("prepare context-marker", "project file"): 2,  # each inventory build and each context check by bytes (scan: the window, needed)
        ("prepare context-marker", "skillsrc"): 11,  # load_skillsrc x6 and raw readers (_skillsrc_paths, the binding, the frozen copy), one more per inventory walk
        ("scan", "cases"): 6,  # check_cases, the baseline and two inventory walks; + the walk of the plan of scan (a first scan: the run folder is not there, the plan cannot be the first build)
        ("scan", "inventory"): 7,  # the frozen receipt is checked once for a command (_frozen_inventory); what is over one reads it for a view or a check of its own
        ("scan", "journal"): 41,  # a confined read per derive_state (x18: the key of the cache) and the two full reads (needed)
        ("scan", "project file"): 10,  # each inventory build and each context check by bytes (scan: the window, needed); + the build and the context preview of the plan of scan
        ("scan", "skillsrc"): 45,  # load_skillsrc x11 and raw readers (_skillsrc_paths, the binding, the frozen copy), one more per inventory walk; + the plan of scan (tools.scan_plan) reads it before a run is made: no refusal leaves a run (x16 load_skillsrc, the walk, the context preview, the size of the documents)
        ("status", "cases"): 1,
        ("status", "inventory"): 2,  # the frozen receipt is checked once for a command (_frozen_inventory); what is over one reads it for a view or a check of its own
        ("status", "journal"): 28,  # a confined read per derive_state (x24: the key of the cache) and the two full reads (needed)
        ("status", "project file"): 2,  # each inventory build and each context check by bytes (scan: the window, needed)
        ("status", "skillsrc"): 8,  # load_skillsrc x3 and raw readers (_skillsrc_paths, the binding, the frozen copy), one more per inventory walk
    },
    "cases-only": {
        ("finish", "docs"): 3,  # inventory walks and context checks by bytes (drift: needed), label and code-map texts again; +1: the numbers of the document beside the requirements taken, for the word on the trust of the set (1.0)
        ("finish", "inventory"): 1,
        ("finish", "journal"): 82,  # a confined read per derive_state (x77: the key of the cache) and the two full reads (needed)
        ("finish", "project file"): 2,  # each inventory build and each context check by bytes (scan: the window, needed)
        ("finish", "skillsrc"): 6,  # load_skillsrc x0 and raw readers (_skillsrc_paths, the binding, the frozen copy), one more per inventory walk; +1: the setting of the template of Zephyr (0.10.1: the fields of Zephyr in the answer), read where it is said: a person puts it in after the run, no record holds it; +1: the numbers of the document beside the requirements taken, for the word on the trust of the set (1.0)
        ("prepare context-marker", "docs"): 3,  # inventory walks and context checks by bytes (drift: needed), label and code-map texts again
        ("prepare context-marker", "inventory"): 1,
        ("prepare context-marker", "journal"): 23,  # a confined read per derive_state (x16: the key of the cache) and the two full reads (needed)
        ("prepare context-marker", "project file"): 2,  # each inventory build and each context check by bytes (scan: the window, needed)
        ("prepare context-marker", "skillsrc"): 10,  # load_skillsrc x6 and raw readers (_skillsrc_paths, the binding, the frozen copy), one more per inventory walk
        ("prepare plan", "docs"): 2,  # inventory walks and context checks by bytes (drift: needed), label and code-map texts again
        ("prepare plan", "inventory"): 2,  # the frozen receipt is checked once for a command (_frozen_inventory); what is over one reads it for a view or a check of its own
        ("prepare plan", "journal"): 30,  # a confined read per derive_state (x27: the key of the cache) and the two full reads (needed)
        ("prepare plan", "project file"): 1,
        ("prepare plan", "skillsrc"): 1,
        ("prepare scope", "docs"): 2,  # the receipt binding of the marker (drift: needed) + the line of the document each requirement was taken from: the code finds a TBD there when the marker worded it away
        ("prepare scope", "inventory"): 1,
        ("prepare scope", "journal"): 10,  # a confined read per derive_state (x6: the key of the cache) and the two full reads (needed)
        ("prepare scope", "project file"): 1,
        ("prepare scope", "skillsrc"): 1,
        ("prepare tc-generator", "docs"): 1,
        ("prepare tc-generator", "inventory"): 1,
        ("prepare tc-generator", "journal"): 42,  # a confined read per derive_state (x31: the key of the cache) and the two full reads (needed); +2: whether the answer of a batch is a part taken beside others (its command says --follow, В14)
        ("prepare tc-generator", "project file"): 3,  # each inventory build and each context check by bytes (scan: the window, needed)
        ("prepare tc-generator", "skillsrc"): 12,  # load_skillsrc x6 and raw readers (_skillsrc_paths, the binding, the frozen copy), one more per inventory walk; +2: the frozen parts_at_once for the command of the batch (В14)
        ("prepare tc-reviewer", "docs"): 2,  # inventory walks and context checks by bytes (drift: needed), label and code-map texts again
        ("prepare tc-reviewer", "inventory"): 2,  # the frozen receipt is checked once for a command (_frozen_inventory); what is over one reads it for a view or a check of its own; the inventory view prepare writes and names for the reviewer (№ 26; needed)
        ("prepare tc-reviewer", "journal"): 105,  # a confined read per derive_state (x75: the key of the cache) and the two full reads (needed); the state is handed to the budget, the window stop reads the frozen limits of the run once; the name of the case at the publication reads the freeze of .skillsrc as the other readers do (N3, 0.10.1; needed): the attempt, the binding of its baseline, the check of a link, the digest of the file; the baseline for that view (№ 26; needed)
        ("prepare tc-reviewer", "project file"): 2,  # each inventory build and each context check by bytes (scan: the window, needed)
        ("prepare tc-reviewer", "skillsrc"): 17,  # load_skillsrc x9 and raw readers (_skillsrc_paths, the binding, the frozen copy), one more per inventory walk; the window stop: run_limits compares the file with the baseline (C5); the name of the case at the publication reads the freeze of .skillsrc as the other readers do (N3, 0.10.1; needed): the attempt, the binding of its baseline, the check of a link, the digest of the file
        ("ready", "docs"): 2,  # the one read of the request by the plan of scan and the walk of its inventory (was 5: check_docs, the walk, the task document scope, the parse of scan, the size)
        ("ready", "project file"): 4,  # each inventory build and each context check by bytes (scan: the window, needed)
        ("ready", "skillsrc"): 24,  # load_skillsrc x10 and raw readers (_skillsrc_paths, the binding, the frozen copy), one more per inventory walk; +1: the setting of the template of Zephyr (0.10.1: the fields of Zephyr in the answer), read where it is said: a person puts it in after the run, no record holds it
        ("report", "docs"): 2,  # inventory walks and context checks by bytes (drift: needed), label and code-map texts again
        ("report", "inventory"): 2,  # the frozen receipt is checked once for a command (_frozen_inventory); what is over one reads it for a view or a check of its own
        ("report", "journal"): 69,  # a confined read per derive_state (x77: the key of the cache) and the two full reads (needed); +2: the end of a set says whether «дополни набор» has something to write (В14) — the source read as scan --complement reads it
        ("report", "project file"): 1,
        ("report", "skillsrc"): 14,  # load_skillsrc x8 and raw readers (_skillsrc_paths, the binding, the frozen copy), one more per inventory walk; +1: the setting of the template of Zephyr (0.10.1: the fields of Zephyr in the answer), read where it is said: a person puts it in after the run, no record holds it
        ("scan", "docs"): 10,  # inventory walks and context checks by bytes (drift: needed), label and code-map texts again; + the walk of the plan of scan
        ("scan", "inventory"): 7,  # the frozen receipt is checked once for a command (_frozen_inventory); what is over one reads it for a view or a check of its own
        ("scan", "journal"): 41,  # a confined read per derive_state (x18: the key of the cache) and the two full reads (needed)
        ("scan", "project file"): 10,  # each inventory build and each context check by bytes (scan: the window, needed); + the build and the context preview of the plan of scan
        ("scan", "skillsrc"): 44,  # load_skillsrc x11 and raw readers (_skillsrc_paths, the binding, the frozen copy), one more per inventory walk; + the plan of scan (tools.scan_plan) reads it before a run is made: no refusal leaves a run
        ("status", "docs"): 3,  # inventory walks and context checks by bytes (drift: needed), label and code-map texts again
        ("status", "inventory"): 2,  # the frozen receipt is checked once for a command (_frozen_inventory); what is over one reads it for a view or a check of its own
        ("status", "journal"): 43,  # a confined read per derive_state (x41: the key of the cache) and the two full reads (needed)
        ("status", "project file"): 2,  # each inventory build and each context check by bytes (scan: the window, needed)
        ("status", "skillsrc"): 9,  # load_skillsrc x3 and raw readers (_skillsrc_paths, the binding, the frozen copy), one more per inventory walk
        ("submit context-marker", "docs"): 2,  # inventory walks and context checks by bytes (drift: needed), label and code-map texts again
        ("submit context-marker", "inventory"): 2,  # the frozen receipt is checked once for a command (_frozen_inventory); what is over one reads it for a view or a check of its own
        ("submit context-marker", "journal"): 41,  # a confined read per derive_state (x35: the key of the cache) and the two full reads (needed)
        ("submit context-marker", "project file"): 1,  # each inventory build and each context check by bytes (scan: the window, needed)
        ("submit context-marker", "skillsrc"): 10,  # load_skillsrc x6 and raw readers (_skillsrc_paths, the binding, the frozen copy), one more per inventory walk
        ("submit plan", "docs"): 4,  # inventory walks and context checks by bytes (drift: needed), label and code-map texts again
        ("submit plan", "inventory"): 2,  # the frozen receipt is checked once for a command (_frozen_inventory); what is over one reads it for a view or a check of its own
        ("submit plan", "journal"): 58,  # a confined read per derive_state (x44: the key of the cache) and the two full reads (needed)
        ("submit plan", "project file"): 3,  # each inventory build and each context check by bytes (scan: the window, needed)
        ("submit plan", "skillsrc"): 10,  # load_skillsrc x8 and raw readers (_skillsrc_paths, the binding, the frozen copy), one more per inventory walk
        ("submit scope", "docs"): 2,  # inventory walks and context checks by bytes (drift: needed), label and code-map texts again
        ("submit scope", "inventory"): 2,  # the frozen receipt is checked once for a command (_frozen_inventory); what is over one reads it for a view or a check of its own
        ("submit scope", "journal"): 36,  # a confined read per derive_state (x29: the key of the cache) and the two full reads (needed)
        ("submit scope", "project file"): 1,
        ("submit scope", "skillsrc"): 1,
        ("submit tc-generator", "docs"): 1,
        ("submit tc-generator", "inventory"): 3,  # the frozen receipt is checked once for a command (_frozen_inventory); what is over one reads it for a view or a check of its own
        ("submit tc-generator", "journal"): 47,  # a confined read per derive_state (x37: the key of the cache) and the two full reads (needed)
        ("submit tc-generator", "project file"): 1,
        ("submit tc-generator", "skillsrc"): 3,  # load_skillsrc x1 and raw readers (_skillsrc_paths, the binding, the frozen copy), one more per inventory walk
        ("submit tc-reviewer", "docs"): 2,  # +1: the numbers of the document beside the requirements taken, for the word on the trust of the set (1.0)
        ("submit tc-reviewer", "inventory"): 3,  # the frozen receipt is checked once for a command (_frozen_inventory); what is over one reads it for a view or a check of its own
        ("submit tc-reviewer", "journal"): 118,  # a confined read per derive_state (x108: the key of the cache) and the two full reads (needed); the name of the case at the publication reads the freeze of .skillsrc as the other readers do (N3, 0.10.1; needed): the attempt, the binding of its baseline, the check of a link, the digest of the file
        ("submit tc-reviewer", "project file"): 1,
        ("submit tc-reviewer", "skillsrc"): 12,  # load_skillsrc x4 and raw readers (_skillsrc_paths, the binding, the frozen copy), one more per inventory walk; the name of the case at the publication reads the freeze of .skillsrc as the other readers do (N3, 0.10.1; needed): the attempt, the binding of its baseline, the check of a link, the digest of the file; +1: the setting of the template of Zephyr (0.10.1: the fields of Zephyr in the answer), read where it is said: a person puts it in after the run, no record holds it; +1: the numbers of the document beside the requirements taken, for the word on the trust of the set (1.0)
    },
    "inputs": {
        ("ready", "docs"): 2,  # the one read of the request by the plan of scan and the walk of its inventory (was 5: check_docs, the walk, the task document scope, the parse of scan, the size)
        ("ready", "project file"): 4,  # each inventory build and each context check by bytes (scan: the window, needed)
        ("ready", "reference"): 3,  # the preflight and the plan of the context each read it, and the inventory walks
        ("ready", "skillsrc"): 24,  # load_skillsrc x10 and raw readers (_skillsrc_paths, the binding, the frozen copy), one more per inventory walk; +1: the setting of the template of Zephyr (0.10.1: the fields of Zephyr in the answer), read where it is said: a person puts it in after the run, no record holds it
        ("ready", "style"): 3,  # the preflight and the plan of the context each read it, and the inventory walks
        ("scan", "docs"): 10,  # inventory walks and context checks by bytes (drift: needed), label and code-map texts again; + the walk of the plan of scan
        ("scan", "inventory"): 7,  # the frozen receipt is checked once for a command (_frozen_inventory); what is over one reads it for a view or a check of its own
        ("scan", "journal"): 54,  # a confined read per derive_state (x23: the key of the cache) and the two full reads (needed)
        ("scan", "project file"): 10,  # each inventory build and each context check by bytes (scan: the window, needed); + the build and the context preview of the plan of scan
        ("scan", "reference"): 7,  # the preflight and the plan of the context each read it, and the inventory walks; + the walk and the context preview of the plan of scan
        ("scan", "skillsrc"): 44,  # load_skillsrc x11 and raw readers (_skillsrc_paths, the binding, the frozen copy), one more per inventory walk; + the plan of scan (tools.scan_plan) reads it before a run is made: no refusal leaves a run
        ("scan", "style"): 7,  # the preflight and the plan of the context each read it, and the inventory walks; + the walk and the context preview of the plan of scan
        ("status", "docs"): 4,  # inventory walks and context checks by bytes (drift: needed), label and code-map texts again
        ("status", "inventory"): 2,  # the frozen receipt is checked once for a command (_frozen_inventory); what is over one reads it for a view or a check of its own
        ("status", "journal"): 27,  # a confined read per derive_state (x23: the key of the cache) and the two full reads (needed)
        ("status", "project file"): 3,  # each inventory build and each context check by bytes (scan: the window, needed)
        ("status", "reference"): 1,
        ("status", "skillsrc"): 9,  # load_skillsrc x3 and raw readers (_skillsrc_paths, the binding, the frozen copy), one more per inventory walk
        ("status", "style"): 1,
    },
}

CALLS_AT_MOST: dict[str, dict[tuple[str, str], int]] = {
    "cases": {
        ("prepare context-marker", "_derive_state"): 4,  # a miss after each event the command appends
        ("prepare context-marker", "_events_full"): 2,  # the first and the final full read (needed)
        ("prepare context-marker", "derive_state"): 50,  # callers derive the state instead of taking it; a hit reads the journal again
        ("prepare context-marker", "load_skillsrc"): 6,  # each owner asks; the same bytes are parsed once for a command (parse_skillsrc_bytes)
        ("prepare context-marker", "parse_zephyr_csv"): 10,  # each reader parses the CSV bytes again
        ("prepare context-marker", "secret_rule"): 1,
        ("prepare context-marker", "secret_rule same text"): 1,
        ("scan", "_build_inventory"): 3,  # the second build by bytes (needed: the scan window); + the build of the plan of scan: the first build of the scan itself when .skillsrc and .pilot-runs are there (a second scan: 2), a first scan builds it again
        ("scan", "_derive_state"): 4,  # a miss after each event the command appends
        ("scan", "_events_full"): 2,  # the first and the final full read (needed)
        ("scan", "derive_state"): 18,  # callers derive the state instead of taking it; a hit reads the journal again
        ("scan", "load_skillsrc"): 16,  # each owner asks; the same bytes are parsed once for a command (parse_skillsrc_bytes); + the stages of the plan of scan (the file, the module, the size of the documents, the budget of the context)
        ("scan", "parse_zephyr_csv"): 1,
        ("scan", "secret_rule"): 2,  # each file of the inputs
        ("scan", "secret_rule same text"): 2,  # the preflight and the plan check the same file again
        ("status", "_build_inventory"): 1,
        ("status", "_derive_state"): 1,
        ("status", "_events_full"): 2,  # the first and the final full read (needed)
        ("status", "derive_state"): 24,  # callers derive the state instead of taking it; a hit reads the journal again
        ("status", "load_skillsrc"): 3,  # each owner asks; the same bytes are parsed once for a command (parse_skillsrc_bytes)
    },
    "cases-only": {
        ("finish", "_build_inventory"): 1,
        ("finish", "_derive_state"): 4,  # a miss after each event the command appends
        ("finish", "_events_full"): 2,  # the first and the final full read (needed)
        ("finish", "derive_state"): 66,  # callers derive the state instead of taking it; a hit reads the journal again
        ("prepare context-marker", "_derive_state"): 2,  # a miss after each event the command appends
        ("prepare context-marker", "_events_full"): 2,  # the first and the final full read (needed)
        ("prepare context-marker", "derive_state"): 15,  # callers derive the state instead of taking it; a hit reads the journal again
        ("prepare context-marker", "load_skillsrc"): 6,  # each owner asks; the same bytes are parsed once for a command (parse_skillsrc_bytes)
        ("prepare plan", "_derive_state"): 1,
        ("prepare plan", "_events_full"): 2,  # the first and the final full read (needed)
        ("prepare plan", "derive_state"): 26,  # callers derive the state instead of taking it; a hit reads the journal again
        ("prepare scope", "_derive_state"): 1,
        ("prepare scope", "_events_full"): 2,  # the first and the final full read (needed)
        ("prepare scope", "derive_state"): 6,  # callers derive the state instead of taking it; a hit reads the journal again (C12: the draft of the questions takes the state of the step)
        ("prepare tc-generator", "_derive_state"): 3,  # a miss after each event the command appends
        ("prepare tc-generator", "_events_full"): 2,  # the first and the final full read (needed)
        ("prepare tc-generator", "derive_state"): 30,  # callers derive the state instead of taking it; a hit reads the journal again; +2: the command of a batch asks for the parts of the run (В14)
        ("prepare tc-generator", "load_skillsrc"): 6,  # each owner asks; the same bytes are parsed once for a command (parse_skillsrc_bytes); +1: the frozen parts_at_once for the command of a batch (В14)
        ("prepare tc-reviewer", "_derive_state"): 7,  # a miss after each event the command appends
        ("prepare tc-reviewer", "_events_full"): 2,  # the first and the final full read (needed)
        ("prepare tc-reviewer", "derive_state"): 77,  # callers derive the state instead of taking it; a hit reads the journal again; the state is handed to the budget, run_limits of the window stop (C5) derives the frozen baseline once; the name of the case at the publication reads the freeze of .skillsrc as the other readers do (N3, 0.10.1; needed): the attempt, the binding of its baseline, the check of a link, the digest of the file; the frozen baseline for the inventory view of the reviewer (№ 26; needed)
        ("prepare tc-reviewer", "load_skillsrc"): 9,  # each owner asks; the same bytes are parsed once for a command (parse_skillsrc_bytes); run_limits of the window stop (C5): the file against the baseline of the run; the setting of the name of a case (C9): the receipt of the candidate says how its CSV is built, once for the command
        ("ready", "_build_inventory"): 1,
        ("ready", "load_skillsrc"): 11,  # each owner asks; the same bytes are parsed once for a command (parse_skillsrc_bytes); +1: the setting of the template of Zephyr (0.10.1: the fields of Zephyr in the answer), read where it is said: a person puts it in after the run, no record holds it
        ("finish", "load_skillsrc"): 2,  # the setting of the template of Zephyr, read where the fields are said (0.10.1): a person puts it in after the run, no record holds it; +1: the numbers of the document beside the requirements taken, for the word on the trust of the set (1.0)
        ("ready", "parse_zephyr_csv"): 1,  # each reader parses the CSV bytes again
        ("report", "_derive_state"): 1,
        ("report", "_events_full"): 2,  # the first and the final full read (needed)
        ("report", "derive_state"): 65,  # callers derive the state instead of taking it; a hit reads the journal again; +2: the end of a set says whether «дополни набор» has something to write (В14) — the source read as scan --complement reads it
        ("report", "load_skillsrc"): 9,  # each owner asks; the same bytes are parsed once for a command (parse_skillsrc_bytes); +1: the setting of the template of Zephyr (0.10.1: the fields of Zephyr in the answer), read where it is said: a person puts it in after the run, no record holds it
        ("scan", "_build_inventory"): 3,  # the second build by bytes (needed: the scan window); + the build of the plan of scan: the first build of the scan itself when .skillsrc and .pilot-runs are there (a second scan: 2), a first scan builds it again
        ("scan", "_derive_state"): 4,  # a miss after each event the command appends
        ("scan", "_events_full"): 2,  # the first and the final full read (needed)
        ("scan", "derive_state"): 18,  # callers derive the state instead of taking it; a hit reads the journal again
        ("scan", "load_skillsrc"): 17,  # each owner asks; the same bytes are parsed once for a command (parse_skillsrc_bytes); + the stages of the plan of scan (the file, the module, the size of the documents, the budget of the context)
        ("scan", "parse_zephyr_csv"): 1,
        ("status", "_build_inventory"): 1,
        ("status", "_derive_state"): 1,
        ("status", "_events_full"): 2,  # the first and the final full read (needed)
        ("status", "derive_state"): 39,  # callers derive the state instead of taking it; a hit reads the journal again
        ("status", "load_skillsrc"): 3,  # each owner asks; the same bytes are parsed once for a command (parse_skillsrc_bytes)
        ("submit context-marker", "_derive_state"): 2,  # a miss after each event the command appends
        ("submit context-marker", "_events_full"): 2,  # the first and the final full read (needed)
        ("submit context-marker", "derive_state"): 33,  # callers derive the state instead of taking it; a hit reads the journal again
        ("submit context-marker", "load_skillsrc"): 6,  # each owner asks; the same bytes are parsed once for a command (parse_skillsrc_bytes)
        ("submit plan", "_derive_state"): 4,  # a miss after each event the command appends
        ("submit plan", "_events_full"): 2,  # the first and the final full read (needed)
        ("submit plan", "derive_state"): 42,  # callers derive the state instead of taking it; a hit reads the journal again
        ("submit plan", "load_skillsrc"): 8,  # each owner asks; the same bytes are parsed once for a command (parse_skillsrc_bytes)
        ("submit scope", "_derive_state"): 2,  # a miss after each event the command appends
        ("submit scope", "_events_full"): 2,  # the first and the final full read (needed)
        ("submit scope", "derive_state"): 28,  # callers derive the state instead of taking it; a hit reads the journal again
        ("submit tc-generator", "_derive_state"): 2,  # a miss after each event the command appends
        ("submit tc-generator", "_events_full"): 2,  # the first and the final full read (needed)
        ("submit tc-generator", "derive_state"): 36,  # callers derive the state instead of taking it; a hit reads the journal again
        ("submit tc-generator", "load_skillsrc"): 1,
        ("submit tc-reviewer", "_derive_state"): 4,  # a miss after each event the command appends
        ("submit tc-reviewer", "_events_full"): 2,  # the first and the final full read (needed)
        ("submit tc-reviewer", "derive_state"): 102,  # callers derive the state instead of taking it; a hit reads the journal again; the name of the case at the publication reads the freeze of .skillsrc as the other readers do (N3, 0.10.1; needed): the attempt, the binding of its baseline, the check of a link, the digest of the file
        ("submit tc-reviewer", "load_skillsrc"): 6,  # each owner asks; the same bytes are parsed once for a command (parse_skillsrc_bytes); the setting of the name of a case (C9): the receipt of the set a review publishes, once for the command; +1: the setting of the template of Zephyr (0.10.1: the fields of Zephyr in the answer), read where it is said: a person puts it in after the run, no record holds it; +1: the numbers of the document beside the requirements taken, for the word on the trust of the set (1.0)
    },
    "inputs": {
        ("ready", "_build_inventory"): 1,
        ("ready", "load_skillsrc"): 11,  # each owner asks; the same bytes are parsed once for a command (parse_skillsrc_bytes); +1: the setting of the template of Zephyr (0.10.1: the fields of Zephyr in the answer), read where it is said: a person puts it in after the run, no record holds it
        ("ready", "parse_zephyr_csv"): 3,  # each reader parses the CSV bytes again
        ("ready", "secret_rule"): 2,  # each file of the inputs
        ("ready", "secret_rule same text"): 1,
        ("scan", "_build_inventory"): 3,  # the second build by bytes (needed: the scan window); + the build of the plan of scan: the first build of the scan itself when .skillsrc and .pilot-runs are there (a second scan: 2), a first scan builds it again
        ("scan", "_derive_state"): 6,  # a miss after each event the command appends
        ("scan", "_events_full"): 2,  # the first and the final full read (needed)
        ("scan", "derive_state"): 23,  # callers derive the state instead of taking it; a hit reads the journal again
        ("scan", "load_skillsrc"): 17,  # each owner asks; the same bytes are parsed once for a command (parse_skillsrc_bytes); + the stages of the plan of scan (the file, the module, the size of the documents, the budget of the context)
        ("scan", "parse_zephyr_csv"): 5,  # each reader parses the CSV bytes again
        ("scan", "secret_rule"): 4,  # each file of the inputs
        ("scan", "secret_rule same text"): 2,  # the preflight and the plan check the same file again
        ("status", "_build_inventory"): 1,
        ("status", "_derive_state"): 1,
        ("status", "_events_full"): 2,  # the first and the final full read (needed)
        ("status", "derive_state"): 23,  # callers derive the state instead of taking it; a hit reads the journal again
        ("status", "load_skillsrc"): 3,  # each owner asks; the same bytes are parsed once for a command (parse_skillsrc_bytes)
    },
}


# A repeat that carries two cases and writes one anew (``repeat_path``): the commands that name the earlier set.  ``finish`` takes the state of the journal once
# for the line of the earlier set (``carry_state``): the number of the earlier run no longer reads it once more.
READS_AT_MOST["repeat"] = {
    ("finish", "docs"): 3,  # inventory walks and context checks by bytes (drift: needed), label and code-map texts again; +1: the numbers of the document beside the requirements taken, for the word on the trust of the set (1.0)
    ("finish", "inventory"): 1,
    ("finish", "journal"): 98,  # a confined read per derive_state (the key of the cache) and the two full reads (needed); I6-b: finish gives the line of the outcome the state it read, so one read less; +6: the rows on Zephyr name the earlier cases by their numbers (1.0): the journal of the run they are of is read
    ("finish", "project file"): 2,  # each inventory build and each context check by bytes (scan: the window, needed)
    ("finish", "skillsrc"): 6,  # load_skillsrc and raw readers (_skillsrc_paths, the binding, the frozen copy), one more per inventory walk; +1: the setting of the template of Zephyr (0.10.1: the fields of Zephyr in the answer), read where it is said: a person puts it in after the run, no record holds it; +1: the numbers of the document beside the requirements taken, for the word on the trust of the set (1.0)
    ("report", "docs"): 2,  # inventory walks and context checks by bytes (drift: needed), label and code-map texts again
    ("report", "inventory"): 3,  # the frozen receipt is checked once for a command (_frozen_inventory); what is over one reads it for a view or a check of its own
    ("report", "journal"): 92,  # a confined read per derive_state (the key of the cache) and the two full reads (needed); +2: the end of a set says whether «дополни набор» has something to write (В14) — the source read as scan --complement reads it; +2: the rows on what to load — the receipt of the carry and the day the earlier run ended; +3: the rows on Zephyr name the earlier cases by their numbers (1.0): the journal of the run they are of is read
    ("report", "project file"): 1,  # each inventory build and each context check by bytes (scan: the window, needed)
    ("report", "skillsrc"): 14,  # load_skillsrc and raw readers (_skillsrc_paths, the binding, the frozen copy), one more per inventory walk; +1: the setting of the template of Zephyr (0.10.1: the fields of Zephyr in the answer), read where it is said: a person puts it in after the run, no record holds it
    ("status", "docs"): 3,  # inventory walks and context checks by bytes (drift: needed), label and code-map texts again; +1: the numbers of the document beside the requirements taken, for the word on the trust of the set (1.0)
    ("status", "inventory"): 2,  # the frozen receipt is checked once for a command (_frozen_inventory); what is over one reads it for a view or a check of its own
    ("status", "journal"): 53,  # a confined read per derive_state (the key of the cache) and the two full reads (needed); +6: the rows on Zephyr name the earlier cases by their numbers (1.0): the journal of the run they are of is read
    ("status", "project file"): 2,  # each inventory build and each context check by bytes (scan: the window, needed)
    ("status", "skillsrc"): 6,  # load_skillsrc and raw readers (_skillsrc_paths, the binding, the frozen copy), one more per inventory walk; +1: the setting of the template of Zephyr (0.10.1: the fields of Zephyr in the answer), read where it is said: a person puts it in after the run, no record holds it; +1: the numbers of the document beside the requirements taken, for the word on the trust of the set (1.0)
}
CALLS_AT_MOST["repeat"] = {
    ("finish", "_build_inventory"): 1,
    ("finish", "_derive_state"): 5,  # a miss after each event the command appends; +1: the rows on Zephyr name the earlier cases by their numbers (1.0): the journal of the run they are of is read
    ("finish", "_events_full"): 4,  # the first and the final full read (needed); +2: the rows on Zephyr name the earlier cases by their numbers (1.0): the journal of the run they are of is read
    ("finish", "derive_state"): 78,  # callers derive the state instead of taking it; a hit reads the journal again; finish takes the state once for the line of the earlier set (C16b); +3: the rows on Zephyr name the earlier cases by their numbers (1.0): the journal of the run they are of is read
    ("report", "_derive_state"): 2,  # a miss after each event the command appends
    ("report", "_events_full"): 4,  # the first and the final full read (needed)
    ("report", "derive_state"): 82,  # callers derive the state instead of taking it; a hit reads the journal again; +2: the end of a set says whether «дополни набор» has something to write (В14) — the source read as scan --complement reads it; +1: the receipt of the carry, for the rows on what to load; +3: the rows on Zephyr name the earlier cases by their numbers (1.0): the journal of the run they are of is read
    ("report", "load_skillsrc"): 9,  # each owner asks; the same bytes are parsed once for a command (parse_skillsrc_bytes); +1: the setting of the template of Zephyr (0.10.1: the fields of Zephyr in the answer), read where it is said: a person puts it in after the run, no record holds it
    ("finish", "load_skillsrc"): 2,  # the setting of the template of Zephyr, read where the fields are said (0.10.1): a person puts it in after the run, no record holds it; +1: the numbers of the document beside the requirements taken, for the word on the trust of the set (1.0)
    ("status", "load_skillsrc"): 2,  # the setting of the template of Zephyr, read where the fields are said (0.10.1): a person puts it in after the run, no record holds it; +1: the numbers of the document beside the requirements taken, for the word on the trust of the set (1.0)
    ("status", "_build_inventory"): 1,
    ("status", "_derive_state"): 2,  # a miss after each event the command appends; +1: the rows on Zephyr name the earlier cases by their numbers (1.0): the journal of the run they are of is read
    ("status", "_events_full"): 4,  # the first and the final full read (needed); +2: the rows on Zephyr name the earlier cases by their numbers (1.0): the journal of the run they are of is read
    ("status", "derive_state"): 45,  # callers derive the state instead of taking it; a hit reads the journal again; +3: the rows on Zephyr name the earlier cases by their numbers (1.0): the journal of the run they are of is read
}


@pytest.fixture(scope="module")
def measured(tmp_path_factory: pytest.TempPathFactory) -> dict[str, tuple[Recorder, dict[str, str]]]:
    """Each path once for both tests: the cases-only path alone takes about half a minute."""
    found = {}
    for which in sorted(READS_AT_MOST):
        with pytest.MonkeyPatch.context() as monkeypatch:
            found[which] = measure(which, tmp_path_factory.mktemp(which.replace("-", "")), monkeypatch)
    return found


def _over_and_under(found: dict[tuple[str, str], int], ceilings: dict[tuple[str, str], int]) -> tuple[dict, dict]:
    over = {pair: (times, ceilings.get(pair, 0)) for pair, times in found.items() if times > ceilings.get(pair, 0)}
    under = {pair: (found.get(pair, 0), most) for pair, most in ceilings.items() if found.get(pair, 0) < most}
    return over, under


@pytest.mark.parametrize("which", sorted(READS_AT_MOST))
def test_a_command_reads_its_inputs_no_more_times_than_today(which: str, measured: dict) -> None:
    over, under = _over_and_under(reads_by_kind(*measured[which]), READS_AT_MOST[which])
    assert not over, f"more reads than the table allows, (found, ceiling): {over}; a new repeat: read the input once and hand it on, or name the check of freshness that needs it and raise the number with its reason"
    assert not under, f"fewer reads than the table says, (found, ceiling): {under}; lower the number in READS_AT_MOST to the found one in this commit"


@pytest.mark.parametrize("which", sorted(CALLS_AT_MOST))
def test_a_command_calls_the_costly_steps_no_more_times_than_today(which: str, measured: dict) -> None:
    over, under = _over_and_under(calls_of(measured[which][0]), CALLS_AT_MOST[which])
    assert not over, f"more calls than the table allows, (found, ceiling): {over}; a new repeat: take the result once and hand it on, or name the check that needs it and raise the number with its reason"
    assert not under, f"fewer calls than the table says, (found, ceiling): {under}; lower the number in CALLS_AT_MOST to the found one in this commit"
