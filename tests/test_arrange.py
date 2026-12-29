"""A scanned folder arranged into a dataset (`plexora.server.models.arrange`):
masks paired by where the cells sit, a sample sheet's rows, corrected columns,
and what a stand-in for BioCognia Intelligence may and may not change."""

import json
import re

import numpy as np
import pytest
import tifffile

import plexora
from plexora.ai import arranging, credits
from plexora.ai.harness.gateway import GatewayClient, TokenSource
from plexora.server.models import arrange, dataset_build, dataset_scan, datasets, layer_jobs, sample_sheet
from plexora.server.models.project import Project
from tests.ai_harness_fixtures import FakeGateway
from tests.helpers import use_data_root
from tests.test_dataset_scan_routes import _poll, _scan

SIDE = 240


def _cells(seed):
    """A mask of small cells, nowhere near a grid, and the middle of each."""
    rng = np.random.default_rng(seed)
    mask, middles = np.zeros((SIDE, SIDE), np.uint16), []
    while len(middles) < 121:
        x, y = (int(v) for v in rng.integers(4, SIDE - 4, 2))
        if mask[y - 4:y + 5, x - 4:x + 5].any():
            continue
        middles.append((x, y))
        mask[y - 3:y + 4, x - 3:x + 4] = len(middles)
    return mask, middles


def study(root, *, cores=4, masks=("deep", "north", "pale"), sheet="Core,Patient,Time (months)\n",
          own_names=False, table="measurements.csv"):
    """Images `MEL_core1…`, masks named after nothing (the first core's is the
    LAST in name order), one table of every core's cells, a sheet."""
    (root / "scans").mkdir(parents=True)
    (root / "seg").mkdir()
    rows = ["imageid,X_centroid,Y_centroid,CD3,CD20,Glare"]
    named = sorted(masks, reverse=True)
    for k in range(1, cores + 1):
        mask, middles = _cells(k)
        tifffile.imwrite(root / "scans" / f"MEL_core{k}.ome.tif", np.random.default_rng(k).integers(
            0, 4000, (3, SIDE, SIDE), dtype=np.uint16), photometric="minisblack", metadata={"axes": "CYX"})
        if k <= len(named):
            name = f"MEL_core{k}_mask" if own_names else named[k - 1]
            tifffile.imwrite(root / "seg" / f"{name}.tif", mask)
        rows += [f"MEL_core{k},{x},{y},{x % 7}.5,{y % 5}.5,1.0" for x, y in middles]
    if table:
        (root / table).write_text("\n".join(rows) + "\n", encoding="utf-8")
    if sheet:
        (root / "samples.csv").write_text(sheet + "".join(
            f"Core {k},P0{(k + 1) // 2},{k * 3}\n" for k in range(1, cores + 1)), encoding="utf-8")
    return root


@pytest.fixture
def client(tmp_path, monkeypatch):
    use_data_root(monkeypatch, tmp_path / "root")
    (tmp_path / "root" / "config.json").write_text("{}", encoding="utf-8")
    dataset_scan.forget()
    dataset_build.forget()
    credits.forget()
    yield plexora.app.test_client()
    for owner, task_id in layer_jobs.running_tasks():
        if owner in (dataset_scan.TASK_OWNER, dataset_build.TASK_OWNER, arrange.TASK_OWNER):
            layer_jobs.stop_task(owner, task_id)
    dataset_scan.forget()
    dataset_build.forget()
    credits.forget()


@pytest.fixture
def model(monkeypatch):
    """`model(answer)`: BioCognia Intelligence is `answer(text sent)`; its calls are returned."""
    held = []

    def start(answer, **kw):
        def brain(_packet, body):
            said = answer(body["request"]["messages"][-1]["content"][0]["text"])
            return {**{k: [] for k in ("masks", "tables", "details", "columns", "leave_out", "because")},
                    "sheet": None, "dataset_name": None, "reply": "", **said}

        gateway = FakeGateway(brain, **kw)
        gateway.__enter__()
        held.append(gateway)
        monkeypatch.setattr(credits, "_payers", [credits.Payer("test", lambda: True, lambda: GatewayClient(
            gateway.url, tokens=TokenSource("BIOCAI1.test"), sleep=lambda s: None, max_attempts=2))])
        return gateway

    yield start
    for gateway in held:
        gateway.__exit__()


def _arrange(client, token, **body):
    response = client.post(f"/datasets/scan/{token}/arrange", json=body)
    assert response.status_code == 202, response.get_json()
    return _poll(client, f"/datasets/scan/{token}", lambda b: b["arrange"]["status"] != "pending")


