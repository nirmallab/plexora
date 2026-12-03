"""`plexora ai run gating|qc | trace | credits | chat | route-bench`: the harness from the command line."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _credits(micro) -> str:
    micro = int(micro or 0)
    return f"{micro / 10_000:,.1f} credits (${micro / 1_000_000:,.2f})"


def _client(args):
    from plexora.ai.harness.gateway import GatewayClient

    if getattr(args, "dev", False):
        os.environ["BIOCOGNIA_AI_DEV"] = "1"
    return GatewayClient(getattr(args, "gateway", None) or None,
                         dev=True if getattr(args, "dev", False) else None)


def _progress(event: dict) -> None:
    kind = event.get("event")
    if kind == "started":
        print(f"  session {event['session_id']}: {event.get('units')} {event.get('unit_noun') or 'unit'}s",
              file=sys.stderr)
    elif kind == "quoted":
        print(f"  quoted: at most {event.get('quote_credits')} credits", file=sys.stderr)
    elif kind == "context":
        said = event.get("interpretation") or {}
        if said.get("source") == "unprocessed":
            print(f"  your note was passed on unread: {event.get('problem') or said.get('problem')}",
                  file=sys.stderr)
        else:
            ctx = said.get("context") or {}
            print(f"  note read as: {said.get('normalized_text') or ''} "
                  f"({', '.join(str(v) for v in ctx.values() if isinstance(v, str))})", file=sys.stderr)
    elif kind == "retry":
        print(f"  {event.get('packet_id')}: {event.get('code')}, try {int(event.get('attempt') or 0) + 1} "
              f"after {event.get('retry_after') or 'a pause'} s", file=sys.stderr)
    elif kind == "answered":
        mark = "" if event.get("valid") else "  (invalid)"
        print(f"  {event.get('packet_id')} {event.get('kind')} {','.join(event.get('markers') or [])}"
              f"  worker {event.get('worker')}{mark}", file=sys.stderr)
    elif kind == "paused":
        print(f"  paused: {event.get('reason')}", file=sys.stderr)
    elif kind == "waiting_for_user":
        print("  the session is waiting for a person's answer in the viewer", file=sys.stderr)
    elif kind == "expression":
        if event.get("verdict") in ("logged", "raw"):
            print(f"  expression values read as {event['verdict']} by a model: {event.get('why') or ''}",
                  file=sys.stderr)
        else:
            print(f"  expression values unclear to a model too: {event.get('why') or event.get('problem') or ''}",
                  file=sys.stderr)


def _names(value):
    return [m.strip() for m in value.split(",") if m.strip()] if value else None


def _expression(args) -> dict | None:
    """`--matrix` / `--log1p` as the session's `expression` (the user's own
    choice, applied even over a confirmed one), or None when neither is
    given. `--log1p` alone reads X; `--matrix` alone is refused: whether its
    values are logged is the half that matters."""
    matrix = (getattr(args, "matrix", None) or "").strip() or None
    log1p = getattr(args, "log1p", None)
    if matrix is None and log1p is None:
        return None
    if log1p is None:
        raise ValueError("--matrix needs --log1p on|off: on for raw intensities, off for values "
                         "already logged.")
    if matrix is not None and matrix != "X" and not matrix.startswith("layer:"):
        matrix = f"layer:{matrix}"
    return {"features_layer": matrix or "X", "features_log": log1p == "on", "basis": "user",
            "why": "named on the command line"}


def _apply_qc_limits(args) -> None:
    """`--on-limit` / `--max-extensions` are the QC session's defaults too."""
    from plexora.plugins.qc.server.schemas import LIMIT_ENV

    if getattr(args, "gating_on_limit", None):
        os.environ[LIMIT_ENV["on_limit"]] = args.gating_on_limit
    if getattr(args, "gating_max_extensions", None) is not None:
        os.environ[LIMIT_ENV["max_extensions"]] = str(args.gating_max_extensions)


