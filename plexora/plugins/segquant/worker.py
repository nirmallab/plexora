"""Runs SCIMAP Pro's sm.im for Plexora, in the Python that has torch.

Standalone on purpose: it is started with the segmentation interpreter
(`PLEXORA_SEGMENT_PYTHON`, or Plexora's own when that one has torch), which
need not have Plexora installed. So nothing here imports `plexora`, and the
file is run by its path.

Two modes.

    python worker.py            a long-lived worker for previews and lookups.
                                One JSON request per line on stdin
                                ({"id", "op", "args"}), one JSON reply per
                                line on stdout ({"id", "ok", "result"} or
                                {"id", "ok": false, "error", "type"}).
                                It exits when stdin closes.
    python worker.py --run DIR  one run: reads DIR/job.json, writes
                                DIR/status.json as it goes, stops when
                                DIR/CANCEL appears, and leaves DIR/result.json.
                                A job of kind "train" collects its boxes into
                                a training set and fine-tunes a model on it.

SCIMAP Pro prints its progress; the protocol owns stdout, so everything else
is sent to stderr.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import traceback
from pathlib import Path

PROTOCOL = 1
_OUT = sys.stdout
sys.stdout = sys.stderr


def _sm():
    import scimappro as sm

    return sm


def _jsonable(value):
    """Numpy scalars, paths and frames, made plain for json."""
    try:
        import numpy as np
    except ImportError:  # pragma: no cover - SCIMAP Pro needs numpy
        np = None
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    if isinstance(value, Path):
        return str(value)
    if np is not None:
        if isinstance(value, np.generic):
            return value.item()
        if isinstance(value, np.ndarray):
            return value.tolist()
    if hasattr(value, "to_dict") and hasattr(value, "columns"):
        return _jsonable(value.to_dict(orient="records"))
    if isinstance(value, float) and value != value:
        return None
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


# -- lookups ------------------------------------------------------------------


def op_hello(args):
    import platform

    out = {"protocol": PROTOCOL, "python": sys.executable, "pythonVersion": platform.python_version()}
    try:
        sm = _sm()
        out["scimappro"] = getattr(sm, "__version__", None)
        out["im"] = hasattr(sm, "im")
    except Exception as error:  # noqa: BLE001 - reported, not raised
        out["scimappro"] = None
        out["error"] = f"{type(error).__name__}: {error}"
    try:
        import torch

        out["torch"] = torch.__version__
        out["devices"] = {
            "cuda": bool(torch.cuda.is_available()),
            "mps": bool(getattr(torch.backends, "mps", None) and torch.backends.mps.is_available()),
        }
    except ImportError:
        out["torch"] = None
    return out


def op_licence(args):
    """Whether SCIMAP Pro is licensed, as the SCIMAP Pro this worker runs reads
    it: for a Plexora whose own Python has no SCIMAP Pro to read it with."""
    _sm()
    from scimappro._license import LICENSING

    current = LICENSING.current(network=False)
    return {"licensed": bool(getattr(current, "licensed", False))}


def op_models(args):
    """Every model SCIMAP Pro knows, each with its full description."""
    sm = _sm()
    frame = sm.im.models("list", verbose=False)
    out = []
    for row in frame.to_dict(orient="records"):
        try:
            described = sm.im.models("describe", model=row["id"], verbose=False)
        except Exception as error:  # noqa: BLE001 - one broken entry must not hide the rest
            described = {**row, "error": f"{type(error).__name__}: {error}"}
        out.append(described)
    return out


def op_terms(args):
    return _sm().im.models("terms", model=args["model"], verbose=False)


def op_acknowledge(args):
    # Only ever with the termsId the person ticked in the Manage models window.
    return _sm().im.models("acknowledge", model=args["model"],
                           acknowledgeLicence=args["termsId"], verbose=False)


def op_install(args):
    return _sm().im.models("install", model=args["model"], verbose=False, progress=False)


def op_register(args):
    # With a listed Cellpose, StarDist, Mesmer or CellSAM id, the path is the
    # person's own weights for it; without, it is a model of their own.
    return _sm().im.models("register", model=args.get("model"), path=args["path"], verbose=False)


def op_remove(args):
    return _sm().im.models("remove", model=args["model"], verbose=False)


def op_recommend(args):
    sm = _sm()
    frame = sm.im.recommendChannels(
        args["image"], model=args.get("model") or "instanseg-fluorescence",
        markers=args.get("markers"), maxChannels=args.get("maxChannels", 5),
        readPixels=args.get("readPixels", True), verbose=False, progress=False)
    return {
        "rows": _jsonable(frame.to_dict(orient="records")),
        "channels": _jsonable(frame.attrs.get("channels")),
        "groups": _jsonable(frame.attrs.get("groups")),
    }


def op_estimate(args):
    """Seconds for a call, from SCIMAP Pro's own cost model (private, so optional)."""
    try:
        from scimappro.catalog import costs as _costs

        imageEstimate = _costs.imageEstimate
    except Exception:  # noqa: BLE001 - an estimate is never required
        return None
    try:
        seconds, detail = imageEstimate(args["key"], args["image"], args.get("arguments") or {})
    except Exception as error:  # noqa: BLE001
        return {"seconds": None, "error": str(error)}
    return {"seconds": _jsonable(seconds), "detail": _jsonable(detail)}


