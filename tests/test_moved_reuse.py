"""The folder of the project was moved after an accepted run: nothing is offered from that run, and a refusal says so (№ 291)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from tests import test_profile_flows as flows
from tests.test_carry_flow import _lines, _plan_from, _repeat
from tests.test_pack_profile import copy_profile
from tools import model_inputs
from tools.json_cli import error_fields

SAID = "папку проекта переносили, кейсы прежнего прогона не переносятся"


@pytest.fixture(scope="module")
def pack(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return copy_profile(tmp_path_factory.mktemp("moved") / "pack", "cases-only")


@pytest.fixture(scope="module")
def moved(pack: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    """An accepted run, the folder of its project copied elsewhere, and there a repeat that waits for its plan."""
    source = flows._front(pack, tmp_path_factory.mktemp("moved-source"), "cases-only-v1", requirements=3)
    flows._cases_to_effective(pack, source)
    project = tmp_path_factory.mktemp("moved-here") / "project"
    shutil.copytree(source["project"], project)
    here = {**source, "project": project}
    return {"source": source, "project": project, "root": _repeat(pack, here, _lines())[0]}


def test_status_offers_no_run_made_in_another_folder(pack: Path, moved: dict) -> None:
    status = flows._status(pack, moved["project"], moved["root"].name, "generator", "prepare")
    assert "--reuse-from" not in status["next_command"] and status["carry_reason"] == SAID, status


def test_a_reuse_of_a_run_made_in_another_folder_says_so_and_not_that_a_file_is_spoilt(pack: Path, moved: dict) -> None:
    code, said = _plan_from(pack, moved["root"], moved["source"])
    assert code != 0 and said["code"] == "REUSE_SOURCE_INVALID", said
    assert said["human"].lower().startswith(SAID) and "повреж" not in said["human"] + said["fix"] and "без --reuse-from" in said["fix"], said


@pytest.mark.parametrize("folder", ["C:/pay", "C:/Users/Ivanova/IdeaProjects/internet-bank/payments-service"], ids=["short", "long"])
def test_the_way_out_of_a_reuse_is_its_own_and_no_piece_of_the_advice_it_quotes(folder: str) -> None:
    def read() -> None:
        raise ValueError(f"PROJECT_MOVED: проект перенесён: прогон создан в {folder}, сейчас проект в {folder}-2; fix: команды tools.api работают только там, где создан прогон")

    with pytest.raises(ValueError) as refused:
        model_inputs._strict("0" * 32, "events.jsonl", read)
    said = error_fields(refused.value)
    assert "без --reuse-from" in said["fix"] and folder in said["message"] and "tools.api" not in said["message"], said
