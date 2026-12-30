"""Guided Tutorials: the app's walkthroughs, how each reads on this page, and where the user is in them.

A tutorial is plain data -- YAML, checked against a closed schema before anything reads it -- and comes
from one of two places:

    plexora/tutorials/*.yaml                core's: the first-run tour, the viewer's features, workflows
    <plugin>/tutorials/*.yaml               a plugin's own, named in `Plugin.tutorials`

Core never names a plugin: a plugin's tutorials, the `data-guide` attributes they point at and the
events they wait for all ship with the plugin, so a new plugin brings its walkthrough with no change
here. (The Analyze notebook's guided analysis is separate -- plugins/scimap/server/guide.py -- because
its steps are judged from the notebook's document. Both run on the same page engine,
services/guideEngine.js, and share `plexora.api.guides`.)

What the server decides, from what it already knows about the page:

* which tutorials apply (`listed_when`), which can run now (`requires`, with the reason when not, worded
  like the plugins' own requirements), and which stages and steps fit the data (`when`);
* the words, filled for the project (`{project}`, `{n_channels}`);
* each user's progress, in `settings.json` (not the browser: the desktop app's origin, and so its
  storage, changes between runs; on the website the same file is kept in the browser's own store).

What the page decides: whether a step's action has happened (`complete.event` / `complete.fact` /
`complete.on`), because only the page sees it happen (services/tutorials.js).
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import re
import threading
from pathlib import Path

from plexora import paths
from plexora.api import guides

log = logging.getLogger(__name__)

#: Core's tutorials. A module attribute so a test can point it elsewhere.
CORE_DIR = Path(__file__).resolve().parent.parent / "tutorials"

#: The shelves of the Guided Tutorials browser: `analysis` is the Analyze notebook, one step at a time.
LEVELS = ("start", "feature", "analysis", "advanced")
#: Pages a step can be on (a host, in the engine's words). A plugin's own page is `<plugin>.<page>`.
CORE_HOSTS = ("home", "viewer", "samples", "settings")
#: A step says one thing: what to do, in a sentence or two (the highlighted control does the rest).
TEXT_MAX = 160
#: `{slot}`s the server fills from the project; `{mod}`, `{alt}` and `{shift}` are filled on the page,
#: which knows the keyboard.
DATA_SLOTS = ("project", "n_channels")
PAGE_SLOTS = ("mod", "alt", "shift")
#: Names core owns in `data-guide`, facts, reveals and anchors: a plugin's tutorial may use these and its
#: own `<plugin>.` names, nothing of another plugin's.
CORE_NAMESPACES = frozenset({"viewer", "channels", "cells", "layers", "nav", "home", "samples", "settings",
                             "help", "sidebar", "bookmarks", "dataset", "depth", "time", "status", "tutorials",
                             "import", "export", "remote", "ai", "explorer", "requirements"})
#: What a step can open on its way in (services/tutorials.js REVEALS); a plugin may add `<plugin>.<name>`.
CORE_REVEALS = frozenset({"tool", "sidebar", "layer", "menu", "histogram", "minimap", "bookmarks", "sample", "browse",
                          "swatch", "license"})
#: What Skip does besides moving on (services/tutorials.js SKIPS); a plugin may add `<plugin>.<name>`.
CORE_SKIPS = frozenset({"sample"})
COMPLETE_ON = ("click", "input", "open")

TUTORIAL_KEYS = {"id", "title", "summary", "level", "version", "minutes", "icon", "tool", "page", "order",
                 "listed_when", "requires", "questions", "related", "docs", "stages", "about", "listed", "end",
                 "video", "parts"}
#: The tutorial's video (views/tutorialAbout.js plays it in the card): a YouTube id, its length, where this
#: tutorial's part starts, and a thumbnail that ships beside the YAML, so nothing reaches YouTube until Play.
VIDEO_KEYS = {"youtube", "seconds", "start", "thumbnail"}
#: `parts` names what a video covers and where each starts, in seconds: `{cluster: 82, name_groups: 293}`. A
#: page asks for one by its owner's name (`scimap.cluster`, `page_index`) and its compass opens the card there,
#: so one video serves every tool it shows.
_PART = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_YOUTUBE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_THUMBNAIL = re.compile(r"^[a-z0-9][a-z0-9_-]*\.(jpg|jpeg|png|webp)$")
#: The card a tool's tutorial opens with (views/tutorialAbout.js): what the tool is for, in a sentence or
#: two, a picture, and a few notes on using it well.
ABOUT_KEYS = {"purpose", "notes", "picture"}
#: The pictures views/tutorialAbout.js draws.
PICTURES = ("threshold", "classifier", "qc", "regions", "explorer", "figure", "video", "transcripts", "bins", "licence")
ABOUT_PURPOSE_MAX = 320
ABOUT_NOTE_MAX = 200
#: How a finished tutorial ends: the tutorials list (`list`, the default) or nothing (`quiet`, a helper
#: that hands on to something else).
ENDS = ("list", "quiet")
STAGE_KEYS = {"id", "title", "summary", "when", "steps", "include", "optional"}
STEP_KEYS = {"id", "title", "host", "target", "reveal", "text", "variants", "complete", "advance", "prefer",
             "writes", "docs", "when", "questions", "skip"}
TARGET_KEYS = {"guide", "anchor", "opens", "point", "gesture"}
#: A movement the hand shows instead of a tap: `range` drags a two-handle range's handles.
GESTURES = ("range",)
#: Where the tap pointer presses a target: near its start (a name, a label), its middle, or the
#: empty space after its words (a row that a click on its name would do something else in).
POINTS = ("start", "middle", "space")
COMPLETE_KEYS = {"on", "event", "detail", "fact"}
DATA_KEYS = {"table", "segmentation", "markers", "volume", "time", "on_node", "image", "layers", "channels"}

#: Progress ops beyond one guide's entry (`plexora.api.guides.ENTRY_OPS`).
TOP_OPS = ("hide", "offered", "never", "unnever", "seen", "reset", "auto", "icons")
#: Of these, the switches: stored beside the progress, in settings["guide"].
PREF_OPS = ("auto", "icons")
OPS = guides.ENTRY_OPS + TOP_OPS

#: The card's words for a tutorial (services/guide.js reads `guide.labels`).
LABELS = {"kicker": "Guided tutorial", "found": "Already done", "pill": "Tutorial",
          "browse": "All tutorials", "restart": "Restart tutorial", "exit": "Exit tutorial",
          "never": "Don't show again", "binding": "",
          "writes": "This saves a change to your project.", "compact": True}

_ID = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_TUTORIAL_ID = re.compile(r"^[a-z0-9_]+\.[a-z0-9][a-z0-9_-]*$")
_NAME = re.compile(r"^[a-z0-9_]+\.[a-z0-9][a-z0-9_.:-]*$")
_EVENT = re.compile(r"^(plexora:[a-z0-9][a-z0-9-]*|[A-Z][A-Z_]+)$")
_SLOT = re.compile(r"\{([^{}]*)\}")
_STATIC = re.compile(r"\{(\w+)\}")
_ICON = re.compile(r"^[a-z0-9-]+$")


class UnknownTutorial(KeyError):
    pass


class InvalidOps(ValueError):
    pass


# -- where tutorials come from -------------------------------------------------------------------------------------


def _plugin_sources(app) -> list:
    """`[(owner, directory)]` for every installed plugin that ships tutorials and this licence unlocks."""
    out = []
    if app is None:
        return out
    try:
        from plexora.server import plugins as registry

        for plugin in registry.installed(app):
            if not registry.unlocked(plugin):
                continue
            for folder in getattr(plugin, "tutorials", ()) or ():
                out.append((plugin.name, Path(folder)))
    except Exception:  # noqa: BLE001 -- a plugin's tutorials never break core's
        log.exception("tutorials: listing plugin tutorials")
    return out


def _files(app) -> list:
    sources = [("core", Path(CORE_DIR))] + _plugin_sources(app)
    out = []
    for owner, folder in sources:
        if folder.is_dir():
            out.extend((owner, path) for path in sorted(folder.glob("*.yaml")))
    return out


def _stamp(files):
    out = []
    for owner, path in files:
        try:
            out.append((owner, str(path), path.stat().st_mtime_ns))
        except OSError:
            continue
    return tuple(out)


def _unbool_keys(value):
    """PyYAML reads a bare `on:` key as True (YAML 1.1); the schema means the word."""
    if isinstance(value, dict):
        return {("on" if k is True else "off" if k is False else k): _unbool_keys(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_unbool_keys(v) for v in value]
    return value


def _parse(path):
    import yaml

    try:
        with open(path, encoding="utf-8") as handle:
            return _unbool_keys(yaml.safe_load(handle)), None
    except (OSError, yaml.YAMLError) as exc:
        return None, f"{path.name}: cannot be read: {exc}"


# -- checking ------------------------------------------------------------------------------------------------------


class _Checker(guides.Checker):
    def __init__(self, where, owner):
        super().__init__(where)
        self.owner = owner

    def owned(self, name, at, what):
        """A dotted name this tutorial may use: core's, or its own plugin's."""
        if not isinstance(name, str) or not _NAME.match(name):
            self.err(f"{at}: {what} {name!r} must be <owner>.<name>")
            return
        space = name.split(".", 1)[0]
        if space in CORE_NAMESPACES:
            return
        if self.owner == "core":
            self.err(f"{at}: {what} {name!r} is not one of core's ({', '.join(sorted(CORE_NAMESPACES))})")
        elif space != self.owner:
            self.err(f"{at}: {what} {name!r} belongs to another plugin; use {self.owner}.<name>")

    def text(self, value, at):
        if value is None:
            return
        if not isinstance(value, str):
            self.err(f"{at} must be text")
            return
        for slot in _SLOT.findall(value):
            if slot not in DATA_SLOTS and slot not in PAGE_SLOTS:
                self.err(f"{at}: unknown slot {{{slot}}}")

    def say(self, value, at):
        """A step's words: one or two short sentences."""
        if not isinstance(value, str) or not value.strip():
            self.err(f"{at} must be one or two short sentences")
            return
        self.text(value, at)
        plain = re.sub(r"\*\*|`", "", value.strip())
        if len(plain) > TEXT_MAX:
            self.err(f"{at} is {len(plain)} characters; keep it under {TEXT_MAX}")
        # A sentence ends at a word's stop followed by a capital or the end ("Sample..." and "**.**" do not).
        if len(re.findall(r"(?<=[A-Za-z0-9)\]\"'])[.!?](?=\s+[A-Z(*\"]|$)", plain)) > 2:
            self.err(f"{at} is more than two sentences")

    def strings(self, value, at):
        if value is not None and (not isinstance(value, list) or not all(isinstance(x, str) and x for x in value)):
            self.err(f"{at} must be a list of text")

    def pred(self, p, at):
        """A predicate of the closed vocabulary (see `_truth`)."""
        if isinstance(p, bool):
            return
        if not isinstance(p, dict) or len(p) != 1:
            self.err(f"{at}: a predicate is true, false or a mapping with one key")
            return
        (kind, arg), = p.items()
        where = f"{at}.{kind}"
        if kind in ("all", "any"):
            if not isinstance(arg, list) or not arg:
                self.err(f"{where} must be a non-empty list")
                return
            for i, item in enumerate(arg):
                self.pred(item, f"{where}[{i}]")
        elif kind == "not":
            self.pred(arg, where)
        elif kind == "data":
            if self.keys(arg, DATA_KEYS, (), where):
                if not arg:
                    self.err(f"{where} names at least one of {', '.join(sorted(DATA_KEYS))}")
                for key in ("table", "segmentation", "markers", "volume", "time", "on_node"):
                    if key in arg and not isinstance(arg[key], bool):
                        self.err(f"{where}.{key} must be true or false")
                if "image" in arg:
                    self.strings(arg["image"], f"{where}.image")
                if "layers" in arg:
                    self.strings(arg["layers"], f"{where}.layers")
                if "channels" in arg:
                    self._numbers(arg["channels"], {"min"}, f"{where}.channels")
        elif kind == "project":
            if not isinstance(arg, bool):
                self.err(f"{where} must be true or false")
        elif kind == "backend":
            if arg not in ("desktop", "website", "server"):
                self.err(f"{where} must be desktop, website or server")
        elif kind == "remote":
            if not isinstance(arg, bool):
                self.err(f"{where} must be true or false")
        elif kind in ("entitlement", "plugin", "tool"):
            if not isinstance(arg, str) or not arg:
                self.err(f"{where} must be a name")
        else:
            self.err(f"{at}: unknown predicate {kind!r}")


