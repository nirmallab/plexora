"""The guide engine on the server, with no SCIMAP Pro and no notebook on disk: the schema and its validator,
resolving a guide for a kind of data, the predicates over hand-built notebooks, and progress merging.

The guides here are written into a temporary directory (`guide.GUIDES_DIR`), so these tests do not depend on
the shipped content; `test_shipped_guides_validate` checks that separately."""

from __future__ import annotations

import re
import textwrap

import pytest

from plexora.plugins.scimap.server import gates, guide, tools
from plexora.plugins.scimap.server.adapter import RunError

MODULES = {
    "prepare": """
        id: prepare
        tool: prepare
        title: Prepare the data
        done_when: {cell: {tool: prepare, is: result}}
        steps:
          - id: run
            title: Prepare {n_cells} {units}
            target: {anchor: cell.run}
            text:
              why: "Your {n_images} {sample}s hold {n_features} {features}, for example {feature_examples}."
              how: "Distances are in {coord_unit}."
            complete:
              when: {cell: {tool: prepare, is: result}}
              on: click
            bind: {cell: {tool: prepare, pick: latest}}
    """,
    "cluster": """
        id: cluster
        tool: cluster
        title: Clustering
        summary: Groups {units} by their {feature} {values}.
        done_when: {column: {role: clusters}}
        steps:
          - id: add
            title: Add Clustering
            target: {anchor: tool}
            text: {why: "Groups {units}."}
            variants:
              - when: {images: {min: 2}}
                text: {why: "Groups {units} across {n_images} {sample}s."}
              - when: {images: {min: 3}}
                text: {why: "Many {sample}s."}
            complete: {when: {cell: {tool: cluster, is: present}}, on: click}
            bind: {cell: {tool: cluster, pick: new}}
          - id: run
            title: Run {@add.label}
            target: {anchor: cell.run, cell: "@add"}
            text: {look: "{@add.groups} groups in {@add.label}"}
            complete:
              when: {cell: {ref: "@add", is: result}}
              skip_when: {cell: {ref: "@add", is: result, param: {method: kmeans}}}
          - id: read
            title: Read the heatmap
            text: {why: Reading.}
          - id: imaging_only
            title: Only for images
            when: {mode: [imaging]}
            text: {why: Images.}
    """,
    "celltypes": """
        id: celltypes.gating
        tool: celltypes
        title: Cell types from gates
        steps:
          - id: add
            title: Add it
            text: {why: Rules.}
            complete: {when: {cell: {tool: celltypes, is: present}}}
            bind: {cell: {tool: celltypes}}
    """,
    "normalize": """
        id: normalize
        tool: normalize
        title: Normalize
        steps:
          - id: run
            title: Normalize the {values}
            text: {why: "Counts."}
            complete: {when: {layer: log}}
    """,
    "compare": """
        id: compare
        tool: compare
        title: Compare
        steps:
          - id: add
            title: Compare
            text: {why: "Per {sample}."}
    """,
}

GUIDE = """
    id: first
    title: First analysis of your {units}
    summary: From the table to the tissue.
    version: 1
    applies: {mode: [imaging, st-cell, st-spot, st-bin]}
    docs: [{label: Tutorial, url: "https://scimap.xyz/"}]
    stages:
      - {id: prepare, title: Prepare, module: prepare}
      - {id: normalize, title: Normalize, module: normalize, requires: [prepare]}
      - id: identity
        title: "{Identity}s"
        requires: [prepare]
        choose:
          prompt: From gates, or by clustering?
          options:
            - {id: gates, title: From gates, module: celltypes.gating, recommend_when: {gates: {min: 1}}}
            - {id: clusters, title: By clustering, module: cluster}
      - {id: compare, title: Compare, module: compare, when: {images: {min: 2}}, optional: true,
         requires: [identity]}
"""

SMALL = """
    id: small
    title: Only images
    summary: Short.
    version: 2
    applies: {mode: [imaging]}
    stages:
      - {id: prepare, title: Prepare, module: prepare}
"""


def _write(base, modules=None, guides=None):
    (base / "modules").mkdir(parents=True, exist_ok=True)
    for name, text in (MODULES if modules is None else modules).items():
        (base / "modules" / f"{name}.yaml").write_text(textwrap.dedent(text), encoding="utf-8")
    for name, text in ({"first": GUIDE, "small": SMALL} if guides is None else guides).items():
        (base / f"{name}.yaml").write_text(textwrap.dedent(text), encoding="utf-8")


