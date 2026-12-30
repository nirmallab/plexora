"""Guided analysis: the guides, how each reads for one notebook, and where a person is in them.

A guide is plain data, written as YAML under `guides/` and checked against a
closed schema before anything reads it -- which is what makes a guide supplied
later by anyone (an AI provider included) safe to accept:

    guides/<guide>.yaml           a guide: stages, each one module or a choice of modules
    guides/modules/<module>.yaml  a module: one tool's tutorial, as steps

Four things happen here, all on the server so the page and the viewer agree:

* `load` / `validate_all`: read and check every file (cached by mtime). A
  file with errors is left out of the catalogue and logged; it never stops a
  notebook from opening.
* `resolve`: a guide for one notebook. Modules are expanded into the stages'
  steps under global ids (`<stage>/<module>/<step>`, or
  `<stage>.<option>/<module>/<step>` inside a choice), stages and steps whose
  `when` is false or whose tool does not fit the data are dropped, and the
  text is worded for the data (`lexicon`, plus the dataset's own numbers).
  `{@<step>.label}` slots stay for the page to fill from `state.live`.
* `state`: every predicate evaluated against the notebook as the page sees it
  (the same `tools.availability`, `tools.column_roles` and step states).
* `apply_ops`: the person's progress, merged commutatively in the notebook's
  `meta` table (never the document: no revision, no export, no duplicate).
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import re
import threading
import time
from pathlib import Path

from plexora.api import guides as _guides
from plexora.plugins.scimap.server import facts as _facts
from plexora.plugins.scimap.server import lexicon, lineage, store, tools
from plexora.plugins.scimap.server.adapter import RunError

log = logging.getLogger(__name__)

#: Where the guides are read from. A module attribute so a test can point it elsewhere.
GUIDES_DIR = Path(__file__).resolve().parent.parent / "guides"

#: The places a step can point at (the page's anchor table names each).
ANCHORS = frozenset({
    "tool", "suggest", "header.guide", "titlebar.runall",
    "cell", "cell.head", "cell.form", "cell.field", "cell.run", "cell.result", "cell.figure", "cell.foot",
    "cell.next", "cell.tv", "cell.menu", "cell.stale",
    "inspector", "inspector.section",
    "gate.auto", "gate.markers", "gate.plot", "gate.save", "gate.viewer",
    "setup",
    "viewer.canvas", "gating.marker", "gating.slider", "gating.distribution", "viewer.return",
})
HOSTS = ("scimap.notebook", "viewer")
TEXT_SLOTS = ("why", "how", "look", "next", "more", "done", "outdated")
CELL_STATES = ("present", "queued", "running", "result", "failed", "outdated")
TOOL_STATES = ("enabled", "listed", "blocked")
ROLES = ("labels", "clusters", "neighborhoods", "clusters_first", "samples", "flags", "replicates", "regions")
#: The dataset's own numbers a text may name, besides the lexicon's words.
DATA_SLOTS = ("n_images", "n_cells", "n_features", "feature_examples", "coord_unit")
WORD_SLOTS = frozenset(lexicon.words(lexicon.DEFAULT))
LIVE_FIELDS = ("label", "groups")
#: Check quality's slide effect check (`pp.detectBatchEffect`), as the `slide_effect` predicate reads it.
SLIDE_VERDICTS = ("strong", "some", "none", "not assessed")
SLIDE_RECOMMENDATIONS = ("integrate", "per_image_gates", "keep_image_factor", "none")

MODULE_KEYS = {"id", "tool", "title", "summary", "done_when", "steps", "intro"}
#: A module's `intro:` block, shown once before its step in a guided analysis.
INTRO_KEYS = ("what", "why", "how")
STEP_KEYS = {"id", "title", "host", "target", "text", "variants", "complete", "bind", "advance", "prefer", "docs",
             "when"}
TARGET_KEYS = {"anchor", "tool", "cell", "field", "panel", "section", "which", "guide", "opens", "selector"}
GUIDE_KEYS = {"id", "title", "summary", "version", "applies", "when", "docs", "stages"}
STAGE_KEYS = {"id", "title", "summary", "module", "choose", "requires", "when", "optional"}
OPTION_KEYS = {"id", "title", "summary", "module", "recommend_when"}

OPS = ("start", "set_current", "mark", "unmark", "choose", "bind", "push", "pop", "hide", "exit", "restart",
       "offered")
MARKS = _guides.MARKS
MARKED_BY = _guides.MARKED_BY

_ID = re.compile(r"^[A-Za-z0-9_-]+$")
_MODULE_ID = re.compile(r"^[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)*$")
_SLOT = re.compile(r"\{([^{}]*)\}")
_STATIC = re.compile(r"\{(\w+)\}")
_LIVE = re.compile(r"\{@([A-Za-z0-9_-]+)\.(label|groups)\}")
_LIVE_OK = re.compile(r"^@([A-Za-z0-9_-]+)\.(label|groups)$")

TOOL_PREFIX = "tool:"


class UnknownGuide(KeyError):
    pass


# -- reading and checking ----------------------------------------------------------------------------------------


_cache: dict = {"key": None, "value": None}
_cache_lock = threading.Lock()


def _files():
    base = Path(GUIDES_DIR)
    guides = sorted(base.glob("*.yaml")) if base.is_dir() else []
    modules = sorted((base / "modules").glob("*.yaml")) if (base / "modules").is_dir() else []
    return guides, modules


def _stamp(paths):
    out = []
    for p in paths:
        try:
            out.append((str(p), p.stat().st_mtime_ns))
        except OSError:
            continue
    return tuple(out)


def _unbool_keys(value):
    """PyYAML reads a bare `on:` key as True (YAML 1.1); the schema means the word."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key is True:
                key = "on"
            elif key is False:
                key = "off"
            out[key] = _unbool_keys(item)
        return out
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


