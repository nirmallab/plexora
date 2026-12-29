"""From a dataset plan to registered projects, through the one creation service.

The plan (`dataset_plan`) says which files make which project; this turns it
into project specs -- the `PROJECT_SPEC_KEYS` vocabulary the Python API and
`plexora dataset create --from` read -- and registers them with
`plexora.create_dataset`, so a dataset made from the dialog is made exactly as
one made from a script. Files are referenced where they are; nothing is copied.

A loose project is `{image, name, segmentation?, data?, subset?,
channel_names?}`. A run or store (Xenium, Visium, SpatialData, DICOM) is
`{paths: [root, mask?, table?], name}`, registered by detection as Import
Sample registers it, because its parts are not files `create_project` can be
told about one by one.

Where the files are decides the rest. On a data node a spec names the node
(`node`), and the node reads its own files as `create_project` already
arranges. On a files-only server (`sftp://`) every project is a `paths` spec
with each file's role stated in `answers` (`added-as:`), because that is the
route that streams an image and a mask from such a server and copies its CSV
table across (`replace_project_data`). In a bucket (`s3://`, `gs://`, a web
host that lists) it is the same `paths` spec WITHOUT the table: images and
masks stream, but a cohort's CSVs are tens of gigabytes nobody asked to copy,
so each stays paired in the dataset's `meta["tables"]` and is attached from
the sample when it is wanted. A sample whose folder holds more than one image
(an Orion slide and its H&E) is a `paths` spec anywhere, its other images
going in as layers (`images-grouping: layers`), since `create_project` takes
one image.

What the plan knew that the projects do not -- the folder each sample was
filed under, the tables left behind, where it was scanned -- is kept in the
dataset's `meta` (`remember_plan`).

Creation is a background task (`layer_jobs`, pseudo-sample `dataset-build`):
every path is checked first, then each project is registered in turn, and one
that fails is reported and skipped rather than stopping the rest --
`create_dataset` raises on the first failure and keeps what landed, so the
task resumes it with the specs that remain.
"""

from __future__ import annotations

import threading

TASK_OWNER = "dataset-build"

BUILD_STAGES = {
    "checking": (0, 5, "Checking files"),
    "registering": (5, 97, "Registering projects"),
}

#: token -> the build's record: `{name, projects: [...], dataset, error}`.
_BUILDS: dict = {}
_LOCK = threading.Lock()


def spec_for(project, place=None) -> dict | None:
    """One plan project as a project spec, or None when it cannot be made.

    @param place - the plan's `place`: None on this computer.
    """
    if project.get("status") == "unavailable":
        return None
    kind = (place or {}).get("kind")
    image = project["image"]
    extras = [project.get(slot) for slot in ("mask", "table")]
    if project["kind"] == "bundle":
        paths = [image["path"]] + [slot["path"] for slot in extras
                                   if slot and slot.get("path") and not slot.get("bundled")]
        spec = {"paths": paths, "name": project["name"]}
        if kind == "node":
            spec["node"] = place["name"]
        if project.get("existing"):
            spec["exist_ok"] = True
        return spec
    mask, table = extras
    shared = bool(table and (table.get("subset") or {}).get("value") is not None)
    if kind in ("sftp", "web") or (project.get("layers") and not shared):
        # A table one row filter away from this sample is `create_project`'s
        # alone to read, so such a sample keeps its one image.
        return _paths_spec(project, place)
    spec = {"image": image["path"], "name": project["name"]}
    if mask and mask.get("path"):
        spec["segmentation"] = mask["path"]
    if table and table.get("path"):
        spec["data"] = table["path"]
        if table.get("subset") and table["subset"].get("value") is not None:
            spec["subset"] = {"column": table["subset"]["column"],
                              "value": table["subset"]["value"]}
    channels = project.get("channels") or {}
    if channels.get("names"):
        spec["channel_names"] = list(channels["names"])
    if kind == "node":
        spec["node"] = place["name"]
    if project.get("existing"):
        spec["exist_ok"] = True
    return spec


