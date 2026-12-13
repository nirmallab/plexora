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
        from scimappro.ai._mcp._costs import imageEstimate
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
    """Segment one region and leave its labels in args["out"] as .npy files."""
    import numpy as np

    sm = _sm()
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


OPS = {name[3:]: fn for name, fn in globals().items() if name.startswith("op_")}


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
