"""The demo folder of build_demo_data.sh, from the flat files of GEO GSE234713 (Garrido-Trigo et al., Nat Commun 2023,
CC BY 4.0): CosMx spatial RNA of nine colon samples, one a patient: three healthy, three Crohn's disease, three
ulcerative colitis. Run with python -I; reads csv.gz only.

    demo_data.py <source folder> <demo folder> <scimappro folder>

For each patient: Colon/<name>.h5ad (raw counts of the 980 genes, the negative probes set aside by sm.io.readCosmx, the
study's own cell types, put into 15), Images/<name>.ome.tif and Images/<name>_mask.ome.tif.

THE PICTURE IS DRAWN, NOT PHOTOGRAPHED. The study's microscope images are in 28 GB archives. Here each cell's outline
(the study's own) is filled with the mean stain the study measured in it: DNA, PanCK, CD45 and CD3."""
import sys
from pathlib import Path
src, out, scimap = map(Path, sys.argv[1:4]); only = sys.argv[4:]
sys.path.insert(0, str(scimap))
import csv, re, shutil, tempfile                                                                    # noqa: E401,E402
import numpy as np                                                                                  # noqa: E402
import pandas as pd                                                                                 # noqa: E402
import tifffile                                                                                     # noqa: E402
from PIL import Image, ImageDraw                                                                    # noqa: E402
Image.MAX_IMAGE_PIXELS = None

SCALE = 0.5                      # half resolution
UM = 0.18 / SCALE                # the study's read-me: 0.18 um a pixel
NAMES = {"HC": "Healthy", "CD": "Crohns", "UC": "Colitis"}
SAID = {"HC": "Healthy", "CD": "Crohn's disease", "UC": "Ulcerative colitis"}
TYPES = {
    "Epithelial cell": ["BEST4 OTOP2", "Colonocytes", "Cycling TA", "Enteroendocrine", "Epithelium Ribhi", "Goblet",
                        "Paneth-like", "Secretory progenitor", "Tuft cells"],
    "B cell": ["B cell", "GC B cell", "Memory B cell", "Naïve B cell", "Cycling cells"],
    # Two kinds of plasma cell: IgA, as in a healthy gut, and IgG, nearly all of them (96%) in the inflamed ones
    "IgA plasma cell": ["PC  immediate early response", "PC IgA", "PC IgA IgM", "PC IgA heat shock"],
    "IgG plasma cell": ["PC IgG"],
    "T cell": ["CD4", "CD8", "DN", "Cycling T cells", "ILC4", "MAIT", "MT T cells", "NK", "Ribhi T cells",
               "T cells CCL20", "Tregs", "gd IEL"],
    "Macrophage": ["M0", "M1", "M2", "Macrophage NRG1", "Inflammatory monocytes", "Cycling myeloid"],
    "Neutrophil": ["N1", "N2", "N3"], "Eosinophil": ["Eosinophils"], "Mast cell": ["Mast"], "Dendritic cell": ["DCs"],
    "Fibroblast": ["S1", "S2a", "S2b", "S3", "Fibroblasts", "FRCs"],
    "Inflammatory fibroblast": ["Inflammatory fibroblasts"],
    "Smooth muscle": ["Myofibroblasts", "Pericytes"], "Endothelial cell": ["Endothelium"], "Glia": ["Glia"]}
KIND = {fine: kind for kind, fines in TYPES.items() for fine in fines}


def pyramid(path, planes, channels=None, dtype=np.uint16):
    levels = [planes]
    while max(levels[-1].shape[-2:]) > 1024:
        a = levels[-1]; h, w = a.shape[-2] // 2 * 2, a.shape[-1] // 2 * 2
        a = a[..., :h, :w]
        levels.append(a[..., ::2, ::2] if channels is None else
                      (a[..., ::2, ::2].astype(np.uint32) + a[..., 1::2, ::2] + a[..., ::2, 1::2] + a[..., 1::2, 1::2])
                      .__floordiv__(4).astype(dtype))
    meta = {"axes": "CYX" if channels else "YX", "PhysicalSizeX": UM, "PhysicalSizeXUnit": "µm", "PhysicalSizeY": UM,
            "PhysicalSizeYUnit": "µm", **({"Channel": {"Name": channels}} if channels else {})}
    keep = dict(tile=(512, 512), compression="zlib", photometric="minisblack")
    with tifffile.TiffWriter(path, bigtiff=True, ome=True) as f:
        f.write(levels[0], subifds=len(levels) - 1, metadata=meta, **keep)
        for a in levels[1:]:
            f.write(a, subfiletype=1, metadata=None, **keep)


