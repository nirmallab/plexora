"""Two small faults of 2027-01-01: the stress runner called a switch that is gone, and the second look of a hypothesis
whose step was since removed logged a KeyError."""

from __future__ import annotations

import inspect

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import assistant, review, secondlook  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402, F401


def test_the_runner_sets_the_second_reading_through_the_assistants_settings(world):  # noqa: F811
    from tools import stress_runner

    source = inspect.getsource(stress_runner.one)
    assert "reading.switch" not in source and 'configure({"second_reading"' in source
    assistant.service(world.id).configure({"second_reading": False})
    assert not review.on(world.id)
    assistant.service(world.id).configure({"second_reading": True})
    assert review.on(world.id)


def test_a_step_that_is_gone_has_nothing_behind_it(world):  # noqa: F811
    assert secondlook.of(world.id, "c_gone", whole=True) == []
