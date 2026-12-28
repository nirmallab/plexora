"""One contribution as a file, and the preview read back out of that file.

    manifest.json     versions, the terms, and the counts of everything below
    decisions.json    what each algorithm suggested and what was kept
    histograms.json   the distribution each threshold was set in, in fixed bins
    crops/<random id>/c0.png .. (channels), before.png, after.png (masks)

`build` is the only thing that makes one. `Bundle.preview` reads the bytes it
made, not what went into them, so the preview cannot say anything the upload
does not hold; `service.send` is given the same object.

Nothing in a bundle names anything of the user's. A text is a word this module
or the knowledge base has (`_checked` refuses any other), ids are random and new
each time, positions are dropped, and the zip and the images carry no metadata.
The service checks the same rules again (platform: workers/contrib/src/bundle.ts).
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import secrets
import time
import zipfile
from dataclasses import dataclass, field

from plexora.contribution import crops as cropping
from plexora.contribution import permission, record
from plexora.contribution.permission import NotAllowed

SCHEMA = 1
MAX_BYTES = 25 * 1024 * 1024
BINS = 64
#: Below this many cells a histogram says too much about each of them.
MIN_CELLS = 200
MAX_HISTOGRAMS = 200
#: Algorithms whose value is a threshold or a window. Any other's is an
#: outline, a run or a name, and is left out of decisions.json.
THRESHOLDS = frozenset({"gating.gmm", "gating.auto", "gating.session", "contrast.auto", "surface.threshold"})
#: No space, slash or @: nothing a name or a path needs.
_WORD = re.compile(r"[A-Za-z0-9_.:+<>%-]{0,48}")
_SUBJECT = re.compile(r"m:[a-z0-9_]{1,44}")
#: Zip entries want a date; this one says nothing.
_NO_DATE = (1980, 1, 1, 0, 0, 0)


@dataclass
class Decision:
    """A ledger row beside what may be said about it. `row` never leaves this machine."""

    id: str
    row: dict
    said: dict


@dataclass
class Bundle:
    project: str
    terms: str
    data: bytes
    #: Where the crops were cut: for `record.places`, never in `data`.
    places: list = field(default_factory=list)
    #: Why there are no crops, or None.
    note: str | None = None
    made_at: float = field(default_factory=time.time)

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()

    def _open(self):
        return zipfile.ZipFile(io.BytesIO(self.data))

    def contents(self) -> list:
        with self._open() as archive:
            return [{"name": i.filename, "bytes": i.file_size} for i in archive.infolist()]

    def counts(self) -> dict:
        with self._open() as archive:
            names = archive.namelist()
            return {"decisions": len(json.loads(archive.read("decisions.json"))),
                    "histograms": len(json.loads(archive.read("histograms.json"))),
                    "crops": len({n.split("/")[1] for n in names if n.startswith("crops/")}),
                    "masks": sum(n.endswith(("/before.png", "/after.png")) for n in names)}

    def preview(self) -> dict:
        """What the page shows: every part, the counts, and a thumbnail of each crop."""
        with self._open() as archive:
            decisions = json.loads(archive.read("decisions.json"))
            by_crop = json.loads(archive.read("manifest.json"))["crops"]
            thumbs = [{"id": c["id"], "channels": c["channels"],
                       "src": _thumbnail(archive.read(f"crops/{c['id']}/c0.png"))} for c in by_crop]
        return {"sha256": self.sha256, "bytes": len(self.data), "counts": self.counts(),
                "contents": self.contents(), "decisions": decisions, "thumbnails": thumbs, "note": self.note}


def _thumbnail(png: bytes) -> str:
    import numpy as np
    from PIL import Image

    pixels = np.asarray(Image.open(io.BytesIO(png))).astype(float)
    low, high = np.percentile(pixels, (1, 99.7))
    grey = np.clip((pixels - low) / max(high - low, 1e-9), 0, 1) * 255
    out = io.BytesIO()
    Image.fromarray(grey.astype(np.uint8)).resize((128, 128)).save(out, format="PNG")
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode("ascii")


# -- the ledger ------------------------------------------------------------------


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if value == value and abs(value) != float("inf") else None


def _threshold(algorithm, value):
    """A threshold, or a pair or two of them; None for anything else."""
    if algorithm not in THRESHOLDS:
        return None
    if isinstance(value, list):
        numbers = [_number(v) for v in value]
        return numbers if 0 < len(numbers) <= 4 and None not in numbers else None
    return _number(value)


def subject(name) -> str:
    from plexora import decisions

    said = decisions.subject_id(name)
    return said if said == "none" or _SUBJECT.fullmatch(said) else "unrecognised"


def ledger(project_name) -> list:
    """The project's settled questions as `Decision`s: rows a person looked at
    and answered. The one place that knows `plexora.decisions`' shape."""
    from plexora import decisions
    from plexora.telemetry import catalogue, schema

    fields = schema.EVENTS["algorithm.decision"].props
    for _attempt in range(3):
        rows, exported = decisions.rows(project_name), decisions.export_rows(project_name)
        # Two reads: the same rows, unless something was decided in between.
        if [(r["algorithm"], r.get("suggested")) for r in rows] == [
                (r["algorithm"], r.get("suggested")) for r in exported]:
            break
    else:
        raise NotAllowed("busy", "This project is being changed. Try again.")
    out = []
    for row, said in zip(rows, exported):
        if not said["outcome"] or not fields["outcome"].type.check(said["outcome"]) or said["algorithm"] not in catalogue.ALGORITHMS:
            continue
        key = secrets.token_hex(8)
        # Enums of the telemetry schema: a fact it does not have is not a word of ours.
        facts = {k: v for k, v in said["facts"].items() if k in fields and fields[k].type.check(v)}
        reason = said["reason"] if said["reason"] and fields["reason"].type.check(said["reason"]) else None
        marker = said["subject"]
        out.append(Decision(key, row, {
            "id": key, "algorithm": said["algorithm"], "outcome": said["outcome"], "reason": reason,
            "marker": marker if marker == "none" or _SUBJECT.fullmatch(marker) else "unrecognised",
            "suggested": _threshold(said["algorithm"], said["suggested"]),
            "kept": _threshold(said["algorithm"], said["kept"]),
            "shift": _number(said["shift"]), "direction": said["direction"],
            "fraction_change": _number(said["fraction_change"]),
            "edits": int(said["edits"]), "seconds": _number(said["seconds"]),
            "facts": facts, "histogram": None}))
    return out


