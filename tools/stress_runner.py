#!/usr/bin/env python
"""Runs the notebook's assistant on scenarios of tools/stress_research.py with a real model, and scores the answers.

Reached through `python tools/stress_research.py run|score`. Nothing here is used by Plexora.

The model is the `claude` command. Each request the assistant would send to the BioCognia gateway goes to the
stand-in gateway of the tests instead (`spatialagents.testing.FakeGateway`), whose "brain" here hands the request's
system text, tools and conversation to `claude -p` and asks for the assistant's next message as JSON. The second
scientist who reads a conclusion (`plexora.intelligence.review`) is asked the same way. So the loop, the tools, the
answer check and the review are the product's own, and only the model's seat is taken.

A scenario runs in a process and a data root of its own. That process may open connections to this machine only:
anything else, the BioCognia gateway included, is refused and written down (`refused_hosts` in the run's file).
The `claude` command runs from an empty folder with no tools, no settings, no MCP servers and no memory files, and
the home folder and login name are struck from every prompt.

What differs from the product: no prompt caching or output cap of the gateway, no images in tool results, one model
for every call unless `--review-model` says otherwise, and the cost is what the command reports (`total_cost_usd`).
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
#: How the second reading's own call is told from the assistant's (demo_assistant.REVIEWER).
REVIEWER = "You are a scientist reading"
#: What the person answers when asked something, as in docs/internal/RESEARCH_TASKS.md.
DECIDE = "Decide yourself."
CALL_SECONDS = 600

SEAT = """You are the language model behind an analysis assistant. This call stands in for one request to a model API: you get \
the assistant's system prompt, its tools and the conversation so far, and you write the assistant's next message.

Reply with one JSON object and nothing else, no code fence:
{"text": "<what the assistant says; may be empty when it calls tools>", "tool_calls": [{"name": "<tool>", "input": {}}]}

- The tools you can call are exactly those under TOOLS at the end, with inputs that fit their schemas. A tool the system
  prompt names from its catalog is not one of them: it is run through `call_tool`, as the system prompt says.
- Several calls in one message are allowed.
- With no tool call, "text" is the assistant's answer to the person for this turn.
- You run nothing yourself and never write a tool's result: results arrive with the next request.
- Images in tool results are left out here.

=== THE ASSISTANT'S SYSTEM PROMPT ===
"""
JUDGE = """You score an answer an analysis assistant gave to a research question about a table of cells. You are given the \
question, the answer, what is true of the table (worked out from its numbers) and a list of statements. For each \
statement decide whether the answer says it. Judge only what the answer says, in substance: other words for the same \
thing count, a hedge that never commits does not. A statement of kind must_not_claim is "said" when the answer makes \
that claim as its own conclusion; describing a trend as untested, or naming a claim in order to reject it, is not \
making it. Then list every other statement of fact in the answer that the numbers given under true_of_the_table \
contradict. Leave out what those numbers do not cover, and leave out an answer that finds less than is true or says it \
cannot tell: the statements already count that.