class _Checker(_guides.Checker):
    """The shared checker (`plexora.api.guides`) with the notebook's own vocabulary: its text slots, its
    url-only docs, and its predicates."""

    def text(self, value, at, live=None):
        """A string whose slots are known words, dataset numbers, or (with `live`, the module's step ids)
        `{@<step>.label|groups}`."""
        if value is None:
            return
        if not isinstance(value, str):
            self.err(f"{at} must be text")
            return
        for slot in _SLOT.findall(value):
            if slot in WORD_SLOTS or slot in DATA_SLOTS:
                continue
            m = _LIVE_OK.match(slot)
            if m and live is not None:
                if m.group(1) not in live:
                    self.err(f"{at}: {{{slot}}} names no step of this module")
                continue
            self.err(f"{at}: unknown slot {{{slot}}}")

    def docs(self, value, at):
        if value is None:
            return
        if not isinstance(value, list):
            self.err(f"{at} must be a list")
            return
        for i, doc in enumerate(value):
            if self.keys(doc, {"label", "url"}, ("label", "url"), f"{at}[{i}]"):
                if not isinstance(doc.get("label"), str) or not isinstance(doc.get("url"), str):
                    self.err(f"{at}[{i}]: label and url are text")
                elif not doc["url"].startswith(("https://", "http://")):
                    self.err(f"{at}[{i}]: url must be http(s)")

    def pred(self, p, at, local=None, refs_global=None):
        """A predicate of the closed vocabulary. `local`: the module's step ids (for `@ref` and `progress`)."""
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
                self.pred(item, f"{where}[{i}]", local, refs_global)
        elif kind == "not":
            self.pred(arg, where, local, refs_global)
        elif kind == "mode":
            if not isinstance(arg, list) or not arg or any(m not in _facts.MODES for m in arg):
                self.err(f"{where} must list modes of {', '.join(_facts.MODES)}")
        elif kind == "images":
            self._numbers(arg, {"min", "max"}, where)
        elif kind == "samples":
            self._numbers(arg, {"groups_min", "per_group_min"}, where)
        elif kind == "feature":
            if self.keys(arg, {"any"}, ("any",), where):
                if not isinstance(arg["any"], list) or not all(isinstance(x, str) for x in arg["any"]):
                    self.err(f"{where}.any must be a list of names")
        elif kind in ("layer", "obsm"):
            if not isinstance(arg, str) or not arg:
                self.err(f"{where} must be a name")
        elif kind == "column":
            if self.keys(arg, {"role", "name"}, (), where):
                if len(arg) != 1:
                    self.err(f"{where} takes one of role or name")
                elif "role" in arg and arg["role"] not in ROLES:
                    self.err(f"{where}: unknown role {arg['role']!r}")
                elif "name" in arg and not isinstance(arg["name"], str):
                    self.err(f"{where}.name must be text")
        elif kind == "tool":
            if self.keys(arg, {"id", "is"}, ("id", "is"), where):
                if arg.get("id") not in tools.TOOLS:
                    self.err(f"{where}: unknown tool {arg.get('id')!r}")
                if arg.get("is") not in TOOL_STATES:
                    self.err(f"{where}.is must be one of {', '.join(TOOL_STATES)}")
        elif kind == "cell":
            if self.keys(arg, {"tool", "ref", "is", "param", "source_role", "source_role_not"}, ("is",), where):
                for key in ("source_role", "source_role_not"):
                    if key in arg and arg[key] not in ROLES:
                        self.err(f"{where}: unknown {key} {arg[key]!r}")
                if ("tool" in arg) == ("ref" in arg):
                    self.err(f"{where} takes one of tool or ref")
                if "tool" in arg and arg["tool"] not in tools.TOOLS:
                    self.err(f"{where}: unknown tool {arg['tool']!r}")
                if "ref" in arg:
                    self.ref(arg["ref"], f"{where}.ref", local)
                if arg.get("is") not in CELL_STATES:
                    self.err(f"{where}.is must be one of {', '.join(CELL_STATES)}")
                if "param" in arg and (not isinstance(arg["param"], dict) or not arg["param"]):
                    self.err(f"{where}.param must be a mapping of setting to value")
        elif kind == "gates":
            if self.keys(arg, {"min", "features", "all"}, (), where):
                if not arg:
                    self.err(f"{where} takes min, features or all")
                if "all" in arg and not isinstance(arg["all"], bool):
                    self.err(f"{where}.all must be true or false")
                if "min" in arg and (not isinstance(arg["min"], int) or isinstance(arg["min"], bool)):
                    self.err(f"{where}.min must be a whole number")
                if "features" in arg and (not isinstance(arg["features"], list)
                                          or not all(isinstance(x, str) for x in arg["features"])):
                    self.err(f"{where}.features must be a list of names")
        elif kind == "slide_effect":
            if self.keys(arg, {"verdict", "recommendation"}, (), where):
                if not arg:
                    self.err(f"{where} takes verdict or recommendation")
                for key, allowed in (("verdict", SLIDE_VERDICTS), ("recommendation", SLIDE_RECOMMENDATIONS)):
                    if key in arg and (not isinstance(arg[key], list) or not arg[key]
                                       or any(v not in allowed for v in arg[key])):
                        self.err(f"{where}.{key} must list values of {', '.join(allowed)}")
        elif kind == "progress":
            if self.keys(arg, {"step", "is"}, ("step", "is"), where):
                step = arg.get("step")
                if not isinstance(step, str) or not step:
                    self.err(f"{where}.step must be a step id")
                elif "/" in step:
                    if refs_global is not None:
                        refs_global.append((step, where))
                elif local is None:
                    self.err(f"{where}.step must be a global step id here (<stage>/<module>/<step>)")
                elif step not in local:
                    self.err(f"{where}.step names no step of this module: {step!r}")
                if arg.get("is") not in MARKS:
                    self.err(f"{where}.is must be done or skipped")
        else:
            self.err(f"{at}: unknown predicate {kind!r}")

    def ref(self, value, at, local):
        if not isinstance(value, str) or not value.startswith("@"):
            self.err(f"{at} must be @<step>")
        elif local is None or value[1:] not in local:
            self.err(f"{at}: {value} names no step of this module")


def _check_module(raw, name):
    c = _Checker(f"modules/{name}")
    if not c.keys(raw, MODULE_KEYS, ("id", "title", "steps"), "module"):
        return c.errors
    if not isinstance(raw.get("id"), str) or not _MODULE_ID.match(raw["id"]):
        c.err("id must be letters, digits, - _ and .")
    if "tool" in raw and raw["tool"] not in tools.TOOLS:
        c.err(f"unknown tool {raw['tool']!r}")
    c.text(raw.get("title"), "title")
    c.text(raw.get("summary"), "summary")
    intro = raw.get("intro")
    if intro is not None and c.keys(intro, set(INTRO_KEYS), INTRO_KEYS, "intro"):
        # The guided workflow's step intro: what the step does, why it
        # matters, what to do. Plain text with the lexicon's words.
        for key in INTRO_KEYS:
            c.text(intro.get(key), f"intro.{key}")
    steps = raw.get("steps")
    if not isinstance(steps, list) or not steps:
        c.err("steps must be a non-empty list")
        return c.errors
    local = [s.get("id") for s in steps if isinstance(s, dict)]
    if len(set(local)) != len(local):
        c.err("step ids are not unique")
    for i, step in enumerate(steps):
        at = f"steps[{i}]"
        if not c.keys(step, STEP_KEYS, ("id", "title", "text"), at):
            continue
        at = f"steps[{step.get('id')}]"
        if not isinstance(step.get("id"), str) or not _ID.match(step["id"]):
            c.err(f"{at}: id must be letters, digits, - and _")
        c.text(step.get("title"), f"{at}.title", local)
        if step.get("host", "scimap.notebook") not in HOSTS:
            c.err(f"{at}.host must be one of {', '.join(HOSTS)}")
        target = step.get("target")
        if target is not None and c.keys(target, TARGET_KEYS, ("anchor",), f"{at}.target"):
            if target.get("anchor") not in ANCHORS:
                c.err(f"{at}.target: unknown anchor {target.get('anchor')!r}")
            if "tool" in target and target["tool"] not in tools.TOOLS:
                c.err(f"{at}.target: unknown tool {target['tool']!r}")
            if "cell" in target:
                c.ref(target["cell"], f"{at}.target.cell", local)
            for key in TARGET_KEYS - {"anchor", "tool", "cell"}:
                if key in target and not isinstance(target[key], str):
                    c.err(f"{at}.target.{key} must be text")
        _check_text(c, step.get("text"), f"{at}.text", local)
        variants = step.get("variants")
        if variants is not None:
            if not isinstance(variants, list):
                c.err(f"{at}.variants must be a list")
            else:
                for j, variant in enumerate(variants):
                    if c.keys(variant, {"when", "text"}, ("when", "text"), f"{at}.variants[{j}]"):
                        c.pred(variant["when"], f"{at}.variants[{j}].when", local)
                        _check_text(c, variant["text"], f"{at}.variants[{j}].text", local)
        complete = step.get("complete")
        if complete is not None and c.keys(complete, {"when", "on", "skip_when"}, (), f"{at}.complete"):
            if "when" in complete:
                c.pred(complete["when"], f"{at}.complete.when", local)
            if "skip_when" in complete:
                c.pred(complete["skip_when"], f"{at}.complete.skip_when", local)
            if "on" in complete and not isinstance(complete["on"], str):
                c.err(f"{at}.complete.on must be text (quote it in YAML)")
        bind = step.get("bind")
        if bind is not None and c.keys(bind, {"cell"}, ("cell",), f"{at}.bind"):
            rule = bind["cell"]
            if c.keys(rule, {"tool", "pick"}, ("tool",), f"{at}.bind.cell"):
                if rule.get("tool") not in tools.TOOLS:
                    c.err(f"{at}.bind.cell: unknown tool {rule.get('tool')!r}")
                if rule.get("pick", "new") not in ("new", "latest"):
                    c.err(f"{at}.bind.cell.pick must be new or latest")
        if step.get("advance", "auto") not in ("auto", "manual"):
            c.err(f"{at}.advance must be auto or manual")
        if "prefer" in step and not isinstance(step["prefer"], str):
            c.err(f"{at}.prefer must be text")
        c.docs(step.get("docs"), f"{at}.docs")
        if "when" in step:
            c.pred(step["when"], f"{at}.when", local)
    if "done_when" in raw:
        c.pred(raw["done_when"], "done_when", local)
    return c.errors