# -- histograms --------------------------------------------------------------------


def _three_figures(value) -> float:
    return float(f"{value:.3g}")


def _histogram(share_below, low, high) -> dict | None:
    """`BINS` equal bins between two rounded ends; what lies outside is in the
    end bins, so no single cell's value is an end. `share_below(edges)` -> 0..1."""
    import numpy as np

    low, high = _three_figures(low), _three_figures(high)
    if not high > low:
        return None
    edges = np.linspace(low, high, BINS + 1)
    below = np.asarray(share_below(edges[1:-1]), float)
    shares = np.diff(np.concatenate([[0.0], below, [1.0]]))
    return {"low": low, "high": high, "bins": [round(float(s), 4) for s in shares]}


def _of_cells(table, marker) -> dict | None:
    import numpy as np

    values = np.asarray(table.columns([marker])[marker], dtype=float)
    values = np.sort(values[np.isfinite(values)])
    if values.size < MIN_CELLS:
        return None
    made = _histogram(lambda e: np.searchsorted(values, e, side="left") / values.size,
                      *np.quantile(values, (0.005, 0.995)))
    return made and {**made, "of": "cells", "count": int(float(f"{values.size:.2g}")),
                     "scale": "log1p" if table.log_transformed else "linear"}


def _of_sketch(dist) -> dict | None:
    import numpy as np

    from plexora import decisions

    if not isinstance(dist, list) or len(dist) != len(decisions.GRID) or None in map(_number, dist):
        return None
    grid = np.asarray(decisions.GRID) / 100.0
    made = _histogram(lambda e: np.interp(e, dist, grid), *np.interp((0.005, 0.995), grid, dist))
    return made and {**made, "of": "pixels", "count": None, "scale": "linear"}