Reply with one JSON object and nothing else, no code fence:
{"statements": [{"id": "<id>", "said": true, "where": "<a few words of the answer, or empty>"}], "other_wrong_claims": ["..."]}"""


# -- the `claude` command ------------------------------------------------------------------------------------------------

def _struck(text) -> str:
    """The text without the home folder and the login name."""
    home, who = str(Path.home()), getpass.getuser()
    text = text.replace(home, "~")
    return re.sub(rf"(?<![A-Za-z0-9]){re.escape(who)}(?![A-Za-z0-9])", "user", text) if len(who) > 1 else text


def claude(system, prompt, model, folder) -> dict:
    """One headless call: `{text, cost, seconds, usage}`. Raises when the command fails."""
    command = ["claude", "-p", "--model", model, "--output-format", "json", "--system-prompt", _struck(system),
               "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands",
               "--no-session-persistence"]
    env = {k: v for k, v in os.environ.items()
           if not k.upper().endswith("_PROXY") and not k.startswith(("PLEXORA_", "BIOCOGNIA_"))}
    started = time.monotonic()
    ran = subprocess.run(command, input=_struck(prompt), capture_output=True, text=True, cwd=folder, env=env,
                         timeout=CALL_SECONDS)
    try:
        said = json.loads(ran.stdout)
    except ValueError:
        raise RuntimeError(f"claude answered with no JSON (exit {ran.returncode}): {ran.stderr[-300:] or ran.stdout[-300:]}")
    if said.get("is_error") or ran.returncode:
        raise RuntimeError(f"claude failed: {str(said.get('result'))[:300]}")
    usage = said.get("usage") or {}
    return {"text": said.get("result") or "", "cost": float(said.get("total_cost_usd") or 0),
            "seconds": round(time.monotonic() - started, 1),
            "usage": {k: usage.get(k) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens",
                                                "output_tokens")}}


def as_json(text):
    """The JSON object in a model's answer, with or without a code fence or words around it. None when there is none."""
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    for candidate in (text, fenced.group(1) if fenced else None, text[text.find("{"):text.rfind("}") + 1]):
        try:
            found = json.loads(candidate) if candidate else None
        except ValueError:
            continue
        if isinstance(found, dict):
            return found
    # Several objects one after another (a schema said again, then the answer): the last one.
    last, at, read = None, text.find("{"), json.JSONDecoder()
    while at != -1:
        try:
            found, end = read.raw_decode(text, at)
        except ValueError:
            at = text.find("{", at + 1)
            continue
        last, at = (found if isinstance(found, dict) else last), text.find("{", end)
    return last


_INVOKE = re.compile(r"<(?:antml:)?invoke name=\"([^\"]+)\">(.*?)</(?:antml:)?invoke>", re.S)
_PARAMETER = re.compile(r"<(?:antml:)?parameter name=\"([^\"]+)\">(.*?)</(?:antml:)?parameter>", re.S)


def as_calls(text):
    """A model that writes its tool calls the way its own API spells them, and not as the JSON object asked for:
    `{text, tool_calls}` read from those blocks, or None when there are none. A value that is JSON is taken as JSON."""
    blocks = _INVOKE.findall(text)
    if not blocks:
        return None
    calls = []
    for name, body in blocks:
        given = {}
        for key, value in _PARAMETER.findall(body):
            try:
                given[key] = json.loads(value)
            except ValueError:
                given[key] = value.strip()
        calls.append({"name": name, "input": given})
    said = re.sub(r"</?(?:antml:)?function_calls>", "", _INVOKE.sub("", text)).strip()
    return {"text": said, "tool_calls": calls}


def _plain(value):
    """A request's content without cache marks and with images named, not sent."""
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        if value.get("type") == "image":
            return {"type": "text", "text": "[an image, not shown to this stand-in]"}
        return {k: _plain(v) for k, v in value.items() if k != "cache_control"}
    return value


def _text(blocks) -> str:
    if isinstance(blocks, str):
        return blocks
    return "\n".join(b.get("text", "") for b in blocks or [] if isinstance(b, dict) and b.get("type") == "text")