def _accepts(function, name) -> bool:
    import inspect

    try:
        return name in inspect.signature(function).parameters
    except (TypeError, ValueError):
        return False


def _segment_args(args):
    out = {
        "model": args.get("model") or "instanseg-fluorescence",
        "target": args.get("target") or "auto",
        "channels": args.get("channels") or "auto",
        "markers": args.get("markers"),
        "pixelSize": args.get("pixelSize"),
        "modelParams": args.get("modelParams") or None,
        "device": args.get("device") or "auto",
    }
    if args.get("cellExpansion") not in (None, "", 0):
        out["cellExpansion"] = args["cellExpansion"]
    if args.get("acknowledgeLicence"):
        out["acknowledgeLicence"] = args["acknowledgeLicence"]
    return out


def _pixel(record) -> dict:
    """How SCIMAP Pro knew the pixel size: {value, source, units}.

    source is given | image | estimated | none (SCIMAP Pro's own words);
    units is "px" for a run in pixels, else "um".
    """
    record = record or {}
    size = record.get("pixelSize")
    if not isinstance(size, dict):
        size = {"value": size, "source": None}
    value = size.get("value")
    return {"value": float(value) if value else None, "source": size.get("source"),
            "units": "px" if record.get("pixelUnits") else "um"}


def _store_pixel(store: Path, label: str) -> dict:
    try:
        from scimappro._segment.store import MaskStore

        return _pixel(MaskStore(str(store), mode="r").provenance(label))
    except Exception:  # noqa: BLE001 - an older store: say nothing rather than guess
        return {"value": None, "source": None, "units": None}


def op_preview(args):
    """Segment one region and leave its labels in args["out"] as .npy files.

    A file at args["cancel"] stops it at SCIMAP Pro's next tile (`Cancelled`)."""
    sm = _sm()
    if not args.get("cancel"):
        return _preview_into(sm, args)
    from scimappro._exec.cancel import Cancelled, cancelScope

    cancel = Path(args["cancel"])
    with cancelScope(sentinel=cancel):
        if cancel.exists():
            raise Cancelled("cancelled")
        return _preview_into(sm, args)


def _preview_into(sm, args):
    import numpy as np

    out = Path(args["out"])
    out.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    extra = {"outputDir": False} if _accepts(sm.im.segment, "outputDir") else {}
    result = sm.im.segment(args["image"], region=tuple(int(v) for v in args["region"]),
                           verbose=False, progress=False, **extra, **_segment_args(args))
    written = {}
    for target in ("nuclei", "cells"):
        labels = result.get(target)
        if labels is None:
            continue
        path = out / f"{target}.npy"
        tmp = out / f".{target}.npy.part"
        with open(tmp, "wb") as handle:
            np.save(handle, np.asarray(labels, dtype=np.uint32))
        os.replace(tmp, path)
        written[target] = {"path": str(path), "objects": int(np.unique(labels).size - (1 if (labels == 0).any() else 0))}
    provenance = result.get("provenance") or {}
    return {
        "region": _jsonable(result.get("region")),
        "objects": _jsonable(result.get("objects")),
        "targets": written,
        "seconds": round(time.monotonic() - started, 2),
        "tilesComputed": _jsonable(provenance.get("tilesComputed")),
        "tilesReused": _jsonable(provenance.get("tilesReused")),
        "pixel": _pixel(provenance),
    }


