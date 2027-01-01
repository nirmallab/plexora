"""The dependency graph (graph.yaml, graph.py) held to SCIMAP Pro's registry
and to the sidebar it replaced (proposal A2, plan 4.1-4.3).

Each test names the finding or plan item it covers. `_legacy_availability` is
the sidebar rule as it stood before the graph (tools.availability at WP04),
kept here only so the parity test can pin the graph to its exact words.
"""

from __future__ import annotations

import io
import json
import re
from contextlib import redirect_stdout
from pathlib import Path

import pytest

from plexora.plugins.scimap.server import graph, install, modes, tools

pytest.importorskip("scimappro")


@pytest.fixture(scope="module")
def registry():
    from scimappro.catalog import registry as _registry

    return _registry.load()["functions"]


def _legacy_availability(tool_id, document, work, status) -> dict:
    """`{enabled, reason, link}` for the sidebar."""
    tool = tools.TOOLS[tool_id]
    off = lambda reason, link=None: {"enabled": False, "reason": reason, "link": link}  # noqa: E731
    if not status.get("installed") or not status.get("compatible"):
        return off("")
    if tool_id == "prepare":
        return {"enabled": True, "reason": "", "link": None,
                "done": bool(work and work.get("exists")),
                "start": not (work and work.get("exists"))}
    if tool_id == "gating":
        return {"enabled": True, "reason": "", "link": None, "viewer": True}
    if not (work and work.get("exists")):
        return off("Requires prepared data")
    from plexora.plugins.scimap.server import validate

    why = validate.blocked(document, work, tool_id)
    if why:
        return off(why, "prepare")
    call = tool.get("call")
    if call:
        from plexora.plugins.scimap.server import install

        if not install.has_function(call):
            return off("Needs a newer SCIMAP Pro")
    if tool_id in tools.COUNTS_TOOLS:
        from plexora.plugins.scimap.server import install

        if not install.supports("advice"):
            return off("Needs a newer SCIMAP Pro")
        if tool_id == "svg" and not install.supports("svg_plot"):
            return off("Needs a newer SCIMAP Pro")
    if tools._rna(work) and tool_id in tools.READS_LOG and tools.LOG_LAYER not in (work.get("layers") or []):
        return off("Requires normalized counts", "normalize")
    if tools._rna(work) and tool_id in tools.READS_GRAPH and "X_pca" not in (work.get("obsm") or []):
        return off("Requires PCA & neighbors", "pca")
    if tool_id == "regions":
        from plexora.plugins.scimap.server import install

        if not install.supports("regions"):
            return off(install.why_not("regions"))
        return {"enabled": True, "reason": "", "link": None}
    if tool_id == "subset":
        from plexora.plugins.scimap.server import install

        if not install.supports("subset"):
            return off(install.why_not("subset"))
        return {"enabled": True, "reason": "", "link": None}
    if tool_id == "gate":
        from plexora.plugins.scimap.server import install

        if not (install.has_function("hl.syncToViewer") and install.has_function("tl.gateSummary")):
            return off("Needs a newer SCIMAP Pro")
        if not work.get("markers"):
            return off("Requires markers")
        return {"enabled": True, "reason": "", "link": None}
    if tool_id == "celltypes":
        from plexora.plugins.scimap.server import gates, install

        if not install.supports("gated_layer"):
            return off("Needs a newer SCIMAP Pro")
        if not gates.any_set(document):
            return off("Requires gates: set some in Gating first", "gate")
    if tool_id == "batch":
        # Batch correction (added after the graph): several images, then on counts the logged layer and PCA.
        if len(work.get("images") or []) < 2:
            return off("Requires a dataset of several images")
        if tools._rna(work) and tools.LOG_LAYER not in (work.get("layers") or []):
            return off("Requires normalized counts", "normalize")
        if tools._rna(work) and "X_pca" not in (work.get("obsm") or []):
            return off("Requires PCA & neighbors", "pca")
        return {"enabled": True, "reason": "", "link": None}
    roles = tools.column_roles(document, work)
    if tool_id == "compare":
        if len(work.get("images") or []) < 2:
            return off("Requires a dataset of several samples")
        if not tools.columns_for("samples", roles, work):
            return off("Requires a sample column, such as condition, in Prepare data", "prepare")
        short = tools.too_few_samples(document, tools.columns_for("samples", roles, work))
        if short:
            return off(short)
        # Statistics: Compare groups reads markers or a measure too, so cell labels are no longer a need (the
        # composition says so when it runs).
        return {"enabled": True, "reason": "", "link": None}
    if tool_id in ("association", "survival"):
        # Statistics (added after the graph): several samples, then the sample columns each test reads.
        if len(work.get("images") or []) < 2:
            return off("Requires a dataset of several samples")
        if tool_id == "association":
            if not tools.columns_for("samples", roles, work):
                return off("Requires a sample column, such as response, in Prepare data", "prepare")
            if not tools.columns_for("outcome", roles, work):
                return off("Requires a sample column with two values, such as responder and non-responder",
                           "prepare")
            return {"enabled": True, "reason": "", "link": None}
        if not tools.columns_for("time", roles, work):
            return off("Requires a follow-up time per sample, such as months, in Prepare data", "prepare")
        if not tools.columns_for("event", roles, work):
            return off("Requires an event per sample (1 or 0, dead or alive), in Prepare data", "prepare")
        return {"enabled": True, "reason": "", "link": None}
    if tool_id in ("hotspots", "outline"):
        # Advanced (added after the graph): a marker needs no cell labels, so none is a need.
        return {"enabled": True, "reason": "", "link": None}
    if tool_id == "polarization":
        # Advanced (added after the graph): read from the pixels, so an image with its cell mask; cell labels are
        # used for the test when there are some, not needed.
        from plexora.plugins.scimap.server import polar

        if not polar.any_masked(document, work):
            return off("Requires an image with a cell mask")
        return {"enabled": True, "reason": "", "link": None}
    if tool_id == "mixed_model":
        # Advanced (added after the graph): several samples and sample columns; labels only for a composition,
        # and the patients per group are counted when it runs.
        if len(work.get("images") or []) < 2:
            return off("Requires a dataset of several samples")
        if not tools.columns_for("samples", roles, work):
            return off("Requires sample columns for the groups and the patient, in Prepare data", "prepare")
        return {"enabled": True, "reason": "", "link": None}
    needed = next((f.get("role") for f in tool["fields"] if f["kind"] == "column" and not f.get("optional")), None)
    if needed and not tools.columns_for(needed, roles, work):
        if needed == "neighborhoods":
            return off("Requires neighborhoods", "neighborhoods")
        if needed == "clusters":
            return off("Requires clusters", "cluster")
        if needed == "clusters_first":
            return off("Requires clusters or neighborhoods", "cluster")
        if needed == "regions":
            return off("Requires ROIs", "regions")
        if needed == "areas":
            # Boundaries (Advanced, added after the graph): ROIs, neighborhoods or aggregates.
            return off("Requires ROIs or neighborhoods", "neighborhoods")
        return off("Requires cell labels", "cluster")
    return {"enabled": True, "reason": "", "link": None}


