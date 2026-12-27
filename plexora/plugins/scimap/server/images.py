"""Which Plexora project each image of the working file is: one registry.

The working file names its images in one obs column (`work["image_column"]`):
`imageid` when Prepare wrote it (the project's own name), or the file's own
column when an AnnData is used in place (`section_id = s04_cycif_LSP35766A`
in a project called `lsp35766_p193_2`). The two names need not agree, and
nothing renames either: this module is the only place that turns a table's
image value into a project, and back.

Two scopes:

* **table**: every value a project's cells carry (`values_of`). Gates and
  expression read a project's cells whatever their image value.
* **image**: the one value the project's image shows (`primary`). Regions,
  image QC, the overlay and View in tissue place cells on that image. When a
  project holds several values and none is the obvious one, the image scope
  refuses (`image_unresolved`) until the person picks; nothing is guessed.

An image whose pieces of tissue became separate samples (pieces.py,
`work["image_pieces"]`: `{piece: image}`) is one project holding several
values that all sit on its one image: its status is `pieces`, and the image
scope gives every piece (`shows`), so regions, image QC and the overlay place
the cells of each piece on the parent image.

The map is derived on every call from the working file's description and the
person's own choices (`document["image_links"]`, kept across a new Prepare),
so it cannot go stale and an old notebook needs no migration.
"""

from __future__ import annotations

import hashlib

from plexora.plugins.scimap.server.adapter import RunError

#: How a value was tied to its project.
MATCHED = "matched"      # the value is the project's name (Prepare wrote it)
ASSUMED = "assumed"      # the only project of a one-project notebook
LINKED = "linked"        # the person chose it
UNMATCHED = "unmatched"  # several projects and nothing says which


def _projects(document) -> list:
    return [str(p) for p in ((document.get("context") or {}).get("projects") or [])]


def _links(document) -> dict:
    links = document.get("image_links") or {}
    return {"values": dict(links.get("values") or {}), "primary": dict(links.get("primary") or {})}


def _by_table(projects) -> dict:
    """`{image value: project}` as the projects' own tables say it: the value each one takes its cells by. A value
    two projects take is neither's."""
    from plexora.plugins.scimap.server import context

    out: dict = {}
    for project in projects:
        try:
            value = (context._info(project).get("subset") or {}).get("value")  # noqa: SLF001
        except Exception:  # noqa: BLE001 -- a project gone from the library names no image
            continue
        if value is not None:
            out.setdefault(str(value), []).append(project)
    return {value: held[0] for value, held in out.items() if len(held) == 1}