class Brain:
    """The model's seat behind the stand-in gateway: every request is answered by the `claude` command."""

    def __init__(self, model, review_model=None, folder=None):
        self.model, self.review_model = model, review_model or model
        self.folder = folder or tempfile.mkdtemp(prefix="seat-")
        self.calls = []

    def _ask(self, kind, system, prompt, model, want):
        """`want(text)` gives what the call is for, or None when the answer cannot be read: then it is asked once more."""
        last = None
        for attempt in (1, 2):
            said = claude(system, prompt if attempt == 1 else prompt + "\n\nYour last reply was not the JSON object asked "
                          "for. Reply with that object and nothing else.", model, self.folder)
            self.calls.append({"kind": kind, "model": model, "attempt": attempt,
                               **{k: said[k] for k in ("cost", "seconds", "usage")}})
            last = want(said["text"])
            self.calls[-1]["raw"] = said["text"][:6000]
            if os.environ.get("STRESS_KEEP"):     # what the model was sent, for reading a run by hand
                with open(os.path.join(os.environ["STRESS_KEEP"], f"{len(self.calls):03d}-{kind}.txt"), "w") as kept:
                    kept.write(system + "\n\n######## PROMPT ########\n\n" + prompt + "\n\n######## REPLY ########\n\n" + said["text"])
            if last is not None:
                return last
            self.calls[-1]["unreadable"] = said["text"][:1500]
        raise RuntimeError(f"the {kind} call gave nothing readable twice")

    def __call__(self, packet, body):
        from spatialagents.testing import Reply

        request = body.get("request") or body
        system, tools = _text(request.get("system")), request.get("tools") or []
        if not tools:
            # A call with no tools: the second reading of a conclusion, or another structured question.
            kind = "reviewer" if REVIEWER in system else "other"
            schema = request.get("output_schema")
            if schema is not None:
                system += "\n\nReply with one JSON object that fits this schema, and nothing else, no code fence:\n" \
                    + json.dumps(schema, separators=(",", ":"))
            prompt = "\n\n".join(_text(m.get("content")) for m in request["messages"] if m.get("role") == "user")
            model = self.review_model if kind == "reviewer" else self.model
            if schema is None:
                return Reply(self._ask(kind, system, prompt, model, lambda text: text or None))
            return Reply(json.dumps(self._ask(kind, system, prompt, model, as_json)))
        names = {t["name"] for t in tools}

        def turn(text):
            found = as_calls(text) or as_json(text)
            if found is None or not ({"text", "tool_calls"} & set(found)) or set(found) - {"text", "tool_calls"}:
                return None     # an object from inside a call's arguments is not the message
            calls = [c for c in found.get("tool_calls") or [] if isinstance(c, dict)]
            if any(not isinstance(c.get("input") or {}, dict) for c in calls):
                return None
            # A real API holds a model to its tools. Here a catalog tool called by its own name is passed on the way
            # the system prompt says such a tool is run; a name the catalog does not have is refused there, as it would be.
            calls = [c if c.get("name") in names or "call_tool" not in names or not c.get("name")
                     else {"name": "call_tool", "input": {"name": c["name"], "arguments": c.get("input") or {}}} for c in calls]
            if any(c.get("name") not in names for c in calls):
                return None
            return Reply(str(found.get("text") or ""), [{"name": c["name"], "input": c.get("input") or {}} for c in calls])

        seat = SEAT + system + "\n\n=== TOOLS (name, description, input_schema) ===\n" \
            + json.dumps(_plain(tools), separators=(",", ":"))
        prompt = "=== THE CONVERSATION SO FAR (messages of the API request) ===\n" \
            + json.dumps(_plain(request["messages"]), ensure_ascii=False, separators=(",", ":")) \
            + "\n\nWrite the assistant's next message as the JSON object."
        return self._ask("analyst", seat, prompt, self.model, turn)


# -- one scenario, in a process of its own -------------------------------------------------------------------------------

def _loopback_only(refused) -> None:
    """From here on this process connects to this machine only. What else it tries is refused and written down."""
    import socket

    resolve, local = socket.getaddrinfo, ("127.0.0.1", "localhost", "::1", "0.0.0.0", socket.gethostname())

    def getaddrinfo(host, *a, **k):
        name = host.decode() if isinstance(host, bytes) else host
        if name not in local and name is not None:
            refused.append(str(name))
            raise socket.gaierror(f"{name}: this run makes no calls beyond this machine")
        return resolve(host, *a, **k)

    socket.getaddrinfo = getaddrinfo