@pytest.fixture
def guides_dir(tmp_path, monkeypatch):
    base = tmp_path / "guides"
    _write(base)
    monkeypatch.setattr(guide, "GUIDES_DIR", base)
    monkeypatch.setattr(gates, "state", lambda document: {})
    return base


def _availability(mode="imaging", **off):
    hidden = set() if mode.startswith("st-") else {"normalize", "pca", "svg"}
    out = {}
    for tid in tools.TOOLS:
        if tid in hidden:
            out[tid] = {"enabled": False, "reason": "", "link": None, "hidden": True}
        elif tid in off:
            out[tid] = {"enabled": False, "reason": off[tid][0], "link": off[tid][1]}
        else:
            out[tid] = {"enabled": True, "reason": "", "link": None}
    return out


WORK = {"exists": True, "n_cells": 3000, "images": ["a"], "markers": ["DNA1", "CD3", "CD4", "CD8", "CD20"],
        "columns": [{"name": "imageid", "kind": "category", "n": 1, "categories": ["a"]}], "layers": [],
        "obsm": [], "image_column": "imageid", "coordinate_unit": "px"}


def _cell(cid, tool, status=None, label=None, created=0.0, params=None, stale=None, previous=None):
    run = None
    if status:
        run = {"run_id": f"run_{cid}", "status": status, "effective": {"label": label, "inputs": {}}}
        if previous:
            run["previous"] = previous
    return {"id": cid, "tool": tool, "params": params or {}, "run": run, "stale": stale, "created_at": created}


def _bits(document, mode="imaging", availability=None, roles=None):
    return {"availability": availability or _availability(mode), "roles": roles if roles is not None else {},
            "data_type": {"mode": mode, "chip": f"chip {mode}"}, "cells": document["cells"]}


def _doc(*cells, projects=("a",)):
    return {"id": "nb_000000000000", "context": {"kind": "project", "id": "a", "projects": list(projects)},
            "cells": list(cells)}


# -- the validator --------------------------------------------------------------------------------------------------


def test_the_test_guides_are_valid(guides_dir):
    assert guide.validate_all() == []
    cat = guide.load()
    assert sorted(cat.guides) == ["first", "small"]
    assert "celltypes.gating" in cat.modules


def test_a_bare_on_key_reads_as_the_word(guides_dir):
    # PyYAML reads `on:` as True; the schema means "on".
    raw = guide.load().modules["prepare"]
    assert raw["steps"][0]["complete"]["on"] == "click"


@pytest.mark.parametrize("change, expected", [
    (lambda t: t.replace("title: Clustering\n", "title: Clustering\ncolour: red\n"), "unknown key 'colour'"),
    (lambda t: t.replace("anchor: tool}", "anchor: sidebar}"), "unknown anchor 'sidebar'"),
    (lambda t: t.replace("{images: {min: 2}}", "{weather: sunny}"), "unknown predicate 'weather'"),
    (lambda t: t.replace("bind: {cell: {tool: cluster, pick: new}}", "bind: {cell: {tool: tsne, pick: new}}"),
     "unknown tool 'tsne'"),
    (lambda t: t.replace('cell: "@add"}', 'cell: "@nowhere"}'), "@nowhere names no step"),
    (lambda t: t.replace("{@add.groups}", "{@ghost.groups}"), "names no step of this module"),
    (lambda t: t.replace('"Groups {units}."', '"Groups {widgets}."'), "unknown slot {widgets}"),
    (lambda t: t.replace("{why: Reading.}", "{why: Reading., tip: no}"), "unknown key 'tip'"),
    (lambda t: t.replace("is: present}", "is: finished}"), ".is must be one of"),
    (lambda t: t.replace("  - id: read\n", "  - id: add\n"), "step ids are not unique"),
])
def test_the_validator_rejects_what_the_schema_does_not_name(guides_dir, change, expected):
    path = guides_dir / "modules" / "cluster.yaml"
    path.write_text(change(path.read_text(encoding="utf-8")), encoding="utf-8")
    errors = guide.validate_all()
    assert any(expected in e for e in errors), errors
    # The broken module takes its guide out of the catalogue; the other guide stays.
    cat = guide.load()
    assert "cluster" not in cat.modules and "first" not in cat.guides and "small" in cat.guides


