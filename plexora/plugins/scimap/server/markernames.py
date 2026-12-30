"""A marker's name in the notebook, and its name in the image viewer.

The viewer keeps a gate under the name the project's own cell table has. The notebook's data can call the same
marker something else: a person renamed it on a table that is not rewritten (a CSV), or Prepare matched "cd3" in one
table to "CD3" in the others. Prepare records those names (`marker_names`, `{project: {in the table: in the notebook}}`),
and everything that reads or writes the viewer's gates goes through here, so a renamed marker keeps its gates.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar

#: The names of the notebook whose step is running, for the calls SCIMAP Pro makes to the viewer (`provider`).
_RUNNING: ContextVar = ContextVar("scimap_marker_names", default=None)


def recorded(info, var_names, applied, strip=None) -> dict:
    """`{name in the project's table: name in the data}` of one table Prepare just read, where they differ."""
    have, out = set(map(str, var_names)), {}
    for own in map(str, info.get("markers") or ()):
        read = own if own in applied or not strip else own.replace(strip, "")
        now = applied.get(read, read)
        if now != own and now in have:
            out[own] = now
    return out


def names(document) -> dict:
    """`{project: {in its table: in the notebook}}`."""
    return ((document or {}).get("working") or {}).get("marker_names") or {}


def shown(document, project) -> dict:
    return names(document).get(str(project)) or {}


def own(document, project, marker) -> str:
    """What the project's table calls the notebook's `marker`."""
    return next((o for o, s in shown(document, project).items() if s == marker), marker)


def provenance(document, project) -> dict:
    """The gating plugin's record of each gate of `project`, by the notebook's marker names."""
    from plexora import api
    from plexora.plugins.gating.server import provenance as kept

    here = shown(document, project)
    try:
        name = api.project_data(project).name
    except Exception:                                   # not to be opened now: its record is still read by its name
        name = project
    return {here.get(str(m), str(m)): row for m, row in (kept.read(name) or {}).items()}


@contextmanager
def running(document):
    """While a step of `document` runs: the viewer answers SCIMAP Pro in the notebook's names."""
    token = _RUNNING.set(names(document))
    try:
        yield
    finally:
        _RUNNING.reset(token)


def provider(**kwargs):
    """Plexora as SCIMAP Pro's viewer, its markers named as the running notebook has them."""
    from plexora.agent.bridge_provider import PlexoraProvider

    class Named(PlexoraProvider):
        def _invoke(self, tool, arguments):
            here = (_RUNNING.get() or {}).get(str((arguments or {}).get("project"))) or {}
            if not here:
                return super()._invoke(tool, arguments)
            if tool == "set_gate":
                back = {s: o for o, s in here.items()}
                arguments = {**arguments, "marker": back.get(arguments.get("marker"), arguments.get("marker"))}
            return _said(super()._invoke(tool, arguments), here)

        def collect(self, kind, *, image_id=None, operation_id=None, arguments=None):
            out = super().collect(kind, image_id=image_id, operation_id=operation_id, arguments=arguments)
            here = (_RUNNING.get() or {}).get(str(self._project(dict(arguments or {}), image_id))) or {} if kind == "gates" else {}
            return _said(out, here) if here else out

    return Named(**kwargs)


#: The parts of the viewer's answers that name markers: a list of names, a table by name, or rows with a `marker`.
_LISTS, _TABLES = ("thresholded", "classified", "layers_only", "markers"), ("provenance", "not_called", "runs", "classifier_runs")


def _said(value, here):
    """An answer with every marker named as the notebook has it."""
    if isinstance(value, list):
        return [_said(v, here) for v in value]
    if not isinstance(value, dict):
        return value
    out = {}
    for key, held in value.items():
        if key == "marker" and isinstance(held, str):
            held = here.get(held, held)
        elif key in _LISTS and isinstance(held, list):
            held = [here.get(m, m) if isinstance(m, str) else _said(m, here) for m in held]
        elif key in _TABLES and isinstance(held, dict):
            held = {here.get(m, m): _said(v, here) for m, v in held.items()}
        else:
            held = _said(held, here)
        out[key] = held
    return out
