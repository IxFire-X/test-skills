"""The day of a run is said by the clock of the person: the journal writes UTC, and a run that ends at 23:30 UTC ends the next day east of Greenwich (at night the fork of a second run and
the report called the earlier run yesterday's).  The moment and the time zone are set here (``TZ``, read by a process of its own): the clock of the machine decides nothing."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
LATE, NOON = "2026-12-28T23:30:00.000000Z", "2026-12-28T12:00:00.000000Z"
EAST, GREENWICH = "MSK-3", "UTC0"  # three hours ahead of UTC, and UTC itself
SAID = """
import sys
from pathlib import Path
from tools import pult, run_receipts, run_report
from tools.carry import ended_on
run, moment, date = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
run_receipts.read_attempt_receipt = lambda *args: {"record": {"header": {"metadata": {"date": date}}}}
print(ended_on(run.parent, run), pult._date({}, {"started_at": moment}), run_report._header_date_note(run, "attempt", [{"observed_at": moment}], []) is None, sep="|")
"""


@pytest.mark.parametrize(("moment", "zone", "day"), [(LATE, EAST, "29.12.2026"), (LATE, GREENWICH, "28.12.2026"), (NOON, EAST, "28.12.2026"), (NOON, GREENWICH, "28.12.2026")],
                         ids=["the next day already", "late at Greenwich", "noon in the east", "noon at Greenwich"])
def test_the_day_of_a_run_is_the_day_of_the_person(tmp_path: Path, moment: str, zone: str, day: str) -> None:
    run = tmp_path / "run"
    run.mkdir()
    (run / "events.jsonl").write_text(json.dumps({"observed_at": moment}) + "\n", encoding="utf-8")
    header = "-".join(reversed(day.split(".")))  # the date a plan of this run writes into its document
    done = subprocess.run([sys.executable, "-B", "-c", SAID, str(run), moment, header], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                          env={**os.environ, "TZ": zone, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"})
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == f"{day}|{day}|True", done.stdout