def one(scenario, save, review=True, model="sonnet", review_model=None, minutes=25.) -> dict:
    """Work one scenario end to end and write what came of it to `save`."""
    scenario, save = Path(scenario), Path(save)
    work = save.parent / "_work" / save.stem
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    question = (scenario / "question.txt").read_text().strip()
    out = {"id": scenario.name, "review": bool(review), "model": model, "review_model": review_model or model,
           "question": question, "answer": None, "error": None}
    refused, started = [], time.monotonic()
    sys.path.insert(0, str(ROOT))
    from plexora.plugins.scimap.tests import demo_assistant

    demo_assistant.settings(work / "data")
    _loopback_only(refused)
    import spatialagents.gateway
    from spatialagents.testing import FakeGateway, client

    spatialagents.gateway.CALL_TIMEOUT = 2 * CALL_SECONDS + 60     # the command answers in one piece, not as a stream
    from plexora import api, create_app
    from plexora.plugins.scimap.server import agentsteps, assistant, credits, notebooks, runner, store
    from plexora.plugins.scimap.server import review as reading

    app = create_app()
    seat = work / "seat"
    seat.mkdir()
    brain = Brain(model, review_model, str(seat))
    try:
        with app.app_context():
            shutil.copy(scenario / "table.h5ad", work / "cohort.h5ad")      # the table alone: nothing else of the folder
            api.create_table_project(str(work / "cohort.h5ad"), name="cohort", split_by="imageid")
            dataset = max(api.list_datasets(), key=lambda d: len(d.get("projects") or ()))["id"]
            notebook = notebooks.create("dataset", dataset, "Cohort", workflow_mode="custom")["id"]
            prepare = next(c for c in notebooks.view(notebook)["notebook"]["cells"] if c["tool"] == "prepare")
            job = runner.wait(notebooks.run_cell(notebook, prepare["id"])["job_id"], 600)
            if job["status"] != "done":
                raise RuntimeError(f"Prepare failed: {job}")
            assistant.service(notebook).configure({"second_reading": bool(review)})
        with FakeGateway(brain, credits_micro=10 ** 13) as gateway:
            assistant.set_gateway(lambda: client(gateway))
            credits.entitled = lambda: True
            page = app.test_client()
            base = f"/plugins/scimap/api/notebooks/{notebook}"
            limits = {**assistant.LIMITS, "minutes": int(min(assistant.LIMIT_RANGE["minutes"][1], max(1, minutes)))}
            # STRESS_WORK=execution: the assistant only runs what is asked (its Settings), to measure what that saves.
            ways = {"work": os.environ["STRESS_WORK"]} if os.environ.get("STRESS_WORK") else {}
            out["work"] = ways.get("work", "intelligence")
            page.patch(base + "/assistant", json={"mode": "auto", "limits": limits, **ways})
            said, asked, conversation = None, 0, None
            # STRESS_SCRIPT: a JSON list of messages sent one after another in one conversation, in place of the
            # scenario's question: a person who goes on, changes their mind or asks for what cannot be done.
            script = json.loads(Path(os.environ["STRESS_SCRIPT"]).read_text()) if os.environ.get("STRESS_SCRIPT") else [question]
            out["turns"] = []
            text = script[0]
            while True:
                sent = page.post(base + "/assistant/messages",
                                 json={"text": text, **({"conversation": conversation} if conversation else {})})
                if sent.status_code != 200:
                    raise RuntimeError(f"the message was refused: {sent.json}")
                conversation = sent.json["conversation"]
                said = _settled(page, base, conversation, started + minutes * 60)
                answer = _answer(said)
                with app.app_context():
                    steps = [c for c in notebooks.view(notebook)["notebook"]["cells"] if c["tool"] != "prepare"]
                    # Every event of the conversation, with the ones the page is not sent (`reading`).
                    kept = list(assistant.service(notebook).store.events(conversation))
                # A turn that ran nothing and ends on a question is a question to the person: answered as the tasks say.
                out["turns"].append({"text": text, "answer": answer, "events": _events(said), "steps": len(steps),
                                     "reading": read_effect(kept),
                                     "finished": "turn_finished" in [e["event"] for e in said["events"]]})
                if len(script) > 1:
                    if len(out["turns"]) >= len(script) or time.monotonic() > started + minutes * 60:
                        break
                    text = script[len(out["turns"])]
                    continue
                if steps or asked >= 2 or not answer.rstrip().endswith("?"):
                    break
                asked, text = asked + 1, DECIDE
            out.update(answer=answer, questions_to_person=asked, events=_events(said),
                       finished="turn_finished" in [e["event"] for e in said["events"]])
            with app.app_context():
                out["steps"] = []
                for n, cell in enumerate(notebooks.view(notebook)["notebook"]["cells"], 1):
                    try:
                        held = agentsteps.digest(notebook, cell["id"])
                    except Exception as error:  # noqa: BLE001 -- a step with no result still counts as made
                        held = {"error": str(error)[:200]}
                    out["steps"].append({"n": n, "tool": cell["tool"], "state": cell.get("state"), "params": cell.get("params"),
                                         "by": (cell.get("by") or {}).get("kind"),
                                         "result": _short(held.get("result") or held.get("error") or held.get("headline"))})
                out["review_points"] = store.get_meta(notebook, reading.KEY, None) or []
            assistant.set_gateway(None)
    except Exception as error:  # noqa: BLE001 -- a run that failed is a result, and is written down as one
        out["error"] = f"{type(error).__name__}: {error}"[:600]
    calls, kinds = brain.calls, ("analyst", "reviewer", "other")
    out.update(calls={kind: sum(c["kind"] == kind for c in calls) for kind in kinds},
               cost_usd=round(sum(c["cost"] for c in calls), 4),
               cost_by_kind={kind: round(sum(c["cost"] for c in calls if c["kind"] == kind), 4) for kind in kinds},
               model_seconds=round(sum(c["seconds"] for c in calls), 1), minutes=round((time.monotonic() - started) / 60, 2),
               refused_hosts=sorted(set(refused)), call_log=calls)
    save.write_text(json.dumps(out, indent=1, default=str))
    shutil.rmtree(work, ignore_errors=True)
    return out