# -- contexts -------------------------------------------------------------------------

COLUMNS = [{"name": "condition", "n": 2}, {"name": "leiden_r1", "n": 4}, {"name": "ROI", "n": 3}]
BASE = {"exists": True, "markers": ["CD3", "CD8"], "images": ["a"], "layers": ["raw", "X"], "obsm": [],
        "columns": COLUMNS, "uns": []}
WORKS = {
    "unprepared": None,
    "not_made": {"exists": False},
    "imaging": BASE,
    "imaging_many": {**BASE, "images": ["a", "b", "c", "d", "e", "f"]},
    "no_markers": {**BASE, "markers": []},
    "counts": {**BASE, "data_mode": "st-cell"},
    "counts_log": {**BASE, "data_mode": "st-cell", "layers": ["raw", "X", "log"]},
    "counts_pca": {**BASE, "data_mode": "st-cell", "layers": ["raw", "X", "log"], "obsm": ["X_pca"]},
}
ROLES = {
    "none": {},
    "clusters": {"leiden_r1": "clusters"},
    "labels_samples": {"celltypes": "labels", "condition": "samples"},
    "regions": {"ROI": "regions"},
    "all": {"leiden_r1": "clusters", "condition": "samples", "ROI": "regions"},
}


def _world(monkeypatch, *, functions=True, unsupported=(), blocked="", gates_set=True, short="",
           roles=None):
    from plexora.plugins.scimap.server import gates, validate

    monkeypatch.setattr(install, "has_function", lambda key: functions)
    monkeypatch.setattr(install, "supports", lambda feature: feature not in unsupported)
    monkeypatch.setattr(install, "why_not",
                        lambda feature: f"{feature} needs a newer SCIMAP Pro." if feature in unsupported else "")
    monkeypatch.setattr(validate, "blocked", lambda document, work, tool_id: blocked)
    monkeypatch.setattr(gates, "any_set", lambda document: gates_set)
    monkeypatch.setattr(tools, "too_few_samples", lambda document, columns: short)
    monkeypatch.setattr(tools, "column_roles", lambda document, work: dict(roles or {}))


