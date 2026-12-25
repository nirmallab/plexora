#!/usr/bin/env python3
"""cut_crops.py -- one small crop per patient of the Orion colorectal study, for the patients the tutorial bundle lacks.

    cut_crops.py <orion folder> <scimappro checkout> <out> [--jobs 5] [--only C01 ...]

<orion folder> holds inspect/ (clinical.csv, bucket.tsv) and select/regions.json (tools/tutorialData in the SCIMAP Pro
checkout makes both; its candidates are one clean window per patient, chosen by rule). Everything is read over range
requests: the image and mask tiles under the window, and only the rows of the cell table whose labels are in it (the
tables are sorted by label, so the first row is found by halving). About 30 MB a patient is kept. A crop that is there is left alone.
"""
import argparse, csv, io, json, sys, time, urllib.request
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

B = "https://lin-2023-orion-crc.s3.amazonaws.com/"


def get(key, a, b):
    for k in range(5):
        try:
            return urllib.request.urlopen(urllib.request.Request(B + key, headers={"Range": f"bytes={a}-{b}"}), timeout=120).read()
        except Exception:
            if k == 4:
                raise
            time.sleep(2 ** k)


def rows(key, size, lo, hi):
    """The table's rows with lo <= CellID <= hi, as text with its header."""
    head = get(key, 0, 4000).split(b"\n", 1)[0]

    def label(at):
        return int(get(key, at, at + 2000).split(b"\n")[1].split(b",")[0])

    def seek(want, a, b):       # a byte offset a little before the row of label `want`
        while b - a > 200_000:
            m = (a + b) // 2
            if label(m) < want:
                a = m
            else:
                b = m
        return a
    a, b = seek(lo, 0, size - 4000), min(size - 1, seek(hi, 0, size - 4000) + 400_000)
    body = get(key, a, b)
    body = body.split(b"\n", 1)[1]                                   # the first line is cut (or the header)
    return head + b"\n" + (body if b == size - 1 else body.rsplit(b"\n", 1)[0])


def cut(job):
    region, files, size, tools, out = job
    sys.path.insert(0, tools)
    import buildBundle as bb
    import numpy as np
    import pandas as pd
    t, i = time.time(), region["imageid"]
    x, y, n, px = region["x"], region["y"], region["size"], region["pixelSize"]
    out = Path(out)
    names = [s.strip() for s in urllib.request.urlopen(B + files["markers"], timeout=60).read().decode().splitlines() if s.strip()]
    handle, tiff = bb.openSlide(files["mask"])
    with handle, tiff:
        mask, kept = bb.dropCutCells(bb.window(tiff, y, x, n).squeeze())
    handle, tiff = bb.openSlide(files["image"])
    with handle, tiff:
        image = bb.sqrtGrid(bb.window(tiff, y, x, n))
    table = pd.read_csv(io.BytesIO(rows(files["table"], size, int(kept.min()), int(kept.max()))))
    table = table[table["CellID"].isin(kept)].reset_index(drop=True)
    if len(table) != len(kept):
        raise SystemExit(f"{i}: {len(kept)} cells in the mask, {len(table)} in the table")
    table["X_centroid"] -= x
    table["Y_centroid"] -= y
    # each row sits on its own cell
    r, c = table["Y_centroid"].round().astype(int).clip(0, n - 1), table["X_centroid"].round().astype(int).clip(0, n - 1)
    on = float(np.mean(mask[r, c] == table["CellID"]))
    if on < 0.9:
        raise SystemExit(f"{i}: only {on:.0%} of the rows sit on their own cell")
    bb.writeMask(out / f"{i}_mask.ome.tif", mask, px)
    bb.writeImage(out / f"{i}.ome.tif", image, names, px)
    table.to_csv(out / f"{i}.csv", index=False)               # last: its presence means the crop is whole
    return f"{i}: {len(table)} cells, {on:.0%} on their cell, {(out / f'{i}.ome.tif').stat().st_size / 1e6:.0f} MB, {time.time() - t:.0f} s", names


def main():
    p = argparse.ArgumentParser()
    p.add_argument("orion", type=Path); p.add_argument("scimappro", type=Path); p.add_argument("out", type=Path)
    p.add_argument("--jobs", type=int, default=5); p.add_argument("--only", nargs="*")
    p.add_argument("--regions", type=Path, help="another regions.json (second_regions.py)")
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    chosen = json.loads((a.regions or a.orion / "select/regions.json").read_text())
    have = {r["imageid"] for r in chosen["regions"]}
    bucket = {}
    for line in (a.orion / "inspect/bucket.tsv").read_text().splitlines():
        size, key = line.split("\t"); k = key.split("/")
        if len(k) == 3:
            kind = "image" if k[2].endswith(".ome.tiff") else "mask" if k[2].endswith("-mask.ome.tif") else "markers" if k[2] == "markers.csv" else "table" if k[2].endswith(".csv") else None
            if kind:
                bucket.setdefault(k[1], {})[kind] = (int(size), key)
    jobs = []
    for r in chosen["candidates"]:
        r = {**r, "imageid": r.get("imageid", r["patient"])}
        if r["imageid"] in have or (a.only and r["patient"] not in a.only) or (a.out / f"{r['imageid']}.csv").exists():
            continue
        f = bucket[r["folder"]]
        jobs.append((r, {k: v[1] for k, v in f.items()}, f["table"][0], str(a.scimappro / "tools/tutorialData"), str(a.out)))
    print(len(jobs), "crops to cut", flush=True)
    seen = set()
    with ProcessPoolExecutor(a.jobs) as pool:
        futures = [pool.submit(cut, j) for j in jobs]
        for f in futures:
            try:
                said, names = f.result(); seen.add(tuple(names)); print(said, flush=True)
            except BaseException as e:
                print("FAILED", type(e).__name__, e, flush=True)
    print("marker lists:", len(seen))


if __name__ == "__main__":
    main()
