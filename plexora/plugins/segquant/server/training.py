"""Fine-tune model: boxes corrected by hand, a training run, a new model.

Owner, 2026-12-13: a "Fine-tune model" button beside "Auto-optimize settings"
on the Preview page, then on the Review page, then in Manage models; the person
draws several boxes, with a quiet instruction to box the difficult places.
The rest is a proposal (scimappro-dd's brief, built here):

- A box is segmented on its own with the page's settings (the worker's
  `trainbox`: sm.im.segment region= into a working store), never grown from
  the nuclei: the model learns its own objects. The box is segmented with a
  margin, so an object the box edge cuts stays whole and is left out of
  training rather than taught cut.
- Corrections in a box (delete, merge, split, draw) are SCIMAP Pro's editMask
  on that store, applied at once (auto-saved).
- Train collects every box into a fresh training set (sm.im.trainingSet) and
  runs sm.im.fineTune as one job (`jobs`, kind "train"), with its progress and
  Cancel. With two or more boxes and none chosen to check the model on, the
  last box is held out, so the report can say whether the model improved.

One training set per dataset (or per image outside a dataset), kept in
`<data_root>/segquant/training/<key>/`: boxes.json, the working stores, and
the training set itself. Models are written to `<data_root>/segquant/models/`
and registered with SCIMAP Pro, which lists them with the person's own models.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
import time
import uuid
from pathlib import Path

from plexora.plugins.segquant.server import jobs, project, runtime

#: A box is at least this many pixels on a side, and at most BOX_MAX.
BOX_MIN = 48
BOX_MAX = 1024
#: Segmented around each box, in pixels: objects the box edge cuts stay whole.
PAD = 64
#: What fine-tuning asks for: Cellpose 2.0 found 100 to 200 objects over 3 to 5
#: images enough (SCIMAP Pro's fineTune docstring, Pachitariu & Stringer 2022).
AIM_OBJECTS = (100, 200)
AIM_BOXES = (3, 5)

#: Minutes for fineTune's default 300 steps, measured by the SCIMAP Pro builder
#: on an Apple M2 Pro (GPU where the family has one); a CPU takes several times
#: longer. Keys are matched against the model id in this order.
MINUTES = (
    ("cpsam", 18.0, "Cellpose-SAM"),
    ("cellsam", 150.0, "CellSAM"),
    ("instanseg", 4.5, "InstanSeg"),
    ("stardist", 6.0, "StarDist"),
    ("mesmer", 20.0, "Mesmer"),
    ("cyto", 4.5, "Cellpose"),
    ("cellpose", 4.5, "Cellpose"),
    ("nuclei", 4.5, "Cellpose"),
)

_lock = threading.Lock()


class TrainRefused(ValueError):
    """A request the training set cannot take; the text is shown as it is."""


# -- where things are ---------------------------------------------------------------


def _root() -> Path:
    from plexora import paths

    return paths.data_root() / "segquant" / "training"


def models_dir() -> Path:
    from plexora import paths

    return paths.data_root() / "segquant" / "models"


def _safe(name: str) -> str:
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in str(name)) or "set"


def key_of(info: dict) -> tuple[str, str]:
    """(key, words): one training set per dataset, else per image."""
    dataset = info.get("dataset")
    if dataset and len(dataset.get("projects") or []) > 1:
        return "d-" + _safe(dataset.get("id") or dataset.get("name")), f"the dataset {dataset.get('name')}"
    return "p-" + _safe(info["project"]), "this image"


def _folder(key: str) -> Path:
    if not key or any(c in key for c in "/\\") or key.startswith("."):
        raise KeyError(key)
    return _root() / key


def _read(key: str) -> dict:
    try:
        record = json.loads((_folder(key) / "boxes.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        record = {}
    record.setdefault("boxes", [])
    record.setdefault("runs", [])
    return record


def _write(key: str, record: dict):
    folder = _folder(key)
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / "boxes.json.part"
    part.write_text(json.dumps(record, indent=1), encoding="utf-8")
    os.replace(part, folder / "boxes.json")


def _box(record: dict, box_id: str) -> dict:
    for box in record["boxes"]:
        if box["id"] == box_id:
            return box
    raise KeyError(box_id)


# -- what the page shows ---------------------------------------------------------------


def family(model_id: str | None) -> tuple[float | None, str | None]:
    text = str(model_id or "").lower()
    for word, minutes, name in MINUTES:
        if word in text:
            return minutes, name
    return None, None


def estimate(model_id: str | None, devices: dict | None = None) -> dict:
    minutes, name = family(model_id)
    gpu = bool((devices or {}).get("cuda") or (devices or {}).get("mps"))
    return {"minutes": minutes, "family": name, "steps": 300, "gpu": gpu if devices is not None else None}


def whole(box: dict) -> int:
    """A box's whole objects: its cells, or its nuclei when it has no cells
    (a cell and its nucleus are one object to count)."""
    counts = box.get("counts") or {}
    return int(counts.get("cells", counts.get("nuclei", 0)) or 0)


def _held_out(boxes: list[dict]) -> set[str]:
    """The boxes the model is checked on: those chosen, else the last of two or more."""
    chosen = {b["id"] for b in boxes if b.get("heldOut")}
    if chosen or len(boxes) < 2:
        return chosen
    return {boxes[-1]["id"]}


def state(info: dict) -> dict:
    key, words = key_of(info)
    record = _read(key)
    boxes = record["boxes"]
    held = _held_out(boxes)
    for box in boxes:
        box["checking"] = box["id"] in held
        box["auto"] = box["id"] in held and not box.get("heldOut")
    taught = [b for b in boxes if b["id"] not in held]
    objects = sum(whole(b) for b in taught)
    run = None
    for job_id in reversed(record["runs"]):
        try:
            run = jobs.get(job_id)
            break
        except KeyError:
            continue
    model = boxes[0]["model"] if boxes else None
    return {
        "key": key, "scope": words, "boxes": boxes, "objects": objects,
        "aim": {"objects": list(AIM_OBJECTS), "boxes": list(AIM_BOXES)},
        "model": model, "estimate": estimate(model), "run": run,
        "box": {"min": BOX_MIN, "max": BOX_MAX},
    }


# -- boxes --------------------------------------------------------------------------------


def _label(args: dict) -> str:
    """One label per settings in a working store: a box made with other settings
    goes under its own label (SCIMAP Pro refuses mixing them under one)."""
    source = {k: v for k, v in args.items() if k not in ("image", "acknowledgeLicence", "cellExpansion")}
    return "train-" + hashlib.sha1(json.dumps(source, sort_keys=True, default=str).encode()).hexdigest()[:10]


def _clip(info: dict, region) -> list[int]:
    width, height = info.get("size") or (None, None)
    try:
        x0, y0, x1, y1 = (int(round(float(v))) for v in region)
    except (TypeError, ValueError):
        raise TrainRefused("Give the box as x0, y0, x1, y1.") from None
    x0, x1 = sorted((x0, x1))
    y0, y1 = sorted((y0, y1))
    if width:
        x0, x1 = max(0, x0), min(int(width), x1)
    if height:
        y0, y1 = max(0, y0), min(int(height), y1)
    if x1 - x0 < BOX_MIN or y1 - y0 < BOX_MIN:
        raise TrainRefused(f"The box is too small: draw one at least {BOX_MIN} pixels on a side.")
    if x1 - x0 > BOX_MAX or y1 - y0 > BOX_MAX:
        raise TrainRefused(f"The box is too large to correct by hand: keep it under {BOX_MAX} pixels on a side "
                           "(a few dozen cells is plenty).")
    return [x0, y0, x1, y1]


def _padded(info: dict, box: list[int]) -> list[int]:
    width, height = info.get("size") or (None, None)
    x0, y0, x1, y1 = box
    out = [x0 - PAD, y0 - PAD, x1 + PAD, y1 + PAD]
    out[0], out[1] = max(0, out[0]), max(0, out[1])
    if width:
        out[2] = min(int(width), out[2])
    if height:
        out[3] = min(int(height), out[3])
    return out


def _overlaps(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def add_box(info: dict, body: dict, run_args: dict) -> dict:
    """Segment a new box with the page's settings; returns the state."""
    key, _ = key_of(info)
    box = _clip(info, body.get("box") or body.get("region") or [])
    read = _padded(info, box)
    args = dict(run_args)
    args.pop("cellExpansion", None)
    label = _label(args)
    with _lock:
        record = _read(key)
        if record["boxes"] and record["boxes"][0]["model"] != args["model"]:
            raise TrainRefused(f"These boxes were made with {record['boxes'][0]['model']}; a model is fine-tuned "
                               "from one model. Choose it again, or clear the boxes to start over.")
        # Segmenting a box rewrites its margin; another box inside that margin
        # (or this one in another's) would lose its corrections.
        for other in record["boxes"]:
            if other["project"] == info["project"] and (_overlaps(other["read"], box) or _overlaps(other["box"], read)):
                raise TrainRefused(f"This box is too close to another one: keep boxes {PAD} pixels apart.")
    work = _folder(key) / "work" / _safe(info["project"])
    result = runtime.worker().call("trainbox", dict(args, region=read, work=str(work), label=label), timeout=3600)
    entry = {
        "id": uuid.uuid4().hex[:8], "project": info["project"], "image": info["image"],
        "box": box, "read": read, "store": result["store"], "label": label, "model": args["model"],
        "settings": {k: v for k, v in args.items() if k not in ("image", "markers", "acknowledgeLicence")},
        "pixelSize": args.get("pixelSize"), "channels": args.get("channels"),
        "heldOut": False, "edits": 0, "createdAt": time.time(),
    }
    entry["targets"] = _targets(entry)
    _count(entry)
    with _lock:
        record = _read(key)
        record["boxes"].append(entry)
        _write(key, record)
    return state(info)


