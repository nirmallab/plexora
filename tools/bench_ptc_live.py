"""Scripted tool calls with a live model: ours (`run_program`) against Claude's (code execution).

    PYTHONPATH=<spatialagents-ptc>/src:<anthropic SDK> <plexora env>/bin/python tools/bench_ptc_live.py \
        --out <folder> --arms hosted local --repeats 1 --max-usd 3

**This spends money** on the account the Anthropic SDK is signed in to. `--max-usd` is shared out over the
runs, and a run stops once it has spent its share (it can pass it by one model call).

Every arm has the same model, system prompt, tool catalogue, data and question, and the tools run on this
machine through the same `AgentRunner._tool`. Only the way to script differs:

  hosted  Claude's code execution tool; the script calls `call_tool_from_code`, and each call comes back here
  local   our `run_program`
  none    neither: tools are called directly

The conversation goes straight to Anthropic, not through the gateway, which refuses the hosted blocks. Every
block, thinking included, is sent back as it came, in every arm.

Answers are graded against the workflow's own script run here without a model (`reference`). The data are
public. Home folder paths are taken out of what is sent.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bench_ptc as offline  # noqa: E402

#: Dollars per million tokens: input, 5-minute cache write, cache read, output (Anthropic's list, 2026-12).
PRICES = {"claude-sonnet-5-5": (2.0, 2.5, 0.10, 10.0), "claude-sonnet-5-6": (2.0, 2.5, 0.10, 10.0),
          "claude-opus-5-6": (4.0, 5.0, 0.20, 20.0)}
#: Beyond 1,550 free hours a month for the organisation. A container is charged 5 minutes at least.
CONTAINER_HOUR, CONTAINER_MINIMUM_S = 0.05, 300
ARMS = ("hosted", "local", "none")
MAX_CALLS, MAX_TOKENS = 60, 8000
CODE = "code_execution_20260120"
FROM_CODE = "call_tool_from_code"

FROM_CODE_TOOL = {
    "name": FROM_CODE, "allowed_callers": [CODE],
    "description": (
        "Run one catalog tool from inside a code execution script. Use a script when one step feeds the next, the "
        "same calls repeat over samples or settings, or a result is large and you need a few numbers of it. Use "
        "call_tool for a single call, or when you must read a result before deciding what to do. load_tool the "
        "tools first. Returns a string: the tool's JSON result, the same object call_tool shows, so "
        "json.loads it. A call that failed returns a string starting with 'Error:'. Print only the numbers and "
        "names you will reason about."),
    "input_schema": {"type": "object", "properties": {
        "name": {"type": "string", "description": "A tool name from the catalog."},
        "arguments": {"type": "object", "description": "The tool's arguments."}}, "required": ["name"]}}


# -- the questions, with one right answer each -------------------------------------------------------

#: The columns with distinct values to count: the tool gives a measurement its range instead.
LABELS = tuple(c for c in offline.SCREENED if c not in ("X_centroid", "Y_centroid", "area"))
LEIDEN = "15 principal components of layer 'log', 15 neighbours"
ASKS = {
    "W1 cluster and name": (
        f"Cluster the cells ({LEIDEN}, Leiden resolution 0.5) and name the clusters. How many clusters are there, and "
        "how many cells has the largest?", '{"clusters": <int>, "largest_cells": <int>}'),
    "W2 composition by stage": (
        "Which cell types (label_fine) change in proportion with diabetes stage (stage)? The image (imageid) is the "
        "unit. How many types have an adjusted p below 0.05, and which type has the smallest adjusted p?",
        '{"significant": <int>, "smallest_p": "<type>"}'),
    "W3 pairs of types by stage": (
        "Run spatial colocalization of label_fine at radii 20 and 50 with 50 permutations. At radius 20, leave out "
        "pairs of a type with itself, take the median log2Ratio over the images of each stage, and keep pairs and "
        "stages with at least 5 images. Which pair and stage has the highest median?",
        '{"typeA": "<type>", "typeB": "<type>", "stage": "<stage>", "median": <3 decimals>}'),
    "W4 spatial RNA": (
        "Normalize the counts, log transform them, cluster (20 principal components of all genes, 15 neighbours, "
        "Leiden resolution 0.5), rank each cluster's marker genes and find the spatially variable genes, both on the "
        "log layer. How many clusters are there, and which gene has the highest Moran's I?",
        '{"clusters": <int>, "gene": "<gene>"}'),
    "W5 choose a resolution": (
        f"Compare Leiden resolutions 0.2, 0.4, 0.6, 0.8, 1.0 and 1.2 ({LEIDEN}). For each, run tl.clusterQuality on "
        "X_pca with one seed and a sample of 3000, and give the number of clusters and the mean of the clusters' "
        "silhouettes.", '{"0.2": [<clusters>, <mean silhouette, 3 decimals>], "0.4": [...], ...}'),
    "W6 screen the columns": (
        "How many distinct values does each of these cell metadata columns have, and which have missing values: "
        + ", ".join(LABELS) + "?", '{"distinct": {"<column>": <int>, ...}, "missing": ["<column>", ...]}'),
}


def expected(name: str, result) -> dict:
    """The right answer, from what the workflow's own script returned."""
    if name.startswith("W1"):
        return {"clusters": len(result), "largest_cells": max(r[1] for r in result)}
    if name.startswith("W2"):
        types = [t for t in result["types"] if t[3] is not None]
        return {"significant": sum(t[3] < 0.05 for t in types), "smallest_p": min(types, key=lambda t: t[3])[0]}
    if name.startswith("W3"):
        pair, stage, median, _ = result[0]
        a, b = pair.split("|")
        return {"typeA": a, "typeB": b, "stage": stage, "median": median}
    if name.startswith("W4"):
        return {"clusters": len(result["markers"]), "gene": result["spatial"][0][0]}
    if name.startswith("W5"):
        return {str(r["resolution"]): [r["clusters"], r["silhouette"]] for r in result}
    return {"distinct": {c: result[c]["n"] for c in LABELS},
            "missing": sorted(c for c in LABELS if result[c]["missing"])}