def _check_text(c, text, at, local):
    if c.keys(text, set(TEXT_SLOTS), (), at):
        for slot in TEXT_SLOTS:
            c.text(text.get(slot), f"{at}.{slot}", local)


def _check_guide(raw, name, modules, broken, pending=frozenset()):
    c = _Checker(f"{name}")
    if not c.keys(raw, GUIDE_KEYS, ("id", "title", "summary", "version", "stages"), "guide"):
        return c.errors, []
    gid = raw.get("id")
    if not isinstance(gid, str) or not _ID.match(gid) or gid == "state":
        c.err("id must be letters, digits, - and _ (and not 'state')")
    if not isinstance(raw.get("version"), (int, str)) or isinstance(raw.get("version"), bool):
        c.err("version must be a number or text")
    c.text(raw.get("title"), "title")
    c.text(raw.get("summary"), "summary")
    c.docs(raw.get("docs"), "docs")
    applies = raw.get("applies")
    if applies is not None and c.keys(applies, {"mode"}, (), "applies"):
        modes = applies.get("mode")
        if modes is not None and (not isinstance(modes, list) or any(m not in _facts.MODES for m in modes)):
            c.err(f"applies.mode must list modes of {', '.join(_facts.MODES)}")
    refs = []
    if "when" in raw:
        c.pred(raw["when"], "when", None, refs)
    stages = raw.get("stages")
    if not isinstance(stages, list) or not stages:
        c.err("stages must be a non-empty list")
        return c.errors, refs
    ids = [s.get("id") for s in stages if isinstance(s, dict)]
    if len(set(ids)) != len(ids):
        c.err("stage ids are not unique")

    def module_ok(mid, at):
        if mid in broken:
            c.err(f"{at}: module {mid!r} has errors")
        elif mid in pending:
            return
        elif mid not in modules:
            c.err(f"{at}: no module {mid!r}")

    for i, stage in enumerate(stages):
        if not c.keys(stage, STAGE_KEYS, ("id", "title"), f"stages[{i}]"):
            continue
        at = f"stages[{stage.get('id')}]"
        if not isinstance(stage.get("id"), str) or not _ID.match(stage["id"]):
            c.err(f"{at}: id must be letters, digits, - and _")
        c.text(stage.get("title"), f"{at}.title")
        c.text(stage.get("summary"), f"{at}.summary")
        if ("module" in stage) == ("choose" in stage):
            c.err(f"{at} takes one of module or choose")
        if "module" in stage:
            module_ok(stage["module"], at)
        choose = stage.get("choose")
        if choose is not None and c.keys(choose, {"prompt", "options"}, ("prompt", "options"), f"{at}.choose"):
            c.text(choose.get("prompt"), f"{at}.choose.prompt")
            options = choose.get("options")
            if not isinstance(options, list) or len(options) < 2:
                c.err(f"{at}.choose needs two options or more")
            else:
                oids = [o.get("id") for o in options if isinstance(o, dict)]
                if len(set(oids)) != len(oids):
                    c.err(f"{at}.choose: option ids are not unique")
                for j, option in enumerate(options):
                    oat = f"{at}.choose.options[{j}]"
                    if c.keys(option, OPTION_KEYS, ("id", "title", "module"), oat):
                        if not isinstance(option.get("id"), str) or not _ID.match(option["id"]):
                            c.err(f"{oat}: id must be letters, digits, - and _")
                        c.text(option.get("title"), f"{oat}.title")
                        c.text(option.get("summary"), f"{oat}.summary")
                        module_ok(option.get("module"), oat)
                        if "recommend_when" in option:
                            c.pred(option["recommend_when"], f"{oat}.recommend_when", None, refs)
        requires = stage.get("requires")
        if requires is not None:
            if not isinstance(requires, list) or any(r not in ids for r in requires):
                c.err(f"{at}.requires must list stages of this guide")
        if "when" in stage:
            c.pred(stage["when"], f"{at}.when", None, refs)
        if "optional" in stage and not isinstance(stage["optional"], bool):
            c.err(f"{at}.optional must be true or false")
    # `requires` must not loop.
    graph = {s.get("id"): [r for r in (s.get("requires") or []) if isinstance(r, str)]
             for s in stages if isinstance(s, dict) and isinstance(s.get("requires") or [], list)}
    state = {}

    def visit(node):
        state[node] = 1
        for nxt in graph.get(node, []):
            if state.get(nxt) == 1:
                return True
            if state.get(nxt) is None and visit(nxt):
                return True
        state[node] = 2
        return False

    for node in graph:
        if state.get(node) is None and visit(node):
            c.err("stages' requires form a cycle")
            break
    return c.errors, refs


#: Tools a module may teach before this Plexora has them: a module for one of these is left out quietly
#: while the tool is missing (no error), and a stage or option made of it drops out of every guide, so the
#: guide gains that route by itself when the tool lands. A tool here that is installed is checked as usual.
PENDING_TOOLS = frozenset({"gate", "outline"})


class _Catalogue:
    def __init__(self):
        self.guides = {}
        self.modules = {}
        self.pending = set()
        self.errors = []
        self.order = []