def run_command(args) -> int:
    from plexora.ai.harness.decision import RUNS, GatingOptions, QCOptions, run_many
    from plexora.ai.harness.gateway import GatewayError

    if args.model and not args.dev:
        print("--model is accepted only with --dev.", file=sys.stderr)
        return 2
    target = getattr(args, "run_target", "gating")
    common = dict(project=args.projects[0], mode=args.mode, capability=args.capability, model=args.model,
                  declare_run=args.declare_run, resume_session=args.resume_session)
    if args.units_per_worker:
        common["units_per_worker"] = max(1, args.units_per_worker)
    if target == "qc":
        _apply_qc_limits(args)
        options = QCOptions(channels=_names(getattr(args, "channels", None)), **common,
                            parallel_markers=getattr(args, "parallel_markers", None))
    elif target == "contrast":
        # Auto contrast: always on the markers that match an image channel
        # (contrast_session_start), so no --force; a matrix named here is used.
        start = {}
        try:
            expression = _expression(args)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        if expression:
            start["expression"] = expression
        options = GatingOptions(markers=_names(args.markers), **common, start_options=start,
                                on_setup="fail")
    else:
        # --force: a partial marker/channel match is gated on the markers that
        # match (`gating_session_start`'s `force`); none matching still fails.
        start = {"force": True} if getattr(args, "force", False) else {}
        if getattr(args, "engine", None):
            start["engine"] = args.engine
        try:
            expression = _expression(args)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        if expression:
            start["expression"] = expression
        # Nobody can answer a set-up form here: a column not set, or a matrix
        # neither the values nor --matrix/--log1p settle, fails the run saying so.
        options = GatingOptions(markers=_names(args.markers), **common, start_options=start, on_setup="fail",
                                parallel_markers=getattr(args, "parallel_markers", None))
    try:
        gateway = _client(args)
        if len(args.projects) > 1:
            if args.resume_session:
                print("--resume takes one project.", file=sys.stderr)
                return 2
            summary = run_many(args.projects, options, gateway=gateway, parallel=args.parallel,
                               on_event=_progress, workflow=target)
            ok = not summary["failed"]
        else:
            summary = RUNS[target](options, gateway=gateway, on_event=_progress).run()
            ok = summary["status"] in ("done", "paused", "waiting_for_user")
    except GatewayError as exc:
        print(f"Plexora AI: {exc}", file=sys.stderr)
        return 1
    if args.run_json:
        print(json.dumps(summary, indent=2, default=str))
    else:
        _print_summary(summary)
    return 0 if ok else 1


def _print_summary(summary: dict) -> None:
    if "sessions" in summary:
        print(f"run {summary['run_id']}: {summary['done']} done, {summary['failed']} failed, "
              f"peak {summary['peak_parallel']} in parallel, {_credits(summary['charged_micro'])}")
        for task, s in summary["sessions"].items():
            if s:
                print(f"  {task}: {s['status']}, {s['packets']} packets, {_credits(s['charged_micro'])}")
        return
    print(f"run {summary['run_id']} ({summary['project']}): {summary['status']}"
          + (f" -- {summary['reason']}" if summary.get("reason") else ""))
    print(f"  session {summary['session_id']}: {summary['packets']} packets, {summary['model_calls']} "
          f"model calls, {summary['workers']} workers, {summary['invalid_answers']} invalid answers")
    if summary.get("parallel_markers"):
        print(f"  parallel markers: {summary['parallel_markers']} lanes, at most "
              f"{summary['peak_outstanding']} packets out at once, {summary['reissued']} reissued")
    cache = summary["cache"]
    print(f"  cache: {cache['read_share']:.0%} of input read from cache; verdicts {cache['verdicts']}")
    print(f"  charged: {_credits(summary['charged_micro'])}")
    if summary["status"] == "paused":
        print(f"  resume with: plexora ai run {summary.get('workflow', 'gating')} {summary['project']} "
              f"--resume {summary['session_id']}")


