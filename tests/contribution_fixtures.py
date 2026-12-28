"""A project whose every free text is personal, and a stand-in contribution
service on a loopback port, for the research contribution tests."""

from __future__ import annotations

import dataclasses
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

from tests.agent_fixtures import write_image_pyramid, write_mask_pyramid
from tests.helpers import ALL_CONFIRMED, csv_spec, image_spec, project

TERMS = "2026-12"
CELL = 96
PRIVATE_MARKER = "Zyxxara stain"
#: Every text of the user's in the session below; none may be in a bundle.
PERSONAL = ("quillfeather", "zyxxara", "mortimer", "oakhaven", "bexley", "tonsil of")


def scene(size, seed=0):
    """(image (3, size, size), labels, cells): a square cell in every 96 px."""
    rng = np.random.default_rng(seed)
    n = size // CELL
    block = np.zeros((CELL, CELL), bool)
    block[24:72, 24:72] = True
    labels = np.zeros((size, size), np.uint32)
    image = rng.integers(30, 60, (3, size, size)).astype(np.uint16)
    cells = []
    for k in range(n * n):
        row, column = divmod(k, n)
        at = (slice(row * CELL, (row + 1) * CELL), slice(column * CELL, (column + 1) * CELL))
        cd8, other = int(rng.lognormal(6, 0.8)), int(rng.lognormal(5, 0.5))
        labels[at][block] = k + 1
        for c, value in enumerate((3000, cd8, other)):
            image[c][at][block] = value
        cells.append((k + 1, column * CELL + 47.5, row * CELL + 47.5, 3000, cd8, other))
    return image, labels, cells


def make_project(root, name="quillfeather", *, size=2304, title="Mortimer study", folder="oakhaven",
                 mask=True, table=True, image=True):
    folder = root / f"_{folder}"
    folder.mkdir(parents=True, exist_ok=True)
    pixels, labels, cells = scene(size)
    channels = ("DAPI", "CD8", PRIVATE_MARKER)
    write_image_pyramid(folder / "bexley.ome.tif", pixels)
    if mask:
        write_mask_pyramid(folder / "bexley-mask.tif", labels)
    lines = ["CellID,X_centroid,Y_centroid," + ",".join(channels) + ",Bexley site"]
    lines += [",".join(map(str, cell)) + ",tonsil of Mortimer" for cell in cells]
    (folder / "bexley.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    record = project(name, dataset=csv_spec(folder / "bexley.csv", markers=channels, metadata=("Bexley site",))
                     if table else None,
                     segmentation=str(folder / "bexley-mask.tif") if mask else None,
                     image=image_spec(channels=channels, width=size, height=size,
                                      src=str(folder / "bexley.ome.tif")), confirmed=ALL_CONFIRMED)
    record = dataclasses.replace(record, title=title, image=dataclasses.replace(
        record.image, max_level=2, tile_width=128, tile_height=128))
    path = root / "config.json"
    config = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    config[name] = record.to_entry()
    path.write_text(json.dumps(config), encoding="utf-8")
    return name


def decide(name):
    """A gate moved, a private marker's gate accepted, a contrast, a QC
    verdict, and an outline redrawn."""
    from plexora import decisions

    decisions.suggest(name, "gating.gmm", "CD8", [300.0, 1e9], slot="gate", marker="CD8", seen=True, fraction=True)
    decisions.keep(name, "gate", "CD8", [600.0, 1e9])
    decisions.suggest(name, "gating.gmm", PRIVATE_MARKER, [150.0, 1e9], slot="gate", marker=PRIVATE_MARKER, seen=True)
    decisions.suggest(name, "contrast.auto", "CD8", [40.0, 3000.0], slot="contrast", marker="CD8", seen=True,
                      dist=decisions.sketch(np.arange(1000.0)))
    decisions.decided(name, "roi.magic", "tonsil of Mortimer", "adjusted",
                      value=decisions.outline([[1800, 1800], [1900, 1800], [1900, 1900], [1800, 1900]]),
                      kept=decisions.outline([[1810, 1800], [1900, 1800], [1900, 1880], [1810, 1880]]),
                      reason="outlines by Mortimer Quillfeather")
    # Whatever a later caller puts in a row's facts or reason stays home too.
    decisions.suggest(name, "contrast.auto", "DAPI", [1.0, 2.0], slot="contrast", marker="DAPI", seen=True,
                      facts={"confidence": "Mortimer", "note": "/Users/quillfeather/oakhaven"})


class FakeContributions:
    """Answers as workers/contrib does and keeps every request it was sent."""

    def __init__(self):
        self.requests, self.fail = [], {}
        service = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                service.requests.append({"method": self.command, "path": self.path, "body": body,
                                         "headers": dict(self.headers)})
                end = self.path.rsplit("/", 1)[-1]
                status, answer = service.fail.get(end) or {
                    "contributions": (201, {"id": f"c_{len(service.requests)}",
                                            "upload": {"token": "t0ken", "expires_at": 0}}),
                }.get(end, (200, {"ok": True}))
                said = json.dumps(answer).encode()
                self.send_response(status)
                if 300 <= status < 400:
                    self.send_header("Location", service.url + "/elsewhere")
                self.send_header("Content-Length", str(len(said)))
                self.end_headers()
                self.wfile.write(said)

            do_POST = do_PUT = do_GET = _answer

            def log_message(self, *args):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def of(self, end):
        return [r for r in self.requests if r["path"].rsplit("/", 1)[-1] == end]

    def stop(self):
        self._server.shutdown()
        self._server.server_close()
