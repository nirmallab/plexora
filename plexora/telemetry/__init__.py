"""Optional, allowlisted usage telemetry.

Nothing in Plexora depends on this package working. Importing it is free --
no SQLite, no settings read, no thread -- and every hook it offers is a no-op
until `telemetry.start()` has resolved a mode other than `off`. See
`schema.py` for exactly what can be sent, `client.py` for how it is
aggregated, and `uploader.py` for the only code that opens a socket.

    from plexora.telemetry import telemetry
    telemetry.use("gating.gate.commit")
    with telemetry.running("segquant.mask.run", cells=n): ...

Off switches, any one of which wins: `DO_NOT_TRACK=1`,
`PLEXORA_TELEMETRY=off`, `plexora telemetry off`, the Settings page.
"""

from plexora.telemetry.client import Telemetry, telemetry


def count(event, key="n", n=1, /, **dims):
    telemetry.count(event, key, n, **dims)


def observe(event, key, ms, /, **dims):
    telemetry.observe(event, key, ms, **dims)


def emit(event, props, priority=None):
    telemetry.emit(event, props, priority)


def use(feature, how=None, n=1, **more):
    telemetry.use(feature, how, n, **more)


def run(feature, outcome="ok", seconds=0.0, **facts):
    telemetry.run(feature, outcome, seconds, **facts)


def running(feature, **facts):
    return telemetry.running(feature, **facts)


def flow(name, start, to):
    telemetry.flow(name, start, to)


def friction(feature, kind, n=1):
    telemetry.friction(feature, kind, n)


def decision(algorithm, outcome, **facts):
    telemetry.decision(algorithm, outcome, **facts)


def feature(key, plugin="core"):
    telemetry.feature(key, plugin)


def reset_for_tests():
    telemetry.reset_for_tests()


__all__ = ["Telemetry", "telemetry", "count", "observe", "emit", "feature", "use", "run",
           "running", "flow", "friction", "decision",
           "reset_for_tests"]