@pytest.mark.parametrize("change, expected", [
    (lambda t: t.replace("requires: [prepare]}", "requires: [compare]}", 1)
     .replace("requires: [identity]}", "requires: [normalize]}"), "form a cycle"),
    (lambda t: t.replace("module: compare,", "module: missing,"), "no module 'missing'"),
    (lambda t: re.sub(r"\n *- \{id: clusters[^\n]*", "", t),
     "needs two options or more"),
    (lambda t: t.replace("requires: [identity]", "requires: [nowhere]"), "requires must list stages"),
    (lambda t: t.replace("{images: {min: 2}}", "{progress: {step: prepare/prepare/nope, is: done}}"),
     "no step 'prepare/prepare/nope'"),
    (lambda t: t.replace("{images: {min: 2}}", "{progress: {step: run, is: done}}"),
     "must be a global step id"),
    (lambda t: t.replace("version: 1\n", ""), "missing 'version'"),
    (lambda t: t.replace("applies: {mode: [imaging,", "applies: {mode: [microscopy,"), "applies.mode"),
])
def test_the_validator_checks_a_guides_structure(guides_dir, change, expected):
    path = guides_dir / "first.yaml"
    path.write_text(change(path.read_text(encoding="utf-8")), encoding="utf-8")
    errors = guide.validate_all()
    assert any(expected in e for e in errors), errors
    assert "first" not in guide.load().guides


def test_a_guide_that_will_not_parse_is_left_out(guides_dir):
    (guides_dir / "broken.yaml").write_text("id: [unclosed\n", encoding="utf-8")
    assert any("broken.yaml" in e for e in guide.validate_all())
    assert sorted(guide.load().guides) == ["first", "small"]


def test_the_catalogue_is_read_again_when_a_file_changes(guides_dir):
    assert "small" in guide.load().guides
    (guides_dir / "small.yaml").unlink()
    assert "small" not in guide.load().guides


# -- resolving --------------------------------------------------------------------------------------------------------


def _resolve(gid="first", mode="imaging", work=WORK, cells=(), progress=None, availability=None):
    doc = _doc(*cells)
    return guide.resolve(gid, doc, work, _bits(doc, mode, availability), progress)


def test_a_pending_tools_module_waits_quietly_and_its_option_drops_out(guides_dir, monkeypatch):
    """A module for a tool this Plexora does not have yet (PENDING_TOOLS) is no error: it is left
    out, and the option made of it is not offered until the tool lands."""
    monkeypatch.setattr(guide, "PENDING_TOOLS", frozenset({"later"}))
    (guides_dir / "modules" / "later.yaml").write_text(textwrap.dedent("""
        id: later
        tool: later
        title: Not here yet
        steps:
          - {id: add, title: Add it, target: {anchor: tool}, text: {why: Soon.}}
    """), encoding="utf-8")
    line = "- {id: clusters, title: By clustering, module: cluster}"
    text = (guides_dir / "first.yaml").read_text(encoding="utf-8")
    indent = text.split(line)[0].rsplit("\n", 1)[1]
    text = text.replace(line, line + "\n" + indent + "- {id: later, title: Later, module: later}")
    (guides_dir / "first.yaml").write_text(text, encoding="utf-8")
    assert guide.validate_all() == []
    options = [o["id"] for o in next(s for s in _resolve()["stages"] if s["id"] == "identity")["choose"]["options"]]
    assert options == ["gates", "clusters"]
    # An unknown tool that is not pending is still an error.
    monkeypatch.setattr(guide, "PENDING_TOOLS", frozenset())
    assert any("unknown tool 'later'" in e for e in guide.validate_all())


def test_resolve_expands_modules_under_global_ids(guides_dir):
    g = _resolve()
    assert [s["id"] for s in g["stages"]] == ["prepare", "identity"]   # normalize hidden, compare needs 2 images
    assert g["version"] == 1 and g["docs"] == [{"label": "Tutorial", "url": "https://scimap.xyz/"}]
    prepare = g["stages"][0]
    assert prepare["choose"] is None and prepare["optional"] is False and prepare["requires"] == []
    step = prepare["steps"][0]
    assert step["id"] == "prepare/prepare/run" and step["host"] == "scimap.notebook"
    assert step["target"] == {"anchor": "cell.run", "tool": "prepare"}
    assert step["complete"] == {"has_when": True, "on": "click", "skip_when": False}
    assert step["advance"] == "auto" and step["prefer"] is None and step["docs"] == []
    assert set(step["text"]) == set(guide.TEXT_SLOTS)
    identity = g["stages"][1]
    assert identity["steps"] == [] and identity["requires"] == ["prepare"]
    options = identity["choose"]["options"]
    assert [o["id"] for o in options] == ["gates", "clusters"]
    ids = [s["id"] for s in options[1]["steps"]]
    assert ids == ["identity.clusters/cluster/add", "identity.clusters/cluster/run",
                   "identity.clusters/cluster/read", "identity.clusters/cluster/imaging_only"]
    run = options[1]["steps"][1]
    assert run["target"]["cell"] == "@identity.clusters/cluster/add"
    assert run["title"] == "Run {@identity.clusters/cluster/add.label}"
    assert run["text"]["look"] == ("{@identity.clusters/cluster/add.groups} groups in "
                                   "{@identity.clusters/cluster/add.label}")
    assert run["complete"] == {"has_when": True, "on": None, "skip_when": True}
    read = options[1]["steps"][2]
    assert read["advance"] == "manual" and read["complete"]["has_when"] is False


