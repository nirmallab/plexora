"""What one move needs to know, picked by code from the profile's keys: never a whole skill, never the whole graph.

`for_move(profile, move, ...)` returns

    skill     one section of one skill, and of it the parts about this function and this kind of data
    markers   what each marker of the move marks, with its exceptions in this tissue and disease
    limits    what this kind of data cannot show, however the analysis is run ("technical limit": our own table, no
              paper is behind it, so none is named)
    sources   papers this study already read that bear on the move
    lessons   at most three, each learned on data like this

A move is `{function, tool, kind, markers, text, dataset}`, all optional but one of `function` and `text`:

    function  the SCIMAP Pro function it runs (or `functions`, several)
    kind      run | frame | check | judge | null | interpret: which section of the skill bears on it
    text      the move in words

Every part has its own budget in characters, and is cut between sentences or table rows, never inside one.
"""

from __future__ import annotations

import re

from ..record._text import tokens
from . import _graph
from ._say import american, ended, sentences, whole

SKILL_CHARS = 2_400
MARKER_CHARS = 1_600
LIMIT_CHARS = 700
SOURCE_CHARS = 900
LESSON_CHARS = 700
MOST_LESSONS = 3
#: The section of a skill each kind of move reads; the skills share their headings (`_skills.REQUIRED_HEADINGS`).
HEADINGS = {"run": "Decision logic", "frame": "Questions to establish the design", "check": "Robustness checks",
            "judge": "Statistical unit and pseudoreplication", "null": "When nothing is significant",
            "interpret": "Interpretation boundaries"}
#: Sections that are about the skill, not the analysis.
ABOUT_ITSELF = ("When to use this skill", "When not to use this skill", "Scope", "Provenance")
FEW_PATIENTS = 3
SMALL = "single-sample-reasoning"
_FRONT = re.compile(r"\A---\n.*?\n---\n", re.S)
_OTHER = {"imaging": re.compile(r"\b(?:genes?|transcripts?|transcriptom\w+|RNA|counts matrix|library size)\b", re.I),
          "counts": re.compile(r"\b(?:gates?|gating|gated|stain\w*|antibod\w+|intensit\w+|cycles?)\b", re.I)}
_NAMING = ("sc.phenotype", "sc.classify", "sc.annotateCells", "tl.gmmGate", "tl.gateSummary", "tl.nameClusters",
           "tl.checkLabels", "pp.rescale", "tl.labelCells")

#: `(id, kinds of data, what the move is about, the limit)`. Kinds of data: imaging, cell, spot, bin (spatial
#: transcripts by what one row is), scRNASeq. About: type, space, compare, any.
LIMITS = (
    ("spillover", ("imaging",), ("type", "space"),
     "Signal from a touching cell spills over, so a cell can look positive for its neighbor's marker."),
    ("segmentation", ("imaging", "cell"), ("type", "space"),
     "Cell outlines are estimates: in crowded tissue two cells can be read as one, with the markers of both."),
    ("staining", ("imaging",), ("compare", "type"),
     "Staining strength differs between slides and runs, so raw intensity is not comparable across them."),
    ("section_plane", ("imaging", "cell", "spot", "bin"), ("space",),
     "A section is one thin plane: a cell just above or below it is not seen, so near and far hold in the plane only."),
    ("tissue_edge", ("imaging", "cell", "spot", "bin"), ("space",),
     "Cells at the edge of the tissue have neighbors that were cut away, so they seem to have fewer."),
    ("dropout", ("cell", "spot", "bin", "scRNASeq"), ("type", "compare", "space"),
     "A count of zero can be a transcript that was missed, so a gene not seen is not a gene that is off."),
    ("transcript_is_not_protein", ("cell", "spot", "bin", "scRNASeq"), ("type", "compare"),
     "A transcript is not its protein: the two can differ in the same cell."),
    ("mixed_spot", ("spot",), ("any",),
     "A spot holds several cells, so its counts are a mix and not one cell's type."),
    ("mixed_bin", ("bin",), ("any",),
     "A bin is a square of tissue, not a cell: it can hold part of one cell or parts of several."),
    ("misplaced_transcripts", ("cell",), ("type", "space"),
     "Transcripts near a border can be counted in the wrong cell, which looks like a cell with two types."),
    ("no_positions", ("scRNASeq",), ("space",),
     "The cells were taken out of the tissue, so nothing here says where they were."),
    ("lost_cells", ("scRNASeq",), ("compare", "type"),
     "Some cell types survive being taken apart better than others, so their shares are not the tissue's."),
    ("snapshot", ("imaging", "cell", "spot", "bin", "scRNASeq"), ("compare", "space"),
     "Each sample is one moment: the data shows what goes together, not what came first or what caused it."),
)