def _masks(body):
    return {p["name"]: (p["mask"] or {}).get("name") for p in body["projects"]}


# -- the rules --------------------------------------------------------------------------


def test_masks_named_after_nothing_are_paired_by_where_the_cells_sit(client, tmp_path, model):
    gateway = model(lambda text: pytest.fail("nothing is left to ask"))
    token, body = _scan(client, study(tmp_path / "s"))
    assert set(_masks(body).values()) == {None} and not body["arrange"]["read"]
    body = _arrange(client, token)
    assert _masks(body) == {"MEL_core1": "pale.tif", "MEL_core2": "north.tif", "MEL_core3": "deep.tif",
                            "MEL_core4": None}
    assert body["projects"][0]["mask"]["by"] == "cells" and body["projects"][0]["mask"]["reasons"] == [
        "its cells sit on it"]
    said = body["arrange"]
    assert said["status"] == "ready" and said["needs"] == [] and gateway.calls == []
    assert [n["say"] for n in said["notes"]] == [
        "Masks: matched by where the cells sit.", "Cells sit on their mask in all 3.",
        "Sample details: from samples.csv, by its column Core.", "MEL_core4 has no mask. It can go in without one."]
    [table] = said["tables"]
    assert table["cell_id"] == {"from": "mask", "column": None, "on_mask": 3, "checked": 3}
    assert table["cells"] == 4 * 121 and said["projects"][body["projects"][0]["id"]] == {"cells": 121, "on_mask": 1.0}


def test_a_sheet_of_samples_is_no_cell_table_and_its_columns_are_the_samples_details(client, tmp_path):
    token, body = _scan(client, study(tmp_path / "s"))
    assert body["unassigned"] and all(u["kind"] == "mask" for u in body["unassigned"])
    assert body["unrecognised"] == [] and body["arrange"]["sheets"][0]["name"] == "samples.csv"
    samples = _arrange(client, token, ask=False)["arrange"]["samples"]
    # A name the data can hold: "Time (months)" as a column of cells.
    assert samples["columns"] == ["Patient", "Time months"]
    assert [samples["rows"][p["id"]]["Patient"] for p in body["projects"]] == ["P01", "P01", "P02", "P02"]


def test_a_sheet_whose_images_are_named_by_a_column_of_any_name(client, tmp_path):
    root = study(tmp_path / "s", sheet=None)
    (root / "samples.csv").write_text("Position,Patient,Time\nA-1,P01,pre\nA-2,P01,post\nA-3,P02,pre\nB-1,P02,post\n",
                                      encoding="utf-8")
    token, _body = _scan(client, root)
    said = _arrange(client, token, ask=False)["arrange"]
    assert said["sheets"][0]["columns"] == ["Position", "Patient", "Time"] and said["sheet"] is None
    assert said["needs"] == ["sheet"]


def test_a_short_table_of_cells_is_not_a_sheet():
    cells = {"columns": ["Patient", "Phenotype", "CD3"], "rows": [["P01", "T cell", "4"], ["P01", "B cell", "2"], ["P01", "B cell", "1"]]}
    assert not sample_sheet.names_samples(cells)


def test_an_excel_sheet_is_read_and_another_workbook_is_passed_by(client, tmp_path):
    from openpyxl import Workbook

    root = study(tmp_path / "s", sheet=None)
    for name, rows in (("samples.xlsx", [["Sample", "Arm"], ["MEL_core1", "A"], ["MEL_core2", "B"], ["MEL_core3", "A"]]),
                       ("budget.xlsx", [["Item", "Cost"], ["Stain", 4], ["Stain", 5]])):
        book = Workbook()
        for row in rows:
            book.active.append(row)
        book.save(root / name)
    token, _body = _scan(client, root)
    said = _arrange(client, token, ask=False)
    assert [s["name"] for s in said["arrange"]["sheets"]] == ["samples.xlsx"] and said["unrecognised"] == []
    assert [r.get("Arm") for r in said["arrange"]["samples"]["rows"].values()] == ["A", "B", "A", None]
    assert "Not in samples.xlsx: MEL_core4." in [n["say"] for n in said["arrange"]["notes"]]
    assert said["arrange"]["needs"] == ["sheet"]


