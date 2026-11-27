"""Build the sample project that new users open from the home page and the tutorials: exemplar-001.

    python tools/samples/build_exemplar.py IMAGE MASK TABLE OUT_DIR [--markers markers.csv] [--name exemplar-001]

IMAGE, MASK and TABLE are MCMICRO's exemplar-001 outputs (registration/exemplar-001.ome.tif,
segmentation/unmicst-exemplar-001/cell.ome.tif, quantification/exemplar-001--unmicst_cell.csv). The
script imports them into a throwaway data root -- never the live install: the data root, the library
and the settings file are all redirected into a temporary folder -- and exports that one project with
Plexora's own `.plexora` export, as small as the export makes it:

- the image as `.approx` (the export's "Smaller images": each pixel restored within sqrt(v) + 0.25 counts,
  plexora/server/utils/approximate_image.py), the only lossy part;
- the mask and the cell table exact, deflated by the zip;
- no gates, regions, QC results or figures, so every tutorial starts from nothing.

It prints the file's size and sha256 for the pin table in plexora/samples.py. Nothing is uploaded:
`tools/browser_build/publish.py samples` does that, and only when asked.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sys
import tempfile
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def personal_strings(bundle: Path) -> list:
    """Which of this machine's home folder, user name and host name appear in the bundle's text
    members (its manifest and project entries): a published sample must name none of them."""
    import getpass
    import socket
    import zipfile

    needles = {"home folder": str(Path.home()), "user name": getpass.getuser(),
               "host name": socket.gethostname().split(".")[0]}
    found = []
    with zipfile.ZipFile(bundle) as archive:
        texts = [archive.read(info).decode("utf-8", "replace") for info in archive.infolist()
                 if info.filename.endswith(".json")]
    for what, needle in needles.items():
        if needle and len(needle) > 2 and any(needle in text for text in texts):
            found.append(what)
    return found


def classify(name: str, markers: list, table: Path) -> None:
    """Answer what each tool would otherwise ask on first open, as the requirements dialog would: the
    marker columns are the markers.csv names, every other column is metadata, and the table is one
    image. A sample that opens every tool without a question is one a tutorial can walk straight into."""
    import csv

    from plexora import app

    with open(table, newline="", encoding="utf-8") as handle:
        header = next(csv.reader(handle))
    metadata = [column for column in header if column not in markers]
    client = app.test_client()
    asked = set()
    for tool in ("gating", "cell_explorer", "qc", "roi", "figure_builder"):
        needs = client.get(f"/{name}/tools/{tool}/requirements").get_json() or {}
        for group in ("missing", "confirm", "optional"):
            for item in needs.get(group) or []:
                asked.add(item.get("key"))
    asked.discard(None)
    answer = client.post(f"/{name}/requirements", json={
        "columns": {"markers": markers, "metadata": metadata}, "single_image": True,
        "confirm": sorted(asked), "tool": "gating"}).get_json() or {}
    if not answer.get("success", True):
        raise SystemExit(f"the column answers were refused: {answer.get('error')}")
    for tool in ("gating", "cell_explorer", "qc", "roi"):
        needs = client.get(f"/{name}/tools/{tool}/requirements").get_json() or {}
        left = [item.get("key") for group in ("missing", "confirm") for item in needs.get(group) or []]
        if left:
            raise SystemExit(f"{tool} would still ask for {left}")
    print(f"  columns classified: {len(markers)} markers, {len(metadata)} metadata; tools open without asking",
          flush=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("image", type=Path)
    parser.add_argument("mask", type=Path)
    parser.add_argument("table", type=Path)
    parser.add_argument("out_dir", type=Path)
    parser.add_argument("--name", default="exemplar-001")
    parser.add_argument("--markers", type=Path, default=None,
                        help="MCMICRO's markers.csv: its marker_name column names the channels, in order.")
    parser.add_argument("--keep", action="store_true", help="Keep the throwaway data root (for checking).")
    args = parser.parse_args(argv)
    for path in (args.image, args.mask, args.table):
        if not path.is_file():
            parser.error(f"{path} is not a file")

    # Under /tmp, not the per-user temp folder: the bundle records where its images were found, as a hint
    # for the importing computer, and a public file must not carry this machine's paths or user name.
    work = Path(tempfile.mkdtemp(prefix="plexora-sample-", dir="/tmp" if Path("/tmp").is_dir() else None))
    os.environ["PLEXORA_DATA_PATH"] = str(work / "data")
    os.environ["PLEXORA_LIBRARY_PATH"] = ""
    from plexora import paths

    paths.settings_path = lambda: work / "settings.json"
    paths.reset()
    # The inputs, copied under neutral names: their paths are recorded in the bundle (see above).
    staged = work / args.name
    inputs = []
    for path, sub in ((args.image, "registration"), (args.mask, "segmentation"), (args.table, "quantification")):
        (staged / sub).mkdir(parents=True, exist_ok=True)
        inputs.append(staged / sub / path.name)
        shutil.copyfile(path, inputs[-1])
    try:
        from plexora.server.models import bundles
        from plexora.server.models import import_sample as importer
        from plexora.server.models import sources

        # The bundle names the computer that made it (`bundle.app.at`, and per image where it was seen);
        # a published sample names none.
        sources.app_key = lambda: "plexora-sample"

        print(f"importing into {work} ...", flush=True)
        result = importer.import_sample([str(p) for p in inputs],
                                        answers={}, name=args.name)
        name = result["name"]
        print(f"  project {name!r}", flush=True)
        if args.markers:
            import csv

            from plexora.datasource import rename_channels

            with open(args.markers, newline="", encoding="utf-8") as handle:
                markers = [row["marker_name"].strip() for row in csv.DictReader(handle) if row.get("marker_name")]
            rename_channels(name, markers)
            print(f"  channels named: {', '.join(markers)}", flush=True)
            classify(name, markers, inputs[2])
        args.out_dir.mkdir(parents=True, exist_ok=True)
        dest = args.out_dir / f"{args.name}.plexora"
        if dest.exists():
            dest.unlink()
        print("exporting ...", flush=True)
        done = bundles.export([name], dest, include={"images": True, "approximate": True}, record=False)
        leaks = personal_strings(dest)
        if leaks:
            dest.unlink()
            raise SystemExit(f"the bundle named this machine ({', '.join(leaks)}); nothing was written")
        size = dest.stat().st_size
        digest = sha256(dest)
        print(f"\n{dest}\n  bytes  {size}  ({size / 1e6:.1f} MB)\n  sha256 {digest}")
        members = (done.get("manifest") or {}).get("projects") or []
        for project in members:
            print(f"  project {project.get('name')}: {len(project.get('refs') or [])} file references")
        return 0
    finally:
        if args.keep:
            print(f"kept {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
