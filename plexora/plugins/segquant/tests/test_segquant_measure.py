"""Measure a mask: no segmentation, a mask the person already has measured on the image.

Against the stand-in worker (fake_worker.py). What is tested is Plexora's
half: which files are accepted as a mask, the run SCIMAP Pro is given (the
table alone, no model), the pair attached to the project, and the person's
mask never rewritten, corrected, reverted away or deleted with the project.
"""

import hashlib
from pathlib import Path

import numpy as np
import tifffile

from plexora.plugins.segquant.server import jobs, project
from plexora.plugins.segquant.tests.test_segquant_routes import client, wait_attached  # noqa: F401 - fixture

SIZE = 256  # the fixture's image


def labels(size=SIZE):
    lab = np.zeros((size, size), dtype=np.uint32)
    n = 0
    for y in range(2, size - 14, 16):
        for x in range(2, size - 14, 16):
            n += 1
            lab[y:y + 12, x:x + 12] = n
    return lab


def write_mask(folder: Path, name="elsewhere_cells.tif", size=SIZE) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    tifffile.imwrite(path, labels(size))
    return path


def digest(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def check(c, path):
    return c.post("/plugins/segquant/api/mask_check", json={"datasource": "synth", "path": str(path)}).get_json()


def measure(c, **body):
    c.post("/settings/segquant", json={"tableFormat": "csv"})
    return c.post("/plugins/segquant/api/measure", json={"datasource": "synth", **body})


def measured(c, mask, **body):
    reply = measure(c, cells=str(mask), **body)
    assert reply.status_code == 200, reply.get_json()
    done = wait_attached(c, reply.get_json()["id"])
    assert done["state"] == "done", done
    assert done["attached"]["state"] == "attached", done
    return done


def test_the_mask_check_says_what_is_wrong(client, tmp_path):  # noqa: F811
    c, _ = client
    good = write_mask(tmp_path / "masks")
    assert check(c, good) == {"ok": True, "problem": None}
    small = write_mask(tmp_path / "masks", "small.tif", size=128)
    assert "must match its image pixel for pixel" in check(c, small)["problem"]
    assert "There is no file" in check(c, tmp_path / "gone.tif")["problem"]
    (tmp_path / "plain").mkdir()
    assert "a folder, not a mask" in check(c, tmp_path / "plain")["problem"]
    (tmp_path / "cells.csv").write_text("CellID\n1\n")
    assert "TIFF" in check(c, tmp_path / "cells.csv")["problem"]
    assert "full path" in check(c, "cells.tif")["problem"]


def test_measuring_a_mask_from_elsewhere_writes_the_table_alone_and_attaches_it(client, tmp_path):  # noqa: F811
    c, made = client
    mask = write_mask(tmp_path / "from_qupath")
    before = digest(mask)
    done = measured(c, mask)
    files = done["files"]
    assert done["kind"] == "measure"
    assert set(k for k in files if k in ("cells", "nuclei", "masks", "store")) == set()
    assert files["inputCells"] == str(mask)
    # The table goes beside the image, named after it; the mask stays where it was.
    assert Path(files["table"]).parent == Path(made["image_path"]).parent
    assert files["cells_count"] == int(labels().max())
    assert digest(mask) == before
    # Measuring is not segmenting: no model, the given mask.
    spec = jobs._read(jobs.root() / done["id"] / "job.json")  # noqa: SLF001
    assert spec["segment"] is False and spec["model"] is None and spec["cells"] == str(mask)
    from plexora.plugins.segquant.server import attach

    now = attach.current("synth")
    assert now["mask"] == str(mask)


def test_a_bad_mask_is_refused_before_anything_runs(client, tmp_path):  # noqa: F811
    c, _ = client
    small = write_mask(tmp_path, "small.tif", size=128)
    reply = measure(c, cells=str(small))
    assert reply.status_code == 400 and "pixel for pixel" in reply.get_json()["error"]
    reply = measure(c, cells="")
    assert reply.status_code == 400 and reply.get_json()["error"] == "Choose the cell mask to measure."
    good = write_mask(tmp_path)
    reply = measure(c, cells=str(good), nuclei=str(small))
    assert reply.status_code == 400 and reply.get_json()["error"].startswith("The nuclei mask:")
    assert not jobs.root().exists() or not any(jobs.root().iterdir())


def test_compartments_need_a_nuclei_mask(client, tmp_path):  # noqa: F811
    c, _ = client
    mask = write_mask(tmp_path)
    reply = measure(c, cells=str(mask), measure={"features": ["morphology", "compartments", "shape"]})
    spec = jobs._read(jobs.root() / reply.get_json()["id"] / "job.json")  # noqa: SLF001
    assert spec["features"] == ["morphology", "shape"]
    wait_attached(c, reply.get_json()["id"])
    nuclei = write_mask(tmp_path, "nuclei.tif")
    reply = measure(c, cells=str(mask), nuclei=str(nuclei), measure={"features": ["morphology", "compartments"]})
    spec = jobs._read(jobs.root() / reply.get_json()["id"] / "job.json")  # noqa: SLF001
    assert spec["features"] == ["morphology", "compartments"] and spec["nuclei"] == str(nuclei)
    wait_attached(c, reply.get_json()["id"])


def test_a_measured_mask_is_not_corrected_here(client, tmp_path):  # noqa: F811
    c, _ = client
    done = measured(c, write_mask(tmp_path))
    info = c.get(f"/plugins/segquant/api/edit/{done['id']}").get_json()
    assert info["editable"] is False
    assert "your own file" in info["reason"]


def test_revert_deletes_the_table_and_keeps_the_mask(client, tmp_path):  # noqa: F811
    c, _ = client
    mask = write_mask(tmp_path)
    before = digest(mask)
    done = measured(c, mask)
    plan = c.get(f"/plugins/segquant/api/jobs/{done['id']}/revert").get_json()
    assert [item["path"] for item in plan["delete"] if item["kind"] != "corrections"] == [done["files"]["table"]]
    reply = c.post(f"/plugins/segquant/api/jobs/{done['id']}/revert", json={"confirm": True})
    assert reply.status_code == 200, reply.get_json()
    assert not Path(done["files"]["table"]).exists()
    assert mask.exists() and digest(mask) == before


def test_deleting_the_project_keeps_the_measured_mask(client, tmp_path):  # noqa: F811
    c, _ = client
    mask = write_mask(tmp_path)
    done = measured(c, mask)
    body = c.post("/project/synth/delete").get_json()
    assert body["success"], body
    assert not Path(done["files"]["table"]).exists()
    assert str(mask) not in body["removed"]
    assert mask.exists()


def test_the_page_offers_the_projects_own_mask(client, tmp_path):  # noqa: F811
    c, made = client
    assert c.get("/plugins/segquant/api/project?datasource=synth").get_json()["mask"] is None
    mask = write_mask(Path(made["image_path"]).parent, "synth_cells.tif")
    measured(c, mask)
    info = c.get("/plugins/segquant/api/project?datasource=synth").get_json()
    assert info["mask"] == str(mask) and info["maskProblem"] is None
    out = c.post("/plugins/segquant/api/outputs", json={"datasource": "synth", "tableOnly": True}).get_json()
    assert list(out["files"]) == ["table"]
    # Measuring it again: the same mask, a second table beside the first (Keep both).
    first = c.get("/plugins/segquant/api/jobs?datasource=synth").get_json()["jobs"][0]["files"]["table"]
    again = measured(c, mask)
    assert again["files"]["table"] != first and Path(first).exists()
    assert c.get("/plugins/segquant/api/project?datasource=synth").get_json()["mask"] == str(mask)


def test_table_only_outputs_name_no_mask(tmp_path):
    out = project.outputs("p", str(tmp_path / "img.ome.tif"), fmt={"maskFormat": "both", "tableFormat": "h5ad"},
                          table_only=True)
    assert out["files"] == {"table": str(tmp_path / "img.h5ad")}


def _dataset(root, mask_for_second=True):
    from plexora.server.models import datasets as registry
    from tests.agent_fixtures import make_synthetic_project

    made = make_synthetic_project(root, "synth2", mask=False, table=False, size=SIZE, seed=1)
    make_synthetic_project(root, "synth3", mask=False, table=False, size=SIZE, seed=2)
    registry.create("trio", projects=["synth", "synth2", "synth3"])
    return made


def test_measure_on_the_dataset_reads_each_images_own_mask(client, tmp_path):  # noqa: F811
    from plexora import paths

    c, made = client
    _dataset(paths.data_root())
    # synth and synth2 get masks of their own (each by a Measure of one image); synth3 has none.
    mine = write_mask(tmp_path / "a", "synth_cells.tif")
    theirs = write_mask(tmp_path / "b", "synth2_cells.tif")
    measured(c, mine)
    reply = c.post("/plugins/segquant/api/measure", json={"datasource": "synth2", "cells": str(theirs)})
    wait_attached(c, reply.get_json()["id"])
    listing = c.get("/plugins/segquant/api/dataset_masks?datasource=synth").get_json()["images"]
    assert [(x["project"], x["mask"]) for x in listing] == [("synth", str(mine)), ("synth2", str(theirs)), ("synth3", None)]
    assert listing[2]["problem"] == "It has no mask."
    before = digest(mine), digest(theirs)

    batch = measure(c, scope="dataset", cells="ignored", nuclei="ignored",
                    measure={"features": ["morphology", "compartments"]}).get_json()
    assert batch["kind"] == "measure" and batch["dataset"]["name"] == "trio"
    assert [r["project"] for r in batch["runs"]] == ["synth", "synth2"]
    assert batch["skipped"] == [{"project": "synth3", "reason": "It has no mask."}]
    for run in batch["runs"]:
        done = wait_attached(c, run["id"], seconds=60)
        assert done["state"] == "done" and done["kind"] == "measure", done
    final = c.get(f"/plugins/segquant/api/batches/{batch['id']}").get_json()
    assert final["finished"] and final["state"] == "done"
    by_project = {r["project"]: r for r in final["runs"]}
    assert by_project["synth"]["files"]["inputCells"] == str(mine)
    assert by_project["synth2"]["files"]["inputCells"] == str(theirs)
    for run in final["runs"]:
        spec = jobs._read(jobs.root() / run["id"] / "job.json")  # noqa: SLF001
        # Each image's own mask and name; no nuclei, so no compartments.
        assert spec["nuclei"] is None and spec["features"] == ["morphology"] and spec["batch"] == batch["id"]
        assert Path(run["files"]["table"]).name.startswith(Path(spec["image"]).name.split(".")[0])
    assert (digest(mine), digest(theirs)) == before


def test_a_dataset_with_no_masks_is_refused(client):  # noqa: F811
    from plexora import paths

    c, _ = client
    _dataset(paths.data_root())
    reply = measure(c, scope="dataset")
    assert reply.status_code == 400
    body = reply.get_json()
    assert body["error"] == "No image of this dataset has a mask to measure."
    assert [x["project"] for x in body["skipped"]] == ["synth", "synth2", "synth3"]


def test_every_measurement_offered_is_one_scimap_pro_takes():
    """The page's switches, by SCIMAP Pro's own names: "polarity" was never one, and every such run failed."""
    import re
    from pathlib import Path

    from scimappro.im.quantify import FEATURE_GROUPS

    from plexora.plugins.segquant.server import routes

    pages = (Path(routes.__file__).parent.parent / "static" / "segquantPages.js").read_text(encoding="utf-8")
    block = pages[pages.index("const MEASURE = ["):]
    offered = re.findall(r'^\s+\["(\w+)"', block[:block.index("];")], re.M)
    assert "polarization" in offered and set(offered) <= set(FEATURE_GROUPS)
    assert routes._features({"features": ["morphology", "polarity"]}) == ["morphology", "polarization"]
    assert routes._features({}) == ["morphology"]


def test_reverting_a_measure_leaves_the_projects_own_mask_and_earlier_table(client, tmp_path):  # noqa: F811
    from plexora.plugins.segquant.server import attach

    c, _ = client
    mask = write_mask(tmp_path)
    first = measured(c, mask)
    again = measured(c, mask)
    assert again["attached"]["previous"] == {"mask": str(mask), "table": first["files"]["table"]}
    reply = c.post(f"/plugins/segquant/api/jobs/{again['id']}/revert", json={"confirm": True})
    assert reply.status_code == 200, reply.get_json()
    assert attach.current("synth")["mask"] == str(mask)
    assert Path(first["files"]["table"]).exists() and attach.current("synth")["table"]