WORLDS = [
    {},
    {"functions": False},
    {"unsupported": ("advice", "regions", "subset", "gated_layer", "svg_plot")},
    {"unsupported": ("svg_plot",)},
    {"blocked": "Cell ids repeat within an image"},
    {"gates_set": False},
    {"short": "Needs 3 samples per group (condition: A 1, B 2)"},
]


def test_plan_4_3_availability_is_a_shim_over_the_graph_with_the_old_words(monkeypatch):
    """Parity: every tool, every kind of data, every install and every column
    role answers exactly as the sidebar did before the graph."""
    document = {"cells": [], "context": {}}
    checked = 0
    for world in WORLDS:
        for roles in ROLES.values():
            _world(monkeypatch, roles=roles, **world)
            for name, work in WORKS.items():
                for status in ({"installed": True, "compatible": True}, {"installed": False}):
                    for tool_id in tools.TOOLS:
                        old = _legacy_availability(tool_id, document, work, status)
                        new = tools.availability(tool_id, document, work, status)
                        assert new == old, (tool_id, name, world, roles, status)
                        checked += 1
    assert checked > 1000


# -- the records ---------------------------------------------------------------------


def test_plan_4_1_the_graph_loads_and_every_tool_has_one_record():
    graph.load.cache_clear()
    assert graph.validate() == []
    assert set(graph.load()["tools"]) == set(tools.TOOLS)


def test_plan_4_1_a_graph_condition_may_not_ask_about_another_tool():
    raw = graph._yaml()
    raw["tools"]["cluster"]["needs"].append({"id": "x", "if": {"tool": {"id": "pca", "is": "enabled"}},
                                             "reason": "r", "fix": "pca"})
    assert any("tool kind is not allowed" in p for p in graph.validate(raw))


def _calls(record, mode, registry=None):
    # An optional call (made only where the installed SCIMAP Pro has it) is held to the registry once it is there.
    return [c["key"] for c in record["calls"] if c.get("only") in (None, mode)
            and not (registry is not None and c.get("optional") and c["key"] not in registry)]


def _slots_required(entry):
    out = []
    for kind, names in (entry.get("requires") or {}).items():
        if kind in ("notes", "requiredParams", "extras", "data"):
            continue
        out += [f"{kind}:{n}" for n in names or []]
    return out


def test_plan_4_2_every_registry_required_slot_is_covered_by_a_need_or_waived(registry):
    """Including the calls made before and after a step's own (tools.effective's `before`/`after`)."""
    missing = []
    for tool_id, record in graph.load()["tools"].items():
        covered = {slot for need in record["needs"] for slot in need.get("covers") or []}
        waived = set(record["waives"])
        for key in _calls(record, "counts", registry) + _calls(record, "imaging", registry):
            assert key in registry, f"{tool_id} calls {key}, which SCIMAP Pro does not have"
            for slot in _slots_required(registry[key]):
                if slot not in covered and slot not in waived:
                    missing.append((tool_id, key, slot))
        for slot, why in record["waives"].items():
            assert str(why).strip(), f"{tool_id} waives {slot} without a reason"
    assert not missing, missing


def test_plan_4_2_a_step_calls_what_its_effective_call_makes(registry):
    """The graph's `calls` hold every key tools.effective can make for the step."""
    text = "\n".join(Path(tools.__file__).with_name(n).read_text(encoding="utf-8")
                     for n in ("tools.py", "gatestep.py", "regionstep.py", "subsetstep.py"))
    for tool_id, record in graph.load()["tools"].items():
        own = tools.TOOLS[tool_id].get("call")
        if own:
            assert own in _calls(record, "counts") + _calls(record, "imaging"), tool_id
    made = set(re.findall(r'"key": "([a-z]{2}\.[A-Za-z]+)"', text))
    listed = {c["key"] for r in graph.load()["tools"].values() for c in r["calls"]}
    assert made - {"pp.log1p"} <= listed, sorted(made - listed)


def _output_slots(entry, record):
    out = set()
    for spec in (o.get("spec") or "" for o in entry.get("outputs") or []):
        slot = graph._output_slot(spec)
        out.add(slot)
    return out


