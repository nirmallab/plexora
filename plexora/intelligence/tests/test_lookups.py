"""Looking things up outside the data (`lookups.py`), with no network.

Every request goes to a fake transport that serves answers recorded from
Europe PMC, OpenAlex and UniProt on 2026-10-30 (`_data/lookup/`) and
fails on any other URL, so these tests never reach the network -- with
`BIOCOGNIA_OFFLINE=1` set or not. What is pinned: the providers read their
answers into sources with stable ids, the ledger keeps every query and source,
the cache spares a second request, the switch turns every tool off, a page
is read only from a public address and a paper only through Europe PMC, and
the scan finds what an answer cites that no tool returned.
"""

from __future__ import annotations

import ast
import json
import sys
import types
from pathlib import Path

import pytest

from plexora.intelligence import lookups, paths
from plexora.intelligence.lookups import Reply

FIXTURES = Path(__file__).parent / "_data" / "lookup"
PUBLIC = "93.184.215.14"


def recorded(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def answer(body, *, kind="application/json", status=200, headers=None, url=""):
    data = body if isinstance(body, bytes) else (json.dumps(body) if not isinstance(body, str) else body).encode()
    return Reply(status, data, {"content-type": kind, **(headers or {})}, url)


class Wire:
    """The fake transport: the recorded answers by URL, pages by exact URL, and nothing else."""

    def __init__(self):
        self.calls = []
        self.pages = {}
        self.uniprot = {}          # a gene symbol in the query -> the answer, before the recorded ones

    def __call__(self, url, *, params=None, headers=None, redirects=True, limit=None):
        params = dict(params or {})
        self.calls.append((url, params, dict(headers or {})))
        if url == lookups.EUROPE_PMC:
            if params.get("resultType") == "core":
                return answer(recorded("europepmc_core.json"))
            return answer(recorded("europepmc_preprint.json" if "preprint" in params["query"]
                                   else "europepmc_search.json"))
        if url == lookups.OPENALEX:
            return answer(recorded("openalex_search.json"))
        if url.startswith(lookups.OPENALEX + "/"):
            return answer(recorded("openalex_work.json"))
        if url == lookups.UNIPROT:
            query = params["query"]
            for symbol, body in self.uniprot.items():
                if symbol in query:
                    return answer(body)
            if "B3GAT1" in query:
                return answer(recorded("uniprot_cd57.json"))
            if "FOXP3" in query:
                return answer(recorded("uniprot_foxp3.json"))
            return answer({"results": []})
        if url in self.pages:
            return self.pages[url]
        raise AssertionError(f"a request no test expected: {url}")


@pytest.fixture
def wire(monkeypatch):
    monkeypatch.delenv("BIOCOGNIA_OFFLINE", raising=False)
    monkeypatch.delenv(lookups.ENV_SWITCH, raising=False)
    monkeypatch.setattr(lookups, "MIN_INTERVAL", 0.0)
    fake = Wire()
    monkeypatch.setattr(lookups, "TRANSPORT", fake)
    monkeypatch.setattr(lookups, "RESOLVE", lambda host: {"private.example": ["10.0.0.5"]}.get(host, [PUBLIC]))
    return fake


@pytest.fixture
def session(tmp_path):
    """All a lookup asks of a session is the folder its ledger is kept in."""
    return types.SimpleNamespace(root=tmp_path / "session")


def test_the_literature_is_read_into_sources_that_the_ledger_keeps(wire, session):
    found = lookups.searchLiterature(session, "regulatory T cells   epithelium\nproximity", limit=50)
    assert found["provider"] == "europepmc" and found["total"] == 14333 and len(found["sources"]) == 3
    assert wire.calls[0][1]["pageSize"] == lookups.MAX_RESULTS and wire.calls[0][1]["resultType"] == "lite"
    assert wire.calls[0][1]["query"] == "regulatory T cells epithelium proximity"
    assert wire.calls[0][2]["User-Agent"].startswith("plexora/")
    preprint, paper, _ = found["sources"]
    assert preprint["preprint"] is True and paper["preprint"] is False
    assert paper["ids"]["pmid"] == "42884143" and paper["ids"]["doi"] == "10.3390/ijms27198900"
    assert paper["id"] == lookups.sourceId("openalex", {"doi": "10.3390/IJMS27198900"})
    assert all("text" not in source and source["id"].startswith("src_") for source in found["sources"])
    fields = lookups.searchLiterature(session, "regulatory T cells spatial proximity", where="all_fields",
                                        since=2015)
    assert fields["provider"] == "openalex" and wire.calls[-1][1]["filter"] == "publication_year:>2014"
    assert {source["field"] for source in fields["sources"]} == {"Medicine"}
    ledger = lookups.Ledger(session)
    assert len(ledger.ids()) == 6 and [q["provider"] for q in ledger.queries()] == ["europepmc", "openalex"]
    assert ledger.get(paper["id"])["query"] == "regulatory T cells epithelium proximity"
    with pytest.raises(ValueError, match="where is one of"):
        lookups.searchLiterature(session, "x", where="everywhere")
    with pytest.raises(ValueError, match="at most 300"):
        lookups.searchLiterature(session, "x" * 301)


def test_a_second_search_is_answered_from_the_cache(wire, session):
    lookups.searchLiterature(session, "regulatory T cells epithelium proximity")
    lookups.searchLiterature(session, "regulatory T cells epithelium proximity")
    assert len(wire.calls) == 1 and len(lookups.Ledger(session).queries()) == 2
    assert lookups.cacheRoot() == paths.home() / "cache" / "lookup" and any(lookups.cacheRoot().rglob("*.json"))


def test_a_row_says_who_looked_and_an_incognito_chat_reads_only_its_own(wire, session):
    said = lookups.BY.set("cv_1")
    try:
        lookups.searchLiterature(session, "regulatory T cells epithelium proximity")
    finally:
        lookups.BY.reset(said)
    shared = lookups.Ledger(session)
    assert shared.lens is None and {row["by"] for row in shared.rows()} == {"cv_1"}
    assert all("lens" not in row for row in shared.rows())
    private = lookups.Ledger(session, lens="cv_2")
    private.record([{"id": "src_a", "title": "Read in private"}], query="tregs", provider="europepmc")
    assert private.ids() == {"src_a"} and "src_a" not in lookups.Ledger(session).ids()
    assert {row["by"] for row in private.rows()} == {None}                 # nobody said who
    assert private.forgetLens("cv_2") == 2 and private.ids() == set() and len(shared.ids()) == 3


def test_a_source_is_read_once_and_paged(wire, session):
    found = lookups.searchLiterature(session, "regulatory T cells epithelium proximity")
    paper = found["sources"][1]
    read = lookups.readSource(session, paper["id"])
    assert read["text"].startswith("Multimodal prehabilitation aims") and read["next"] is None
    assert wire.calls[-1][1]["query"] == "ext_id:42884143 AND src:MED"
    calls = len(wire.calls)
    assert lookups.readSource(session, paper["id"])["text"] == read["text"] and len(wire.calls) == calls
    assert lookups.Ledger(session).get(paper["id"])["read"] is True
    work = lookups.searchLiterature(session, "Treg spatial architecture", where="all_fields")["sources"][0]
    abstract = lookups.readSource(session, work["id"])["text"]
    assert abstract and abstract.split()[0][0].isupper() and "  " not in abstract
    with pytest.raises(KeyError, match="search first"):
        lookups.readSource(session, "src_000000000000")


def test_a_marker_is_looked_up_by_its_gene(wire, session):
    assert lookups.geneFor("E-cad") == "CDH1" and lookups.geneFor("HLA-DR") == "HLA-DRA"
    assert lookups.geneFor("FOXP3") == "FOXP3"
    cd57 = lookups.lookupMarker(session, "CD57")
    assert cd57["found"] and cd57["gene"] == "B3GAT1" and "B3GAT1" in wire.calls[-1][1]["query"]
    assert cd57["text"].startswith("Function:") and "Tissue specificity: Mainly expressed in the brain" in cd57["text"]
    assert cd57["evidence_pmids"] == []                 # curated by similarity to the mouse protein, no paper
    foxp3 = lookups.lookupMarker(session, "FOXP3")
    assert "regulatory T-cells" in foxp3["text"] and foxp3["source"]["kind"] == "marker"
    assert "17377532" in foxp3["evidence_pmids"] and all(p.isdigit() for p in foxp3["evidence_pmids"])
    synonym = {"primaryAccession": "Q9UM11", "genes": [{"geneName": {"value": "FZR1"},
                                                       "synonyms": [{"value": "CDH1"}]}], "comments": []}
    cadherin = {"primaryAccession": "P12830", "genes": [{"geneName": {"value": "CDH1"}}], "comments": [
        {"commentType": "FUNCTION", "texts": [{"value": "Cadherins are calcium-dependent cell adhesion proteins."}]}]}
    wire.uniprot["CDH1"] = {"results": [synonym, cadherin]}            # FZR1 is also called CDH1
    ecad = lookups.lookupMarker(session, "ECAD")
    assert ecad["gene"] == "CDH1" and ecad["source"]["ids"]["accession"] == "P12830"
    nothing = lookups.lookupMarker(session, "panCK")
    assert nothing["found"] is False and len(wire.calls) == 5         # the gene, then its words
    with pytest.raises(ValueError, match="organism"):
        lookups.lookupMarker(session, "CD3", organism="zebrafish")


def test_the_open_web_through_ddgs_and_without_it(wire, session, monkeypatch):
    asked = []

    class DDGS:
        def __init__(self, timeout):
            pass

        def text(self, query, **options):
            asked.append((query, options))
            return [{"title": "Antibody datasheet", "href": "https://antibodies.example/cd57", "body": "Clone HNK-1."},
                    {"title": "Not a page", "href": "javascript:void(0)", "body": ""}]

    monkeypatch.setitem(sys.modules, "ddgs", types.SimpleNamespace(DDGS=DDGS))
    found = lookups.searchWeb(session, "CD57 HNK-1 antibody clone", recent=True)
    assert [s["url"] for s in found["sources"]] == ["https://antibodies.example/cd57"]
    assert asked[0][1]["timelimit"] == "y" and found["sources"][0]["kind"] == "web"
    wire.pages["https://antibodies.example/cd57"] = answer("<html><title>CD57</title><body><p>Clone HNK-1 binds "
                                                         "CD57.</p><script>steal()</script></body></html>",
                                                         kind="text/html")
    read = lookups.readSource(session, found["sources"][0]["id"])
    assert read["text"] == "Clone HNK-1 binds CD57." and "steal" not in read["text"]
    monkeypatch.setitem(sys.modules, "ddgs", None)
    with pytest.raises(ImportError, match="needs the ddgs package"):
        lookups.searchWeb(session, "something no cache holds")


def test_every_lookup_is_off_when_the_switch_is(wire, session, monkeypatch):
    prefs = lookups.preferencesPath()
    assert prefs == paths.home() / "preferences.json" and lookups.ENV_SWITCH == "PLEXORA_AI_SEARCH"
    prefs.parent.mkdir(parents=True, exist_ok=True)
    prefs.write_text(json.dumps({"autonomy": "auto", "instructions": "Say the unit."}))
    assert lookups.enabled() == (True, "on")
    assert lookups.setEnabled(False) == prefs
    assert json.loads(prefs.read_text()) == {"autonomy": "auto", "instructions": "Say the unit.", "search": False}
    assert lookups.enabled() == (False, "it is turned off in Preferences")
    for call, asked in ((lookups.searchLiterature, "x"), (lookups.searchWeb, "x"), (lookups.lookupMarker, "CD3"),
                           (lookups.fetchUrl, "https://x.org"), (lookups.readSource, "src_000000000000")):
        with pytest.raises(ValueError, match="Looking things up is off"):
            call(session, asked)
    lookups.setEnabled(True)
    monkeypatch.setenv(lookups.ENV_SWITCH, "off")
    assert lookups.enabled() == (False, f"{lookups.ENV_SWITCH} is off")
    monkeypatch.delenv(lookups.ENV_SWITCH)
    monkeypatch.setenv("BIOCOGNIA_OFFLINE", "1")
    assert lookups.enabled() == (False, "BIOCOGNIA_OFFLINE is set")
    assert wire.calls == []


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.org/x", "http://127.0.0.1:8000/",
                                 "http://10.0.0.1/", "http://localhost/", "http://printer.local/",
                                 "http://[::1]/", "https://private.example/report", "https:///nohost"])
