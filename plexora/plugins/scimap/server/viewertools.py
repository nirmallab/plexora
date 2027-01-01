"""The rest of Plexora for the notebook's assistant, behind one tool: what the viewer can do that no analysis does (look at
single cells, explain one, check focus and artifacts, count the cells in an ROI, draw one, group images into a dataset).

About a hundred abilities, each with a definition of its own, would go with every call the assistant makes. So one tool
finds them by words and runs the one named, with that ability's own permission: a read runs, a change of the person's work
asks where the conversation's mode asks. Which are left out: those a notebook has a better way to (gates, its own
analyses), those that need an open viewer or a session of many turns, and those that write into the person's files.
"""

from __future__ import annotations

import functools
import math
import re

from plexora.plugins.scimap.server.adapter import RunError

TOOL = "scimap_use_viewer"
#: Capabilities a notebook does not reach this way, by the start of their name.
_NOT_THESE = ("scimap.", "scimappro.", "ai.", "bridge.", "workspace.", "job.", "jobs.", "tutorial")
#: Parts of a session that goes on for many turns, by tool name.
_SESSIONS = re.compile(r"_session|^session_|^gating_(next|answer)|^qc_(next|answer)|^object_review|^job_|^bridge_|^workspace_|^ai_|"
                       r"^list_skills|^read_skill|^bind_|^server_|^classifier_|^tutorials_")
#: How many a search returns, and how well it must fit, of the best.
FOUND, NEAR = 4, 0.45
#: The most images a question that names none is asked of, one after the other.
EVERY = 40


def _offered(cap) -> bool:
    if cap.name.startswith(_NOT_THESE) or _SESSIONS.search(cap.tool_name or "") or cap.viewer_required:
        return False
    if cap.permission == "source_file_write" or "session_id" in cap.input_model.model_fields:
        return False
    # A gate is set by scimap_gate and scimap_edit_data: the step that shows it is kept in step with it.
    return not (cap.permission != "read" and "gating" in (cap.tags or ()))


def capabilities() -> dict:
    """`{tool name: capability}` of those the assistant reaches through this tool."""
    from plexora.agent import registry

    if not registry._CORE_REGISTERED:  # noqa: SLF001
        registry.register_core()
    return {c.tool_name: c for c in registry.all_capabilities() if _offered(c)}


def _words(text) -> set:
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in re.findall(r"[a-z0-9]+", str(text).lower())}


@functools.lru_cache(maxsize=4)
def _index(names) -> tuple:
    caps = capabilities()
    told = {n: (_words(n.replace("_", " ")), _words(caps[n].purpose) | _words(" ".join(caps[n].tags or ()))) for n in names}
    seen: dict = {}
    for own, other in told.values():
        for w in own | other:
            seen[w] = seen.get(w, 0) + 1
    return told, {w: math.log(1 + len(told) / n) for w, n in seen.items()}


def _ranked(query) -> list:
    """`[(how well, tool name)]`, best first: the words of the request in a tool's name count twice those in its purpose."""
    from plexora.plugins.scimap.server import registry

    told, weight = _index(tuple(sorted(capabilities())))
    asked = {w for w in _words(query) if w not in registry._COMMON_WORDS and w in weight}  # noqa: SLF001
    if not asked:
        return []
    scored = [(sum(weight[w] * (2 if w in own else 1 if w in other else 0) for w in asked), name)
              for name, (own, other) in told.items()]
    return sorted((s for s in scored if s[0] > 0), key=lambda s: (-s[0], s[1]))


def takes(cap) -> dict:
    """A capability's arguments in few words: `{name: "string, needed. What it is"}`."""
    schema = cap.input_model.model_json_schema()
    needed, out = set(schema.get("required") or ()), {}
    for name, p in (schema.get("properties") or {}).items():
        if name in ("confirm", "session_id", "task_id"):
            continue
        kinds = [x for x in p.get("anyOf") or [p] if x.get("type") != "null"]
        first = kinds[0] if kinds else {}
        kind = " or ".join(map(str, first["enum"])) if first.get("enum") else first.get("type") or "object"
        if first.get("$ref"):
            inner = (schema.get("$defs") or {}).get(first["$ref"].split("/")[-1]) or {}
            kind = " or ".join(map(str, inner["enum"])) if inner.get("enum") else \
                "{" + ", ".join(inner.get("properties") or {}) + "}"
        said = "An image's name" if name == "project" else p.get("description") or ""
        out[name] = kind + (", needed" if name in needed else "") + (f". {said}" if said else "")
    return out