def _matches(slot, outputs):
    for out in outputs:
        pattern = "^" + re.escape(out).replace(r"\{label\}", ".+").replace(r"\{toColumn\}", ".+") \
            .replace(r"\{targetLayer\}", ".+").replace(r"\{targetName\}", ".+") + "$"
        candidate = slot.replace("{label}", "x_label")
        if re.match(pattern, candidate) or out == slot:
            return True
    return False


def test_plan_4_2_every_slot_a_step_gives_is_in_its_functions_outputs(registry):
    wrong = []
    for tool_id, record in graph.load()["tools"].items():
        outputs = set()
        for key in _calls(record, "counts", registry) + _calls(record, "imaging", registry):
            outputs |= _output_slots(registry[key], record)
        for give in record["gives"]:
            if give.get("external"):
                continue
            if not _matches(give["slot"], outputs):
                wrong.append((tool_id, give["slot"], sorted(outputs)))
    assert not wrong, wrong


def test_plan_4_2_every_scimappro_function_is_classified_once(registry):
    raw = graph.load()["functions"]
    seen = []
    seen += list(raw.get("steps") or {})
    seen += list(raw.get("support") or {})
    seen += list(raw.get("views") or [])
    for keys in (raw.get("not_offered") or {}).values():
        seen += list(keys)
    # Outline regions: a step that came through the registry, there only with a SCIMAP Pro that has its function.
    seen += [k for k, (kind, tool_id) in graph.classification().items() if kind == "step" and tool_id == "outline"
             and k not in seen]
    doubled = sorted({k for k in seen if seen.count(k) > 1})
    assert not doubled, doubled
    # The graph may name functions newer than the installed SCIMAP Pro, but only among those it does not offer.
    from plexora.plugins.scimap.server import install

    unoffered = {k for keys in (raw.get("not_offered") or {}).values() for k in keys}
    newer = set(seen) - set(registry) - {k for k in NEW_FIGURES if not install.has_function(k)}
    assert set(registry) <= set(seen) and newer <= unoffered, (sorted(set(registry) - set(seen)), sorted(newer))
    assert len(registry) == _expected()  # WP29 added pp.micronCoordinates; WP32 sp/pl.domainEnrichment, tl.groupDistinctness; WP33 tl.cellDensity; tl.subsetTree; tl.nameClusters; pp.detectBatchEffect; pp.cycleRetention
    for key, tool_id in (raw.get("steps") or {}).items():
        assert key in [c["key"] for c in graph.tool(tool_id)["calls"]], (key, tool_id)
    views = "\n".join(Path(tools.__file__).with_name(n).read_text(encoding="utf-8") for n in ("views.py", "results.py"))
    for key in raw.get("views") or []:
        name = key.split(".", 1)[1]
        assert f'"{name}"' in views or key in views, f"{key} is not drawn by any view"


def test_plan_4_2_no_tool_is_offered_on_data_its_call_does_not_fit(registry):
    """A tool whose own call SCIMAP Pro lists for imaging only (or counts only)
    is `not_applicable` on the other kind of data, or says why not."""
    modes_of = {"imaging": WORKS["imaging"], "spatialTranscriptomics": WORKS["counts_pca"]}
    for tool_id, record in graph.load()["tools"].items():
        call = tools.TOOLS[tool_id].get("call")
        if not call:
            continue
        fits = set(registry[call].get("modalities") or [])
        for mode, work in modes_of.items():
            if mode in fits:
                continue
            ctx = graph.Context({"cells": []}, work)
            assert graph.not_for(tool_id, ctx) or f"mode:{mode}" in record["waives"], (tool_id, mode)


def test_plan_4_3_modes_hidden_is_held_to_not_for():
    """What the notebook hides on imaging when SCIMAP Pro gives no roadmap is
    what the graph says is not for imaging."""
    hidden = modes.hidden({"facts": {"mode": "imaging"}})
    ctx = graph.Context({"cells": []}, WORKS["imaging"])
    for tool_id in hidden:
        assert graph.not_for(tool_id, ctx), tool_id


def test_plan_4_3_every_block_carries_a_fix(monkeypatch):
    document = {"cells": [], "context": {}}
    for world in WORLDS:
        for roles in ROLES.values():
            _world(monkeypatch, roles=roles, **world)
            for work in WORKS.values():
                for tool_id, said in graph.evaluate(graph.Context(document, work)).items():
                    assert said["state"] in graph.STATES
                    if said["state"] == "blocked":
                        assert said["fixes"] and all(said["fixes"]), (tool_id, said)
                        assert len(said["fixes"]) == len(said["reasons"])


