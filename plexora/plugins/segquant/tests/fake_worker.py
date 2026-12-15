"""A stand-in for worker.py that speaks its protocol without SCIMAP Pro or torch.

Run by the tests as the segmentation worker (runtime.WORKER is pointed here).
Labels are squares on a grid, so counts are known; a run writes a uint32 TIFF
mask and a CSV table Plexora can attach.
"""

import json
import os
import sys
import time
from pathlib import Path

import numpy as np

_OUT = sys.stdout
sys.stdout = sys.stderr


class Cancelled(Exception):
    """Named as SCIMAP Pro's, which is what the reply's "type" carries."""

MODELS = [
    {"id": "instanseg-fluorescence", "title": "InstanSeg fluorescence (nuclei and cells)", "family": "instanseg",
     "targets": ["nuclei", "cells"], "installed": True, "distribution": "auto", "origin": "registry",
     "pixelSize": 0.5, "channels": {"min": 1, "max": None, "roles": "any"},
     "params": [{"name": "seedThreshold", "key": "seed_threshold", "type": "float", "default": 0.7,
                 "label": "Seed threshold", "kind": "slider", "min": 0, "max": 1, "step": 0.01,
                 "group": "basic", "showIf": None, "stage": "inference"}],
     "segmentSettings": [
         {"name": "target", "type": "choice", "default": "both", "choices": ["nuclei", "cells", "both"],
          "kind": "segmented", "label": "Find", "showIf": None, "stage": "inference"},
         {"name": "cellExpansion", "type": "float", "default": None, "unit": "um", "kind": "number",
          "label": "Grow each nucleus", "showIf": {"target": "nuclei"}, "stage": "render", "min": 0, "max": 50}]},
    {"id": "mesmer", "title": "Mesmer (DeepCell)", "family": "mesmer", "targets": ["nuclei", "cells"],
     "installed": False, "distribution": "user-supplied", "origin": "registry", "pixelSize": 0.5,
     "channels": {"min": 2, "max": 2, "roles": ["nuclear", "membrane"]}, "params": [], "segmentSettings": []},
    # -- one-click installs (packs.py) --
    {"id": "cellpose", "title": "Cellpose-SAM", "family": "cellpose", "targets": ["cells", "nuclei"],
     "installed": False, "distribution": "user-supplied", "origin": "registry", "pixelSize": None,
     "channels": {"min": 1, "max": 3, "roles": "any"}, "params": [], "segmentSettings": [],
     "source": {"package": "cellpose>=4", "knownWeightsSha256": ["0" * 64]},
     "licence": {"code": {"spdx": "BSD-3-Clause"}, "weights": {"spdx": "BSD-3-Clause", "evidence": "https://example.org/card"},
                 "trainingData": {"spdx": "CC-BY-NC-4.0"}, "commercialUse": "restricted"}},
    {"id": "cellsam", "title": "CellSAM", "family": "cellsam", "targets": ["cells", "nuclei"],
     "installed": False, "distribution": "user-supplied", "origin": "registry", "pixelSize": None,
     "channels": {"min": 1, "max": 2, "roles": ["nuclear", "cell"]}, "params": [], "segmentSettings": []},
]


def labels(height, width, step=16):
    out = np.zeros((height, width), np.uint32)
    n = 0
    for y in range(2, height - step, step):
        for x in range(2, width - step, step):
            n += 1
            out[y:y + step - 4, x:x + step - 4] = n
    return out


