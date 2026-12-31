"""What a model is shown of the investigation: compiled cards, never the graph.

Five depths, the cheap ones always, the deep ones on request:

    L0  microstate      the open questions, the graph revision, what runs
    L1  question card   the question verbatim, its state, its claims with
                        their status, what competes, what is missing, the
                        best next step
    L2  claim card      the claim and its scope, its status and reasons, the
                        evidence for and against it with numbers and units;
                        the strongest challenging result and the strongest
                        null are kept before anything else is trimmed
    L3  provenance      one result's journal row and the code behind it (read
                        live through the session, never cached here)
    L4  references      ids only; the records themselves stay where they are

A `ContextPack` is cards in an order that suits its reader (a planner wants
frontier and discriminators first, a critic the counter-evidence first),
trimmed to a character budget in a fixed order -- long lists halved, long
strings cut, never an id, a status or a scope -- with the revision, the hash
of exactly what it was built from, and the ids it may cite. Cards are cached
on that hash, so a revision that did not touch a card's sources does not
rebuild it.

`narrative` is the deterministic account of one revision -- what was
measured, the key result, which claims changed and why, which other
questions moved, what is still unknown, what is next -- that a model may
reword (`packets.narratePacket`) but never replace with something its cards
do not say.
"""

from __future__ import annotations

import json

from . import GENERATOR_VERSION
from . import assess as _assess
from . import views
from ._text import digest

ROLES = ("planner", "assessor", "critic", "intake", "synthesizer")
DEFAULT_BUDGET = 4_000
OVERVIEW_BUDGET = 5_000
NOTE_CHARS = 160
MAX_EVIDENCE_ROWS = 6


def _size(value) -> int:
    return len(json.dumps(value, default=str, ensure_ascii=False))


def _claimSource(reader, claim_id: str) -> str:
    claim = reader.claim(claim_id) or {}
    links = reader.links(claim=claim_id)
    found = reader.assessment(claim_id, claim.get("scope_fp")) if claim else None
    evidence = [(l["id"], l["role"], (reader.evidence(l["evidence_id"]) or {}).get("validity")) for l in links]
    return digest({"v": claim.get("version"), "a": (found or {}).get("evidence_set_hash"),
                   "s": (found or {}).get("status"), "e": evidence, "alt": reader.alternativesOf(claim_id)}, 10)


def _questionSource(reader, question_id: str) -> str:
    kept = reader.summary(question_id) or {}
    proposals = [p["id"] for p in reader.proposals(question_id, state="open")]
    return digest({"s": kept.get("source_hash"), "p": proposals,
                   "c": [_claimSource(reader, c) for c in reader.claimsOf(question_id)]}, 10)


def claimCard(reader, claim_id: str, *, rows: int = MAX_EVIDENCE_ROWS) -> dict:
    """L2: one claim, with the evidence that decides it -- for and against."""
    claim = reader.claim(claim_id)
    if claim is None:
        return {"claim_id": claim_id, "missing": True}
    found = reader.assessment(claim_id, claim["scope_fp"])
    links = []
    for link in reader.links(claim=claim_id):
        evidence = reader.evidence(link["evidence_id"])
        if evidence is not None:
            links.append(views.evidenceRow(reader, link, evidence))
    contrary = sorted([l for l in links if l["role"] in ("challenges", "contextual_challenge")],
                      key=lambda l: (l["readout"] or {}).get("q") if (l["readout"] or {}).get("q") is not None else 1)
    nulls = sorted([l for l in links if l["role"] == "tests"],
                   key=lambda l: -(l.get("n_replicates") or 0))
    support = sorted([l for l in links if l["role"] in ("supports", "contextual_support")],
                     key=lambda l: (l["readout"] or {}).get("q") if (l["readout"] or {}).get("q") is not None else 1)
    keep = contrary[:1] + nulls[:1] + support[:1]
    rest = [l for l in contrary[1:] + support[1:] + nulls[1:]]
    chosen = (keep + rest)[:max(rows, len(keep))]

    def row(l):
        out = {"evidence_id": l["id"], "run": l["execution_ref"], "function": l["function"], "role": l["role"],
               "unit": l["unit"], "n": l["n_replicates"], "validity": l["validity"]}
        if l["transfer"] != "native":
            out["transfer"] = l["transfer"]
        if l["readout"]:
            out["result"] = l["readout"]
        return out
    return {"claim_id": claim_id, "version": claim["version"], "proposition": claim["text"],
            "kind": claim.get("kind") or "claim", "relation": claim.get("relation"),
            "scope": claim.get("scope") or {}, "required_tier": claim.get("required_tier"),
            "status": (found or {}).get("status") or "untested", "word": views._word(reader, claim_id),
            "reasons": ((found or {}).get("reasons") or ["no_evidence"])[:8],
            "evidence": [row(l) for l in chosen], "more_evidence": max(0, len(links) - len(chosen)),
            "competing": reader.alternativesOf(claim_id),
            "assumptions": [e["dst"] for e in reader.edgesFrom(claim_id, "confounded_by")],
            "by": (claim.get("by") or {}).get("kind")}