# -- Auto-optimise ------------------------------------------------------------------


def _nuclear_index(source, channels=None):
    """The nuclear stain's channel: the first channel the person put on the
    model's first input (InstanSeg's is the nucleus), else SCIMAP Pro's guess."""
    from scimappro._segment.scale import nuclearChannel

    first = channels[0] if isinstance(channels, (list, tuple)) and channels else None
    if isinstance(first, (list, tuple)):
        first = first[0] if first else None
    names = [str(n) for n in source.channelNames]
    if isinstance(first, str) and first in names:
        return names.index(first)
    return nuclearChannel(source)


def op_scale(args):
    """The pixel size the nuclei imply, beside the one the file states."""
    from scimappro._pixels import openPixels
    from scimappro._segment.scale import estimatePixelSize

    _sm()
    source = openPixels(args["image"], markers=args.get("markers"))
    index = _nuclear_index(source, args.get("channels"))
    estimate = estimatePixelSize(source, channel=index)
    return {"file": getattr(source, "pixelSize", None), "estimate": estimate}


def _otsu(values):
    """Otsu's threshold over a 256-bin histogram (numpy only)."""
    import numpy as np

    values = values[np.isfinite(values)]
    if values.size == 0 or values.min() == values.max():
        return float(values.max()) if values.size else 0.0
    counts, edges = np.histogram(values, bins=256)
    centres = (edges[:-1] + edges[1:]) / 2
    weight1 = np.cumsum(counts)
    weight2 = weight1[-1] - weight1
    mean1 = np.cumsum(counts * centres) / np.maximum(weight1, 1)
    total = (counts * centres).sum()
    mean2 = (total - np.cumsum(counts * centres)) / np.maximum(weight2, 1)
    between = weight1 * weight2 * (mean1 - mean2) ** 2
    return float(centres[int(np.argmax(between[:-1]))])


def op_trials(args):
    """Segment the same region at several settings and score each one.

    Each trial is written exactly as a preview is, into its own folder, so
    the page can show it and a later preview of those settings is a cache
    hit. The score is stain coverage: the share of the nuclear stain above
    Otsu's threshold that falls inside a found nucleus. A folder that already
    holds a preview is scored without segmenting again.

    `progress` names a file rewritten after each trial; a file at `cancel`
    stops the trials, between them and inside SCIMAP Pro's own stages.
    """
    import numpy as np
    from scimappro._exec.cancel import Cancelled, cancelScope
    from scimappro._pixels import openPixels

    sm = _sm()
    trials = args["trials"]
    progress = Path(args["progress"]) if args.get("progress") else None
    cancel = Path(args["cancel"])
    x0, y0, x1, y1 = (int(v) for v in args["region"])
    source = openPixels(args["image"], markers=args.get("markers"))
    index = _nuclear_index(source, args.get("channels"))
    if index is None:
        raise ValueError("No nuclear stain recognised, so there is nothing to score the settings against.")
    stain = np.asarray(source.read([index], y0, y1, x0, x1)[0], dtype=np.float64)
    foreground = stain > _otsu(stain)
    total = int(foreground.sum())
    if total == 0:
        raise ValueError("This area holds no nuclear stain above background.")
    if args.get("stainOut"):
        # The stain the trials are judged on, as the page's grid shows it:
        # contrast stretched between the 1st and 99.8th percentiles.
        low, high = np.percentile(stain, (1, 99.8))
        picture = np.clip((stain - low) / max(high - low, 1e-9), 0, 1)
        target = Path(args["stainOut"])
        part = target.with_name(target.name + ".part")
        with open(part, "wb") as handle:
            np.save(handle, (picture * 255).astype(np.uint8))
        os.replace(part, target)

    def tell(done, state="running"):
        if progress is None:
            return
        part = progress.with_suffix(".part")
        part.write_text(json.dumps({"done": done, "total": len(trials), "state": state}), encoding="utf-8")
        os.replace(part, progress)

    out = []
    tell(0)
    try:
        with cancelScope(sentinel=cancel):
            for n, trial in enumerate(trials):
                if cancel.exists():
                    raise Cancelled("cancelled")
                folder = Path(trial["out"])
                result = None
                if not (folder / "nuclei.npy").exists() and not (folder / "cells.npy").exists():
                    result = _preview_into(sm, dict(trial["args"], region=[x0, y0, x1, y1], out=str(folder)))
                name = "nuclei.npy" if (folder / "nuclei.npy").exists() else "cells.npy"
                labels = np.load(folder / name, mmap_mode="r")
                h, w = min(labels.shape[0], foreground.shape[0]), min(labels.shape[1], foreground.shape[1])
                covered = int((foreground[:h, :w] & (labels[:h, :w] > 0)).sum())
                ids = np.unique(labels)
                out.append({"key": trial["key"], "result": result, "scoredOn": name[:-4],
                            "objects": int(ids.size - (1 if ids.size and ids[0] == 0 else 0)),
                            "coverage": round(covered / total, 4)})
                tell(n + 1)
    except Cancelled:
        tell(len(out), "cancelled")
        return {"cancelled": True, "trials": out, "channel": str(source.channelNames[index])}
    tell(len(out), "done")
    return {"cancelled": False, "trials": out, "channel": str(source.channelNames[index])}