@pytest.mark.parametrize("text, column", [
    ("core,arm\n1,A\n2,B\n", "core"),            # the images are ..._core1, ..._core2
    ("patient,arm\n1,A\n2,B\n", None),           # a patient's number is not a core's
    ("core,arm\n1,A\n1,B\n", None),              # two rows for one core
    ("file,arm\nT_core1.ome.tif,A\nT_core2.ome.tif,B\n", "file"),
])
def test_a_bare_number_names_an_image_only_by_what_it_counts(tmp_path, text, column):
    (tmp_path / "s.csv").write_text(text, encoding="utf-8")
    found = sample_sheet.match(sample_sheet.read(tmp_path / "s.csv"), {k: [f"T_core{k}"] for k in (1, 2)})
    assert (found or {}).get("key") == column


def test_a_small_cell_table_is_never_taken_for_a_sheet(tmp_path):
    for i, text in enumerate(("imageid,CD3,CD8\nA,1,2\nA,3,4\n", "CellID,CD3\n1,5\n2,6\n", "DNA,CD3\n1,2\n",
                              "sample,X_centroid,Y_centroid\na,1,2\n")):
        path = tmp_path / f"{i}.csv"
        path.write_text(text, encoding="utf-8")
        assert sample_sheet.sheet_at(path) is None, text


def test_single_files_are_arranged_as_a_folder_is(client, tmp_path):
    root = study(tmp_path / "s")
    paths = [str(root / "scans" / "MEL_core1.ome.tif"), str(root / "seg" / "pale.tif"), str(root / "measurements.csv")]
    response = client.post("/datasets/scan", json={"paths": paths})
    token = response.get_json()["token"]
    _poll(client, f"/datasets/scan/{token}", lambda b: not b["pending"])
    body = _arrange(client, token, ask=False)
    assert _masks(body) == {"MEL_core1": "pale.tif"} and body["counts"]["images"] == 1
    # And the folder itself, added later, is read whole.
    client.post("/datasets/scan", json={"paths": [str(root)], "token": token})
    body = _poll(client, f"/datasets/scan/{token}", lambda b: not b["pending"])
    assert body["counts"]["images"] == 4


# -- what is made ---------------------------------------------------------------------------


def test_the_dataset_keeps_the_details_and_the_projects_the_columns(client, tmp_path):
    token, body = _scan(client, study(tmp_path / "s", cores=2, masks=("deep", "pale")))
    _arrange(client, token, ask=False)
    table = body["projects"][0]["table"]["path"]
    fixed = client.post(f"/datasets/scan/{token}/plan", json={"columns": {table: {"markers": ["CD3", "CD20"]}}})
    [reading] = fixed.get_json()["arrange"]["tables"]
    assert reading["markers"] == ["CD3", "CD20"] and "Glare" in reading["read_as"] and reading["by"] == "user"
    assert _masks(fixed.get_json())["MEL_core1"] == "pale.tif"  # correcting columns keeps the pairs
    assert client.post(f"/datasets/scan/{token}/create", json={"name": "Study"}).status_code == 202
    made = _poll(client, f"/datasets/scan/{token}/create", lambda b: b["status"] != "pending")
    assert made["counts"]["created"] == 2, made
    held = datasets.find_by_name("Study").meta
    assert held["samples"] == {"key": "imageid", "columns": ["Patient", "Time months"], "rows": {
        "MEL_core1": {"Patient": "P01", "Time months": "3"}, "MEL_core2": {"Patient": "P01", "Time months": "6"}}}
    assert "arranged_by_ai" not in held["source"]
    project = Project.find("MEL_core1")
    assert list(project.dataset.columns.markers) == ["CD3", "CD20"] and "Glare" in project.dataset.columns.metadata
    assert (project.dataset.derived["tidy"]["cell_id"]["from"], project.dataset.roles.cell_id) == ("mask", "CellID")


def test_a_person_chooses_the_sheets_column_or_leaves_the_sheet_out(client, tmp_path):
    root = study(tmp_path / "s", sheet=None)
    (root / "who.csv").write_text("Case,Slide,Arm\nA1,MEL_core1,x\nA2,MEL_core2,y\nA3,,z\n", encoding="utf-8")
    token, _body = _scan(client, root)
    assert _arrange(client, token, ask=False)["arrange"]["sheet"]["key"] == "Slide"
    refused = client.post(f"/datasets/scan/{token}/plan", json={"sheet": {"key": "Case"}})
    assert refused.status_code == 400 and "No image here is named" in refused.get_json()["error"]
    off = client.post(f"/datasets/scan/{token}/plan", json={"sheet": {"off": True}}).get_json()["arrange"]
    assert off["sheet"] is None and off["samples"]["columns"] == [] and "sheet" not in off["needs"]
    back = client.post(f"/datasets/scan/{token}/plan", json={"sheet": {"key": "Slide"}}).get_json()["arrange"]
    assert back["sheet"]["by"] == "user" and back["sheet"]["matched"] == 2