def build(document, work) -> dict:
    """`{column, fingerprint, entries, projects, unresolved}`.

    `entries`: one per image value, `{value, project, n_cells, status, how,
    display}`. `projects`: per project, `{values, primary, status}`, status
    `one`, `several` (a primary is known) or `unresolved` (several, none
    chosen), or `none` (no value of the table is this project)."""
    work = work or {}
    projects = _projects(document)
    ours = set(projects)   # a cohort has hundreds: membership by set, and one pass over the entries below
    links = _links(document)
    # Prepare's images named after their file (working.image_names): `{value: project}`.
    named = dict(work.get("image_projects") or {})
    # A piece of an image split into separate samples belongs to its image's project.
    split = {str(k): str(v) for k, v in (work.get("image_pieces") or {}).items()}
    # A piece with a viewer project of its own (pieceprojects.py): gated there, on its own.
    own = {str(k): str(v) for k, v in (work.get("piece_projects") or {}).items() if str(k) in split}
    if own:
        # One deleted from the library since: the piece is on its image's project again until Apply remakes it.
        try:
            from plexora import api

            there = set(api.list_projects())
            own = {k: v for k, v in own.items() if v in there}
        except Exception:  # noqa: BLE001 -- the library unreadable: keep the record
            pass
    column = work.get("image_column") or "imageid"
    values = [str(v) for v in work.get("images") or []]
    counts = {str(k): int(v) for k, v in (work.get("image_counts") or {}).items()}

    def parent_project(parent):
        """The notebook's project an image split into pieces was read from."""
        if parent in named and named[parent] in ours:
            return named[parent]
        if parent in ours:
            return parent
        return projects[0] if len(projects) == 1 else None

    # A file made before its projects' tables kept their own images (pieces.detect, `joined`) names an image as the
    # project's table does, not as the project: that is the project, whatever slide it was cut from.
    lost = [v for v in values if v not in own and v not in links["values"] and v not in named and v not in ours
            and (v not in split or parent_project(split[v]) is None)] if len(projects) > 1 else []
    tables = _by_table(projects) if lost else {}
    for value in lost:
        if value in tables:
            named[value] = tables[value]
            split.pop(value, None)

    entries = []
    for value in values:
        parent = split.get(value)
        if value in own:
            # `project` is where the viewer shows the piece; `source` the notebook's project its cells were read
            # from, which holds what Prepare reads (its columns, its pixel size). Data settings go to `source`.
            entries.append({"value": value, "project": own[value], "n_cells": counts.get(value), "status": MATCHED,
                            "how": f"its own viewer project, a piece of {parent} split into separate samples",
                            "display": value, "parent": parent, "source": parent_project(parent)})
            continue
        if parent is not None and value not in links["values"]:
            project = parent_project(parent)
            entries.append({"value": value, "project": project, "source": project, "n_cells": counts.get(value),
                            "status": MATCHED if project else UNMATCHED,
                            "how": f"a piece of {parent}, split into separate samples" if project
                            else "no project of this name", "display": value, "parent": parent})
            continue
        if value in links["values"] and links["values"][value] in ours:
            project, status, how = links["values"][value], LINKED, "chosen in Edit data settings"
        elif value in named and named[value] in ours:
            project, status = named[value], MATCHED
            how = "the project's table names this image" if value in tables else "the image is named after the project's file"
        elif value in ours:
            project, status, how = value, MATCHED, "the image value is the project's name"
        elif len(projects) == 1:
            project, status, how = projects[0], ASSUMED, "the notebook's only project"
        else:
            project, status, how = None, UNMATCHED, "no project of this name"
        entries.append({"value": value, "project": project, "source": project, "n_cells": counts.get(value),
                        "status": status, "how": how, "display": value})
    per = {}
    held, away = {}, {}
    for e in entries:
        held.setdefault(e["project"], []).append(e["value"])
        if e.get("source") != e["project"]:
            away.setdefault(e.get("source"), []).append(e["value"])
    for project in projects + [p for p in dict.fromkeys(own.values()) if p not in ours]:
        mine = list(held.get(project, []))
        chosen = links["primary"].get(project)
        if chosen in mine:
            primary = chosen
        elif project in mine:
            primary = project
        elif len(mine) == 1:
            primary = mine[0]
        else:
            primary = None
        parents = {split.get(v) for v in mine}
        moved = list(away.get(project, []))
        if not mine and moved:
            # Every image of it split into pieces with viewer projects of their own: its cells are there.
            status = "split"
        elif not mine:
            status = "none"
        elif len(mine) == 1 and (mine[0] not in split or mine[0] in own):
            status = "one"
        elif len(parents) == 1 and None not in parents and chosen not in mine:
            # Every value a piece of one image: all of them are on it.
            status, primary = "pieces", None
        else:
            status = "several" if primary else "unresolved"
        per[project] = {"values": mine, "primary": primary, "status": status}
        if moved:
            per[project]["pieces"] = moved
        if status == "pieces":
            per[project].update(shows=list(mine), parent=next(iter(parents)))
    for entry in entries:
        # A project's one value reads as the project; a value among several
        # keeps its own name. Presentation only: calls use `value`.
        if entry["project"] and per[entry["project"]]["status"] == "one" and entry["value"] not in named:
            entry["display"] = entry["project"]
    unresolved = [p for p, v in per.items() if v["status"] == "unresolved"] + \
        [e["value"] for e in entries if e["status"] == UNMATCHED]
    stamp = repr((column, [(e["value"], e["project"]) for e in entries],
                  sorted((p, v["primary"]) for p, v in per.items())))
    return {"column": column, "entries": entries, "projects": per, "unresolved": unresolved,
            "fingerprint": hashlib.sha1(stamp.encode()).hexdigest()[:16]}


def project_of(document, work, value) -> str | None:
    """The project a table image value belongs to (table scope)."""
    value = str(value)
    for entry in build(document, work)["entries"]:
        if entry["value"] == value:
            return entry["project"]
    return None


def source_of(document, work, project) -> str | None:
    """The notebook project whose data settings (columns, pixel size) `project` stands for: itself when it is
    one of the notebook's, its image's project when it is a piece's own viewer project, else None."""
    project = str(project)
    if project in _projects(document):
        return project
    for entry in build(document, work)["entries"]:
        if entry["project"] == project and entry.get("source"):
            return entry["source"]
    return None