def _check_step(c, step, at, stage_hosts):
    if not c.keys(step, STEP_KEYS, ("id", "text"), at):
        return
    at = f"{at}[{step.get('id')}]"
    if not isinstance(step.get("id"), str) or not _ID.match(step["id"]):
        c.err(f"{at}: id must be lower-case letters, digits, - and _")
    c.text(step.get("title"), f"{at}.title")
    host = step.get("host")
    if host is not None and (not isinstance(host, str)
                             or (host not in CORE_HOSTS and not host.startswith(f"{c.owner}."))):
        c.err(f"{at}.host must be one of {', '.join(CORE_HOSTS)} or {c.owner}.<page>")
    target = step.get("target")
    if target is not None and c.keys(target, TARGET_KEYS, (), f"{at}.target"):
        if ("guide" in target) == ("anchor" in target):
            c.err(f"{at}.target takes one of guide or anchor")
        for key in ("guide", "anchor"):
            if key in target:
                c.owned(target[key], f"{at}.target.{key}", "target")
        if target.get("opens", "below") not in ("above", "below"):
            c.err(f"{at}.target.opens must be above or below")
        if target.get("point", "start") not in POINTS:
            c.err(f"{at}.target.point must be one of {', '.join(POINTS)}")
        if "gesture" in target and target["gesture"] not in GESTURES:
            c.err(f"{at}.target.gesture must be one of {', '.join(GESTURES)}")
    reveal = step.get("reveal")
    if reveal is not None:
        if not isinstance(reveal, list):
            c.err(f"{at}.reveal must be a list")
        else:
            for item in reveal:
                kind = item.split(":", 1)[0] if isinstance(item, str) else None
                if kind in CORE_REVEALS:
                    continue
                c.owned(item, f"{at}.reveal", "reveal")
    c.say(step.get("text"), f"{at}.text")
    for j, variant in enumerate(step.get("variants") or []):
        if c.keys(variant, {"when", "text"}, ("when", "text"), f"{at}.variants[{j}]"):
            c.pred(variant["when"], f"{at}.variants[{j}].when")
            c.say(variant["text"], f"{at}.variants[{j}].text")
    skip = step.get("skip")
    if skip is not None and skip not in CORE_SKIPS:
        c.owned(skip, f"{at}.skip", "skip")
    if step.get("variants") is not None and not isinstance(step["variants"], list):
        c.err(f"{at}.variants must be a list")
    complete = step.get("complete")
    if complete is not None and c.keys(complete, COMPLETE_KEYS, (), f"{at}.complete"):
        ways = [k for k in ("on", "event", "fact") if k in complete]
        if len(ways) != 1:
            c.err(f"{at}.complete takes one of on, event or fact")
        if "on" in complete and complete["on"] not in COMPLETE_ON:
            c.err(f"{at}.complete.on must be one of {', '.join(COMPLETE_ON)}")
        if "event" in complete and (not isinstance(complete["event"], str) or not _EVENT.match(complete["event"])):
            c.err(f"{at}.complete.event must be plexora:<name> or a core event NAME")
        if "detail" in complete:
            if "event" not in complete:
                c.err(f"{at}.complete.detail goes with event")
            elif not isinstance(complete["detail"], dict) or not all(
                    isinstance(v, (str, int, float, bool)) for v in complete["detail"].values()):
                c.err(f"{at}.complete.detail is a mapping of field to a plain value")
        if "fact" in complete:
            c.owned(complete["fact"], f"{at}.complete.fact", "fact")
        if "on" in complete and target is None:
            c.err(f"{at}.complete.on needs a target")
    if step.get("advance", "auto") not in ("auto", "manual"):
        c.err(f"{at}.advance must be auto or manual")
    if "prefer" in step and step["prefer"] not in ("left", "right", "above", "below"):
        c.err(f"{at}.prefer must be left, right, above or below")
    if "writes" in step and not isinstance(step["writes"], bool):
        c.err(f"{at}.writes must be true or false")
    c.docs(step.get("docs"), f"{at}.docs", paths=True)
    c.strings(step.get("questions"), f"{at}.questions")
    if "when" in step:
        c.pred(step["when"], f"{at}.when")


