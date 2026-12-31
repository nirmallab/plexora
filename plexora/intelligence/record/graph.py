"""What the nodes and edges of an investigation mean, and which of them carry change.

Each relation has a contract: the node types it may join, and whether a
change at one end may move anything at the other (`PROPAGATES`). The
whitelist is short on purpose; an unknown relation is refused, and a relation
that only helps a person find their way (`relevant_to`, `motivates`) never
moves a status:

    supports, challenges   evidence attaches through scoped links
                           (`evidence_claim_links`), not through edges
    premise_of             through a multi-premise inference rule: the
                           conclusion is reassessed when a premise changes
    specializes            the general claim is told (reason codes only);
                           its status is never set from the specific one
    alternative_to         competition: a claim stays at most weak while a
                           rival is not contradicted, so a change in one is
                           reassessed in the other; drives
                           `competing_explanations_remain` and the planner
    corresponds_to         a cross-modal mapping; context, never proof

`closure` walks what depends on a set of changed claims, in an order where
every premise is assessed before what it supports; mutually dependent claims
(a cycle a person accepted) are one strongly connected component, assessed
together a bounded number of times and never amplified.
"""

from __future__ import annotations

NODE_TYPES = ("question", "claim", "prediction", "unknown", "assumption", "decision", "evidence", "contribution",
              "proposal", "investigation", "objective", "opportunity", "task", "lesson", "resource", "profile")
#: What a study keeps above its questions (`study`): never a premise, so never a reason a status moves.
STUDY_TYPES = ("objective", "opportunity", "task", "lesson", "resource", "decision", "profile")

#: relation -> (allowed source types, allowed target types, propagates, meaning)
EDGE_CONTRACTS = {
    "motivates": (("question", "claim", "contribution"), ("claim", "question", "unknown"), False,
                  "a question asks about a claim (navigation)"),
    "decomposes_into": (("question",), ("question",), False, "a question split into narrower ones"),
    "predicts": (("claim",), ("prediction",), False, "an observable implication of a claim"),
    "tested_by": (("prediction", "claim"), ("proposal", "evidence"), False, "an analysis that tests it"),
    "confounded_by": (("claim",), ("assumption", "claim"), False, "a confound a person raised"),
    "recommends": (("question", "claim"), ("proposal",), False, "the planner's next analysis"),
    "relevant_to": (NODE_TYPES, NODE_TYPES, False, "related, for finding one's way only"),
    "premise_of": (("claim", "assumption"), ("claim",), True, "joint premise of an inference rule"),
    "specializes": (("claim",), ("claim",), True, "a narrower scope of the same claim"),
    "alternative_to": (("claim",), ("claim",), True, "a competing explanation"),
    "contradicts": (("claim",), ("claim",), False, "cannot both hold"),
    "equivalent_to": (("claim",), ("claim",), False, "the same claim (an alias)"),
    "shares_evidence_with": (("evidence",), ("evidence",), False, "the same analysis, run again"),
    "corresponds_to": (("claim", "evidence"), ("claim", "evidence"), False, "a cross-modal mapping"),
    "supersedes": (NODE_TYPES, NODE_TYPES, False, "a revision of a node"),
    "about": (("contribution", "unknown", "decision", "resource"), NODE_TYPES, False, "what a contribution is about"),
    "frames": (("investigation",), ("question",), False, "the question an investigation asks of its datasets"),
    "pursues": (("objective",), ("question", "objective"), False, "a question asked for an objective, or a part of it"),
    "suggested": (("question", "claim", "lesson"), ("opportunity",), False, "what an opportunity was read from"),
    "became": (("opportunity",), ("objective", "question"), False, "an opportunity a person took up"),
    "blocks": (("task",), ("question", "claim", "objective", "opportunity"), False, "what waits on a person"),
    "learned_from": (("lesson",), ("question", "claim", "objective", "opportunity"), False, "what a lesson is about"),
}
RELATIONS = tuple(EDGE_CONTRACTS)
PROPAGATES = frozenset(r for r, c in EDGE_CONTRACTS.items() if c[2])
#: What a page may draw as context rather than dependency.
CONTEXTUAL = frozenset({"relevant_to", "corresponds_to", "motivates", "decomposes_into", "about"})
MAX_DEPTH = 32
MAX_SCC_ITERATIONS = 3


