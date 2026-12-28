"""`plexora telemetry status|standard|anonymous|off|pause|resume|reset|preview|send|class|sample`."""

from __future__ import annotations

import argparse
import datetime as _dt
import json

ACTIONS = ("status", "on", "standard", "anonymous", "diagnostics", "off", "pause", "resume",
           "reset", "preview", "send", "class", "sample")


def build_parser():
    parser = argparse.ArgumentParser(
        prog="plexora telemetry",
        description="Show or change what usage data Plexora sends. File, project and sample "
                    "names, images, tables and gene names are never sent.")
    parser.add_argument("action", nargs="?", default="status", choices=ACTIONS,
                        help="status (default); standard, anonymous (also `on`), diagnostics "
                             "or off; pause [DAYS] and resume; reset (new install id); preview "
                             "(print the next upload); send (upload now); class "
                             "internal|customer (mark this machine as BioCognia's own); sample "
                             "(print a synthetic batch)")
    parser.add_argument("value", nargs="?", help="With `pause`: days. With `class`: internal or "
                                                 "customer.")
    parser.add_argument("--json", action="store_true", help="Print JSON.")
    parser.add_argument("--fixture", action="store_true",
                        help="With `sample`: write backend/test/fixtures/sample-batch.json.")
    return parser


def _when(value):
    if not value:
        return "never"
    try:
        return _dt.datetime.fromtimestamp(float(value)).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return "unknown"


_SOURCES = {
    "testing": "the test suite pins it off",
    "do_not_track": "DO_NOT_TRACK is set",
    "env": "PLEXORA_TELEMETRY is set",
    "server": "the telemetry service has paused this version",
    "ceiling": "the telemetry service caps this version",
    "settings": "your setting",
    "default": "the default",
    "notice": "the default until the usage notice in Plexora is answered",
    "policy": "this machine's administrator sets it",
    "paused": "you paused it; `plexora telemetry resume` turns it back on",
    "organization": "your organisation limits it",
    "account": "your BioCognia account limits it",
}


def _print_status(status, log):
    log(f"Telemetry: {status['mode']} ({_SOURCES.get(status['source'], status['source'])})")
    if status.get("install_id"):
        log(f"Install id: {status['install_id']} (random; `plexora telemetry reset` replaces it)")
    if status["mode"] == "standard":
        log("Linked to your BioCognia account: "
            + ("yes" if (status.get("link") or {}).get("linked") else "no"))
        log(f"Algorithm feedback: {'on' if status.get('feedback') else 'off'}; "
            f"unrecognised marker names: {'on' if status.get('markers') else 'off'}")
    if status.get("internal"):
        log("Marked as a BioCognia machine: left out of customer counts.")
    pending = status.get("pending") or {}
    if pending:
        log(f"Queued on this machine: {pending.get('counter_rows', 0)} counter rows, "
            f"{pending.get('records', 0)} records, {pending.get('batches_waiting', 0)} "
            f"batches waiting")
    uploader = status.get("uploader") or {}
    if not status.get("endpoint_configured"):
        log("Uploads: no telemetry service is configured, so nothing leaves this machine.")
    else:
        log(f"Last upload: {_when(uploader.get('last_upload'))}; last attempt: "
            f"{uploader.get('last_outcome') or 'none'}")
        if uploader.get("problem"):
            log(uploader["problem"])
        if uploader.get("backoff_until"):
            log(f"Next attempt not before {_when(uploader['backoff_until'])}"
                + ("." if uploader.get("problem") else " (the service did not answer)."))
    log("Off: `plexora telemetry off`, PLEXORA_TELEMETRY=off, or DO_NOT_TRACK=1.")


def run(argv, log=print) -> int:
    args = build_parser().parse_args(argv)
    from plexora.telemetry import config, report, sample

    if args.action == "sample":
        if args.fixture:
            log(str(sample.write_fixture()))
        else:
            log(json.dumps(sample.body(), indent=2, sort_keys=True))
        return 0
    if args.action in ("pause", "resume"):
        try:
            days = 0 if args.action == "resume" else (
                None if args.value is None else float(args.value))
            status = report.pause(days)
        except ValueError:
            log("Give a number of days, up to 366, or none to pause until `resume`.")
            return 2
        log(json.dumps(status, indent=2)) if args.json else _print_status(status, log)
        return 0
    if args.action == "class":
        if args.value not in ("internal", "customer"):
            log("Use `plexora telemetry class internal` or `plexora telemetry class customer`.")
            return 2
        config.write_prefs(internal=True if args.value == "internal" else None)
        _print_status(report.status(), log)
        return 0
    if args.action in ("on", "standard", "anonymous", "diagnostics", "off"):
        mode = "anonymous" if args.action == "on" else args.action
        status = report.set_mode(mode)
        if args.json:
            log(json.dumps(status, indent=2))
        else:
            # This process ends in a moment, and leaving `standard` has a call
            # to make (link.py).
            from plexora.telemetry import link
            from plexora.telemetry.client import telemetry

            if not config.under_pytest():
                link.sync(telemetry, force=True)
            _print_status(status, log)
            if status["mode"] != mode:
                log(f"(You chose {mode}; {_SOURCES.get(status['source'], status['source'])} "
                    f"overrides it.)")
        return 0
    if args.action == "reset":
        status = report.reset()
        log(json.dumps(status, indent=2) if args.json else
            f"New install id: {status.get('install_id') or '(minted when telemetry next runs)'}")
        return 0
    if args.action == "preview":
        preview = report.preview()
        if not args.json and not preview["would_send"]:
            log("# Nothing would be sent: "
                + ("telemetry is off." if preview["mode"] == "off"
                   else "no telemetry service is configured."))
        log(json.dumps(preview["body"], indent=2, sort_keys=True))
        return 0
    if args.action == "send":
        from plexora.telemetry import uploader
        from plexora.telemetry.client import telemetry

        outcome = uploader.upload_once(telemetry, include_open=True, force=True)
        problem = None
        if outcome not in ("sent", "nothing") and telemetry.queue is not None:
            problem = uploader.status(telemetry.queue).get("problem")
        if args.json:
            log(json.dumps({"outcome": outcome, "problem": problem}))
        else:
            log(f"Upload: {outcome}")
            if problem:
                log(problem)
        return 0 if outcome in ("sent", "nothing") else 1
    status = report.status()
    if args.json:
        log(json.dumps(status, indent=2))
    else:
        _print_status(status, log)
    return 0