def questionCard(reader, question_id: str) -> dict:
    """L1: a question, where it stands, and what would move it."""
    row = views.ledgerRow(reader, question_id)
    nxt = row.get("next") or {}
    return {"question_id": question_id, "question": row["text"], "by": (row.get("by") or {}).get("kind"),
            "state": row["state"], "claims": [{"id": c["id"], "status": c["status"], "word": c["word"], "kind": c.get("kind"),
                                               "title": c["title"][:120]} for c in row["claims"]],
            "missing": row["missing"][:8], "conclusion": row["conclusion"][:400],
            "best_next": {"function": nxt.get("function"), "arguments": nxt.get("arguments"),
                          "why": (nxt.get("rationale") or [])[:2]} if nxt else None,
            "identifiability": ((reader.identifiability(question_id) or {}).get("verdict"))}


def microstate(reader) -> dict:
    """L0."""
    made = views.summary(reader)
    return {"revision": made["revision"], "questions": made["questions"], "open": made["open"],
            "statuses": made["statuses"], "active": made["active"]}


def card(reader, subject: str, level: str = "L2", *, role: str = "planner", store=None) -> dict:
    """A cached card: rebuilt only when its own sources changed."""
    node = reader.node(subject) or {}
    kind = node.get("node_type")
    source = _claimSource(reader, subject) if kind == "claim" else _questionSource(reader, subject) \
        if kind == "question" else digest(subject)
    key = f"{subject}:{level}:{role}:{GENERATOR_VERSION}"
    if store is not None:
        held = store.card(key)
        if held is not None and held["source_hash"] == source:
            store.count("card_hits")
            return held["content"]
        store.count("card_misses")
    content = claimCard(reader, subject) if kind == "claim" else questionCard(reader, subject) \
        if kind == "question" else {"id": subject}
    if store is not None:
        store.keepCard(key, subject_type=kind or "node", subject_id=subject, level=level, role=role,
                       source_hash=source, generator_version=GENERATOR_VERSION, content=content)
    return content