def test_resolve_drops_stages_of_hidden_tools_and_by_when(guides_dir):
    st = _resolve(mode="st-cell")
    assert [s["id"] for s in st["stages"]] == ["prepare", "normalize", "identity"]
    # A step whose `when` is false for the data is dropped.
    clusters = st["stages"][2]["choose"]["options"][1]["steps"]
    assert "identity.clusters/cluster/imaging_only" not in [s["id"] for s in clusters]
    two = _resolve(work={**WORK, "images": ["a", "b"]})
    assert [s["id"] for s in two["stages"]] == ["prepare", "identity", "compare"]
    assert two["stages"][2]["optional"] is True and two["stages"][2]["requires"] == ["identity"]
    # A stage whose tool is hidden drops with it, and so does a choice left with no option.
    av = _availability()
    av["celltypes"]["hidden"] = True
    av["cluster"]["hidden"] = True
    g = _resolve(availability=av)
    assert [s["id"] for s in g["stages"]] == ["prepare"]


def test_variants_pick_the_later_matching_text(guides_dir):
    def why(work):
        return _resolve(work=work)["stages"][1]["choose"]["options"][1]["steps"][0]["text"]["why"]

    assert why(WORK) == "Groups cells."
    assert why({**WORK, "images": ["a", "b"]}) == "Groups cells across 2 images."
    assert why({**WORK, "images": ["a", "b", "c"]}) == "Many images."


def _strings(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, str):
        yield value


@pytest.mark.parametrize("mode", ["imaging", "st-cell", "st-spot", "st-bin"])
def test_slots_are_filled_for_every_kind_of_data(guides_dir, mode):
    work = {**WORK, "markers": ["DAPI", "EPCAM", "CD3E", "MS4A1", "PTPRC"], "coordinate_unit": "um"}
    g = _resolve(mode=mode, work=work)
    left = [slot for text in _strings(g) for slot in re.findall(r"\{[^{}]*\}", text)]
    assert all(s.startswith("{@") for s in left), left
    step = g["stages"][0]["steps"][0]
    unit = {"imaging": "cells", "st-cell": "cells", "st-spot": "spots", "st-bin": "bins"}[mode]
    feature = "markers" if mode == "imaging" else "genes"
    sample = "image" if mode == "imaging" else "sample"
    assert step["title"] == f"Prepare 3,000 {unit}"
    assert step["text"]["why"] == f"Your 1 {sample}s hold 5 {feature}, for example EPCAM, CD3E and MS4A1."
    assert step["text"]["how"] == "Distances are in µm."


def test_slots_before_prepare_read_plainly(guides_dir):
    g = _resolve(work={"exists": False})
    step = g["stages"][0]["steps"][0]
    assert step["title"] == "Prepare the cells"
    assert "{" not in step["text"]["why"] and "pixels" in step["text"]["how"]


def test_a_single_tool_tutorial_is_its_module_as_one_stage(guides_dir):
    g = _resolve("tool:cluster")
    assert g["id"] == "tool:cluster" and [s["id"] for s in g["stages"]] == ["cluster"]
    assert g["stages"][0]["steps"][0]["id"] == "cluster/cluster/add"
    assert g["stages"][0]["steps"][1]["target"]["cell"] == "@cluster/cluster/add"
    with pytest.raises(guide.UnknownGuide):
        _resolve("tool:nothing")
    with pytest.raises(guide.UnknownGuide):
        _resolve("nothing")


# -- predicates -------------------------------------------------------------------------------------------------------


def _ctx(document, work=WORK, mode="imaging", roles=None, availability=None, entry=None):
    return guide._Ctx(document, work, _bits(document, mode, availability, roles), entry or {})


def _true(p, ctx):
    return guide.evaluate(p, ctx)[0]


