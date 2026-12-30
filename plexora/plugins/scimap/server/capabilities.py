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

from typing import Any, Literal

from plexora.plugins.scimap.server import catalog, lexicon

OWNER = "scimappro"
NOTEBOOK_OWNER = "scimap"
#: How long an agent's call waits for its run before answering "still running".
WAIT_SECONDS = 600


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
                raise _error("invalid_input", exc.message) from exc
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


def assistant_specs(Base, common):
    """What the assistant works a notebook with (agentsteps.py): whole analyses rather than clicks. Each is the
    page's own operations on the page's own steps, described by the one registry (registry.py)."""
    from pydantic import Field

    from plexora.plugins.scimap.server import agentsteps, asked, functionstep, lookups, notebooks, notes, registry, store, tasks
    from plexora.plugins.scimap.server import usage

    class Between(Base):
        by: str = Field(description="The sample column that holds the groups, e.g. a condition or response.")
        replicate: str | None = Field(None, description="What counts as one sample: the patient column when a "
                                                        "patient has several images. Left out: the notebook's own.")
        test: str | None = Field(None, description='"compare" (the default), "association" or "survival".')
        settings: dict[str, Any] = Field(default_factory=dict, description="Other settings of that tool.")

    class Expect(Base):
        text: str = Field(description="One plain sentence.")
        row: list[str] = Field(description="What it is about, as named in the data: a cell type, a marker, or the two "
                                           "cell types of a pair.")
        expect: Literal["more", "less", "higher", "lower", "closer_together", "farther_apart"]
        group: str | None = Field(None, description="With `between`: the group that should be higher or lower.")
        role: Literal["main", "rival"] | None = None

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
                              "set it, such as {\"image_group\": \"stage\", \"from\": [\"a type\"], \"to\": [\"another\"]}. "
                              "`arguments` beside settings: anything else the plot's SCIMAP Pro function takes, such as "
                              "{\"cmap\": \"magma\", \"orderXAxis\": [\"B cell\", \"T cell\"]}. Left out: the tool's own.")
        between: Between | None = Field(None, description="Also compare the result between groups of samples: "
                                                          "a second step, testing across samples.")
        only: dict[str, list[str] | dict[str, Any]] | None = Field(
            None, description='Run it on these cells only: a column and the values to keep, such as {"cell_type": '
                              '["Macrophage"]}. Samples are values of the image column.')
        cell_id: str | None = Field(None, description="Change and rerun this step instead of adding one.")
        after: str | None = Field(None, description="Put the new step after this cell_id. Left out: at the end.")
        role: Literal["result", "check"] = Field("result", description='"check": supporting work, folded away on '
                                                 "the page.")
        agreed: bool = Field(False, description="Only after the person agreed to what a needs_answer reply asked.")
        confirm: bool = Field(False, description="True: the person asked for this analysis, which writes its result "
                                                 "into the notebook's working file.")
        on_clash: Literal["overwrite", "keep_both"] | None = None
        skip_quality: bool = Field(False, description="True only when the person said to leave the quality check out.")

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
        skip_quality: bool = Field(False, description="True only when the person said to leave the quality check out: "
                                                      "it runs before the first step that says what the cells are.")
        after: str | None = Field(None, description="Put a new step after this cell_id. Left out: at the end.")
        confirm: bool = Field(False, description="True: the person asked for these gates, which are kept in the "
                                                 "viewer and in the notebook's working file.")

    class PanelInput(Base):
        notebook_id: str
        cell_types: list[str] = Field(min_length=1, max_length=20, description="The cell types the question is "
                                                                               "about, in plain words.")

    class DescribeInput(Base):
        tool: str | None = Field(None, description="A tool id.")
        function: str | None = Field(None, description="Or a SCIMAP Pro function without a tool, ns.name.")

    class SearchInput(Base):
        query: str = Field(description="What to learn or compute, in plain words.")
        limit: int = Field(8, ge=1, le=20)

    class ChangeInput(Base):
        notebook_id: str
        cell_id: str | None = Field(None, description="The step. Left out only for actions title and data.")
        action: Literal["show", "views", "colors", "version", "open", "close", "remove", "restore", "move", "keep",
                        "stop", "title", "data"] = Field(
            description="show: bring the page to the step. views: the plots it shows and how they look. colors: its "
                        "groups' colors. version: list its earlier results, or with `version` put one back. open and "
                        "close: unfold and fold it. keep: accept a result marked outdated. title: rename the notebook. data: "
                        "which data new steps start on.")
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

    class LookInput(Base):
        notebook_id: str
        cell_id: str
        view: str = Field(description="A plot id listed under the step's `plots`.")
        settings: dict[str, Any] = Field(default_factory=dict, description="The plot's own settings. Left out: as the "
                                                                           "step shows it.")

    class ReadInput(Base):
        notebook_id: str
        cell_id: str | None = Field(None, description="One step's result; left out, the whole notebook in outline.")
        plot: str | None = Field(None, description="One of the step's plots by id: the numbers it draws, such as the "
                                                   "share in each distance bin.")
        settings: dict[str, Any] = Field(default_factory=dict, description="With plot: its settings. Left out: as the "
                                                                           "step shows it.")
        table: str | None = Field(None, description="One of the step's other_tables.")
        offset: int = Field(0, ge=0)
        rows: int = Field(agentsteps.TABLE_ROWS, ge=1, le=200)

    class TestInput(Base):
        tool: str = Field(description="The analysis that would show it.")
        params: dict[str, Any] = Field(default_factory=dict)
        only: dict[str, list[str] | dict[str, Any]] | None = Field(None, description="As in scimap_analyze: the cells it is about.")
        between: Between | None = Field(None, description="The groups to compare. Left out only for a tool that "
                                                          "tests by itself (interaction: against chance).")
        row: list[str] = Field(description="What the hypothesis is about, as named in the data: one cell type or "
                                           "marker, or the two cell types of a pair.")
        expect: Literal["more", "less", "higher", "lower", "closer_together", "farther_apart"]
        group: str | None = Field(None, description="With `between`: the group that should be higher or lower.")
        why: str | None = Field(None, description="Why these settings, in a few words.")

    class RecordInput(Base):
        notebook_id: str
        kind: Literal["question", "hypothesis", "test", "critique", "addressed", "edit", "close", "reopen"]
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

        out = questions.ledger(_data(inp)["notebook_id"])
        for q in out["questions"]:
            for h in q["hypotheses"]:
                for key in ("effect", "tone", "sign", "held", "by"):
                    h.pop(key, None)
        return out

    def _heard(call):
        return (getattr(getattr(call, "session", None), "conversation", None) or {}).get("on_step")

    def author(call, role=None):
        who = getattr(getattr(call, "session", None), "conversation", None) or {}
        return {"kind": who.get("kind") or "agent", "conversation": who.get("id"), "turn": who.get("turn"),
                "role": role}

    def analyze(call, inp):
        data = _data(inp)
        usage.asked_for(data.get("tool"))
        return agentsteps.telling(data["notebook_id"], lambda: _asked_analysis(call, data), data.get("tool"))

    def _asked_analysis(call, data):
        data = agentsteps.placed_right(data.get("tool"), data)
        between = data.get("between")
        if between is not None and not isinstance(between, dict):
            between = {"by": str(between)}
        if between:
            between = {k: v for k, v in {**(between.get("settings") or {}), **between}.items()
                       if v is not None and k != "settings"}
        expected = None
        tool = data.get("tool") or next((c["tool"] for c in store.load(data["notebook_id"])["cells"]
                                         if c["id"] == data.get("cell_id")), None)
        if not data.get("cell_id"):
            data["params"], data["only"], data["hypotheses"] = agentsteps.on_one_type(
                data["notebook_id"], tool, data.get("params"), between, data.get("only"), data.get("hypotheses"))
        if data.get("question") and data.get("role") != "check":
            expected = asked.Expected(data["notebook_id"], author(call), tool=tool, params=data.get("params"),
                                      only=data.get("only"), between=between, question=data["question"],
                                      hypotheses=data.get("hypotheses"))
        try:
            out = _analyzed(call, data, between, expected.heard(_heard(call)) if expected else _heard(call))
        except Exception as exc:
            if expected:
                expected.failed(getattr(exc, "message", None) or str(exc))
            raise
        if expected and isinstance(out, dict):
            # First: what the person asked, judged by the test written down for it. The table after it is corrected
            # for every row, most of which nobody asked about.
            out = {"asked": expected.ended(out), **out}
        return out

    def _analyzed(call, data, between, on_step):
        return agentsteps.analyze(
            data["notebook_id"], data.get("tool"), data.get("params"), cell_id=data.get("cell_id"),
            after=data.get("after"), views=data.get("views"), between=between, only=data.get("only"),
            confirm=bool(data.get("agreed")),
            on_clash=data.get("on_clash"), by=author(call, data.get("role") or "result"),
            on_step=on_step, clean=not data.get("skip_quality"))

    def gate(call, inp):
        from plexora.plugins.scimap.server import autogates

        data = _data(inp)
        usage.asked_for("gate")
        who = getattr(getattr(call, "session", None), "conversation", None) or {}
        return agentsteps.telling(data["notebook_id"], lambda: autogates.gate(
            data["notebook_id"], data["markers"], data.get("method"), again=bool(data.get("again")),
            after=data.get("after"), by=author(call, "result"), on_step=_heard(call), on_look=who.get("on_look"), call=call,
            credits_left=who.get("credits_left"), clean=not data.get("skip_quality")))

    def panel(call, inp):
        from plexora.plugins.scimap.server import panelcheck

        data = _data(inp)
        return panelcheck.of_notebook(data["notebook_id"], data["cell_types"])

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
            refused = functionstep.refusal(data["function"])
            if refused:
                raise _error("invalid_input", refused)
            return functionstep.describe(data["function"])
        try:
            return registry.record(str(data.get("tool") or ""))
        except KeyError:
            raise _error("invalid_input", registry.check(data.get("tool"), {})[0]) from None

    def search(call, inp):
        data = _data(inp)
        return {"found": registry.search(data["query"], data.get("limit") or 8)}

    def change(call, inp):
        data = _data(inp)
        who = getattr(getattr(call, "session", None), "conversation", None) or {}
        return agentsteps.change(data["notebook_id"], data.get("cell_id"), data["action"],
                                 on_show=who.get("on_show"), **{k: data.get(k) for k in (
                                     "views", "position", "colors", "column", "version", "title",
                                     "data")})

    def look(call, inp):
        data = _data(inp)
        return agentsteps.picture(data["notebook_id"], data["cell_id"], data["view"],
                                  agentsteps.settings_of(data["notebook_id"], data["cell_id"], data["view"],
                                                         data.get("settings")))

    def read(call, inp):
        data = _data(inp)
        if not data.get("cell_id"):
            return agentsteps.outline(data["notebook_id"])
        if data.get("plot"):
            opts = agentsteps.settings_of(data["notebook_id"], data["cell_id"], data["plot"], data.get("settings"))
            return {"cell_id": data["cell_id"], **agentsteps.plot_numbers(
                data["notebook_id"], data["cell_id"], data["plot"], opts, offset=data.get("offset") or 0,
                rows=data["rows"] if data.get("rows", agentsteps.TABLE_ROWS) != agentsteps.TABLE_ROWS else agentsteps.PLOT_ROWS)}
        if data.get("table") or data.get("offset"):
            body = notebooks.summary(data["notebook_id"], data["cell_id"])
            rows, other = data.get("rows") or agentsteps.TABLE_ROWS, data.get("table")
            found = agentsteps.table(body, other, data.get("offset") or 0, rows)
            if found is None and other:
                names = [t["name"] for t in body.get("tables") or [] if t.get("name")]
                if other not in ("table", "main") or data.get("offset"):
                    raise _error("invalid_input", f"This step has no table {other!r}. "
                                 + (f"It has {', '.join(names)}." if names else "Leave table out to read its rows."))
                found = agentsteps.main_table(body, rows)
            return {"cell_id": data["cell_id"], "table": found}
        return agentsteps.digest(data["notebook_id"], data["cell_id"], rows=data.get("rows") or agentsteps.TABLE_ROWS)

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
        {**common, "name": "scimap.tool.describe", "tool_name": "scimap_describe_tool",
         "purpose": "One analysis tool whole: what it is for and not for, its settings with defaults, its plots, "
                    "how its result is tested between groups, and what comes next.",
         "permission": "read", "input_model": DescribeInput, "handler": describe},
        {**common, "name": "scimap.tool.search", "tool_name": "scimap_find_tool",
         "purpose": "Find the analysis for a question: the notebook's tools and every other SCIMAP Pro function.",
         "permission": "read", "input_model": SearchInput, "handler": search},
        {**common, "name": "scimap.notebook.read", "tool_name": "scimap_read_notebook",
         "purpose": "A notebook in outline (data, every step with what it found, what can run), one step's "
                    "result and tables, or the numbers one of its plots draws.",
         "permission": "read", "egress": "aggregates", "cacheable": False, "input_model": ReadInput, "handler": read},
        {**common, "name": "scimap.step.look", "tool_name": "scimap_look_at_plot",
         "purpose": "See one of a step's plots as an image. Only when the numbers do not settle the question.",
         "permission": "read", "egress": "rendered_pixels", "visual_output": True, "input_model": LookInput,
         "handler": look},
        {**common, "name": "scimap.step.change", "tool_name": "scimap_change_step",
         "purpose": "Work the page as the person does: go to a step, change which plots it shows and how they look "
                    "(settings, order, color maps, colors of groups), put back an earlier version, fold, move, "
                    "remove, restore or stop a step, rename the notebook. Nothing is computed again.",
         "permission": "reversible_write", "persistent": True, "input_model": ChangeInput, "handler": change},
        {**common, "name": "scimap.questions.read", "tool_name": "scimap_read_questions",
         "purpose": "The notebook's questions: each hypothesis, its declared test, what the data says about it now, "
                    "its limits and open objections.",
         "permission": "read", "egress": "aggregates", "cacheable": False, "input_model": NotebookOnly,
         "handler": read_questions},
        {**common, "name": "scimap.questions.record", "tool_name": "scimap_record_question",
         "purpose": "Write down a question, a hypothesis or a rival one, the test that would show it (before it is "
                    "run), or an objection to a hypothesis.",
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