def build(reader, *, role: str = "planner", task: str = "", focus_ids=(), budget_chars: int | None = None,
          store=None, tools=()) -> dict:
    """A `ContextPack` for one reader and one task."""
    if role not in ROLES:
        raise ValueError(f"a role is one of {list(ROLES)}")
    budget = int(budget_chars or DEFAULT_BUDGET)
    focus = [f for f in focus_ids or () if reader.node(f) is not None]
    if not focus:
        focus = [q["id"] for q in reader.nodes("question")][-3:]
    cards, sources = [], []
    for subject in focus:
        node = reader.node(subject)
        if node["node_type"] == "question":
            cards.append(card(reader, subject, "L1", role=role, store=store))
            claims = reader.claimsOf(subject)
        else:
            claims = [subject]
        for claim_id in claims:
            for cid in [claim_id, *reader.alternativesOf(claim_id)]:
                if any(c.get("claim_id") == cid for c in cards):
                    continue
                cards.append(card(reader, cid, "L2", role=role, store=store))
        sources.append(_questionSource(reader, subject) if node["node_type"] == "question"
                       else _claimSource(reader, subject))
    cards = _order(cards, role)
    pack = {"graph_revision": reader.revision(), "role": role, "task": task, "focus_ids": focus,
            "microstate": microstate(reader), "cards": cards, "allowed_tools": list(tools),
            "evidence_ids": sorted({e["evidence_id"] for c in cards for e in c.get("evidence") or ()}),
            "hard_constraints": ["no causal claims from observational results", "no unmeasured markers",
                                 "status words only as the cards give them"],
            "generator_version": GENERATOR_VERSION}
    pack["source_hash"] = digest(sorted(sources), 12)
    pack, omitted = fit(pack, budget)
    pack["omitted"] = omitted
    pack["budget_chars"] = budget
    pack["chars"] = _size(pack)
    return pack


def _order(cards: list, role: str) -> list:
    rank = {"mixed": 0, "contradicted": 1, "weak": 2, "insufficient": 3, "untested": 4, "supported": 5}
    questions = [c for c in cards if "question_id" in c]
    claims = [c for c in cards if "claim_id" in c]
    if role in ("critic", "assessor"):
        claims.sort(key=lambda c: (-sum(1 for e in c.get("evidence") or () if "challenge" in e["role"]),
                                   rank.get(c.get("status"), 9)))
    else:
        claims.sort(key=lambda c: (rank.get(c.get("status"), 9), c["claim_id"]))
    return questions + claims


def fit(pack: dict, budget: int) -> tuple[dict, list]:
    """Trim a pack to `budget` characters without losing an id, a status, a
    scope or the first (decisive) evidence rows of a claim."""
    omitted = []
    if _size(pack) <= budget:
        return pack, omitted
    for cardItem in pack["cards"]:
        evidence = cardItem.get("evidence")
        if isinstance(evidence, list) and len(evidence) > 3:
            cardItem["more_evidence"] = cardItem.get("more_evidence", 0) + len(evidence) - 3
            cardItem["evidence"] = evidence[:3]
    if _size(pack) <= budget:
        return pack, ["evidence beyond the first three rows"]
    for cardItem in pack["cards"]:
        for name in ("conclusion", "proposition", "question"):
            if isinstance(cardItem.get(name), str) and len(cardItem[name]) > 160:
                cardItem[name] = cardItem[name][:160] + "…"
        for row in cardItem.get("evidence") or ():
            result = row.get("result") or {}
            for drop in ("ci_low", "ci_high", "group"):
                result.pop(drop, None)
    omitted.append("long wording")
    while _size(pack) > budget and len(pack["cards"]) > 1:
        dropped = pack["cards"].pop()
        omitted.append(dropped.get("claim_id") or dropped.get("question_id"))
    if _size(pack) > budget:
        # The decisive rows (contrary, null, supporting) stay; the rest goes.
        for cardItem in pack["cards"]:
            if isinstance(cardItem.get("evidence"), list) and len(cardItem["evidence"]) > 2:
                cardItem["more_evidence"] = cardItem.get("more_evidence", 0) + len(cardItem["evidence"]) - 2
                cardItem["evidence"] = cardItem["evidence"][:2]
            for row in cardItem.get("evidence") or ():
                row.pop("validity", None)
        pack["microstate"] = {"revision": pack["microstate"]["revision"]}
        omitted.append("all but the two decisive evidence rows")
    if _size(pack) > budget:
        # Too small to interpret safely: say so, so the caller retrieves more
        # (a claim card by id) instead of answering from less.
        pack["insufficient_budget"] = True
    return pack, omitted


