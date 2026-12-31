"""The first look a dataset gets before any question is framed: descriptive steps, by code, no model.

    recipe(facts, steps)   [{tool, title, why}] still to run, in order; empty once the analysis has begun

`facts` keys read: `tools` (the tools the host offers; every tool is assumed offered when absent), `labels` (cells
have types), `samples` (how many), `rna` (counts, not intensities). `steps`: `[{tool, state}]`. The look is over as
soon as a step other than these has been run: then the person or the run has started on a question, and nothing here
is offered again.
"""

from __future__ import annotations

#: Steps that set the data up and are not analysis.
SETUP = ("prepare",)
#: `(tool, title, why, needs)`: needs is a fact that must be true.
LOOK = (
    ("quality", "Check quality", "A bad image or bad cells skew every later result.", None),
    ("composition", "Count the cell types in each sample", "What each sample holds frames every comparison.",
     "labels"),
)


def recipe(facts, steps) -> list:
    facts, steps = facts or {}, list(steps or ())
    offered = facts.get("tools")
    ran = {s.get("tool") for s in steps if s.get("state") not in ("failed", "removed")}
    looked = {tool for tool, *_ in LOOK}
    if any(t and t not in looked and t not in SETUP for t in ran):
        return []
    out = []
    for tool, title, why, needs in LOOK:
        if tool in ran or (offered is not None and tool not in offered) or (needs and not facts.get(needs)):
            continue
        out.append({"tool": tool, "title": title, "why": why})
    return out


__all__ = ["LOOK", "recipe"]