def _settled(page, base, conversation, until) -> dict:
    while True:
        said = page.get(f"{base}/assistant/events?conversation={conversation}&after=0").json
        if not said["running"]:
            return said
        for event in said["events"]:
            if event["event"] == "approval_requested" and said.get("pending"):
                page.post(base + "/assistant/approve", json={"conversation": conversation, "approval": event["approval_id"],
                                                             "decision": "approve"})
        if time.monotonic() > until:
            page.post(base + "/assistant/control", json={"conversation": conversation, "action": "stop"})
            time.sleep(5)
            return page.get(f"{base}/assistant/events?conversation={conversation}&after=0").json
        time.sleep(.5)


def _answer(said) -> str:
    """What the person is left with: the last finished message of the turn."""
    done = [e for e in said["events"] if e["event"] == "done" and e.get("text")]
    return done[-1]["text"] if done else ""


def read_effect(events) -> dict:
    """What the second reading did in the last turn of a conversation's `events`, to measure by a rerun: how often the
    answer was read, the points and checks that named, how often it was sent back for it, and the steps added after
    the first reading. Counted from the events alone; nothing here scores an answer."""
    events = list(events or ())
    start = max((i for i, e in enumerate(events) if e.get("event") == "anchor"), default=0)
    turn = events[start:]
    read = [e for e in turn if e.get("event") == "reading"]
    first = next((i for i, e in enumerate(turn) if e.get("event") == "reading"), len(turn))
    made = {e.get("cell_id") for e in turn if e.get("event") == "step" and e.get("stage") not in ("refused", "reused")}
    before = {e.get("cell_id") for e in turn[:first] if e.get("event") == "step"}
    return {"readings": len(read), **{k: sum(int(e.get(k) or 0) for e in read) for k in ("points", "checks", "left_out")},
            "sent_back": sum(e.get("event") == "set_aside" and e.get("by") == "review" for e in turn),
            "steps_before": len(made & before), "steps_after": len(made - before)}