def _check(raw, name, owner):
    c = _Checker(name, owner)
    if not c.keys(raw, TUTORIAL_KEYS, ("id", "title", "summary", "level", "version"), "tutorial"):
        return c.errors, []
    tid = raw.get("id")
    if not isinstance(tid, str) or not _TUTORIAL_ID.match(tid):
        c.err("id must be <owner>.<name> in lower case")
    elif tid.split(".", 1)[0] != owner:
        c.err(f"id must start with {owner}.")
    if raw.get("level") not in LEVELS:
        c.err(f"level must be one of {', '.join(LEVELS)}")
    if not isinstance(raw.get("version"), int) or isinstance(raw.get("version"), bool) or raw["version"] < 1:
        c.err("version must be a whole number from 1")
    for key in ("minutes", "order"):
        if key in raw and (not isinstance(raw[key], int) or isinstance(raw[key], bool) or raw[key] < 0):
            c.err(f"{key} must be a whole number")
    if "icon" in raw and (not isinstance(raw["icon"], str) or not _ICON.match(raw["icon"])):
        c.err("icon is a Font Awesome name such as sliders")
    if "tool" in raw and (not isinstance(raw["tool"], str) or (owner != "core" and raw["tool"] != owner)):
        c.err("tool names the plugin this tutorial belongs to")
    page = raw.get("page")
    if page is not None and (not isinstance(page, str)
                             or (page not in CORE_HOSTS and not page.startswith(f"{owner}."))):
        c.err(f"page must be one of {', '.join(CORE_HOSTS)} or {owner}.<page>")
    c.text(raw.get("title"), "title")
    c.text(raw.get("summary"), "summary")
    for key in ("listed_when", "requires"):
        if key in raw:
            c.pred(raw[key], key)
    c.strings(raw.get("questions"), "questions")
    c.strings(raw.get("related"), "related")
    c.docs(raw.get("docs"), "docs", paths=True)
    if "listed" in raw and not isinstance(raw["listed"], bool):
        c.err("listed is true or false")
    if raw.get("end", "list") not in ENDS:
        c.err(f"end must be one of {', '.join(ENDS)}")
    about = raw.get("about")
    if about is not None and c.keys(about, ABOUT_KEYS, ("purpose",), "about"):
        purpose = about.get("purpose")
        if not isinstance(purpose, str) or not purpose.strip() or len(purpose) > ABOUT_PURPOSE_MAX:
            c.err(f"about.purpose is one or two sentences, at most {ABOUT_PURPOSE_MAX} characters")
        notes = about.get("notes", [])
        if not isinstance(notes, list) or len(notes) > 4 or not all(
                isinstance(n, str) and n.strip() and len(n) <= ABOUT_NOTE_MAX for n in notes):
            c.err(f"about.notes is a list of at most 4 notes, each at most {ABOUT_NOTE_MAX} characters")
        if "picture" in about and about["picture"] not in PICTURES:
            c.err(f"about.picture must be one of {', '.join(PICTURES)}")
    video = raw.get("video")
    if video is not None and c.keys(video, VIDEO_KEYS, ("youtube", "seconds", "thumbnail"), "video"):
        if not isinstance(video.get("youtube"), str) or not _YOUTUBE.match(video["youtube"]):
            c.err("video.youtube is the video's 11-character id")
        seconds = video.get("seconds")
        if not isinstance(seconds, int) or isinstance(seconds, bool) or seconds <= 0:
            c.err("video.seconds is the video's length in whole seconds")
            seconds = None
        start = video.get("start", 0)
        if not isinstance(start, int) or isinstance(start, bool) or start < 0 or (seconds and start >= seconds):
            c.err("video.start is a whole number of seconds inside the video")
        if not isinstance(video.get("thumbnail"), str) or not _THUMBNAIL.match(video["thumbnail"]):
            c.err("video.thumbnail is an image file name beside the YAML (.jpg, .png or .webp)")
    parts = raw.get("parts")
    if parts is not None:
        length = video.get("seconds") if isinstance(video, dict) else None
        if not isinstance(length, int):
            c.err("parts goes with a video")
        elif not isinstance(parts, dict) or not parts:
            c.err("parts maps a name to its start in the video, in whole seconds")
        else:
            for part, at in parts.items():
                if not isinstance(part, str) or not _PART.match(part):
                    c.err(f"parts: {part!r} must be lower-case letters, digits, - and _")
                if not isinstance(at, int) or isinstance(at, bool) or not 0 <= at < length:
                    c.err(f"parts.{part} is a whole number of seconds inside the video")
    stages = raw.get("stages")
    includes = []
    # A video with no tour yet: the card plays it, and a tour is added later as `stages`.
    if stages is None and video is not None:
        return c.errors, includes
    if not isinstance(stages, list) or not stages:
        c.err("stages must be a non-empty list")
        return c.errors, includes
    ids = [s.get("id") for s in stages if isinstance(s, dict)]
    if len(set(ids)) != len(ids):
        c.err("stage ids are not unique")
    for i, stage in enumerate(stages):
        if not c.keys(stage, STAGE_KEYS, ("id",), f"stages[{i}]"):
            continue
        at = f"stages[{stage.get('id')}]"
        if not isinstance(stage.get("id"), str) or not _ID.match(stage["id"]):
            c.err(f"{at}: id must be lower-case letters, digits, - and _")
        if ("steps" in stage) == ("include" in stage):
            c.err(f"{at} takes one of steps or include")
        if "include" in stage:
            ref = stage["include"]
            if not isinstance(ref, str) or not re.match(r"^[a-z0-9_]+\.[a-z0-9_-]+(#[a-z0-9_-]+)?$", ref):
                c.err(f"{at}.include is <tutorial> or <tutorial>#<stage>")
            else:
                includes.append((ref, at))
        else:
            if "title" not in stage:
                c.err(f"{at}: missing 'title'")
            steps = stage.get("steps")
            if not isinstance(steps, list) or not steps:
                c.err(f"{at}.steps must be a non-empty list")
            else:
                sids = [s.get("id") for s in steps if isinstance(s, dict)]
                if len(set(sids)) != len(sids):
                    c.err(f"{at}: step ids are not unique")
                for step in steps:
                    _check_step(c, step, f"{at}.steps", None)
        c.text(stage.get("title"), f"{at}.title")
        c.text(stage.get("summary"), f"{at}.summary")
        if "when" in stage:
            c.pred(stage["when"], f"{at}.when")
        if "optional" in stage and not isinstance(stage["optional"], bool):
            c.err(f"{at}.optional must be true or false")
    return c.errors, includes