def test_data_predicates(monkeypatch, guides_dir):
    doc = _doc()
    work = {**WORK, "images": ["a", "b"], "layers": ["log"], "obsm": ["X_pca"],
            "columns": [{"name": "leiden", "kind": "category", "n": 4}]}
    ctx = _ctx(doc, work, roles={"leiden": "clusters"})
    assert _true(True, ctx) and not _true(False, ctx)
    assert _true({"mode": ["imaging"]}, ctx) and not _true({"mode": ["st-cell"]}, ctx)
    assert _true({"images": {"min": 2, "max": 2}}, ctx) and not _true({"images": {"min": 3}}, ctx)
    assert _true({"feature": {"any": ["cd3", "X"]}}, ctx) and not _true({"feature": {"any": ["PANCK"]}}, ctx)
    assert _true({"layer": "log"}, ctx) and not _true({"layer": "counts"}, ctx)
    assert _true({"obsm": "X_pca"}, ctx) and not _true({"obsm": "X_umap"}, ctx)
    assert _true({"column": {"role": "clusters"}}, ctx) and _true({"column": {"role": "labels"}}, ctx)
    assert not _true({"column": {"role": "neighborhoods"}}, ctx)
    assert _true({"column": {"name": "leiden"}}, ctx) and not _true({"column": {"name": "kmeans"}}, ctx)
    assert _true({"all": [{"layer": "log"}, {"not": {"layer": "x"}}]}, ctx)
    assert _true({"any": [False, {"obsm": "X_pca"}]}, ctx) and not _true({"any": [False, False]}, ctx)


def test_tool_gates_samples_and_progress_predicates(monkeypatch, guides_dir):
    doc = _doc()
    av = _availability(cluster=("Requires prepared data", None))
    ctx = _ctx(doc, availability=av, entry={"steps": {"x/y/z": {"s": "skipped"}}})
    assert _true({"tool": {"id": "umap", "is": "enabled"}}, ctx)
    assert _true({"tool": {"id": "cluster", "is": "blocked"}}, ctx)
    assert not _true({"tool": {"id": "cluster", "is": "enabled"}}, ctx)
    assert _true({"tool": {"id": "cluster", "is": "listed"}}, ctx)
    assert not _true({"tool": {"id": "normalize", "is": "listed"}}, ctx)    # hidden for images
    assert not _true({"tool": {"id": "normalize", "is": "blocked"}}, ctx)
    assert _true({"progress": {"step": "x/y/z", "is": "skipped"}}, ctx)
    assert not _true({"progress": {"step": "x/y/z", "is": "done"}}, ctx)
    monkeypatch.setattr(gates, "state", lambda document: {"CD3": ["a"], "CD4": ["a"]})
    ctx = _ctx(doc)
    assert _true({"gates": {"min": 2}}, ctx) and not _true({"gates": {"min": 3}}, ctx)
    assert _true({"gates": {"features": ["CD3"]}}, ctx) and not _true({"gates": {"features": ["CD8"]}}, ctx)
    ctx = _ctx(doc)
    ctx._samples = {"columns": ["condition", "patient"],
                    "rows": {"a": {"condition": "x", "patient": "1"}, "b": {"condition": "x", "patient": "2"},
                             "c": {"condition": "y", "patient": "3"}}}
    assert _true({"samples": {"groups_min": 2}}, ctx)
    assert not _true({"samples": {"groups_min": 2, "per_group_min": 2}}, ctx)
    assert _true({"samples": {"groups_min": 3}}, ctx)        # patient: three groups of one


