"""The workflow of the repository (``.github/workflows/portable.yml``) keeps what the review of the gates decided; read as text, no YAML library."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = (ROOT / ".github" / "workflows" / "portable.yml").read_text(encoding="utf-8")
REQUIREMENTS = (ROOT / ".github" / "requirements-ci.txt").read_text(encoding="utf-8")


def test_a_push_has_a_group_of_its_own_and_only_a_pull_request_run_is_cancelled() -> None:
    group = re.search(r"^\s+group: (.+)$", WORKFLOW, re.MULTILINE).group(1)
    assert "github.event.pull_request.number" in group and group.endswith("|| github.sha }}")  # a push to the branch of a version is told by its commit
    assert group.count("github.ref ") == 0 and "(contains(github.ref_name, '-') && github.ref)" in group  # by its name only a working branch («v1-vhod»), nothing is released from it
    assert "cancel-in-progress: ${{ github.event_name == 'pull_request' }}" in WORKFLOW


def test_the_branches_that_start_a_run_are_main_and_the_versions() -> None:
    assert re.search(r"push:\n\s+branches: \[main, 'v0\[0-9\]\*', 'v1\*'\]", WORKFLOW)


def test_the_gate_runs_in_four_processes() -> None:
    assert "python -m tools.ci_gate --root . --jobs 4" in WORKFLOW


def test_what_the_gate_needs_is_installed_by_hash_from_both_files() -> None:
    assert "python -m pip install --require-hashes -r requirements-dev.txt -r .github/requirements-ci.txt" in WORKFLOW


def test_every_requirement_of_the_ci_file_is_pinned_and_has_a_hash() -> None:
    entries = re.findall(r"^([A-Za-z0-9_.-]+)==([0-9][^ \\]*) \\\n((?:\s+--hash=sha256:[0-9a-f]{64} ?\\?\n?)+)", REQUIREMENTS, re.MULTILINE)
    assert sorted(name for name, _version, _hashes in entries) == ["execnet", "pytest-xdist"]


def test_every_action_is_pinned_by_a_commit() -> None:
    uses = re.findall(r"^\s+- uses: (\S+)", WORKFLOW, re.MULTILINE)
    assert uses and all(re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", name) for name in uses)


def test_the_matrix_has_the_three_pythons_of_the_package_on_linux_and_one_on_windows() -> None:
    rows = re.findall(r"- os: (\S+)\n\s+python: '([0-9.]+)'", WORKFLOW)
    assert rows == [("ubuntu-24.04", "3.11"), ("ubuntu-24.04", "3.12"), ("ubuntu-24.04", "3.13"), ("windows-latest", "3.12")]