class _Catalogue:
    def __init__(self):
        self.tutorials = {}
        self.owner = {}
        self.order = []
        self.errors = []
        #: Where each tutorial's YAML is: its video thumbnail sits beside it.
        self.path = {}


def _build(app) -> _Catalogue:
    out = _Catalogue()
    pending = []
    for owner, path in _files(app):
        raw, problem = _parse(path)
        if problem:
            out.errors.append(f"{owner}/{problem}")
            continue
        errors, includes = _check(raw, f"{owner}/{path.name}", owner)
        tid = raw.get("id") if isinstance(raw, dict) else None
        if not errors and tid in out.tutorials:
            errors = [f"{owner}/{path.name}: tutorial id {tid!r} is used twice"]
        if not errors and raw.get("video") and not (path.parent / raw["video"]["thumbnail"]).is_file():
            errors = [f"{owner}/{path.name}: video.thumbnail {raw['video']['thumbnail']!r} is not beside it"]
        if errors:
            out.errors.extend(errors)
            continue
        out.tutorials[tid] = raw
        out.owner[tid] = owner
        out.path[tid] = path
        pending.append((tid, path, includes))
    # Includes and related names resolve only once every file is read; a tutorial whose include is
    # missing is left out (its stages would be a hole), a related name that is missing is dropped.
    for tid, path, includes in pending:
        bad = []
        for ref, at in includes:
            source, _, stage = ref.partition("#")
            target = out.tutorials.get(source)
            if target is None and not source.startswith("core.") and source != tid:
                # A plugin's tutorial that is not here (a core-only build, a locked plugin): its stage
                # drops out of the workflow, as the plugin's own tool is not here either.
                continue
            if target is None or source == tid:
                bad.append(f"{out.owner[tid]}/{path.name}: {at}.include: no tutorial {source!r}")
            elif not target.get("stages"):
                bad.append(f"{out.owner[tid]}/{path.name}: {at}.include: {source} is a video, with no tour")
            elif stage and not any(s.get("id") == stage for s in target["stages"]):
                bad.append(f"{out.owner[tid]}/{path.name}: {at}.include: {source} has no stage {stage!r}")
            elif any("include" in s for s in target["stages"]):
                bad.append(f"{out.owner[tid]}/{path.name}: {at}.include: {source} includes others itself")
        if bad:
            out.errors.extend(bad)
            out.tutorials.pop(tid, None)
            continue
        out.order.append(tid)
    for line in out.errors:
        log.warning("tutorial left out: %s", line)
    return out


_cache: dict = {"key": None, "value": None}
_cache_lock = threading.Lock()


def load(app=None) -> _Catalogue:
    """Every valid tutorial, read again when a file changes."""
    files = _files(app)
    key = (str(CORE_DIR), _stamp(files))
    with _cache_lock:
        if _cache["key"] == key and _cache["value"] is not None:
            return _cache["value"]
    built = _build(app)
    with _cache_lock:
        _cache["key"], _cache["value"] = key, built
    return built


def validate_all(app=None) -> list:
    """Every error in every tutorial file, read afresh; `[]` when all are valid."""
    return list(_build(app).errors)


# -- the page, as the predicates read it --------------------------------------------------------------------------