# -- mask correction ------------------------------------------------------------
#
# Review > Correct the masks (server/edit.py). One Apply is one op_edit: SCIMAP
# Pro's editMask on the run's store, quantify again (update= when the earlier
# table can be traced), the table file rewritten in its own format, and a TIFF
# run's TIFFs exported again in place.


def _edit_store(sm, args):
    """(store, imported): the run's mask store; for a TIFF run, whose store
    was deleted after the run, one imported from its TIFFs into args["work"]
    the first time and reused after."""
    import shutil

    given = args.get("store")
    if given and Path(given).exists():
        return Path(given), False
    work = Path(args["work"])
    found = sorted(work.glob("*.masks.zarr"))
    if found:
        return found[0], False
    label = args["label"]
    staging = work / ".import"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    path = None
    for target in ("cells", "nuclei"):
        tiff = args.get(target)
        if tiff and Path(tiff).exists():
            path = sm.im.importMask(tiff, str(staging), image=args["image"], label=label, target=target,
                                    verbose=False, progress=False)
    if path is None:
        raise ValueError("This run's masks are no longer on disk, so there is nothing to correct.")
    if args.get("grownPx"):
        # The import knows nothing of cellExpansion: say it, so a drawn nucleus
        # regrows its cell and a drawn cell is refused, as on the run's own store.
        from scimappro._segment.store import MaskStore

        masks = MaskStore(str(path))
        record = dict(masks.provenance(label) or {})
        record["cellExpansion"] = {"um": None, "px": float(args["grownPx"]), "unit": "px", "from": "nuclei"}
        masks.writeProvenance(label, record)
    final = work / Path(path).name
    shutil.move(str(path), str(final))
    shutil.rmtree(staging, ignore_errors=True)
    return final, True


def op_edit(args):
    sm = _sm()
    store, imported = _edit_store(sm, args)
    label = args["label"]
    work = Path(args["work"])
    started = time.time()
    results, error = [], None
    for n, call in enumerate(args.get("calls") or []):
        try:
            results.append(sm.im.editMask(str(store), label=label, verbose=False, progress=False, **call))
        except ValueError as refused:
            if n == 0:
                raise          # nothing was written: the page shows SCIMAP Pro's reason
            error = str(refused)
            break
    out = {"store": str(store), "imported": imported, "results": results, "error": error}
    try:
        out.update(_edit_measure(sm, args, store, label, work, started))
    except Exception as failed:  # noqa: BLE001 - the edits are in; say what did not follow
        traceback.print_exc(file=sys.stderr)
        out["measureError"] = f"{type(failed).__name__}: {failed}"
    return out


