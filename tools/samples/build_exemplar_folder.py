"""Build the example folder new users open in the first-run tour: exemplar-001 as four plain files.

    python tools/samples/build_exemplar_folder.py IMAGE MASK TABLE MARKERS OUT_DIR [--name exemplar-001]

IMAGE, MASK, TABLE and MARKERS are MCMICRO's exemplar-001 outputs (registration/exemplar-001.ome.tif,
segmentation/unmicst-exemplar-001/cell.ome.tif, quantification/exemplar-001--unmicst_cell.csv,
markers.csv). The tour has the user open the folder with the home page's Folder > Browse, so it shows
what their own data looks like: an image, its segmentation mask, its single-cell table and the marker
list, side by side. Written as

    OUT_DIR/<name>/<name>.ome.tif             the image, deflate-compressed, its own OME-XML kept
    OUT_DIR/<name>/<name>_cellMask.ome.tif    the cell mask, exact, deflate-compressed
    OUT_DIR/<name>/<name>.csv                 the single-cell table, as it is
    OUT_DIR/<name>/markers.csv                the marker list, in the image's channel order
    OUT_DIR/<name>.zip                        the folder, for hosting (plexora/samples.py pins it)

The channels are reordered so the first ones a new user sees show the tissue's structure (`--first`,
DNA_6, ECAD, CD45, SMA by default; MCMICRO's order puts ELANE second). The image is the only lossy part, as in a `.plexora` export's "Smaller images"
(plexora/server/utils/approximate_image.py): each pixel v is stored as round(sqrt(v))**2, within
sqrt(v) + 0.25 counts of v -- under its photon noise -- which roughly halves the deflated size. No
pyramid: Plexora makes its own on opening. It prints the zip's size and sha256 for the pin table.
Nothing is uploaded: `tools/browser_build/publish.py samples` does that, and only when asked.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
import zipfile
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read_markers(path: Path) -> list:
    """markers.csv's rows, in order (each a dict of its columns)."""
    import csv

    with open(path, newline="", encoding="utf-8") as handle:
        return [row for row in csv.DictReader(handle) if (row.get("marker_name") or "").strip()]


def channel_order(names: list, first: list) -> list:
    """Indices into `names`: the `first` markers in that order, then every other in its own order."""
    missing = [n for n in first if n not in names]
    if missing:
        raise SystemExit(f"--first names markers the image does not have: {', '.join(missing)}")
    head = [names.index(n) for n in first]
    return head + [i for i in range(len(names)) if i not in head]


def write_image(source: Path, dest: Path, order: list, names: list) -> None:
    import re

    import numpy as np
    import tifffile

    with tifffile.TiffFile(source) as tif:
        series = tif.series[0]
        description = tif.pages[0].description or ""
        data = series.levels[0].asarray()
    if data.dtype != np.uint16 or data.ndim != 3 or data.shape[0] != len(names):
        raise SystemExit(f"{source}: expected {len(names)} 16-bit channels, got {data.shape} {data.dtype}")
    q = np.rint(np.sqrt(data[order].astype(np.float32)))
    approx = np.minimum(q * q, 65535).astype(np.uint16)
    # A new OME-XML: the channels in their new order, by name, and the source's pixel size.
    size = re.search(r'PhysicalSizeX="([0-9.eE+-]+)"', description)
    metadata = {"axes": "CYX", "Channel": {"Name": [names[i] for i in order]}}
    if size:
        metadata.update(PhysicalSizeX=float(size.group(1)), PhysicalSizeY=float(size.group(1)),
                        PhysicalSizeXUnit="µm", PhysicalSizeYUnit="µm")
    tifffile.imwrite(dest, approx, tile=(512, 512), compression="zlib", compressionargs={"level": 9},
                     predictor=True, ome=True, metadata=metadata, software="Plexora sample")


def write_markers(rows: list, order: list, dest: Path) -> None:
    import csv

    fields = list(rows[0].keys())
    with open(dest, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for number, i in enumerate(order, start=1):
            row = dict(rows[i])
            if "channel_number" in row:
                row["channel_number"] = str(number)
            writer.writerow(row)


def write_mask(source: Path, dest: Path) -> None:
    import tifffile

    with tifffile.TiffFile(source) as tif:
        data = tif.series[0].levels[0].asarray()
        description = tif.pages[0].description or ""
    tifffile.imwrite(dest, data, tile=(512, 512), compression="zlib", compressionargs={"level": 9},
                     predictor=True, description=description.encode("utf-8"), metadata=None, software="Plexora sample")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    for name in ("image", "mask", "table", "markers"):
        parser.add_argument(name, type=Path)
    parser.add_argument("out_dir", type=Path)
    parser.add_argument("--name", default="exemplar-001")
    parser.add_argument("--first", default="DNA_6,ECAD,CD45,SMA",
                        help="markers to put first, in this order (the rest keep theirs): the channels a "
                             "new user sees first should show the tissue's structure")
    args = parser.parse_args(argv)
    for path in (args.image, args.mask, args.table, args.markers):
        if not path.is_file():
            parser.error(f"{path} is not a file")

    folder = args.out_dir / args.name
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    rows = read_markers(args.markers)
    names = [row["marker_name"].strip() for row in rows]
    order = channel_order(names, [n.strip() for n in args.first.split(",") if n.strip()])
    print("channels:", ", ".join(names[i] for i in order), flush=True)
    print("image ...", flush=True)
    write_image(args.image, folder / f"{args.name}.ome.tif", order, names)
    print("mask ...", flush=True)
    write_mask(args.mask, folder / f"{args.name}_cellMask.ome.tif")
    shutil.copyfile(args.table, folder / f"{args.name}.csv")
    write_markers(rows, order, folder / "markers.csv")

    archive = args.out_dir / f"{args.name}.zip"
    if archive.exists():
        archive.unlink()
    with zipfile.ZipFile(archive, "w") as zf:
        for path in sorted(folder.iterdir()):
            # The TIFFs are compressed already; the tables deflate well.
            method = zipfile.ZIP_STORED if path.suffix == ".tif" else zipfile.ZIP_DEFLATED
            zf.write(path, f"{args.name}/{path.name}", compress_type=method)
    for path in sorted(folder.iterdir()):
        print(f"  {path.name:34s} {path.stat().st_size / 1e6:7.1f} MB")
    size = archive.stat().st_size
    print(f"\n{archive}\n  bytes  {size}  ({size / 1e6:.1f} MB)\n  sha256 {sha256(archive)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
