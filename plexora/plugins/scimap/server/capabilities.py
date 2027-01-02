"""SCIMAP as agent capabilities: Plexora's AI drives the same notebook a person does.

Two owners:

* `scimap` -- the notebook: list and open notebooks, add a step, run it, read
  its result, show it in the viewer. Same functions as the page's buttons
  (server/notebooks.py), so an agent's step is an ordinary step the user sees,
  can rerun and can export.
* `scimappro` -- every SCIMAP Pro function by itself (`scimappro.<ns>.<fn>`,
  tool name `scimappro_<ns>_<snake_fn>`), on a project's own AnnData table,
  plus `scimappro.search/describe/run/drop_result`. Moved here from the
  retired `scimappro_plexora` package with the same names, so MCP profiles
  and task routing that name them keep working. Built from SCIMAP Pro's
  `registry.json` without importing it.

Every run, of either owner, goes through the one runner queue: an agent and a
person never run two SCIMAP Pro analyses at once.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from plexora.plugins.scimap.server import catalog, lexicon

OWNER = "scimappro"
NOTEBOOK_OWNER = "scimap"
#: How long an agent's call waits for its run before answering "still running".
WAIT_SECONDS = 600
#: A row nobody asked about is told as "seen along the way" from this p by itself: the smallest a test of 6 samples
#: against 6 can give is 0.002, and a screen of a hundred rows crosses 0.01 by chance alone.
SEEN_ALONG_P = 0.005


def _error(code, message, detail=None):
    from plexora.agent.errors import AgentError

    return AgentError(code, message, detail=detail)


def _plainly(specs) -> list:
    """`specs` whose refusals reach the caller as refusals: the notebook's own sentence, not an error of Plexora's."""
    import functools

    from plexora.plugins.scimap.server.adapter import RunError

    def told(handler):
        @functools.wraps(handler)
        def call(*args, **kwargs):
            try:
                return handler(*args, **kwargs)
            except RunError as exc:
                # `person`: the same refusal in the form's words, which the notebook's page shows (assistant.Turn.refusing).
                shown = exc.detail.get("person") if isinstance(exc.detail, dict) else None
                raise _error("invalid_input", exc.message, {"person": shown} if shown else None) from exc
        return call

    return [{**s, "handler": told(s["handler"])} for s in specs]


def _data(inp):
    return inp.model_dump(exclude_none=True) if hasattr(inp, "model_dump") else dict(inp)


def _base():
    try:
        from plexora.agent.schemas import AgentModel as Base
    except ImportError:  # pragma: no cover
        from pydantic import BaseModel, ConfigDict

        class Base(BaseModel):
            model_config = ConfigDict(extra="forbid")
    return Base


# -- scimappro.<ns>.<fn> on a project's own table -------------------------


def _project_table(project, session=None):
    from plexora import api

    try:
        info = api.project_info(project)
    except KeyError:
        info = {}
    if not info.get("src"):
        raise _error("precondition_missing", f"project {project!r} has no cell table; add one first",
                     detail={"missing": ["table"]})
    subset = dict(info.get("subset") or {})
    return str(info["src"]), subset.get("column"), subset.get("value")


def _run_on_project(project, key, params, call=None):
    import inspect

    from plexora.plugins.scimap.server import adapter, runner

    path, column, value = _project_table(project, getattr(call, "session", None))
    params = {k: v for k, v in dict(params or {}).items()
              if v is not None and k not in ("project", "expected_revision", "confirm")}

    def work(job):
        sm = adapter.scimappro()
        fn = adapter.function_for(sm, key)
        signature = inspect.signature(inspect.unwrap(fn)).parameters
        kwargs = dict(params)
        if column and "imageId" in signature:
            kwargs.setdefault("imageId", column)
        if value is not None and "subset" in signature:
            kwargs.setdefault("subset", str(value))
        if key.startswith("pl."):
            for knob, setting in (("show", False), ("interactive", False), ("returnData", True)):
                if knob in signature:
                    kwargs[knob] = setting
        label = kwargs.get("label")
        progress = getattr(call, "progress", None)
        say = (lambda message: (job.say(message), progress and progress(message=message)))
        return adapter.execute(path, key, kwargs, label=label, say=say)

    job = runner.submit(runner.Job("agent", work, label=key))
    answer = runner.wait(job.id, WAIT_SECONDS)
    if answer["status"] == "done":
        return {"function": key, **(job.result or {})}
    if answer["status"] == "failed":
        error = answer.get("error") or {}
        raise _error(error.get("code") or "internal_error", error.get("message") or "the run failed",
                     detail=error.get("detail"))
    raise _error("conflict", f"{key} is still running; it will finish in the background.")


def _input_model(key, record):
    from pydantic import Field, create_model

    fields: dict[str, Any] = {
        "project": (str, Field(description="The Plexora project whose table to analyse.")),
        "label": (str | None, Field(None, description="Name the result is stored under.")),
        "expected_revision": (int | None, Field(None, description="Refuse if the table changed.")),
        "confirm": (bool, Field(False, description="Confirm writing into the source table.")),
    }
    for name, required, description, _default in catalog.parameters(record):
        if name in fields:
            continue
        fields[name] = (Any, Field(description=description)) if required else \
            (Any, Field(None, description=description))
    model = "Scimappro" + "".join(p.capitalize() for p in key.replace(".", "_").split("_"))
    return create_model(model, __base__=_base(), **fields)


def _handler_for(key):
    def handler(call, inp):
        data = _data(inp)
        project = data.get("project") or getattr(call, "project_name", None)
        result = _run_on_project(project, key, data, call)
        if not key.startswith("pl.") and getattr(call, "notify", None):
            try:
                call.notify(project, "core", "dataset.changed",
                            {"sections": [s.lstrip("~") for s in result.get("outputs") or []]})
            except Exception:  # noqa: BLE001
                pass
        return result
    handler.__name__ = f"run_{key.replace('.', '_')}"
    return handler


def function_specs():
    out = []
    version = str(catalog.load().get("version") or "1")
    for key, record in catalog.offered().items():
        namespace = record["ns"]
        tags = tuple(t for t in (namespace, record.get("stage"), record.get("group"),
                                 *(record.get("synonyms") or []), *(record.get("roles") or [])) if t)
        common = dict(name=f"scimappro.{key}", tool_name=catalog.toolName(key), owner=OWNER,
                      purpose=catalog.purpose(record), input_model=_input_model(key, record),
                      handler=_handler_for(key), tags=tags, version=version, execution="job",
                      streams_progress=True, remote_safe=False, reads=("table",))
        if namespace == "pl":
            out.append({**common, "permission": "read", "visual_output": True,
                        "egress": "aggregates", "reversible": True, "persistent": False})
        else:
            # A11: the purpose says what the permission means for the person's data.
            common["purpose"] = (common["purpose"].rstrip(". ") + ". Writes its result into the project's own "
                                 "file (the table the project opens), not into a copy.")
            out.append({**common, "permission": "source_file_write", "source_file_write": True,
                        "persistent": True, "reversible": False, "egress": "aggregates",
                        "writes": ("table",)})
    return out


def meta_specs():
    from pydantic import BaseModel, ConfigDict, Field

    class SearchInput(BaseModel):
        model_config = ConfigDict(extra="forbid")
        query: str = Field(description="The question, in plain words.")
        limit: int = 8

    class DescribeInput(BaseModel):
        model_config = ConfigDict(extra="forbid")
        key: str = Field(description="`ns.fn`, from scimappro.search.")

    class RunInput(BaseModel):
        model_config = ConfigDict(extra="forbid")
        project: str
        function: str = Field(description="`ns.fn`, from scimappro.search.")
        params: dict[str, Any] = Field(default_factory=dict)
        label: str | None = None
        expected_revision: int | None = None
        confirm: bool = False

    class DropInput(BaseModel):
        model_config = ConfigDict(extra="forbid")
        project: str
        label: str
        confirm: bool = False

    def search(call, inp):
        data = _data(inp)
        return {"hits": catalog.search(data.get("query", ""), limit=data.get("limit") or 8)}

    def describe(call, inp):
        key = _data(inp).get("key")
        record = catalog.offered().get(key)
        if record is None:
            raise _error("invalid_input", f"no function {key!r}")
        return {"key": key, "tool": catalog.toolName(key), "summary": record.get("summary"),
                "use_when": record.get("use_when"), "not_when": record.get("not_when"),
                "experimental_unit": record.get("experimental_unit"), "requires": record.get("requires"),
                "parameters": [{"name": n, "required": r, "description": d, "default": v}
                               for n, r, d, v in catalog.parameters(record)]}

    def run(call, inp):
        data = _data(inp)
        params = dict(data.get("params") or {})
        if data.get("label"):
            params["label"] = data["label"]
        if data["function"] not in catalog.offered():
            raise _error("invalid_input", f"SCIMAP Pro offers no function {data['function']!r} here")
        return _handler_for(data["function"])(call, {"project": data["project"], **params})

    def drop(call, inp):
        from plexora.plugins.scimap.server import adapter, runner

        data = _data(inp)
        path, _, _ = _project_table(data["project"], getattr(call, "session", None))
        job = runner.submit(runner.Job("drop", lambda job: adapter.drop_result(path, data["label"]),
                                       label=f"drop {data['label']}"))
        answer = runner.wait(job.id, WAIT_SECONDS)
        if answer["status"] != "done":
            raise _error("internal_error", (answer.get("error") or {}).get("message") or "not dropped")
        return {"project": data["project"], "label": data["label"], "dropped": job.result}

    meta = dict(owner=OWNER, version="1", tags=("scimappro", "analysis"))
    return [
        {**meta, "name": "scimappro.search", "tool_name": "scimappro_search_functions",
         "purpose": "Find the SCIMAP Pro function for a question about the cell table "
                    "(neighborhoods, phenotypes, cohort statistics).",
         "permission": "read", "input_model": SearchInput, "handler": search},
        {**meta, "name": "scimappro.describe", "tool_name": "scimappro_describe_function",
         "purpose": "What one SCIMAP Pro function is for, what it needs, its parameters and the "
                    "experimental unit its result carries.",
         "permission": "read", "input_model": DescribeInput, "handler": describe},
        {**meta, "name": "scimappro.run", "tool_name": "scimappro_run",
         "purpose": "Run any SCIMAP Pro function on this project's table (writes the result into "
                    "the table).",
         "permission": "source_file_write", "source_file_write": True, "persistent": True,
         "reversible": False, "execution": "job", "streams_progress": True, "egress": "aggregates",
         "remote_safe": False, "input_model": RunInput, "handler": run},
        {**meta, "name": "scimappro.drop_result", "tool_name": "scimappro_drop_result",
         "purpose": "Remove one SCIMAP Pro result from the table: its columns, its records and its "
                    "ledger entry. The undo for a SCIMAP Pro run.",
         "permission": "destructive", "source_file_write": True, "persistent": True,
         "reversible": False, "remote_safe": False, "input_model": DropInput, "handler": drop},
    ]


# -- scimap.*: the notebook ----------------------------------------------


def notebook_specs():
    from pydantic import Field

    from plexora.plugins.scimap.server import lineage, notebooks, store, tools, usage

    Base = _base()

    class Empty(Base):
        pass

    class ContextInput(Base):
        kind: str = Field(description='"project" or "dataset".')
        ref: str = Field(description="The project name or the dataset id.")
        title: str | None = None
        data: Literal["copy", "same"] | None = Field(
            None, description='"copy": the notebook works on its own copy of the data (when another notebook '
                              "already works on it, the file is copied now) and never on the project's own file; "
                              "\"same\": it shares that file, so a change in one notebook can change the other. "
                              "Left out: a copy when another notebook works on the data, else the notebook's rule.")

    class NotebookInput(Base):
        notebook_id: str

    class AddInput(Base):
        notebook_id: str
        tool: str = Field(description="A tool id from scimap.tools.list.")
        params: dict[str, Any] = Field(default_factory=dict)
        after: str | None = None

    class CellInput(Base):
        notebook_id: str
        cell_id: str

    class RunInput(Base):
        notebook_id: str
        cell_id: str
        wait: bool = True
        confirm: bool = Field(False, description="Confirm the pre-filled choices a step asks to be confirmed "
                                                 "before its first run (Compare groups: what is compared and "
                                                 "what counts as one sample), or Prepare again on data other "
                                                 "notebooks share. Say them to the user first.")
        on_clash: Literal["overwrite", "keep_both"] | None = Field(
            None, description="When the step's result name is already in the data and is not its own (another "
                              "step's, another notebook's, or a column of the imported file): \"overwrite\" "
                              "(an imported column is kept as version 0) or \"keep_both\" (a new step writes "
                              "<name>_<yymmdd>_<hhmmss>; later steps keep reading the original). Ask the user.")

    class ShowInput(Base):
        notebook_id: str
        cell_id: str
        focus: list[str] | None = None

    def tools_list(call, inp):
        return {"categories": [{"id": c["id"], "title": c["title"],
                                "tools": [{"id": t["id"], "name": t["name"], "summary": t["summary"],
                                           "fields": [{k: f.get(k) for k in ("name", "label", "kind", "default", "choices")}
                                                      for f in t["fields"]]}
                                          for t in c["tools"]]}
                               for c in tools.describe()]}

    def list_notebooks(call, inp):
        return {"notebooks": store.list_all()}

    def create(call, inp):
        data = _data(inp)
        # An agent's notebook is Custom: every tool open, no chooser.
        document = notebooks.create(data["kind"], data["ref"], data.get("title"), workflow_mode="custom",
                                    data=data.get("data") or "copy")
        if data.get("data"):
            # Copy or same (A11): Prepare's own setting, as the page sets it.
            prepare = next((c for c in document.get("cells") or [] if c["tool"] == "prepare"), None)
            if prepare is not None:
                notebooks.apply_ops(document["id"], [{"op": "set_params", "id": prepare["id"],
                                                      "params": {"file": data["data"]}}])
        return {"notebook_id": document["id"], "title": document["title"]}

    def get(call, inp):
        view = notebooks.view(_data(inp)["notebook_id"])
        nb = view["notebook"]
        return {"title": nb["title"], "context": nb["context"],
                "working": {k: view["working"].get(k) for k in ("exists", "file", "n_cells", "markers", "images")},
                "steps": [_step_brief(c) for c in nb["cells"]],
                "available": {k: v for k, v in view["availability"].items() if v.get("enabled") and k in tools.TOOLS},
                # What is not available yet, with the page's reason and the step that unlocks it.
                "blocked": {k: {f: v.get(f) for f in ("reason", "link", "fix", "reasons") if v.get(f)}
                            for k, v in view["availability"].items()
                            if k in tools.TOOLS and not v.get("enabled") and not v.get("hidden") and v.get("reason")}}

    def _step_brief(c):
        """One step as the page shows it (A11): its state (the page's values),
        why (cause), what stops it running (invalid), what must be confirmed,
        the inputs pinned at its first run, and the data it works on."""
        derived = c.get("derived") or {}
        cause = (c.get("stale") or {}).get("reason") or derived.get("cause") or \
            ((c.get("run") or {}).get("error") or {}).get("message")
        out = {"cell_id": c["id"], "tool": c["tool"], "state": c["state"],
               "state_word": lexicon.state_word(c["state"], c.get("stale")),
               "settings": c.get("chips"), "stale": lineage.stale(c),
               "cause": cause or None, "invalid": c.get("invalid") or None,
               "params": c.get("params") or {}, "pinned": c.get("pinned") or [],
               "data_id": c.get("data_id") or "main"}
        if c.get("confirm"):
            out["confirm"] = c["confirm"]
        if c.get("scope_note"):
            out["note"] = c["scope_note"]["text"]
        return out

    def add(call, inp):
        data = _data(inp)
        op = {"op": "add_cell", "tool": data["tool"], "params": data.get("params") or {}}
        if data.get("after"):
            op["after"] = data["after"]
        notebooks.apply_ops(data["notebook_id"], [op])
        usage.use("notebook.step.add")
        return {"cell_id": op.get("_created")}

    def run(call, inp):
        from plexora.plugins.scimap.server import runner

        data = _data(inp)
        if data.get("confirm"):
            # The pre-filled choices become the agent's, said back in the answer.
            document = store.load(data["notebook_id"])
            cell = next((c for c in document["cells"] if c["id"] == data["cell_id"]), None)
            asked = notebooks.compare_confirm(document, cell, notebooks.work_for(document, cell)) \
                if cell and cell["tool"] == "compare" else None
            if asked:
                notebooks.apply_ops(data["notebook_id"], [{"op": "set_params", "id": cell["id"], "params": {
                    "by": asked["by"], "replicate": asked["replicate"], "confirmed": True}}])
        queued = notebooks.run_cell(data["notebook_id"], data["cell_id"], initiated_by="agent",
                                    on_clash=data.get("on_clash"), confirm=bool(data.get("confirm")))
        if not data.get("wait", True):
            return queued
        answer = runner.wait(queued["job_id"], WAIT_SECONDS)
        out = {**queued, "status": answer["status"] if answer else "unknown"}
        if answer and answer["status"] == "failed":
            out["error"] = answer.get("error")
        if answer and answer["status"] == "done":
            out["summary"] = _brief(notebooks.summary(data["notebook_id"], data["cell_id"]))
        return out

    def result(call, inp):
        data = _data(inp)
        return _brief(notebooks.summary(data["notebook_id"], data["cell_id"]))

    def show(call, inp):
        data = _data(inp)
        shown = notebooks.show_in_viewer(data["notebook_id"], data["cell_id"], focus=data.get("focus"))
        usage.use("notebook.tissue.open")
        return shown

    common = dict(owner=NOTEBOOK_OWNER, version="1", tags=("scimap", "notebook", "analysis"),
                  remote_safe=False)
    return _plainly(assistant_specs(Base, common) + [
        {**common, "name": "scimap.tools.list", "tool_name": "scimap_list_tools",
         "purpose": "The SCIMAP notebook's analysis tools and the settings each takes.",
         "permission": "read", "input_model": Empty, "handler": tools_list},
        {**common, "name": "scimap.notebooks.list", "tool_name": "scimap_list_notebooks",
         "purpose": "Every SCIMAP notebook on this computer, with its project or dataset.",
         "permission": "read", "input_model": Empty, "handler": list_notebooks},
        {**common, "name": "scimap.notebook.create", "tool_name": "scimap_create_notebook",
         "purpose": "Start a SCIMAP notebook for a project or a dataset.",
         "permission": "reversible_write", "persistent": True, "input_model": ContextInput, "handler": create},
        {**common, "name": "scimap.notebook.get", "tool_name": "scimap_get_notebook",
         "purpose": "A notebook's steps, their states and settings, and which tools can run.",
         "permission": "read", "input_model": NotebookInput, "handler": get},
        {**common, "name": "scimap.cell.add", "tool_name": "scimap_add_step",
         "purpose": "Add an analysis step to a notebook (it does not run until scimap.cell.run).",
         "permission": "reversible_write", "persistent": True, "input_model": AddInput, "handler": add},
        {**common, "name": "scimap.cell.run", "tool_name": "scimap_run_step",
         "purpose": "Run one notebook step with SCIMAP Pro and return its summary. Writes the result "
                    "into the notebook's working file.",
         "permission": "source_file_write", "source_file_write": True, "persistent": True,
         "reversible": False, "execution": "job", "egress": "aggregates", "input_model": RunInput,
         "handler": run},
        {**common, "name": "scimap.result.summary", "tool_name": "scimap_step_result",
         "purpose": "A completed step's result: group sizes, tables, and its experimental unit.",
         "permission": "read", "egress": "aggregates", "input_model": CellInput, "handler": result},
        {**common, "name": "scimap.result.show", "tool_name": "scimap_show_step",
         "purpose": "Colour the image viewer's cells by a step's result (optionally a few groups).",
         "permission": "reversible_write", "input_model": ShowInput, "handler": show},
    ])


def told_questions(ledger) -> dict:
    """The questions as the assistant reads them: the record's own words, without what only the page draws (a tone,
    the Research page's word and its hover, the facts a verdict was read from)."""
    for q in ledger["questions"]:
        for key in ("page", "page_tone", "tip"):
            (q.get("badge") or {}).pop(key, None)
        for h in q["hypotheses"]:
            for key in ("effect", "tone", "sign", "held", "by", "since", "judged", "page", "page_tone", "tip"):
                h.pop(key, None)
    return ledger


def assistant_specs(Base, common):
    """What the assistant works a notebook with (agentsteps.py): whole analyses rather than clicks. Each is the
    page's own operations on the page's own steps, described by the one registry (registry.py)."""
    from pydantic import Field, model_validator

    from plexora.plugins.scimap.server import agentsteps, asked, cellsets, everyimage, functionstep, lookups, notebooks, notes, registry, store, tasks
    from plexora.plugins.scimap.server import usage

    class Base(Base):
        @model_validator(mode="before")
        @classmethod
        def _step_named(cls, given):
            """A step under any of its names: `cell` or `step` for `cell_id`, and its number on the page for its id."""
            if not isinstance(given, dict) or "cell_id" not in cls.model_fields:
                return given
            for other in ("cell", "step", "step_id"):
                if other not in cls.model_fields:
                    given = _same(given, other, "cell_id")
            return {**given, "cell_id": _numbered(given["cell_id"], given.get("notebook_id"))} if given.get("cell_id") else given

        @model_validator(mode="before")
        @classmethod
        def _as_meant(cls, given):
            """One name where a list of them goes, a list of one where a name goes, `true` for "the usual one"."""
            if not isinstance(given, dict):
                return given
            out = dict(given)
            for name, value in given.items():
                kind = str(getattr(cls.model_fields.get(name), "annotation", "")).replace("typing.", "")
                if kind == "str | None" or kind == "Optional[str]":
                    if isinstance(value, bool):
                        out[name] = None
                    elif isinstance(value, list) and len(value) == 1 and isinstance(value[0], str):
                        out[name] = value[0]
                    elif isinstance(value, (int, float)):
                        out[name] = str(value)
                elif kind.startswith(("list[str]", "Optional[List[str]]")) and isinstance(value, str):
                    out[name] = [value]
            return out

    def _numbered(said, notebook_id):
        import re

        number = re.fullmatch(r"(?:step\s*)?(\d+)\.?", str(said).strip(), re.I)
        if not number or not notebook_id:
            return said
        try:
            cells = store.load(notebook_id)["cells"]
        except Exception:  # noqa: BLE001 -- the call itself says what is wrong with the notebook
            return said
        at = int(number.group(1))
        return cells[at - 1]["id"] if 1 <= at <= len(cells) else said

    class Between(Base):
        by: str = Field(description="What the samples are grouped by, never what is measured: the sample column that "
                                    "holds the groups (response), or what splits every image in parts (an ROI, inside or outside one), "
                                    "compared inside each image. Or a number of each sample that the result is to follow "
                                    "(age, \"share of Ki67+ in Tumor\", \"density of T cell\").")
        replicate: str | None = Field(None, description="The patient column when a patient has several images; "
                                                        "\"unknown\" when none tells. Left out: the notebook's.")
        test: str | None = Field(None, description='"compare" (the default), "association" or "survival".')
        settings: dict[str, Any] = Field(default_factory=dict, description="Its other settings: {\"adjust\": [\"age\"]} "
                                                                           "holds age equal; {\"pair\": \"patient\"} compares "
                                                                           "the same patients in both groups with themselves.")

        @model_validator(mode="before")
        @classmethod
        def _beside(cls, given):
            """{"by": "MMR", "adjust": "age"}: a setting of the test, given beside the ones named here."""
            more = {k: v for k, v in given.items() if k not in cls.model_fields} if isinstance(given, dict) else {}
            return {**{k: v for k, v in given.items() if k not in more},
                    "settings": {**more, **(given.get("settings") or {})}} if more else given

    class Expect(Base):
        text: str = Field(description="One plain sentence.")
        row: list[str] = Field(description="What it is about, as named in the data: a cell type, a marker, or the two "
                                           "cell types of a pair.")
        expect: Literal["more", "less", "higher", "lower", "closer_together", "farther_apart", "different", "same"] = Field(
            description="different: either way. same: no difference.")
        group: str | None = Field(None, description="With `between`: the group that should be higher or lower.")
        than: list[str] | None = Field(None, description="Another row of the same result to hold `row` against, inside each "
                                                         "sample: [\"PD-1- CD8 T cell\", \"Macrophage\"], or the "
                                                         "same type elsewhere: [\"Treg deep in Tumor nest\", \"CD8 T cell\"].")
        role: Literal["main", "rival"] | None = None

        @model_validator(mode="before")
        @classmethod
        def _empty(cls, given):
            """A field of the call itself, written here and left empty."""
            return {k: v for k, v in given.items() if k in cls.model_fields or v not in (None, "", [], {})} if isinstance(given, dict) else given

    class AnalyzeInput(Base):
        notebook_id: str
        question: str | None = Field(None, description="What the person wants to know, as one short question, or "
                                                       "its id.")
        hypotheses: list[Expect] | None = Field(None, max_length=6, description="What the question supposes, written "
                                                                                "down before the run that tests it.")
        tool: str | None = Field(None, description='A tool id. "function" runs any other SCIMAP Pro function: params '
                                                   '{"function": "ns.name", "arguments": {...}}.')
        params: dict[str, Any] = Field(default_factory=dict, description="Only what differs from the defaults.")
        views: list[str | dict[str, Any]] | None = Field(
            None, description="The plots to open, most telling first: an id, or {\"view\": id, \"settings\": {...}} to "
                              "set it, such as {\"image_group\": \"stage\", \"from\": [\"a type\"], \"to\": [\"another\"]}, or "
                              "{\"image\": [\"A\", \"B\"]}, one beside the other. "
                              "`arguments` beside settings: anything else the plot's SCIMAP Pro function takes "
                              "({\"cmap\": \"magma\"}). Left out: the tool's own.")
        between: Between | None = Field(None, description="Also compare the result between groups of samples: "
                                                          "a second step, testing across samples.")
        only: dict[str, list[str] | dict[str, Any] | bool | str] | str | None = Field(
            None, description='Run it on these cells only: a column and the values to keep, such as {"cell_type": '
                              '["Macrophage"]}, all but some, {"patient": {"not": ["P06"], "from_now_on": "why"}} (out of later steps too), or cells in words, {"PD-L1+": '
                              'true}, {"inside Tumor nest": true}. Samples are values of the image column.')
        cell_id: str | None = Field(None, description="Change and rerun this step instead of adding one.")
        after: str | None = Field(None, description="The new step goes after this cell_id.")
        role: Literal["result", "check"] = Field("result", description='"check": supporting work, folded on the page.')
        agreed: bool = Field(False, description="Only after the person agreed to a needs_answer reply.")
        confirm: bool = Field(False, description="True: the person asked for this analysis.")
        on_clash: Literal["overwrite", "keep_both"] | None = None
        skip_quality: bool = Field(False, description="True: no quality check first, and this step and those after run on "
                                                      "all cells, also the ones a quality check left out.")

        @model_validator(mode="before")
        @classmethod
        def _settings_inside(cls, given):
            """The step's own settings given beside `params` (`packages`, `source`) are among them: the step says which it has."""
            if isinstance(given, dict):    # left empty is left out
                given = {k: v for k, v in given.items() if v != "" or k not in ("only", "between", "cell_id", "after", "question")}
                listed = given.get("hypotheses") if isinstance(given.get("hypotheses"), list) else []
                for key in ("between", "only"):    # said with the hypothesis it is for
                    said = [h[key] for h in listed if isinstance(h, dict) and h.get(key)]
                    if said and all(s == said[0] for s in said):
                        given[key] = given.get(key) or said[0]
                        given["hypotheses"] = [{k: v for k, v in h.items() if k != key} if isinstance(h, dict) else h for h in given["hypotheses"]]
                if isinstance(given.get("between"), str):
                    given["between"] = {"by": given["between"]}
            lost = {k: v for k, v in given.items() if k not in cls.model_fields and k not in ("cell", "step", "step_id")} \
                if isinstance(given, dict) and isinstance(given.get("params") or {}, dict) else {}
            return {**{k: v for k, v in given.items() if k not in lost}, "params": {**lost, **(given.get("params") or {})}} if lost else given

    class GateInput(Base):
        notebook_id: str
        markers: list[str] = Field(min_length=1, max_length=40, description="The markers to gate: those the cell "
                                                                            "types are named by, no others.")
        method: Literal["images", "values"] | None = Field(
            None, description="Left out: on the images where that can be done, else fitted to the values. values: "
                              "when the person asked for that.")
        again: bool = Field(False, description="True only when the person asked to check or set again the gates "
                                               "that were fitted automatically: it replaces them, in every notebook on "
                                               "this data. One a person set is never changed.")
        skip_quality: bool = Field(False, description="True: no quality check first, and the gates are set on all cells, "
                                                      "also the ones a quality check left out.")
        after: str | None = Field(None, description="Put a new step after this cell_id. Left out: at the end.")
        confirm: bool = Field(False, description="True: the person asked for these gates, which are kept in the "
                                                 "viewer and in the notebook's working file.")

    class OneRegion(Base):
        image: str
        region: int

    class DrawInput(Base):
        notebook_id: str
        cell_id: str = Field(description="A finished step of the tool `outline`: its outlines become the ROIs.")
        name: str | None = Field(None, description="The ROIs' category. Left out: the name the step was given.")
        leave_out: list[OneRegion] | None = Field(None, description="Regions of its table that are not the structure, seen "
                                                                    "on the tissue. Called again, it replaces its own ROIs.")
        confirm: bool = Field(False, description="True: the person asked for these ROIs, which are kept in the viewer "
                                                 "and label the cells of the notebook's working file.")

    class OneGate(Base):
        marker: str
        value: float | None = Field(None, description="On the scale the notebook shows gates in.")
        percent: float | None = Field(None, description="Instead of value: move the gate by this much staining (20: 20% higher).")
        failed: bool = Field(False, description="Instead of value: the stain cannot be read there, so no cell counts as positive.")
        image: str | None = Field(None, description="Left out: every image.")

    class FromStep(Base):
        cell_id: str | None = Field(None, description="Left out: `number` is a detail the samples have, as age.")
        number: str = Field(description="The column of the step's table that has one number for each image.")
        plot: str | None = Field(None, description="Read it from this plot's numbers instead.")
        split: Literal["median"] | int | list[float] | None = Field(None, description=(
            "Groups of patients, never typed by hand. median: high and low. 3: low, medium and high, as many patients in each. "
            "[50, 70]: cut at those numbers. Left out: the number."))

    class OneDetail(Base):
        column: str = Field(description="As patient, response or timepoint.")
        values: dict[str, str | float | None] = Field(
            default_factory=dict, description="Image name to its value; empty clears it. To rename a group: its value now to the new one.")
        from_step: FromStep | None = Field(None, description="Taken from a step's result, never typed again.")

    class OneChange(Base):
        category: str | None = None
        name: str | None = None
        image: str | None = None
        id: str | None = None
        to_category: str | None = None
        to_name: str | None = None
        delete: bool = False

    class RoiFile(Base):
        path: str
        image: str | None = Field(None, description="Left out: read from the file.")
        scale: float | None = Field(None, gt=0, description="File pixels per image pixel.")
        offset_x: float | None = None
        offset_y: float | None = None

    class DataItem(Base):
        path: str | None = Field(None, description="A cell table: CSV or .h5ad.")
        project: str | None = Field(None, description="Or a project of Plexora.")
        split_by: str | None = Field(None, description="The table's column that names the image, when it holds several.")

    class PixelSize(Base):
        um_per_pixel: float = Field(description="As the person said, or the image's own file.")
        images: list[str] | None = Field(None, description="Left out: every image.")

    class Template(Base):
        name: str
        cell_id: str | None = Field(None, description="The Cell types step. Left out: the last one.")

    class EditInput(Base):
        notebook_id: str
        pixel_size: PixelSize | None = None
        marker_names: dict[str, str] | None = Field(None, description="A marker's name now to its new one. Changes the table "
                                                                      "itself, so every notebook on it.")
        add_data: list[DataItem] | None = Field(None, max_length=40, description="More cells for this notebook.")
        leave_out_images: list[str] | None = Field(None, description="Images taken out of the notebook's data for good. For one "
                                                                     "analysis use `only` instead.")
        sample_sheet: str | None = Field(None, description="A CSV or Excel file with the samples' details, by its path.")
        roi_files: list[RoiFile] | None = Field(None, max_length=60, description="ROIs from QuPath, OMERO or GeoJSON files.")
        save_template: Template | None = Field(None, description="Keep a Cell types step's rules for other notebooks.")
        gates: list[OneGate] | None = Field(None, max_length=200, description="Gates at numbers the person gave or agreed "
                                                                              "to: never a number of your own.")
        samples: list[OneDetail] | None = Field(None, max_length=40, description="Details of the samples as the person gave "
                                                                                 "them. The rest of the sheet stays.")
        rois: list[OneChange] | None = Field(None, max_length=100, description="Every ROI that matches category, name, image "
                                                                               "and id gets the new category or name, or is deleted.")
        undo_rois: bool = Field(False, description="True: put the ROIs back as they were before their last change.")
        update_steps: bool = Field(False, description="True: then run every step that is out of date again, in order.")
        confirm: bool = Field(False, description="True: the person asked for this change, which every notebook on the data "
                                                 "and the viewer see.")

    class FigurePanel(Base):
        cell_id: str | None = Field(None, description="The step.")
        name: str | None = Field(None, description="Its plot's id.")
        settings: dict[str, Any] | None = Field(None, description="The plot's own, such as {\"image\": \"CRC_23\"}.")
        file: str | None = Field(None, description="Instead of a step: a picture saved before, by its file name.")

    class SaveInput(Base):
        notebook_id: str
        what: Literal["plot", "picture", "numbers", "table", "cells", "data", "notebook", "page", "figure"] = Field(
            description="plot: a step's plot (png, svg, pdf). picture: the tissue or single cells, shown in the chat "
                        "(`name` render_region or render_cell_gallery, `settings` its arguments). numbers: what a plot shows. table: a step's table, every row (Cell composition: "
                        "the number and percent of each type in each image), with each image's patient and groups. "
                        "cells: one row a cell. data: the .h5ad with every result. notebook: a report (html), ipynb or py. "
                        "page: `text` as a PDF to send, a summary or a methods section. figure: `panels` as one figure for a paper, "
                        "lettered, with `text` as its legend, also kept in the Figure Builder.")
        panels: list[FigurePanel] | None = Field(None, max_length=12, description="figure: its panels in order, A first. Steps that "
                                                                                  "lack one are run first; no script draws them again.")
        text: str | None = Field(None, max_length=40_000, description="page: in markdown, a title first. A plot or table stands on "
                                                                      "its own line: ![caption](cell_id/plot id) or ![caption]"
                                                                      "(cell_id/table). settings {\"pages\": 1} fits it to one page.")
        cell_id: str | None = Field(None, description="The step. Needed for plot, numbers and table.")
        name: str | None = Field(None, description="The plot's id, or which of the step's tables.")
        rows: list[list[Any]] | None = Field(None, max_length=20_000, description="table: a table of your own instead of the "
                                                                                 "step's, laid out as asked (one column a "
                                                                                 "group, for Prism), the header first.")
        measures: list[str] | None = Field(None, max_length=30, description="table: one row a patient instead, with their details "
                                           "and a column for each number named in words: \"density of Treg\", \"ratio of CD8 T cell "
                                           "to Treg\", \"distance from CD8 T cell to Treg\", \"share of Ki67+ in Tumor\". No step or script first.")
        columns: list[str] | None = Field(None, max_length=60, description="cells: columns of the data and markers. The image "
                                                                           "and position are always there.")
        format: str | None = Field(None, description="Tables and numbers: csv or xlsx (Excel).")
        filename: str | None = None
        settings: dict[str, Any] | None = Field(None, description="plot, numbers: drawn with these. Left out: as the page shows it.")

    class PanelInput(Base):
        notebook_id: str
        cell_types: list[str] | None = Field(None, max_length=20, description="The cell types the question is about, in plain "
                                                                              "words. Left out: all this panel can name.")

    class DescribeInput(Base):
        tool: str | None = Field(None, description="A tool id.")
        function: str | None = Field(None, description="Or a SCIMAP Pro function without a tool, ns.name.")

        @model_validator(mode="before")
        @classmethod
        def _named(cls, given):
            """What is described, under any of its names: `name`, or a function given as a tool."""
            if isinstance(given, dict):
                given = dict(given)
                name = given.pop("name", None) or (given.pop("tool", None) if "." in str(given.get("tool") or "") else None)
                if name and not given.get("tool") and not given.get("function"):
                    given["function" if "." in str(name) else "tool"] = name
            return given

    class SearchInput(Base):
        query: str = Field(description="What to learn or compute, in plain words.")
        limit: int = Field(8, ge=1, le=20)

    class ViewerInput(Base):
        find: str | None = Field(None, description="What to do, in a few words. Returns the abilities that fit, with "
                                                   "their arguments.")
        tool: str | None = Field(None, description="Or run one: its name, as found.")
        arguments: dict[str, Any] = Field(default_factory=dict, description="Its own arguments.")

    def _same(given, other, own):
        """A step's plot under the name its neighbor tool takes it by: `plot` to read it, `view` to look at it."""
        if isinstance(given, dict) and other in given and not given.get(own):
            return {**{k: v for k, v in given.items() if k != other}, own: given[other]}
        return given

    class CellsInput(Base):
        notebook_id: str
        group: str = Field(description="A cell type, a cluster, a neighborhood or a flag, as the data names it, or \"brightest "
                                       "CD20\": the cells that show whether a stain worked.")
        column: str | None = Field(None, description="The grouping it is in, when several have the name.")
        cell_id: str | None = Field(None, description="Or the step that made the grouping.")
        image: str | None = Field(None, description="Left out: a few images, the one with most of them and one with few included.")
        n: int = Field(24, ge=1, le=64)
        markers: list[str] | None = Field(None, max_length=2, description="Drawn beside the nuclei. Left out: the two that tell "
                                                                          "the group apart.")
        crop_um: float | None = Field(None, gt=0, le=500, description="Side of each view. Left out: 40.")
        region: bool = Field(False, description="Also show the person the region of tissue these cells sit in, one picture an "
                                                "image: for where in an image something is, or what it looks like there.")

        @model_validator(mode="before")
        @classmethod
        def _called(cls, given):
            """The names models reach for first."""
            for other in ("cell_type", "celltype", "cells", "cluster", "population", "name"):
                given = _same(given, other, "group")
            return given

    class ChangeInput(Base):
        notebook_id: str
        cell_id: str | None = Field(None, description="The step. Left out only for actions title and data.")
        action: Literal["show", "views", "colors", "version", "open", "close", "remove", "restore", "move", "keep",
                        "stop", "title", "data", "viewer"] = Field(
            "show", description="show: bring the page to the step. views: the plots it shows and how they look. colors: its "
                        "groups' colors. version: list its earlier results, or with `version` put one back. open and "
                        "close: unfold and fold it. keep: accept a result marked outdated. title: rename the notebook. data: "
                        "which data new steps start on. viewer: color the cells of the image viewer by the step's result, or "
                        "by `column`, only the `groups` named, on `image`.")
        views: list[str | dict[str, Any]] | None = Field(
            None, description="For action views: the plots to show, by id or {view, settings, arguments}. settings are "
                              "the plot's own; arguments are anything else its SCIMAP Pro function takes (cmap, "
                              "palette, orderRow, orderXAxis, figsize...).")
        colors: dict[str, str] | None = Field(None, description='For action colors: {"Neutrophils": "#d62728"}, used '
                                                                "on every plot of the notebook.")
        column: str | None = Field(None, description="For action colors: the column the groups are in, when the step "
                                                     "does not settle it.")
        version: int | None = Field(None, ge=0)
        position: int | None = Field(None, ge=1, description="For action move: the step number it should have.")
        title: str | None = None
        data: str | None = Field(None, description="For action data: a subset's name, or All cells.")
        groups: list[str] | None = Field(None, description="For action viewer. Left out: all of them.")
        image: str | None = Field(None, description="For action viewer: the image to open.")
        cell_ids: list[str] | None = Field(None, max_length=200, description="For remove and restore: several steps in one call.")
        made_by: Literal["assistant"] | None = Field(None, description="For remove and restore: every step the assistant added.")
        drop_data: bool = Field(False, description="For remove: the columns the step wrote (a script's too) go from the data "
                                                   "as well, unless something else reads them; restored, it must run again.")

        @model_validator(mode="before")
        @classmethod
        def _action(cls, given):
            """The action left out is the one what was given is for. One plot may be given as scimap_look_at_plot takes
            it: `plot` or `view`, with its `settings`."""
            if isinstance(given, dict) and not given.get("views") and (given.get("plot") or given.get("view")):
                given = {**given, "views": [{"view": given.get("plot") or given.get("view"),
                                             **{k: given[k] for k in ("settings", "arguments") if given.get(k)}}]}
                given = {k: v for k, v in given.items() if k not in ("plot", "view", "settings", "arguments")}
                if given.get("action") == "show":
                    given["action"] = "views"
            if isinstance(given, dict) and not given.get("action"):
                done = next((k for k, v in given.items() if v is True and k in ("remove", "restore", "open", "close", "keep", "show", "stop")), None)
                if done:    # {"remove": true}
                    return {**{k: v for k, v in given.items() if k != done}, "action": done}
                said = next((action for key, action in (("views", "views"), ("colors", "colors"), ("version", "version"),
                             ("position", "move"), ("title", "title"), ("data", "data"), ("groups", "viewer"), ("image", "viewer"))
                             if given.get(key) is not None), "show")
                return {**given, "action": said}
            return given

    class LookInput(Base):
        notebook_id: str
        cell_id: str | None = None
        file: str | None = Field(None, description="Instead of a step: a saved figure's id, or a picture's file name.")
        view: str | None = Field(None, description="A plot id listed under the step's `plots`. Left out: the first one it "
                                                   "shows.")
        settings: dict[str, Any] = Field(default_factory=dict, description="The plot's own settings. Left out: as the "
                                                                           "step shows it.")
        _named = model_validator(mode="before")(lambda given: _same(given, "plot", "view"))

    class ReadInput(Base):
        notebook_id: str
        cell_id: str | None = Field(None, description="One step's result; left out, the whole notebook in outline.")
        plot: str | None = Field(None, description="One of the step's plots by id: the numbers it draws, such as the "
                                                   "share in each distance bin.")
        settings: dict[str, Any] = Field(default_factory=dict, description="With plot: its settings. Left out: as the "
                                                                           "step shows it.")
        table: str | None = Field(None, description="One of the step's other_tables. samples, without a step: every "
                                                    "image with its patient, group and other details.")
        find: list[str] | None = Field(None, max_length=6, description="Only the rows about all of these: a pair of cell "
                                                                       "types, a marker, an image.")
        offset: int = Field(0, ge=0)
        rows: int = Field(agentsteps.TABLE_ROWS, ge=1, le=200)

        @model_validator(mode="before")
        @classmethod
        def _named(cls, given):
            given = _same(_same(given, "view", "plot"), "query", "find")
            if isinstance(given, dict) and isinstance(given.get("table"), dict):    # {"name": ..., "query": ..., "rows": ...}
                inside = _same(_same(given["table"], "id", "name"), "query", "find")
                given = {**{k: v for k, v in inside.items() if k in cls.model_fields and k != "table"}, **{k: v for k, v in given.items() if k != "table"},
                         **({"table": inside["name"]} if isinstance(inside.get("name"), str) else {})}
            if isinstance(given, dict) and isinstance(given.get("find"), str):
                given = {**given, "find": [given["find"]]}
            return given

    class TestInput(Base):
        tool: str = Field(description="The analysis that would show it.")
        params: dict[str, Any] = Field(default_factory=dict)
        only: dict[str, list[str] | dict[str, Any] | bool | str] | None = Field(None, description="As in scimap_analyze: the cells it is about.")
        between: Between | None = Field(None, description="The groups to compare. Left out only for a tool that "
                                                          "tests by itself (interaction: against chance).")
        row: list[str] = Field(description="What the hypothesis is about, as named in the data: one cell type or "
                                           "marker, or the two cell types of a pair.")
        expect: Literal["more", "less", "higher", "lower", "closer_together", "farther_apart", "different", "same"] = Field(
            description="different: either way. same: no difference.")
        group: str | None = Field(None, description="With `between`: the group that should be higher or lower.")
        than: list[str] | None = Field(None, description="Another row of the same result to hold `row` against, inside each "
                                                         "sample.")
        why: str | None = Field(None, description="Why these settings, in a few words.")

    class RecordInput(Base):
        notebook_id: str
        kind: Literal["question", "hypothesis", "test", "critique", "addressed", "edit", "close", "reopen", "remove"] = Field(
            description="close: a question that is settled or dropped, kept with a `note`. remove: a question with its "
                        "hypotheses, or one hypothesis, for good.")
        text: str | None = None
        question: str | None = Field(None, description="A question id. A hypothesis needs one: record its "
                                                             "question first.")
        hypothesis: str | None = Field(None, description="A hypothesis id.")
        role: Literal["main", "rival"] | None = Field(None, description="rival: another explanation of the same "
                                                                        "observation.")
        test: TestInput | None = Field(None, description="What would show it, declared before it is run.")
        critique: str | None = Field(None, description="For kind addressed: the objection's id.")
        note: str | None = None

    class RunTestInput(Base):
        notebook_id: str
        hypothesis: str
        after: str | None = None
        confirm: bool = Field(False, description="True: the person asked for this test, which writes its result into "
                                                 "the notebook's working file.")

    class NotebookOnly(Base):
        notebook_id: str

    def _pure(given):
        """A declared test's fields as the questions module takes them."""
        given = dict(given or {})
        between = given.pop("between", None)
        if between:
            given["between"] = {**(between.get("settings") or {}),
                                **{k: v for k, v in between.items() if k != "settings" and v is not None}}
        return given or None

    def ask(call, inp):
        from plexora.plugins.scimap.server import questions

        data = _data(inp)
        made = questions.record(data["notebook_id"], data["kind"], text=data.get("text"),
                                question=data.get("question"), hypothesis=data.get("hypothesis"),
                                role=data.get("role"), test=_pure(data.get("test")), note=data.get("note"),
                                critique=data.get("critique"), by=author(call))
        if made.get("hypothesis") and data["kind"] in ("hypothesis", "test"):
            made["expects"] = questions.expectation(questions.load(data["notebook_id"])["hypotheses"]
                                                    [made["hypothesis"]].get("test"))
        return made

    def run_test(call, inp):
        from plexora.plugins.scimap.server import questions

        data = _data(inp)
        return agentsteps.telling(data["notebook_id"], lambda: questions.test(
            data["notebook_id"], data["hypothesis"], after=data.get("after"), by=author(call, "result"),
            on_step=_heard(call)))

    def read_questions(call, inp):
        from plexora.plugins.scimap.server import questions

        return told_questions(questions.ledger(_data(inp)["notebook_id"]))

    def _heard(call):
        return (getattr(getattr(call, "session", None), "conversation", None) or {}).get("on_step")

    def author(call, role=None):
        who = getattr(getattr(call, "session", None), "conversation", None) or {}
        return {"kind": who.get("kind") or "agent", "conversation": who.get("id"), "turn": who.get("turn"),
                "role": role}

    def analyze(call, inp):
        data = _data(inp)
        usage.asked_for(data.get("tool"))
        with agentsteps.rerouted() as ran_as:
            out = agentsteps.telling(data["notebook_id"], lambda: _asked_analysis(call, data), data.get("tool"))
        if ran_as and isinstance(out, dict):    # the call ran as another analysis or setting than it named: a fact of the reply
            out = {"read_as": {**ran_as, **(out.get("read_as") or {})}, **{k: v for k, v in out.items() if k != "read_as"}}
        return out

    def _asked_analysis(call, data):
        data = agentsteps.placed_right(data.get("tool"), data)
        left = None
        standing, data = agentsteps.from_now_on(data)
        if standing:    # first: where new steps start is read after it
            left = agentsteps.leave_out(data["notebook_id"], standing["cells"], standing["why"], by=author(call),
                                        on_step=_heard(call))
            if not data.get("tool") and not data.get("cell_id"):
                return left
        # `skip_quality`: on all cells again, where an automatic quality review had left some out. Before `now` is read.
        past = agentsteps.past_quality(data["notebook_id"]) if data.get("skip_quality") and not data.get("cell_id") else None
        now = store.load(data["notebook_id"]).get("data_current") or notebooks.MAIN
        if not data.get("cell_id"):
            data = agentsteps.inside_images(data["notebook_id"], data)
        try:
            out = _asked_on(call, data)
            out = {"new_steps_on": past, **out} if past and isinstance(out, dict) and "new_steps_on" not in out else out
            return {"left_out": left["left_out"], **out} if left and isinstance(out, dict) else out
        finally:
            # A spatial step asked for on one cell type ran on the cells around it too: new steps start where they did.
            after = store.load(data["notebook_id"])
            if (data.get("tool") in cellsets.AMONG_OTHERS or now != notebooks.MAIN and data.get("tool") != "subset") \
                    and (after.get("data_current") or notebooks.MAIN) != now:
                agentsteps._start_on(data["notebook_id"], now)  # noqa: SLF001

    def _asked_on(call, data):
        data, sets = cellsets.read(data["notebook_id"], data.get("tool") or next(
            (c["tool"] for c in store.load(data["notebook_id"])["cells"] if c["id"] == data.get("cell_id")), None), data,
            by=author(call), on_step=_heard(call))
        between = data.get("between")
        if between is not None and not isinstance(between, dict):
            between = {"by": str(between)}
        if between:
            between = {k: v for k, v in {**(between.get("settings") or {}), **between}.items()
                       if v is not None and k != "settings"}
        agentsteps.unit_known(between, data.get("params"))
        expected = based = None
        tool = data.get("tool") or next((c["tool"] for c in store.load(data["notebook_id"])["cells"]
                                         if c["id"] == data.get("cell_id")), None)
        whole = data.pop("read_as", None) or {}    # what `cellsets.read` took a phrase for
        data, read = agentsteps.named(data["notebook_id"], tool, {**data, "between": between})
        read = {**whole, **(read or {})}
        between = data["between"]
        if not data.get("cell_id"):
            data["params"], between = agentsteps._compares_samples(data["notebook_id"], tool, data.get("params"), between)  # noqa: SLF001
            data["params"], data["only"], data["hypotheses"] = agentsteps.on_one_type(
                data["notebook_id"], tool, data.get("params"), between, data.get("only"), data.get("hypotheses"))
            now, data["params"], between, based = agentsteps._parts_compared(data["notebook_id"], tool, data.get("params"), between)  # noqa: SLF001
            data["tool"] = tool = now
        if not data.get("question") and data.get("hypotheses"):    # what is supposed answers a question of its own words
            data["question"] = data["hypotheses"][0]["text"]
        if data.get("question") and data.get("role") != "check":
            expected = asked.Expected(data["notebook_id"], author(call), tool=tool, params=data.get("params"),
                                      only=data.get("only"), between=between, question=data["question"],
                                      hypotheses=data.get("hypotheses"))
        from plexora.plugins.scimap.server import holdout

        try:
            # Patients set aside for confirmation are read only by a test written down first that asks for them alone.
            with holdout.confirming(data["notebook_id"], data.get("only"), expected):
                out = _analyzed(call, data, between, expected.heard(_heard(call)) if expected else _heard(call))
        except Exception as exc:
            if expected:
                expected.failed(getattr(exc, "message", None) or str(exc))
            raise
        if expected and isinstance(out, dict):
            # First: what the person asked, judged by the test written down for it. The table after it is corrected
            # for every row, most of which nobody asked about.
            out = {"asked": (said := expected.ended(out)), **out}
            beside = out.get("comparison")
            if said.get("how_to_read") and isinstance(beside, dict) and isinstance(beside.get("result"), str):
                # The screen's own headline ("of 89 pairs, none") read as the answer to what was asked (2026-12-30).
                lead = " ".join(f"{h['why']} Verdict: {h['verdict']}." for h in said.get("hypotheses") or [] if h.get("why"))
                out["comparison"] = {**beside, "result": f"Asked, and written down before the run: {lead} Every other "
                                                         f"row is a screen nobody asked about: {beside['result']}"}
            along = _seen_along(out, [h.get("row") or [] for h in data.get("hypotheses") or []])
            if along:
                out["asked"] = {**out["asked"], "seen_along_the_way": along}
        elif isinstance(out, dict) and (said := asked.told_again(data["notebook_id"], out)):
            out = {"asked": said, **out}
        if isinstance(out, dict) and tool == "python" and not data.get("cell_id") and author(call)["kind"] == "assistant":
            other = registry.also_does(" ".join(str(s or "") for s in ((data.get("params") or {}).get("title"), data.get("question"))))
            out = {**out, **({"analyses_like_this": other} if other else {})}
        if isinstance(out, dict) and not data.get("cell_id") and _one_type_at_a_time(data, tool, between):
            out = {**out, "every_cell_type": registry.EVERY_TYPE}
        if based and isinstance(out, dict) and out.get("status") == "done":
            out = {**out, "reference": based}    # nobody named it, and it sets the sign of every effect
        return {**({"read_as": read} if read else {}), **({"cells_named": sets} if sets else {}), **out} if isinstance(out, dict) else out

    def _one_type_at_a_time(data, tool, between) -> bool:
        """Whether a marker was compared between groups of samples inside one cell type alone: on `only` one type, or on a
        subset of the cells. The same for each type in turn was 27 steps for one question (2026-12-31)."""
        if tool == "expression" and between:
            held = agentsteps.labelled(data["notebook_id"])
            return any(column in held for column in data.get("only") or ())
        on = store.load(data["notebook_id"]).get("data_current") or notebooks.MAIN
        return tool == "compare" and (data.get("params") or {}).get("what") == "expression" and on != notebooks.MAIN

    def _seen_along(out, asked_rows) -> str | None:
        """The strongest row of a screen that nobody asked about, when it stands out by itself, as a fact: what it is
        worth in the answer is the model's to say. A screen read only for the asked row loses it."""
        table = (out.get("comparison") or {}).get("table") or out.get("table") or {}
        columns = [str(c).casefold() for c in table.get("columns") or []]
        if "p" not in columns or len(table.get("rows") or []) < 2:
            return None
        at, adjusted = columns.index("p"), next((columns.index(k) for k in ("adjusted p", "corrected p") if k in columns), None)
        asked = [[str(n).casefold() for n in row] for row in asked_rows if row]

        def is_asked(label):
            return any(all(n in label.casefold() for n in row) for row in asked)

        rows = [r for r in table["rows"] if isinstance(r[at], (int, float)) and not is_asked(str(r[0]))]
        if not rows:
            return None
        best = min(rows, key=lambda r: r[at])
        if best[at] > SEEN_ALONG_P:
            return None
        counted = table.get("of") or len(table["rows"])
        after = f", {best[adjusted]:.2g} once all {counted} rows are counted" if adjusted is not None and isinstance(best[adjusted], (int, float)) else ""
        return f"{best[0]}: p {best[at]:.2g} by itself{after}. The strongest row not asked about; no test was written down for it."

    def _analyzed(call, data, between, on_step):
        return agentsteps.analyze(
            data["notebook_id"], data.get("tool"), data.get("params"), cell_id=data.get("cell_id"),
            after=data.get("after"), views=data.get("views"), between=between, only=data.get("only"),
            confirm=bool(data.get("agreed")),
            on_clash=data.get("on_clash"), by=author(call, data.get("role") or "result"),
            on_step=on_step, clean=not data.get("skip_quality"),
            about=[h["row"] for h in data.get("hypotheses") or [] if h.get("row")] or [n if isinstance(n, list) else [n] for n in data.get("about") or []] or None)

    def gate(call, inp):
        from plexora.plugins.scimap.server import autogates

        data = _data(inp)
        usage.asked_for("gate")
        who = getattr(getattr(call, "session", None), "conversation", None) or {}
        return agentsteps.telling(data["notebook_id"], lambda: autogates.gate(
            data["notebook_id"], data["markers"], data.get("method"), again=bool(data.get("again")),
            after=data.get("after"), by=author(call, "result"), on_step=_heard(call), on_look=who.get("on_look"), call=call,
            credits_left=who.get("credits_left"), clean=not data.get("skip_quality")))

    def draw(call, inp):
        from plexora.plugins.scimap.server import outlinestep

        data = _data(inp)
        return agentsteps.telling(data["notebook_id"], lambda: outlinestep.drawn(
            data["notebook_id"], data["cell_id"], name=data.get("name"), leave_out=data.get("leave_out"),
            by=author(call, "result"), on_step=_heard(call)))

    def edit(call, inp):
        from plexora.plugins.scimap.server import handson
        from plexora.plugins.scimap.server.adapter import RunError

        data = _data(inp)
        where, by = data["notebook_id"], author(call, "result")
        if data.get("undo_rois") and (data.get("rois") or data.get("roi_files")):
            raise _error("invalid_input", "Undo the last change of ROIs, or make a new one, not both.")
        out = {}

        def work():
            if data.get("add_data"):
                out["add_data"] = handson.add_data(where, data["add_data"])
            if data.get("leave_out_images"):
                out["leave_out_images"] = handson.leave_out_data(where, data["leave_out_images"])
            if data.get("pixel_size"):
                out["pixel_size"] = handson.set_pixel_size(where, data["pixel_size"]["um_per_pixel"], data["pixel_size"].get("images"))
            if data.get("marker_names"):
                out["marker_names"] = handson.rename_markers(where, data["marker_names"])
            if data.get("sample_sheet"):
                out["sample_sheet"] = handson.samples_from(where, data["sample_sheet"])
            if data.get("samples"):
                out["samples"] = handson.set_samples(where, data["samples"])
            if data.get("gates"):
                out["gates"] = handson.set_gates(where, data["gates"], by=by, on_step=_heard(call))
            if data.get("undo_rois"):
                out["rois"] = handson.undo_rois(where)
            if data.get("rois"):
                out["rois"] = handson.change_rois(where, data["rois"], by=by, on_step=_heard(call))
            if data.get("roi_files"):
                out["roi_files"] = handson.rois_from(where, data["roi_files"], by=by, on_step=_heard(call))
            if data.get("save_template"):
                out["template"] = handson.save_template(where, data["save_template"]["name"], data["save_template"].get("cell_id"))
            if data.get("update_steps"):
                out["steps"] = handson.update_steps(where, on_step=_heard(call))
            if not out:
                raise _error("invalid_input", "Say what to change: one of the settings of this tool besides confirm.")
            return out
        try:
            return agentsteps.telling(where, work)
        except RunError as exc:
            if out:
                exc.message = f"{exc.message} The {' and '.join(out)} were changed before that."
                exc.args = (exc.message,)
            raise

    def save(call, inp):
        from plexora.plugins.scimap.server import handson

        data = _data(inp)
        who = getattr(getattr(call, "session", None), "conversation", None) or {}
        kept, key = who.get("files"), json.dumps(data, sort_keys=True, default=str)
        if kept is not None and key in kept and handson.has_file(data["notebook_id"], kept[key]["file"]):
            # The same call twice in a turn made `name` and `name-2`, two files with the same content (2026-12-31).
            return {**kept[key], "saved_before": "The same call earlier in this turn made this file. No second one was made."}
        made = handson.save_file(data["notebook_id"], data["what"], cell_id=data.get("cell_id"), name=data.get("name"),
                                 columns=data.get("columns"), fmt=data.get("format"), filename=data.get("filename"),
                                 settings=data.get("settings"), rows=data.get("rows"), text=data.get("text"),
                                 measures=data.get("measures"), panels=data.get("panels"), by=author(call), on_step=_heard(call),
                                 typed=bool((getattr(getattr(call, "session", None), "conversation", None) or {}).get("typed")))
        told = (getattr(getattr(call, "session", None), "conversation", None) or {}).get("on_file")
        if told:
            told(made["file"], made["size"], **({"figure": made["figure"]} if made.get("figure") else {}))
        if kept is not None:
            kept[key] = made
        return made

    def cells(call, inp):
        from plexora.plugins.scimap.server import naming, showcells

        data = _data(inp)
        step = data.pop("cell_id", None)
        reader = naming.Reader(data["notebook_id"])
        if step and not data.get("column"):
            column = reader._column_of_step(step)  # noqa: SLF001
            data["column"] = column if column and naming.one_of(data["group"], reader.values(column)) else None
        if not data.get("column") and not showcells.brightest(data["group"], reader.markers) and not reader.saying([data["group"]]):
            # "CD4+ CD8a+ T cell", "within 25 µm of Tumor": cells no column holds yet.
            data.update(cellsets.grouping(data["notebook_id"], data["group"], by=author(call), on_step=_heard(call)))
        made = showcells.show(data.pop("notebook_id"), data.pop("group"), **data)
        told = (getattr(getattr(call, "session", None), "conversation", None) or {}).get("on_file")
        for each in (made, *(made.get("regions") or ())):
            if told:
                told(each["file"], each["size"])
        return made

    def panel(call, inp):
        from plexora.plugins.scimap.server import panelcheck

        data = _data(inp)
        return panelcheck.of_notebook(data["notebook_id"], data.get("cell_types"))

    def describe(call, inp):
        data = _data(inp)
        if str(data.get("function") or "").startswith("pl."):
            from plexora.plugins.scimap.server import figures

            takes = figures.arguments(data["function"])
            if not takes:
                raise _error("invalid_input", f"SCIMAP Pro has no plot {data['function']!r}.")
            return {"function": data["function"], "arguments": takes,
                    "how": "Given to an open plot as `arguments` with scimap_change_step (action views)."}
        if data.get("function"):
            data["function"] = functionstep.named(data["function"])
            refused = functionstep.refusal(data["function"])
            card = functionstep.its_card(data["function"])
            if card:    # an analysis of its own does this: how that is asked for
                return {"use": f"tool {card!r}, not a function", **registry.record(card)}
            if refused:
                raise _error("invalid_input", refused)
            return functionstep.describe(data["function"])
        try:
            out = registry.record(str(data.get("tool") or ""))
        except KeyError:
            raise _error("invalid_input", registry.check(data.get("tool"), {})[0]) from None
        from plexora.plugins.scimap.server import profile

        here = profile.for_tool(data.get("notebook_id"), out["tool"])
        return {**out, "for_this_study": here} if here else out

    def search(call, inp):
        from plexora.plugins.scimap.server import viewertools

        data = _data(inp)
        found = registry.answers(data["query"], data.get("limit") or 8)
        also = viewertools.nearest(data["query"])
        return {**found, "in_the_viewer": also, "how_those_run": viewertools.TOOL} if also and isinstance(found, dict) else found

    def viewer(call, inp):
        """A search: a call that names a tool is run as that tool (`assistant.NotebookBackend`)."""
        from plexora.plugins.scimap.server import viewertools

        data = _data(inp)
        if data.get("tool"):
            raise _error("invalid_input", "The notebook's assistant runs these. From outside, call the tool itself.")
        return viewertools.find(data.get("find") or "")

    def change(call, inp):
        data = _data(inp)
        who = getattr(getattr(call, "session", None), "conversation", None) or {}
        if data.get("drop_data") and who.get("kind") != "assistant":
            # Dropping columns writes into the data: the notebook's assistant asks the person where that needs a yes.
            raise _error("invalid_input", "drop_data is the notebook's assistant's. From outside, remove the step on the page.")
        if data.get("cell_ids"):
            data["cell_ids"] = [_numbered(i, data["notebook_id"]) for i in data["cell_ids"]]
        return agentsteps.change(data["notebook_id"], data.get("cell_id"), data["action"],
                                 on_show=who.get("on_show"), **{k: data.get(k) for k in (
                                     "views", "position", "colors", "column", "version", "title",
                                     "data", "groups", "image", "cell_ids", "made_by")},
                                 drop_data=bool(data.get("drop_data")), on_viewer=who.get("on_viewer"))

    def look(call, inp):
        data = _data(inp)
        if data.get("file"):
            from plexora.plugins.scimap.server import figurebook

            return figurebook.seen(data["notebook_id"], data["file"])
        if not data.get("cell_id"):
            raise _error("invalid_input", "Which step's plot? Give its cell_id, or a saved picture's `file`.")
        data["view"] = data.get("view") or agentsteps.open_plot(data["notebook_id"], data["cell_id"])
        drawn = agentsteps.settings_of(data["notebook_id"], data["cell_id"], data["view"], data.get("settings"))
        out = agentsteps.picture(data["notebook_id"], data["cell_id"], data["view"], drawn)
        if data.get("settings") and drawn != agentsteps.settings_of(data["notebook_id"], data["cell_id"], data["view"]):
            # (2026-12-30: "now T cells as well" was looked at, and said to be on the page, which had not changed.)
            out["not_on_the_page"] = ("Only you saw this picture: the person's plot is as it was. To change theirs: scimap_analyze with "
                                      "this cell_id and `views`: the view and these settings.")
        return out

    def read(call, inp):
        data = _data(inp)
        if data.get("table") == everyimage.SAMPLES:
            at, rows = data.get("offset") or 0, data["rows"] if data.get("rows", agentsteps.TABLE_ROWS) != agentsteps.TABLE_ROWS else 100
            whole = everyimage.samples(data["notebook_id"], data.get("find"))
            return {"table": {"columns": whole["columns"], "rows": whole["rows"][at:at + rows], "of": len(whole["rows"]),
                              **({"from": at} if at else {})}}
        if not data.get("cell_id"):
            spent = (getattr(getattr(call, "session", None), "conversation", None) or {}).get("spent")
            return {**agentsteps.outline(data["notebook_id"]), **({"ai_credits": spent()} if spent else {})}
        if data.get("plot"):
            opts = agentsteps.settings_of(data["notebook_id"], data["cell_id"], data["plot"], data.get("settings"))
            return {"cell_id": data["cell_id"], **agentsteps.plot_numbers(
                data["notebook_id"], data["cell_id"], data["plot"], opts, offset=data.get("offset") or 0, find=data.get("find"),
                rows=data["rows"] if data.get("rows", agentsteps.TABLE_ROWS) != agentsteps.TABLE_ROWS else agentsteps.PLOT_ROWS)}
        if data.get("find"):
            body = notebooks.summary(data["notebook_id"], data["cell_id"])
            found = agentsteps.found_rows(body, data["find"])
            whole = everyimage.table(data["notebook_id"], body) if not found["rows"] else None
            if whole:    # an image or a patient by name
                found = {**found, "columns": whole["columns"], "rows": [r for r in whole["rows"] if agentsteps.names_all(r, data["find"])]}
                found["of"] = len(found["rows"])
            return {"cell_id": data["cell_id"], "table": found}
        if data.get("table") or data.get("offset"):
            body = notebooks.summary(data["notebook_id"], data["cell_id"])
            rows, other = data.get("rows") or agentsteps.TABLE_ROWS, data.get("table")
            if other in ("table", "main") and other not in [t.get("name") for t in body.get("tables") or []]:
                other = None  # the result's own table, called what the answer calls it
            whole = everyimage.table(data["notebook_id"], body) if other == everyimage.NAME else None
            if whole:
                at = data.get("offset") or 0
                return {"cell_id": data["cell_id"], "table": {"columns": whole["columns"], "rows": whole["rows"][at:at + rows],
                                                              "of": len(whole["rows"]), **({"from": at} if at else {})}}
            found = agentsteps.table(body, other, data.get("offset") or 0, rows)
            if found is None and other:
                names = [t["name"] for t in body.get("tables") or [] if t.get("name")]
                if other not in ("table", "main", agentsteps.saved_as(data["notebook_id"], data["cell_id"])) or data.get("offset"):
                    raise _error("invalid_input", f"This step has no table {other!r}. "
                                 + (f"It has {', '.join(names)}." if names else "Leave table out to read its rows."))
            if found is None and not data.get("offset"):
                found = agentsteps.main_table(body, rows)
            return {"cell_id": data["cell_id"], "table": found}
        return agentsteps.read(data["notebook_id"], data["cell_id"], rows=data.get("rows") or agentsteps.TABLE_ROWS)

    return [
        {**common, "name": "scimap.analyze", "tool_name": "scimap_analyze",
         "purpose": "Run one analysis in a notebook from start to finish: add its step (or change one), run it, "
                    "open its plots and, when asked, compare the result between groups of samples. Returns what "
                    "it found, over how many samples, and its first rows.",
         "permission": "source_file_write", "source_file_write": True, "persistent": True, "reversible": False,
         "execution": "job", "egress": "aggregates", "input_model": AnalyzeInput, "handler": analyze},
        {**common, "name": "scimap.panel.check", "tool_name": "scimap_check_panel",
         "purpose": "What this panel can name: for each cell type asked about, the markers it is known by, which other "
                    "cells carry them, which markers would settle it, and the rules to name the cells with.",
         "permission": "read", "input_model": PanelInput, "handler": panel},
        # Not tagged `analysis`: "gate CD8" with no notebook named is the viewer's gating (policy.validate_scope).
        {**common, "name": "scimap.gate", "tool_name": "scimap_gate", "tags": ("scimap", "notebook"),
         "purpose": "Gate markers in every image as one step: by looking at the staining (more accurate, uses "
                    "credits) or fitted to the values. Gates that are there are used as they are.",
         "permission": "source_file_write", "source_file_write": True, "persistent": True, "reversible": False,
         "execution": "job", "egress": "aggregates", "input_model": GateInput, "handler": gate},
        {**common, "name": "scimap.regions.draw", "tool_name": "scimap_draw_rois", "tags": ("scimap", "notebook"),
         "purpose": "Keep the outlines an `outline` step found as ROIs: seen and edited in the viewer, undone, and read by "
                    "every analysis that takes a region.",
         "permission": "source_file_write", "source_file_write": True, "persistent": True, "reversible": False,
         "execution": "job", "egress": "aggregates", "input_model": DrawInput, "handler": draw},
        {**common, "name": "scimap.data.edit", "tool_name": "scimap_edit_data", "tags": ("scimap", "notebook"),
         "purpose": "Change by hand what the person asks for: a gate, the samples' details (typed or a sheet), the pixel size, "
                    "marker names, ROIs (rename, delete, read from files), the images and tables in the data, a template of cell "
                    "types; or run every out-of-date step again. Returns what was there before.",
         "permission": "source_file_write", "source_file_write": True, "persistent": True, "reversible": False,
         "execution": "job", "egress": "aggregates", "input_model": EditInput, "handler": edit},
        {**common, "name": "scimap.file.save", "tool_name": "scimap_save_file", "tags": ("scimap", "notebook"),
         "purpose": "Save a plot, a picture of the tissue, a table, the cells, the data, the notebook or a page written for "
                    "somebody (a one-page summary with figures) as a file the person can download.",
         "permission": "reversible_write", "persistent": True, "reversible": True,
         "execution": "job", "egress": "aggregates", "input_model": SaveInput, "handler": save},
        {**common, "name": "scimap.tool.describe", "tool_name": "scimap_describe_tool",
         "purpose": "One analysis tool whole: what it is for and not for, its settings with defaults, its plots, "
                    "how its result is tested between groups, and what comes next.",
         "permission": "read", "input_model": DescribeInput, "handler": describe},
        {**common, "name": "scimap.tool.search", "tool_name": "scimap_find_tool",
         "purpose": "Find the analysis for a question: the notebook's tools and every other SCIMAP Pro function.",
         "permission": "read", "input_model": SearchInput, "handler": search},
        {**common, "name": "scimap.viewer.use", "tool_name": "scimap_use_viewer", "tags": ("scimap", "notebook"),
         "purpose": "Everything else Plexora can do with an image, found by words and then run: look at single cells, explain "
                    "one, focus, artifact and alignment checks, count cells in an ROI, draw one, 3-D, datasets.",
         "permission": "read", "cacheable": False, "input_model": ViewerInput, "handler": viewer},
        {**common, "name": "scimap.notebook.read", "tool_name": "scimap_read_notebook",
         "purpose": "A notebook in outline (data, every step with what it found, what can run), one step's "
                    "result and tables, or the numbers one of its plots draws.",
         "permission": "read", "egress": "aggregates", "cacheable": False, "input_model": ReadInput, "handler": read},
        {**common, "name": "scimap.step.look", "tool_name": "scimap_look_at_plot",
         "purpose": "See one of a step's plots as an image. Only when the numbers do not settle the question.",
         "permission": "read", "egress": "rendered_pixels", "visual_output": True, "input_model": LookInput,
         "handler": look},
        {**common, "name": "scimap.cells.show", "tool_name": "scimap_show_cells", "tags": ("scimap", "notebook"),
         "purpose": "Show the person examples of the cells of a group on the tissue, picked at random across images, and see "
                    "them yourself, with what each one measures: whether they are what they are called. With `region`, the part of the "
                    "image they sit in as well.",
         "permission": "read", "egress": "rendered_pixels", "visual_output": True, "input_model": CellsInput, "handler": cells},
        {**common, "name": "scimap.step.change", "tool_name": "scimap_change_step",
         "purpose": "Work the page as the person does: go to a step, change which plots it shows and how they look "
                    "(settings, order, color maps, colors of groups), put back an earlier version, fold, move, "
                    "remove (one step, several, or all the assistant added; with the columns they wrote), restore or stop "
                    "a step, rename the notebook. Nothing is computed again.",
         "permission": "reversible_write", "persistent": True, "input_model": ChangeInput, "handler": change},
        {**common, "name": "scimap.questions.read", "tool_name": "scimap_read_questions",
         "purpose": "The notebook's questions: each hypothesis, its declared test, what the data says about it now, "
                    "its limits and open objections.",
         "permission": "read", "egress": "aggregates", "cacheable": False, "input_model": NotebookOnly,
         "handler": read_questions},
        {**common, "name": "scimap.questions.record", "tool_name": "scimap_record_question",
         "purpose": "Write down a question, a hypothesis or a rival one, the test that would show it (before it is "
                    "run), or an objection to a hypothesis; close or remove one.",
         "permission": "reversible_write", "persistent": True, "input_model": RecordInput, "handler": ask},
        {**common, "name": "scimap.questions.test", "tool_name": "scimap_test_question",
         "purpose": "Run a hypothesis's declared test as notebook steps and return the verdict, over samples and "
                    "corrected for the hypotheses tested with it.",
         "permission": "source_file_write", "source_file_write": True, "persistent": True, "reversible": False,
         "execution": "job", "egress": "aggregates", "input_model": RunTestInput, "handler": run_test},
        *lookups.specs(Base, common),
        *notes.specs(Base, common, author),
        *tasks.specs(Base, common, author),
    ]


def _brief(body):
    """A summary small enough for a model: no per-cell arrays, no per-image grids."""
    from plexora.plugins.scimap.server import results

    drop = {"x", "y", "codes", "values"}
    return {k: v for k, v in (results.for_page(body) or {}).items() if k not in drop}


def capabilities():
    from plexora.agent.registry import Capability

    specs = notebook_specs()
    if catalog.registryPath() is not None:
        specs += function_specs() + meta_specs()
    return [Capability(**spec) for spec in specs]