class Context:
    """What the server knows about the page asking: the app, and the project open in it (or none)."""

    def __init__(self, app=None, datasource=None):
        self.app = app
        self.datasource = datasource or None
        self._project = None
        self._loaded = False

    @property
    def project(self):
        if not self._loaded:
            self._loaded = True
            if self.datasource:
                try:
                    from plexora.server.models.project import Project

                    self._project = Project.load(self.datasource)
                except Exception:  # noqa: BLE001 -- an unreadable project reads as none
                    log.info("tutorials: project %r could not be read", self.datasource, exc_info=True)
        return self._project

    # Each answer is its own question, so one failure to read a part of the project reads as "no".
    def _safe(self, fn, default=False):
        try:
            return fn()
        except Exception:  # noqa: BLE001
            return default

    def data(self, key, want):
        project = self.project
        if project is None:
            return False
        if key == "table":
            return self._safe(lambda: bool(project.has_table)) == want
        if key == "segmentation":
            return self._safe(lambda: bool(project.segmentation.requested)) == want
        if key == "markers":
            return self._safe(lambda: bool(project.has_table and project.columns.classified)) == want
        if key == "volume":
            return self._safe(lambda: project.image.depth > 1) == want
        if key == "time":
            return self._safe(lambda: project.image.frames > 1) == want
        if key == "on_node":
            return self._safe(lambda: _on_node(project)) == want
        if key == "image":
            return self._safe(lambda: project.image.kind) in want
        if key == "channels":
            return self._safe(lambda: len(project.image.channel_names), 0) >= int(want.get("min", 0))
        if key == "layers":
            from plexora.api.plugin import Requires

            return self._safe(lambda: Requires(layers=tuple(want)).applies_to(project))
        return False

    def backend(self):
        if os.environ.get("PLEXORA_BACKEND") == "browser":
            return "website"
        if self.app is not None and self.app.config.get("PLEXORA_DESKTOP"):
            return "desktop"
        return "server"

    def remote(self):
        try:
            from plexora.server.routes.page_routes import _client_node_name, server_is_remote

            return bool(server_is_remote() or _client_node_name())
        except Exception:  # noqa: BLE001
            return False

    def plugin(self, name):
        if self.app is None:
            return False
        from plexora.server import plugins as registry

        plugin = next((p for p in registry.installed(self.app) if p.name == name), None)
        return plugin is not None and registry.unlocked(plugin)

    def tool(self, name):
        if self.app is None or self.project is None:
            return False
        from plexora.server import plugins as registry

        return any(p.name == name for p in registry.tools_for(self.app, self.project))

    def slots(self):
        project = self.project
        out = {"project": self.datasource or "this project", "n_channels": "the"}
        if project is not None:
            n = self._safe(lambda: len(project.image.channel_names), 0)
            if n:
                out["n_channels"] = str(n)
        return out


def _on_node(project) -> bool:
    binding = project.resources.get("image") if getattr(project, "resources", None) else None
    return bool(binding is not None and binding.is_node)


def _truth(p, ctx) -> bool:
    if isinstance(p, bool):
        return p
    (kind, arg), = p.items()
    if kind == "all":
        return all(_truth(x, ctx) for x in arg)
    if kind == "any":
        return any(_truth(x, ctx) for x in arg)
    if kind == "not":
        return not _truth(arg, ctx)
    if kind == "data":
        return all(ctx.data(key, want) for key, want in arg.items())
    if kind == "project":
        return (ctx.project is not None) == arg
    if kind == "backend":
        return ctx.backend() == arg
    if kind == "remote":
        return ctx.remote() == arg
    if kind == "entitlement":
        try:
            from plexora import licensing

            return bool(licensing.allows(arg))
        except Exception:  # noqa: BLE001
            return False
    if kind == "plugin":
        return ctx.plugin(arg)
    if kind == "tool":
        return ctx.tool(arg)
    return False


#: Why a `requires` leaf is not met, in the words of the plugins' own requirements.
_DATA_NEEDS = {
    "table": "a single-cell table",
    "segmentation": "a segmentation mask",
    "markers": "the marker columns of the cell table chosen",
    "volume": "a z-stack",
    "time": "a time series",
    "on_node": "an image on a data node",
    "channels": "more channels",
}


def _reason(p, ctx):
    """`(text, need)` for the first part of `p` that fails, or None; `need` is "data" when opening data
    (the sample, or an import) would answer it."""
    if isinstance(p, bool):
        return None if p else ("This tutorial is not available here.", None)
    (kind, arg), = p.items()
    if kind == "all":
        for item in arg:
            why = _reason(item, ctx)
            if why:
                return why
        return None
    if _truth(p, ctx):
        return None
    if kind == "data" and ctx.project is None:
        return "Open an image first: this tutorial works on a project.", "data"
    if kind == "project":
        return ("Open an image first: this tutorial works on a project.", "data") if arg else (
            "Go back to the home page to follow this one.", None)
    if kind == "data":
        for key, want in arg.items():
            if not ctx.data(key, want):
                if key == "image":
                    return "This image is not the kind this tutorial is about.", "data"
                if key == "layers":
                    return "This project has no layer of that kind.", "data"
                return f"This tutorial needs {_DATA_NEEDS.get(key, key)}.", "data"
    if kind == "backend":
        return {"desktop": "Only in the desktop app.", "website": "Only on the website.",
                "server": "Only when Plexora runs as a server."}[arg], None
    if kind == "remote":
        return ("Only when Plexora runs on another machine." if arg else "Only on your own computer."), None
    if kind == "entitlement":
        return "Your licence does not include this feature.", "licence"
    if kind == "plugin":
        return "That tool is not installed.", None
    if kind == "tool":
        return "That tool does not apply to this project.", "data"
    return "This tutorial is not available here.", None


# -- resolving one tutorial for the page -------------------------------------------------------------------------


def _fill(value, table):
    if isinstance(value, str) and "{" in value:
        return _STATIC.sub(lambda m: table.get(m.group(1), m.group(0)), value)
    return value


def _docs(items):
    # The card's links take `url`; a docs-site path goes there too and the page turns it into an address.
    return [{"label": d["label"], "url": d.get("url") or d.get("path")} for d in items or []]


def _resolved_step(sid, raw, ctx, table, default_host):
    said = raw.get("text") or ""
    for variant in raw.get("variants") or []:
        if _truth(variant["when"], ctx):
            said = variant["text"]
            break
    target = None
    if raw.get("target"):
        target = {k: v for k, v in raw["target"].items()}
    complete = raw.get("complete") or {}
    has_when = "fact" in complete
    on = None
    if "on" in complete:
        on = complete["on"]
    elif "event" in complete:
        # The engine completes a step with no predicate on `signal:<name>`; the page turns the event into
        # that signal while the step is current (services/tutorials.js).
        on = f"signal:ev:{complete['event']}"
    acted = has_when or on is not None
    return {"id": sid, "title": _fill(raw.get("title") or "", table), "host": raw.get("host") or default_host,
            "target": target, "reveal": list(raw.get("reveal") or []),
            "text": {"how": _fill(said, table)}, "skip": raw.get("skip"),
            "complete": {"has_when": has_when, "on": on, "skip_when": False, "fact": complete.get("fact"),
                         "event": complete.get("event"), "detail": dict(complete.get("detail") or {})},
            "advance": raw.get("advance") or ("auto" if acted else "manual"),
            "prefer": raw.get("prefer"), "writes": bool(raw.get("writes")), "docs": _docs(raw.get("docs")),
            "questions": list(raw.get("questions") or [])}


def _stages_of(tid, cat):
    """The tutorial's stages with includes expanded: `[(stage_def, source_tutorial_id)]`."""
    raw = cat.tutorials[tid]
    out = []
    for stage in raw.get("stages") or []:
        if "include" not in stage:
            out.append((stage, tid))
            continue
        source, _, only = stage["include"].partition("#")
        if source not in cat.tutorials:
            continue
        for inner in cat.tutorials[source].get("stages") or []:
            if only and inner["id"] != only:
                continue
            merged = dict(inner)
            if "when" in stage:
                merged["when"] = {"all": [stage["when"], inner["when"]]} if "when" in inner else stage["when"]
            if only:
                merged["id"] = stage["id"]
            out.append((merged, source))
    return out