def _build() -> _Catalogue:
    out = _Catalogue()
    guide_files, module_files = _files()
    broken = set()
    for path in module_files:
        raw, problem = _parse(path)
        if problem:
            out.errors.append(f"modules/{problem}")
            continue
        mid = raw.get("id") if isinstance(raw, dict) else None
        tool = raw.get("tool") if isinstance(raw, dict) else None
        if tool in PENDING_TOOLS and tool not in tools.TOOLS and isinstance(mid, str):
            out.pending.add(mid)
            continue
        errors = _check_module(raw, path.name)
        if not errors and mid in out.modules:
            errors = [f"modules/{path.name}: module id {mid!r} is used twice"]
        if errors:
            out.errors.extend(errors)
            if isinstance(mid, str):
                broken.add(mid)
            continue
        out.modules[mid] = raw
    for mid in broken:
        out.modules.pop(mid, None)
    for path in guide_files:
        raw, problem = _parse(path)
        if problem:
            out.errors.append(problem)
            continue
        errors, refs = _check_guide(raw, path.name, out.modules, broken, out.pending)
        gid = raw.get("id") if isinstance(raw, dict) else None
        if not errors and gid in out.guides:
            errors = [f"{path.name}: guide id {gid!r} is used twice"]
        if not errors:
            known = {s["id"] for s in _expand(raw, out.modules)["steps"]}
            errors = [f"{path.name}: {where}: no step {step!r} in this guide" for step, where in refs
                      if step not in known]
        if errors:
            out.errors.extend(errors)
            continue
        out.guides[gid] = raw
        out.order.append(gid)
    for line in out.errors:
        log.warning("guide left out: %s", line)
    return out


def load() -> _Catalogue:
    """Every valid guide and module, read again when a file changes."""
    guide_files, module_files = _files()
    key = (str(GUIDES_DIR), _stamp(guide_files), _stamp(module_files))
    with _cache_lock:
        if _cache["key"] == key and _cache["value"] is not None:
            return _cache["value"]
    built = _build()
    with _cache_lock:
        _cache["key"], _cache["value"] = key, built
    return built


def validate_all() -> list:
    """Every error in the guides directory, read afresh; `[]` when every file is valid."""
    return list(_build().errors)


# -- expanding modules into a guide's steps ---------------------------------------------------------------------


def _rewrite_text(value, mapping):
    if not isinstance(value, str):
        return value
    return _LIVE.sub(lambda m: "{@%s.%s}" % (mapping.get(m.group(1), m.group(1)), m.group(2)), value)


def _rewrite_pred(p, mapping):
    if isinstance(p, bool) or not isinstance(p, dict):
        return p
    (kind, arg), = p.items()
    if kind in ("all", "any"):
        return {kind: [_rewrite_pred(x, mapping) for x in arg]}
    if kind == "not":
        return {kind: _rewrite_pred(arg, mapping)}
    if kind == "cell" and isinstance(arg.get("ref"), str):
        return {kind: {**arg, "ref": "@" + mapping.get(arg["ref"][1:], arg["ref"][1:])}}
    if kind == "progress" and "/" not in str(arg.get("step")):
        return {kind: {**arg, "step": mapping.get(arg["step"], arg["step"])}}
    return copy.deepcopy(p)


def _expand_module(module, prefix):
    """The module's steps under `<prefix>/<module>/<step>`, their references made global."""
    base = f"{prefix}/{module['id']}"
    mapping = {s["id"]: f"{base}/{s['id']}" for s in module["steps"]}
    steps = []
    for raw in module["steps"]:
        step = copy.deepcopy(raw)
        step["title"] = _rewrite_text(step.get("title"), mapping)
        step["text"] = {k: _rewrite_text(v, mapping) for k, v in (step.get("text") or {}).items()}
        for variant in step.get("variants") or []:
            variant["when"] = _rewrite_pred(variant["when"], mapping)
            variant["text"] = {k: _rewrite_text(v, mapping) for k, v in (variant.get("text") or {}).items()}
        if step.get("target") and isinstance(step["target"].get("cell"), str):
            step["target"]["cell"] = "@" + mapping.get(step["target"]["cell"][1:], step["target"]["cell"][1:])
        complete = step.get("complete") or {}
        for key in ("when", "skip_when"):
            if key in complete:
                complete[key] = _rewrite_pred(complete[key], mapping)
        if "when" in step:
            step["when"] = _rewrite_pred(step["when"], mapping)
        steps.append({"id": mapping[raw["id"]], "local": raw["id"], "module": module["id"], "def": step,
                      # Which steps of its tool are this module's (two stages sharing a tool): its done_when's roles.
                      "roles": cell_roles(module.get("done_when")), "module_tool": module.get("tool")})
    done_when = _rewrite_pred(module["done_when"], mapping) if "done_when" in module else None
    return steps, done_when


def _expand(raw, modules) -> dict:
    """A guide's stages with their modules expanded (no notebook involved): `{stages, steps}`."""
    stages, every = [], []
    for stage in raw.get("stages") or []:
        out = {"id": stage["id"], "def": stage, "module": None, "tool": None, "steps": [], "done_when": None,
               "options": None}
        if stage.get("module"):
            if stage["module"] not in modules:  # a pending tool's module: the stage waits for it
                continue
            module = modules[stage["module"]]
            out["module"] = module["id"]
            out["tool"] = module.get("tool")
            out["steps"], out["done_when"] = _expand_module(module, stage["id"])
            every.extend(out["steps"])
        else:
            out["options"] = []
            for option in stage["choose"]["options"]:
                if option["module"] not in modules:  # a pending tool's module
                    continue
                module = modules[option["module"]]
                steps, done_when = _expand_module(module, f"{stage['id']}.{option['id']}")
                out["options"].append({"id": option["id"], "def": option, "module": module["id"],
                                       "tool": module.get("tool"), "steps": steps, "done_when": done_when})
                every.extend(steps)
        stages.append(out)
    return {"stages": stages, "steps": every}


def _tool_guides(cat) -> dict:
    """`tool:<toolId>` for each tool a module teaches: that module as a guide of one stage (the first module
    with a tool wins)."""
    out = {}
    for mid, module in cat.modules.items():
        tool = module.get("tool")
        if not tool or f"{TOOL_PREFIX}{tool}" in out:
            continue
        out[f"{TOOL_PREFIX}{tool}"] = {"id": f"{TOOL_PREFIX}{tool}", "title": module.get("title"),
                                       "summary": module.get("summary") or "", "version": 1,
                                       "stages": [{"id": tool, "title": module.get("title"), "module": mid,
                                                   **({"summary": module["summary"]} if module.get("summary")
                                                      else {})}]}
    return out


def _definition(guide_id, cat=None):
    cat = cat or load()
    if guide_id in cat.guides:
        return cat.guides[guide_id], cat
    synthetic = _tool_guides(cat)
    if guide_id in synthetic:
        return synthetic[guide_id], cat
    raise UnknownGuide(guide_id)


def known(guide_id) -> bool:
    try:
        _definition(guide_id)
    except UnknownGuide:
        return False
    return True