def test_plan_4_3_evaluate_says_not_applicable_blocked_or_available(monkeypatch):
    _world(monkeypatch, roles={"leiden_r1": "clusters"})
    imaging = graph.evaluate(graph.Context({"cells": []}, WORKS["imaging"]))
    assert imaging["normalize"]["state"] == "not_applicable"
    assert imaging["cluster"]["state"] == "available"
    assert imaging["region_enrichment"] == {"state": "blocked", "reasons": ["Requires ROIs"],
                                            "fixes": ["regions"], "needs": ["regions"]}
    counts = graph.evaluate(graph.Context({"cells": []}, WORKS["counts"]))
    assert counts["cluster"]["reasons"] == ["Requires normalized counts", "Requires PCA & neighbors"]
    assert counts["cluster"]["fixes"] == ["normalize", "pca"]
    assert counts["gate"]["state"] == "not_applicable"


def test_plan_4_1_downstream_effects_are_computed_from_gives():
    assert {"markers", "name_groups", "composition", "distance", "umap"} <= set(graph.downstream("cluster"))
    assert {"pca", "cluster", "umap", "markers"} <= set(graph.downstream("normalize"))
    assert {"cluster", "umap"} <= set(graph.downstream("pca"))
    assert "celltypes" in graph.downstream("gate") and "celltypes" in graph.downstream("gating")
    assert "subset" in graph.downstream("quality")
    assert "region_enrichment" in graph.downstream("regions")
    assert graph.downstream("composition") == []


def test_plan_4_3_recommend_puts_repairs_first_then_next_edges(monkeypatch):
    _world(monkeypatch, roles={"leiden_r1": "clusters"})
    document = {"cells": [{"id": "c1", "tool": "cluster", "run": {"status": "done"}},
                          {"id": "c2", "tool": "composition", "run": {"status": "done"}}], "context": {}}
    ranked = graph.recommend(graph.Context(document, WORKS["imaging"]), after=document["cells"][0],
                             derived={"c2": {"state": "outdated", "cause": "Clustering was rerun at 10:00."}})
    assert ranked[0] == {"kind": "repair", "cell": "c2", "tool": "composition",
                         "why": "Clustering was rerun at 10:00."}
    assert [r["tool"] for r in ranked[1:]] == ["markers", "umap"]


def test_plan_4_2_the_matrix_lists_every_function_from_the_command_line(registry):
    out = io.StringIO()
    with redirect_stdout(out):
        assert graph.main(["--matrix", "--json"]) == 0
    rows = json.loads(out.getvalue())
    assert len(rows) == len(registry) == _expected() and not [r for r in rows if r["class"] == "unclassified"]
    cluster = next(r for r in rows if r["function"] == "pp.neighbors")
    assert cluster["class"] == "step" and cluster["given_by"]["obsm:X_pca"] == []
    text = io.StringIO()
    with redirect_stdout(text):
        graph.main(["--matrix"])
    assert text.getvalue().startswith("| Function | Class |")


#: Added with sm.im (segment and quantify an image) and cellular polarization, 2026-12-12.
IMAGE_FUNCTIONS = ("im.editMask", "im.exportMask", "im.fineTune", "im.importMask", "im.models", "im.polarization",
                   "im.quantify", "im.recommendChannels", "im.segment", "im.segmentationQc", "im.suggestRegions",
                   "im.trainingSet",
                   "pl.segmentationPreview", "pl.spatialPolarization", "sp.spatialPolarization")


#: Hotspots of several at once, 2026-12-26. Its views are offered only where SCIMAP Pro draws them.
NEW_FIGURES = ("pl.spatialHotspots", "pl.spatialAggregate", "pl.roiContrast", "sp.spatialRegions", "tl.sampleSize",
               "tl.checkLabels")


def _expected() -> int:
    """150 functions; from SCIMAP Pro 0.1.38 one fewer, where tl.autoPhenotype became sc.phenotype, and one
    more each for io.fetchExampleData and hl.toPlexora, both added with the tutorials, and for each of the image
    and polarization functions (IMAGE_FUNCTIONS)."""
    from plexora.plugins.scimap.server import install
    return (150 - bool(install.feature_one_phenotype()) + bool(install.has_function("io.fetchExampleData"))
            + bool(install.has_function("hl.toPlexora"))
            + sum(bool(install.has_function(k)) for k in (*IMAGE_FUNCTIONS, *NEW_FIGURES)))
