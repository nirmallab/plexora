"""The species of the Cell types step (2026-12-14): the Cell Type Builder's Context names one (Human, Mouse or not
set) beside the tissue and disease, and every SCIMAP Pro call of the step reads it.

A mouse panel reads the marker graph's mouse variants of states: GL7 is a germinal-centre B cell and Tfh part in
mouse only (biocognia-markers graph 2026-12-14.2). Not set reads the general states, as for human. A SCIMAP Pro
without `species` cannot run a mouse panel as a mouse panel, so the run is refused rather than called as human.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from werkzeug.datastructures import MultiDict

from plexora.plugins.scimap.server import install, phenostep

WORK = {"markers": ["CD45", "CD3", "CD4", "CD19", "GL7", "DNA1"],
        "image_column": "imageid", "images": ["a"], "columns": [], "raw": True, "x_logged": False}
STATIC = Path(__file__).resolve().parent.parent / "static"


def test_the_species_is_read_from_the_steps_params_and_the_query():
    assert phenostep.species_of({"species": "Mouse"}) == "mouse"
    assert phenostep.species_of({"species": " human "}) == "human"
    assert phenostep.species_of({"species": "rat"}) is None          # only what the marker graph knows
    assert phenostep.species_of({}) is None and phenostep.species_of(None) is None
    assert phenostep.species_of(MultiDict({"species": "mouse"})) == "mouse"   # GET /celltypes/suggest?species=


def test_a_run_carries_the_species_and_is_refused_without_a_scimap_pro_that_reads_it(monkeypatch):
    p = {"engine": "strict", "route": "auto", "tissue": "Spleen", "species": "mouse"}
    monkeypatch.setattr(install, "supports", lambda feature: True)
    kw = phenostep.plan_kwargs(p, WORK, [], [], "celltypes", "imageid", "gated")
    assert kw["species"] == "mouse" and kw["tissue"] == "Spleen"
    # Not set: no species argument at all, so an older SCIMAP Pro runs the step as before.
    assert "species" not in phenostep.plan_kwargs({**p, "species": None}, WORK, [], [], "c", "i", "g")
    monkeypatch.setattr(install, "supports", lambda feature: feature != "species")
    with pytest.raises(ValueError, match="species"):
        phenostep.plan_kwargs(p, WORK, [], [], "celltypes", "imageid", "gated")
    assert "species" not in phenostep.plan_kwargs({**p, "species": None}, WORK, [], [], "c", "i", "g")
    # The builder's reads go on without it: the tree stands on the general states.
    assert phenostep.species_kw("mouse") == {}


def test_the_builder_offers_species_beside_tissue_and_disease_and_stores_it():
    js = (STATIC / "scimapBuilder.js").read_text(encoding="utf-8")
    assert 'const SPECIES = ["Human", "Mouse"]' in js
    assert 'id="ctb-pS"' in js and 'id="ctb-cS"' in js                     # the strip and the toolbar's Context
    assert "species: S.species ? S.species.toLowerCase() : null" in js     # paramsOf and the JSON download
    assert "species: st.species || null" in js                             # POST /celltypes/tree
    assert "@species" in js                                                # the workflow text header


sm = pytest.importorskip("scimappro")
needs = pytest.mark.skipif(not install.supports("species"), reason="needs SCIMAP Pro with species (0.1.41)")


@needs
def test_a_mouse_panel_reads_gl7_as_a_germinal_centre_part(tmp_path, monkeypatch):
    monkeypatch.setenv("BIOCOGNIA_MARKER_GRAPH", str(tmp_path / "lab"))

    def gl7_states(found):
        return [s for s in found["kbStates"] if "GL7+" in s["rule"]]

    general = phenostep.builder_data(WORK, tissue="Spleen")
    mouse = phenostep.builder_data(WORK, tissue="Spleen", species="mouse")
    assert gl7_states(general) == []
    gc = gl7_states(mouse)
    assert gc and all("B cell" in " ".join(s["on"]) or "T" in " ".join(s["on"]) for s in gc)
    # A species the graph does not know is read as none.
    assert gl7_states(phenostep.builder_data(WORK, tissue="Spleen", species="rat")) == []
    # The table's checks and text read it too.
    p = {"rules": [{"name": "B cell", "rule": "CD19+"}], "species": "mouse", "tissue": "Spleen"}
    assert phenostep.check(WORK, p)["ok"]
    assert "@species mouse" in phenostep.text(WORK, p).splitlines()[0]