def overviewSlice(reader, *, store=None, budget: int = OVERVIEW_BUDGET) -> dict:
    """`workspace_context('inquiry')`: the ledger in brief and the cards of the open questions."""
    made = views.summary(reader)
    ledger = views.ledger(reader)["questions"]
    out = {"revision": made["revision"], "line": made["line"],
           "questions": [{"id": r["id"], "question": r["text"][:200], "state": r["state"],
                          "claims": [f"{c['id']} {c['status']}: {c['title'][:80]}" for c in r["claims"]][:6],
                          "missing": r["missing"][:4],
                          "next": (r.get("next") or {}).get("goal")} for r in ledger][:8],
           "cards": [], "how": "inquiry_context(view='claim', id=...) gives a claim's evidence; "
                               "inquiry_record records a question, a hypothesis or what the scientist said."}
    for row in ledger[:3]:
        for claim in row["claims"][:3]:
            out["cards"].append(card(reader, claim["id"], "L2", role="planner", store=store))
    while _size(out) > budget and out["cards"]:
        out["cards"].pop()
    while _size(out) > budget and len(out["questions"]) > 1:
        out["questions"].pop()
    return out


def note(reader) -> str | None:
    """`[Investigation: ...]` for the next turn, at most `NOTE_CHARS`."""
    made = views.summary(reader)
    if not made["questions"]:
        return None
    body = made["line"]
    line = f"[Investigation: {body}. workspace_context('inquiry') has the cards.]"
    if len(line) > NOTE_CHARS:
        line = f"[Investigation: {body[:NOTE_CHARS - 60]}… workspace_context('inquiry').]"
    return line[:NOTE_CHARS]


#: How much a status counts when choosing what a new chat is told first: settled claims before open ones.
_FIRST_RANK = {"supported": 3, "contradicted": 3, "mixed": 2, "weak": 2, "insufficient": 1, "untested": 1}
FIRST_CHARS = 480


def firstNote(reader, text: str, *, n: int = 3, budget: int = FIRST_CHARS) -> str | None:
    """`note()` for a new chat's first turn, with the `n` claims its message
    is most about (token overlap with the claim, weighted by how settled the
    claim is), each by id and status, so the model can read the evidence
    rather than be handed every conclusion. At most `budget` characters."""
    from ._text import overlap, tokens

    base = note(reader)
    if base is None:
        return None
    said = tokens(text)
    scored = []
    for claim in reader.claims():
        score = overlap(said, (claim.get("tokens") or "").split())
        if score > 0:
            status = reader.status(claim["id"])
            scored.append((score * (1 + _FIRST_RANK.get(status, 0) / 3), claim["id"], status, claim["title"]))
    scored.sort(key=lambda item: (-item[0], item[1]))
    if not scored:
        return base
    body = views.summary(reader)["line"]
    picked = [f'{cid} {status}: "{title[:70]}"' for _, cid, status, title in scored[:n]]
    while picked:
        line = (f"[Investigation: {body}. Relevant here: {'; '.join(picked)} -- inquiry_context('claim', id) "
                "for the evidence.]")
        if len(line) <= budget:
            return line
        picked.pop()
    return base


# -- what changed, in words ---------------------------------------------------------------------------------


def keyResult(reader, because: dict) -> dict | None:
    """What a revision's run measured and its decisive readout."""
    evidence = reader.evidence(because.get("evidence_id")) if because.get("evidence_id") else (
        reader.evidenceByRef(because["execution_ref"]) if because.get("execution_ref") else None)
    if evidence is None:
        return None
    # A descriptive claim's link carries no readout of its own: the run's readouts say more.
    links = [l for l in reader.links(evidence=evidence["id"]) if (l.get("readout") or {}).get("feature")]
    readout = None
    if links:
        readout = links[0].get("readout") or None
    elif evidence.get("readouts"):
        readout = sorted(evidence["readouts"], key=lambda r: r.get("q") if r.get("q") is not None else 1)[0]
    text = None
    if readout:
        parts = [f"{readout.get('feature')}"]
        if readout.get("effect") is not None:
            parts.append(f"effect {readout['effect']:.3g}")
        if readout.get("ci_low") is not None and readout.get("ci_high") is not None:
            parts.append(f"[{readout['ci_low']:.3g}, {readout['ci_high']:.3g}]")
        if readout.get("q") is not None:
            parts.append(f"q = {readout['q']:.3g}")
        text = " ".join(parts)
    return {"evidence_id": evidence["id"], "execution_ref": evidence["execution_ref"],
            "function": evidence["function"], "label": evidence.get("label"), "unit": evidence.get("unit"),
            "n_replicates": evidence.get("n_replicates"), "tier": evidence["tier"], "validity": evidence["validity"],
            "text": text, "readout": readout}