def pieces_of(document, work, project) -> list:
    """The viewer projects of the pieces of `project`'s images (pieceprojects.py), each made once."""
    return list(dict.fromkeys(e["project"] for e in build(document, work)["entries"]
                              if e.get("source") == str(project) and e["project"] and e["project"] != str(project)))


def values_of(document, work, project) -> list:
    """Every image value of a project's cells (table scope)."""
    return list((build(document, work)["projects"].get(str(project)) or {}).get("values") or [])


def primary(document, work, project) -> str | None:
    """The value the project's image shows (image scope), or None."""
    return (build(document, work)["projects"].get(str(project)) or {}).get("primary")


def shows(document, work, project) -> list:
    """Every value whose cells sit on the project's image: its primary, or each piece of an image split into
    separate samples."""
    info = build(document, work)["projects"].get(str(project)) or {}
    return list(info.get("shows") or ([info["primary"]] if info.get("primary") else []))


def viewer_projects(document, work) -> list:
    """The viewer projects the table's cells are on: each image's own project, and after Separate samples each
    piece's own (pieceprojects.py), never the image it was cut from. What the viewer opens on and walks
    (2026-12-15: gating in the viewer opened the parent image, whose dataset strip walked 2 images, not the 4
    pieces gated). The notebook's own projects when the table maps to none (before Prepare)."""
    context = [str(p) for p in ((document or {}).get("context") or {}).get("projects") or []]
    if not (work or {}).get("exists", True):
        return context
    try:
        mapped = list(dict.fromkeys(str(s["project"]) for s in image_scope(document, work) if s.get("project")))
    except Exception:  # noqa: BLE001 -- a mapping that cannot be read: the notebook's own projects
        return context
    return mapped or context


def table_scope(document, work) -> dict:
    """`{value: project}` for every value that has a project."""
    return {e["value"]: e["project"] for e in build(document, work)["entries"] if e["project"]}


def image_scope(document, work, *, strict=False) -> list[dict]:
    """`[{name, project, display}]`: each project's image and the table value
    its cells carry. A project whose image cannot be told is left out, or,
    with `strict`, refused with the fix."""
    mapping = build(document, work)
    out = []
    for project, info in mapping["projects"].items():
        if info["status"] == "pieces":
            for value in info["values"]:
                out.append({"name": value, "project": project, "display": value})
            continue
        if info["primary"]:
            entry = next(e for e in mapping["entries"] if e["value"] == info["primary"])
            out.append({"name": info["primary"], "project": project, "display": entry["display"]})
        elif strict and info["status"] == "unresolved":
            raise unresolved_error(project, info["values"], mapping["column"])
    return out


def unresolved_error(project, values, column) -> RunError:
    shown = ", ".join(values[:4]) + (f" and {len(values) - 4} more" if len(values) > 4 else "")
    return RunError(
        "image_unresolved",
        f"The table holds several images for {project} ({column}: {shown}), and nothing says which "
        f"one {project}'s image shows. Choose it in Edit data settings.",
        {"project": project, "values": list(values), "column": column},
        action={"label": "Choose the image", "kind": "data_settings", "target": "images"})


def check_subset(document, work, subset) -> list:
    """`subset` (image values a call is limited to), refused when one is not
    a value of the image column: the call would otherwise match no cell, or
    fail inside SCIMAP Pro with a column's name the person never chose."""
    known = set(str(v) for v in work.get("images") or [])
    asked = [str(v) for v in subset or []]
    unknown = [v for v in asked if v not in known]
    if unknown and known:
        column = work.get("image_column") or "imageid"
        raise RunError(
            "unknown_image",
            f"{', '.join(unknown)} is not an image of this data ({column} holds "
            f"{', '.join(sorted(known)[:4])}{' and more' if len(known) > 4 else ''}).",
            {"asked": unknown, "known": sorted(known)[:50], "column": column},
            action={"label": "Match the images", "kind": "data_settings", "target": "images"})
    return asked


def link(document, *, value=None, project=None, primary_of=None) -> dict:
    """The person's choice, written into `document["image_links"]`: `value`
    belongs to `project`, or `primary_of` (a project) shows `value`. Returns
    the new links (the caller stores the document)."""
    links = _links(document)
    if project is not None and value is not None:
        links["values"][str(value)] = str(project)
    if primary_of is not None:
        if value is None:
            links["primary"].pop(str(primary_of), None)
        else:
            links["primary"][str(primary_of)] = str(value)
    document["image_links"] = links
    return links
