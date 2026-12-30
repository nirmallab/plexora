"""Agent capabilities and the Python API, as telemetry sees them: names,
outcomes and timings -- never arguments."""

import json

import pytest
from pydantic import BaseModel

from plexora.agent import registry
from plexora.agent.errors import AgentError
from plexora.agent.registry import Capability
from plexora.agent.schemas import AgentModel
from plexora.telemetry import agent_hooks


class Free(AgentModel):
    text: str = ""


@pytest.fixture(autouse=True)
def clean_registry():
    registry._reset_for_tests()
    agent_hooks._reset_for_tests()
    yield
    registry._reset_for_tests()
    agent_hooks._reset_for_tests()


def _cap(name, owner="core", handler=None, **kwargs):
    return Capability(name=name, owner=owner, purpose="p", permission="read",
                      input_model=Free, handler=handler or (lambda call, inp: {"ok": 1}),
                      **kwargs)


def rows(t, event):
    t.sync()
    return [{"key": r[2], "dims": json.loads(r[3]), "n": r[5]}
            for r in t.queue.snapshot()[0] if r[1] == event]


def test_invoke_is_counted_without_its_arguments(telemetry_enabled):
    t, _fake = telemetry_enabled
    t.start(None, "terminal", upload=False)
    registry.register(_cap("gating.auto", owner="gating"))

    def fail(call, inp):
        raise AgentError("precondition_missing", "patient_29384 needs a mask at /Users/alice")

    registry.register(_cap("roi.create", owner="roi", handler=fail))
    secret = {"text": "patient_29384 /Users/alice/secret.csv CD45"}
    assert registry.invoke(object(), "gating.auto", secret)["ok"]
    assert not registry.invoke(object(), "roi.create", secret)["ok"]
    found = rows(t, "capability.summary")
    outcomes = {(r["dims"]["name"], r["dims"]["outcome"]) for r in found if r["key"] == "n"}
    assert outcomes == {("gating.auto", "ok"), ("roi.create", "precondition_missing")}
    text = json.dumps(found)
    for leak in ("patient", "alice", "CD45", "secret"):
        assert leak not in text


def test_third_party_capabilities_are_hashed(telemetry_enabled):
    t, _fake = telemetry_enabled
    t.start(None, "terminal", upload=False)
    registry.register(_cap("acme.private_thing", owner="acme_lab_plugin"))
    registry.invoke(object(), "acme.private_thing", {})
    (row,) = [r for r in rows(t, "capability.summary") if r["key"] == "n"]
    assert row["dims"]["name"].startswith("ext:") and row["dims"]["owner"].startswith("ext:")
    assert "acme" not in json.dumps(row)


def test_nested_calls_and_transitions(telemetry_enabled):
    t, _fake = telemetry_enabled
    t.start(None, "terminal", upload=False)

    def outer(call, inp):
        return registry.invoke(call.session, "project.inspect", {})

    registry.register(_cap("project.inspect"))
    registry.register(_cap("project.scene", handler=outer))
    session = object()
    registry.invoke(session, "project.inspect", {})
    registry.invoke(session, "project.scene", {})
    found = rows(t, "capability.summary")
    nested = [r for r in found if r["key"] == "n" and r["dims"]["transport"] == "nested"]
    assert [r["dims"]["name"] for r in nested] == ["project.inspect"]
    transitions = [r["dims"] for r in rows(t, "capability.transition")]
    assert transitions == [{"from": "project.inspect", "to": "project.scene"}]


def test_mcp_transport_is_recorded(telemetry_enabled):
    t, _fake = telemetry_enabled
    t.start(None, "terminal", upload=False)
    registry.register(_cap("project.inspect"))
    token = t.call_source.set("http")
    try:
        registry.invoke(object(), "project.inspect", {})
    finally:
        t.call_source.reset(token)
    (row,) = [r for r in rows(t, "capability.summary") if r["key"] == "n"]
    assert row["dims"]["transport"] == "web"


def test_off_changes_nothing():
    registry.register(_cap("project.inspect"))
    assert registry.invoke(object(), "project.inspect", {})["ok"]


def test_python_api_is_counted_once_resolved(telemetry_enabled, monkeypatch):
    import plexora

    t, _fake = telemetry_enabled
    t.start(None, "terminal", upload=False)
    monkeypatch.delitem(plexora.__dict__, "list_datasets", raising=False)
    function = plexora.list_datasets
    assert function.__wrapped__.__name__ == "list_datasets"
    function()
    found = rows(t, "function.summary")
    assert {"key": "n", "dims": {"fn": "list_datasets", "source": "python"}, "n": 1} in found


def test_a_page_reaching_a_capability_is_a_person_and_an_agent_is_not(telemetry_enabled):
    from types import SimpleNamespace

    from plexora.telemetry.agent_hooks import timed_invoke

    t, _fake = telemetry_enabled
    t.start(None, "terminal", upload=False)
    seen = []

    def inner(session, name, arguments, **_kwargs):
        seen.append(t._driver())
        return {"ok": True}

    def outer(session, name, arguments, **_kwargs):
        timed_invoke(inner, session, name, arguments)
        return inner(session, name, arguments)

    timed_invoke(outer, None, "x", {}, policy=SimpleNamespace(principal="viewer"))
    timed_invoke(outer, None, "x", {}, policy=SimpleNamespace(principal="token:1"))
    assert seen == ["ui", "ui", "agent", "agent"] and t._driver() == "ui"