def _targets(entry: dict) -> list[str]:
    """What a box holds: the targets its run wrote."""
    found = []
    for target in ("cells", "nuclei"):
        if (Path(entry["store"]) / f"{entry['label']}_{target}").exists() or \
                (Path(entry["store"]) / "labels" / f"{entry['label']}_{target}").exists():
            found.append(target)
    return found or ["cells"]


def objects(info: dict, box_id: str) -> dict:
    key, _ = key_of(info)
    entry = _box(_read(key), box_id)
    return _objects(entry)


def _objects(entry: dict) -> dict:
    return runtime.worker().call("trainobjects", {"store": entry["store"], "label": entry["label"],
                                                  "targets": entry["targets"], "read": entry["read"],
                                                  "box": entry["box"]}, timeout=600)


def _count(entry: dict, found: dict | None = None):
    found = found if found is not None else _objects(entry)
    entry["counts"] = {t: sum(1 for o in found.get(t) or [] if o["inside"]) for t in entry["targets"]}
    return found


def edit_box(info: dict, box_id: str, edits: list[dict]) -> dict:
    """Apply corrections to one box at once; returns {objects, state}."""
    from plexora.plugins.segquant.server import edit

    key, _ = key_of(info)
    with _lock:
        entry = _box(_read(key), box_id)
    call_list = edit.calls(edits, entry["targets"])
    try:
        runtime.worker().call("trainedit", {"store": entry["store"], "label": entry["label"], "calls": call_list},
                              timeout=600)
    except runtime.WorkerError as error:
        if error.kind == "ValueError":
            raise TrainRefused(str(error)) from None
        raise
    found = _objects(entry)
    with _lock:
        record = _read(key)
        current = _box(record, box_id)
        current["edits"] = int(current.get("edits") or 0) + len(edits)
        _count(current, found)
        _write(key, record)
    return {"objects": found, "state": state(info)}


