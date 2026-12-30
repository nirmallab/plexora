"""Which capabilities agents call, how they end, and how long they take --
never with what arguments.

`registry.invoke` is the one path every capability call takes (MCP over
stdio or HTTP, the tests, a capability calling another), so it is timed here
and nowhere else. The audit log carries full arguments for the user's own
record; nothing here reads it or them. A call records its capability's
registered name (a plugin's own as `ext:<8 hex>`), its owner, permission
class and execution kind, the transport it arrived on, whether it was nested
inside another call, and its outcome as an agent error code.

A call that did not do what it was asked is also counted by where in the
source it was turned away (`agent.refusal`): the module, function and line of
Plexora's own code, or the field that did not validate. That is enough to find
the sentence the agent was given, which is never read: it can name a sample or
a column.
"""

from __future__ import annotations

import sys
import threading
from time import perf_counter

from plexora.telemetry import identity, schema
from plexora.telemetry.client import telemetry

_local = threading.local()
#: The previous top-level capability per agent session, for transitions.
#: Keyed by `id(session)`; bounded, and holds names only.
_previous: dict = {}
_previous_lock = threading.Lock()
_TRANSPORTS = {"stdio": "stdio", "http": "web", "streamable-http": "web", "web": "web"}


def names(capability) -> tuple[str, str]:
    """`(name, owner)` as telemetry may say them."""
    owner = identity.owner_label(capability.owner)
    if owner.startswith("ext:"):
        return identity.owner_label(capability.name), owner
    name = capability.name if schema.CAPABILITY.check(capability.name) \
        else identity.owner_label(capability.name)
    return name, owner


#: Functions that only word a refusal: the one that called them is the place.
_RELAYS = frozenset({"_refuse", "refuse", "_error", "_invoke"})
_WHY = {"missing": "missing", "extra_forbidden": "extra", "value_error": "value", "assertion_error": "value",
        "literal_error": "value", "enum": "value"}


def _ours(name) -> bool:
    """Whether the module `name` is Plexora's or SCIMAP Pro's: a plugin of somebody else's is not."""
    parts = name.split(".")
    if parts[:2] == ["plexora", "plugins"] and len(parts) > 2:
        return parts[2] in schema.FIRST_PARTY
    return parts[0] in ("plexora", "scimappro")


def place_of(exc) -> tuple[str, int]:
    """`(module.function, line)` where `exc` was raised in our own code; its message is not read."""
    # `raise AgentError(...) from refusal`: the refusal is what was decided.
    while getattr(exc.__cause__, "code", None) and getattr(exc.__cause__, "message", None):
        exc = exc.__cause__
    found, tb = ("none", 0), exc.__traceback__
    while tb is not None:
        scope, code = tb.tb_frame.f_globals, tb.tb_frame.f_code
        name = scope.get("__name__") or ""
        # Code a person or a model wrote runs in a scope of its own, whatever it calls itself.
        module = sys.modules.get(name) if isinstance(name, str) else None
        if module is not None and _ours(name) and vars(module) is scope and code.co_name not in _RELAYS:
            place = f"{name.rpartition('.')[2]}.{code.co_name.strip('<>')}"
            if schema.PLACE.check(place):
                found = (place, min(99999, tb.tb_lineno or 0))
        tb = tb.tb_next
    return found


def _invalid(exc, capability):
    """`(place, line, why)` of a call whose own fields did not validate; None for any other failure."""
    from pydantic import ValidationError

    cause = exc if isinstance(exc, ValidationError) else exc.__cause__
    if capability is None or not isinstance(cause, ValidationError) or \
            cause.title != capability.input_model.__name__:
        return None
    first = (cause.errors(include_input=False, include_context=False, include_url=False) or [{}])[0]
    field = (first.get("loc") or ("",))[0]
    # A name that is not a field of ours is whatever the caller wrote.
    known = field if field in capability.input_model.model_fields else "other"
    return f"input.{known}", 0, _WHY.get(first.get("type"), "type")


def went_wrong(exc, capability=None):
    """The call under way on this thread ends with `exc` (`registry._invoke`, `JobStore._ended`)."""
    if not telemetry.enabled:
        return
    try:
        _local.where = _invalid(exc, capability) or (*place_of(exc), "none")
    except Exception:
        telemetry._fail()


def about(tool):
    """The analysis the call under way is about, as a `schema.STEP_TOOL` the caller has looked up."""
    _local.tool = tool


def under_way():
    """`(capability name, analysis, transport)` of the call under way on this thread; None outside one."""
    name = getattr(_local, "name", None)
    return (name, getattr(_local, "tool", None) or "other", _transport()) if name else None


def refusal(kind, code, where=None, *, call=None):
    """One refusal: `where` as `(place, line, why)`, `call` as `under_way` gave it."""
    call = call or under_way()
    if call is None or not telemetry.enabled:
        return
    place, line, why = where or ("none", 0, "none")
    telemetry.count("agent.refusal", "n", name=call[0], tool=call[1], kind=kind,
                    code=code if code in schema.REFUSAL_CODES else "other", place=place, line=line, why=why,
                    transport=call[2])