# -- BioCognia Intelligence --------------------------------------------------------------------


def test_what_the_rules_leave_open_is_asked_once_with_names_and_no_cells(client, tmp_path, model):
    """No table, so no cells to go by: the order of the names is all there is."""
    def answer(text):
        assert re.search(r"^OPEN: masks, sheet$", text, re.M) and "NOTE: masks are in core order" in text
        assert "M1 seg/a.tif 240x240" in text and "3 | c | P02 | 9" in text
        assert str(tmp_path) not in text  # the folder's own place on the disk stays here
        return {"masks": [{"file": f"M{k}", "image": f"I{k}"} for k in (1, 2, 3)] + [
                    {"file": "M1", "image": "I4"}, {"file": "M9", "image": "I4"}, {"file": "S1", "image": "I4"}],
                "sheet": {"file": "S1", "names_the_image": "Core", "rows": [
                    {"image": f"I{k}", "row": k} for k in (1, 2, 3, 4)] + [{"image": "I4", "row": 40}]},
                "because": [{"about": "masks", "say": "Masks: lettered in core order, as you said."}]}

    gateway = model(answer)
    root = study(tmp_path / "s", table=None, sheet=None, masks=("c", "b", "a"))
    (root / "samples.csv").write_text("Core,Patient,Months\na,P01,3\nb,P01,6\nc,P02,9\nd,P02,12\n", encoding="utf-8")
    token, _body = _scan(client, root)
    body = _arrange(client, token, note="masks are in core order")
    assert _masks(body) == {"MEL_core1": "a.tif", "MEL_core2": "b.tif", "MEL_core3": "c.tif", "MEL_core4": None}
    said = body["arrange"]
    assert said["asked"] and said["problem"] is None and said["sheet"]["by"] == "ai" and said["sheet"]["matched"] == 4
    assert said["notes"][0] == {"about": "masks", "by": "ai", "say": "Masks: lettered in core order, as you said."}
    assert body["projects"][0]["mask"]["reasons"] == ["matched by BioCognia Intelligence"]
    [call] = gateway.calls
    assert call["body"]["task"] == "plexora.chat.arrange"
    # Made, the dataset says which files a model placed.
    client.post(f"/datasets/scan/{token}/create", json={"name": "Asked"})
    _poll(client, f"/datasets/scan/{token}/create", lambda b: b["status"] != "pending")
    assert len(datasets.find_by_name("Asked").meta["source"]["arranged_by_ai"]) == 3


def test_a_pair_the_cells_contradict_is_taken_back(client, tmp_path, model, monkeypatch):
    # The cells are looked at only after the answer: as when there was no time before it.
    monkeypatch.setattr(arrange, "pair_by_cells", lambda *a, **k: [])
    model(lambda text: {"masks": [{"file": "M1", "image": "I1"}, {"file": "M3", "image": "I3"},
                                  {"file": "M2", "image": "I2"}]})
    token, _body = _scan(client, study(tmp_path / "s"))
    body = _arrange(client, token)
    assert _masks(body) == {"MEL_core1": None, "MEL_core2": "north.tif", "MEL_core3": None, "MEL_core4": None}
    assert "deep.tif was left out: the cells do not sit on it." in [n["say"] for n in body["arrange"]["notes"]]


def test_a_sentence_changes_only_what_it_is_about(client, tmp_path, model):
    said = [{"details": [{"image": "I3", "column": "patient", "value": "P05"}, {"image": "I9", "column": "x", "value": "y"}],
             "columns": [{"file": "T1", "column": "Glare", "is": "detail"}, {"file": "T1", "column": "nope", "is": "marker"}],
             "dataset_name": "Melanoma cores", "leave_out": ["I4", "nothing"],
             "because": [{"about": "sheet", "say": "Core 3 is patient P05, as you said."}]}]
    model(lambda text: said[0])
    token, _body = _scan(client, study(tmp_path / "s"))
    before = _arrange(client, token, ask=False)
    body = _arrange(client, token, note="core 3 is patient P05, leave core 4 out, call it Melanoma cores")
    rows = body["arrange"]["samples"]["rows"]
    assert [rows[p["id"]]["Patient"] for p in body["projects"]] == ["P01", "P01", "P05"]
    assert body["arrange"]["name"] == "Melanoma cores" and "MEL_core4" not in _masks(body)
    assert body["arrange"]["tables"][0]["markers"] == ["CD3", "CD20"]
    assert _masks(body) == {k: v for k, v in _masks(before).items() if k != "MEL_core4"}


