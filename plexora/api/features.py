"""Which expression matrix a project reads, and whether log1p is applied.

One module for the question every surface asks the same way -- the project
edit page, the requirements modal, a dataset's per-image form and an agent
(`set_expression_source`) -- so the two writes it takes (the matrix, the
transform) and the reload that makes them visible cannot drift apart.

A choice is spelled as the picker words it: `"X"` for the main matrix,
`"layer:<name>"` for one of `adata.layers`.
"""

from __future__ import annotations

import numpy as np


def parse_source(value) -> dict | None:
    """The read spec's `features` dict for a picker value, or None when the
    value is neither (`Project.with_feature_source` then leaves the spec)."""
    value = (value or "").strip()
    if value == "X":
        return {"source": "X"}
    if value.startswith("layer:") and value.split(":", 1)[1]:
        return {"source": "layer", "layer": value.split(":", 1)[1]}
    return None


def _with_known_layers(project):
    from plexora.server.models.adapters.inspection import source_layers

    if project.dataset and not project.dataset.layers:
        return project.with_layers(source_layers(project.dataset))
    return project


def options(project) -> list[dict]:
    """Every matrix the project can be read from, as `{value, label}`. A flat
    table has exactly one: its own values."""
    if not project.has_table:
        return []
    listed = _with_known_layers(project).feature_options
    return listed or [{"value": "X", "label": "the table's values"}]


def current(project) -> dict:
    return {"features_layer": project.feature_source,
            "features_log": bool(project.log_transformed),
            "confirmed": "features" in set(project.confirmed)}


def _scale(project) -> dict:
    return {"features_layer": project.feature_source,
            "features_log": bool(project.log_transformed)}


def tell_plugins(name, before, after) -> list:
    """Hand a change of matrix or log1p switch to every plugin that keeps
    numbers on the table's scale (`Plugin.expression_change_factory`):
    gating converts its thresholds, so a gate keeps the cells it had. Returns
    [(plugin, answer)]; a plugin that fails is logged and skipped -- the
    change itself stands either way."""
    if before == after:
        return []
    return _call_plugins(name, "expression_change_factory", "expression change",
                         dict(before), dict(after))


def tell_markers_renamed(name, renames) -> list:
    """Hand a rename of the table's markers to every plugin that keeps
    anything by marker name (`Plugin.markers_renamed_factory`): gating moves
    its gates to the new names. Same answer and failure rule as
    `tell_plugins`."""
    if not renames:
        return []
    return _call_plugins(name, "markers_renamed_factory", "marker rename", dict(renames))


def _call_plugins(name, factory_name, what, *args) -> list:
    import logging

    from plexora.server import plugins as plugin_registry

    log = logging.getLogger(__name__)
    out = []
    try:
        available = plugin_registry.available_names()
        names = plugin_registry.requested()
    except Exception as exc:  # noqa: BLE001 -- no registry, no plugin to tell
        log.warning("could not list plugins for %s's %s: %s", name, what, exc)
        return []
    for plugin_name in (available if names is None else names):
        if plugin_name not in available:
            continue
        try:
            plugin = plugin_registry.load(plugin_name)
            factory = getattr(plugin, factory_name, None) if plugin else None
            if factory is None:
                continue
            hook = factory()
            answer = hook(name, *args) if hook is not None else None
        except Exception as exc:  # noqa: BLE001 -- a plugin's failure never undoes the change
            log.warning("plugin %r could not follow %s's %s: %s", plugin_name, name, what, exc)
            continue
        if answer:
            log.info("plugin %r on %s's %s: %s", plugin_name, name, what, answer)
            out.append((plugin_name, answer))
    return out


def sample(project, source, n, seed=0) -> dict:
    """{marker: ndarray} of a seeded sample of one matrix, as stored (no log1p).
    `{}` when the table cannot be read here (a node-bound file)."""
    from plexora.server.models import adapters

    spec = project.dataset
    if spec is None:
        return {}
    try:
        values = adapters.sample_features(spec, source, n, seed)
    except (OSError, ValueError, KeyError, NotImplementedError, AttributeError):
        return {}
    markers = set(project.dataset.columns.markers or ()) if project.dataset.columns else set()
    if markers:
        values = {k: v for k, v in values.items() if k in markers} or values
    return {k: np.asarray(v, dtype=np.float32) for k, v in values.items()}


#: Cells sampled per matrix when describing it to a person (`stored_values`).
DESCRIBE_CELLS = 2000


def _number(value) -> str:
    """A value as a person reads it: 65,535 / 717 / 10.4 / 0.25."""
    value = float(value)
    if abs(value) >= 100:
        return f"{value:,.0f}"
    if abs(value) >= 1:
        return f"{value:.1f}".removesuffix(".0")
    return f"{value:.2g}"


def source_label(project, source) -> str:
    """Where `source`'s numbers come from, in a few words: the file's name,
    and for AnnData/SpatialData the matrix inside it (`X`, `layers["log"]`)."""
    src = str(project.dataset.src or "") if project.dataset else ""
    name = src.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    parts = [name] if name else []
    if project.columns_are_structural:
        if project.source_kind == "spatialdata" and project.dataset.table:
            parts.append(str(project.dataset.table))
        layer = (parse_source(source) or {}).get("layer")
        parts.append(f'layers["{layer}"]' if layer else "X")
    return " · ".join(parts)