def _definition(tid, cat):
    if tid not in cat.tutorials:
        raise UnknownTutorial(tid)
    return cat.tutorials[tid]


def _default_host(raw):
    page = raw.get("page")
    return page if isinstance(page, str) else "viewer"


def _video(raw):
    """The page's view of a tutorial's video, or None. Its thumbnail is `GET /tutorials/<id>/thumbnail`."""
    video = raw.get("video")
    if not video:
        return None
    return {"youtube": video["youtube"], "seconds": video["seconds"], "start": video.get("start", 0)}


def thumbnail_path(tid, app=None):
    """The file of a tutorial's video thumbnail, or None."""
    cat = load(app)
    raw = cat.tutorials.get(tid)
    path = cat.path.get(tid)
    if not raw or not raw.get("video") or path is None:
        return None
    file = path.parent / raw["video"]["thumbnail"]
    return file if file.is_file() else None


def resolve(tid, ctx, cat=None) -> dict:
    """The tutorial as the page draws it here: stages and steps that fit, words filled, ids global
    (`<stage>/<source>/<step>`, the engine's shape)."""
    cat = cat or load(ctx.app)
    raw = _definition(tid, cat)
    table = ctx.slots()
    stages = []
    for stage, source in _stages_of(tid, cat):
        if "when" in stage and not _truth(stage["when"], ctx):
            continue
        host = _default_host(cat.tutorials[source])
        steps = [_resolved_step(f"{stage['id']}/{source}/{step['id']}", step, ctx, table, host)
                 for step in stage["steps"] if "when" not in step or _truth(step["when"], ctx)]
        if not steps:
            continue
        stages.append({"id": stage["id"], "title": _fill(stage.get("title") or "", table),
                       "summary": _fill(stage.get("summary") or "", table),
                       "optional": bool(stage.get("optional")), "requires": [], "steps": steps, "choose": None})
    resolved = {"id": tid, "title": _fill(raw["title"], table), "summary": _fill(raw["summary"], table),
                "version": raw["version"], "docs": _docs(raw.get("docs")), "labels": dict(LABELS),
                "level": raw["level"], "owner": cat.owner.get(tid, "core"),
                "related": [r for r in raw.get("related") or [] if r in cat.tutorials],
                "end": raw.get("end", "list"), "stages": stages, "tour": bool(raw.get("stages"))}
    about = raw.get("about")
    if about:
        resolved["about"] = {"purpose": _fill(about["purpose"], table),
                             "notes": [_fill(n, table) for n in about.get("notes") or []],
                             "picture": about.get("picture") or ""}
    video = _video(raw)
    if video:
        resolved["video"] = video
    resolved["plan"] = hashlib.sha1(json.dumps(resolved, sort_keys=True, default=str).encode()).hexdigest()[:12]
    return resolved


def static_state(resolved, ctx) -> dict:
    """The part of the engine's state the server can give: every stage available, nothing met yet (the
    page adds what it sees -- services/tutorials.js)."""
    steps = {}
    stages = {}
    for stage in resolved["stages"]:
        stages[stage["id"]] = {"available": True, "reason": "", "link_stage": None, "done": False,
                               "outdated": False, "outdated_reason": "", "options": {}}
        for step in stage["steps"]:
            steps[step["id"]] = {"met": False, "skip": False, "failed": False, "basis": None}
    return {"rev": 0, "guide": resolved["id"], "facts": {}, "steps": steps, "stages": stages, "cells": {},
            "bindings": {}, "live": {}, "plan": resolved["plan"]}


# -- the catalogue -------------------------------------------------------------------------------------------------


def _summary_entry(tid, raw, cat, ctx, progress, table):
    entry = progress["guides"].get(tid)
    listed = raw.get("listed", True) and ("listed_when" not in raw or _truth(raw["listed_when"], ctx))
    if not listed:
        return None
    why = _reason(raw["requires"], ctx) if "requires" in raw else None
    # A feature this licence does not include is not listed at all: the browser shows what this user has.
    if why is not None and why[1] == "licence":
        return None
    total = done = 0
    if why is None:
        try:
            for stage in resolve(tid, ctx, cat)["stages"]:
                for step in stage["steps"]:
                    total += 1
                    mark = ((entry or {}).get("steps") or {}).get(step["id"]) or {}
                    if mark.get("s") in guides.MARKS:
                        done += 1
        except Exception:  # noqa: BLE001 -- one tutorial that cannot be read is listed as unavailable
            log.exception("tutorial %s", tid)
            why = ("This tutorial could not be read.", None)
    status = (entry or {}).get("status")
    if tid in progress["never"] and status not in ("active",):
        status = status or "never"
    questions = list(raw.get("questions") or [])
    for stage, _source in _stages_of(tid, cat):
        for step in stage.get("steps") or []:
            questions.extend(step.get("questions") or [])
    return {
        "id": tid, "owner": cat.owner.get(tid, "core"), "title": _fill(raw["title"], table),
        "summary": _fill(raw["summary"], table), "level": raw["level"], "version": raw["version"],
        "minutes": raw.get("minutes"), "icon": raw.get("icon") or "", "tool": raw.get("tool") or None,
        "page": raw.get("page") or None, "order": raw.get("order", 100), "video": _video(raw),
        "tour": bool(raw.get("stages")),
        "related": [r for r in raw.get("related") or [] if r in cat.tutorials],
        "questions": questions, "docs": _docs(raw.get("docs")),
        "available": why is None, "reason": why[0] if why else "", "need": why[1] if why else None,
        "status": status, "progress": {"done": done, "total": total},
        "never": tid in progress["never"], "offered": tid in progress["offered"],
        "updated": bool(entry and isinstance(entry.get("version"), int) and entry["version"] < raw["version"]
                        and status == "done"),
    }


def catalog(ctx, progress=None) -> dict:
    """Every tutorial that applies to this page, with its standing, in browser order."""
    cat = load(ctx.app)
    progress = normal(progress if progress is not None else read_progress())
    table = ctx.slots()
    items = []
    for tid in cat.order:
        item = _summary_entry(tid, cat.tutorials[tid], cat, ctx, progress, table)
        if item is not None:
            items.append(item)
    level_rank = {level: i for i, level in enumerate(LEVELS)}
    items.sort(key=lambda t: (level_rank[t["level"]], t["order"], t["title"]))
    # "Try next" names only tutorials this user can see.
    listed = {t["id"] for t in items}
    for item in items:
        item["related"] = [r for r in item["related"] if r in listed]
    return {"tutorials": items, "active": progress["active"], "hidden": progress["hidden"],
            "auto": auto_offers(), "errors": len(cat.errors)}


# -- progress ------------------------------------------------------------------------------------------------------

SETTINGS_KEY = "tutorials"