def same(want, got) -> bool:
    if isinstance(want, dict):
        return isinstance(got, dict) and all(k in got and same(v, got[k]) for k, v in want.items())
    if isinstance(want, list):
        if not isinstance(got, list) or len(got) != len(want):
            return False
        if all(isinstance(v, str) for v in want):
            return sorted(want) == sorted(map(str, got))
        return all(same(a, b) for a, b in zip(want, got))
    if isinstance(want, bool) or isinstance(want, str) or want is None:
        return str(want) == str(got)
    return isinstance(got, (int, float)) and abs(want - got) <= (0.0021 if isinstance(want, float) else 0)


def graded(name: str, want: dict, got) -> bool:
    if name.startswith("W3") and isinstance(got, dict) and {got.get("typeA"), got.get("typeB")} == {
            want["typeA"], want["typeB"]}:
        # A pair is the same pair in either order when its median says so.
        got = {**got, "typeA": want["typeA"], "typeB": want["typeB"]}
    return same(want, got)


def answer_of(text: str):
    found = re.findall(r"ANSWER:\s*`{0,3}(?:json)?\s*(\{.*)", text, flags=re.S)
    if not found:
        return None
    try:
        return json.JSONDecoder().raw_decode(found[-1])[0]
    except ValueError:
        return None


# -- the conversation --------------------------------------------------------------------------------


def cleaned(value):
    """Without this computer's home folder."""
    return json.loads(json.dumps(value).replace(str(Path.home()), "~"))


def plain(block) -> dict:
    return block.model_dump(mode="json", exclude_none=True)