def handle(op, args):
    if op == "hello":
        return {"protocol": 1, "python": sys.executable, "scimappro": "fake", "im": True,
                "torch": "fake", "devices": {"cuda": False, "mps": False}}
    if op == "models":
        return MODELS
    if op == "licence":
        return {"licensed": os.environ.get("FAKE_LICENSED") == "1"}
    if op == "recommend":
        names = args.get("markers") or []
        return {"rows": [{"channel": n, "role": "nuclear" if i == 0 else "membrane", "compartment": "",
                          "selected": i < 2} for i, n in enumerate(names)],
                "channels": names[:2], "groups": None}
    if op == "terms":
        return {"model": args["model"], "termsId": "t-1", "needsAcknowledgement": True, "acknowledged": False}
    if op == "install" and os.environ.get("FAKE_INSTALL_LOG"):
        with open(os.environ["FAKE_INSTALL_LOG"], "a") as log:
            log.write(args["model"] + "\n")
    if op in ("register", "acknowledge") and os.environ.get("FAKE_REGISTER_LOG"):  # -- one-click installs --
        with open(os.environ["FAKE_REGISTER_LOG"], "a") as log:
            log.write(json.dumps({"op": op, **args}) + "\n")
    if op in ("acknowledge", "install", "register", "remove"):
        if op == "acknowledge" and args.get("termsId") != "t-1":
            raise PermissionError("wrong terms")
        return {"model": args.get("model"), op: True}
    if op == "preview":
        x0, y0, x1, y1 = args["region"]
        out = Path(args["out"])
        out.mkdir(parents=True, exist_ok=True)
        lab = labels(y1 - y0, x1 - x0)
        if os.environ.get("FAKE_PREVIEW_FAIL"):
            raise ValueError("planned failure")
        # FAKE_PREVIEW_SLOW=<s>: take that long, stopping when the cancel file
        # appears (as SCIMAP Pro does at a tile); FAKE_PREVIEW_STUCK ignores it.
        slow = float(os.environ.get("FAKE_PREVIEW_SLOW", "0") or 0)
        until = time.monotonic() + slow
        while time.monotonic() < until:
            if args.get("cancel") and Path(args["cancel"]).exists() and not os.environ.get("FAKE_PREVIEW_STUCK"):
                raise Cancelled("cancelled")
            time.sleep(0.02)
        np.save(out / "cells.npy", lab)
        if args.get("target") in ("nuclei", "both", "auto", None):
            nuc = lab.copy()
            nuc[::2, :] = np.where(nuc[::2, :] > 0, nuc[::2, :], 0)
            np.save(out / "nuclei.npy", nuc)
        (out / "args.json").write_text(json.dumps(args))
        return {"region": [x0, y0, x1, y1], "objects": int(lab.max()), "targets": {}, "seconds": 0.01,
                "tilesComputed": 1, "tilesReused": 0, "pixel": fake_pixel(args)}
    if op == "scale":
        value = float(os.environ.get("FAKE_SCALE_ESTIMATE", "0.31"))
        return {"file": None, "estimate": {"value": value, "ok": True, "reason": "", "channel": "DNA"}}
    if op == "trials":
        # Coverage rises as the seed falls and levels off at 0.5, as on Orion C04.
        curve = json.loads(os.environ.get("FAKE_COVERAGE", '{"0.7": 0.80, "0.6": 0.85, "0.5": 0.866, "0.4": 0.869}'))
        bonus = float(os.environ.get("FAKE_SCALE_BONUS", "0"))
        if args.get("stainOut"):
            x0, y0, x1, y1 = args["region"]
            np.save(args["stainOut"], np.full((y1 - y0, x1 - x0), 128, np.uint8))
        out = []
        for n, trial in enumerate(args["trials"]):
            folder = Path(trial["out"])
            result = None
            if not (folder / "cells.npy").exists():
                result = handle("preview", dict(trial["args"], region=args["region"], out=str(folder)))
            seed = (trial["args"].get("modelParams") or {}).get("seedThreshold", 0.7)
            coverage = curve.get(f"{float(seed):g}", 0.5)
            if abs(float(trial["args"].get("pixelSize") or 0) - 0.458) < 1e-6:
                coverage += bonus
            out.append({"key": trial["key"], "result": result, "scoredOn": "nuclei",
                        "objects": int(coverage * 1000), "coverage": round(coverage, 4)})
            Path(args["progress"]).write_text(json.dumps({"done": n + 1, "total": len(args["trials"]), "state": "running"}))
        return {"cancelled": False, "trials": out, "channel": "DNA"}
    # -- mask correction -------------------------------------------------------
    # editMask's contract on the run's cells TIFF: deletes, merges (smallest id
    # kept), splits by seed (nearest seed, refused outside the object) and adds
    # (the outline's box takes a new id); the CSV table rewritten from it.
    if op == "edit":
        def fake_edit(args):
            import tifffile

            work = Path(args["work"])
            work.mkdir(parents=True, exist_ok=True)
            store = work / "fake.masks.zarr"
            imported = not store.exists()
            store.mkdir(exist_ok=True)
            lab = np.asarray(tifffile.imread(args["cells"])).astype(np.uint32)
            results, error = [], None
            for n, call in enumerate(args.get("calls") or []):
                try:
                    before = set(np.unique(lab[lab > 0]).tolist())
                    out = lab.copy()
                    for i in call.get("delete") or []:
                        if i not in before:
                            raise ValueError(f"no object(s) [{i}] under {args['label']!r}.")
                        out[out == i] = 0
                    for group in call.get("merge") or []:
                        for i in group[1:]:
                            out[out == i] = group[0]
                    top = int(max(before, default=0))
                    split = []
                    for item in call.get("split") or []:
                        ys, xs = np.nonzero(out == item["id"])
                        for x, y in item["seeds"]:
                            if out[int(y), int(x)] != item["id"]:
                                raise ValueError(f"split of {item['id']}: seed ({x:g}, {y:g}) lies outside object "
                                                 f"{item['id']}; put every seed inside it.")
                        seeds = np.asarray(item["seeds"])
                        near = np.argmin((xs[:, None] - seeds[None, :, 0]) ** 2 + (ys[:, None] - seeds[None, :, 1]) ** 2, axis=1)
                        made = []
                        for k in range(len(seeds)):
                            top += 1
                            out[ys[near == k], xs[near == k]] = top
                            made.append(top)
                        split.append([item["id"], made])
                    added = [p for _, m in split for p in m]
                    for poly in call.get("add") or []:
                        pts = np.asarray(poly)
                        x0, y0 = np.floor(pts.min(axis=0)).astype(int)
                        x1, y1 = np.ceil(pts.max(axis=0)).astype(int)
                        top += 1
                        out[y0:y1, x0:x1] = top
                        added.append(top)
                    after = set(np.unique(out[out > 0]).tolist())
                    lab = out
                    results.append({"removed": sorted(before - after), "added": added,
                                    "merged": call.get("merge") or [], "split": split, "changed": []})
                except ValueError as refused:
                    if n == 0:
                        raise
                    error = str(refused)
                    break
            tifffile.imwrite(args["cells"], lab)
            exported = [args["cells"]]
            if args.get("nuclei"):
                tifffile.imwrite(args["nuclei"], lab)
                exported.append(args["nuclei"])
            ids = np.unique(lab[lab > 0])
            lines = ["CellID,X_centroid,Y_centroid,Area"]
            for i in ids:
                yy, xx = np.nonzero(lab == i)
                lines.append(f"{i},{xx.mean():.2f},{yy.mean():.2f},{yy.size}")
            Path(args["table"]).write_text("\n".join(lines) + "\n")
            (work / "seen.json").write_text(json.dumps(args))
            return {"store": str(store), "imported": imported, "results": results, "error": error,
                    "quantified": "update" if not imported else "full", "quantifyNote": None,
                    "cells": int(ids.size), "exported": exported}

        return fake_edit(args)
    # -- fine-tuning: a box's store is a folder holding its labels as .npy -------
    if op == "trainbox":
        x0, y0, x1, y1 = args["region"]
        store = Path(args["work"]) / "fake.masks.zarr"
        folder = store / "labels" / f"{args['label']}_cells"
        folder.mkdir(parents=True, exist_ok=True)
        np.save(folder / "lab.npy", labels(y1 - y0, x1 - x0))
        (folder / "origin.json").write_text(json.dumps([x0, y0]))
        (store / "trainbox.json").write_text(json.dumps(args))
        return {"store": str(store)}
    if op in ("trainobjects", "trainedit"):
        folder = Path(args["store"]) / "labels" / f"{args['label']}_cells"
        lab = np.load(folder / "lab.npy")
        ox, oy = json.loads((folder / "origin.json").read_text())
        if op == "trainedit":
            results = []
            for call in args.get("calls") or []:
                for i in call.get("delete") or []:
                    if not (lab == i).any():
                        raise ValueError(f"no object(s) [{i}]")
                    lab[lab == i] = 0
                for group in call.get("merge") or []:
                    for i in group[1:]:
                        lab[lab == i] = group[0]
                for poly in call.get("add") or []:
                    pts = np.asarray(poly)
                    ax0, ay0 = np.floor(pts.min(axis=0)).astype(int) - [ox, oy]
                    ax1, ay1 = np.ceil(pts.max(axis=0)).astype(int) - [ox, oy]
                    lab[ay0:ay1, ax0:ax1] = int(lab.max()) + 1
                results.append({"removed": [], "added": []})
            np.save(folder / "lab.npy", lab)
            return {"results": results}
        bx0, by0, bx1, by1 = args["box"]
        objects = []
        for i in np.unique(lab[lab > 0]).tolist():
            ys, xs = np.nonzero(lab == i)
            runs = [[int(y) + oy, int(xs[ys == y].min()) + ox, int(xs[ys == y].max()) + 1 + ox] for y in np.unique(ys)]
            inside = bool(xs.min() + ox >= bx0 and ys.min() + oy >= by0 and xs.max() + ox < bx1 and ys.max() + oy < by1)
            objects.append({"id": int(i), "runs": runs, "inside": inside})
        return {"cells": objects}
    raise ValueError(f"unknown op {op}")


