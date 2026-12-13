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
        np.save(out / "cells.npy", lab)
        if args.get("target") in ("nuclei", "both", "auto", None):
            nuc = lab.copy()
            nuc[::2, :] = np.where(nuc[::2, :] > 0, nuc[::2, :], 0)
            np.save(out / "nuclei.npy", nuc)
        (out / "args.json").write_text(json.dumps(args))
        return {"region": [x0, y0, x1, y1], "objects": int(lab.max()), "targets": {}, "seconds": 0.01,
                "tilesComputed": 1, "tilesReused": 0, "pixel": fake_pixel(args)}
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
    status.update(state="done", stage="done", files=files)
    (folder / "status.json").write_text(json.dumps(status))
    (folder / "result.json").write_text(json.dumps({"state": "done", "files": files}))
    return 0


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--run":
        sys.exit(run(sys.argv[2]))
    serve()