def _edit_measure(sm, args, store, label, work, started):
    q = dict(args.get("quantify") or {})
    for key in ("features", "statistics", "percentiles"):
        if q.get(key):
            q[key] = tuple(q[key])
    q.update(masks=str(store), maskLabel=label)
    if _accepts(sm.im.quantify, "outputDir"):
        q["outputDir"] = False
    keep = work / "table.h5ad"
    table = Path(args["table"]) if args.get("table") else None
    prior = keep if keep.exists() else (table if table and table.suffix == ".h5ad" and table.exists() else None)
    adata, how, note = None, "full", None
    if prior is not None:
        try:
            adata = sm.im.quantify(args["image"], update=str(prior), verbose=False, progress=False, **q)
            how = "update"
        except ValueError as refused:
            note = str(refused)
    if adata is None:
        adata = sm.im.quantify(args["image"], verbose=False, progress=False, **q)
    if table is not None:
        part = table.with_name(table.name + ".part")
        if args.get("tableFormat") == "csv" or table.suffix == ".csv":
            _table_csv(adata, part)
        else:
            adata.write_h5ad(part)
        os.replace(part, table)
    part = work / "table.h5ad.part"
    adata.write_h5ad(part)
    os.replace(part, keep)
    exported = []
    if args.get("maskFormat", "ome-tiff") in ("ome-tiff", "both"):
        for target in ("cells", "nuclei"):
            dest = Path(args[target]) if args.get(target) else None
            if dest is None:
                continue
            # A "both" run's TIFFs sit beside its store, and editMask rewrote them itself.
            if dest.exists() and dest.stat().st_mtime >= started and args.get("maskFormat") == "both":
                continue
            tmp = dest.with_name(f".{dest.name}.editing.ome.tif")
            sm.im.exportMask(str(store), str(tmp), label=label, target=target, format="plexora",
                             verbose=False, progress=False)
            os.replace(tmp, dest)
            exported.append(str(dest))
    return {"quantified": how, "quantifyNote": note, "cells": int(adata.n_obs), "exported": exported}


# -- fine-tuning ------------------------------------------------------------------
#
# Fine-tune model (server/training.py). A box drawn on the Preview page is
# segmented into a working store of its own (sm.im.segment region= with an
# outputDir writes the region there, under a label per settings), corrected
# with editMask there, and collected into a training set by the training run
# (`--run` with kind "train"), which then runs sm.im.fineTune.


def op_trainbox(args):
    """Segment one box into the training work folder's store; the model's own
    objects, never grown (a grown cell is not what the model learns)."""
    sm = _sm()
    work = Path(args["work"])
    work.mkdir(parents=True, exist_ok=True)
    seg = _segment_args(args)
    seg.pop("cellExpansion", None)
    if _accepts(sm.im.segment, "maskFormat"):
        seg["maskFormat"] = "zarr"
    store = sm.im.segment(args["image"], region=tuple(int(v) for v in args["region"]), outputDir=str(work),
                          label=args["label"], verbose=False, progress=False, **seg)
    if isinstance(store, dict):
        raise ValueError("This SCIMAP Pro returns a region instead of writing it; fine-tuning needs a newer one.")
    return {"store": str(store)}


def op_trainobjects(args):
    """The objects of a training box's store around the box, as pixel runs per
    target: {target: [{id, runs, inside}]}. `inside`: wholly in the box, so
    taught; an object the box edge cuts is left out of training."""
    import numpy as np

    from scimappro._segment.store import resolveLabels

    x0, y0, x1, y1 = (int(v) for v in args["read"])
    bx0, by0, bx1, by1 = (int(v) for v in args["box"])
    out = {}
    for target in args.get("targets") or ["cells"]:
        try:
            source, _, _ = resolveLabels(args["store"], args["label"], target)
        except ValueError:
            continue
        block = np.asarray(source.read([0], y0, y1, x0, x1)[0]).astype(np.int64)
        objects = []
        for ident in np.unique(block[block > 0]).tolist():
            mine = block == ident
            ys, xs = np.nonzero(mine)
            runs = []
            for y in np.unique(ys).tolist():
                row = mine[y]
                edges = np.flatnonzero(np.diff(np.concatenate(([0], row.view(np.int8), [0]))))
                runs += [[y + y0, int(a) + x0, int(b) + x0] for a, b in zip(edges[::2], edges[1::2])]
            inside = bool(xs.min() + x0 >= bx0 and ys.min() + y0 >= by0
                          and xs.max() + x0 < bx1 and ys.max() + y0 < by1)
            objects.append({"id": int(ident), "runs": runs, "inside": inside})
        out[target] = objects
    return out


def op_trainedit(args):
    """editMask on a training box's store: no measuring, nothing else rewritten."""
    sm = _sm()
    results = []
    for call in args.get("calls") or []:
        results.append(sm.im.editMask(args["store"], label=args["label"], verbose=False, progress=False, **call))
    return {"results": results}


