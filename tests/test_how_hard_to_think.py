"""Effort reaches the call, and only where the model takes it.

A harness that wants a cheap stage to think less has two ways to ask. The old
way is prose: tell the model the task is small, or tell it the task is
IMPORTANT when it is not. That signal is uncalibrated, it costs tokens to
send, and it lands in the same channel as the work.

The front door is `output_config.effort`. Omitting it means `high`, which is
right for a station that writes a commit and wrong for one that greps a file
listing.

The reason this has a test: the parameter fails in two directions and neither
is visible from the loop. Haiku 4.5 returns a 400 for it, so a stage pointed
at the cheap model with an effort set would fail every call, and that reads as
an outage rather than a configuration mistake. In the other direction a
dropped parameter changes nothing anyone can see, it just quietly bills for
`high` on work that did not need it.
"""

import inspect

import pytest

from drydock.agent import EFFORT_MODELS, JUDGEMENT, LOOKUP, Agent, effort_for


def test_the_cheap_model_is_not_offered_effort() -> None:
    # Haiku 4.5 rejects output_config.effort outright.
    assert LOOKUP not in EFFORT_MODELS


def test_the_judgement_model_takes_effort() -> None:
    assert JUDGEMENT in EFFORT_MODELS


def test_an_agent_defaults_to_the_model_default() -> None:
    # None, not "high": the default belongs to the API, not to a copy of it
    # here that can drift.
    assert Agent(name="a", system="s").effort is None


@pytest.mark.parametrize("model", sorted(EFFORT_MODELS))
@pytest.mark.parametrize("level", ["low", "medium", "high", "xhigh", "max"])
def test_effort_is_sent_when_asked_for_and_supported(model: str, level: str) -> None:
    assert effort_for(model, level) == {"output_config": {"effort": level}}


def test_effort_is_dropped_on_a_model_that_rejects_it() -> None:
    assert effort_for(LOOKUP, "low") == {}


def test_nothing_is_sent_when_no_effort_is_asked_for() -> None:
    assert effort_for(JUDGEMENT, None) == {}
    assert effort_for(JUDGEMENT, "") == {}


def test_the_loop_actually_spreads_what_it_built() -> None:
    # The dict is useless if run() builds it and then forgets to pass it on.
    source = inspect.getsource(Agent.run)
    assert "effort_for(" in source
    assert "**extra" in source