def test_without_a_sentence_an_answer_never_moves_what_the_rules_were_sure_of(client, tmp_path, model):
    root = study(tmp_path / "s", own_names=True, sheet=None)
    (root / "samples.csv").write_text("Core,Patient\nleft,P1\nright,P2\n", encoding="utf-8")
    model(lambda text: {"masks": [{"file": "M2", "image": "I1"}], "leave_out": ["I1"], "dataset_name": "Other",
                        "details": [{"image": "I1", "column": "Patient", "value": "P9"}]})
    token, _body = _scan(client, root)
    body = _arrange(client, token)
    assert body["arrange"]["asked"] and body["arrange"]["name"] is None
    assert _masks(body)["MEL_core1"] == "MEL_core1_mask.tif" and len(body["projects"]) == 4
    assert body["arrange"]["samples"]["columns"] == []


@pytest.mark.parametrize("code, state", [("insufficient_credits", "out"), ("usage_limit_reached", "cap")])
def test_out_of_credits_keeps_what_the_rules_did_and_says_what_to_do(client, tmp_path, model, code, state):
    gateway = model(lambda text: {})
    gateway.fail_with = [(402, code)] * 4
    root = study(tmp_path / "s", table=None, masks=("c", "b", "a"))
    token, _body = _scan(client, root)
    said = _arrange(client, token)["arrange"]
    assert said["status"] == "ready" and said["problem"]["state"] == state and said["needs"] == ["masks"]
    assert said["samples"]["columns"] == ["Patient", "Time months"]
    if state == "out":
        assert said["problem"]["message"].startswith("No AI credits remaining. Choose what is missing below")
    assert client.get("/datasets/arrange").get_json()["state"] == state


def test_the_state_a_page_asks_for(client, model, monkeypatch):
    monkeypatch.setattr(credits, "_payers", [credits.Payer("none", lambda: False, lambda: None)])
    assert client.get("/datasets/arrange").get_json() == {"available": False}
    model(lambda text: {})
    body = client.get("/datasets/arrange").get_json()
    assert body["available"] and body["can_send"] and body["credits"] == 1000
    assert client.get("/datasets/arrange", environ_base={"REMOTE_ADDR": "10.0.0.9"}).get_json() == {"available": False}


def test_a_call_carries_no_volatile_text_and_stays_small(client, tmp_path):
    token, _body = _scan(client, study(tmp_path / "s"))
    _arrange(client, token, ask=False)
    record, plan = dataset_scan.get_scan(token), dataset_scan.plan_for(token)
    text = arranging.facts(record, plan, "", arrange.needs(record, plan))
    assert text == arranging.facts(record, plan, "", arrange.needs(record, plan))
    assert len(arranging.SYSTEM) < 2_600 and len(json.dumps(arranging.SCHEMA)) < 2_600


def test_another_measurement_of_the_markers_is_chosen_before_anything_is_made(client, tmp_path):
    root = study(tmp_path / "s", cores=1, masks=("deep",), sheet=None, table=None)
    _mask, middles = _cells(1)
    (root / "cells.csv").write_text("Image,Centroid X px,Centroid Y px,CD3: Nucleus: Mean,CD3: Cell: Mean,CD8: Cell: Mean\n" + "".join(
        f"MEL_core1.ome.tif,{x},{y},7,3,2\n" for x, y in middles), encoding="utf-8")
    token, _body = _scan(client, root)
    body = _arrange(client, token, ask=False)
    [table] = body["arrange"]["tables"]
    assert table["measure"] == ["cell", "mean"] and ["nucleus", "mean"] in table["measures"]
    body = client.post(f"/datasets/scan/{token}/plan", json={
        "columns": {table["path"]: {"measure": ["nucleus", "mean"]}}}).get_json()
    assert body["arrange"]["tables"][0]["markers"] == ["CD3", "CD8"]
    client.post(f"/datasets/scan/{token}/create", json={"name": "Nuclei"})
    _poll(client, f"/datasets/scan/{token}/create", lambda b: b["status"] != "pending")
    import polars as pl

    spec = Project.find("MEL_core1").dataset
    # CD8 has no measurement of the nucleus, so it keeps the one it has.
    frame = pl.read_parquet(spec.src)
    assert list(spec.columns.markers) == ["CD3", "CD8"]
    assert frame["CD3"].unique().to_list() == [7.0] and frame["CD8"].unique().to_list() == [2.0]
