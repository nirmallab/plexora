"""Guided Tutorials for an agent (plexora/server/tutorials.py): find the walkthrough that answers a user's
question, and open it in their viewer on the right step.

What Plexora AI uses when someone asks "how do I adjust the contrast of a marker?": `tutorials.search`
ranks the tutorials and the step that answers it, and `viewer.start_tutorial` opens that tutorial in the
user's open tab, where the card points at the real control and waits while they use it. The agent never
does the step for them; that is the point of a tutorial.
"""

from __future__ import annotations

from pydantic import Field

from plexora.agent.errors import AgentError
from plexora.agent.registry import Capability
from plexora.agent.schemas import AgentModel

TAGS = ("tutorials", "help")


class SearchInput(AgentModel):
    question: str = Field(description="What the user asked, in their own words, e.g. "
                          "'how do I gate a marker'.")
    project: str | None = Field(None, description="The project open in the user's viewer, so a "
                                "tutorial that needs data it lacks is reported as such.")
    limit: int = Field(5, ge=1, le=20)


def search(call, inp):
    from plexora import app
    from plexora.server import tutorials

    ctx = tutorials.Context(app, inp.project)
    found = tutorials.find(inp.question, ctx, limit=inp.limit)
    listed = {item["id"]: item for item in tutorials.catalog(ctx)["tutorials"]}
    out = []
    for hit in found:
        item = listed.get(hit["id"]) or {}
        out.append({**hit, "summary": item.get("summary", ""), "level": item.get("level"),
                    "available": item.get("available", False), "reason": item.get("reason", ""),
                    "minutes": item.get("minutes"), "video": bool(item.get("video")),
                    "tour": item.get("tour", True)})
    return {"tutorials": out,
            "hint": "Open one with viewer.start_tutorial (tutorial, and step to land on it). "
                    "One with tour false is a video only: start_tutorial shows its card to play. "
                    "Say what it will show; it does not act for the user."}


class StartInput(AgentModel):
    view_id: str | None = Field(None, description="Which open viewer (from list_viewers); default the "
                                "only one.")
    project: str | None = Field(None, description="Pick the viewer showing this project.")
    tutorial: str = Field(description="A tutorial id from tutorials.search, e.g. 'gating.thresholding'.")
    step: str | None = Field(None, description="A step id from tutorials.search, to open on that step.")


def start(call, inp):
    from plexora import app
    from plexora.agent.core import viewer as viewer_caps
    from plexora.server import tutorials

    if inp.tutorial not in tutorials.load(app).tutorials:
        raise AgentError("not_found", f"no tutorial {inp.tutorial!r}; use tutorials.search")
    args = {"tutorial": inp.tutorial, **({"step": inp.step} if inp.step else {})}
    _c, view, ack = viewer_caps._send(call, inp, "start_tutorial", args)
    # Nothing of the project changes: the tab shows a card. No receipt to undo.
    return {"view_id": view.get("view_id"), "project": view.get("project"), "result": ack.get("result")}


def capabilities():
    return [
        Capability(name="tutorials.search", tool_name="tutorials_search", owner="core", tags=TAGS,
                   purpose="Find the guided tutorial (and the step) that answers a user's how-do-I "
                           "question about Plexora, with whether it can run on their project.",
                   permission="read", input_model=SearchInput, handler=search),
        Capability(name="viewer.start_tutorial", tool_name="viewer_start_tutorial", owner="core",
                   tags=TAGS, viewer_required=True, permission="read",
                   purpose="Open a guided tutorial in the user's viewer, optionally on one step: a "
                           "card points at the real control and waits while the user does it.",
                   input_model=StartInput, handler=start),
    ]
