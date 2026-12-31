"""Opportunities: what was noticed on the way and not yet followed, over every notebook of a study.

They are the notebooks' ideas (ideas.py), each with five plain ratings that say where they come from (`rate`), and four
things to do with one:

    follow   a notebook of its own in the same study, on the same data, that opens on its question
    check    one cheap look, once: at most one analysis and `CHECK_CREDITS`. A second one is refused: what deserves
             more work deserves its own question
    drop     set aside, with its words, so it is not offered again
    back     the dropped ones again

No rating is a guess of a model: each is worked out from what is recorded, and says "Not looked up" where nothing is.
"""

from __future__ import annotations

import time

from plexora.plugins.scimap.server.adapter import RunError

CHECK_CREDITS = 3
CHECK_STEPS = 1
FOLLOWED = "started_from"


def rate(idea, state, asked, checked=None) -> list:
    """`[[name, value, why]]`, in the order they are read."""
    known, searches, read = len(idea["known"]), len(state.get("queries") or ()), (state.get("made") or {}).get("read") or 0
    new = f"Known, {known} paper{'s' if known != 1 else ''}" if known else \
        f"No report found in {searches} search{'es' if searches != 1 else ''}" if searches and not state["papers"] else \
        f"Not in the {read} papers read" if read and idea["by"] == "assistant" else "Not looked up"
    behind = {b["cell_id"] for b in idea["basis"]}
    held = [h for q in asked["questions"] for h in q["hypotheses"] if behind & {s["cell_id"] for s in h["steps"]}]
    asks = [q for q in asked["questions"] if behind & {s["cell_id"] for s in (q["answer"] or {}).get("steps") or ()}]
    if held and idea["kind"] in ("alternative", "confounder"):
        matters, why = "High", "It could change what a tested hypothesis means"
    elif held or asks:
        matters, why = "Medium", "It is about a step a question rests on"
    else:
        matters, why = "Low", "No question rests on it yet"
    if checked:
        test, cost = "Checked once", "None left"
    elif idea["test"]:
        test, cost = f"Yes, {idea['test']['name'][:1].lower()}{idea['test']['name'][1:]}", "One step"
    else:
        test, cost = ("Not with this data", "New data") if idea["needs"] else ("Not known", "Not known")
    strengths = {f["strength"] for f in state.get("_found") or () if f["cell_id"] in behind}
    first = "Tested across samples" if "tested" in strengths else "Trend, too few samples" if "trend" in strengths else \
        "Seen, not tested" if strengths else "None yet"
    return [["New", new, "No paper was read for it" if new == "Not looked up" else "From the papers searched"],
            ["Matters", matters, why], ["Can be tested", test, idea["needs"] or idea["shows"] or ""], ["Cost", cost, ""],
            ["First evidence", first, "Of the finding it comes from"]]


def _listed(notebook_id) -> tuple:
    from plexora.plugins.scimap.server import ideas, notebooks, questions, story

    shown = notebooks.view(notebook_id)
    asked = questions.ledger(notebook_id, shown)
    found = story.highlights(notebook_id, shown, questions.findings(notebook_id, shown, asked))
    state = {**ideas.state(notebook_id, shown, found, asked), "_found": found}
    return state, asked, ideas.load(notebook_id).get("checked") or {}


