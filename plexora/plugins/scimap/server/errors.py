"""One translation from whatever went wrong to what the page shows.

The route guard, the runner and the adapter all pass an exception through
`translate`, so a refusal reads the same wherever it surfaced. The answer is a
`RunError`: `code` picks the page's treatment, `message` is the sentence,
`title` a short heading, `action` the one thing worth doing next
(`{label, kind, target}`), and `detail` what a retry or a bug report needs.

Nothing here hides a failure. An exception nobody anticipated becomes
`internal_error` with a reference id; its traceback goes to the log under that
id, and the page shows the first line and the id.
"""

from __future__ import annotations

import logging
import os
import re
import uuid

from plexora.plugins.scimap.server.adapter import RunError

_log = logging.getLogger(__name__)

#: HTTP status per code, for the routes. Everything is JSON; nothing answers
#: with an HTML error page.
STATUS = {
    "invalid_input": 400, "too_few_samples": 400, "precondition_missing": 400, "not_available": 400,
    "unknown_image": 400, "image_unresolved": 400, "non_finite_values": 400,
    "validation_blocked": 400, "not_enough_memory": 400,
    "license_required": 402,
    "conflict": 409, "interrupted": 409, "busy": 409, "file_unavailable": 409,
    "workflow_locked": 409,
    "not_installed": 503,
    "internal_error": 500,
}

#: The headings the page puts above a message, per code.
TITLES = {
    "invalid_input": "That setting cannot be used",
    "too_few_samples": "Too few samples to test",
    "precondition_missing": "Something this step needs is missing",
    "not_available": "Needs a newer SCIMAP Pro",
    "unknown_image": "The image names do not match the data",
    "image_unresolved": "Choose which image this is",
    "non_finite_values": "The values hold missing or infinite numbers",
    "validation_blocked": "Prepare found a problem this step cannot work around",
    "not_enough_memory": "Not enough memory",
    "license_required": "Needs a SCIMAP Pro licence",
    "conflict": "Someone else changed it first",
    "busy": "The data is busy",
    "file_unavailable": "The file cannot be opened",
    "workflow_locked": "Not open yet in the guided analysis",
    "not_installed": "SCIMAP Pro is not installed",
    "internal_error": "Something went wrong",
    "interrupted": "The run was interrupted",
}

_NON_FINITE = re.compile(
    r"contains? infinity|input contains (nan|infinity)|infinity or a value too large|"
    r"non-?finite|cannot convert float nan|array must not contain infs or nans|"
    r"nan values|infs? or nans?", re.I)
#: SCIMAP Pro's refusal when no cell has a neighbor in reach (small data, or
#: a radius below the cells' spacing), in the notebook's words (WP17).
_NO_NEIGHBORS = re.compile(r"No two labelled cells are neighbou?rs within a radius of ([\d.]+)|"
                           r"No cell has a labelled neighbou?r within a radius of ([\d.]+)")
#: SCIMAP Pro's refusal to keep nothing: it prints the filter as code.
_NO_CELLS_KEPT = re.compile(r"^No cell meets .*; nothing to keep", re.S)
#: Two parts of the images compared, and no two images with enough cells of any one type in both.
_ONE_SIDED = re.compile(r"No comparison had at least (\d+) .* holding both")
_UNKNOWN_IMAGE = re.compile(r"names image\(s\)|not in obs\[|unknown image|no image named", re.I)
_LOCKED = re.compile(r"resource temporarily unavailable|unable to lock file|file is already open|"
                     r"errno = 35|errno = 11", re.I)
_NO_FILE = re.compile(r"no such file|unable to (synchronously )?open file|file signature not found|"
                      r"is not a valid|permission denied", re.I)


#: SCIMAP Pro refusing to hold sample columns equal (`covariates` of a comparison or an association with outcome).
_HELD = re.compile(r"held equal|Adjusting for|covariate")
_HELD_WORDS = (("`covariates`", "Columns adjusted for"), ("covariates", "columns"), ("covariate", "column"),
               ("model term(s)", "model terms"), ("sample(s)", "samples"), ("the response's", "the outcome's"),
               ("the response itself", "the outcome itself"), ("the arms", "the groups"))


def held_words(text) -> str:
    """SCIMAP Pro's refusal to adjust for a column, in the page's words: columns and the outcome, not covariates and
    the response."""
    for theirs, ours in _HELD_WORDS:
        text = text.replace(theirs, ours)
    return text


def _first_line(exc) -> str:
    text = str(exc.args[0]) if isinstance(exc, KeyError) and exc.args else str(exc)
    text = text.strip() or type(exc).__name__
    return first_sentence(text)


def first_sentence(text) -> str:
    """The message's first line, or, when that line only introduces the lines
    after it ("None of the 1 feature table(s) could be read:"), those lines
    too: the reason is what the person needs."""
    lines = [line.strip() for line in str(text).splitlines() if line.strip()]
    if not lines:
        return ""
    out = lines[0]
    if out.endswith(":") and len(lines) > 1:
        out = out + " " + " ".join(lines[1:4])
    return out[:500]


def with_title(err: RunError) -> RunError:
    if not getattr(err, "title", None):
        err.title = TITLES.get(err.code, TITLES["internal_error"])
    return err


