"""The vocabulary reads a name as the shared resolver does (biocognia_markers.resolve), and still reads one when
the installed biocognia_markers is older than its RESOLVER_VERSION."""

import pytest

from plexora.ai import vocabulary

shared = pytest.mark.skipif(not vocabulary.SHARED_RESOLVER, reason="an older biocognia_markers is installed")


@pytest.fixture(autouse=True)
def _shipped_only(tmp_path, monkeypatch):
    monkeypatch.setenv("BIOCOGNIA_MARKER_GRAPH", str(tmp_path / "overlay.json"))
    vocabulary.clear_cache()
    yield
    vocabulary.clear_cache()


def the_id(name):
    found = vocabulary.canonical(name)
    return vocabulary.load()["entries"][found]["id"] if found else None


@pytest.mark.parametrize("name, marker", [
    ("CD3_1", "m:cd3"), ("CD3_1_AF488", "m:cd3"), ("CD3_570", "m:cd3"), ("03_CD45_ArgoFluor520", "m:cd45"),
    ("04_Ki-67_ArgoFluor555L", "m:ki67"), ("Ki-67_2", "m:ki67"), ("PD_1", "m:pd1"), ("CD20L", "m:cd20"),
    ("CD40L", "m:cd154"), ("c2_DAPI", "m:dapi"), ("Nucleus2", "m:dapi"), ("AF_2", "m:autofluorescence"),
    ("CR1", "m:cd35"), ("PTPRC", "m:cd45")])
def test_old_and_new_rules_agree(name, marker, monkeypatch):
    assert the_id(name) == marker
    monkeypatch.setattr(vocabulary, "SHARED_RESOLVER", False)
    assert the_id(name) == marker


@shared
@pytest.mark.parametrize("name, marker", [
    ("Cy5-CD8", "m:cd8"), ("CD8-2", "m:cd8"), ("c2_CD8", "m:cd8"), ("PD-L1 (SP142)", "m:pdl1"),
    ("CD3ζ", "m:cd247"), ("TCRα", "m:trac"), ("ERβ", "m:esr2"), ("DNA repair protein RAD51 homolog 1 (D7A6E)", "m:rad51"),
    ("CK_1", None), ("MCP_1", None), ("Keratin 99", None)])
def test_what_the_shared_resolver_adds(name, marker):
    assert the_id(name) == marker


@shared
def test_every_name_it_knows_is_the_shared_resolvers():
    """One resolver: where both name one marker, it is the same one."""
    from biocognia_markers import resolve

    loaded = vocabulary.load()
    graph = loaded["shipped_graph"]
    names = {str(n) for item in graph.markers.values()
             for n in (item["canonical"], *(item.get("protein") or ()), *(item.get("synonyms") or ()),
                       *(item.get("gene") or ()))}
    assert len(names) > 4000
    wrong = []
    for name in names:
        ids, _how = resolve.candidates(graph, name)
        mine = the_id(name)
        if mine is not None and mine not in ids:
            wrong.append((name, ids, mine))
    assert wrong == []


def test_a_taught_name_is_kept():
    vocabulary.learn([{"canonical": "ZNF831", "role": "state", "compartment": "nuclear"}], source="user")
    for name in ("ZNF831", "znf831_AF488", "03_ZNF831_ArgoFluor555"):
        assert vocabulary.canonical(name) == "ZNF831"
        assert vocabulary.canonical(name, learned=False) is None