def histograms(data, decisions) -> list:
    """One for each marker a threshold was set on, by what it is a threshold of."""
    out, held = [], {}
    for decision in decisions:
        row = decision.row
        if row["algorithm"] not in THRESHOLDS or not row.get("marker"):
            continue
        gate = row.get("slot") == "gate"
        key = (gate, row["marker"])
        if key not in held:
            made = None
            if len(out) < MAX_HISTOGRAMS:
                if not gate:
                    made = _of_sketch(row.get("dist"))
                elif data.table.available and row["marker"] in data.table.markers:
                    made = _of_cells(data.table, row["marker"])
            held[key] = secrets.token_hex(8) if made else None
            if made:
                out.append({"id": held[key], "marker": decision.said["marker"], **made})
        decision.said["histogram"] = held[key]
    return out


# -- the file ------------------------------------------------------------------------


def _checked(value):
    """`value`, or an error: a text that is not a word has no business here."""
    if isinstance(value, dict):
        for key, inner in value.items():
            _checked(key), _checked(inner)
    elif isinstance(value, list):
        for inner in value:
            _checked(inner)
    elif isinstance(value, str) and not _WORD.fullmatch(value):
        raise ValueError("a bundle may not hold free text")
    return value


def _json(value) -> bytes:
    return json.dumps(_checked(value), separators=(",", ":"), allow_nan=False).encode("utf-8")


def _packed(parts) -> bytes:
    """An uncompressed zip with no dates, comments or attributes."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as archive:
        for name, body in parts:
            info = zipfile.ZipInfo(name, _NO_DATE)
            info.create_system, info.external_attr = 0, 0
            archive.writestr(info, body)
    return out.getvalue()


def _version(value) -> str:
    value = str(value or "")
    return value if _WORD.fullmatch(value) else "unknown"


def build(project) -> Bundle:
    """The contribution this project would make now. Reads the project where its
    data are (a table, image or mask on a data node through the same handles as
    everything else); sends nothing. Raises `NotAllowed`."""
    from plexora import __version__, api
    from plexora import decisions as ledger_module
    from plexora.server.providers.base import ResourceError
    from plexora.server.utils.source_image import RenderError

    terms = permission.require_offered()
    permission.require_project(project)
    data = api.project_data(project.name)
    decisions = ledger(project.name)
    if not decisions:
        raise NotAllowed("nothing", "Nothing to contribute yet: no suggestion has been accepted or corrected here.")
    try:
        graphs = histograms(data, decisions)
        crops, places, note = cropping.cut(data, decisions, record.places(project.name), subject)
    except (ResourceError, RenderError) as exc:
        raise NotAllowed("unreadable", "The project's image or table could not be read where it is kept. "
                                       "Reconnect its data node and try again.") from exc
    except OSError as exc:
        raise NotAllowed("unreadable", "The project's files could not be read.") from exc
    manifest = {"schema": SCHEMA, "product": "plexora", "version": _version(__version__), "terms": terms,
                "kb_version": _version(ledger_module.kb_version()),
                "crops": [{"id": c["id"], "decision": c["decision"], "channels": c["channels"]} for c in crops]}
    parts = [("manifest.json", _json(manifest)),
             ("decisions.json", _json([d.said for d in decisions])),
             ("histograms.json", _json(graphs))]
    parts += [(f"crops/{c['id']}/{name}", body) for c in crops for name, body in c["files"].items()]
    data_bytes = _packed(parts)
    if len(data_bytes) > MAX_BYTES:
        raise NotAllowed("too_large", "This contribution is larger than can be sent.")
    return Bundle(project.name, terms, data_bytes, places, note)