def narrative(reader, diff: dict) -> list:
    """`[{text, cites}]`: the revision told plainly, every sentence citing its cards."""
    out = []
    because = diff.get("because") or {}
    key = keyResult(reader, because)
    if key is not None:
        unit = f", per {key['unit']}" if key.get("unit") else ""
        n = f", n = {key['n_replicates']}" if key.get("n_replicates") is not None else ""
        out.append({"text": f"{key['function']} ran ({key['execution_ref']}{unit}{n}).",
                    "cites": [key["evidence_id"]]})
        if key.get("text"):
            out.append({"text": f"Key result: {key['text']}.", "cites": [key["evidence_id"]]})
    changed = [c for c in diff.get("claims") or () if c.get("headline", True) and not c.get("descriptive")
               and c["before"] != c["after"]]
    for item in changed[:4]:
        why = "; ".join(r["text"] for r in _assess.words(item["reasons"][:2]))
        out.append({"text": f"{item['title'][:120]}: {item['before']} → {item['after']} ({why}).",
                    "cites": [item["id"]]})
    if not changed and key is not None:
        filed = [l["claim_id"] for l in reader.links(evidence=key["evidence_id"])]
        if filed:
            titles = "; ".join((reader.node(c) or {}).get("title", c)[:80] for c in filed[:3])
            out.append({"text": f"No claim changed; filed as evidence for {titles}.", "cites": filed[:3]})
        else:
            out.append({"text": "No claim is about what this result reports; it is kept as evidence.",
                        "cites": [key["evidence_id"]]})
    questions = [q for q in diff.get("questions") or () if q["before"] != q["after"]]
    for item in questions[:3]:
        out.append({"text": f"Question “{(item.get('text') or '')[:100]}”: {item['before'].replace('_', ' ')} → "
                            f"{item['after'].replace('_', ' ')}.", "cites": [item["id"]]})
    for note_ in diff.get("notes") or ():
        out.append({"text": note_[0].upper() + note_[1:] + ".", "cites": [key["evidence_id"]] if key else []})
    return out[:8]


def enrich(reader, diff: dict) -> dict:
    """The diff as the page's change card reads it: plus what was measured,
    the key result, what it was filed under, and what is next."""
    out = dict(diff)
    because = out.get("because") or {}
    key = keyResult(reader, because)
    if key is not None:
        out["measured"] = {k: key.get(k) for k in ("function", "label", "unit", "n_replicates", "tier",
                                                    "execution_ref")}
        out["key_result"] = {"text": key.get("text"), "readout": key.get("readout")}
        out["filed_for"] = [(reader.node(l["claim_id"]) or {}).get("title") for l in reader.links(
            evidence=key["evidence_id"])][:5]
        out["contextual"] = [{"id": l["claim_id"], "title": (reader.node(l["claim_id"]) or {}).get("title")}
                             for l in reader.links(evidence=key["evidence_id"]) if l["role"].startswith("contextual")]
    questions = {q["id"] for q in out.get("questions") or ()}
    for item in out.get("claims") or ():
        questions |= set(reader.questionsOf(item["id"]))
    out["next"] = [p.get("proposal") for q in sorted(questions) for p in reader.proposals(q, state="open")][:3]
    out["unknowns"] = [{"id": e["dst"], "title": (reader.node(e["dst"]) or {}).get("title")}
                       for q in sorted(questions) for e in reader.edgesFrom(q, "motivates")
                       if (reader.node(e["dst"]) or {}).get("node_type") == "unknown"][:3]
    out["narrative"] = out.get("narrative") or narrative(reader, out)
    return out