def _paths_spec(project, place=None) -> dict:
    """A project as the files Import Sample is given.

    Each file's role is said (`added-as:`), so a whole-cell mask is never read
    as a second image and a table never has to be guessed at. The sample's
    other images are its layers. The channel list goes in as a file: Import
    Sample names the image's channels from it. In a bucket the table is left
    out (see the module's docstring).
    """
    kind = (place or {}).get("kind")
    paths = [project["image"]["path"]]
    answers = {}
    layers = [layer["path"] for layer in project.get("layers") or () if layer.get("path")]
    if layers:
        paths += layers
        answers["images-grouping"] = "layers"
    for slot in ("mask",) if kind == "web" else ("mask", "table"):
        found = project.get(slot)
        if found and found.get("path"):
            paths.append(found["path"])
            answers[f"added-as:{found['path']}"] = slot
    channels = project.get("channels") or {}
    if channels.get("names") and channels.get("path"):
        paths.append(channels["path"])
    spec = {"paths": paths, "name": project["name"]}
    if answers:
        spec["answers"] = answers
    if kind == "node":
        spec["node"] = place["name"]
    if project.get("existing"):
        spec["exist_ok"] = True
    return spec


def remember_plan(dataset_id, plan, names, arranged=None) -> None:
    """Keep in the dataset's `meta` what its plan knew and its projects do not.

    - `groups`: `{project: group}`, the folder each sample was filed under
      when the tree sorted its samples into folders (`CRC/`, `Melanoma/`).
    - `tables`: `{project: {path, name}}`, the cell table a bucket's sample
      was paired with and that was not copied (see the module's docstring).
    - `source`: the folders scanned and where they are.
    - `samples`: each sample's details (patient, response), when a sheet or
      the user gave them (`arrange`), and which files AI placed.

    Merged into what the dataset already keeps, so adding samples to it later
    adds to these rather than replacing them.

    @param names - the projects that were made (or adopted) from the plan.
    """
    from plexora.server.models import datasets as registry

    found = registry.find(dataset_id)
    if found is None:
        return
    made = set(names)
    web = (plan.get("place") or {}).get("kind") == "web"
    groups = dict(found.meta.get("groups") or {})
    tables = dict(found.meta.get("tables") or {})
    for project in plan["projects"]:
        name = project["name"]
        if name not in made:
            continue
        if project.get("group"):
            groups[name] = project["group"]
        table = project.get("table") or {}
        if web and table.get("path"):
            tables[name] = {"path": table["path"], "name": table.get("name") or ""}
    source = {"roots": list(plan.get("roots") or ()), "place": plan.get("place")}
    if (arranged or {}).get("by_ai"):
        source["arranged_by_ai"] = list(arranged["by_ai"])
    registry.describe(dataset_id, meta={
        "groups": groups or None,
        "tables": tables or None,
        "source": source,
        **_sample_details(found.meta.get("samples"), plan, made, (arranged or {}).get("samples")),
    })


def _sample_details(held, plan, made, given) -> dict:
    """`{"samples": table}` with the new samples' details beside those the
    dataset has, keyed by project; `{}` when none were given."""
    if not given or not given["columns"]:
        return {}
    table = {"key": "imageid", "columns": list((held or {}).get("columns") or ()),
             "rows": dict((held or {}).get("rows") or {})}
    table["columns"] += [c for c in given["columns"] if c not in table["columns"]]
    for project in plan["projects"]:
        values = given["rows"].get(project["id"]) or {}
        if project["name"] in made and any(values.values()):
            table["rows"][project["name"]] = {**(table["rows"].get(project["name"]) or {}), **values}
    return {"samples": table}


def specs_for(plan, only=None, extra=None) -> list:
    """`[(project id, spec)]` for every project the plan can make.

    @param only - project ids to keep; everything else is left out.
    @param extra - `{project id: spec keys}` to add: a table's corrected columns.
    """
    wanted = set(only) if only else None
    found = []
    for project in plan["projects"]:
        if wanted is not None and project["id"] not in wanted:
            continue
        spec = spec_for(project, plan.get("place"))
        if spec is not None:
            if "image" in spec and spec.get("data"):
                spec.update((extra or {}).get(project["id"]) or {})
            found.append((project["id"], spec))
    return found