def find(query, limit=FOUND) -> dict:
    """The abilities that fit a request, with their arguments."""
    caps, ranked = capabilities(), _ranked(query)
    best = [name for score, name in ranked[:limit] if score >= NEAR * ranked[0][0]]
    if not best:
        return {"found": [], "note": "Plexora's viewer has nothing of that name. scimap_find_tool searches the analyses."}
    return {"found": [{"tool": n, "what": caps[n].purpose, "arguments": takes(caps[n])} for n in best],
            "how": f"{TOOL} with `tool` and `arguments`. `project` is an image's name."}


def nearest(query, limit=2) -> list:
    """Those worth naming beside an analysis found for the same words: each fits most of them by its own name."""
    caps, told = capabilities(), _index(tuple(sorted(capabilities())))[0]
    from plexora.plugins.scimap.server import registry

    asked = {w for w in _words(query) if w not in registry._COMMON_WORDS}  # noqa: SLF001
    return [{"tool": n, "what": caps[n].purpose.split(". ")[0]} for _s, n in _ranked(query)[:limit]
            if asked and len(asked & told[n][0]) * 2 >= len(asked)]


def meant(notebook_id, given, *, running=True) -> tuple:
    """`(tool, arguments)` of a call through this tool, as the ability itself takes them; `(None, given)` for a search. An
    image is named as the notebook names it, and a notebook on one image need not name it."""
    given = dict(given or {})
    tool = str(given.get("tool") or "").strip()
    if not tool:
        return None, given
    from plexora.plugins.scimap.server import naming

    cap = capabilities().get(tool)
    if cap is None:
        near = naming.close(tool, capabilities())
        raise RunError("invalid_input", f"There is no {tool!r} here." + (f" Is it {' or '.join(near)}?" if near else "")
                       + " Find one with `find`.")
    arguments = dict(given.get("arguments") or {})
    if "project" in cap.input_model.model_fields and notebook_id:
        try:
            arguments = on_image(notebook_id, arguments)
        except RunError:
            if running:    # what the ability may do is told without knowing on which image
                raise
    return tool, arguments


def images(notebook_id) -> list:
    """The notebook's images that are in the viewer, by the names the notebook gives them."""
    from plexora.plugins.scimap.server import notebooks, regions, store

    try:
        document = store.load(notebook_id)
        return [str(e["name"]) for e in regions.images_of(document, notebooks.work_of(document)) if e.get("project")]
    except Exception:  # noqa: BLE001 -- unreadable now: the tool is told as it is
        return []


def on_every_image(notebook_id, given) -> list:
    """`[(image, arguments)]`: a question about an image that names none, asked of each of the notebook's."""
    from plexora.plugins.scimap.server import notebooks, regions, store

    if (given or {}).get("project") or (given or {}).get("image"):
        return []
    document = store.load(notebook_id)
    listed = {e["name"]: e["project"] for e in regions.images_of(document, notebooks.work_of(document)) if e.get("project")}
    return [(n, {**(given or {}), "project": p}) for n, p in listed.items()] if 1 < len(listed) <= EVERY else []


def on_image(notebook_id, given) -> dict:
    """`given` with the image it is about as Plexora's project: named as the notebook names it, and left out where there
    is only one. What names no image of this notebook is refused with the ones there are."""
    from plexora.plugins.scimap.server import naming, notebooks, regions, store

    arguments = dict(given or {})
    document = store.load(notebook_id)
    listed = [e for e in regions.images_of(document, notebooks.work_of(document)) if e.get("project")]
    projects = list(dict.fromkeys(e["project"] for e in listed))
    asked = arguments.pop("image", None)
    asked = arguments.get("project") or asked
    name = naming.one_of(asked, [e["name"] for e in listed]) if asked else None
    found = next((e["project"] for e in listed if e["name"] == name), None) or (asked if asked in projects else None) \
        or (projects[0] if len(projects) == 1 else None)
    if projects and not found:
        names = [str(e["name"]) for e in listed]
        raise RunError("invalid_input", (f"This notebook has no image {str(asked)!r}. " if asked else "Which image? ")
                       + f"`project` is one of: {', '.join(names[:40])}{', ...' if len(names) > 40 else ''}. One call for each.")
    return {**arguments, **({"project": found or asked} if found or asked else {})}