def test_fetch_reads_only_public_addresses(wire, session, url):
    with pytest.raises(ValueError):
        lookups.fetchUrl(session, url)
    assert wire.calls == []


def test_fetch_follows_redirects_only_to_public_addresses(wire, session):
    wire.pages["https://short.example/a"] = answer(b"", status=302, headers={"location": "https://private.example/"})
    with pytest.raises(ValueError, match="private network"):
        lookups.fetchUrl(session, "https://short.example/a")
    for hop in range(7):
        wire.pages[f"https://loop.example/{hop}"] = answer(b"", status=301,
                                                           headers={"location": f"https://loop.example/{hop + 1}"})
    with pytest.raises(ValueError, match="more than 5 redirects"):
        lookups.fetchUrl(session, "https://loop.example/0")
    wire.pages["https://short.example/b"] = answer(b"", status=302, headers={"location": "/c"})
    wire.pages["https://short.example/c"] = answer("plain words here", kind="text/plain")
    assert lookups.fetchUrl(session, "https://short.example/b")["text"] == "plain words here"


def test_a_paper_is_read_through_europe_pmc_and_a_page_as_text(wire, session):
    paper = lookups.fetchUrl(session, "https://doi.org/10.3390/ijms27198900")
    assert paper["source"]["kind"] == "literature" and paper["text"].startswith("Multimodal prehabilitation")
    assert [call[0] for call in wire.calls] == [lookups.EUROPE_PMC]
    assert wire.calls[0][1]["query"] == 'DOI:"10.3390/ijms27198900"'
    assert lookups._paperQuery("https://pubmed.ncbi.nlm.nih.gov/42884143/") == "ext_id:42884143 AND src:MED"
    assert lookups._paperQuery("https://www.biorxiv.org/content/10.1101/2024.01.02.573456v2.full") == \
        'DOI:"10.1101/2024.01.02.573456"'
    assert lookups._paperQuery("https://pmc.ncbi.nlm.nih.gov/articles/PMC13610371/") == "PMCID:PMC13610371"
    long = "Tregs line the crypt. " * 600
    wire.pages["https://atlas.example/tregs"] = answer(
        f"<html><head><title>Treg atlas</title><style>p{{}}</style></head><body><nav>menu</nav><p>{long}</p>"
        "<script>ignore()</script></body></html>", kind="text/html; charset=utf-8")
    page = lookups.fetchUrl(session, "https://atlas.example/tregs")
    assert page["source"]["title"] == "Treg atlas" and page["more"] is True and page["next"] == lookups.PAGE_CHARS
    assert "menu" not in page["text"] and "ignore" not in page["text"] and len(page["text"]) == lookups.PAGE_CHARS
    rest = lookups.readSource(session, page["source"]["id"], offset=page["next"])
    assert rest["offset"] == lookups.PAGE_CHARS and "Tregs line the crypt." in rest["text"]
    assert rest["next"] == 2 * lookups.PAGE_CHARS
    wire.pages["https://atlas.example/figure.png"] = answer(b"\x89PNG", kind="image/png")
    with pytest.raises(ValueError, match="image/png is not text"):
        lookups.fetchUrl(session, "https://atlas.example/figure.png")


