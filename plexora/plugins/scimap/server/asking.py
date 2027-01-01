"""What an approval card asks, in the words of the call it holds.

    words(notebook_id, tool, arguments)   {title, done, skipped}: "Remove 4 steps?", "Removed 4 steps.",
                                          "Not run: remove 4 steps."; None where the page has its own words

The page made every card "Run <what the tool did, in the past tense>?": "Run changed a step?" for a removal of four
steps and for a restore alike, then "You agreed to changed a step." (live test, 2027-01-01). A card names the action
and what it acts on, read from the call's own arguments and the notebook as it is when the card is asked.

Each row of `ACTS` is a verb as the card asks it and as the line after says it was done; the object follows both.
A tool with no row is asked by its name: nothing here guesses what an unknown call does.
"""

from __future__ import annotations

#: scimap_change_step's actions: (ask, done, what follows the step's name).
CHANGES = {
    "remove": ("Remove", "Removed", ""), "restore": ("Restore", "Restored", ""), "show": ("Show", "Showed", ""),
    "views": ("Change the plots of", "Changed the plots of", ""), "colors": ("Change the colors of", "Changed the colors of", ""),
    "version": ("Put back an earlier version of", "Put back an earlier version of", ""),
    "open": ("Unfold", "Unfolded", ""), "close": ("Fold", "Folded", ""), "move": ("Move", "Moved", ""),
    "keep": ("Keep the result of", "Kept the result of", ""), "stop": ("Stop", "Stopped", ""),
    "viewer": ("Show", "Showed", " in the image viewer"),
}
#: Other tools: (ask, done), the whole of what they do.
ACTS = {
    "scimap_draw_rois": ("Keep the outlines as ROIs", "Kept the outlines as ROIs"),
    "scimap_edit_data": ("Change the data", "Changed the data"),
    "scimap_save_file": ("Save a file", "Saved a file"),
    "scimap_record_question": ("Write to Questions", "Wrote to Questions"),
    "scimap_test_question": ("Test the question", "Tested the question"),
    "scimap_write_down": ("Write this down", "Wrote it down"),
    "scimap_use_viewer": ("Open the image viewer", "Opened the image viewer"),
    "scimap_ask_person": ("Leave you a task", "Left you a task"),
    "scimap_create_notebook": ("Create a notebook", "Created a notebook"),
    "scimap_search_papers": ("Search for papers", "Searched for papers"),
    "scimap_read_source": ("Read a source", "Read a source"),
    "run_program": ("Run a script", "Ran a script"),
    "spawn_agents": ("Work on parts side by side", "Worked on parts side by side"),
}
#: What scimap_edit_data changes, by the argument that carries it.
EDITS = (("gates", "the gates"), ("samples", "the sample details"), ("pixel_size", "the pixel size"), ("rois", "the ROIs"),
         ("rename", "names in the data"), ("labels", "the cell labels"))


def _said(ask, done, what="") -> dict:
    what = f" {what}" if what else ""
    return {"title": f"{ask}{what}?", "done": f"{done}{what}.", "skipped": f"Not run: {ask[0].lower()}{ask[1:]}{what}."}


def _steps(notebook_id, action, arguments) -> str:
    """The steps a change acts on, by name for one and by count for several: "UMAP", "4 steps"."""
    from plexora.plugins.scimap.server import agentsteps, store

    document = store.load(notebook_id)
    # A removed step is found among the ones kept to restore.
    held = [d["cell"] for d in document.get("deleted") or ()] if action == "restore" else document["cells"]
    ids = [str(i) for i in [arguments.get("cell_id"), *(arguments.get("cell_ids") or ())] if i]
    if arguments.get("made_by") and action in ("remove", "restore"):
        ids += [c["id"] for c in held if (c.get("by") or {}).get("kind") == arguments["made_by"] and c.get("tool") != "prepare"]
    ids = list(dict.fromkeys(ids))
    # A removal that takes the results from the data too says so: restoring then returns steps to run again.
    gone = action == "remove" and bool(arguments.get("drop_data"))
    if len(ids) == 1:
        cell = next((c for c in held if c["id"] == ids[0]), None)
        return (agentsteps.step_name(cell) if cell else "a step") + (" and its result" if gone else "")
    return (f"{len(ids)} steps" if ids else "steps") + (" and their results" if gone else "")