def listing(notebook_id, titles=None) -> list:
    """Every open opportunity of the study's notebooks, the one asked from first."""
    out = []
    for one in dict.fromkeys([notebook_id, *(titles or ())]):
        try:
            state, asked, checked = _listed(one)
        except Exception:  # noqa: BLE001 -- one notebook that cannot be read does not hide the others
            continue
        for idea in state["ideas"]:
            if idea["tested"] or idea["step"]:
                continue
            was = checked.get(idea["id"])
            rated = rate(idea, state, asked, was)
            short = rated[0][1] if rated[0][1] != "Not looked up" else \
                "Checked once" if was else "One quick check" if idea["test"] else "Needs new data" if idea["needs"] else None
            first = idea["basis"][0] if idea["basis"] else None
            out.append({"id": idea["id"], "notebook": one, "text": idea["text"], "why": idea["why"], "by": idea["by"],
                        "kind": idea["kind_word"], "ratings": rated, "short": short, "basis": idea["basis"],
                        "known": idea["known"], "needs": idea["needs"], "step": first,
                        "first": "tested" if any(f["strength"] == "tested" for f in state["_found"]
                                                 if first and f["cell_id"] == first["cell_id"]) else "observed",
                        "test": idea["test"], "checked": was, "question": idea["question"]})
    return out


def act(notebook_id, idea_id, do) -> dict:
    from plexora.plugins.scimap.server import ideas

    if do == "drop":
        return ideas.act(notebook_id, idea_id, "dismiss")
    if do == "back":
        return ideas.act(notebook_id, "", "restore")
    if do == "follow":
        return follow(notebook_id, idea_id)
    if do == "check":
        return check(notebook_id, idea_id)
    raise RunError("invalid_input", "An opportunity can be followed, checked once or dropped.")


def _idea(notebook_id, idea_id) -> dict:
    from plexora.plugins.scimap.server import ideas

    found = ideas.find(notebook_id, idea_id)
    if found is None:
        raise RunError("invalid_input", "That opportunity is no longer here.")
    return found


def follow(notebook_id, idea_id) -> dict:
    """A notebook of its own for it: the same data and study, its question and hypothesis written down."""
    from plexora.plugins.scimap.server import ideas, notebooks, questions, store, study

    idea = _idea(notebook_id, idea_id)
    context = store.load(notebook_id)["context"]
    text = idea["text"].rstrip(".")
    made = notebooks.create(context["kind"], context["id"], title=text[:80], workflow_mode="custom", data="same")["id"]
    if study.available():
        study.join(made, study.ensure(notebook_id))
    said = questions.record(made, "question", text=idea.get("question") or idea["text"], by={"kind": "person"})
    put = questions.record(made, "hypothesis", question=said["question"], text=idea["text"], role="main",
                           by={"kind": "person"})
    # The new notebook reads the same samples that suggested the idea: they cannot also confirm it. Kept on the
    # hypothesis itself, so rewording it or adding steps does not lose the caveat.
    questions.suggested_here(made, put["hypothesis"], {"notebook": notebook_id, "idea": idea_id})
    store.put_meta(made, FOLLOWED, {"notebook": notebook_id, "idea": idea_id, "text": idea["text"], "at": time.time()})
    ideas.act(notebook_id, idea_id, "started")
    return {"notebook": made}


def check(notebook_id, idea_id) -> dict:
    """One cheap look by the assistant, once."""
    from plexora.plugins.scimap.server import assistant, credits, ideas

    idea = _idea(notebook_id, idea_id)
    if (ideas.load(notebook_id).get("checked") or {}).get(idea_id):
        raise RunError("invalid_input", "It was checked once. Follow it to look further.")
    if not credits.state(assistant._GATEWAY)["can_send"]:  # noqa: SLF001
        raise RunError("not_available", "The assistant cannot be asked now. Run the analysis as a step instead.")
    chat = assistant.service(notebook_id)
    text = (f"Quick check of an opportunity: {idea['text']} One analysis at most"
            + (f" ({idea['tool']})" if idea.get("tool") else "") + ", then say in two sentences whether it points for it, "
            "against it or neither. Do not take it further.")
    sent = chat.ask(text, limits={**chat.settings()["limits"], "steps": CHECK_STEPS, "credits": CHECK_CREDITS}, origin="check")

    def note(book):
        book.setdefault("checked", {})[idea_id] = {"at": time.time(), "conversation": sent["conversation_id"]}

    ideas._change(notebook_id, note)  # noqa: SLF001
    return {"conversation": sent["conversation_id"]}