def for_move(profile, move, *, skills=None, markers=None, sources=(), lessons=(), skill_chars: int = SKILL_CHARS,
             marker_chars: int = MARKER_CHARS, limit_chars: int = LIMIT_CHARS, source_chars: int = SOURCE_CHARS,
             lesson_chars: int = LESSON_CHARS) -> dict:
    """What `move` needs. `skills`: `{name: text}` or `{name: {"text", "functions"}}`; `markers`: the marker graph;
    `sources`: the study's source rows (`lookups.Ledger.sources().values()`); `lessons`: lesson nodes
    (`record.study.lessonsFor`)."""
    move = {"function": move} if isinstance(move, str) else dict(move or {})
    graph = markers if markers is not None else _graph.load()
    return {"skill": _skill(profile, move, skills or {}, skill_chars),
            "markers": _markers(profile, move, graph, marker_chars),
            "limits": _limits(profile, move, limit_chars),
            "sources": _sources(profile, move, sources, source_chars),
            "lessons": _lessons(profile, move, lessons, graph, lesson_chars)}


def _value(profile, name):
    return ((profile or {}).get(name) or {}).get("value")


def _list(value) -> list:
    return [] if not value else [value] if isinstance(value, str) else [str(v) for v in value]


def _functions(move) -> list:
    return [f for f in dict.fromkeys([move.get("function"), *(move.get("functions") or ())]) if f]


def _about(move) -> str:
    """What the move is about: the cells' types, where they are, or groups of samples."""
    functions = _functions(move)
    if any(f.startswith("sp.") for f in functions):
        return "space"
    if any(f.startswith("cl.") or f in ("tl.compareGroups", "tl.foldChange", "tl.mixedModel", "tl.summarizeSamples",
                                        "tl.featureAssociation", "tl.leaveOneOut", "tl.pseudobulk",
                                        "sc.differentialExpression") for f in functions):
        return "compare"
    if functions:
        return "type"
    said = set(tokens(move.get("text")))
    if said & {"near", "distance", "neighbor", "neighborhood", "region", "spatial", "close", "border", "where"}:
        return "space"
    return "compare" if said & {"compare", "group", "patient", "difference", "respond", "survival"} else "type"


# -- the skill -------------------------------------------------------------------------------------------


def skill_sections(text) -> dict:
    """`{heading: body}` of a SKILL.md: its `##` sections in order, front matter and title left out. A `##` inside a
    code block is no heading."""
    out: dict = {}
    heading, fenced = None, False
    for line in _FRONT.sub("", str(text or "")).splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        if line.startswith("## ") and not fenced:
            heading = line[3:].strip()
            out[heading] = []
        elif heading is not None:
            out[heading].append(line)
    return {name: "\n".join(body).strip() for name, body in out.items()}


def _names(function, text) -> int:
    """How often `text` names the function, as `sp.spatialDistance` and never as the start of a longer name."""
    return len(re.findall(rf"(?<![\w.]){re.escape(function)}(?!\w)", text))