def set_box(info: dict, box_id: str, body: dict) -> dict:
    key, _ = key_of(info)
    with _lock:
        record = _read(key)
        entry = _box(record, box_id)
        if "heldOut" in body:
            entry["heldOut"] = bool(body["heldOut"])
        _write(key, record)
    return state(info)


def delete_box(info: dict, box_id: str) -> dict:
    """Forget a box. Its pixels stay in the working store until the set is cleared;
    a training run reads only the boxes listed."""
    key, _ = key_of(info)
    with _lock:
        record = _read(key)
        _box(record, box_id)
        record["boxes"] = [b for b in record["boxes"] if b["id"] != box_id]
        _write(key, record)
    return state(info)


def clear(info: dict) -> dict:
    """Every box and the working stores; the models made stay."""
    key, _ = key_of(info)
    with _lock:
        record = _read(key)
        running = [j for j in record["runs"] if _running(j)]
        if running:
            raise TrainRefused("A training run is going: cancel it first.")
        shutil.rmtree(_folder(key) / "work", ignore_errors=True)
        shutil.rmtree(_folder(key) / "set.training.zarr", ignore_errors=True)
        record["boxes"] = []
        _write(key, record)
    return state(info)


def _running(job_id: str) -> bool:
    try:
        return jobs.get(job_id).get("state") not in jobs.FINISHED
    except KeyError:
        return False


# -- training ----------------------------------------------------------------------------------


def default_name(model_id: str) -> str:
    base = _safe(str(model_id).split("/")[-1])[:40].strip("-_.") or "model"
    return f"{base}-ft-{time.strftime('%Y%m%d-%H%M')}"


def _clean_name(name) -> str | None:
    import re

    text = str(name or "").strip()
    if not text:
        return None
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.\-]{0,63}", text):
        raise TrainRefused("A model name is letters, digits, '-', '_' and '.', starting with a letter or digit, "
                           "up to 64 characters.")
    return text


def start(info: dict, body: dict) -> dict:
    key, _ = key_of(info)
    with _lock:
        record = _read(key)
        if any(_running(j) for j in record["runs"]):
            raise TrainRefused("A training run is going already.")
        boxes = record["boxes"]
        if not boxes:
            raise TrainRefused("Draw a box and correct every cell in it first.")
        held = _held_out(boxes)
        taught = [b for b in boxes if b["id"] not in held]
        if not taught:
            raise TrainRefused("Every box is set aside to check the model; keep at least one to train on.")
        if not sum(whole(b) for b in taught):
            raise TrainRefused("The boxes to train on hold no whole object. Draw them round some cells.")
        model = boxes[0]["model"]
        name = _clean_name(body.get("name")) or default_name(model)
        spec = {
            "kind": "train", "project": info["project"], "trainingKey": key, "model": model, "name": name,
            "label": name, "setPath": str(_folder(key) / "set.training.zarr"), "modelsDir": str(models_dir()),
            "steps": int(body["steps"]) if str(body.get("steps") or "").isdigit() else None,
            "boxes": [{"image": b["image"], "box": b["box"], "masks": b["store"], "label": b["label"],
                       "targets": "both" if len(b["targets"]) > 1 else b["targets"][0],
                       # The channels are the store run's own (trainingSet's "auto").
                       "pixelSize": b.get("pixelSize"),
                       "heldOut": b["id"] in held} for b in boxes],
        }
        job_id = jobs.submit(spec)
        record["runs"].append(job_id)
        _write(key, record)
    return state(info)