class Live:
    """Stands where the runner's gateway client does and holds the whole conversation with Anthropic itself, so
    that every block goes back as it came. The runner gets the last answer."""

    dev, origin = False, None

    def __init__(self, arm: str, model: str, effort: str, max_usd: float):
        import anthropic

        self.arm, self.model, self.effort, self.max_usd = arm, model, effort, max_usd
        self.client = anthropic.Anthropic(max_retries=4, timeout=600)
        self.runner = None
        self.usage, self.scripts, self.calls, self.stops = [], [], [], []
        self.cost, self.model_s, self.tool_s, self.container = 0.0, 0.0, 0.0, None

    # what the runner's turn asks for
    def messages(self, request, *, idempotency_key, on_delta=None, on_retry=None):
        from spatialagents.wire import ModelResponse, Usage

        system = copy.deepcopy(request.system)
        tools = copy.deepcopy(request.tools)
        history = [{"role": m["role"], "content": copy.deepcopy(m["content"])} for m in request.messages]
        for message in history:
            for block in message["content"] if isinstance(message["content"], list) else ():
                block.pop("cache_control", None)
        if self.arm == "hosted":
            tools += [{"type": CODE, "name": "code_execution"}, FROM_CODE_TOOL]
        text = ""
        for _ in range(MAX_CALLS):
            reply = self.ask(system, tools, history)
            content = [plain(b) for b in reply.content]
            self.stops.append(reply.stop_reason)
            self.note(content)
            history.append({"role": "assistant", "content": content})
            text = "".join(b["text"] for b in content if b["type"] == "text") or text
            uses = [b for b in content if b["type"] == "tool_use"]
            if reply.stop_reason == "pause_turn":
                continue
            if reply.stop_reason != "tool_use" or not uses:
                break
            history.append({"role": "user", "content": [cleaned(self.run(use)) for use in uses]})
            if self.cost >= self.max_usd:
                self.stops.append("budget")
                break
        else:
            self.stops.append("max_calls")
        self.history = history
        return ModelResponse(blocks=[{"type": "text", "text": text or "(no answer)"}], text=text,
                             stop_reason="end_turn", usage=Usage())

    def ask(self, system, tools, history):
        sent = cleaned(marked(history))
        extra = {"container": self.container} if self.container else {}
        began = time.perf_counter()
        reply = self.client.messages.create(model=self.model, max_tokens=MAX_TOKENS, system=cleaned(system),
                                            tools=cleaned(tools), messages=sent,
                                            output_config={"effort": self.effort}, **extra)
        self.model_s += time.perf_counter() - began
        if getattr(reply, "container", None):
            self.container = reply.container.id
        u = reply.usage
        used = {"in": u.input_tokens or 0, "write": u.cache_creation_input_tokens or 0,
                "read": u.cache_read_input_tokens or 0, "out": u.output_tokens or 0}
        self.usage.append(used)
        self.cost += sum(n * p for n, p in zip(used.values(), PRICES[self.model])) / 1e6
        return reply

    def note(self, content):
        """Keep the scripts Claude's tool ran, and whether each worked."""
        for block in content:
            if block["type"] == "server_tool_use":
                self.scripts.append({"id": block["id"], "input": block["input"], "ok": None})
            elif block["type"].endswith("code_execution_tool_result"):
                inner = block["content"]
                ok = "error_code" not in inner and inner.get("return_code", 0) == 0
                for script in self.scripts:
                    if script["id"] == block["tool_use_id"]:
                        script.update(ok=ok, said=str(inner.get("stderr") or inner.get("error_code") or "")[-600:])

    def run(self, use: dict) -> dict:
        by_code = (use.get("caller") or {}).get("type", "direct") != "direct"
        name = "call_tool" if use["name"] == FROM_CODE else use["name"]
        began = time.perf_counter()
        outcome = self.runner._tool({"id": use["id"], "name": name, "input": use["input"]}, lambda event: None)
        took = time.perf_counter() - began
        self.tool_s += took
        inner = use["input"].get("name") if name == "call_tool" else name
        self.calls.append({"tool": inner, "by_code": by_code, "ok": not outcome.is_error, "s": round(took, 2)})
        if name == "run_program":
            said = outcome.result if isinstance(outcome.result, dict) else {}
            self.scripts.append({"id": use["id"], "input": use["input"], "ok": not outcome.is_error,
                                 "said": str(said.get("error") or (outcome.summary if outcome.is_error else ""))[-600:]})
        if not by_code:
            return outcome.block()
        # A script gets the whole result, as `run_program` gives it: never the stub of a large one, never an image.
        if outcome.is_error:
            error = (outcome.result or {}).get("error") if isinstance(outcome.result, dict) else None
            said = "Error: " + str((error or {}).get("message") or outcome.summary)
        else:
            value = outcome.result
            said = value if isinstance(value, str) else json.dumps(self.runner.adapter.backend.serialize(value))
        return {"type": "tool_result", "tool_use_id": use["id"], "content": said}