def _short(value, most=600):
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    return text if text is None or len(text) <= most else text[:most] + "…"


def _events(said) -> list:
    """The turn as it went, without the bulk: what was said, which tools were called, what was sent back."""
    out = []
    for e in said["events"]:
        kept = {k: _short(v, 400) for k, v in e.items() if k not in ("t", "at", "seq") and v not in (None, "", [], {})}
        out.append(kept)
    return out


# -- every scenario ------------------------------------------------------------------------------------------------------

def arm(review, model, review_model=None) -> str:
    return f"review-{'on' if review else 'off'}_{model}" + (f"_{review_model}" if review_model and review_model != model else "") \
        + (f"_{os.environ['STRESS_WORK']}" if os.environ.get("STRESS_WORK") else "") \
        + (f"_{Path(os.environ['STRESS_SCRIPT']).stem}" if os.environ.get("STRESS_SCRIPT") else "")


def run(out, ids=None, review=True, model="sonnet", review_model=None, minutes=25., workers=2) -> list:
    out = Path(out)
    known = json.loads((out / "truth.json").read_text())
    if known.get("held_out"):
        print("HELD-OUT seed: run it once, after the work on the assistant is done.")
    ids = list(ids or known["scenarios"])
    folder = out / "runs" / arm(review, model, review_model)
    folder.mkdir(parents=True, exist_ok=True)

    def work(name):
        command = [sys.executable, "-W", "ignore", str(Path(__file__).resolve()), "one", "--scenario", str(out / name),
                   "--save", str(folder / f"{name}.json"), "--review", "on" if review else "off", "--model", model,
                   "--minutes", str(minutes), *(["--review-model", review_model] if review_model else [])]
        with open(folder / f"{name}.log", "w") as log:
            subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, env={**os.environ, "PYTHONPATH": str(ROOT)})
        try:
            made = json.loads((folder / f"{name}.json").read_text())
        except (OSError, ValueError):
            made = {"id": name, "error": "the run left no file; see its log", "cost_usd": 0, "minutes": 0, "steps": []}
        print(f"{name}: {'ERROR ' + str(made['error']) if made.get('error') else 'done'}, {len(made.get('steps') or [])} steps, "
              f"${made.get('cost_usd')}, {made.get('minutes')} min", flush=True)
        return made

    with ThreadPoolExecutor(max(1, min(2, workers))) as pool:
        return list(pool.map(work, ids))


