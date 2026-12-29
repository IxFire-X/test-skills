"""The frame of the timing probes: a budget of processor seconds holds as written on the machine it was set on, grows with the pace of a slower
or a loaded one, and grows no further than SLOWEST times."""
import pytest

from tests import test_hunt8_d6_regex_time as frame

BURN = """
def run():
    started = time.process_time()
    while time.process_time() - started < %r:
        pass
"""


@pytest.mark.parametrize("pace_here, burn, passes", [
    (1e6, 0.0, True),  # as fast as where the budgets were set: a probe within its budget
    (1e6, 0.4, False),  # and one past it
    (1e-6, 0.4, True),  # slower: the budget grows
    (1e-6, 1.2, False),  # but no further than SLOWEST times
])
def test_a_budget_follows_the_pace_of_the_machine(monkeypatch: pytest.MonkeyPatch, pace_here: float, burn: float, passes: bool) -> None:
    monkeypatch.setattr(frame, "PACE_HERE", pace_here)
    if passes:
        frame._time(BURN % burn, 0.2)
    else:
        with pytest.raises(AssertionError):
            frame._time(BURN % burn, 0.2)