def trace_command(args) -> int:
    from plexora.ai.harness.trace import TraceStore

    store = TraceStore()
    if not args.trace_run:
        rows = store.runs()
        if args.trace_json:
            print(json.dumps(rows, indent=2, default=str))
            return 0
        if not rows:
            print("No harness runs yet.")
        for r in rows:
            print(f"{r['run_id']}  {r['kind']:<12} {r['status']:<16} {r['project'] or '':<20} "
                  f"{r['session_id'] or ''}")
        return 0
    run = store.run(args.trace_run)
    if not run:
        print(f"No run {args.trace_run!r}.", file=sys.stderr)
        return 1
    if args.cache:
        report = store.cache_report(run["run_id"])
        if args.trace_json:
            print(json.dumps(report, indent=2))
        else:
            print(f"{run['run_id']}: {report['calls']} calls over {report['workers']} workers")
            print(f"  cache-read share {report['cache_read_share']:.1%}; verdicts {report['verdicts']}")
            print(f"  prefixes {report['prefixes']} (more than one means the cached prefix changed)")
            print(f"  fresh share {report['fresh_share']:.1%} (input neither read from cache: sent "
                  f"uncached or written to it)")
            print(f"  tokens in {report['input_tokens']:,}, out {report['output_tokens']:,}; "
                  f"{_credits(report['charged_micro'])}; invalid answers {report['invalid_answers']}; "
                  f"retries {report['retries']}")
            print(f"  {report['packets']} packets, {_credits(report['charged_per_packet_micro'])} per packet")
            for task, row in report["by_task"].items():
                print(f"    {task:<34} {row['calls']:>3} calls  {row['packets']:>3} packets  "
                      f"{_credits(row['charged_micro'])}  read {row['cache_read_share']:.0%}")
            tools = report["tool_latency"]
            if tools["calls"]:
                print(f"  harness tool calls: {tools['calls']}, {tools['seconds']:.1f} s in all")
        return 0
    calls = store.calls(run["run_id"])
    out = {**run, "summary": json.loads(run["summary_json"] or "null"), "calls": calls,
           "tasks": store.tasks(run["run_id"])}
    out.pop("summary_json", None)
    if args.trace_json:
        print(json.dumps(out, indent=2, default=str))
        return 0
    print(f"{run['run_id']}  {run['kind']}  {run['status']}  session {run['session_id']}")
    for c in calls:
        tries = int(c.get("attempts") or 1)
        valid = {1: "ok", 0: "INVALID"}.get(c.get("valid"), "-")
        print(f"  w{c['worker']:<3} {c['packet_id'] or '':<8} {c['kind'] or '':<16} {(c.get('task') or '-'):<30} "
              f"{(c.get('model') or '-'):<20} {c['verdict'] or '-':<8} {valid:<7}"
              f"{f' x{tries}' if tries > 1 else '':<4} "
              f"read {c['cache_read'] or 0:>7,} write {c['cache_write'] or 0:>7,} out {c['output_tokens'] or 0:>5,} "
              f"{(c['latency_ms'] or 0) / 1000:>5.1f} s {(c['charged_micro'] or 0) / 10_000:>7.2f} cr")
        if c.get("problem"):
            print(f"        {c['problem']}")
    return 0