def main():
    import scimappro as sm
    (out / "Colon").mkdir(parents=True, exist_ok=True); (out / "Images").mkdir(exist_ok=True)
    notes = pd.read_csv(src / "GSE234713_CosMx_annotation.csv.gz")
    notes = notes[notes["SingleR2"].notna()]             # a few cells the study left without a type
    notes[["s", "cell", "fov"]] = notes["id"].str.rsplit("_", n=2, expand=True)
    rows = []
    for exprs in sorted(src.glob("*_exprMat_file.csv.gz")):
        gsm, code = re.match(r"(GSM\d+)_(\w\w_\w)_", exprs.name).groups()
        group, letter = code.split("_"); name = f"{NAMES[group]}_{letter.upper()}"
        rows.append([name, name, SAID[group], "Healthy" if group == "HC" else "IBD", code])
        if only and name not in only:
            continue
        with tempfile.TemporaryDirectory() as t:
            for kind in ("exprMat", "metadata"):
                shutil.copy(src / f"{gsm}_{code}_{kind}_file.csv.gz", t)
            a = sm.io.readCosmx(t, imageId=name, useSpatialdata=False, pixelSize=0.18, verbose=False, progress=False)
        meta = pd.read_csv(src / f"{gsm}_{code}_metadata_file.csv.gz")
        meta.index = meta["fov"].astype(str) + "_" + meta["cell_ID"].astype(str)
        mine = notes[notes["s"] == code]; mine.index = mine["fov"] + "_" + mine["cell"]
        # The study's quality control: the cells it gave a type.
        a = a[a.obs_names.isin(mine.index)].copy()
        meta, mine = meta.loc[a.obs_names], mine.loc[a.obs_names]
        x, y = meta["CenterX_global_px"].to_numpy(), meta["CenterY_global_px"].to_numpy()
        poly = pd.read_csv(src / f"{gsm}_{code}.csv.gz")
        poly = poly[(poly["fov"].astype(str) + "_" + poly["cellID"].astype(str)).isin(a.obs_names)]
        x0, y0 = poly["x_global_px"].min() - 200, poly["y_global_px"].min() - 200
        w = int((poly["x_global_px"].max() - x0 + 200) * SCALE) // 16 * 16 + 16
        h = int((poly["y_global_px"].max() - y0 + 200) * SCALE) // 16 * 16 + 16
        fine = mine["SingleR2"].str.strip().to_numpy()
        a.obs = pd.DataFrame({
            "CellID": np.arange(1, a.n_obs + 1), "X_centroid": (x - x0) * SCALE, "Y_centroid": (y - y0) * SCALE,
            "imageid": pd.Categorical([name] * a.n_obs), "fov": a.obs["fov"].astype(str).astype("category").to_numpy(),
            "Area": meta["Area"].to_numpy() * SCALE ** 2,
            "cell_type": pd.Categorical([KIND[f] for f in fine], categories=sorted(TYPES)),
            "study_type": pd.Categorical([re.sub(" +", " ", f) for f in fine]),
            **({"control_counts": a.obs["control_counts"].to_numpy()} if "control_counts" in a.obs else {})},
            index=[f"{name}_{i}" for i in a.obs_names])
        a.uns["scimappro"]["spatial"]["microns_per_unit"] = UM
        a.write_h5ad(out / f"Colon/{name}.h5ad", compression="gzip")
        # -- the cells, drawn: label by label, then each label its measured stain
        img = Image.new("I", (w, h)); draw = ImageDraw.Draw(img)
        label = dict(zip(meta["fov"].astype(str) + "_" + meta["cell_ID"].astype(str), range(1, a.n_obs + 1)))
        px = ((poly["x_global_px"].to_numpy() - x0) * SCALE).round().astype(int)
        py = ((poly["y_global_px"].to_numpy() - y0) * SCALE).round().astype(int)
        key = (poly["fov"].astype(str) + "_" + poly["cellID"].astype(str)).to_numpy()
        starts = np.flatnonzero(np.r_[True, key[1:] != key[:-1]]); ends = np.r_[starts[1:], len(key)]
        for s, e in zip(starts, ends):
            if e - s >= 3:
                draw.polygon(list(zip(px[s:e].tolist(), py[s:e].tolist())), fill=label[key[s]])
        mask = np.asarray(img).astype(np.uint32)
        inside = mask > 0                                    # a dark line between two cells that touch
        for axis in (0, 1):
            d = np.diff(mask.astype(np.int64), axis=axis) != 0
            inside &= ~np.pad(d, [(0, 1) if k == axis else (0, 0) for k in (0, 1)])
        stains = ["DAPI", "PanCK", "CD45", "CD3"]
        planes = np.zeros((4, h, w), np.uint16)
        for c, s in enumerate(stains):
            value = np.r_[0, meta[f"Mean.{s}"].to_numpy()].clip(0, 65535).astype(np.uint16)
            planes[c] = np.where(inside, value[mask], 0)
        pyramid(out / f"Images/{name}.ome.tif", planes, ["DNA", "PanCK", "CD45", "CD3"])
        pyramid(out / f"Images/{name}_mask.ome.tif", mask, None, np.uint32)
        got = mask[a.obs["Y_centroid"].astype(int), a.obs["X_centroid"].astype(int)] == a.obs["CellID"].to_numpy()
        print(f"{name}: {a.n_obs:,} cells, {a.n_vars} genes, {w} x {h}, {got.mean():.1%} on their own cell", flush=True)
    order = {"HC": 0, "CD": 1, "UC": 2}
    with open(out / "patients.csv", "w", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows(
            [["image", "patient", "Diagnosis", "Group", "Study name"], *sorted(rows, key=lambda r: (order[r[4][:2]], r[0]))])


if __name__ == "__main__":
    main()
