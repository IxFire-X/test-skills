"""v0.9: the page «Какие требования дают хорошие кейсы» — in both deliveries, word for word as the user approved it on 05.12, with the paragraph about requirements.md as shown to the user the same day."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from tools import pack_registry

ROOT = Path(__file__).resolve().parents[1]
PAGE = "REQUIREMENTS-GUIDE.md"
APPROVED = "eaedfb7b954e660ecf615c6c561ac9fcd53a2080b302f07c603efd91f7f9424e"  # SHA-256 of the approved text, line ends LF; the row of «TBD» says the pause of v0.10


def test_the_page_is_the_approved_text() -> None:
    assert hashlib.sha256((ROOT / PAGE).read_text(encoding="utf-8").encode("utf-8")).hexdigest() == APPROVED


@pytest.mark.parametrize("profile", ["cases-only", "mode-b"])
def test_the_page_is_in_the_delivery(profile: str) -> None:
    paths = [row["path"] for row in pack_registry.registry_rows(ROOT)]
    assert PAGE in pack_registry.profile_paths(paths, profile)


@pytest.mark.parametrize("name", ["README.md", "QUICKSTART.md"])
def test_the_way_in_leads_to_the_page(name: str) -> None:
    assert f"[{PAGE}]({PAGE})" in (ROOT / name).read_text(encoding="utf-8")