def normal(progress) -> dict:
    p = progress if isinstance(progress, dict) else {}
    out = {"rev": int(p.get("rev") or 0), "active": p.get("active") or None, "hidden": bool(p.get("hidden")),
           "guides": {}, "offered": {}, "never": {}, "seen": {}}
    for gid, entry in (p.get("guides") or {}).items():
        if isinstance(entry, dict):
            out["guides"][gid] = guides.normal_entry(entry)
    for key in ("offered", "never", "seen"):
        value = p.get(key)
        if isinstance(value, dict):
            out[key] = {k: v for k, v in value.items() if isinstance(k, str)}
    if isinstance(p.get("existing"), bool):
        out["existing"] = p["existing"]
    newcomer = p.get("newcomer")
    if isinstance(newcomer, dict) and isinstance(newcomer.get("tutorials"), list):
        out["newcomer"] = {"at": float(newcomer.get("at") or 0),
                           "tutorials": [t for t in newcomer["tutorials"] if isinstance(t, str)]}
    return out


def read_progress() -> dict:
    stored = paths.read_settings().get(SETTINGS_KEY)
    return normal(stored)


def auto_offers() -> bool:
    """The one switch for every automatic offer in Plexora (the notebook's guide reads it too)."""
    stored = paths.read_settings().get("guide")
    return not (isinstance(stored, dict) and stored.get("auto") is False)


def _icons_on(prefs) -> bool:
    """Whether the compass shows on tools (settings["guide"]["icons"]); on until it is turned off."""
    return not (isinstance(prefs, dict) and prefs.get("icons") is False)


def show_icons() -> bool:
    """The switch for the compass on every tool, for base.html (whichever page renders it)."""
    try:
        return _icons_on(paths.read_settings().get("guide"))
    except Exception:  # noqa: BLE001 -- a settings file that cannot be read leaves the default
        return True


def _fail(text):
    raise InvalidOps(text)


def _check_ops(ops, cat):
    if not isinstance(ops, list):
        raise InvalidOps("expected a list of operations")
    for op in ops:
        if not isinstance(op, dict) or op.get("op") not in OPS:
            raise InvalidOps(f"unknown operation {op.get('op') if isinstance(op, dict) else op!r}")
        kind = op["op"]
        if kind in guides.ENTRY_OPS or kind in ("offered", "never", "unnever"):
            gid = op.get("guide")
            if kind == "offered" and gid is None:
                continue
            if not isinstance(gid, str) or gid not in cat.tutorials:
                raise UnknownTutorial(gid)
        guides.check_entry_op(op, _fail)
        if kind == "hide" and not isinstance(op.get("hidden"), bool):
            raise InvalidOps("hide needs hidden: true or false")
        if kind == "seen" and (not isinstance(op.get("id"), str) or not op["id"]):
            raise InvalidOps("seen needs id")
        if kind in PREF_OPS and not isinstance(op.get(kind), bool):
            raise InvalidOps(f"{kind} needs {kind}: true or false")


def _merge(p, op, cat, now):
    kind = op["op"]
    gid = op.get("guide")
    if kind == "hide":
        p["hidden"] = op["hidden"]
    elif kind == "offered":
        if gid:
            p["offered"][gid] = now
    elif kind == "never":
        p["never"][gid] = now
        p["offered"][gid] = p["offered"].get(gid) or now
    elif kind == "unnever":
        p["never"].pop(gid, None)
    elif kind == "seen":
        p["seen"][op["id"]] = now
    elif kind == "reset":
        # Every tutorial new again; `existing` stays, so a reset does not bring back the first-run tour
        # for someone who chose to reset from Settings.
        p.update({"active": None, "hidden": False, "guides": {}, "offered": {}, "never": {}, "seen": {}})
    elif kind in PREF_OPS:
        pass  # stored beside, in settings["guide"] (see apply_ops)
    else:
        entry = p["guides"].setdefault(gid, guides.empty_entry())
        guides.merge_entry(entry, op, now)
        if kind in ("start", "restart"):
            entry["version"] = cat.tutorials[gid]["version"]
            p["active"] = gid
            p["hidden"] = False
            # Starting a tutorial is the answer to its offer: it is not offered again.
            p["offered"][gid] = p["offered"].get(gid) or now
            if kind == "start" and isinstance(op.get("at"), str):
                entry["current"] = op["at"]
        elif kind == "exit":
            if op.get("finished"):
                entry["status"] = "done"
                entry["finished"] = now
            if p.get("active") == gid:
                p["active"] = None


def merge(progress, ops, app=None, now=None) -> dict:
    """`ops` applied to `progress` (pure)."""
    cat = load(app)
    _check_ops(ops, cat)
    now = guides.now_ms() if now is None else now
    p = normal(copy.deepcopy(progress))
    for op in ops:
        _merge(p, op, cat, now)
    p["rev"] += 1
    return p


def apply_ops(ops, app=None) -> dict:
    """Apply `ops` to the stored progress under the settings lock; returns the progress."""
    cat = load(app)
    _check_ops(ops, cat)
    with paths.settings_lock():
        settings = paths.read_settings()
        progress = merge(settings.get(SETTINGS_KEY), ops, app)
        settings[SETTINGS_KEY] = progress
        for op in ops:
            if op["op"] in PREF_OPS:
                prefs = settings.get("guide") if isinstance(settings.get("guide"), dict) else {}
                settings["guide"] = {**prefs, op["op"]: op[op["op"]]}
        paths.write_settings(settings)
    return progress


def page_index(app=None) -> dict:
    """`{tools: {tool: tutorial}, pages: {page: tutorial}, parts: {owner.part: {id, start}}}`: which tutorial a tool's first open, or a
    page's first visit, offers -- and so which tool cards carry a tutorial button. Static (no project is
    read): whether the tutorial can run here is asked when it is offered. `parts` is what each video covers
    (`parts` in its YAML); of two videos with the same part, the first by file name has it."""
    cat = load(app)
    tools, pages, parts = {}, {}, {}
    for tid in cat.order:
        raw = cat.tutorials[tid]
        if raw.get("tool"):
            tools.setdefault(raw["tool"], tid)
        # A page's first visit offers its tutorial -- but not the home page (its first-run row is the
        # invitation) or Settings (opened to change something, not to be taught), and the viewer only
        # ever offers the first-run tour (services/tutorials.js).
        if raw.get("page") and raw["level"] != "advanced" and raw["page"] not in ("home", "settings", "viewer"):
            pages.setdefault(raw["page"], tid)
        for part, at in (raw.get("parts") or {}).items():
            parts.setdefault(f"{cat.owner[tid]}.{part}", {"id": tid, "start": at})
    return {"tools": tools, "pages": pages, "parts": parts}


def page_basics(app=None) -> dict:
    """`flaskVariables.tutorials` for a plugin's own page: the switches and the index, and nothing that would
    offer a tutorial by itself."""
    try:
        return {"auto": auto_offers(), "icons": show_icons(), "index": page_index(app)}
    except Exception:  # noqa: BLE001 -- a page never fails for its guides
        log.exception("tutorials: page basics")
        return {"auto": True, "icons": True, "index": {"tools": {}, "pages": {}, "parts": {}}}