def fake_pixel(args):
    """SCIMAP Pro's answer: the given size, else FAKE_ESTIMATE, else pixels."""
    if args.get("pixelSize"):
        return {"value": float(args["pixelSize"]), "source": "given", "units": "um"}
    if os.environ.get("FAKE_ESTIMATE"):
        return {"value": float(os.environ["FAKE_ESTIMATE"]), "source": "estimated", "units": "um"}
    return {"value": None, "source": "none", "units": "px"}


def serve():
    for line in sys.stdin:
        if not line.strip():
            continue
        request = json.loads(line)
        try:
            reply = {"id": request["id"], "ok": True, "result": handle(request["op"], request.get("args") or {})}
        except Exception as error:  # noqa: BLE001
            reply = {"id": request["id"], "ok": False, "error": str(error), "type": type(error).__name__}
        _OUT.write(json.dumps(reply) + "\n")
        _OUT.flush()


def run(folder):
    import tifffile

    folder = Path(folder)
    job = json.loads((folder / "job.json").read_text())
    status = {"state": "running", "stage": "segment", "pid": os.getpid(), "startedAt": time.time()}
    (folder / "status.json").write_text(json.dumps(status))
    if job.get("kind") == "train":
        for _ in range(int(os.environ.get("FAKE_RUN_SECONDS", "0")) * 10):
            if (folder / "CANCEL").exists():
                (folder / "result.json").write_text(json.dumps({"state": "cancelled", "files": {}}))
                return 0
            time.sleep(0.1)
        (folder / "job.seen.json").write_text(json.dumps(job))
        held = [b for b in job["boxes"] if b["heldOut"]]
        score = {"cells": {"f1": 0.62, "matched": 10, "missed": 4, "extra": 2}}
        after = {"cells": {"f1": 0.77, "matched": 12, "missed": 2, "extra": 1}}
        report = {"model": job["name"], "path": str(Path(job["modelsDir"]) / job["name"]), "parent": job["model"],
                  "improved": True if held else None, "before": score if held else {}, "after": after if held else {},
                  "steps": 300, "seconds": 1.0, "device": "cpu", "boxes": len(job["boxes"]) - len(held),
                  "heldOutBoxes": len(held), "objects": 40, "finalLoss": 0.1}
        (folder / "result.json").write_text(json.dumps({"state": "done", "files": {}, "report": report}))
        return 0
    for _ in range(int(os.environ.get("FAKE_RUN_SECONDS", "0")) * 10):
        if (folder / "CANCEL").exists():
            (folder / "result.json").write_text(json.dumps({"state": "cancelled", "files": {}}))
            return 0
        time.sleep(0.1)
    out = Path(job["outputDir"])
    out.mkdir(parents=True, exist_ok=True)
    from PIL import Image  # noqa: F401 - only to prove the env; tifffile writes

    size = int(os.environ.get("FAKE_SIZE", "128"))
    lab = labels(size, size)
    stem = job["tableStem"]
    def free(path):
        if job.get("replace") or not path.exists():
            return path
        n = 2
        stem_, suffix = path.name.split(".", 1)
        while (path.parent / f"{stem_}_{n}.{suffix}").exists():
            n += 1
        return path.parent / f"{stem_}_{n}.{suffix}"

    measuring = job.get("segment") is False
    if measuring:
        # A run given a mask: measure it, write the table alone.
        lab = np.asarray(tifffile.imread(job["cells"]))
        cells = nuclei = None
    else:
        cells = free(out / f"{stem}_cells.ome.tif")
        nuclei = free(out / f"{stem}_nuclei.ome.tif")
        tifffile.imwrite(cells, lab)
        tifffile.imwrite(nuclei, lab)
    ids = np.unique(lab[lab > 0])
    ys, xs = [], []
    for i in ids:
        yy, xx = np.nonzero(lab == i)
        ys.append(yy.mean()); xs.append(xx.mean())
    table = free(out / f"{stem}.{job['tableFormat']}")
    lines = ["CellID," + ",".join(job["markers"]) + ",X_centroid,Y_centroid,Area"]
    for i, x, y in zip(ids, xs, ys):
        lines.append(f"{i}," + ",".join("1.0" for _ in job["markers"]) + f",{x:.2f},{y:.2f},144")
    table.write_text("\n".join(lines) + "\n")
    (folder / "job.seen.json").write_text(json.dumps(job))
    files = {"cells": str(cells), "nuclei": str(nuclei), "table": str(table), "cells_count": int(ids.size),
             "markers": job["markers"], "pixel": fake_pixel(job)}
    if measuring:
        files = {"table": str(table), "cells_count": int(ids.size), "markers": job["markers"],
                 "inputCells": job["cells"], **({"inputNuclei": job["nuclei"]} if job.get("nuclei") else {})}
    status.update(state="done", stage="done", files=files)
    (folder / "status.json").write_text(json.dumps(status))
    (folder / "result.json").write_text(json.dumps({"state": "done", "files": files}))
    return 0


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--run":
        sys.exit(run(sys.argv[2]))
    serve()