def spec_document(plan, name, description="", only=None) -> dict:
    """The file `plexora dataset create NAME --from FILE` reads, for this plan.

    @param only - project ids to keep (the samples ticked in the dialog).
    """
    return {"name": name, "description": description or "",
            "projects": [spec for _id, spec in specs_for(plan, only)]}


def build(plan, *, name, description="", exist_ok=False, only=None,
          on_progress=None, cancel=None, report_to=None, arranged=None) -> dict:
    """Register the plan's projects into dataset `name`. Synchronous.

    @param on_progress - `on_progress(done, total, project_name)`.
    @param report_to - a dict whose `projects` is kept current as each
        project starts and settles, for a poller to read.
    @param arranged - what `arrange.for_build` adds: columns and sample details.
    @returns `{dataset, projects: [{id, name, status, error, warnings}]}`,
        `status` being `created`, `adopted`, `failed` or `skipped`.
    """
    from plexora import datasets as api
    from plexora.server.models import datasets as registry

    by_id = {project["id"]: project for project in plan["projects"]}
    pairs = specs_for(plan, only, (arranged or {}).get("specs"))
    results = {}
    for project in plan["projects"]:
        if only and project["id"] not in only:
            continue
        record = {"id": project["id"], "name": project["name"], "status": "pending",
                  "error": None, "warnings": list(project.get("warnings") or ())}
        if project.get("status") == "unavailable":
            record.update(status="failed",
                          error=f"{project['image']['name']} is no longer there.")
        elif project.get("existing") and project.get("table") and project["kind"] != "bundle":
            record["warnings"].append(
                "Already imported: its mask is attached, its table is left as it was.")
        results[project["id"]] = record

    def publish():
        if report_to is not None:
            report_to["projects"] = [dict(r) for r in results.values()]

    ids = [project_id for project_id, _spec in pairs]
    total = len(ids)
    remaining = [spec for _pid, spec in pairs]
    dataset, first, offset = None, True, 0

    def progress(index, _count, spec):
        if spec is None:
            return
        position = offset + index
        results[ids[position]]["status"] = "registering"
        publish()
        if on_progress is not None:
            on_progress(position, total, results[ids[position]]["name"])

    publish()
    while remaining and not (cancel is not None and cancel.is_set()):
        try:
            dataset = api.create_dataset(
                name, projects=remaining, description=description if first else "",
                exist_ok=exist_ok or not first, on_progress=progress, cancel=cancel)
            for position in range(offset, offset + len(remaining)):
                if results[ids[position]]["status"] == "registering":
                    _settle(results[ids[position]], by_id)
            remaining = []
        except api.DatasetCreateError as error:
            dataset = error.dataset or dataset
            # Registration is in order and stops at the first failure, so the
            # failed entry is the one after everything that was created.
            failed_at = len(error.created)
            for position in range(offset, offset + failed_at):
                _settle(results[ids[position]], by_id)
            record = results[ids[offset + failed_at]]
            record["status"] = "failed"
            record["error"] = str(error.cause or error)
            remaining = remaining[failed_at + 1:]
            offset += failed_at + 1
        first = False
        publish()
    for record in results.values():
        if record["status"] in ("pending", "registering"):
            record["status"] = "skipped"
    publish()
    if dataset is None:
        found = registry.find_by_name(name)
        if found is not None:
            dataset = api.Dataset._from_record(found)
    if dataset is not None:
        remember_plan(dataset.id, plan, [r["name"] for r in results.values()
                                         if r["status"] in ("created", "adopted")], arranged)
    if on_progress is not None:
        on_progress(total, total, None)
    return {"dataset": dataset, "projects": list(results.values())}


def _settle(record, by_id):
    project = by_id[record["id"]]
    record["status"] = "adopted" if project.get("existing") else "created"
    said = name_channels_after(record["name"], project)
    if said:
        record["warnings"].append(said)