def non_finite(message=None, detail=None) -> RunError:
    return RunError(
        "non_finite_values",
        message or ("This step met missing or infinite values in the data, so it stopped rather "
                    "than give a wrong answer. Prepare can flag the cells that hold them and leave "
                    "them out: open Edit data settings."),
        detail, action={"label": "Edit data settings", "kind": "data_settings"})


def _running_here() -> bool:
    """Whether another step of this Plexora is running now. On the runner
    thread the running step is the one that failed: there is no other."""
    import threading

    from plexora.plugins.scimap.server import runner

    if threading.current_thread() is runner._thread[0]:  # noqa: SLF001
        return False
    return any(j.get("status") == "running" for j in runner.active())


def translate(exc: BaseException, *, log=True) -> RunError:
    """`exc` as a RunError the page can show. A RunError passes through."""
    if isinstance(exc, RunError):
        return with_title(exc)
    name = type(exc).__name__
    text = _first_line(exc)

    if name in ("LicenseError", "EntitlementRequired"):
        from plexora.plugins.scimap.server.adapter import licence_refusal

        return with_title(licence_refusal(exc))
    if name == "UnknownImageError":
        detail = {k: getattr(exc, k) for k in ("asked", "known", "column") if hasattr(exc, k)}
        return with_title(RunError("unknown_image", text, detail,
                                   action={"label": "Match the images", "kind": "data_settings",
                                           "target": "images"}))
    if name == "NonFiniteError":
        detail = {k: getattr(exc, k) for k in ("where", "count", "sentinel") if hasattr(exc, k)}
        return with_title(non_finite(text, detail))
    if name == "BridgeError":
        return with_title(RunError("conflict", getattr(exc, "message", text)))
    if isinstance(exc, MemoryError) or name == "OverBudget":
        return with_title(RunError(
            "not_enough_memory",
            "This step needs more memory than this computer has free. Close other programs, or "
            "set Memory to Automatic in Edit data settings so the data is read from disk.", {}))
    if isinstance(exc, (BlockingIOError, TimeoutError)) or (isinstance(exc, OSError) and _LOCKED.search(text)):
        if isinstance(exc, OSError) and _LOCKED.search(text) and not _running_here():
            # The file's lock is held and no step of this Plexora runs: another
            # process has it open, never "try again when it finishes" (QA-STATE-05).
            name = getattr(exc, "filename", None)
            name = os.path.basename(str(name)) if name else "the data file"
            return with_title(RunError(
                "busy", f"Another program has {name} open (perhaps an earlier Plexora that did not close). "
                        "Close it, or restart the computer, then run the step again.",
                {"reason": "locked_elsewhere", "file": name}))
        return with_title(RunError("busy", "Another step is writing the data. Try again when it "
                                           "finishes.", {}))
    if isinstance(exc, (FileNotFoundError, PermissionError, IsADirectoryError)) or (
            isinstance(exc, OSError) and _NO_FILE.search(text)):
        return with_title(RunError("file_unavailable", f"The data file cannot be opened: {text}", {}))
    if _NON_FINITE.search(text):
        return with_title(non_finite(detail={"raised": text}))
    if _UNKNOWN_IMAGE.search(text):
        return with_title(RunError("unknown_image", text, {},
                                   action={"label": "Match the images", "kind": "data_settings",
                                           "target": "images"}))
    if isinstance(exc, AttributeError) and "scimappro" in text:
        return with_title(RunError("not_available", f"The installed SCIMAP Pro cannot do this yet "
                                                    f"({text}). A newer release adds it.", {}))
    found = _NO_NEIGHBORS.search(text)
    if found:
        radius = found.group(1) or found.group(2)
        return with_title(RunError(
            "invalid_input",
            "No two cells are within this radius of each other, so there are no neighbors to count. "
            "Use a larger radius, or Nearest cells.", {"reason": "no_neighbors", "radius": float(radius)}))
    if found := _ONE_SIDED.search(text):
        return with_title(RunError(
            "invalid_input", f"Fewer than {found.group(1)} images have 10 cells of one cell type in both places. Widen the "
                             "smaller place (a larger distance), or turn off Within each cell type if it is on.",
            {"reason": "one_sided", "raised": text}))
    if _NO_CELLS_KEPT.search(text):
        return with_title(RunError(
            "invalid_input", "No cell meets this filter. Change a condition or take one out.",
            {"reason": "no_cells", "raised": text}))
    if isinstance(exc, ValueError) and _HELD.search(text):
        return with_title(RunError("invalid_input", held_words(text), {"reason": "cannot_adjust", "raised": text}))
    if isinstance(exc, (KeyError, ValueError, TypeError, IndexError)):
        return with_title(RunError("invalid_input", text, {}))

    reference = uuid.uuid4().hex[:8]
    if log:
        _log.error("SCIMAP internal error %s", reference, exc_info=exc)
    return with_title(RunError("internal_error", f"{text} (reference {reference})",
                               {"reference": reference}))


def answer(err: RunError) -> dict:
    """The JSON body for a refusal."""
    err = with_title(err)
    body = {"success": False, "error": err.code, "message": err.message, "title": err.title,
            "detail": err.detail}
    if getattr(err, "action", None):
        body["action"] = err.action
    return body
