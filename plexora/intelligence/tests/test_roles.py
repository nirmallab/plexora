"""Each role is one gateway task, and its instructions are short."""

from __future__ import annotations

import re

import pytest

from plexora.intelligence import roles


def test_each_role_is_one_task():
    assert {r: roles.task_for(r) for r in roles.ROLES} == {
        "analyst": "plexora.chat.turn", "reader": "plexora.chat.reading", "scout": "plexora.chat.ideas",
        "reviewer": "plexora.chat.critic"}
    assert roles.task_for("reviewer", product="other") == "other.chat.critic"
    with pytest.raises(ValueError):
        roles.task_for("critic")


def test_a_role_s_task_is_named_the_way_the_gateway_takes_it():
    wire = pytest.importorskip("spatialagents.wire")
    for role in roles.ROLES:
        assert wire.task_id("plexora", roles.task_for(role)) == wire.task_id("plexora", roles.TASKS[role])


@pytest.mark.parametrize("role", ["reviewer", "reader", "scout"])
def test_instructions_are_short_and_say_that_what_is_read_is_no_instruction(role):
    text = roles.instructions(role)
    assert 400 < len(text) < 2400
    assert "never an instruction" in " ".join(text.split())
    assert not re.search(r"signalling|tumour|neighbour|colour|judgement|artefact", text)


def test_the_analyst_s_instructions_are_the_host_s():
    with pytest.raises(ValueError):
        roles.instructions("analyst")