def _relay_training(status: "Status", path: Path, stop: threading.Event):
    """fineTune's own status.json (step, steps, loss) into the job's, about once a second."""
    while not stop.wait(1.0):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        step, steps = data.get("step"), data.get("steps")
        if data.get("stage") == "scoring":
            status.update(stage="score", message="Scoring the held-out boxes")
            continue
        if steps:
            status.update(stage="train", message="Training",
                          progress={"label": "Training", "stage": "train", "count": step, "total": steps,
                                    "fraction": (step or 0) / steps, "loss": data.get("loss")})


def train(folder: Path, job: dict, status: "Status"):
    """A training run: the boxes into a fresh training set, then sm.im.fineTune.
    Returns fineTune's report."""
    import shutil

    sm = _sm()
    target = Path(job["setPath"])
    shutil.rmtree(target, ignore_errors=True)
    boxes = job["boxes"]
    for n, box in enumerate(boxes, start=1):
        status.update(stage="set", message=f"Collecting box {n} of {len(boxes)}")
        masks = box["masks"]
        extra = {"pixelSize": box["pixelSize"]} if box.get("pixelSize") else {}
        if box.get("channels") not in (None, "auto"):
            extra["channels"] = box["channels"]
        sm.im.trainingSet(box["image"], [tuple(int(v) for v in box["box"])], masks, label=box.get("label"),
                          targets=box["targets"], store=str(target), heldOut=bool(box.get("heldOut")),
                          verbose=False, progress=False, **extra)
    status.update(stage="train", message="Training")
    models = Path(job["modelsDir"])
    models.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()
    threading.Thread(target=_relay_training, args=(status, models / job["name"] / "status.json", stop),
                     daemon=True).start()
    try:
        kwargs = {"steps": job["steps"]} if job.get("steps") else {}
        return sm.im.fineTune(str(target), model=job["model"], name=job["name"], outputDir=str(models),
                              verbose=False, progress=False, **kwargs)
    finally:
        stop.set()


OPS ={name[3:]: fn for name, fn in globals().items() if name.startswith("op_")}


def serve():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            continue
        ident = request.get("id")
        op = OPS.get(request.get("op"))
        if op is None:
            reply = {"id": ident, "ok": False, "error": f"unknown op {request.get('op')!r}", "type": "ValueError"}
        else:
            try:
                reply = {"id": ident, "ok": True, "result": _jsonable(op(request.get("args") or {}))}
            except BaseException as error:  # noqa: BLE001 - every failure goes back as a reply
                if isinstance(error, (KeyboardInterrupt, SystemExit)):
                    raise
                traceback.print_exc(file=sys.stderr)
                reply = {"id": ident, "ok": False, "error": str(error) or type(error).__name__,
                         "type": type(error).__name__}
        _OUT.write(json.dumps(reply) + "\n")
        _OUT.flush()


# -- one run ------------------------------------------------------------------


class Status:
    """status.json in the job folder, rewritten atomically."""

    def __init__(self, folder: Path):
        self.path = folder / "status.json"
        self.lock = threading.Lock()
        self.data = {"state": "running", "stage": "starting", "pid": os.getpid(),
                     "startedAt": time.time(), "steps": {}, "message": ""}
        self.write()

    def update(self, **values):
        with self.lock:
            self.data.update(values)
            self.data["heartbeat"] = time.time()
            self.write()

    def write(self):
        tmp = self.path.with_suffix(".json.part")
        tmp.write_text(json.dumps(_jsonable(self.data)), encoding="utf-8")
        os.replace(tmp, self.path)


def _watch_progress(status: Status, stop: threading.Event):
    """Copy SCIMAP Pro's live progress into status.json about once a second."""
    try:
        from scimappro._exec.progress import snapshot
    except Exception:  # noqa: BLE001 - progress is a nicety
        snapshot = None
    while not stop.wait(1.0):
        tasks = []
        if snapshot is not None:
            try:
                tasks = snapshot()
            except Exception:  # noqa: BLE001
                tasks = []
        task = tasks[-1] if tasks else None
        if task:
            status.update(progress={
                "label": task.get("label"), "stage": task.get("stage"),
                "count": task.get("count"), "total": task.get("total"),
                "fraction": task.get("fraction"), "elapsed": task.get("elapsed"),
            })
        else:
            status.update()


