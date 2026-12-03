"""Phase 1 of GATING_ENGINE_V6_PLAN.md: the panel screen (autogate/screen.py) offline, scored.

Two modes, neither changes anything:

    python tools/bench_gates/panel_screen.py session <session_id> [--which final,base,gmm]
        [--verdicts verdicts.json]
    python tools/bench_gates/panel_screen.py truth <project> <truth.json> [--key KEY] [--shift 0.5]

`session` screens a finished gating session's gates (written, scored start, Auto gate) and, with
`--verdicts` ({marker: "right" | "low" | "high" | "failed"} about the written gates), scores the list.

`truth` takes a person's gates as right: it screens them (every flag is a false alarm), then moves one
marker at a time `--shift` down and up, the others left at the person's, and asks whether the screen names
that marker and which way. Prints the counts the plan's bars read.

Run with the plexora env's python from the repo root (or PYTHONPATH set to it)."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time

SESSIONS = pathlib.Path.home() / "AppData" / "Local" / "plexora" / ".agent" / "sessions" / "gating"


def _data(project):
    from plexora.agent import AgentSession, registry

    registry.discover(["gating", "qc"])
    return AgentSession().data(project)


def _print(result, verdicts=None, title=""):
    print(f"\n== {title}: {len(result['ranked'])} suspects of {len(result['markers'])} "
          f"(references left out: {', '.join(result['excluded_references']) or 'none'})")
    for m in result["ranked"]:
        r = result["markers"][m]
        said = f"  [person: {verdicts[m]}]" if verdicts and m in verdicts else ""
        print(f"  {m:12s} {r['direction']:7s} score {r['score']:.2f}  pos {100 * r['fraction']:5.1f}%{said}")
        for e in r["evidence"][:4]:
            extra = {k: v for k, v in e.items() if k not in ("kind", "direction", "strength", "partner")}
            print(f"      {e['kind']:10s} {e['direction']:6s} {e['strength']:.2f} {e.get('partner', ''):10s} {extra}")
    if verdicts:
        for m, said in verdicts.items():
            if m not in result["ranked"] and m in result["markers"]:
                r = result["markers"][m]
                print(f"  {m:12s} (not flagged, score {r['score']:.2f}, sums {r['sums']})  [person: {said}]")


def _score(result, verdicts):
    hits = {"wrong": 0, "flagged_wrong": 0, "direction_right": 0, "right": 0, "flagged_right": 0}
    for m, said in verdicts.items():
        if m not in result["markers"]:
            continue
        d = result["markers"][m]["direction"]
        if said == "right":
            hits["right"] += 1
            hits["flagged_right"] += int(d is not None)
        else:
            hits["wrong"] += 1
            if d is not None:
                hits["flagged_wrong"] += 1
                hits["direction_right"] += int(d == said or (said == "failed" and d == "failed"))
    return hits


def run_session(args):
    from plexora.plugins.gating.server.autogate import biology, context, screen

    record = json.loads((SESSIONS / args.session / "session.json").read_text(encoding="utf-8"))
    units = list(record["units"].values())
    projects = sorted({u["project"] for u in units})
    verdicts = json.loads(pathlib.Path(args.verdicts).read_text(encoding="utf-8")) if args.verdicts else None
    for project in projects:
        ds = _data(project)
        panel = biology.overlay(context.for_project(ds), record.get("biology"))
        mine = [u for u in units if u["project"] == project]
        for which in args.which.split(","):
            t0 = time.time()
            result = screen.screen(ds, panel, screen.gates_of(mine, which),
                                   backgrounds=screen.backgrounds_of(mine))
            _print(result, verdicts, f"{project} at the {which} gates ({time.time() - t0:.0f} s)")
            if verdicts:
                print("  score:", _score(result, verdicts))


def run_truth(args):
    from plexora.plugins.gating.server.autogate import context, screen

    truth = json.loads(pathlib.Path(args.truth).read_text(encoding="utf-8"))[args.key or args.project]
    ds = _data(args.project)
    markers = set(ds.table.markers)
    gates = {m: {"low": float(g), "high": None} for m, g in truth.items() if m in markers}
    missing = sorted(set(truth) - markers)
    if missing:
        print("not in the table:", missing)
    import numpy as np

    from plexora.plugins.gating.server.autogate import cells as cellmod

    top = max(float(np.nanpercentile(cellmod.values(ds, m), 99)) for m in list(gates)[:5])
    # A person's gates kept in log units over a raw table are already in the fit space (`screen._Panel`).
    gates_in = "fit" if top > 30 and max(g["low"] for g in gates.values()) < 20 else "table"
    print(f"  table p99 {top:.0f}, gates up to {max(g['low'] for g in gates.values()):.2f}: gates in {gates_in} units")
    panel = context.for_project(ds)
    backgrounds = {m: screen.background_of(ds, m) for m in gates}
    t0 = time.time()
    P = screen._Panel(ds, gates, gates_in)
    for m in list(gates)[:3]:
        print(f"  {m}: gate {gates[m]['low']}, positive {100 * P.fraction[m]:.1f}%")
    at_truth = screen.screen(ds, panel, gates, backgrounds=backgrounds, prepared=P)
    _print(at_truth, None, f"{args.project} at the person's gates ({time.time() - t0:.0f} s)")
    print(f"  false alarms at the person's gates: {len(at_truth['ranked'])} of {len(gates)}")
    exclude = set(at_truth["excluded_references"])
    rows = []
    for m in sorted(gates):
        for sign, want in ((-1, "low"), (1, "high")):
            moved = dict(gates)
            moved[m] = {"low": gates[m]["low"] + sign * args.shift, "high": None}
            Pm = screen._Panel(ds, {m: moved[m]}, gates_in)
            # every other marker's arrays are the person's: share them
            for name in ("values", "finite", "pos", "clear", "fraction", "gates", "cols"):
                getattr(Pm, name).update({k: v for k, v in getattr(P, name).items() if k != m})
            r = screen.screen(ds, panel, moved, backgrounds=backgrounds, markers=[m],
                              exclude=exclude - {m}, prepared=Pm)["markers"][m]
            rows.append((m, want, r["direction"], r["score"]))
    n = len(rows)
    flagged = [r for r in rows if r[2] is not None]
    right = [r for r in flagged if r[2] == r[1]]
    print(f"\n  moved by {args.shift}: flagged {len(flagged)} of {n}; direction right {len(right)} of {len(flagged)}")
    for want in ("low", "high"):
        sub = [r for r in rows if r[1] == want]
        print(f"    moved {'down' if want == 'low' else 'up'}: flagged {sum(r[2] is not None for r in sub)} of "
              f"{len(sub)}, right way {sum(r[2] == want for r in sub)}")
    print("  per marker (down, up):")
    by = {}
    for m, want, d, s in rows:
        by.setdefault(m, {})[want] = f"{d or '-'}:{s:.2f}"
    for m in sorted(by):
        print(f"    {m:10s} down -> {by[m]['low']:14s} up -> {by[m]['high']}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="mode", required=True)
    s = sub.add_parser("session")
    s.add_argument("session")
    s.add_argument("--which", default="final,base")
    s.add_argument("--verdicts")
    t = sub.add_parser("truth")
    t.add_argument("project")
    t.add_argument("truth")
    t.add_argument("--key")
    t.add_argument("--shift", type=float, default=0.5)
    ap.add_argument("--no-isolate", action="store_true",
                    help="read exclusive partners' cells next to marker-only cells too (screen.PARAMS['isolate'])")
    args = ap.parse_args(argv)
    if args.no_isolate:
        from plexora.plugins.gating.server.autogate import screen

        screen.PARAMS["isolate"] = False
    (run_session if args.mode == "session" else run_truth)(args)


if __name__ == "__main__":
    sys.exit(main())