def tiny_pdf(text: str) -> bytes:
    """A one-page PDF that says `text`, with a correct cross-reference table."""
    stream = f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET".encode()
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Contents 4 0 R "
               b"/Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    table = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, table)
    return bytes(out)


def test_a_pdf_is_read_through_pypdf_and_asks_for_it_when_missing(wire, session, monkeypatch):
    pytest.importorskip("pypdf")
    wire.pages["https://atlas.example/paper.pdf"] = answer(tiny_pdf("Tregs near epithelium"), kind="application/pdf")
    assert "Tregs near epithelium" in lookups.fetchUrl(session, "https://atlas.example/paper.pdf")["text"]
    monkeypatch.setitem(sys.modules, "pypdf", None)
    wire.pages["https://atlas.example/other.pdf"] = answer(tiny_pdf("More"), kind="application/pdf")
    with pytest.raises(ImportError, match="needs pypdf"):
        lookups.fetchUrl(session, "https://atlas.example/other.pdf")


def test_the_real_transport_stops_at_the_size_cap(monkeypatch):
    import requests

    class Streamed:
        status_code, headers, url = 200, {"content-type": "text/plain"}, "https://big.example/"

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def iter_content(self, size):
            for _ in range(10):
                yield b"x" * size

    monkeypatch.setattr(requests, "get", lambda *a, **k: Streamed())
    with pytest.raises(ValueError, match="larger than"):
        lookups._get("https://big.example/", limit=100_000)
    assert lookups._get("https://big.example/", limit=10_000_000).body == b"x" * 655_360