def name_channels_after(name, project) -> str | None:
    """Apply a channel list the plan could not check before registration.

    On a data node the plan may not know an image's channel count
    (`spatialbridge.grouping`'s channel slot), so the names wait until the sample is
    registered and the count is in its record. Applied when the lengths
    match, the way the viewer's own channel-names upload applies a list.

    @returns A sentence when the list was not applied, else None.
    """
    from plexora.datasource import rename_channels

    names = (project.get("channels") or {}).get("names_after")
    if not names:
        return None
    try:
        # Just registered, so nothing has it cached (as `import_sample`'s own
        # `_name_reference_channels`).
        rename_channels(name, list(names))
    except (ValueError, KeyError) as error:
        return f"Channel names not applied: {error}"
    return None


def check_name(name, *, exist_ok=False) -> None:
    """Refuse a dataset name that is empty, or taken without `exist_ok`."""
    from plexora.server.models import datasets as registry

    if not str(name or "").strip():
        raise ValueError("Name the dataset.")
    found = registry.find_by_name(str(name).strip())
    if found is not None and not exist_ok:
        raise FileExistsError(f"There is already a dataset called {found.name}.")


def start_build(token, plan, *, name, description="", exist_ok=False,
                only=None, root=None, arranged=None) -> dict:
    """Run `build` as a background task filed under `token`; its first status.

    `root`: where the new projects' records are written, when the request
    named one of the user's locations (library.root_for_new_projects) --
    carried into the task's own thread, which a request's context is not."""
    from plexora import paths
    from plexora.server.models import dataset_plan, layer_jobs

    if (TASK_OWNER, token) in layer_jobs.running_tasks(prefix=token):
        # A second Create while this scan's build runs: `start_task` would
        # leave the running task alone, so its record has to be left too --
        # a fresh one here would be the one polled, and never written.
        return build_status(token)
    check_name(name, exist_ok=exist_ok)
    plan = dataset_plan.verify(plan)
    state = {"name": str(name).strip(), "projects": [], "dataset": None,
             "error": None, "label": None}
    with _LOCK:
        _BUILDS[token] = state

    def work(stage, report, cancel):
        stage("checking")
        stage("registering")

        def progress(done, total, project_name):
            state["label"] = (f"Registering {done + 1} of {total}: {project_name}"
                              if project_name else None)
            report(done, total)

        try:
            with paths.new_projects_in(root):
                result = build(plan, name=state["name"], description=description,
                               exist_ok=exist_ok, only=only, cancel=cancel,
                               on_progress=progress, report_to=state, arranged=arranged)
        except Exception as error:
            state["error"] = str(error)
            raise
        state["dataset"] = result["dataset"]

    layer_jobs.start_task(TASK_OWNER, token, work, stages=BUILD_STAGES, mirror={
        "key": f"dataset-build:{token}", "get": f"/datasets/scan/{token}/create",
        "answer": lambda: build_status(token),
        "cancel": f"/datasets/scan/{token}/create/cancel",
        "cancelled": {"cancelled": True}})
    return build_status(token)


def build_status(token) -> dict:
    """`{status, progress, stage_label, projects, dataset, error}`."""
    from plexora.server.models import layer_jobs

    with _LOCK:
        state = _BUILDS.get(token)
    if state is None:
        raise KeyError(token)
    record = layer_jobs.tasks(TASK_OWNER, prefix=token).get(token) or {}
    dataset = state.get("dataset")
    projects = state.get("projects") or []
    return {
        "name": state["name"],
        "status": record.get("status", "pending"),
        "progress": record.get("progress", 0),
        "stage_label": state.get("label") or record.get("stage_label"),
        "error": state.get("error") or record.get("error"),
        "projects": projects,
        "counts": {
            "created": sum(1 for p in projects if p["status"] == "created"),
            "adopted": sum(1 for p in projects if p["status"] == "adopted"),
            "failed": sum(1 for p in projects if p["status"] == "failed"),
            "skipped": sum(1 for p in projects if p["status"] == "skipped"),
        },
        "dataset": ({"id": dataset.id, "name": dataset.name,
                     "projects": list(dataset)} if dataset is not None else None),
    }


def cancel_build(token) -> bool:
    from plexora.server.models import layer_jobs

    return layer_jobs.stop_task(TASK_OWNER, token, timeout=1.0) or True


def forget():
    with _LOCK:
        _BUILDS.clear()