def test_cell_predicates_read_the_steps_as_the_page_does(guides_dir):
    done = _cell("c_00000001", "cluster", "done", "leiden_r1", created=10)
    stale = _cell("c_00000002", "cluster", "done", "kmeans_k4", created=20, params={"method": "kmeans"},
                  stale={"reason": "Prepare data was rerun."})
    rerun = _cell("c_00000003", "umap", "failed", created=30,
                  previous={"run_id": "run_old", "status": "done", "effective": {"label": "umap"}})
    doc = _doc(done, stale, rerun, {**_cell("c_00000004", "markers", created=40), "state": "running"})
    ctx = _ctx(doc)
    assert guide.evaluate({"cell": {"tool": "cluster", "is": "present"}}, ctx) == (
        True, {"cell_id": "c_00000002", "run_id": "run_c_00000002"})     # the newest
    assert _true({"cell": {"tool": "cluster", "is": "outdated"}}, ctx)
    assert _true({"cell": {"tool": "cluster", "is": "result"}}, ctx)
    assert _true({"cell": {"tool": "cluster", "is": "result", "param": {"method": "kmeans"}}}, ctx)
    # A setting left at its default matches the default.
    assert guide.evaluate({"cell": {"tool": "cluster", "is": "result", "param": {"method": "leiden"}}}, ctx)[1] \
        == {"cell_id": "c_00000001", "run_id": "run_c_00000001"}
    assert not _true({"cell": {"tool": "cluster", "is": "failed"}}, ctx)
    # A failed rerun still shows the last good result: "has been run" stays true.
    assert guide.evaluate({"cell": {"tool": "umap", "is": "result"}}, ctx) == (
        True, {"cell_id": "c_00000003", "run_id": "run_old"})
    assert _true({"cell": {"tool": "umap", "is": "failed"}}, ctx)
    assert _true({"cell": {"tool": "markers", "is": "running"}}, ctx)
    assert not _true({"cell": {"tool": "markers", "is": "result"}}, ctx)
    assert not _true({"cell": {"tool": "distance", "is": "present"}}, ctx)
    # A ref reads through the bindings.
    ctx.bindings = {"s/m/add": "c_00000001"}
    assert guide.evaluate({"cell": {"ref": "@s/m/add", "is": "result"}}, ctx)[1]["cell_id"] == "c_00000001"
    assert not _true({"cell": {"ref": "@s/m/add", "is": "outdated"}}, ctx)
    assert not _true({"cell": {"ref": "@s/m/other", "is": "present"}}, ctx)
    # A tool predicate prefers the current step's own cell.
    ctx.current = "s/m/add"
    assert guide.evaluate({"cell": {"tool": "cluster", "is": "present"}}, ctx)[1]["cell_id"] == "c_00000001"


# -- state --------------------------------------------------------------------------------------------------------------


def _state(gid="first", cells=(), progress=None, work=WORK, mode="imaging", availability=None, roles=None):
    doc = _doc(*cells)
    return guide.state(gid, doc, work, _bits(doc, mode, availability, roles), progress)


def test_state_after_prepare(guides_dir):
    prepared = _cell("c_00000001", "prepare", "done", created=1)
    s = _state(cells=[prepared], availability=_availability(celltypes=("Requires gates: set some in Gating first",
                                                                       "gating")))
    assert s["guide"] == "first" and s["rev"] == 0
    assert s["steps"]["prepare/prepare/run"] == {"met": True, "skip": False, "failed": False,
                                                 "basis": {"cell_id": "c_00000001", "run_id": "run_c_00000001"}}
    assert s["stages"]["prepare"]["done"] is True and s["stages"]["prepare"]["available"] is True
    assert s["bindings"] == {"prepare/prepare/run": "c_00000001"}
    assert s["steps"]["identity.clusters/cluster/add"]["met"] is False
    # Gates first is recommended only when there are gates; with none, clustering's tool decides availability.
    ident = s["stages"]["identity"]
    assert ident["options"] == {"gates": {"done": False, "recommended": False},
                                "clusters": {"done": False, "recommended": False}}
    assert ident["available"] is False and ident["reason"] == "Requires gates: set some in Gating first"
    assert ident["link_stage"] is None   # gating is no stage of this guide
    assert s["facts"] == {"mode": "imaging", "chip": "chip imaging", "n_cells": 3000, "n_images": 1,
                          "n_features": 5, "feature_word": "marker"}
    assert s["cells"] == {"c_00000001": {"state": "done", "tool": "prepare"}}
    assert s["live"] == {}


def test_state_follows_a_choice_bindings_and_live_slots(guides_dir):
    work = {**WORK, "columns": WORK["columns"] + [{"name": "leiden_r1", "kind": "category", "n": 7,
                                                    "categories": [str(i) for i in range(7)]}]}
    old = _cell("c_00000001", "cluster", "done", "old", created=1)
    new = _cell("c_00000002", "cluster", "done", "leiden_r1", created=5000,
                stale={"reason": "Prepare data was rerun."})
    progress = {"active": "first", "guides": {"first": {"started": 2_000_000.0, "choices": {"identity": "clusters"}}}}
    s = _state(cells=[old, new], progress=progress, work=work, roles={"leiden_r1": "clusters"})
    add = "identity.clusters/cluster/add"
    # `pick: new`: the newest step of the tool added since the guide started.
    assert s["bindings"][add] == "c_00000002"
    assert s["live"] == {f"{add}.label": "leiden_r1", f"{add}.groups": 7}
    assert s["steps"]["identity.clusters/cluster/run"]["met"] is True
    assert s["stages"]["identity"]["done"] is True
    assert s["stages"]["identity"]["outdated"] is True
    assert s["stages"]["identity"]["outdated_reason"] == "Prepare data was rerun."
    # A binding stored by the person wins while its step exists...
    progress["guides"]["first"]["bindings"] = {add: "c_00000001"}
    s = _state(cells=[old, new], progress=progress, work=work)
    assert s["bindings"][add] == "c_00000001" and s["live"][f"{add}.label"] == "old"
    # ...and is dropped when the step is deleted: the rule binds again.
    s = _state(cells=[new], progress=progress, work=work)
    assert s["bindings"][add] == "c_00000002"
    # With no cluster step at all, nothing is bound and the run step is not met.
    s = _state(cells=[], progress=progress, work=work)
    assert add not in s["bindings"] and s["steps"]["identity.clusters/cluster/run"]["met"] is False