# -- the notebook, as the predicates read it ---------------------------------------------------------------------


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class _Ctx:
    """One notebook as the evaluator sees it: the document, the working file, and the view's availability,
    roles, data type and step states (`notebooks.guide_bits`)."""

    def __init__(self, document, work, bits, entry=None, progress=None):
        bits = bits or {}
        self.document = document or {}
        self.work = work or {}
        self.availability = bits.get("availability") or {}
        self.roles = bits.get("roles")
        if self.roles is None:
            self.roles = tools.column_roles(self.document, self.work)
        self.data_type = bits.get("data_type") or {}
        self.cells = list(bits.get("cells") or self.document.get("cells") or [])
        self.by_id = {c["id"]: c for c in self.cells}
        self.order = {c["id"]: i for i, c in enumerate(self.cells)}
        self.entry = entry or {}
        self.progress = progress or {}
        self.bindings = {}
        self.current = None       # the step a cell predicate prefers the binding of
        self._gates = None
        self._samples = None

    # -- facts

    @property
    def mode(self):
        return self.data_type.get("mode") or self.work.get("data_mode") or None

    def n_images(self):
        images = self.work.get("images")
        if images:
            return len(images)
        return len((self.document.get("context") or {}).get("projects") or []) or 1

    def n_cells(self):
        n = self.work.get("n_cells")
        return int(n) if _number(n) else None

    def markers(self):
        return [str(m) for m in self.work.get("markers") or []]

    def n_features(self):
        if self.markers():
            return len(self.markers())
        n = self.data_type.get("n_features") or self.work.get("n_features")
        return int(n) if _number(n) else None

    def gates(self):
        if self._gates is None:
            from plexora.plugins.scimap.server import gates

            try:
                self._gates = gates.state(self.document)
            except Exception:  # noqa: BLE001 -- no gating store, no gates
                self._gates = {}
        return self._gates

    def gate_progress(self):
        """`gates.progress`: every marker the analysis uses gated in every project (the viewer route)."""
        if getattr(self, "_gate_progress", None) is None:
            from plexora.plugins.scimap.server import gates

            try:
                self._gate_progress = gates.progress(self.document, self.work)
            except Exception:  # noqa: BLE001 -- no gating store, nothing gated
                self._gate_progress = {"done": False, "gated": 0, "total": 0, "text": ""}
        return self._gate_progress

    def slide_effect(self):
        """Check quality's slide effect verdict (`slide.quality_finding`), or None."""
        from plexora.plugins.scimap.server import slide

        return slide.quality_finding({"cells": self.cells})[1]

    def sample_rows(self):
        if self._samples is None:
            try:
                from plexora.plugins.scimap.server import samples

                table = samples.get(self.document.get("context") or {}) or {}
            except Exception:  # noqa: BLE001
                table = {}
            self._samples = table
        return self._samples

    # -- steps

    def state_of(self, cell):
        if cell.get("state"):
            return cell["state"]
        run = cell.get("run") or {}
        status = run.get("status")
        if status == "done":
            return lineage.state(cell)
        if status in ("failed", "cancelled", "queued", "running"):
            return status
        return "idle"

    def shown(self, cell):
        from plexora.plugins.scimap.server.notebooks import _shown_run

        return _shown_run(cell)

    def created(self, cell):
        at = cell.get("created_at")
        return (at if _number(at) else 0, self.order.get(cell["id"], 0))


# -- predicates ---------------------------------------------------------------------------------------------------


def _same(a, b):
    if _number(a) and _number(b):
        return abs(float(a) - float(b)) < 1e-9
    return a == b


def _param_of(cell, name):
    params = cell.get("params") or {}
    if name in params:
        return params[name]
    for field in tools.TOOLS.get(cell.get("tool"), {}).get("fields", []):
        if field["name"] == name:
            return field.get("default")
    return None


def _source_read(ctx, cell):
    """The column a step reads: what its run read, else its setting, else the column its form opens on
    (tools.default_choice). None when it reads none yet."""
    read = tools.ran_on(cell).get("source") or _param_of(cell, "source")
    if not read:
        field = next((f for f in tools.TOOLS.get(cell.get("tool"), {}).get("fields") or ()
                      if f["name"] == "source"), None)
        if field is not None:
            choices = tools.columns_for(field.get("role"), ctx.roles, ctx.work)
            read = tools.default_choice(field.get("role"), choices, ctx.roles, ctx.document,
                                        exclude=tools.own_outputs(cell), tool=cell.get("tool"),
                                        cell_id=cell.get("id"))
    return read


def role_ok(ctx, cell, source_role=None, source_role_not=None) -> bool:
    """Whether the column `cell` reads has the role `source_role` (Name groups on the neighborhoods, not on
    the clusters) and not the role `source_role_not` (Cell composition of the cell types, not of the
    neighborhoods). A step that reads nothing yet has no role: it fails `source_role` and passes
    `source_role_not`."""
    if not source_role and not source_role_not:
        return True
    read = _source_read(ctx, cell)
    if source_role and (not read or read not in set(tools.columns_for(source_role, ctx.roles, ctx.work))):
        return False
    if source_role_not and read and read in set(tools.columns_for(source_role_not, ctx.roles, ctx.work)):
        return False
    return True


def cell_roles(done_when) -> tuple:
    """`(source_role, source_role_not)` of a module whose done_when is one cell predicate, else `(None, None)`:
    which steps of its tool are this module's when two stages share a tool."""
    arg = (done_when or {}).get("cell") if isinstance(done_when, dict) and len(done_when) == 1 else None
    if not isinstance(arg, dict):
        return None, None
    return arg.get("source_role"), arg.get("source_role_not")


def _cell_is(ctx, cell, is_, param, source_role=None, source_role_not=None):
    if param and not all(_same(_param_of(cell, k), v) for k, v in param.items()):
        return False
    if not role_ok(ctx, cell, source_role, source_role_not):
        return False
    if is_ == "present":
        return True
    if is_ == "result":
        return ctx.shown(cell) is not None
    return ctx.state_of(cell) == is_


def _basis(ctx, cell):
    run = ctx.shown(cell) or (cell.get("run") or {})
    return {"cell_id": cell["id"], "run_id": run.get("run_id")}


def evaluate(p, ctx) -> tuple:
    """`(truth, basis)`: basis `{cell_id, run_id}` of the step that made a cell predicate true, else None."""
    if isinstance(p, bool):
        return p, None
    (kind, arg), = p.items()
    if kind == "all":
        basis = None
        for item in arg:
            ok, b = evaluate(item, ctx)
            if not ok:
                return False, None
            basis = basis or b
        return True, basis
    if kind == "any":
        for item in arg:
            ok, b = evaluate(item, ctx)
            if ok:
                return True, b
        return False, None
    if kind == "not":
        return (not evaluate(arg, ctx)[0]), None
    if kind == "mode":
        return (ctx.mode or lexicon.DEFAULT) in arg, None
    if kind == "images":
        n = ctx.n_images()
        return (n >= arg.get("min", 0) and ("max" not in arg or n <= arg["max"])), None
    if kind == "feature":
        have = {m.lower() for m in ctx.markers()}
        return any(str(x).lower() in have for x in arg.get("any") or []), None
    if kind == "layer":
        return arg in (ctx.work.get("layers") or []), None
    if kind == "obsm":
        return arg in (ctx.work.get("obsm") or []), None
    if kind == "samples":
        return _samples_ok(ctx, arg.get("groups_min", 2), arg.get("per_group_min", 1)), None
    if kind == "column":
        if "name" in arg:
            return arg["name"] in {c.get("name") for c in ctx.work.get("columns") or []}, None
        return bool(tools.columns_for(arg["role"], ctx.roles, ctx.work)), None
    if kind == "tool":
        av = ctx.availability.get(arg["id"])
        if av is None:
            return False, None
        listed = not av.get("hidden")
        if arg["is"] == "listed":
            return listed, None
        if arg["is"] == "enabled":
            return bool(listed and av.get("enabled")), None
        return bool(listed and not av.get("enabled")), None
    if kind == "cell":
        return _cell_pred(ctx, arg)
    if kind == "gates":
        have = ctx.gates()
        if "min" in arg and len(have) < arg["min"]:
            return False, None
        if arg.get("all") and not ctx.gate_progress().get("done"):
            return False, None
        return all(f in have for f in arg.get("features") or []), None
    if kind == "progress":
        mark = ((ctx.entry.get("steps") or {}).get(arg["step"]) or {}).get("s")
        return mark == arg["is"], None
    if kind == "slide_effect":
        found = ctx.slide_effect()
        if not found:
            return False, None
        ok = all(found.get(key) in arg[key] for key in ("verdict", "recommendation") if key in arg)
        return ok, None
    return False, None