def partly(exc):
    """The analysis asked for is done; what was to follow it raised `exc`."""
    if telemetry.enabled:
        try:
            refusal("partial", getattr(exc, "code", None) or "internal_error", (*place_of(exc), "none"))
        except Exception:
            telemetry._fail()


def _begin(name):
    _local.name, _local.tool, _local.where = _safe_name(name), None, None


def _end():
    _local.name = _local.tool = _local.where = None


def _safe_name(name) -> str:
    from plexora.agent import registry

    try:
        return names(registry.get(name))[0]
    except Exception:  # a name the caller made up
        return "ext:00000000"


def timed_invoke(invoke, session, name, arguments, **kwargs):
    """Call `invoke(session, name, arguments, **kwargs)` and record it."""
    if not telemetry.enabled:
        return invoke(session, name, arguments, **kwargs)
    depth = getattr(_local, "depth", 0)
    _local.depth = depth + 1
    if not depth:
        _begin(name)
    started = perf_counter()
    answer = None
    # Whatever this call sets going is counted as an agent's, not a person's.
    # Plexora's own pages reach some capabilities the same way, as `viewer`.
    # A call inside another keeps the outer one's.
    page = getattr(kwargs.get("policy"), "principal", None) == "viewer"
    driver = telemetry.driver.set(telemetry.driver.get() if page or depth else "agent")
    try:
        answer = invoke(session, name, arguments, **kwargs)
        return answer
    finally:
        _local.depth = depth
        telemetry.driver.reset(driver)
        try:
            _record(session, name, answer, (perf_counter() - started) * 1000.0, depth > 0)
            if not depth and isinstance(answer, dict) and not answer.get("ok"):
                refusal("refused", (answer.get("error") or {}).get("code"), getattr(_local, "where", None))
        except Exception:
            telemetry._fail()
        finally:
            if not depth:
                _end()


def _record(session, name, answer, ms, nested):
    from plexora.agent import registry

    try:
        capability = registry.get(name)
    except Exception:
        telemetry.count("capability.summary", "n", name="ext:00000000", owner="ext:00000000",
                        permission="other", execution="immediate",
                        transport="nested" if nested else _transport(),
                        outcome="unknown_capability")
        return
    cap_name, owner = names(capability)
    if isinstance(answer, dict) and answer.get("ok"):
        outcome = "ok"
    else:
        code = ((answer or {}).get("error") or {}).get("code") if isinstance(answer, dict) \
            else None
        outcome = code if code in schema.AGENT_OUTCOMES else "other"
    if outcome == "internal_error":
        with telemetry._lock:
            telemetry._errors["agent"] += 1
    permission = capability.permission if capability.permission in \
        ("read", "reversible_write", "source_file_write", "destructive") else "other"
    telemetry.count("capability.summary", "n", name=cap_name, owner=owner,
                    permission=permission, execution=capability.execution,
                    transport="nested" if nested else _transport(), outcome=outcome)
    telemetry.observe("capability.summary", "ms", ms, name=cap_name, owner=owner)
    if nested:
        return
    key = id(session)
    with _previous_lock:
        previous = _previous.get(key)
        _previous[key] = cap_name
        if len(_previous) > 256:
            _previous.pop(next(iter(_previous)))
    if previous is not None:
        telemetry.count("capability.transition", "n", **{"from": previous, "to": cap_name})


def _transport() -> str:
    source = telemetry.call_source.get()
    return _TRANSPORTS.get(source, "other")


def carried():
    """Who drives the call under way and how it arrived, for the thread its job runs on (`JobStore.submit`)."""
    return telemetry.driver.get(), telemetry.call_source.get()


def job_started(capability, told=(None, None)):
    """A job's handler starts on this thread, which has none of its call's context: `told` is what `carried` gave."""
    if telemetry.enabled:
        _begin(capability.name)
        _local.tokens = telemetry.driver.set(told[0]), telemetry.call_source.set(told[1])


def job_left():
    """The job's handler is done with this thread, or goes on on another."""
    tokens, _local.tokens = getattr(_local, "tokens", None), None
    if tokens:
        telemetry.driver.reset(tokens[0])
        telemetry.call_source.reset(tokens[1])
        _end()


def job_failed(capability, exc, code):
    if not telemetry.enabled:
        return
    try:
        went_wrong(exc, capability)
        refusal("refused", code, getattr(_local, "where", None),
                call=(names(capability)[0], getattr(_local, "tool", None) or "other", _transport()))
    except Exception:
        telemetry._fail()
    finally:
        _local.where = None


def job_finished(capability, status, ms):
    """One agent job's final status and duration (`JobStore._run`)."""
    if not telemetry.enabled:
        return
    try:
        if status not in ("done", "failed", "cancelled"):
            return
        cap_name, owner = names(capability)
        telemetry.observe("capability.summary", "job_ms", ms, name=cap_name, owner=owner,
                          status=status)
    except Exception:
        telemetry._fail()


def _reset_for_tests():
    with _previous_lock:
        _previous.clear()