def _blocks(body) -> list:
    """`[(head, text)]`: a section's paragraphs, list items and table rows; `head` is the table's own two first lines."""
    out, held, table, fenced = [], [], None, False

    def close():
        if held:
            out.append((None, "\n".join(held)))
            held.clear()

    for line in str(body).splitlines():
        if line.lstrip().startswith("```"):
            if not fenced:
                close()
            held.append(line)
            fenced = not fenced
            if not fenced:
                close()
            continue
        if fenced:
            held.append(line)
        elif line.startswith("|"):
            close()
            if table is None:
                table = [line]
            elif len(table) == 1:
                table.append(line)
            else:
                out.append(("\n".join(table), line))
            continue
        elif not line.strip():
            close()
        elif re.match(r"(?:[-*]|\d+\.)\s", line):
            close()
            held.append(line)
        else:
            held.append(line)
        table = None
    close()
    return out


def _excerpt(body, functions, said, modality, limit) -> str:
    """The parts of a section about these functions, else about these words, in the order the section has them."""
    other = _OTHER["imaging" if modality == "imaging" else "counts"] if modality else None
    scored = []
    for i, (head, text) in enumerate(_blocks(body)):
        named = sum(_names(f, text) > 0 for f in functions)
        near = len(set(said) & set(tokens(text)))
        if not named and other is not None and other.search(text):
            continue
        scored.append((named, near, -i, head, text))
    wanted = [s for s in scored if s[0]] or [s for s in scored if s[1] >= 2]
    # Nothing in it names the function or shares the words: it is read from its start.
    order = sorted(wanted, key=lambda s: s[:3], reverse=True) if wanted else scored
    kept, used, heads = [], 0, set()
    for _, _, at, head, text in order:
        cost = len(text) + 2 + (len(head) + 1 if head and head not in heads else 0)
        if used + cost > limit:
            if head is None and not kept and not text.startswith("```"):
                text = whole(text, limit)
                if text:
                    kept.append((-at, None, text))
                    break
            continue
        used += cost
        heads.add(head)
        kept.append((-at, head, text))
    out, last = "", None
    for _, head, text in sorted(kept, key=lambda k: k[0]):
        if head is not None and head == last:
            out += f"\n{text}"
        else:
            out += ("\n\n" if out else "") + (f"{head}\n{text}" if head else text)
        last = head
    return out


def _few(profile) -> bool:
    """Whether the design has too few patients to compare: one sample, or fewer than three in a group of every split."""
    design = _value(profile, "design") or {}
    if not design:
        return False
    splits = list((design.get("patients_per_group") or {}).values())
    return (design.get("units") or 0) < 2 or bool(splits) and all(min(s.values(), default=0) < FEW_PATIENTS
                                                                  for s in splits)


def _skill(profile, move, skills, limit) -> dict | None:
    functions, said = _functions(move), tokens(move.get("text") or move.get("tool"))
    read = {name: (held if isinstance(held, dict) else {"text": held}) for name, held in skills.items()}
    texts = {name: skill_sections(held.get("text")) for name, held in read.items()}
    wanted = HEADINGS.get(move.get("kind") or "run", HEADINGS["run"])

    def fit(name):
        covered = any(f in (read[name].get("functions") or ()) for f in functions)
        body = " ".join(b for h, b in texts[name].items() if h not in ABOUT_ITSELF)
        return (covered, sum(_names(f, body) for f in functions), len(set(said) & set(tokens(body))) if said else 0)

    if _few(profile) and _about(move) == "compare" and texts.get(SMALL):
        chosen = SMALL
    else:
        ranked = sorted(texts, key=fit, reverse=True)       # the order given, among equals
        chosen = next((name for name in ranked if texts[name] and any(fit(name))), None)
    if chosen is None:
        return None
    sections = {h: b for h, b in texts[chosen].items() if h not in ABOUT_ITSELF}
    mentions = {h: sum(_names(f, b) for f in functions) for h, b in sections.items()}
    heading = wanted if wanted in sections else None
    if heading is None or (functions and not mentions[heading] and (move.get("kind") or "run") == "run"):
        best = max(mentions, key=mentions.get, default=None)
        heading = best if best and mentions[best] else heading or HEADINGS["run"]
    text = _excerpt(sections.get(heading, ""), functions, said, _value(profile, "modality"), limit)
    return {"name": chosen, "section": heading, "text": text} if text else None


# -- the markers -------------------------------------------------------------------------------------------


