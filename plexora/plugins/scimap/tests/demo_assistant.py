"""A stand-in for the assistant's model: scripted answers that work a real notebook through the real tools.

Used by the tests and to walk through the page without spending credits:

    python -m plexora.plugins.scimap.tests.demo_assistant <folder> [--port 8123] [--credits 1240]

makes the demo cohort (demo_cohort.py) in `<folder>`, opens a server on it and prints the notebook's address. The
words are fixed; the steps, plots, numbers and refusals are the product's own. It says nothing about how well a model
does the work.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path


def call(text, *calls):
    """A model turn: some words, then tool calls `(name, arguments)`."""
    from spatialagents.testing import Reply

    return Reply(text, [{"name": "call_tool", "input": {"name": n, "arguments": a}} for n, a in calls])


def results(body) -> list:
    """What the tools answered in the request's last message, parsed."""
    out = []
    for block in (body["messages"][-1].get("content") or []):
        if isinstance(block, dict) and block.get("type") == "tool_result":
            content = block.get("content")
            text = content if isinstance(content, str) else "".join(
                b.get("text", "") for b in content or [] if b.get("type") == "text")
            try:
                out.append(json.loads(text))
            except ValueError:
                out.append(text)
    return out


def said(body) -> str:
    """The person's last message, without the notes in front of it."""
    for message in reversed(body["messages"]):
        if message["role"] != "user" or not isinstance(message.get("content"), list):
            continue
        texts = [b["text"] for b in message["content"] if b.get("type") == "text"]
        if texts:
            return texts[-1].rsplit("]\n", 1)[-1]
    return ""


def _found(answer) -> str:
    return str(answer.get("result") or answer.get("error") or "") if isinstance(answer, dict) else str(answer)[:200]


def interaction(body, state):
    if state == 0:
        return call("I'll measure which cell types sit next to each other, then compare the two arms.",
                    ("scimap_analyze", {"tool": "interaction", "params": {}, "views": ["matrix"],
                                        "between": {"by": "arm", "replicate": "patient"}}))
    if state == 1:
        got = results(body)[0]
        if not isinstance(got, dict) or got.get("error"):
            return f"That did not run: {_found(got)}"
        other = got.get("comparison") or {}
        return (f"{got['result']} [step {got['step']}]\n\nBetween the arms: {_found(other)} [step {other.get('step')}]"
                "\n\nThis is about who sits next to whom. It does not show that the cells signal to each other.")


def composition(body, state):
    if state == 0:
        return call("", ("scimap_analyze", {"tool": "composition", "params": {}, "views": ["stacked"],
                                            "between": {"by": "arm", "replicate": "patient"}}))
    got = results(body)[0]
    other = got.get("comparison") or {}
    return f"{_found(got)} [step {got.get('step')}]\n\nBetween the arms: {_found(other)} [step {other.get('step')}]"


def investigate(body, state):
    plan = [
        ("I'll start with what each sample is made of.",
         ("scimap_analyze", {"tool": "composition", "params": {}, "views": ["stacked"],
                             "between": {"by": "arm", "replicate": "patient"}})),
        ("Macrophage share differs. Next, who sits next to whom.",
         ("scimap_analyze", {"tool": "interaction", "params": {}, "views": ["matrix"],
                             "between": {"by": "arm", "replicate": "patient"}})),
        ("I'll repeat that with a wider neighborhood to see whether it depends on the radius.",
         ("scimap_analyze", {"tool": "interaction", "params": {"radius": 60}, "views": [], "role": "check"})),
        ("Last, the mixtures of cells that recur.",
         ("scimap_analyze", {"tool": "neighborhoods", "params": {"n": 5}, "views": ["enrichment"]})),
    ]
    if state < len(plan):
        return call(plan[state][0], plan[state][1])
    return ("Two things separate the arms.\n\n- **Macrophages** take a larger share of the tissue in non-responders.\n"
            "- **B cells and CD4 T cells** are neighbors more often in responders.\n\nBoth count each patient once, "
            "twelve in all, and neither was declared before it was seen: treat them as observations to test on other "
            "patients.")