def page_summary(datasources=None, app=None) -> dict:
    """What every page is told at render (`flaskVariables.tutorials`), so a page load decides whether to
    offer a tutorial without asking: the switch, what was offered or turned off, the one running, and
    whether this is someone who used Plexora before tutorials existed (their first viewer visit offers
    the browser, not the first-run tour)."""
    try:
        settings = paths.read_settings()
    except Exception:  # noqa: BLE001 -- a settings file that cannot be read offers nothing
        return {"auto": False, "icons": True, "offered": [], "never": [], "seen": [], "active": None, "hidden": False,
                "existing": True, "started": [], "index": {"tools": {}, "pages": {}, "parts": {}}}
    stored = settings.get(SETTINGS_KEY)
    p = normal(stored)
    prefs = settings.get("guide")
    auto = not (isinstance(prefs, dict) and prefs.get("auto") is False)
    decided = newcomer_decision(p, datasources, app)
    newcomer = decided.get("newcomer") if decided else p.get("newcomer")
    existing = not newcomer
    out = {"auto": auto, "icons": _icons_on(prefs), "offered": sorted(p["offered"]), "never": sorted(p["never"]),
           "seen": sorted(p["seen"]), "active": p["active"], "hidden": p["hidden"], "existing": existing,
           "started": sorted(gid for gid, e in p["guides"].items() if e.get("started")),
           # The tutorials a newcomer may be offered by themselves: those Plexora had when they started.
           # One added by a later update waits in Help.
           "offers": sorted(newcomer["tutorials"]) if newcomer else []}
    try:
        out["index"] = page_index(app)
    except Exception:  # noqa: BLE001 -- no index offers nothing; the browser still lists every tutorial
        log.exception("tutorials: page index")
        out["index"] = {"tools": {}, "pages": {}, "parts": {}}
    if decided:
        out["decided"] = decided
    return out


# -- new or returning --------------------------------------------------------------------------------------------
#
# Onboarding is for someone using Plexora for the first time, never for someone who has used it before: not
# after an update, not on a second machine, not in the website after the desktop app. The answer is taken
# once, at the first page, and then only ever turns from new to returning.

#: Slack for a project folder made in the same minute the newcomer was recorded (the example project).
_PROJECT_SLACK_S = 60.0


def _licensed() -> bool:
    """A connected Pro or trial licence: this person set Plexora up at account.biocognia.com before."""
    try:
        from plexora import licensing

        return bool(licensing.peek().licensed)
    except Exception:  # noqa: BLE001 -- no licence answer is not a signal either way
        return False


def _project_before(ms: float) -> bool:
    """A project folder older than `ms`: work from before this newcomer, e.g. a library on a synced folder
    or the shared Documents/Plexora folder, granted to the website after its first page."""
    from plexora.server.models.project import config_names

    limit = ms / 1000.0 - _PROJECT_SLACK_S
    for root in paths.roots():
        for name in config_names(paths.config_path(root)):
            try:
                st = paths.project_dir(name, root).stat()
            except OSError:
                continue
            if getattr(st, "st_birthtime", st.st_mtime) < limit:
                return True
    return False


def _used_before(p: dict, datasources) -> bool:
    return bool(datasources) or bool(p["guides"] or p["offered"] or p["never"] or p["seen"]) or _licensed()


def newcomer_decision(p: dict, datasources, app=None):
    """What to record about this person, or None when nothing changes.

    `{"existing": True}` for someone who has used Plexora; `{"existing": False, "newcomer": {...}}` for a
    first page with no sign of earlier use. A newcomer turns returning once a project appears that predates
    them (a licence bought after starting is their own new step, not a sign)."""
    newcomer = p.get("newcomer")
    if p.get("existing") is True:
        return None
    if newcomer:
        if _project_before(float(newcomer.get("at") or 0)):
            return {"existing": True}
        return None
    # Not decided yet: a fresh install, or someone recorded as new by an older version (its `existing:
    # false` meant only "no project when tutorials arrived").
    if _used_before(p, datasources):
        return {"existing": True}
    try:
        ids = sorted(load(app).tutorials)
    except Exception:  # noqa: BLE001 -- no catalogue: nothing to offer
        log.exception("tutorials: newcomer catalogue")
        ids = []
    return {"existing": False, "newcomer": {"at": guides.now_ms(), "tutorials": ids}}


def remember(decided: dict) -> None:
    """Record `newcomer_decision`'s answer. Returning is final; a newcomer is recorded once."""
    with paths.settings_lock():
        settings = paths.read_settings()
        stored = settings.get(SETTINGS_KEY)
        progress = stored if isinstance(stored, dict) else normal(None)
        if progress.get("existing") is True:
            return
        if decided.get("existing"):
            progress["existing"] = True
            progress.pop("newcomer", None)
        elif not progress.get("newcomer"):
            progress["existing"] = False
            progress["newcomer"] = decided["newcomer"]
        else:
            return
        settings[SETTINGS_KEY] = progress
        paths.write_settings(settings)


def find(text, ctx, limit=5) -> list:
    """Tutorials and steps that answer a question in the user's own words, best first -- what Plexora AI
    reads to open the right walkthrough on the right step. Plain word overlap over titles, summaries and
    each tutorial's and step's `questions`; no model."""
    words = set(re.findall(r"[a-z0-9]+", str(text or "").lower())) - _STOP
    if not words:
        return []
    cat = load(ctx.app)
    scored = []
    for tid in cat.order:
        raw = cat.tutorials[tid]
        if not raw.get("listed", True) or ("listed_when" in raw and not _truth(raw["listed_when"], ctx)):
            continue
        hay = " ".join([raw["title"], raw["summary"], *(raw.get("questions") or [])])
        base = _overlap(words, hay)
        best_step, best = None, 0.0
        for stage, source in _stages_of(tid, cat):
            for step in stage.get("steps") or []:
                score = _overlap(words, " ".join([step.get("title") or "", *(step.get("questions") or [])]))
                if score > best:
                    best, best_step = score, f"{stage['id']}/{source}/{step['id']}"
        score = base + 0.5 * best
        if score > 0:
            scored.append((score, tid, best_step if best > 0 else None))
    scored.sort(key=lambda x: -x[0])
    return [{"id": tid, "title": cat.tutorials[tid]["title"], "step": step, "score": round(score, 3)}
            for score, tid, step in scored[:limit]]


_STOP = frozenset("a an and are as at be by can do does for from how i in is it my of on or the this to "
                  "what when where which with you your".split())


def _overlap(words, hay):
    found = set(re.findall(r"[a-z0-9]+", hay.lower()))
    stems = {w.rstrip("s") for w in found}
    hits = sum(1 for w in words if w in found or w.rstrip("s") in stems)
    return hits / len(words)


__all__ = ["CORE_DIR", "Context", "InvalidOps", "LEVELS", "UnknownTutorial", "apply_ops", "catalog", "find",
           "load", "merge", "normal", "page_basics", "page_index", "page_summary", "newcomer_decision", "read_progress", "remember", "resolve",
           "static_state", "validate_all"]
