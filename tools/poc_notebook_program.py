"""A script the assistant writes, run as steps of a real notebook.

    PYTHONPATH=<plexora-ptc>:<spatialagents-ptc>/src <plexora env>/bin/python tools/poc_notebook_program.py \
        --root <new folder> --table <cells.h5ad or .csv>

Makes a Plexora data root with one table project and one notebook, then lets a
scripted stand-in for the model (no model is called) send one `run_program`
through Plexora's own conversation runner and capability registry. Each call
the script makes is an ordinary notebook step: it shows on the page, and can
be edited, run again and exported. Prints what the model was sent, and what
the notebook holds afterwards.

To look at it: `PLEXORA_DATA_PATH=<root> python -m plexora --port 8899`, then
open the printed address.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import sys
import threading
from pathlib import Path

PROGRAM = """
nb = NOTEBOOK
def step(tool, **params):
    cell = tools.scimap_add_step(notebook_id=nb, tool=tool, params=params)['cell_id']
    job = tools.scimap_run_step(notebook_id=nb, cell_id=cell)
    done = tools.job_wait(job_id=job['job_id'])['job']['result']
    if done['status'] != 'done':
        raise RuntimeError(tool + ': ' + str(done.get('error')))
    return cell, done['summary']

step('pca', components=15, variable=False)
rows = []
for r in (0.2, 0.5, 1.0):
    cell, summary = step('cluster', resolution=r)
    sizes = [g['count'] for g in summary['groups']]
    rows.append({'resolution': r, 'step': cell, 'clusters': len(sizes), 'smallest': min(sizes),
                 'silhouette': (summary.get('stability') or {}).get('silhouette')})
result = rows
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--table", type=Path, required=True)
    args = parser.parse_args()
    if args.root.exists() and any(args.root.iterdir()):
        parser.error(f"{args.root} is not empty")
    args.root.mkdir(parents=True, exist_ok=True)
    os.environ.update(PLEXORA_DATA_PATH=str(args.root), PLEXORA_LIBRARY_PATH="", PLEXORA_TELEMETRY="off",
                      PLEXORA_FEATURES_URL="off", BIOCOGNIA_MARKER_GRAPH=str(args.root / "_markergraph"))
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

    from spatialagents import testing
    from spatialagents.approvals import decide

    from plexora import api
    from plexora.agent import registry
    from plexora.ai.harness import conversations
    from plexora.plugins.scimap.server import notebooks, runner
    from spatialagents.policy import Policy

    registry.discover(["scimap"])   # and core's own, job_wait among them
    project = api.create_table_project(str(args.table), name="demo")["name"]
    notebook = notebooks.create("project", project, "Clustering, by script", workflow_mode="custom")["id"]
    prepare = next(c for c in notebooks.view(notebook)["notebook"]["cells"] if c["tool"] == "prepare")
    job = runner.wait(notebooks.run_cell(notebook, prepare["id"])["job_id"], 300)
    if job["status"] != "done":
        raise SystemExit(f"Prepare failed: {job}")
    before = {c["id"] for c in notebooks.view(notebook)["notebook"]["cells"]}

    code = PROGRAM.replace("NOTEBOOK", repr(notebook))
    said = []

    def brain(packet, body):
        results = testing.tool_results(body)
        if not results:
            return testing.Reply("", [{"name": "load_tool", "input": {
                "names": ["scimap_add_step", "scimap_run_step", "job_wait"]}}])
        said.append(testing.result_text(results[-1]))
        if len(said) == 1:
            return testing.Reply("", [{"name": "run_program", "input": {
                "purpose": "Cluster at three resolutions and compare the cluster counts.", "code": code}}])
        return testing.Reply("Done.")

    store, asked, activity = conversations.ConversationStore(args.root / "conversations"), [], []
    with testing.FakeGateway(brain) as gateway:
        agent = conversations.AgentRunner.create(
            store, gateway=testing.client(gateway), policy=Policy(autonomy="cowork"),
            profile=dataclasses.replace(conversations.PROFILE, programs=True))
        for event in agent.turn("Which clustering resolution splits these cells sensibly?"):
            activity.append(event)
            if event["event"] == "approval_requested":
                asked.append(event)
                threading.Thread(target=decide, args=(store, agent.conversation_id, event["approval_id"],
                                                      True)).start()
        calls = len(gateway.calls)
    steps = [c for c in notebooks.view(notebook)["notebook"]["cells"] if c["id"] not in before]
    print(json.dumps({
        "root": str(args.root), "notebook": notebook, "model_calls": calls, "approvals": len(asked),
        "approval_shows_the_script": bool(asked) and "scimap_run_step" in json.dumps(asked[0]),
        "tool_calls_in_the_script": sum(1 for e in activity if e["event"] == "tool_call" and e.get("program")),
        "sent_to_the_model": said[-1],
        "steps": [{"id": c["id"], "tool": c["tool"], "state": c["state"], "params": c["params"]} for c in steps],
        "errors": [e for e in activity if e["event"] == "error"]}, indent=1, default=str))
    return 0 if steps and all(c["state"] == "done" for c in steps) else 1


if __name__ == "__main__":
    raise SystemExit(main())