def stored_values(project, source=None, n=DESCRIBE_CELLS) -> dict:
    """What one matrix holds AS STORED (never log1p'd), for a person deciding
    the log switch: `{source, kind, min, p50, max, says}`.

    `kind` is `values_kind`'s word (`raw`, `logged`, `scaled`, `unclear`), or
    None when the file cannot be read here (a data node's); `says` is the one
    line the requirements modal shows under the switch, None then too."""
    from plexora.agent import expression
    from plexora.api.records import values_kind

    source = source or project.feature_source
    out = {"source": source_label(project, source), "kind": None,
           "min": None, "p50": None, "max": None, "says": None}
    try:
        samples = sample(project, source, n)
        stats = expression.classify_markers(samples) if samples else {}
    except Exception:  # noqa: BLE001 -- a description that cannot be made is left out
        return out
    if not stats.get("n"):
        return out
    kind = values_kind(samples)
    low, mid, high = stats["min"], stats["p50"], stats["max"]
    out.update(kind=kind, min=low, p50=mid, max=high)
    span = f"{_number(low)}–{_number(high)}"
    out["says"] = {
        "raw": f"Values as stored look raw: median {_number(mid)}, up to {_number(high)}",
        "logged": f"Values as stored look already logged: {span}",
        # " to ", not a dash: the low end is negative here.
        "scaled": f"Values as stored look scaled (some negative): "
                  f"{_number(low)} to {_number(high)}",
    }.get(kind, f"Values as stored: median {_number(mid)}, {span}")
    return out


def suggested_layer(project, described) -> str | None:
    """The log-transformed layer the "Expression values" form opens on
    (`layer:<name>`), or None to open on the matrix the project reads now.

    `described` is `{matrix: stored_values}`. A layer counts when its values
    read as logged, or when its name says log and its values do not say
    otherwise (an unreadable file names it only). One named as a log comes
    first. A layer already being read stays, and an `X` that is logged itself
    gives way only to a layer named as a log."""
    from plexora.agent.expression import looks_logged

    if project.feature_source != "X":
        return None
    kinds = {value: (info or {}).get("kind") for value, info in (described or {}).items()}
    layers = [o["value"] for o in options(project) if parse_source(o["value"])
              and o["value"] != "X"]
    named = [v for v in layers if looks_logged(v.split(":", 1)[1])
             and kinds.get(v) in ("logged", "unclear", None)]
    if named:
        return named[0]
    logged = [v for v in layers if kinds.get(v) == "logged"]
    return logged[0] if len(logged) == 1 and kinds.get("X") != "logged" else None


def apply(name, features_layer=None, features_log=None, *, confirm=False, data_root=None):
    """Point project `name` at a matrix and/or switch log1p, in one write;
    confirm the `features` requirement when asked. Returns (before, after,
    changed) as `current()` dicts; reloads the viewer's datasource when it is
    this project."""
    from plexora.server.models.project import Project

    project = Project.find(name, data_root)
    if project is None:
        raise KeyError(name)
    before = current(project)
    wants_layer = bool(features_layer) and features_layer != project.feature_source
    wants_log = features_log is not None and bool(features_log) != project.log_transformed
    layers = None
    if wants_layer and features_layer != "X":
        from plexora.server.models.adapters.inspection import source_layers

        layers = source_layers(project.dataset)

    def _change(record):
        if wants_layer:
            if layers is not None:
                record = record.with_layers(layers)
            record = record.with_feature_source(features_layer)
        if wants_log:
            record = record.with_log_transform(bool(features_log))
        if confirm:
            record = record.with_confirmed(("features",))
        return record

    updated = Project.mutate(name, _change, data_root)
    after = current(updated) if updated is not None else before
    changed = wants_layer or wants_log
    if changed:
        if updated is not None:
            tell_plugins(name, _scale(project), _scale(updated))
        reload_if_loaded(name)
    return before, after, changed


def apply_choice(project, payload) -> bool:
    """A form's `features_layer` / `features_log` answer (the project edit
    page, the requirements modal, a dataset's image form). Returns whether
    anything changed -- both halves change what every number in the app is, so
    either one needs the datasource re-read, which the caller does."""
    from plexora.server.models.project import Project

    layer = payload.get("features_layer")
    has_log = "features_log" in payload
    log = bool(payload.get("features_log"))
    wants_layer = bool(layer) and layer != project.feature_source
    wants_log = has_log and log != project.log_transformed
    if not wants_layer and not wants_log:
        return False
    from plexora.server.models.adapters.inspection import source_layers

    # Read outside the write lock: the layer list may come off disk.
    layers = source_layers(project.dataset) if wants_layer else None

    def _change(current_):
        # The available list goes in first, so a project imported before it was
        # recorded validates the choice against the file.
        if wants_layer:
            current_ = current_.with_layers(layers).with_feature_source(layer)
        if wants_log:
            current_ = current_.with_log_transform(log)
        return current_

    updated = Project.mutate(project.name, _change)
    if updated is not None:
        tell_plugins(project.name, _scale(project), _scale(updated))
    return True


def reload_if_loaded(name) -> bool:
    """Re-read the viewer's datasource when it is project `name` (what an
    agent's change needs to reach an open tab). False when another project
    (or none) is loaded."""
    try:
        from plexora.server.models import data_model
    except Exception:  # pragma: no cover - a process without the viewer
        return False
    if not data_model.is_loaded(name):
        return False
    try:
        data_model.load_datasource(name, reload=True)
    except ValueError:
        return False
    return True