def words(notebook_id, tool, arguments) -> dict | None:
    """`{title, done, skipped}` for the card of this call. None for gating, an analysis named by its tool and a call on
    this computer: the page words those from the call itself."""
    arguments = arguments if isinstance(arguments, dict) else {}
    try:
        if tool == "scimap_change_step":
            action = arguments.get("action") or "show"
            if action == "title":
                return _said("Rename the notebook", "Renamed the notebook",
                             f"to {arguments['title']}" if str(arguments.get("title") or "").strip() else "")
            if action == "data":
                return _said("Start new steps on", "New steps start on", str(arguments.get("data") or "other data"))
            if action == "colors" and not arguments.get("cell_id"):
                return _said("Change the colors", "Changed the colors")
            if action == "viewer" and not arguments.get("cell_id") and arguments.get("column"):
                return _said("Show", "Showed", f"{arguments['column']} in the image viewer")
            if action in CHANGES:
                ask, done, after = CHANGES[action]
                return _said(ask, done, _steps(notebook_id, action, arguments) + after)
            return _said("Change", "Changed", "a step")
        if tool in ("scimap_analyze", "scimap_run_step", "scimap_add_step"):
            return _analysis(notebook_id, tool, arguments)
        if tool == "scimap_edit_data":
            named = [word for key, word in EDITS if arguments.get(key) not in (None, "", [], {})]
            if len(named) == 1:
                return _said("Change", "Changed", named[0])
        if tool == "scimap_write_down" and arguments.get("do") == "design":
            return _said("Record", "Recorded", _design(arguments))
        if tool in ACTS:
            return _said(*ACTS[tool])
    except Exception:  # noqa: BLE001 -- a card is still asked, in the page's own words
        import logging

        logging.getLogger(__name__).warning("the card of %s was not worded", tool, exc_info=True)
    return None


def _design(arguments) -> str:
    """What a person said a sample column is, as the card asks it: one thing by name, several as "the design"."""
    said = [(key, [str(c) for c in ([given] if isinstance(given, str) else given)])
            for key in ("unit", "batches", "not_batches") if (given := arguments.get(key))]
    if len(said) != 1:
        return "the design of the samples"
    key, columns = said[0]
    names = columns[0] if len(columns) == 1 else ", ".join(columns[:-1]) + " and " + columns[-1]
    if key == "unit":
        return f"{names} as the patient column"
    many = len(columns) > 1
    return f"{names} as " + (("batches" if many else "a batch") if key == "batches" else ("no batches" if many else "no batch"))


def _analysis(notebook_id, tool, arguments) -> dict | None:
    """An analysis on a step that is there ("Run UMAP again?", "Change the settings of UMAP?"). A new one named by its
    tool is the page's own "Run <name>?"."""
    from plexora.plugins.scimap.server import agentsteps, store

    if tool == "scimap_analyze" and arguments.get("tool") and not arguments.get("cell_id"):
        return None
    cell = next((c for c in store.load(notebook_id)["cells"] if c["id"] == arguments.get("cell_id")), None)
    if cell is None:
        return _said("Add", "Added", "a step") if tool == "scimap_add_step" else _said("Run", "Ran", "a step")
    name = agentsteps.step_name(cell)
    if arguments.get("params") or arguments.get("between") or arguments.get("only"):
        return _said("Change", "Changed", f"{name} and run it again")
    if arguments.get("views"):
        return _said("Change the plots of", "Changed the plots of", name)
    return _said("Run", "Ran", f"{name} again")