def _where(profile, graph) -> list:
    """The contexts of the study as the graph takes them: a tissue and a disease together when there is one of each."""
    found = {name: [c for v in _list(_value(profile, name)) if (c := _graph.context_of(graph, v))]
             for name in ("tissue", "disease")}
    if len(found["tissue"]) == 1 and len(found["disease"]) == 1:
        return [(found["tissue"][0], found["disease"][0])]
    return [*found["disease"], *found["tissue"]]


def _asked(profile, move) -> list:
    """The markers the move is about: the ones it names, the ones its words name, or the panel's when it names cells."""
    if move.get("markers"):
        return [str(m) for m in move["markers"]]
    covered = list((_value(profile, "panel") or {}).get("covered") or ())
    text = f" {str(move.get('text') or '').casefold()} "
    named = [m for m in covered if re.search(rf"(?<![\w-]){re.escape(m.casefold())}(?![\w-])", text)]
    return named or (covered if any(f in _NAMING for f in _functions(move)) else [])


def _markers(profile, move, graph, limit) -> list:
    asked = _asked(profile, move) if graph is not None else []
    if not asked:
        return []
    genes = _value(profile, "modality") in ("spatialTranscriptomics", "scRNASeq")
    ids, where = _graph.read_panel(graph, asked, genes=genes)["ids"], _where(profile, graph)
    facts, seen = [], set()
    for at, (name, ident) in enumerate(ids.items()):
        if ident in seen:
            continue
        seen.add(ident)
        facts += [(rank, at, name, ident, text) for rank, text in _facts(graph, ident, where)]
    kept: dict = {}
    used = 0
    for _, at, name, ident, text in sorted(facts, key=lambda f: f[:2]):       # every marker's first fact, then the second
        cost = len(text) + (0 if name in kept else len(name) + 2)
        if used + cost > limit:
            continue
        used += cost
        kept.setdefault(name, {"marker": name, "id": ident, "facts": [], "source": _cited(graph.markers[ident])})
        kept[name]["facts"].append(text)
    return [kept[name] for name in ids if name in kept]


def _cited(item) -> str | None:
    source = str(item.get("source") or "")
    return source.partition(":")[2] if source.startswith("citation:") else None


def _facts(graph, ident, where) -> list:
    """`[(rank, sentence)]` on one marker: what it marks, what differs here, what to watch for, where else it is."""
    item, out = graph.markers[ident], []
    seen_on = item.get("expression") or item.get("lineage_text")
    if seen_on:
        first = "marks" if item.get("class") == "lineage" else "is found on"
        out.append((0, f"{item['canonical']} {first} {seen_on}."))
    chain = list(dict.fromkeys(c for spot in where for name in (spot if isinstance(spot, tuple) else (spot,))
                               for c in graph.context_chain(name)))
    for context in chain:
        said = ((graph.contexts.get(context) or {}).get("expect") or {}).get(ident)
        if said:
            out.append((1, f"In {context}: {said}."))
    known, also = set(), {}
    for spot in where or [None]:
        for edge in graph.edges_of(ident, type="also_on", context=spot):
            family = str(edge["to"]).partition(":")[2]
            if edge["id"] in known or edge["from"] != ident or family not in graph.families:
                continue
            known.add(edge["id"])
            scoped = bool(edge.get("contexts") or edge.get("tissues"))
            also.setdefault((not scoped, edge.get("frequency") == "rare"), []).append(
                graph.families[family].get("name") or family)
    for (anywhere, rare), families in sorted(also.items()):
        out.append((4 if anywhere else 2, f"Also found {'' if anywhere else 'here '}on: "
                                          f"{', '.join(dict.fromkeys(families))}{' (some cells only)' if rare else ''}."))
    out += [(3, f"{c[:1].upper()}{c[1:]}.") for c in item.get("caveats") or ()]
    return [(rank, american(ended(text.rstrip(".")))) for rank, text in out]


# -- limits, sources, lessons ----------------------------------------------------------------------------------


