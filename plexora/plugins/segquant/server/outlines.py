"""A preview's labels drawn as an outline PNG the page lays over the image.

The worker leaves `cells.npy` / `nuclei.npy` (uint32, exactly the region, full
resolution). Core's viewer has one label layer and it belongs to the
project's mask, so a preview is a picture in image coordinates drawn by the
plugin's overlay, not a second mask.
"""

from __future__ import annotations

import io
from pathlib import Path

import numpy as np

COLOURS = {
    "cells": (56, 189, 248, 235),    # Signal Cyan
    "nuclei": (250, 204, 21, 220),   # amber
}


def boundaries(labels: np.ndarray) -> np.ndarray:
    """True on every pixel whose 4-neighbour belongs to another object (inner edge)."""
    edge = np.zeros(labels.shape, bool)
    a = labels
    diff = a[1:, :] != a[:-1, :]
    edge[1:, :] |= diff & (a[1:, :] != 0)
    edge[:-1, :] |= diff & (a[:-1, :] != 0)
    diff = a[:, 1:] != a[:, :-1]
    edge[:, 1:] |= diff & (a[:, 1:] != 0)
    edge[:, :-1] |= diff & (a[:, :-1] != 0)
    return edge


def render(folder: Path, targets=("cells", "nuclei")) -> bytes:
    from PIL import Image

    rgba = None
    for target in ("cells", "nuclei"):
        if target not in targets:
            continue
        path = Path(folder) / f"{target}.npy"
        if not path.exists():
            continue
        labels = np.load(path, mmap_mode="r")
        if rgba is None:
            rgba = np.zeros(labels.shape + (4,), np.uint8)
        rgba[boundaries(np.asarray(labels))] = COLOURS[target]
    if rgba is None:
        rgba = np.zeros((1, 1, 4), np.uint8)
    buffer = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buffer, format="PNG", optimize=False, compress_level=3)
    return buffer.getvalue()


def stats(folder: Path, pixel_size: float | None) -> dict:
    """Counts and median areas, the numbers under a preview."""
    out = {}
    for target in ("cells", "nuclei"):
        path = Path(folder) / f"{target}.npy"
        if not path.exists():
            continue
        labels = np.asarray(np.load(path, mmap_mode="r"))
        ids, counts = np.unique(labels[labels > 0], return_counts=True)
        entry = {"count": int(ids.size)}
        if ids.size:
            median = float(np.median(counts))
            entry["medianAreaPx"] = round(median, 1)
            if pixel_size:
                entry["medianAreaUm2"] = round(median * pixel_size * pixel_size, 1)
        out[target] = entry
    cells, nuclei = Path(folder) / "cells.npy", Path(folder) / "nuclei.npy"
    if cells.exists() and nuclei.exists():
        c = np.asarray(np.load(cells, mmap_mode="r"))
        n = np.asarray(np.load(nuclei, mmap_mode="r"))
        with_nucleus = np.unique(c[(c > 0) & (n > 0)])
        total = out.get("cells", {}).get("count", 0)
        out["cellsWithoutNucleus"] = int(max(total - with_nucleus.size, 0))
    return out
