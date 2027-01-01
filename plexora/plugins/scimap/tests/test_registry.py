"""One registry for the notebook and the assistant: a tool registered once is on the page, runs, reads as a result
and is offered to the assistant, with nothing written for either. The function step is the first tool made that way;
it is how every other SCIMAP Pro function reaches the notebook."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("scimappro")

from plexora.plugins.scimap.server import functionstep, graph, registry, tools, views  # noqa: E402

GUIDES = Path(__file__).resolve().parents[1] / "guides" / "modules"


def test_every_tool_is_registered_whole():
    assert registry.problems() == []


def test_a_record_says_everything_the_assistant_is_told_and_nothing_else_is_written_for_it():
    assert [r["tool"] for r in registry.capabilities_json()] == registry.offered()
    for tool_id in registry.offered():
        said = registry.record(tool_id)
        assert said["name"] and said["purpose"] and said["limits"], tool_id
        assert bool(said.get("parameters")) == bool([f for f in tools.TOOLS[tool_id]["fields"]
                                                     if tool_id != "function"]) or tool_id == "function", tool_id
        json.dumps(said)
        assert f"\n{tool_id}: " in registry.index(), tool_id


@pytest.fixture
def extra():
    entry = registry.Registration(
        id="zz_probe", category="spatial",
        form={"name": "Probe distances", "icon": "code", "summary": "Counts zebras near rivers.",
              "fields": [{"name": "radius", "label": "Radius", "kind": "number", "default": 30}]},
        graph={"calls": [], "gives": [{"slot": "uns:{label}", "role": "table"}], "next": [], "not_for": []},
        views=(views.TABLE,), opens=("table",), plan=lambda *a: {}, summarize=lambda *a: {})
    before = (tools.CATEGORIES, dict(tools.TOOLS), dict(views.CATALOGUE), dict(views.FAMILY), dict(views.DEFAULTS))
    registry.register(entry)
    yield entry
    tools.CATEGORIES = before[0]
    for held, was in ((tools.TOOLS, before[1]), (views.CATALOGUE, before[2]), (views.FAMILY, before[3]),
                      (views.DEFAULTS, before[4])):
        held.clear()
        held.update(was)
    registry._ADDED.pop("zz_probe")
    graph.ADDED.pop("zz_probe")
    graph.load.cache_clear()
    registry.record.cache_clear()


def test_a_new_tool_reaches_the_page_and_the_assistant_by_registering(extra):
    assert "zz_probe" in [t["id"] for c in tools.describe() for t in c["tools"]]
    assert "zz_probe" in registry.offered() and "zz_probe: Counts zebras" in registry.index()
    said = registry.record("zz_probe")
    assert [p["name"] for p in said["parameters"]] == ["radius"]
    assert registry.search("zebras near rivers")[0]["tool"] == "zz_probe"
    assert registry.check("zz_probe", {"radius": 12}) == []
    assert registry.check("zz_probe", {"raduis": 12})


def test_a_library_tool_without_a_card_is_refused():
    with pytest.raises(ValueError, match="card"):
        registry.register(registry.Registration(
            id="zz_bare", category="advanced", graph={},
            form={"name": "Bare", "icon": "code", "summary": "x", "fields": []}))
    assert "zz_bare" not in tools.TOOLS


@pytest.mark.parametrize("asked, tool", [
    ("which cells sit next to each other", "interaction"),
    ("compare cell type composition between arms", ("composition", "compare")),
    ("how far are T cells from tumor", "distance"),
    ("is macrophage abundance linked to survival", "survival"),
    ("batch effects", "batch"),
    ("name my clusters", "name_groups"),
    ("pseudotime", "sc.pseudotime"),
    ("differential expression between clusters", ("sc.differentialExpression", "markers")),
])
def test_an_analysis_is_found_in_the_persons_own_words(asked, tool):
    """Two are right for some questions: one comes first, and both are in the first three."""
    right = {tool} if isinstance(tool, str) else set(tool)
    found = [f.get("function") or f["tool"] for f in registry.search(asked)]
    assert found[0] in right and right <= set(found[:3]), found


@pytest.mark.parametrize("asked", ["find tumor nests", "draw ROIs around the germinal centers", "outline the islets"])
def test_a_structure_is_found_by_what_draws_it(asked):
    """Its outline first, where SCIMAP Pro draws one; the patches a cell type fills are the count and the test of it."""
    found = [f["tool"] for f in registry.search(asked)]
    if "outline" in tools.TOOLS:
        assert found[0] == "outline"
    elif asked == "find tumor nests":
        assert found[0] == "aggregates"


def test_words_that_name_no_analysis_find_none():
    assert registry.search("hello") == [] and registry.search("") == []


def test_a_function_that_has_a_step_is_sent_to_it():
    assert functionstep.refusal("tl.compareGroups")
    assert "tl.compareGroups" not in functionstep.offered()
    assert functionstep.refusal("tl.cellDensity") is None
    assert functionstep.refusal("tl.noSuchThing")


def test_every_function_offered_describes_itself():
    for key in functionstep.offered():
        said = functionstep.describe(key)
        assert said["name"] and said["summary"], key
        for setting in said["settings"]:
            assert setting["label"] and setting["kind"], (key, setting)
        json.dumps(said)


def test_the_pixel_size_is_the_notebooks_when_it_has_one():
    names = [f["name"] for f in functionstep.fields("tl.cellDensity")]
    assert functionstep.MICRONS in names
    asked = next(s for s in functionstep.describe("tl.cellDensity")["settings"] if s["name"] == functionstep.MICRONS)
    assert not asked["required"]
    assert functionstep._microns(None, {"coordinate_unit": "um"}) == 1.0
    assert functionstep._microns(None, {"microns_per_unit": 0.65}) == 0.65


def test_the_function_step_has_a_guide_like_any_library_tool():
    assert (GUIDES / "function.yaml").exists()


def test_cell_types_alone_finds_the_steps_that_name_them():
    """Each word of it is in most analyses, so none counts by itself."""
    found = [f["tool"] for f in registry.search("cell types", 4)]
    assert found[0] == "celltypes" and {"cluster", "name_groups"} <= set(found)
    assert registry.search("how many of each cell type", 1)[0]["tool"] == "composition"


#: What people ask for in words no analysis is described with, and the analyses that would answer it. Not a list to
#: tune against one by one: `_EVERYDAY` gets a word when it is a common one, and most of these must be found.
ASKED = """
where are the germinal centers: outline
mark the necrotic areas: outline,hotspots,density
draw a margin 50 microns around the tumor: outline,boundary,gradients
are T cells excluded from the tumor: boundary,distance,gradients,interaction
immune infiltration score: composition,boundary,proximity
how close are macrophages to T cells: distance
cells within 20 microns of a tumor cell: distance
how deep do T cells go into the tumor: boundary,gradients
cellular neighborhoods: neighborhoods
clumps of cells: aggregates,outline
where is PD-L1 highest in the tissue: hotspots
which cells are proliferating: expression,gate,composition,celltypes
cell counts per patient: composition
which immune cells are most abundant: composition
difference between treated and untreated: compare
paired samples: compare,mixed_model
what distinguishes responders from non responders: association,compare
does it predict overall survival: survival
hazard ratio: survival
correlation between two markers: expression
double positive cells: gate,celltypes,expression
which cells express FOXP3: expression
violin plot of CD45: expression
tsne: umap
find new cell populations: cluster
leiden: cluster
what is cluster 5: markers,name_groups
merge clusters 3 and 7: name_groups
subdivide the T cells into CD4 and CD8: celltypes,cluster
label my cells: celltypes,tl.labelCells
remove bad cells: quality
cells lost in later cycles: quality
are the batches different: batch
normalize the data: normalize,pp.rescale,pp.normalizeTotal
only look at the tumor region: subset,regions
random sample of 10000 cells: pp.subsample,subset
cell state transition: sc.pseudotime,sc.diffusionMap,sc.paga,sc.lineageDrivers
pathway enrichment: sc.geneSetEnrichment,sc.pathwayActivity
ligand receptor: sp.cellCellCommunication
spatially variable genes: svg
is the synapse polarized: polarization
tile the tissue into squares: sp.tileTissue
compare inside and outside the ROIs: composition,expression,sp.roiEnrichment
diversity of cell types: composition,tl.cohortDesign
voronoi: neighborhoods,pl.voronoi
find islands of tumor cells: outline,aggregates
draw around the glands: outline
how much of the tissue is tumor: composition,tl.populationArea,outline,boundary
invasive front: boundary
which immune cells line the tumor border: boundary
do Tregs sit near CD8 cells: distance,interaction,proximity
average distance between CAFs and tumor: distance
macrophages next to blood vessels: distance,interaction
what is around the neurons: neighborhoods,interaction,sp.neighborhoodComposition
tissue architecture: neighborhoods,sp.spatialDomains
spatial domains: neighborhoods
regions with similar cell mixtures: neighborhoods
lymphocytes gathering: aggregates,hotspots,outline
getis ord: hotspots
moran's i: svg
ripley's K: sp.spatialCooccurrence,interaction,aggregates,proximity
is the clustering of B cells significant: aggregates
CD4 to CD8 ratio: fold_change,composition
stacked bar plot of cell types: composition
boxplot by group: compare
wilcoxon test: compare
mann whitney: compare
t test between arms: compare
multiple images per patient: mixed_model
random effects: mixed_model
AUC for response: association
biomarker of response: association
progression free survival: survival
cox regression: survival
time to recurrence: survival
which protein is higher in the tumor of smokers: compare,expression
scatter plot of CD3 against CD8: expression
distribution of Ki67: expression,gate
dot plot: expression,markers
volcano plot: markers,expression,sc.differentialExpression,compare
top marker genes per cluster: markers
louvain: cluster
kmeans: cluster
harmony: batch
combat: batch
principal components: pca
what are the unknown cells: cluster,celltypes,markers
identify T cells: celltypes
positive cells for GL7: gate
set the cutoff for PD-1: gate
debris and folds: quality
tissue loss across cycles: quality
dim nuclei: quality
keep only the epithelial cells: subset
drop image 4: subset
use a random subset of cells: pp.subsample,subset
pseudotime: sc.pseudotime
lineage: sc.pseudotime,sc.lineageDrivers,sc.paga
paga graph: sc.paga
G1 S G2M: pp.scoreCellCycle
interferon signature: sc.markerScore,sc.pathwayActivity
hallmark gene sets: sc.geneSetEnrichment,sc.pathwayActivity
gene programs: sc.nmfPrograms
receptor and ligand interactions: sp.cellCellCommunication
cell cell communication between groups: sp.communicationDifferential
capping of receptors on one side of the cell: polarization
grid over the tissue: sp.tileTissue
map annotations from a reference atlas: sc.labelTransfer,sc.annotateCells
does the marker fade with distance from the vessel: gradients
expression near and far from the tumor: gradients
heterogeneity within the tumor: composition,neighborhoods,cluster
"""


def _of(entry):
    return entry.get("function") or entry["tool"]


def test_most_things_people_ask_for_are_found():
    """The right analysis among the first three. 60 of 89 before the search read what each analysis says of itself."""
    asked = [line.partition(": ") for line in ASKED.strip().splitlines()]
    missed = [q for q, _, right in asked if not {_of(f) for f in registry.search(q, 3)} & set(right.split(","))]
    assert len(missed) <= 0.2 * len(asked), missed


def test_a_question_no_analysis_is_described_with_gets_the_whole_shelf():
    """Nothing close is said to be so, with every other function by name: the reader may know better than the words do."""
    said = registry.answers("frobnicate the wibble of my zorp", 8)
    assert said["sure"] is False and said["note"]
    offered = " ".join(said["other_functions"].values())
    assert "cellDensity" in offered and len(str(said)) < 6000
    assert "sure" not in registry.answers("which cells sit next to each other", 8)


def test_a_search_answers_with_the_analyses_whatever_words_the_question_uses():
    """No word of a question swaps the answer for a hint: what a tool takes is said on its own card."""
    said = registry.answers("split macrophages near the tumor edge by a marker and label them", 8)
    assert said["found"] and "in_words" not in said and not hasattr(registry, "IN_WORDS")
    none = registry.answers("label the wibble within 25 µm of my zorp column", 8)
    assert none["sure"] is False and none["other_functions"]