def _cell_pred(ctx, arg):
    is_, param = arg["is"], arg.get("param")
    role = (arg.get("source_role"), arg.get("source_role_not"))
    if "ref" in arg:
        cell = ctx.by_id.get(ctx.bindings.get(arg["ref"][1:]))
        if cell is None or not _cell_is(ctx, cell, is_, param, *role):
            return False, None
        return True, _basis(ctx, cell)
    candidates = [c for c in ctx.cells if c.get("tool") == arg["tool"]]
    preferred = ctx.by_id.get(ctx.bindings.get(ctx.current)) if ctx.current else None
    if preferred is not None and preferred.get("tool") == arg["tool"] and _cell_is(ctx, preferred, is_, param, *role):
        return True, _basis(ctx, preferred)
    for cell in sorted(candidates, key=ctx.created, reverse=True):
        if _cell_is(ctx, cell, is_, param, *role):
            return True, _basis(ctx, cell)
    return False, None


def _samples_ok(ctx, groups_min, per_group_min):
    table = ctx.sample_rows()
    rows = table.get("rows") or {}
    for column in table.get("columns") or []:
        counts = {}
        for values in rows.values():
            value = str((values or {}).get(column) or "").strip()
            if value:
                counts[value] = counts.get(value, 0) + 1
        if len(counts) >= groups_min and counts and min(counts.values()) >= per_group_min:
            return True
    return False


def _truth(p, ctx):
    return evaluate(p, ctx)[0]


# -- resolving a guide for one notebook --------------------------------------------------------------------------


def _hidden(ctx, tool):
    return bool(tool and (ctx.availability.get(tool) or {}).get("hidden"))


def _examples(ctx):
    names = [m for m in ctx.markers() if not tools.NUCLEAR.search(m)] or ctx.markers()
    names = names[:3]
    if not names:
        return lexicon.words(ctx.mode)["features"]
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + " and " + names[-1]


def _slots(ctx) -> dict:
    """Every static slot for this notebook: the lexicon's words and the dataset's numbers."""
    table = dict(lexicon.words(ctx.mode))
    n_cells, n_features = ctx.n_cells(), ctx.n_features()
    unit = {"px": "pixels", "um": "µm"}.get(str(ctx.work.get("coordinate_unit") or ctx.data_type.get("coordinate_unit")
                                                 or "px"), "pixels")
    table.update(n_images=f"{ctx.n_images():,}", n_cells=f"{n_cells:,}" if n_cells is not None else "the",
                 n_features=f"{n_features:,}" if n_features is not None else "the",
                 feature_examples=_examples(ctx), coord_unit=unit)
    return table


def _fill(value, table):
    if isinstance(value, str) and "{" in value:
        return _STATIC.sub(lambda m: table.get(m.group(1), m.group(0)), value)
    return value


def _resolved_step(entry, ctx, table, module_tool):
    raw = entry["def"]
    text = {slot: "" for slot in TEXT_SLOTS}
    text.update({k: v for k, v in (raw.get("text") or {}).items() if v is not None})
    for variant in raw.get("variants") or []:
        if _truth(variant["when"], ctx):
            text.update({k: v for k, v in (variant.get("text") or {}).items() if v is not None})
    target = None
    if raw.get("target"):
        target = dict(raw["target"])
        anchor = target.get("anchor", "")
        if module_tool and "tool" not in target and "cell" not in target and (anchor == "tool"
                                                                                or anchor.startswith("cell")):
            target["tool"] = module_tool
    complete = raw.get("complete") or {}
    has_when = "when" in complete
    return {"id": entry["id"], "title": _fill(raw.get("title") or "", table),
            "host": raw.get("host", "scimap.notebook"), "target": target,
            "text": {k: _fill(v, table) for k, v in text.items()},
            "complete": {"has_when": has_when, "on": complete.get("on"), "skip_when": "skip_when" in complete},
            "advance": raw.get("advance") or ("auto" if has_when else "manual"),
            "prefer": raw.get("prefer"), "docs": [dict(d) for d in raw.get("docs") or []]}


def _kept_steps(steps, ctx):
    return [s for s in steps if "when" not in s["def"] or _truth(s["def"]["when"], ctx)]


def _plan(guide_id, ctx, cat=None):
    """The guide for this notebook: its definition, expansion and which stages, options and steps are kept."""
    raw, cat = _definition(guide_id, cat)
    expanded = _expand(raw, cat.modules)
    stages = []
    for stage in expanded["stages"]:
        if "when" in stage["def"] and not _truth(stage["def"]["when"], ctx):
            continue
        if stage["options"] is None:
            if _hidden(ctx, stage["tool"]):
                continue
            stages.append({**stage, "steps": _kept_steps(stage["steps"], ctx)})
        else:
            options = [{**o, "steps": _kept_steps(o["steps"], ctx)} for o in stage["options"]
                       if not _hidden(ctx, o["tool"])]
            if not options:
                continue
            stages.append({**stage, "options": options})
    return raw, expanded, stages


def _ctx(document, work, bits, progress, guide_id):
    progress = normal(progress)
    entry = progress["guides"].get(guide_id) or {}
    return _Ctx(document, work, bits, entry, progress)


def resolve(guide_id, document, work, view_bits, progress=None) -> dict:
    """The guide as the page draws it for this notebook (the "Resolved guide" shape)."""
    ctx = _ctx(document, work, view_bits, progress, guide_id)
    raw, _expanded, stages = _plan(guide_id, ctx)
    _bind(ctx, stages)
    table = _slots(ctx)
    kept = {s["id"] for s in stages}
    out = []
    for stage in stages:
        d = stage["def"]
        item = {"id": stage["id"], "title": _fill(d.get("title") or "", table),
                "summary": _fill(d.get("summary") or "", table), "optional": bool(d.get("optional")),
                "requires": [r for r in d.get("requires") or [] if r in kept], "steps": [], "choose": None}
        if stage["options"] is None:
            item["steps"] = [_resolved_step(s, ctx, table, stage["tool"]) for s in stage["steps"]]
        else:
            choose = d["choose"]
            item["choose"] = {"prompt": _fill(choose.get("prompt") or "", table), "options": [
                {"id": o["id"], "title": _fill(o["def"].get("title") or "", table),
                 "summary": _fill(o["def"].get("summary") or "", table),
                 "steps": [_resolved_step(s, ctx, table, o["tool"]) for s in o["steps"]]}
                for o in stage["options"]]}
        out.append(item)
    resolved = {"id": raw["id"], "title": _fill(raw.get("title") or "", table),
                "summary": _fill(raw.get("summary") or "", table), "version": raw.get("version"),
                "docs": [dict(d) for d in raw.get("docs") or []], "stages": out}
    resolved["plan"] = _signature(resolved)
    return resolved