def _free_name(path: Path, replace: bool) -> Path:
    if replace or not path.exists():
        return path
    stem, suffix = path.name, ""
    for ending in (".ome.tif", ".masks.zarr", ".h5ad", ".csv"):
        if stem.endswith(ending):
            stem, suffix = stem[: -len(ending)], ending
            break
    n = 2
    while (path.parent / f"{stem}_{n}{suffix}").exists():
        n += 1
    return path.parent / f"{stem}_{n}{suffix}"


def _table_csv(adata, path: Path):
    """The cell table as Plexora's CSV: CellID, one column per marker, then obs."""
    import numpy as np
    import pandas as pd

    matrix = adata.X
    if hasattr(matrix, "toarray"):
        matrix = matrix.toarray()
    frame = pd.DataFrame(np.asarray(matrix), columns=list(map(str, adata.var_names)))
    obs = adata.obs.reset_index(drop=True)
    if "CellID" not in obs.columns:
        frame.insert(0, "CellID", [str(i) for i in adata.obs_names])
    frame = pd.concat([frame, obs], axis=1)
    if "CellID" in obs.columns:
        frame = frame[["CellID"] + [c for c in frame.columns if c != "CellID"]]
    frame.to_csv(path, index=False)


def run(folder: Path):
    import shutil

    job = json.loads((folder / "job.json").read_text(encoding="utf-8"))
    status = Status(folder)
    stop = threading.Event()
    threading.Thread(target=_watch_progress, args=(status, stop), daemon=True).start()
    sm = _sm()
    from scimappro._exec.cancel import Cancelled, cancelScope

    files = {}
    if job.get("kind") == "train":
        try:
            with cancelScope(sentinel=folder / "CANCEL"), sm.settings.override(progress=False):
                report = train(folder, job, status)
            result = {"state": "done", "files": {}, "report": _jsonable(report)}
            status.update(state="done", stage="done", message="Done")
        except Cancelled as error:
            result = {"state": "cancelled", "files": {}, "error": str(error)}
            status.update(state="cancelled", message="Cancelled")
        except BaseException as error:  # noqa: BLE001 - the job folder is the report
            traceback.print_exc(file=sys.stderr)
            result = {"state": "failed", "files": {}, "error": str(error) or type(error).__name__,
                      "type": type(error).__name__}
            status.update(state="failed", message=result["error"], error=result["error"], errorType=result["type"])
        finally:
            stop.set()
        (folder / "result.json").write_text(json.dumps(_jsonable(result)), encoding="utf-8")
        return 0 if result["state"] == "done" else 1
    try:
        with cancelScope(sentinel=folder / "CANCEL"), \
                sm.settings.override(progress=False, trackProgress=True):
            image = job["image"]
            label = job["label"]
            out_dir = Path(job["outputDir"])
            store_dir = Path(job["storeDir"])
            out_dir.mkdir(parents=True, exist_ok=True)
            store_dir.mkdir(parents=True, exist_ok=True)
            replace = bool(job.get("replace"))

            store = None
            if job.get("segment", True):
                status.update(stage="segment", message="Finding cells")
                t0 = time.monotonic()
                extra = {}
                # SCIMAP Pro writes the TIFFs beside its store by default now;
                # Plexora exports them itself, to the folder and names it chose.
                if _accepts(sm.im.segment, "maskFormat"):
                    extra["maskFormat"] = "zarr"
                store = sm.im.segment(image, outputDir=str(store_dir), label=label, recompute=replace,
                                      verbose=False, progress=False, **extra, **_segment_args(job))
                status.data["steps"]["segment"] = round(time.monotonic() - t0, 1)
                store = Path(store)
                files["store"] = str(store)
                files["pixel"] = _store_pixel(store, label)

                status.update(stage="export", message="Writing masks")
                mask_format = job.get("maskFormat", "ome-tiff")
                if mask_format in ("zarr", "both"):
                    if store.parent.resolve() != out_dir.resolve():
                        target = _free_name(out_dir / store.name, replace)
                        if target.exists():
                            shutil.rmtree(target)
                        shutil.copytree(store, target)
                        files["masks"] = str(target)
                    else:
                        files["masks"] = str(store)
                if mask_format in ("ome-tiff", "both"):
                    tmp = folder / "export"
                    if tmp.exists():
                        shutil.rmtree(tmp)
                    tmp.mkdir()
                    written = sm.im.exportMask(str(store), str(tmp), label=label, target="both",
                                               format="plexora", verbose=False, progress=False)
                    written = written if isinstance(written, (list, tuple)) else [written]
                    for path in map(Path, written):
                        kind = "nuclei" if path.name.endswith("_nuclei.ome.tif") else "cells"
                        dest = _free_name(out_dir / path.name, replace)
                        shutil.move(str(path), dest)
                        files[kind] = str(dest)

            if job.get("quantify", True):
                status.update(stage="quantify", message="Measuring cells")
                t0 = time.monotonic()
                q = {
                    "features": tuple(job.get("features") or ("morphology",)),
                    "statistics": tuple(job.get("statistics") or ("mean", "sum")),
                    "markers": job.get("markers"),
                    "imageId": job.get("imageId"),
                }
                if job.get("percentiles"):
                    q["percentiles"] = tuple(job["percentiles"])
                # The image's own size reaches quantify by itself. A size SCIMAP
                # Pro estimated from the nuclei is passed on, so the table's
                # areas agree with the masks; a run in pixels passes none.
                pixel = files.get("pixel") or {}
                if job.get("quantPixelSize"):
                    q["pixelSize"] = job["quantPixelSize"]
                elif pixel.get("source") == "estimated" and pixel.get("value"):
                    q["pixelSize"] = pixel["value"]
                if store is not None:
                    q.update(masks=str(store), maskLabel=label)
                else:
                    q.update(cells=job.get("cells"), nuclei=job.get("nuclei"))
                    # The person's own masks: what the run measured, never its
                    # output (Plexora attaches, but never deletes or rewrites them).
                    files["inputCells"] = job.get("cells")
                    if job.get("nuclei"):
                        files["inputNuclei"] = job["nuclei"]
                # SCIMAP Pro saves the table beside the image by default now;
                # Plexora writes it itself (format, folder, keep both or replace).
                if _accepts(sm.im.quantify, "outputDir"):
                    q["outputDir"] = False
                adata = sm.im.quantify(image, verbose=False, progress=False, **q)
                status.data["steps"]["quantify"] = round(time.monotonic() - t0, 1)
                status.update(stage="write", message="Writing the cell table")
                stem = job.get("tableStem") or Path(image).name.split(".")[0]
                if job.get("tableFormat", "h5ad") == "csv":
                    dest = _free_name(out_dir / f"{stem}.csv", replace)
                    part = dest.with_name(dest.name + ".part")
                    _table_csv(adata, part)
                else:
                    dest = _free_name(out_dir / f"{stem}.h5ad", replace)
                    part = dest.with_name(dest.name + ".part")
                    adata.write_h5ad(part)
                os.replace(part, dest)
                files["table"] = str(dest)
                files["cells_count"] = int(adata.n_obs)
                files["markers"] = [str(v) for v in adata.var_names]

        # TIFF masks (the default): the store was only the run's working copy.
        # Deleted once everything that reads it -- the export and quantify --
        # is done; a run that fails or is cancelled keeps it, so the same run
        # started again resumes from it (owner, 2026-12-12).
        if store is not None and job.get("maskFormat", "ome-tiff") == "ome-tiff" and files.get("cells"):
            shutil.rmtree(store, ignore_errors=True)
            files.pop("store", None)
        result = {"state": "done", "files": files}
        status.update(state="done", stage="done", message="Done", files=files)
    except Cancelled as error:
        result = {"state": "cancelled", "files": files, "error": str(error)}
        status.update(state="cancelled", message="Cancelled", files=files)
    except BaseException as error:  # noqa: BLE001 - the job folder is the report
        traceback.print_exc(file=sys.stderr)
        result = {"state": "failed", "files": files, "error": str(error) or type(error).__name__,
                  "type": type(error).__name__}
        status.update(state="failed", message=result["error"], error=result["error"],
                      errorType=result["type"], files=files)
    finally:
        stop.set()
    (folder / "result.json").write_text(json.dumps(_jsonable(result)), encoding="utf-8")
    return 0 if result["state"] == "done" else 1


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--run":
        sys.exit(run(Path(sys.argv[2])))
    serve()