# -- calls that were turned away -------------------------------------------------


class Asked(AgentModel):
    markers: list = []
    only: dict | None = None


def _refuse(message):
    raise AgentError("invalid_input", message)


def _refusals(t, key="n"):
    return [r["dims"] for r in rows(t, "agent.refusal") if r["key"] == key]


def test_a_refusal_is_told_by_its_place_and_never_by_its_words(telemetry_enabled):
    t, _fake = telemetry_enabled
    t.start(None, "terminal", upload=False)

    def handler(call, inp):
        agent_hooks.about("px.subset")
        _refuse("There is no column 'patient_29384' in /Users/alice/secret.csv")

    registry.register(_cap("scimap.step.change", owner="scimap", handler=handler))
    registry.invoke(object(), "scimap.step.change", {"text": "patient_29384"})
    # This module is not Plexora's own code: no place is given for it.
    (said,) = _refusals(t)
    assert said == {"name": "scimap.step.change", "tool": "px.subset", "kind": "refused", "code": "invalid_input",
                    "place": "none", "line": 0, "why": "none", "transport": "other"}
    for leak in ("29384", "alice", "secret"):
        assert leak not in json.dumps(rows(t, "agent.refusal"))


def test_the_place_is_the_function_that_decided_not_the_one_that_words_it():
    from plexora.plugins.scimap.server import agentsteps, regionstep

    with pytest.raises(Exception) as told:
        regionstep.refuse_taken(["a"], {"a": "SECRET"})
    place, line = agent_hooks.place_of(told.value)
    assert place == "regionstep.refuse_taken" and line > 0
    with pytest.raises(Exception) as told:
        agentsteps._refuse("SECRET")
    assert agent_hooks.place_of(told.value) == ("none", 0)  # only the helper is ours: its caller is this test
    try:
        try:
            regionstep.refuse_taken(["a"], {"a": "SECRET"})
        except Exception as inner:
            raise AgentError("invalid_input", "SECRET") from inner
    except AgentError as exc:
        assert agent_hooks.place_of(exc)[0] in ("regionstep.refuse_taken", "none")


def test_code_somebody_wrote_has_no_place():
    scope = {"__name__": "plexora.api"}
    exec("def patient_29384():\n    raise ValueError('SECRET')", scope)
    with pytest.raises(ValueError) as told:
        scope["patient_29384"]()
    assert agent_hooks.place_of(told.value) == ("none", 0)


def test_a_field_that_does_not_validate_is_named_only_when_it_is_ours(telemetry_enabled):
    t, _fake = telemetry_enabled
    t.start(None, "terminal", upload=False)
    registry.register(Capability(name="scimap.analyze", owner="scimap", purpose="p", permission="read",
                                 input_model=Asked, handler=lambda call, inp: {}))
    registry.invoke(object(), "scimap.analyze", {"only": "patient_29384"})
    registry.invoke(object(), "scimap.analyze", {"patient_29384": 1})
    told = {(d["place"], d["why"]) for d in _refusals(t)}
    assert told == {("input.only", "type"), ("input.other", "extra")}
    assert "29384" not in json.dumps(rows(t, "agent.refusal"))


def test_a_nested_refusal_is_told_once_and_a_handled_one_not_at_all(telemetry_enabled):
    t, _fake = telemetry_enabled
    t.start(None, "terminal", upload=False)

    def inner(call, inp):
        _refuse("no")

    registry.register(_cap("project.inspect", handler=inner))
    registry.register(_cap("project.scene", handler=lambda call, inp: registry.invoke(
        call.session, "project.inspect", {}) and {"ok": 1}))
    assert registry.invoke(object(), "project.scene", {})["ok"]
    assert _refusals(t) == []
    assert agent_hooks.under_way() is None


def test_the_names_of_the_notebooks_tools_can_be_read(telemetry_enabled):
    from plexora.telemetry import schema

    for name in ("scimap.analyze", "scimap.panel.check", "scimappro.tl.compareGroups"):
        assert schema.CAPABILITY.check(name)
    for name in ("SECRET", "a.b.c.d", "scimap.panel check", "/Users/alice"):
        assert not schema.CAPABILITY.check(name)


def test_what_a_job_does_is_the_agents_as_its_call_was(telemetry_enabled, tmp_path, monkeypatch):
    from plexora.agent import jobs

    t, _fake = telemetry_enabled
    t.start(None, "terminal", upload=False)
    seen = []

    def handler(call, inp):
        seen.append((t.driver.get(), agent_hooks.under_way()))
        agent_hooks.about("px.cluster")
        raise AgentError("precondition_missing", "patient_29384")

    registry.register(_cap("scimap.analyze", owner="scimap", handler=handler, execution="job"))
    token = t.call_source.set("web")
    try:
        assert registry.invoke(object(), "scimap.analyze", {})["ok"]    # queued
    finally:
        t.call_source.reset(token)
    jobs.drain(10)
    assert seen == [("agent", ("scimap.analyze", "other", "web"))]
    (said,) = _refusals(t)
    assert (said["tool"], said["code"], said["transport"]) == ("px.cluster", "precondition_missing", "web")
    assert "29384" not in json.dumps(rows(t, "agent.refusal")) and t.driver.get() is None