def _signature(resolved) -> str:
    """What the page holds of a resolved guide, in a dozen characters: a stage that appears once the data
    allows it (Find markers after clustering) or wording that follows the data changes it, and the page,
    seeing a state with another `plan`, loads the guide again."""
    body = json.dumps({k: v for k, v in resolved.items() if k != "plan"}, sort_keys=True, default=str)
    return hashlib.sha1(body.encode("utf-8")).hexdigest()[:12]


# -- where the notebook is in a guide ----------------------------------------------------------------------------


def _all_steps(stages):
    for stage in stages:
        if stage["options"] is None:
            yield from stage["steps"]
        else:
            for option in stage["options"]:
                yield from option["steps"]


def _bind(ctx, stages):
    """Each step's cell: the stored binding while that cell exists, else the step's `bind` rule (`new`: the
    newest step of the tool added since the guide started, else the newest; `latest`: the newest)."""
    stored = ctx.entry.get("bindings") or {}
    started = ctx.entry.get("started")
    started_s = started / 1000.0 if _number(started) and started > 1e11 else started
    out = {}
    for step in _all_steps(stages):
        cid = stored.get(step["id"])
        if cid in ctx.by_id:
            out[step["id"]] = cid
            continue
        rule = (step["def"].get("bind") or {}).get("cell")
        if not rule:
            continue
        roles = step.get("roles") or (None, None)
        of_tool = sorted((c for c in ctx.cells if c.get("tool") == rule["tool"]
                          and (rule["tool"] != step.get("module_tool") or role_ok(ctx, c, *roles))),
                         key=ctx.created, reverse=True)
        if not of_tool:
            continue
        pick = None
        if rule.get("pick", "new") == "new" and _number(started_s):
            pick = next((c for c in of_tool if _number(c.get("created_at")) and c["created_at"] >= started_s), None)
        out[step["id"]] = (pick or of_tool[0])["id"]
    ctx.bindings = out
    return out


def _own_cell(ctx, step):
    cid = ctx.bindings.get(step["id"])
    if cid is None:
        ref = (step["def"].get("target") or {}).get("cell")
        if isinstance(ref, str) and ref.startswith("@"):
            cid = ctx.bindings.get(ref[1:])
    return ctx.by_id.get(cid) if cid else None


def _label_of(ctx, cell):
    run = ctx.shown(cell) or {}
    return (run.get("effective") or {}).get("label")


def _groups(ctx, column):
    for c in ctx.work.get("columns") or []:
        if c.get("name") == column and c.get("kind") == "category":
            return len(c.get("categories") or []) or int(c.get("n") or 0)
    return None


def _stage_steps(stage):
    return list(_all_steps([stage]))


def _module_done(ctx, done_when, steps):
    if done_when is not None:
        return _truth(done_when, ctx)
    marks = ctx.entry.get("steps") or {}
    if not steps:
        return False
    for step in steps:
        mark = (marks.get(step["id"]) or {}).get("s")
        if mark in MARKS:
            continue
        when = (step["def"].get("complete") or {}).get("when")
        if when is None or not _truth(when, ctx):
            return False
    return True


def state(guide_id, document, work, view_bits, progress) -> dict:
    """Every step's and stage's standing in this notebook now (the "State" shape)."""
    progress = normal(progress)
    ctx = _ctx(document, work, view_bits, progress, guide_id)
    _raw, _expanded, stages = _plan(guide_id, ctx)
    _bind(ctx, stages)
    steps = {}
    for step in _all_steps(stages):
        complete = step["def"].get("complete") or {}
        ctx.current = step["id"]
        met, basis = evaluate(complete["when"], ctx) if "when" in complete else (False, None)
        skip = _truth(complete["skip_when"], ctx) if "skip_when" in complete else False
        cell = _own_cell(ctx, step)
        steps[step["id"]] = {"met": bool(met), "skip": bool(skip),
                             "failed": bool(cell is not None and ctx.state_of(cell) == "failed"),
                             "basis": basis if met else None}
    ctx.current = None
    tool_stage = {}
    for stage in stages:
        for tool in ([stage["tool"]] if stage["options"] is None else [o["tool"] for o in stage["options"]]):
            if tool:
                tool_stage.setdefault(tool, stage["id"])
    choices = ctx.entry.get("choices") or {}
    out_stages = {}
    for stage in stages:
        options = {}
        if stage["options"] is None:
            tool = stage["tool"]
            done = _module_done(ctx, stage["done_when"], stage["steps"])
        else:
            for option in stage["options"]:
                rec = option["def"].get("recommend_when")
                options[option["id"]] = {"done": _module_done(ctx, option["done_when"], option["steps"]),
                                         "recommended": bool(rec is not None and _truth(rec, ctx))}
            chosen = choices.get(stage["id"])
            if chosen not in options:
                chosen = (next((k for k, v in options.items() if v["done"]), None)
                          or next((k for k, v in options.items() if v["recommended"]), None)
                          or next(iter(options)))
            tool = next(o["tool"] for o in stage["options"] if o["id"] == chosen)
            done = options[chosen]["done"]
        av = ctx.availability.get(tool) if tool else None
        available = True if av is None else bool(av.get("enabled"))
        reason = "" if available or av is None else (av.get("reason") or "")
        link = (av or {}).get("link") if not available else None
        outdated, why = False, ""
        for step in _stage_steps(stage):
            cell = _own_cell(ctx, step)
            if cell is not None and ctx.state_of(cell) == "outdated":
                outdated, why = True, ((lineage.stale(cell) or {}).get("reason") or "")
                break
        out_stages[stage["id"]] = {"available": available, "reason": reason,
                                   "link_stage": tool_stage.get(link) if link else None, "done": bool(done),
                                   "outdated": outdated, "outdated_reason": why, "options": options}
    live = {}
    for step_id, cell_id in ctx.bindings.items():
        label = _label_of(ctx, ctx.by_id[cell_id])
        if label:
            live[f"{step_id}.label"] = label
            groups = _groups(ctx, label)
            if groups is not None:
                live[f"{step_id}.groups"] = groups
    mode = ctx.mode
    return {"rev": progress.get("rev", 0), "guide": guide_id,
            "facts": {"mode": mode, "chip": ctx.data_type.get("chip"), "n_cells": ctx.n_cells(),
                      "n_images": ctx.n_images(), "n_features": ctx.n_features(),
                      "feature_word": lexicon.words(mode)["feature"]},
            "steps": steps, "stages": out_stages,
            "cells": {c["id"]: {"state": ctx.state_of(c), "tool": c.get("tool")} for c in ctx.cells},
            "bindings": dict(ctx.bindings), "live": live,
            "plan": resolve(guide_id, document, work, view_bits, progress)["plan"]}


# -- the catalogue -------------------------------------------------------------------------------------------------


def _applies(raw, ctx):
    modes = (raw.get("applies") or {}).get("mode")
    if modes and (ctx.mode or lexicon.DEFAULT) not in modes:
        return False
    return "when" not in raw or _truth(raw["when"], ctx)


