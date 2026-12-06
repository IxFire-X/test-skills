"""The license: a file of the root that the manifest and every delivery carry (v0.9, the day of the release).

The text is the one the main branch already holds, byte for byte: the pull request of this line into main must meet no file added on both
sides with different content.  The pack registry names it (``ROOT_FILES``), so the manifest and the delivery list of every profile carry it.
"""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

import pytest

from tools import pack_registry
from tools.release_manifest import delivery_files

ROOT = Path(__file__).resolve().parents[1]
MAIN_BLOB = "9acf5ec52aa24f4de91664536780551f683ab176"  # Git's blob id of LICENSE in main: sha1 of "blob <size>\0" and the bytes


def _blob_id(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _git(repo: Path, *arguments: str) -> None:
    subprocess.run(["git", "-c", "safe.directory=*", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.autocrlf=false", "-C", str(repo), *arguments],
                   check=True, capture_output=True)


def test_the_license_is_byte_for_byte_the_one_main_holds() -> None:
    data = (ROOT / "LICENSE").read_bytes()
    assert _blob_id(data) == MAIN_BLOB
    assert data.startswith(b"MIT License\n") and b"\r" not in data


def test_the_registry_names_the_license_so_the_manifest_and_every_profile_carry_it() -> None:
    assert "LICENSE" in pack_registry.ROOT_FILES
    paths = [row["path"] for row in pack_registry.registry_rows(ROOT)]
    assert "LICENSE" in paths
    for profile in pack_registry.PROFILES:
        assert "LICENSE" in pack_registry.profile_paths(paths, profile)


@pytest.mark.parametrize("profile", pack_registry.PROFILES)
def test_the_delivery_list_of_every_profile_has_the_license(tmp_path: Path, profile: str) -> None:
    (tmp_path / "LICENSE").write_text("MIT License\n", encoding="utf-8")  # its own text: the list is judged by the name, not by the bytes
    (tmp_path / "README.md").write_text("x\n", encoding="utf-8")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "x")
    assert "LICENSE" in delivery_files(tmp_path, profile)