def marked(history: list) -> list:
    """Cache breakpoints on the newest two user messages the model reads (the system prompt has its own). A
    script's tool results never enter the conversation, so they are not marked."""
    from_code = {b["id"] for m in history if m["role"] == "assistant" for b in m["content"]
                 if b["type"] == "tool_use" and (b.get("caller") or {}).get("type", "direct") != "direct"}
    out, left = list(history), 2
    for i in range(len(out) - 1, -1, -1):
        content = out[i]["content"]
        if out[i]["role"] != "user" or not isinstance(content, list) or not left:
            continue
        if any(b.get("tool_use_id") in from_code for b in content):
            continue
        out[i] = {**out[i], "content": content[:-1] + [{**content[-1], "cache_control": {"type": "ephemeral"}}]}
        left -= 1
    return out


# -- one run -----------------------------------------------------------------------------------------


def reference(name: str, out: Path) -> dict:
    """The right answer, kept beside the runs: the workflow's script, run here."""
    kept = out / f"reference-{name.split()[0]}.json"
    if kept.exists():
        return json.loads(kept.read_text())
    from scimappro.ai._mcp._session import Session
    from spatialagents import program

    session = Session(root=Path(tempfile.mkdtemp(prefix="reference-", dir=out)) / "session")
    backend = offline.make_backend(session, True)

    def call(tool, arguments):
        return {"result": backend.serialize(backend.call(backend.specs[tool], arguments))}
    call("open_dataset", {"path": offline.subsets(out / "data")[offline.WORKFLOWS[name]["data"]]})
    script = program.check(offline.WORKFLOWS[name]["program"])
    ran = program.run(script, call, halted=lambda: False)
    if ran.get("error"):
        raise RuntimeError(f"{name}: the reference failed: {ran['error']}")
    want = expected(name, ran["result"])
    kept.write_text(json.dumps(want))
    return want


def one(name: str, arm: str, repeat: int, out: Path, model: str, effort: str, max_usd: float) -> dict:
    warnings.filterwarnings("ignore")
    import dataclasses

    from scimappro.ai._harness import prefix
    from scimappro.ai._mcp._session import Session
    from spatialagents.conversations import ConversationStore
    from spatialagents.policy import Policy
    from spatialagents.runner import AgentRunner

    want = reference(name, out)
    path = offline.subsets(out / "data")[offline.WORKFLOWS[name]["data"]]
    folder = Path(tempfile.mkdtemp(prefix=f"{name.split()[0]}-{arm}-{repeat}-", dir=out))
    session = Session(root=folder / "session")
    live = Live(arm, model, effort, max_usd)
    # Nobody is there to approve, so nothing asks: the same in every arm.
    runner = AgentRunner.create(ConversationStore(folder / "conversations"), gateway=live,
                                policy=Policy(autonomy="auto"), backend=offline.make_backend(session, True),
                                profile=dataclasses.replace(prefix.profile(), programs=arm == "local"))
    live.runner = runner
    ask, shape = ASKS[name]
    began = time.perf_counter()
    events = list(runner.turn(f"The data are in {path}. {ask}\n\nEnd with one line: ANSWER: {shape}"))
    took = time.perf_counter() - began
    errors = [e for e in events if e["event"] == "error"]
    text = next((e["text"] for e in reversed(events) if e["event"] == "done"), "")
    got = answer_of(text)
    total = {k: sum(u[k] for u in live.usage) for k in ("in", "write", "read", "out")}
    row = {"workflow": name, "arm": arm, "repeat": repeat, "model": model, "effort": effort,
           "requests": len(live.usage), "tokens": total, "input_tokens": total["in"] + total["write"] + total["read"],
           "cost_usd": round(live.cost, 5),
           "container_usd": round(max(CONTAINER_MINIMUM_S, took) / 3600 * CONTAINER_HOUR, 5) if live.container else 0.0,
           "seconds": round(took, 1), "model_s": round(live.model_s, 1), "tool_s": round(live.tool_s, 1),
           "scripts": len(live.scripts), "scripts_failed": sum(s["ok"] is False for s in live.scripts),
           "first_script_ok": live.scripts[0]["ok"] if live.scripts else None,
           "calls": live.calls, "slowest_call_s": max((c["s"] for c in live.calls), default=0),
           "stops": live.stops, "right": graded(name, want, got), "answer": got, "want": want,
           "error": str(errors[0].get("message")) if errors else None}
    (folder / "conversation.json").write_text(json.dumps({"row": row, "usage": live.usage, "scripts": live.scripts,
                                                          "history": getattr(live, "history", [])}, indent=1))
    return row


