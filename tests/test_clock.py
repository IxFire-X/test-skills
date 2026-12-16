"""The one form of a moment the pack writes (C6, Б5): UTC, microseconds, ``Z``."""

from __future__ import annotations

import re
from datetime import timedelta

from tools.clock import parse_z, utc_now_z


def test_now_is_utc_to_the_microsecond_with_z() -> None:
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z", utc_now_z())


def test_a_written_moment_reads_back_as_utc() -> None:
    assert parse_z(utc_now_z()).utcoffset() == timedelta(0)


def test_ran_at_of_a_rejection_before_the_start_is_the_clock_form() -> None:
    from pathlib import Path

    from tools import run_tests
    from tools.schema_validation import diagnostic

    source = {"document_id": "TCDOC-1", "revision": 1, "source_digest": "sha256:" + "1" * 64}
    report = run_tests._report("NOT_RUNNABLE", Path("."), "java", source, "sha256:" + "0" * 64, "sha256:" + "0" * 64, [diagnostic("/attempt", "RUNNER_ATTEMPT_SCOPE", "x")])
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z", report["ran_at"])