def credits_command(args) -> int:
    from biocognia import codes

    from plexora.ai.harness.gateway import GatewayError

    try:
        gateway = _client(args)
        balance = gateway.balance()
        usage = gateway.usage(args.days)
    except GatewayError as exc:
        print(f"Plexora AI: {exc}", file=sys.stderr)
        return 1
    print(f"Organisation {balance.get('org_id') or '-'} ({balance.get('mode')}): "
          f"{_credits(balance.get('available_micro'))} available")
    if balance.get("allowance_micro"):
        print(f"  of which this month's allowance: {_credits(balance['allowance_micro'])}")
    if balance.get("held_micro"):
        print(f"  reserved by running work: {_credits(balance['held_micro'])}")
    product = balance.get("product_cap") if isinstance(balance.get("product_cap"), dict) \
        else balance.get("product")
    for label, cap, code in (("You this month", balance.get("member"), "member_limit_reached"),
                             ("Plexora this month", product, "product_limit_reached")):
        if not isinstance(cap, dict):
            continue
        limit = cap.get("limit")
        used = _credits(cap.get("used"))
        print(f"  {label}: {used} used" + (f" of {_credits(limit)}" if limit is not None else
                                           " (no limit)"))
        if limit is not None and int(cap.get("used") or 0) >= int(limit):
            print(f"    {codes.SENTENCES[code]}")
    if balance.get("action_url"):
        print(f"  {balance.get('action_label') or 'Add credits'}: {balance['action_url']}")
    rows = usage.get("rows") or []
    if rows:
        print(f"Last {usage.get('days')} days:")
        for r in rows:
            print(f"  {r['day']}  {r['feature'] or '-':<10} {r['billing']:<7} {r['calls']:>5} calls  "
                  f"{_credits(r['charged_micro'])}")
    return 0