def test_skip_failed_and_link_stage(guides_dir):
    km = _cell("c_00000001", "cluster", "done", "kmeans_k4", params={"method": "kmeans"})
    s = _state(cells=[km])
    run = s["steps"]["identity.clusters/cluster/run"]
    assert run["met"] is True and run["skip"] is True
    broken = _cell("c_00000002", "cluster", "failed")
    s = _state(cells=[broken])
    assert s["steps"]["identity.clusters/cluster/add"]["failed"] is True
    assert s["steps"]["identity.clusters/cluster/run"]["failed"] is True   # through its target's cell
    # A blocked tool names the stage (in this guide) whose tool it needs.
    av = _availability(compare=("Requires cell labels", "cluster"))
    s = _state("first", work={**WORK, "images": ["a", "b"]}, availability=av,
               progress={"guides": {"first": {"choices": {"identity": "clusters"}}}})
    assert s["stages"]["compare"] == {"available": False, "reason": "Requires cell labels", "link_stage": "identity",
                                      "done": False, "outdated": False, "outdated_reason": "", "options": {}}


def test_a_stage_with_no_done_when_is_done_when_its_steps_are(guides_dir):
    s = _state(work={**WORK, "images": ["a", "b"]})
    assert s["stages"]["compare"]["done"] is False
    progress = {"guides": {"first": {"steps": {"compare/compare/add": {"s": "done", "by": "user", "at": 1}}}}}
    s = _state(work={**WORK, "images": ["a", "b"]}, progress=progress)
    assert s["stages"]["compare"]["done"] is True


# -- the catalogue ---------------------------------------------------------------------------------------------------------


def test_catalog_lists_what_fits_and_the_single_tool_tutorials(guides_dir):
    doc = _doc()
    cat = guide.catalog(doc, WORK, _bits(doc), None)
    assert [g["id"] for g in cat["guides"]] == ["first", "small"]
    assert [g["recommended"] for g in cat["guides"]] == [True, False]
    assert cat["guides"][0]["title"] == "First analysis of your cells"
    assert cat["guides"][0]["resume"] is None and cat["guides"][0]["status"] is None
    assert cat["tools"]["cluster"] == {"guide": "tool:cluster", "stage": "cluster"}
    assert "normalize" not in cat["tools"]           # hidden for images
    st = guide.catalog(doc, WORK, _bits(doc, "st-spot"), None)
    assert [g["id"] for g in st["guides"]] == ["first"] and "normalize" in st["tools"]
    progress = {"guides": {"first": {"status": "active",
                                     "steps": {"prepare/prepare/run": {"s": "done", "by": "baseline", "at": 1}}}}}
    first = guide.catalog(doc, WORK, _bits(doc), progress)["guides"][0]
    # prepare (1 step) + the first option of the choice, gates (1 step).
    assert first["resume"] == {"done": 1, "total": 2} and first["status"] == "active"


# -- progress ------------------------------------------------------------------------------------------------------------


def test_marks_merge_commutatively(guides_dir):
    a = [{"op": "mark", "guide": "first", "step": "prepare/prepare/run", "s": "done", "by": "action", "at": 100,
          "basis": {"cell_id": "c_1", "run_id": "r"}}]
    b = [{"op": "mark", "guide": "first", "step": "prepare/prepare/run", "s": "skipped", "by": "user", "at": 50,
          "basis": None},
         {"op": "choose", "guide": "first", "stage": "identity", "option": "clusters"}]
    one = guide.merge(guide.merge(None, a), b)
    two = guide.merge(guide.merge(None, b), a)
    assert one == two
    assert one["guides"]["first"]["steps"]["prepare/prepare/run"]["s"] == "done"
    assert one["guides"]["first"]["choices"] == {"identity": "clusters"}
    assert one["rev"] == 2
    # An unmark older than the mark does not undo it; a newer one does.
    kept = guide.merge(one, [{"op": "unmark", "guide": "first", "step": "prepare/prepare/run", "at": 10}])
    assert "prepare/prepare/run" in kept["guides"]["first"]["steps"]
    gone = guide.merge(one, [{"op": "unmark", "guide": "first", "step": "prepare/prepare/run", "at": 1000}])
    assert gone["guides"]["first"]["steps"] == {}