def look(body, state):
    if state == 0:
        return call("", ("scimap_read_notebook", {}))
    got = results(body)[0]
    data = got.get("data") or {}
    return (f"{data.get('cells'):,} cells from {data.get('images')} images, with {data.get('n_markers')} markers. "
            f"Cells are already typed. Ready to run: {', '.join((got.get('ready') or [])[:5])}.")


def ask_back(body, state):
    return ("Before I compare, one choice changes what the result may claim: what counts as one sample?\n\n"
            "1. The patient, 12 in all\n2. The image, also 12 here")


def follicles(body, state):
    """Leaves the person three tasks: a look at the tissue, a fact about the patients, an experiment."""
    if state == 0:
        return call("", ("scimap_ask_person", {
            "kind": "look", "title": "Are these B cell areas follicles?", "why": "Follicles would change what the areas mean.",
            "detail": "B cells gather in a few areas of each image. Outline the ones that are follicles.",
            "outcomes": [{"if": "If yes", "then": "It tests whether responders have more of them"},
                         {"if": "If no", "then": "It drops the idea"}]}),
            ("scimap_ask_person", {"kind": "info", "title": "Which patients were treated before the biopsy?",
                                   "why": "Earlier treatment could explain the difference between the arms."}),
            ("scimap_ask_person", {"kind": "experiment", "title": "Stain CD21 on the images with B cell areas",
                                   "why": "It shows follicular dendritic cells, which the panel does not measure.",
                                   "outcomes": [{"if": "If present", "then": "The areas are follicles"},
                                                {"if": "If absent", "then": "They are loose groups of cells"}]}))
    return "Whether these are follicles needs your eyes and a stain the panel lacks. I left you three tasks."


def doubted(body, state):
    """A first answer that tells a difference the wrong way round: the answer check sets it aside, and the second keeps to
    the step."""
    if said(body).startswith("[Before this answer is shown"):
        step = re.search(r"\[step (\d+)\]", json.dumps(body["messages"][-2:]))
        return ("Counted by patient, the share of macrophages is close in the two arms; the composition step does not "
                f"show a difference that holds across patients [step {step.group(1) if step else 1}].")
    if state == 0:
        return call("", ("scimap_analyze", {"tool": "composition", "params": {}, "views": ["stacked"],
                                            "between": {"by": "arm", "replicate": "patient"}}))
    got = results(body)[0]
    other = (got.get("comparison") or {}).get("step")
    return f"No. Macrophages are more frequent in the responder arm than in the non-responder arm [step {other}]."


def reread(body, state):
    """A conclusion a second scientist asks more of: the analysis they name runs before the answer is final."""
    compared = ("scimap_analyze", {"tool": "composition", "params": {}, "views": ["stacked"],
                                   "between": {"by": "arm", "replicate": "patient"}})
    if said(body).startswith(READ):
        if state == 0:
            return call("", ("scimap_analyze", {"tool": "interaction", "params": {}, "views": []}))
        return "Macrophages are rarer in responders, and they still sit beside tumor cells there [step 2]."
    if state == 0:
        return call("", compared)
    return f"Macrophages are rarer in responders [step {(results(body)[0].get('comparison') or {}).get('step')}]."


doubted.revises = reread.revises = True
#: How an answer comes back: from the answer check, and from a second reading (assistant._answer_problem).
READ = "[Before this is final"
REVISE = ("[Before this answer is shown", READ)
#: How the second reading's own call is told from the assistant's.
REVIEWER = "You are a scientist reading"

SCRIPTS = [(r"follicle", follicles), (r"fewer macrophages", doubted), (r"read by another", reread), (r"investigate|find out what", investigate), (r"next to|neighbo|interact", interaction),
           (r"composition|how many|share", composition), (r"compare the groups", ask_back),
           (r"what|data|here", look)]