class GraphError(ValueError):
    """A change the investigation's contracts refuse."""


def validateEdge(relation: str, srcType: str, dstType: str) -> None:
    contract = EDGE_CONTRACTS.get(relation)
    if contract is None:
        raise GraphError(f"{relation!r} is not a relation the investigation knows; one of {list(RELATIONS)}")
    sources, targets = contract[0], contract[1]
    if srcType not in sources or dstType not in targets:
        raise GraphError(f"{relation} joins {list(sources)} to {list(targets)}, not {srcType} to {dstType}")


def dependents(reader, claim: str) -> set:
    """The claims that depend on `claim` directly: rule conclusions it is a
    premise of, and the general claims it specialises."""
    out = set(reader.conclusionsOf(claim))
    out |= {edge["dst"] for edge in reader.edgesFrom(claim, "specializes")}
    return out


def premises(reader, claim: str) -> set:
    out = set()
    for rule in reader.rulesFor(claim):
        out |= {p["premise"] for p in rule["premises"]}
    out |= {edge["src"] for edge in reader.edgesTo(claim, "specializes")}
    return out


def affected(reader, claim: str) -> set:
    """What a change in `claim` must reassess: its dependents and its rivals,
    whose cap reads its status. Rivals are not dependents: an inference rule
    may join them without closing a cycle (`wouldCycle`)."""
    return dependents(reader, claim) | set(reader.alternativesOf(claim))


def closure(reader, seeds, *, maxDepth: int = MAX_DEPTH) -> dict:
    """`{order: [[claim, ...] per component], truncated: bool}`: `seeds` and
    every claim depending on them, premises before conclusions; rivals
    reassess together, as one component."""
    seen = {s: 0 for s in seeds}
    frontier = list(seeds)
    truncated = False
    while frontier:
        nxt = []
        for claim in frontier:
            depth = seen[claim]
            for dep in affected(reader, claim):
                if dep in seen:
                    continue
                if depth + 1 > maxDepth:
                    truncated = True
                    continue
                seen[dep] = depth + 1
                nxt.append(dep)
        frontier = nxt
    nodes = sorted(seen)
    graph = {n: sorted(d for d in affected(reader, n) if d in seen) for n in nodes}
    return {"order": _components(nodes, graph), "truncated": truncated}


def _components(nodes, graph) -> list:
    """Tarjan's strongly connected components, in topological order
    (a component comes before every component that depends on it)."""
    index, low, onStack, stack, out = {}, {}, set(), [], []
    counter = [0]

    def visit(start):
        work = [(start, iter(graph[start]))]
        index[start] = low[start] = counter[0]
        counter[0] += 1
        stack.append(start)
        onStack.add(start)
        while work:
            node, children = work[-1]
            advanced = False
            for child in children:
                if child not in index:
                    index[child] = low[child] = counter[0]
                    counter[0] += 1
                    stack.append(child)
                    onStack.add(child)
                    work.append((child, iter(graph[child])))
                    advanced = True
                    break
                if child in onStack:
                    low[node] = min(low[node], index[child])
            if advanced:
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == index[node]:
                component = []
                while True:
                    member = stack.pop()
                    onStack.discard(member)
                    component.append(member)
                    if member == node:
                        break
                out.append(sorted(component))

    for node in nodes:
        if node not in index:
            visit(node)
    # Tarjan emits a component after everything reachable from it, i.e.
    # dependents first; premises-first is the reverse.
    return list(reversed(out))


def wouldCycle(reader, conclusion: str, premiseIds) -> bool:
    """Whether making `premiseIds` premises of `conclusion` closes a cycle."""
    targets = set(premiseIds)
    stack, seen = [conclusion], set()
    while stack:
        node = stack.pop()
        if node in targets:
            return True
        if node in seen:
            continue
        seen.add(node)
        stack.extend(dependents(reader, node))
    return False