# -- all of them -------------------------------------------------------------------------------------


def table(rows: list) -> str:
    lines = ["| Workflow | Arm | Right | Requests | Input tokens | Output | Cost | Seconds | Scripts (failed) |",
             "|---|---|---|---|---|---|---|---|---|"]
    for r in sorted(rows, key=lambda r: (r["workflow"], r["arm"], r["repeat"])):
        lines.append(f"| {r['workflow']} | {r['arm']} | {'yes' if r['right'] else 'NO'} | {r['requests']} | "
                     f"{r['input_tokens']:,} | {r['tokens']['out']:,} | ${r['cost_usd']:.3f} | {r['seconds']:.0f} | "
                     f"{r['scripts']} ({r['scripts_failed']}) |")
    for arm in ARMS:
        mine = [r for r in rows if r["arm"] == arm]
        if mine:
            first = [r["first_script_ok"] for r in mine if r["first_script_ok"] is not None]
            lines.append(f"| **All** | **{arm}** | {sum(r['right'] for r in mine)}/{len(mine)} | "
                         f"{sum(r['requests'] for r in mine)} | {sum(r['input_tokens'] for r in mine):,} | "
                         f"{sum(r['tokens']['out'] for r in mine):,} | ${sum(r['cost_usd'] for r in mine):.3f} | "
                         f"{sum(r['seconds'] for r in mine):.0f} | first worked {sum(first)}/{len(first)} |")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--arms", nargs="+", choices=ARMS, default=["hosted", "local"])
    parser.add_argument("--only", nargs="+", help="only these workflows, e.g. W2 W5")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--model", choices=sorted(PRICES), default="claude-sonnet-5-5",
                        help="default: the model the gateway gives Plexora's chat (2026-12-26)")
    parser.add_argument("--effort", default="medium")
    parser.add_argument("--max-usd", type=float, required=True, help="for all the runs together")
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--one", nargs=4, metavar=("WORKFLOW", "ARM", "REPEAT", "USD"), help=argparse.SUPPRESS)
    given = parser.parse_args()
    out = given.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    if given.one:
        name, arm, repeat, usd = given.one
        row = one(name, arm, int(repeat), out, given.model, given.effort, float(usd))
        print("ROW " + json.dumps(row))
        return 0
    names = [n for n in ASKS if not given.only or n.split()[0] in given.only]
    offline.subsets(out / "data")
    for name in names:
        print(name, "expects", json.dumps(reference(name, out)), flush=True)
    runs = [(n, a, r) for r in range(given.repeats) for n in names for a in given.arms]
    share = given.max_usd / len(runs)

    def start(run):
        name, arm, repeat = run
        done = subprocess.run([sys.executable, __file__, "--out", str(out), "--max-usd", str(share), "--model",
                               given.model, "--effort", given.effort, "--one", name, arm, str(repeat), str(share)],
                              capture_output=True, text=True, env=os.environ)
        line = next((x for x in done.stdout.splitlines() if x.startswith("ROW ")), None)
        if line is None:
            print(f"{name} / {arm}: FAILED\n{done.stderr[-1500:]}", flush=True)
            return None
        row = json.loads(line[4:])
        print(f"{name} / {arm}: {'right' if row['right'] else 'WRONG'} ${row['cost_usd']:.3f} "
              f"{row['seconds']:.0f}s {row['error'] or ''}", flush=True)
        return row
    with ThreadPoolExecutor(given.jobs) as pool:
        rows = [r for r in pool.map(start, runs) if r]
    (out / "live.json").write_text(json.dumps(rows, indent=1))
    print("\n" + (table(rows) if rows else "Nothing finished."))
    return 0 if len(rows) == len(runs) else 1


if __name__ == "__main__":
    sys.exit(main())