def test_start_exit_restart_and_the_rest(guides_dir):
    p = guide.merge(None, [{"op": "start", "guide": "first"}])
    assert p["active"] == "first" and p["guides"]["first"]["status"] == "active" and p["hidden"] is False
    p = guide.merge(p, [{"op": "set_current", "guide": "first", "step": "identity.clusters/cluster/run"},
                        {"op": "bind", "guide": "first", "step": "identity.clusters/cluster/add", "cell": "c_1"},
                        {"op": "push", "guide": "first", "step": "identity.clusters/cluster/run"},
                        {"op": "set_current", "guide": "first", "step": "prepare/prepare/run"},
                        {"op": "hide", "hidden": True}, {"op": "offered"}])
    entry = p["guides"]["first"]
    assert entry["stack"] == ["identity.clusters/cluster/run"] and entry["current"] == "prepare/prepare/run"
    assert p["hidden"] is True and p["auto_offered"] is True
    p = guide.merge(p, [{"op": "pop", "guide": "first"}])
    assert p["guides"]["first"]["current"] == "identity.clusters/cluster/run" and p["guides"]["first"]["stack"] == []
    p = guide.merge(p, [{"op": "bind", "guide": "first", "step": "identity.clusters/cluster/add", "cell": None}])
    assert p["guides"]["first"]["bindings"] == {}
    p = guide.merge(p, [{"op": "mark", "guide": "first", "step": "prepare/prepare/run", "s": "done", "by": "baseline",
                         "basis": None},
                        {"op": "exit", "guide": "first"}])
    assert p["active"] is None and p["guides"]["first"]["status"] == "exited"
    assert p["guides"]["first"]["steps"]["prepare/prepare/run"]["by"] == "baseline"
    p = guide.merge(p, [{"op": "restart", "guide": "first"}])
    entry = p["guides"]["first"]
    assert p["active"] == "first" and entry["status"] == "active"
    assert entry["steps"] == {} and entry["choices"] == {} and entry["bindings"] == {} and entry["stack"] == []
    assert entry["current"] is None
    # Starting at a stage begins at its first step.
    p = guide.merge(p, [{"op": "start", "guide": "first", "at": "prepare"}])
    assert p["guides"]["first"]["current"] == "prepare/prepare/run"


def test_start_from_a_cell_binds_its_stage(guides_dir):
    doc = _doc(_cell("c_00000009", "cluster"))
    p = guide.merge(None, [{"op": "start", "guide": "first", "cell": "c_00000009"}], doc)
    entry = p["guides"]["first"]
    assert entry["choices"] == {"identity": "clusters"}
    assert entry["current"] == "identity.clusters/cluster/add"
    assert entry["bindings"]["identity.clusters/cluster/run"] == "c_00000009"
    p = guide.merge(None, [{"op": "start", "guide": "tool:cluster", "cell": "c_00000009"}], doc)
    assert p["active"] == "tool:cluster" and p["guides"]["tool:cluster"]["current"] == "cluster/cluster/add"


@pytest.mark.parametrize("ops", [
    [{"op": "teleport", "guide": "first"}],
    [{"op": "mark", "guide": "first", "step": "a/b/c", "s": "maybe"}],
    [{"op": "mark", "guide": "first", "step": "a/b/c", "s": "done", "by": "robot"}],
    [{"op": "hide"}],
    [{"op": "choose", "guide": "first", "stage": "identity"}],
    "not a list",
])
def test_bad_ops_are_refused(guides_dir, ops):
    with pytest.raises(RunError) as caught:
        guide.merge(None, ops)
    assert caught.value.code == "invalid_input"


def test_an_unknown_guide_is_refused(guides_dir):
    with pytest.raises(guide.UnknownGuide):
        guide.merge(None, [{"op": "start", "guide": "nothing"}])


# -- the shipped guides -----------------------------------------------------------------------------------------------------


def test_shipped_guides_validate():
    base = guide.GUIDES_DIR
    if not any(base.glob("*.yaml")) and not any((base / "modules").glob("*.yaml")):
        pytest.skip("no guides shipped yet (plexora/plugins/scimap/guides is empty)")
    assert guide.validate_all() == []