def route_bench_command(args) -> int:
    from plexora.ai import bench_data
    from plexora.ai.harness import route_bench
    from plexora.ai.harness.gateway import GatewayClient, GatewayError

    scenarios = (list(bench_data.SCENARIOS) if args.synthetic == "all"
                 else [s.strip() for s in args.synthetic.split(",") if s.strip()])
    unknown = [s for s in scenarios if s not in bench_data.SCENARIOS]
    if unknown:
        print(f"Unknown scenario(s): {', '.join(unknown)}.", file=sys.stderr)
        return 2
    token = (os.environ.get("PLEXORA_ADMIN_TOKEN") or "").strip()
    if args.submit and not token:
        print("--submit needs PLEXORA_ADMIN_TOKEN (the AI gateway's admin token).", file=sys.stderr)
        return 2
    try:
        evaluation = route_bench.bench_route(
            args.route, feature=args.feature, capability=args.capability, scenarios=scenarios,
            markers=[m.strip() for m in args.markers.split(",") if m.strip()] if args.markers else None,
            gateway=GatewayClient(args.gateway or None, dev=True), seed=args.seed, grid=args.grid,
            size=args.size, on_event=_progress)
    except (ValueError, GatewayError) as exc:
        print(f"Plexora AI: {exc}", file=sys.stderr)
        return 1
    if args.out:
        with open(args.out, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(evaluation, handle, indent=2, default=str)
    m = evaluation["metrics"]
    if evaluation.get("bench_version", "").startswith("naming"):
        _print_naming(f"{args.route} for {args.feature}", evaluation)
    elif evaluation.get("bench_version", "").startswith("contrast"):
        _print_contrast(f"{args.route} for {args.feature}", evaluation)
    else:
        _print_gating(args, scenarios, m)
    if not args.submit:
        return 0
    try:
        verdict = route_bench.submit(evaluation, admin_token=token, base_url=args.gateway or None)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if verdict.get("passed"):
        print(f"  evaluation {verdict['id']} PASSED: publish with evaluation_id {verdict['id']}")
        return 0
    print(f"  evaluation {verdict.get('id')} did not pass: {'; '.join(verdict.get('misses') or [])}")
    return 1


def _print_naming(title: str, scored: dict) -> None:
    m = scored["metrics"]
    print(f"{title}: {m['right']} of {m['asked']} named right, {m['unnamed']} left unnamed, "
          f"{m['wrong']} named as another marker")
    for row in scored["rows"]:
        if row["verdict"] != "right":
            print(f"  {row['verdict']:8} {row['name']:24} said {row['said']!r}, expected {row['expected']}")
    if m.get("cost_micro_per_image") is not None and "seconds_per_image" in m:
        print(f"  {_credits(m['cost_micro_per_image'])} at cost, {m['seconds_per_image']} s")


def naming_bench_command(args) -> int:
    """`plexora ai naming-bench --packet | --score FILE`: the marker-naming
    bench for a model asked outside the gateway (no credits)."""
    from plexora.ai import naming_bench

    if args.packet:
        print(naming_bench.prompt(naming_bench.packet()))
        return 0
    if not args.score:
        print("Give --packet to print the question, or --score FILE to score an answer.", file=sys.stderr)
        return 2
    text = sys.stdin.read() if args.score == "-" else open(args.score, encoding="utf-8").read()
    # A reply may wrap its JSON in prose or a code fence: the outermost object is the answer.
    start, end = text.find("{"), text.rfind("}")
    scored = naming_bench.score(text[start:end + 1] if start >= 0 < end else text)
    _print_naming("Marker naming", scored)
    return 0 if scored["metrics"]["invalid_answer_rate"] == 0 else 1


def _print_contrast(title: str, scored: dict) -> None:
    m = scored["metrics"]
    print(f"{title}: tiles {m['tile_balanced_accuracy']:.3f} balanced (stained {m['tiles_stained_right']:.0%} "
          f"right, unstained {m['tiles_unstained_right']:.0%} right, {m['tiles']} tiles), "
          f"brightness picks {m['structure_agreement']:.3f}")
    for row in scored["rows"][:20]:
        print(f"  {row['scene']:16} {row['marker']:6} {row['tile']:3} value {row['value']}: "
              f"{'stained' if row['stained'] else 'unstained'}, said "
              f"{'stained' if row['said_stained'] else 'unstained'}")
    if "seconds_per_image" in m:
        print(f"  {_credits(m.get('cost_micro_per_image') or 0)} per scene at cost, {m['seconds_per_image']} s")


def contrast_bench_command(args) -> int:
    """`plexora ai contrast-bench --write DIR | --score DIR`: the contrast-check
    bench for a model asked outside the gateway (no credits)."""
    from plexora.ai import contrast_bench

    if args.write:
        items = contrast_bench.write(args.write)
        print(f"Wrote {len(items)} scenes under {args.write}: answer each <scene>/question.txt "
              "(its pictures beside it) into <scene>/answer.json, then --score.")
        return 0
    if not args.score:
        print("Give --write DIR to write the packets, or --score DIR to score the answers.", file=sys.stderr)
        return 2
    scored = contrast_bench.score_directory(args.score)
    _print_contrast("Contrast check", scored)
    return 0 if scored["metrics"]["invalid_answer_rate"] == 0 else 1


def visual_bench_command(args) -> int:
    """`plexora ai visual-bench --prepare ROOT | --truth ROOT | --start ROOT SCENE |
    --score ROOT --sessions FILE`: the visual-pass bench (synthetic scenes in an
    isolated data root; a model runs the pass over Plexora's MCP tools)."""
    from plexora.agent import AgentSession, registry
    from plexora.ai import visual_bench

    registry.discover(["roi", "qc"])
    if args.prepare:
        for row in visual_bench.prepare(args.prepare):
            print(f"{row['scene']}: project {row['project']}, {row['regions']} painted region(s)")
        return 0
    if args.truth:
        scored = visual_bench.run_truth(args.truth)
    elif args.start:
        root, scene = args.start
        session = AgentSession(table_limit=4)
        try:
            print(visual_bench.start(session, scene))
        finally:
            session.close()
        return 0
    elif args.score and args.sessions:
        scored = visual_bench.score(args.score, json.loads(Path(args.sessions).read_text(encoding="utf-8")))
    else:
        print("Give --prepare ROOT, --truth ROOT, --start ROOT SCENE, or --score ROOT --sessions FILE.",
              file=sys.stderr)
        return 2
    m = scored["metrics"]
    print(f"Visual artifact pass ({visual_bench.VERSION}): recall {m['region_recall']}, precision "
          f"{m['region_precision']}, IoU {m['region_iou']} ({m['regions']} regions, {m['outlines']} "
          f"outlines), unfinished {m['failure_rate']:.0%}")
    for row in scored["rows"]:
        print(f"  {row['scene']:10} matched {row['matched']}/{row['scored']}, outlines {row['outlines']} "
              f"({row['on']} on an artifact) {row['classes']}")
    print(json.dumps(m))
    return 0 if m["failure_rate"] == 0 else 1


def stain_bench_command(args) -> int:
    """`plexora ai stain-bench --write DIR | --pending DIR | --score DIR`: the
    stain-check bench on the owner's labelled images, for a model asked
    outside the gateway (no credits)."""
    from plexora.ai import stain_bench

    if args.write:
        items = stain_bench.write(args.write, stain_bench.load_labels(args.labels))
        print(f"Wrote {len(items)} channels under {args.write}: answer each question.txt (its "
              "picture beside it) into the file --pending names, until --pending prints nothing.")
        return 0
    if args.pending:
        for question, answer in stain_bench.pending(args.pending):
            print(f"{question} {answer}")
        return 0
    if not args.score:
        print("Give --write DIR, --pending DIR or --score DIR.", file=sys.stderr)
        return 2
    scored = stain_bench.score(args.score, stain_bench.load_labels(args.labels))
    m = scored["metrics"]
    print(f"Low quality staining ({stain_bench.VERSION}) on {m['channels']} channels "
          f"({m['failed']} failed, {m['real']} real, {m['weak']} weak; {m['readings']} readings):")
    print(f"  failed recall {m['failed_recall']}, real called failed {m['real_failed_rate']}, "
          f"weak called failed {m['weak_failed_rate']}, invalid answers {m['invalid_answer_rate']:.1%}, "
          f"unsettled {m['failure_rate']:.1%}")
    for row in scored["rows"]:
        print(f"  {row['project']:22} {row['channel']:14} {row['label']:6} -> {row['settled']} "
              f"({' / '.join(row['readings'])})")
    return 0 if m["invalid_answer_rate"] == 0 and m["failure_rate"] == 0 else 1


def _print_gating(args, scenarios, m) -> None:
    print(f"{args.route} for {args.feature}/{args.capability} on {len(scenarios)} image(s):")
    print(f"  code agreement {m['code_agreement']:.3f}, marker F1 {m['marker_f1']:.3f}, "
          f"invalid answers {m['invalid_answer_rate']:.1%}, failures {m['failure_rate']:.1%}, "
          f"cache reads {m['cache_hit_ratio']:.0%}")
    print(f"  {m['model_calls']} calls, {_credits(m['cost_micro_per_image'])} per image at cost, "
          f"{m['seconds_per_image']} s per image")


def chat_command(args, *, read=input, write=print) -> int:
    """`plexora ai chat [--resume ID]`: a conversation with Plexora AI in the
    terminal (spatialagents' loop, `spatialagents.chat.cli`)."""
    import contextlib

    from spatialagents.chat import cli as chat_cli

    from plexora.agent import registry
    from plexora.agent.errors import AgentError
    from plexora.agent.policy import Policy
    from plexora.ai.harness.conversations import ChatService
    from plexora.ai.harness.gateway import GatewayError

    with contextlib.redirect_stdout(sys.stderr):
        registry.discover(None)
    if getattr(args, "model", None) and not getattr(args, "dev", False):
        print("--model is accepted only with --dev.", file=sys.stderr)
        return 2
    options = {"model": args.model} if getattr(args, "model", None) else {}
    service = ChatService(gateway_factory=lambda: _client(args), runner_options=options)
    try:
        if args.resume:
            described = service.describe(args.resume)
            conversation_id = args.resume
        else:
            described = service.start(Policy(), title="terminal")
            conversation_id = described["conversation_id"]
        runner = service.runner(conversation_id)
    except (AgentError, GatewayError) as exc:
        print(f"Plexora AI: {exc}", file=sys.stderr)
        return 1
    write(f"Plexora AI conversation {conversation_id} -- {described.get('disclosure')}")
    write("Type a message; an empty line or 'exit' ends.  Resume later with: "
          f"plexora ai chat --resume {conversation_id}")
    return chat_cli.loop(runner, read=read, write=write, label="plexora")