def _limits(profile, move, limit) -> list:
    held = (profile or {}).get("modality") or {}
    kind = held.get("value")
    if kind == "spatialTranscriptomics":
        kind = held.get("resolution") or "cell"
    about, out, used = _about(move), [], 0
    for ident, kinds, bears_on, text in LIMITS:
        if kind in kinds and ("any" in bears_on or about in bears_on) and used + len(text) <= limit:
            used += len(text)
            out.append({"id": ident, "kind": "technical limit", "text": text})
    return out


def _sources(profile, move, sources, limit) -> list:
    said = tokens(" ".join([str(move.get("text") or ""), *map(str, move.get("markers") or ()),
                            *_list(_value(profile, "tissue")), *_list(_value(profile, "disease"))]))
    scored = []
    for source in sources or ():
        if source.get("read") is False:
            continue                       # a search returned it and nobody opened it
        near = len(set(said) & set(tokens(f"{source.get('title')} {source.get('snippet') or ''}")))
        if near:
            scored.append((-near, -int(source.get("year") or 0), str(source.get("id")), source))
    out, used = [], 0
    for *_, source in sorted(scored, key=lambda s: s[:3]):
        text = whole(source.get("snippet") or source.get("text"), 240)
        row = {"id": source.get("id"), "title": source.get("title"), "year": source.get("year"), "text": text}
        cost = len(text) + len(str(row["title"] or "")) + len(str(row["id"] or "")) + 8
        if used + cost <= limit:
            used += cost
            out.append(row)
    return out


def _like(profile, text, graph) -> bool:
    """Whether what a lesson says it applies to is this study: another tissue, disease or kind of data named is not."""
    if not text:
        return True
    kind = _value(profile, "modality")
    imaging, counts = bool(_OTHER["counts"].search(text) or re.search(r"\bimag\w+", text, re.I)), \
        bool(_OTHER["imaging"].search(text))
    if kind and imaging != counts and imaging != (kind == "imaging"):
        return False
    named = [c for c, _ in _graph.contexts_in(graph, text, general=False)]
    here = [c for name in ("tissue", "disease") for v in _list(_value(profile, name))
            if (c := _graph.context_of(graph, v))]
    if not named or not here:
        return True
    chain = {c for h in here for c in graph.context_chain(h)}
    return any(n in chain or set(here) & set(graph.context_chain(n)) for n in named)


def matching(profile, lessons, *, move=None, markers=None, limit: int = MOST_LESSONS) -> list:
    """The lessons whose scope is this study's and this move's, in the order given, at most `limit`."""
    lessons = list(lessons or ())
    if not lessons:
        return []
    graph = markers if markers is not None else _graph.load()
    functions, dataset = _functions(move or {}), (move or {}).get("dataset")
    out = []
    for node in lessons:
        props = node.get("props") or {}
        if props.get("function") and functions and props["function"] not in functions:
            continue
        if props.get("dataset") and dataset and props["dataset"] != dataset:
            continue
        if _like(profile, props.get("applies"), graph):
            out.append(node)
    return out[:limit]


def _lessons(profile, move, lessons, graph, limit) -> list:
    out, used = [], 0
    for node in matching(profile, lessons, move=move, markers=graph):
        props = node.get("props") or {}
        text, applies = whole(ended(node["text"]), 300) or sentences(node["text"])[0], props.get("applies")
        cost = len(text) + len(applies or "")
        if used + cost <= limit:
            used += cost
            out.append({"id": node["id"], "text": text, "applies": applies, "times": int(props.get("times") or 1)})
    return out


def load_skills() -> dict:
    """The skills SCIMAP Pro ships, as `for_move` takes them; `{}` where they cannot be read."""
    from .. import _scimappro

    try:
        held = _scimappro._skills
        return {s["name"]: {"text": held.read(s["name"]), "functions": s.get("functions") or []}
                for s in held.manifest()["skills"]}
    except Exception:  # noqa: BLE001 -- no SCIMAP Pro, or one without skills: a move runs without them
        return {}


__all__ = ["LIMITS", "for_move", "load_skills", "matching", "skill_sections"]