def test_the_scan_finds_what_an_answer_cites_that_no_tool_returned(wire, session):
    found = lookups.searchLiterature(session, "regulatory T cells epithelium proximity")
    known = found["sources"][1]
    clean = (f"Prehabilitation reshapes the TME [{known['id']}] (Sandeep et al. 2026; DOI 10.3390/ijms27198900; "
             "PMID 42884143).")
    assert lookups.scanAnswer(session, clean) == []
    invented = (clean + " Tregs suppress tumour cells [src_0123456789ab], as Smith et al. (2020) showed "
                "(10.1234/fake.5678; PMID: 12345678) in run ex_nope_9 -- for the first time in this tissue.")
    findings = lookups.scanAnswer(session, invented)
    assert [f["kind"] for f in findings] == ["unknown_source", "unknown_run", "unreturned_paper", "unreturned_paper",
                                             "unreturned_paper", "novelty"]
    assert "src_0123456789ab" in findings[0]["text"] and "Smith et al. (2020)" in findings[4]["text"]
    assert all(f["detail"] for f in findings)
    assert lookups.scanAnswer(session, "") == []


def test_the_lookup_module_touches_no_evidence():
    tree = ast.parse(Path(lookups.__file__).read_text(encoding="utf-8"))
    imported = {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    imported |= {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    forbidden = ("_claims", "_inquiry", "_wscontext", "_harness", "_context", "_execution")
    assert not [name for name in imported if any(part in name for part in forbidden)], imported
    assert lookups.toolsFor(lookups.KINDS) == lookups.TOOL_NAMES
    assert lookups.heldFrom(lookups.KINDS) == ()