def _resume(entry, stages):
    if not entry:
        return None
    marks = entry.get("steps") or {}
    choices = entry.get("choices") or {}
    ids = []
    for stage in stages:
        if stage["options"] is None:
            ids.extend(s["id"] for s in stage["steps"])
        else:
            option = next((o for o in stage["options"] if o["id"] == choices.get(stage["id"])), stage["options"][0])
            ids.extend(s["id"] for s in option["steps"])
    return {"done": sum(1 for i in ids if (marks.get(i) or {}).get("s") in MARKS), "total": len(ids)}


def catalog(document, work, view_bits, progress) -> dict:
    """`{guides: [{id, title, summary, recommended, resume, status}], tools: {toolId: {guide, stage}}}`: the
    guides that fit this data, and the tools with a single-tool tutorial (offered from a step's menu)."""
    progress = normal(progress)
    cat = load()
    ctx = _Ctx(document, work, view_bits, {}, progress)
    table = _slots(ctx)
    listed = []
    for gid in cat.order:
        raw = cat.guides[gid]
        try:
            if not _applies(raw, ctx):
                continue
            entry = progress["guides"].get(gid) or {}
            ctx.entry = entry
            _raw, _expanded, stages = _plan(gid, ctx, cat)
        except Exception:  # noqa: BLE001 -- one guide that cannot be read is left out
            log.exception("guide %s", gid)
            continue
        if not stages:
            continue
        listed.append((gid, raw, stages, entry))
    # The one to offer first: the longest guide written for this kind of data.
    mode = ctx.mode or lexicon.DEFAULT
    named = [(len(stages), -i, gid) for i, (gid, raw, stages, _e) in enumerate(listed)
             if mode in ((raw.get("applies") or {}).get("mode") or [])]
    best = max(named)[2] if named else (listed[0][0] if listed else None)
    guides = [{"id": gid, "title": _fill(raw.get("title") or "", table),
               "summary": _fill(raw.get("summary") or "", table), "recommended": gid == best,
               "resume": _resume(entry, stages), "status": entry.get("status") if entry else None}
              for gid, raw, stages, entry in listed]
    tool_map = {}
    for gid, raw in _tool_guides(cat).items():
        tool = gid[len(TOOL_PREFIX):]
        if _hidden(ctx, tool):
            continue
        tool_map[tool] = {"guide": gid, "stage": tool}
    return {"guides": guides, "tools": tool_map}


# -- progress -------------------------------------------------------------------------------------------------------


def _empty_entry():
    return _guides.empty_entry()


def normal(progress) -> dict:
    """Stored progress in its full shape, whatever was stored."""
    p = progress if isinstance(progress, dict) else {}
    out = {"rev": int(p.get("rev") or 0), "active": p.get("active") or None, "hidden": bool(p.get("hidden")),
           "auto_offered": bool(p.get("auto_offered")), "guides": {}}
    for gid, entry in (p.get("guides") or {}).items():
        if isinstance(entry, dict):
            out["guides"][gid] = {**_empty_entry(), **entry}
    return out


def progress_of(notebook_id) -> dict:
    return normal(store.get_meta(notebook_id, "guide"))


def _now_ms():
    return time.time() * 1000.0


def _need(op, key, kind=str):
    value = op.get(key)
    if not isinstance(value, kind) or (kind is str and not value):
        raise RunError("invalid_input", f"{op.get('op')} needs {key}")
    return value


def _invalid(text):
    raise RunError("invalid_input", text)


def _check_ops(ops):
    if not isinstance(ops, list):
        raise RunError("invalid_input", "expected a list of operations")
    for op in ops:
        if not isinstance(op, dict) or op.get("op") not in OPS:
            raise RunError("invalid_input", f"unknown operation {(op or {}).get('op') if isinstance(op, dict) else op!r}")
        kind = op["op"]
        if kind not in ("hide", "offered"):
            gid = _need(op, "guide")
            if not known(gid):
                raise UnknownGuide(gid)
        _guides.check_entry_op(op, _invalid)
        if kind == "hide" and not isinstance(op.get("hidden"), bool):
            raise RunError("invalid_input", "hide needs hidden: true or false")


def _start_at_cell(guide_id, entry, cell_id, document):
    """Bind every step of the stage that teaches this cell's tool to it, and start there."""
    cell = next((c for c in (document or {}).get("cells") or [] if c.get("id") == cell_id), None)
    if cell is None:
        return
    raw, cat = _definition(guide_id)
    for stage in _expand(raw, cat.modules)["stages"]:
        groups = ([(None, stage["tool"], stage["steps"])] if stage["options"] is None
                  else [(o["id"], o["tool"], o["steps"]) for o in stage["options"]])
        for option, tool, steps in groups:
            if tool != cell.get("tool") or not steps:
                continue
            for step in steps:
                entry["bindings"][step["id"]] = cell_id
            if option:
                entry["choices"][stage["id"]] = option
            entry["current"] = steps[0]["id"]
            return


def _start_at_step(guide_id, entry, at):
    raw, cat = _definition(guide_id)
    expanded = _expand(raw, cat.modules)
    ids = [s["id"] for s in expanded["steps"]]
    if at in ids:
        entry["current"] = at
        return
    for stage in expanded["stages"]:
        if stage["id"] == at:
            first = stage["steps"] or (stage["options"] or [{"steps": []}])[0]["steps"]
            if first:
                entry["current"] = first[0]["id"]
            return


def _merge(p, op, document):
    kind = op["op"]
    if kind == "hide":
        p["hidden"] = op["hidden"]
        return
    if kind == "offered":
        p["auto_offered"] = True
        return
    gid = op["guide"]
    entry = p["guides"].setdefault(gid, _empty_entry())
    _guides.merge_entry(entry, op, _now_ms())
    if kind in ("start", "restart"):
        p["active"] = gid
        p["hidden"] = False
        if kind == "start" and op.get("cell"):
            _start_at_cell(gid, entry, op["cell"], document)
        elif kind == "start" and isinstance(op.get("at"), str):
            _start_at_step(gid, entry, op["at"])
    elif kind == "exit" and p.get("active") == gid:
        p["active"] = None


def merge(progress, ops, document=None) -> dict:
    """`ops` applied to `progress` (pure; `apply_ops` stores the result). Marks merge by step, the later `at`
    winning, so two tabs' writes converge in either order."""
    _check_ops(ops)
    p = normal(copy.deepcopy(progress))
    for op in ops:
        _merge(p, op, document)
    p["rev"] = int(p.get("rev") or 0) + 1
    return p


def apply_ops(notebook_id, ops) -> dict:
    """Apply `ops` to the notebook's stored progress, under the store's lock; returns the progress. The
    document and its revision are not touched."""
    _check_ops(ops)
    document = None
    if any(op.get("op") == "start" and op.get("cell") for op in ops):
        document = store.load(notebook_id)
    elif not store.exists(notebook_id):
        raise store.UnknownNotebook(notebook_id)
    return normal(store.update_meta(notebook_id, "guide", lambda value: merge(value, ops, document)))


__all__ = ["ANCHORS", "GUIDES_DIR", "UnknownGuide", "apply_ops", "catalog", "evaluate", "known", "load", "merge",
           "normal", "progress_of", "resolve", "state", "validate_all"]