class Brain:
    """Answers by what was asked, one scripted line of work per message."""

    def __init__(self, scripts=None):
        self.scripts = scripts or SCRIPTS
        self.bodies = []
        #: What a second reading of a conclusion says, and the drafts it was given.
        self.review, self.read = {"points": [], "left_out": []}, []

    def __call__(self, packet, body):
        from spatialagents.testing import Reply

        body = body.get("request") or body
        self.bodies.append(body)
        if REVIEWER in json.dumps(body.get("system")):
            self.read.append(json.dumps(body["messages"]))
            return Reply(json.dumps(self.review))
        text = said(body)
        turns = 0
        for message in reversed(body["messages"]):
            if message["role"] == "assistant":
                turns += 1
            elif any(b.get("type") == "text" for b in message["content"] if isinstance(b, dict)):
                break
        if text.startswith(REVISE):
            # Asked to answer again from the steps: a script that knows how does; any other says its answer again.
            asked = next((t for t in (said({"messages": body["messages"][:i]}) for i in range(len(body["messages"]), 0, -1))
                          if t and not t.startswith(REVISE)), "")
            script = next((sc for pattern, sc in self.scripts if re.search(pattern, asked, re.I)), None)
            if getattr(script, "revises", False):
                answer = script(body, turns)
                return answer if isinstance(answer, Reply) else Reply(str(answer))
            before = next((m for m in reversed(body["messages"]) if m["role"] == "assistant"), {"content": []})
            content = before["content"]
            return Reply(content if isinstance(content, str) else "".join(b.get("text", "") for b in content if b.get("type") == "text")
                         or "Done.")
        for pattern, script in self.scripts:
            if re.search(pattern, text, re.I):
                answer = script(body, turns)
                return answer if isinstance(answer, Reply) else Reply(str(answer or "Done."))
        return Reply("I can run analyses in this notebook and explain what they show. What would you like to know?")


def settings(root) -> None:
    """The environment of a data root of its own, set before Plexora is imported."""
    os.environ.update(PLEXORA_DATA_PATH=str(root), PLEXORA_LIBRARY_PATH="", PLEXORA_TELEMETRY="off",
                      PLEXORA_FEATURES_URL="off", BIOCOGNIA_MARKER_GRAPH=str(Path(root) / "_mg"),
                      SPATIAL_WORKSPACE_DIR=str(Path(root) / "_ws"))


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("folder")
    parser.add_argument("--port", type=int, default=8123)
    parser.add_argument("--credits", type=float, default=1240)
    parser.add_argument("--state", help="show a credit state instead: never, out, no_access, cap, offline")
    parser.add_argument("--pace", type=float, default=0, help="seconds each answer takes, to watch a run move")
    parser.add_argument("--away", type=float, default=0, help="seconds without the page that count as away, to watch "
                                                               "background jobs (5 minutes when not given)")
    parser.add_argument("--patients", type=int, default=12, help="patients in the demo cohort, half in each arm")
    parser.add_argument("--held", action="store_true", help="as a licence without Notebook AI: the page as it is "
                                                             "until the feature is released")
    given = parser.parse_args(argv)
    root = Path(given.folder)
    root.mkdir(parents=True, exist_ok=True)
    settings(root)
    from spatialagents.testing import FakeGateway, client

    from plexora import create_app
    from plexora.plugins.scimap.server import assistant, credits, store

    app = create_app()
    with app.app_context():
        existing = store.list_all()
        if existing:
            notebook_id = existing[0]["id"]
        else:
            from plexora.plugins.scimap.tests import demo_cohort

            notebook_id = demo_cohort.notebook(root, patients=given.patients)
    brain = Brain()

    def answer(packet, body):
        # Refused like the real gateway once nothing is left.
        if given.pace:
            import time

            time.sleep(given.pace)
        return brain(packet, body) if gateway.credits > 0 else (402, "insufficient_credits")

    gateway = FakeGateway(answer, credits_micro=int(given.credits * credits.CREDIT_MICRO), markup=2.0)
    gateway.__enter__()
    assistant.set_gateway(lambda: client(gateway))
    if given.away:
        from plexora.plugins.scimap.server import jobs

        jobs.AWAY_S, jobs.TICK_S = given.away, max(2.0, given.away / 4)
        jobs.HIDDEN_S = given.away
    # The demo's licence has Notebook AI (held back from real licences until it is released), unless --held.
    credits.entitled = lambda: not given.held
    if given.state:
        credits.state = lambda *a, **k: {**credits._say(given.state), "credits": 0, "used": 0, "share": 0, "days": []}  # noqa: SLF001
    print(f"http://127.0.0.1:{given.port}/plugins/scimap/notebook/{notebook_id}", flush=True)
    app.run(host="127.0.0.1", port=given.port, threaded=True, use_reloader=False)


if __name__ == "__main__":
    sys.exit(main())