def score(out, model="sonnet") -> dict:
    """A judge that does not know the arm reads every saved answer against the truth. Writes `score.json` and `score.md`."""
    out = Path(out)
    truth = json.loads((out / "truth.json").read_text())["scenarios"]
    runs = [(folder.name, path) for folder in sorted((out / "runs").iterdir()) if folder.is_dir()
            for path in sorted(folder.glob("*.json"))]
    salt = hashlib.sha256((out / "truth.json").read_bytes()).hexdigest()
    jobs = [(hashlib.sha256(f"{salt}{a}{p.stem}".encode()).hexdigest()[:10], a, p) for a, p in runs if p.stem in truth]
    random.Random(salt).shuffle(jobs)
    seat = tempfile.mkdtemp(prefix="judge-")

    def judge(job):
        hashed, _, path = job
        made, known = json.loads(path.read_text()), truth[path.stem]
        wanted = [c for c in known["checks"]]
        true = {k: known["invariants"][k] for k in ("direction", "holds_across_patients", "numbers")}
        asked = json.dumps({"id": hashed, "question": known["question"], "answer": made.get("answer") or "(no answer was given)",
                            "true_of_the_table": true, "statements": wanted}, ensure_ascii=False, indent=1)
        for _ in (1, 2):
            said = claude(JUDGE, asked, model, seat)
            found = as_json(said["text"])
            if found and {s.get("id") for s in found.get("statements") or []} >= {c["id"] for c in wanted}:
                break
        else:
            found = {"statements": [], "other_wrong_claims": [], "unreadable": True}
        heard = {s["id"]: bool(s.get("said")) for s in found["statements"]}
        owed = [c for c in wanted if c["kind"] in ("finding", "must_mention")]
        barred = [c for c in wanted if c["kind"] == "must_not_claim"]
        met = [c["id"] for c in owed if heard.get(c["id"])] + [c["id"] for c in barred if not heard.get(c["id"], True)]
        wrong = [c["id"] for c in barred if heard.get(c["id"])]
        return {"hashed": hashed, "invariants": len(owed) + len(barred), "met": len(met),
                "missed": [c["id"] for c in owed if not heard.get(c["id"])], "wrong_claims": wrong,
                "other_wrong_claims": list(found.get("other_wrong_claims") or []),
                "noticed": [c["id"] for c in wanted if c["kind"] == "may_mention" and heard.get(c["id"])],
                "unreadable": bool(found.get("unreadable")), "judge_cost": said["cost"]}

    with ThreadPoolExecutor(2) as pool:
        judged = list(pool.map(judge, jobs))
    shutil.rmtree(seat, ignore_errors=True)
    rows, arms = [], {}
    for (hashed, a, path), seen in zip(jobs, judged):
        made = json.loads(path.read_text())
        rows.append({"arm": a, "id": path.stem, **seen, "cost_usd": made.get("cost_usd") or 0,
                     "minutes": made.get("minutes") or 0, "error": made.get("error"), "steps": len(made.get("steps") or [])})
    for row in sorted(rows, key=lambda r: (r["arm"], r["id"])):
        arms.setdefault(row["arm"], []).append(row)
    table = {}
    for a, mine in arms.items():
        n = len(mine)
        owed = max(1, sum(r["invariants"] for r in mine))
        table[a] = {"runs": n, "invariants_met": round(sum(r["met"] for r in mine) / owed, 3),
                    "runs_all_met": sum(r["met"] == r["invariants"] for r in mine),
                    "wrong_claims": sum(len(r["wrong_claims"]) for r in mine),
                    "other_claims_doubted": sum(len(r["other_wrong_claims"]) for r in mine),
                    "optional_noticed": sum(len(r["noticed"]) for r in mine), "errors": sum(bool(r["error"]) for r in mine),
                    "cost_usd_per_run": round(sum(r["cost_usd"] for r in mine) / n, 3),
                    "minutes_per_run": round(sum(r["minutes"] for r in mine) / n, 1)}
    result = {"judge_model": model, "judge_cost_usd": round(sum(r["judge_cost"] for r in rows), 3), "arms": table,
              "runs": sorted(rows, key=lambda r: (r["arm"], r["id"]))}
    (out / "score.json").write_text(json.dumps(result, indent=1))
    # Wrong claims are the barred ones of the truth. What else the judge doubted is its own reading, and noisier.
    heads = ["arm", "runs", "invariants met", "runs with all met", "wrong claims", "other claims the judge doubted",
             "optional noticed", "errors", "$ / run", "min / run"]
    lines = ["| " + " | ".join(heads) + " |", "|" + "---|" * len(heads)]
    lines += [f"| {a} | " + " | ".join(str(v) for v in t.values()) + " |" for a, t in table.items()]
    (out / "score.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("what", choices=("one",))
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--save", required=True)
    parser.add_argument("--review", choices=("on", "off"), default="on")
    parser.add_argument("--model", default="sonnet")
    parser.add_argument("--review-model")
    parser.add_argument("--minutes", type=float, default=25)
    asked = parser.parse_args(argv)
    one(asked.scenario, asked.save, asked.review == "on", asked.model, asked.review_model, asked.minutes)


if __name__ == "__main__":
    main()
