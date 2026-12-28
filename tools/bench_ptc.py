"""Programmatic tool calling against the chat loop as it is, offline.

    PYTHONPATH=<spatialagents-ptc>/src <plexora env>/bin/python tools/bench_ptc.py --all --out <folder>

Each workflow runs once per arm, on the same data, with the real SCIMAP Pro
functions, the real system prompt, tool catalogue and runner. **No model is
called**: `FakeGateway` stands in, and a script plays the model. So this
measures what a given sequence of calls costs. It says nothing about whether
a model would choose that sequence, or how often its script would fail.

Arms
  single   one tool call per model call: what the recorded sessions did (41 tool calls in 42 model calls)
  batched  the same calls, independent ones sent together: the best the current loop can do
  plan     `plan_workflow` and `run_plan`, then the results read (not every workflow fits a plan)
  program  `run_program`: one script, only its answer returned
  retry    `program` whose first script fails at its last line, and is sent again corrected

What is modelled, and from what
  tokens    the characters of the requests really sent, at `CHARS_PER_TOKEN`
  output    the tool calls' characters, and `TALK_TOKENS` a call for the words and thinking around them
  latency   `LATENCY` seconds a call and an output token
  cost      `PRICE`, dollars per million tokens
Compute seconds are measured. Each constant's source is beside it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import warnings
from pathlib import Path

#: Measured on two recorded conversations' first calls (2026-10-04, 2026-11-01): 31.9k characters read as
#: 9.5k tokens, 49k as 16.4k. Both arms' totals move with it; their ratio hardly does.
CHARS_PER_TOKEN = 3.1
#: The median output of a recorded chat call (46 calls, 2026-11-01), given to every call of every arm.
TALK_TOKENS = 205
#: Least squares over the 16 chat calls of Plexora's local trace (Claude Sonnet 5): seconds a call, a token.
LATENCY = (1.18, 0.00896)
#: The recorded chat route's model, Claude Sonnet 5: input, cache write, cache read, output.
PRICE = {"in": 2.0, "write": 2.5, "read": 0.2, "out": 10.0}

DATA = Path(os.environ.get("BIOCOGNIA_BENCH_DATA",
                           Path.home() / "softwares/biocognia/bench-data/name-clusters"))
os.environ.setdefault("MPLBACKEND", "Agg")
ARMS = ("single", "batched", "plan", "program", "retry")


# -- data --------------------------------------------------------------------------------------------


def subsets(folder: Path) -> dict:
    """Small copies of the public datasets, written once."""
    import anndata as ad
    import numpy as np

    folder.mkdir(parents=True, exist_ok=True)

    def make(source, name, pick):
        path = folder / f"{name}.h5ad"
        if not path.exists():
            data = ad.read_h5ad(DATA / source / f"{source}.h5ad")
            data = data[pick(data)].copy()
            data.layers["raw"] = data.X.copy()
            part = path.with_name(f"{name}.part.h5ad")
            data.write_h5ad(part)
            os.replace(part, path)
        return str(path)

    def some_images(data):
        seen = data.obs[["patient", "imageid"]].astype(str).drop_duplicates()
        return data.obs["imageid"].astype(str).isin(set(seen.groupby("patient").head(8)["imageid"])).values

    def corner(data):
        o = data.obs
        return ((o["imageid"] == "breast_Rep1") & (o["X_centroid"] < 2500) & (o["Y_centroid"] < 2500)).values

    return {
        "cycif": make("lsp11385_cycif_melanoma", "cycif",
                      lambda d: np.sort(np.random.default_rng(0).choice(d.n_obs, 20_000, replace=False))),
        "imc": make("damond2019_pancreas_imc", "imc", some_images),
        "xenium": make("janesick2023_breast_xenium", "xenium", corner)}


# -- workflows ---------------------------------------------------------------------------------------
#
# A workflow is what a scientist asked, the calls that answer it as rounds of independent calls (each round
# needs the one before), the plan steps for the same, and the script for the same. Every arm first opens and
# looks at the data, as the house rules ask.

DS = "ds1"


def run(key, **arguments):
    return "run_function", {"key": key, "dataset": DS, "arguments": arguments}


def read(label, rows=10):
    return "summarize_result", {"dataset": DS, "label": label, "rows": rows}


def snippet(label, code):
    return "run_snippet", {"dataset": DS, "label": label, "code": code,
                           "reason": "searched: aggregate a result table; no function does this"}


RESOLUTIONS = (0.2, 0.4, 0.6, 0.8, 1.0, 1.2)
SCREENED = ("X_centroid", "Y_centroid", "area", "label_source", "label_category", "label_original", "label_fine",
            "label_coarse", "label_cl", "stage", "patient", "imageid")

RF = "def run(key, **a):\n    r = tools.run_function(key=key, dataset='ds1', arguments=a)\n" \
     "    if r.get('status') != 'ok':\n        raise RuntimeError(key + ': ' + str(r.get('error')))\n    return r\n"

NAMES = ("import json\nn = adata.uns['cluster_names']['clusters']\nn = json.loads(n) if isinstance(n, str) else n\n"
         "result = pd.DataFrame([{k: c.get(k) for k in ('cluster', 'nCells', 'name', 'tier')} for c in n])")
PAIRS = ("t = adata.uns['pairs']\nt = t[(t.radius == 20) & (t.typeA != t.typeB)].copy()\n"
         "s = adata.obs[['imageid', 'stage']].astype(str).drop_duplicates().set_index('imageid').stage\n"
         "t['stage'] = t.image.astype(str).map(s)\nt['pair'] = t.typeA.astype(str) + '|' + t.typeB.astype(str)\n"
         "m = t.groupby(['pair', 'stage']).log2Ratio.agg(['median', 'count']).reset_index()\n"
         "result = m[m['count'] >= 5].sort_values(['median', 'pair'], ascending=[False, True]).head(10)")

WORKFLOWS = {
    "W1 cluster and name": {
        "data": "cycif", "ask": "Cluster these cells and tell me what the clusters are.",
        "rounds": [[run("pp.pca", nComps=15, layer="log")], [run("pp.neighbors", nNeighbors=15)],
                   [run("tl.cluster", method="leiden", leidenResolution=0.5, label="leiden")],
                   [run("tl.nameClusters", groupBy="leiden")], [snippet("names_table", NAMES)]],
        "plan": [["pp.pca", dict(nComps=15, layer="log")], ["pp.neighbors", dict(nNeighbors=15)],
                 ["tl.cluster", dict(method="leiden", leidenResolution=0.5, label="leiden")],
                 ["tl.nameClusters", dict(groupBy="leiden")]],
        "after": [[snippet("names_table", NAMES)]],
        "program": RF + "run('pp.pca', nComps=15, layer='log')\nrun('pp.neighbors', nNeighbors=15)\n"
                   "run('tl.cluster', method='leiden', leidenResolution=0.5, label='leiden')\n"
                   "run('tl.nameClusters', groupBy='leiden')\n"
                   "n = tools.read_result(dataset='ds1', label='cluster_names', part='clusters')['rows']\n"
                   "result = [[c['cluster'], c['nCells'], c['name'], c['tier']] for c in n]",
        "same": ["obs:leiden", "uns:cluster_names"]},
    "W2 composition by stage": {
        "data": "imc", "ask": "Which cell types change with diabetes stage?",
        "rounds": [[("summarize_column", {"dataset": DS, "column": "stage"}),
                    ("summarize_column", {"dataset": DS, "column": "patient"})],
                   [run("tl.cohortDesign", groupBy="stage", replicateBy="imageid")],
                   [run("tl.compareGroups", groupBy="stage", what="proportion", values="label_fine",
                        replicateBy="imageid", label="by_stage")], [read("by_stage", 14)]],
        "plan": [["tl.compareGroups", dict(groupBy="stage", what="proportion", values="label_fine",
                                           replicateBy="imageid", label="by_stage")]],
        "after": [[read("by_stage", 14)]],
        "program": RF + "design = {c: tools.summarize_column(dataset='ds1', column=c) for c in ('stage', 'patient')}\n"
                   "run('tl.cohortDesign', groupBy='stage', replicateBy='imageid')\n"
                   "run('tl.compareGroups', groupBy='stage', what='proportion', values='label_fine', "
                   "replicateBy='imageid', label='by_stage')\n"
                   "t = tools.read_result(dataset='ds1', label='by_stage')\n"
                   "result = {'unit': 'image', 'n': [t['rows'][0]['n_' + s] for s in ('Non-diabetic', 'Onset', "
                   "'Long-duration')], 'types': [[r['index'], r['effect'] and round(r['effect'], 2), r['effect_group'], "
                   "r['pval_adj'] and float('%.2g' % r['pval_adj'])] for r in t['rows']]}",
        "same": ["uns:by_stage"]},
    "W3 pairs of types by stage": {
        "data": "imc", "ask": "Which pairs of cell types sit together, and does it differ by stage?",
        "rounds": [[run("sp.spatialColocalization", phenotype="label_fine", radii=[20.0, 50.0], nPerms=50,
                        label="pairs")], [read("pairs")], [snippet("pairs_by_stage", PAIRS)]],
        "plan": [["sp.spatialColocalization", dict(phenotype="label_fine", radii=[20.0, 50.0], nPerms=50,
                                                   label="pairs")]],
        "after": [[read("pairs")], [snippet("pairs_by_stage", PAIRS)]],
        "program": "import statistics\nfrom collections import defaultdict\n" + RF +
                   "run('sp.spatialColocalization', phenotype='label_fine', radii=[20.0, 50.0], nPerms=50, "
                   "label='pairs')\n"
                   "t = tools.read_result(dataset='ds1', label='pairs', where={'radius': 20.0})['rows']\n"
                   "s = {r['imageid']: r['stage'] for r in tools.read_result(dataset='ds1', label='obs', "
                   "columns=['imageid', 'stage'], distinct=True)['rows']}\n"
                   "got = defaultdict(list)\nfor r in t:\n"
                   "    if r['typeA'] != r['typeB'] and r['log2Ratio'] is not None:\n"
                   "        got[(r['typeA'] + '|' + r['typeB'], s[r['image']])].append(r['log2Ratio'])\n"
                   "rows = [[p, g, round(statistics.median(v), 3), len(v)] for (p, g), v in got.items() if len(v) >= 5]\n"
                   "result = sorted(rows, key=lambda r: (-r[2], r[0]))[:10]",
        "same": ["uns:pairs"], "answer": "pairs_by_stage"},
    "W4 spatial RNA": {
        "data": "xenium", "ask": "Cluster this Xenium region, and tell me the marker genes and the spatial genes.",
        "rounds": [[run("pp.normalizeTotal")], [run("pp.transform", layer="normalized", targetLayer="lognorm")],
                   [run("pp.pca", nComps=20, layer="lognorm", useHighlyVariable=False)],
                   [run("pp.neighbors", nNeighbors=15)],
                   [run("tl.cluster", method="leiden", leidenResolution=0.5, label="leiden")],
                   [run("sc.rankFeatures", groupBy="leiden", layer="lognorm"),
                    run("sp.spatiallyVariableFeatures", layer="lognorm")],
                   [read("rankFeatures", 50), read("spatiallyVariableFeatures", 15)],
                   [snippet("top_genes", "t = adata.uns['rankFeatures']\nresult = t.sort_values(['group', 'score'], "
                                         "ascending=[True, False]).groupby('group', observed=True).head(5)"
                                         "[['group', 'feature', 'logFC']]")]],
        "plan": [["pp.normalizeTotal", {}], ["pp.transform", dict(layer="normalized", targetLayer="lognorm")],
                 ["pp.pca", dict(nComps=20, layer="lognorm", useHighlyVariable=False)],
                 ["pp.neighbors", dict(nNeighbors=15)],
                 ["tl.cluster", dict(method="leiden", leidenResolution=0.5, label="leiden")],
                 ["sc.rankFeatures", dict(groupBy="leiden", layer="lognorm")],
                 ["sp.spatiallyVariableFeatures", dict(layer="lognorm")]],
        "after": [[read("spatiallyVariableFeatures", 15),
                   snippet("top_genes", "t = adata.uns['rankFeatures']\nresult = t.sort_values(['group', 'score'], "
                                        "ascending=[True, False]).groupby('group', observed=True).head(5)"
                                        "[['group', 'feature', 'logFC']]")]],
        "program": RF + "run('pp.normalizeTotal')\nrun('pp.transform', layer='normalized', targetLayer='lognorm')\n"
                   "run('pp.pca', nComps=20, layer='lognorm', useHighlyVariable=False)\n"
                   "run('pp.neighbors', nNeighbors=15)\n"
                   "run('tl.cluster', method='leiden', leidenResolution=0.5, label='leiden')\n"
                   "run('sc.rankFeatures', groupBy='leiden', layer='lognorm')\n"
                   "run('sp.spatiallyVariableFeatures', layer='lognorm')\n"
                   "t = tools.read_result(dataset='ds1', label='rankFeatures', columns=['group', 'feature', 'score'])\n"
                   "genes = {}\nfor r in sorted(t['rows'], key=lambda r: -r['score']):\n"
                   "    kept = genes.setdefault(r['group'], [])\n    if len(kept) < 5:\n"
                   "        kept.append(r['feature'])\n"
                   "v = tools.read_result(dataset='ds1', label='spatiallyVariableFeatures', columns=['I'])['rows']\n"
                   "v = sorted(v, key=lambda r: -(r['I'] or 0))[:15]\n"
                   "result = {'markers': genes, 'spatial': [[r['index'], round(r['I'], 2)] for r in v]}",
        "same": ["obs:leiden", "uns:rankFeatures", "uns:spatiallyVariableFeatures"]},
    "W5 choose a resolution": {
        "data": "cycif", "ask": "What clustering resolution should I use?",
        "rounds": [[run("pp.pca", nComps=15, layer="log")], [run("pp.neighbors", nNeighbors=15)],
                   [run("tl.cluster", method="leiden", leidenResolution=r, label=f"r{int(r * 10)}")
                    for r in RESOLUTIONS],
                   [run("tl.clusterQuality", labels=f"r{int(r * 10)}", useRep="X_pca", seeds=1, sampleSize=3000,
                        label=f"q{int(r * 10)}") for r in RESOLUTIONS],
                   [read(f"q{int(r * 10)}") for r in RESOLUTIONS]],
        "plan": [["pp.pca", dict(nComps=15, layer="log")], ["pp.neighbors", dict(nNeighbors=15)]]
                + [["tl.cluster", dict(method="leiden", leidenResolution=r, label=f"r{int(r * 10)}")]
                   for r in RESOLUTIONS]
                + [["tl.clusterQuality", dict(labels=f"r{int(r * 10)}", useRep="X_pca", seeds=1, sampleSize=3000,
                                              label=f"q{int(r * 10)}")] for r in RESOLUTIONS],
        "after": [[read(f"q{int(r * 10)}") for r in RESOLUTIONS]],
        "program": "import statistics\n" + RF +
                   "run('pp.pca', nComps=15, layer='log')\nrun('pp.neighbors', nNeighbors=15)\nresult = []\n"
                   "for r in (0.2, 0.4, 0.6, 0.8, 1.0, 1.2):\n    n = str(int(r * 10))\n"
                   "    run('tl.cluster', method='leiden', leidenResolution=r, label='r' + n)\n"
                   "    run('tl.clusterQuality', labels='r' + n, useRep='X_pca', seeds=1, sampleSize=3000, "
                   "label='q' + n)\n"
                   "    q = tools.read_result(dataset='ds1', label='q' + n)['rows']\n"
                   "    s = [c['silhouette'] for c in q if c.get('silhouette') is not None]\n"
                   "    result.append({'resolution': r, 'clusters': len(q), 'silhouette': round(statistics.mean(s), 3), "
                   "'worst': round(min(s), 3)})",
        "same": [f"obs:r{int(r * 10)}" for r in RESOLUTIONS]},
    "W6 screen the columns": {
        "data": "imc", "ask": "Which columns could group the samples, and is anything missing?",
        "rounds": [[("summarize_column", {"dataset": DS, "column": c}) for c in SCREENED]],
        "program": "result = {}\nfor c in " + repr(SCREENED) + ":\n"
                   "    r = tools.summarize_column(dataset='ds1', column=c, limit=30)\n"
                   "    result[c] = {'kind': r.get('kind'), 'n': r.get('nUnique') or r.get('nCategories'), "
                   "'missing': r.get('nMissing')}",
        "same": []},
}


# -- the parts under test ----------------------------------------------------------------------------


def read_result(session, *, dataset: str, label: str, part: str | None = None, columns: list | None = None,
                where: dict | None = None, distinct: bool = False, max_rows: int = 100_000) -> dict:
    """A stored result's rows, whole, for a script to work on (inside run_program only).

    `summarize_result` is for reading: it stops at 60,000 characters. This returns every row that matches.

    Args:
        dataset: An open dataset id.
        label: The result's label, or `obs` for the cells' metadata.
        part: One table of a result that holds several.
        columns: Keep only these columns.
        where: Keep rows whose columns equal these values.
        distinct: Drop repeated rows.
        max_rows: Refuse a larger answer instead of cutting it.
    """
    import pandas as pd

    table = session.get(dataset).handle
    value = table.obs if label == "obs" else table.uns[label]
    if part:
        value = value[part]
        if isinstance(value, str):
            value = json.loads(value)
    frame = value if isinstance(value, pd.DataFrame) else pd.DataFrame(value)
    if frame.index.name or not isinstance(frame.index, pd.RangeIndex):
        frame = frame.rename_axis("index").reset_index() if label != "obs" else frame.reset_index(drop=True)
    for column, wanted in (where or {}).items():
        frame = frame[frame[column] == wanted]
    if columns:
        frame = frame[[c for c in ("index",) if c in frame] + list(columns)]
    if distinct:
        frame = frame.drop_duplicates()
    if len(frame) > max_rows:
        raise ValueError(f"{len(frame)} rows match; at most {max_rows}. Narrow it with where or columns.")
    return {"nRows": len(frame), "rows": json.loads(frame.to_json(orient="records", double_precision=15))}


def make_backend(session, scripts: bool):
    from scimappro.ai._harness.backend import ScimapBackend
    from spatialagents.backend import ToolSpec, ok

    backend = ScimapBackend(session)
    if scripts:
        backend.specs["read_result"] = ToolSpec("read_result", read_result)
        call, result = backend.call, backend.result
        backend.call = lambda spec, args: (read_result(session, **args) if spec.name == "read_result"
                                           else call(spec, args))
        backend.result = lambda spec, args, value: (ok(value) if spec.name == "read_result"
                                                    else result(spec, args, value))
        clean = backend.serialize
        # `read_result` is JSON already, and its rows must not meet the reading cap.
        backend.serialize = lambda v: v if isinstance(v, dict) and set(v) == {"nRows", "rows"} else clean(v)
    return backend


#: Why the script playing the model gave up, if it did: the arm then fails.
brain_failed: list = []


def scripted(steps):
    """A FakeGateway brain from a generator: it yields the calls of one model
    call and is sent their results, parsed."""
    from spatialagents.testing import Reply, result_text, tool_results

    started = False
    brain_failed.clear()

    def parse(text):
        try:
            return json.loads(text)
        except ValueError:
            return text

    def brain(packet, body):
        nonlocal started
        try:
            if started:
                calls = steps.send([parse(result_text(r)) for r in tool_results(body)])
            else:
                started, calls = True, next(steps)
        except StopIteration:
            return Reply("The answer, in a few sentences. " * 12)
        except Exception as exc:                              # noqa: BLE001 -- raised here it would only end a request
            brain_failed.append(f"{type(exc).__name__}: {exc}")
            return Reply("Stopped.")
        return Reply("", calls)
    return brain


def play(arm: str, work: dict, path: str):
    """The calls of one arm, a round at a time (see `scripted`)."""
    def catalog(name, arguments):
        return {"name": "call_tool", "input": {"name": name, "arguments": arguments}}

    def send(calls):
        if arm == "single":
            answers = []
            for call in calls:
                answers += yield [call]
            return answers
        return (yield calls)

    script = arm in ("program", "retry")
    names = {"open_dataset", "inspect_dataset"} | {n for r in (work["after"] if arm == "plan" else work["rounds"])
                                                   for n, _ in r}
    if arm == "plan":
        names |= {"plan_workflow", "run_plan", "answer_decision"}
    if script:
        names = {"open_dataset", "inspect_dataset"} | {n for n in ("run_function", "read_result", "summarize_column")
                                                       if f"tools.{n}(" in work["program"]}
    yield from send([{"name": "load_tool", "input": {"names": sorted(names)}}])
    yield from send([catalog("open_dataset", {"path": path})])
    yield from send([catalog("inspect_dataset", {"dataset": DS})])
    if script:
        def program(code):
            return {"name": "run_program", "input": {"purpose": work["ask"], "code": code}}
        if arm == "retry":
            yield from send([program(work["program"] + "\nresult = result['no such key'] if result else [][0]")])
        said = (yield from send([program(work["program"])]))[0]
        if not isinstance(said, dict) or "result" not in said:
            raise RuntimeError(f"the script failed: {str(said)[:800]}")
        return
    if arm == "plan":
        plan = (yield from send([catalog("plan_workflow", {
            "goal": work["ask"], "dataset": DS,
            "steps": [{"function": f, "arguments": a} for f, a in work["plan"]]})]))[0]
        for _ in range(30):
            state = (yield from send([catalog("run_plan", {"plan_id": plan["id"], "confirm": True})]))[0]
            status = state.get("status") if isinstance(state, dict) else state
            if status == "done":
                break
            if isinstance(state, dict) and state.get("offloaded"):
                # The plan outgrew the conversation, so its questions are read back from where it was put.
                part = (yield from send([{"name": "read_artifact", "input": {
                    "artifact_id": state["artifact_id"], "path": "decisions",
                    "fields": ["id", "state", "options"]}}]))[0]
                found = part.get("value", part.get("items")) if isinstance(part, dict) else part
                if (state.get("outline") or {}).get("status") == "done":
                    break
                state = {"decisions": found}
            waiting = [d for d in state.get("decisions") or [] if d.get("state") == "open"]
            if not waiting:
                raise RuntimeError(f"the plan stopped: {str(state)[:1500]}")
            yield from send([catalog("answer_decision", {
                "plan_id": plan["id"], "decision_id": d["id"],
                "answer": next((o.get("id", o) if isinstance(o, dict) else o for o in d.get("options") or []),
                               "continue")}) for d in waiting])
        rounds = work["after"]
    else:
        rounds = work["rounds"]
    for calls in rounds:
        for answer in (yield from send([catalog(n, a) for n, a in calls])):
            bad = not isinstance(answer, dict) or answer.get("status") == "error" or "error" in answer
            if bad and not (isinstance(answer, dict) and answer.get("error") is None):
                raise RuntimeError(f"a call failed: {str(answer)[:800]}")


def digest(session, keys) -> dict:
    """What an arm left in the data, as a hash a result: the arms must agree."""
    import pandas as pd

    data, out = session.get(DS).handle, {}
    for key in keys:
        where, label = key.split(":")
        value = data.obs[label].astype(str) if where == "obs" else data.uns[label]
        if isinstance(value, pd.DataFrame):
            text = value.round(9).to_csv()
        elif isinstance(value, pd.Series):
            text = value.to_csv(index=False)
        else:
            text = json.dumps({k: v for k, v in value.items() if k != "_params"}, sort_keys=True, default=str)
        out[key] = hashlib.sha256(text.encode()).hexdigest()[:12]
    return out


def one(name: str, arm: str, out: Path) -> dict:
    warnings.filterwarnings("ignore")
    from scimappro.ai._harness import prefix
    from scimappro.ai._mcp._session import Session
    import dataclasses

    from spatialagents import testing
    from spatialagents.approvals import decide
    from spatialagents.conversations import ConversationStore
    from spatialagents.policy import Policy
    from spatialagents.runner import AgentRunner

    testing.CHARS_PER_TOKEN = CHARS_PER_TOKEN
    work, path = WORKFLOWS[name], subsets(out / "data")[WORKFLOWS[name]["data"]]
    folder = Path(tempfile.mkdtemp(prefix="run-", dir=out))
    session = Session(root=folder / "session")
    script = arm in ("program", "retry")
    backend = make_backend(session, script)
    spent, events = {}, []
    invoke = backend.invoke

    def timed(tool, arguments, **options):
        began = time.perf_counter()
        try:
            return invoke(tool, arguments, **options)
        finally:
            what = arguments.get("key") or tool
            spent[what] = spent.get(what, 0.0) + time.perf_counter() - began
    backend.invoke = timed
    profile = dataclasses.replace(prefix.profile(), programs=script)
    store = ConversationStore(folder / "conversations")
    with testing.FakeGateway(scripted(play(arm, work, path)), credits_micro=10 ** 12) as gateway:
        runner = AgentRunner.create(store, gateway=testing.client(gateway),
                                    policy=Policy(autonomy="cowork"), backend=backend, profile=profile, poll_s=0.005)
        for event in runner.turn(work["ask"]):
            events.append(event)
            if event["event"] == "approval_requested":
                # The person says yes. Waiting for them is counted in no arm.
                threading.Thread(target=decide, args=(store, runner.conversation_id, event["approval_id"],
                                                      True)).start()
        calls = list(gateway.calls)
    errors = [e for e in events if e["event"] == "error"]
    if errors or not any(e["event"] == "done" for e in events):
        raise RuntimeError(f"{name} / {arm}: {errors or 'did not finish'}")
    if brain_failed:
        raise RuntimeError(f"{name} / {arm}: {brain_failed[0]}")
    failed = [e for e in events if e["event"] == "tool_result" and not e["ok"]]
    if len(failed) != (1 if arm == "retry" else 0):
        raise RuntimeError(f"{name} / {arm}: {[(e['tool'], e['summary']) for e in failed]}")
    usage = [c["usage"] for c in calls]
    total = {k: sum(u[k] for u in usage) for k in ("input_uncached", "cache_read", "cache_write_5m", "output_tokens")}
    total["output_tokens"] += TALK_TOKENS * len(calls)
    results = [b for b in calls[-1]["body"]["request"]["messages"] if b["role"] == "user"]
    log = Path(session.journal)
    journal = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    answer = None
    if work.get("answer"):
        if script:
            text = testing.result_text(testing.tool_results(calls[-1]["body"])[0])
            answer = [[r[0], r[1], r[2]] for r in json.loads(text)["result"]]
        else:
            t = session.get(DS).handle.uns[work["answer"]]
            answer = [[a, b, round(float(m), 3)] for a, b, m in zip(t["pair"], t["stage"], t["median"])]
    row = {
        "workflow": name, "arm": arm, "model_calls": len(calls),
        "tool_calls": sum(1 for e in events if e["event"] == "tool_call" and e["tool"] != "run_program"),
        "input_tokens": total["input_uncached"] + total["cache_read"] + total["cache_write_5m"],
        "cache_read": total["cache_read"], "cache_write": total["cache_write_5m"],
        "output_tokens": total["output_tokens"],
        "first_call_tokens": sum(usage[0][k] for k in ("input_uncached", "cache_read", "cache_write_5m")),
        "result_chars": sum(len(testing.result_text(b)) for m in results if isinstance(m["content"], list)
                            for b in m["content"] if b.get("type") == "tool_result"),
        "compute_s": round(sum(spent.values()), 2),
        "model_s": round(LATENCY[0] * len(calls) + LATENCY[1] * total["output_tokens"], 1),
        "cost_usd": round((total["input_uncached"] * PRICE["in"] + total["cache_write_5m"] * PRICE["write"]
                           + total["cache_read"] * PRICE["read"] + total["output_tokens"] * PRICE["out"]) / 1e6, 5),
        "journaled": sorted(e["function"] for e in journal if e.get("function") and e.get("status") == "ok"),
        "digest": digest(session, work["same"]), "answer": answer,
        "approvals": sum(1 for e in events if e["event"] == "approval_requested"),
        "compactions": sum(1 for e in events if e["event"] == "compacted")}
    session.releaseAll() if hasattr(session, "releaseAll") else None
    return row


# -- all of them -------------------------------------------------------------------------------------


def check(rows: list) -> list:
    """What must hold for the comparison to be one, and does not."""
    problems = []
    for name, work in WORKFLOWS.items():
        mine = [r for r in rows if r["workflow"] == name]
        for field in ("digest", "answer"):
            seen = {json.dumps(r[field], sort_keys=True) for r in mine}
            if len(seen) > 1:
                problems.append(f"{name}: {field} differs: " + "; ".join(f"{r['arm']}={r[field]}" for r in mine))
        wanted = {a["key"] for r in work["rounds"] for n, a in r if n == "run_function"}
        for r in mine:
            missing = wanted - set(r["journaled"]) - ({"tl.cohortDesign"} if r["arm"] == "plan" else set())
            if missing:
                problems.append(f"{name} / {r['arm']}: not journaled: {sorted(missing)}")
    return problems


def table(rows: list) -> str:
    out = ["| Workflow | Arm | Model calls | Input tokens | Output tokens | Result chars seen | Model s | "
           "Compute s | Cost |", "|---|---|--:|--:|--:|--:|--:|--:|--:|"]
    for r in rows:
        out.append(f"| {r['workflow']} | {r['arm']} | {r['model_calls']} | {r['input_tokens']:,} | "
                   f"{r['output_tokens']:,} | {r['result_chars']:,} | {r['model_s']:.0f} | {r['compute_s']:.1f} | "
                   f"${r['cost_usd']:.4f} |")
    return "\n".join(out)


#: Tokens of conversation already in the context when the question is asked: a new one, the recorded mean
#: input of a chat call (35,957), and a long session.
HISTORY = (0, 36_000, 100_000)


def later(rows: list) -> str:
    """The same questions asked later in a conversation: every model call reads the history from cache."""
    out = ["| Workflow | Arm | " + " | ".join(f"after {h:,} tokens" for h in HISTORY) + " |",
           "|---|---|" + "--:|" * len(HISTORY)]
    for r in rows:
        costs = [r["cost_usd"] + h * r["model_calls"] * PRICE["read"] / 1e6 for h in HISTORY]
        out.append(f"| {r['workflow']} | {r['arm']} | " + " | ".join(f"${c:.4f}" for c in costs) + " |")
    return "\n".join(out)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--one", nargs=2, metavar=("WORKFLOW", "ARM"))
    parser.add_argument("--only", help="only workflows whose name starts so")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=400, help="seconds one arm may take")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if args.one:
        print("ROW " + json.dumps(one(args.one[0], args.one[1], args.out)))
        return 0
    subsets(args.out / "data")
    todo = [(n, a) for n, w in WORKFLOWS.items() for a in ARMS
            if (a != "plan" or "plan" in w) and (not args.only or n.startswith(args.only))]
    env = {**os.environ, "NUMBA_NUM_THREADS": "2", "OMP_NUM_THREADS": "2", "MPLBACKEND": "Agg"}
    from concurrent.futures import ThreadPoolExecutor

    def child(pair):
        try:
            done = subprocess.run([sys.executable, __file__, "--out", str(args.out), "--one", *pair], env=env,
                                  capture_output=True, text=True, timeout=args.timeout)
        except subprocess.TimeoutExpired as late:
            return {"failed": pair, "why": f"over {args.timeout} s: {str(late.stderr)[-800:]}"}
        line = next((x for x in done.stdout.splitlines() if x.startswith("ROW ")), None)
        return json.loads(line[4:]) if line else {"failed": pair, "why": (done.stderr or done.stdout)[-1500:]}

    with ThreadPoolExecutor(args.jobs) as pool:
        rows = list(pool.map(child, todo))
    for bad in [r for r in rows if "failed" in r]:
        print("FAILED", bad["failed"], bad["why"], "\n")
    good = [r for r in rows if "failed" not in r]
    (args.out / "results.json").write_text(json.dumps(good, indent=1))
    print(table(good) + "\n\n" + later(good))
    problems = check(good)
    print("\n".join(["", "PROBLEMS:"] + problems) if problems else "\nEvery arm left the same results.")
    return 1 if problems or len(good) != len(rows) else 0


if __name__ == "__main__":
    raise SystemExit(main())
