"""What a person does by hand, done by the assistant when asked (server/handson.py): gates at a number, the samples'
details, ROIs renamed and deleted, what is out of date run again, and results saved as files the page downloads."""

from __future__ import annotations

import io
import time

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.roi.server import service  # noqa: E402
from plexora.plugins.scimap.server import assistant, autogates, notebooks, pystep, regions, runner, samples, store  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import World, made, world  # noqa: E402,F401


@pytest.fixture
def hands(world):  # noqa: F811
    """`call(tool, **arguments)` as the model makes it, and the notebook."""
    conversation = world.ask("what is in here?")
    world.settled(conversation)
    chat = assistant.service(world.id)
    backend, policy = chat._backend_of(conversation), chat.policy()  # noqa: SLF001

    def call(called, /, **arguments):
        return backend.invoke(called, arguments, policy=policy)
    call.backend, call.conversation, call.world = backend, conversation, world
    yield call
    while runner.active():
        time.sleep(0.05)


def _images(notebook):
    document = store.load(notebook)
    return regions.images_of(document, notebooks.work_of(document))


def _done(said):
    assert said["ok"], said
    return said["result"]


def _composition(hands, **more):
    return _done(hands("scimap_analyze", tool="composition", params={}, **more))["cell_id"]


def test_a_gate_is_set_to_the_number_the_person_gave(hands):
    markers = notebooks.work_of(store.load(hands.world.id))["markers"]
    image = _images(hands.world.id)[0]["name"]
    all_images = _done(hands("scimap_edit_data", gates=[{"marker": markers[0].lower(), "value": 4}]))["gates"]
    assert all_images["status"] == "done", all_images
    assert all_images["gates"][0]["marker"] == markers[0]
    assert all_images["gates"][0]["gate"] == autogates.BY_HAND, "a number the person gave is their gate, not one judged on the staining"
    one = _done(hands("scimap_edit_data", gates=[{"marker": markers[0], "value": 5, "image": image}]))["gates"]
    assert one["before"] == {markers[0]: 4.0} and one["cell_id"] == all_images["cell_id"]
    from plexora.plugins.scimap.server import gatestep

    held = gatestep.setup(hands.world.id)["stored"][markers[0]]
    assert held[image] == pytest.approx(5, abs=.02)
    assert all(v == pytest.approx(4, abs=.02) for i, v in held.items() if i != image)


def test_a_gate_on_another_scale_or_of_no_marker_is_refused(hands):
    marker = notebooks.work_of(store.load(hands.world.id))["markers"][0]
    said = hands("scimap_edit_data", gates=[{"marker": marker, "value": 90000}])
    assert not said["ok"] and "outside" in said["error"]["message"]
    said = hands("scimap_edit_data", gates=[{"marker": "Nope", "value": 2}])
    assert not said["ok"] and marker in said["error"]["message"]


def test_sample_details_are_added_to_the_sheet_and_the_rest_stays(hands):
    context = store.load(hands.world.id)["context"]
    names = [i["name"] for i in _images(hands.world.id)]
    was = samples.get(context)
    try:
        said = _done(hands("scimap_edit_data", samples=[
            {"column": "response", "values": {n: "yes" if k % 2 else "no" for k, n in enumerate(names)}}]))["samples"]
        assert set(said["samples"]["response"]) == {"yes", "no"} and "before" not in said
        now = samples.get(context)
        assert set(was["columns"]) <= set(now["columns"])
        assert all(now["rows"][n][c] == (was["rows"].get(n) or {}).get(c, "") for n in names for c in was["columns"])
        said = _done(hands("scimap_edit_data", samples=[{"column": "Response", "values": {names[0]: "yes"}}]))["samples"]
        assert said["before"] == {"response": {names[0]: "no"}}
        said = hands("scimap_edit_data", samples=[{"column": "response", "values": {"image 99": "yes"}}])
        assert not said["ok"] and names[0] in said["error"]["message"]
    finally:
        notebooks.save_samples(hands.world.id, was)


def _draw(notebook, n=2):
    entry = _images(notebook)[0]
    service.save_regions(entry["project"], create=[
        {"category": "Follicle", "name": f"F{k}", "geometry": {"type": "Polygon", "coordinates": [[
            [100 * k, 10], [100 * k + 60, 10], [100 * k + 60, 90], [100 * k, 90], [100 * k, 10]]]}} for k in range(1, n + 1)])
    return entry["project"]


def _drawn(project):
    found = service.outlines(project)
    kinds = {c["id"]: c["label"] for c in found["categories"]}
    return sorted((kinds[f["category_id"]], f["name"]) for f in found["features"])


@pytest.fixture
def project(hands):
    name = _draw(hands.world.id)
    yield name
    ids = [f["id"] for f in service.outlines(name)["features"]]
    if ids:
        service.save_regions(name, delete=ids)


def test_rois_are_renamed_and_put_back(hands, project):
    said = _done(hands("scimap_edit_data", rois=[{"category": "follicle", "to_category": "Germinal center"},
                                                 {"name": "F1", "to_name": "Largest"}]))["rois"]
    assert said["changed"] == 2 and _drawn(project) == [("Germinal center", "F2"), ("Germinal center", "Largest")]
    assert _done(hands("scimap_edit_data", undo_rois=True))["rois"]["put_back"] == [project]
    assert _drawn(project) == [("Follicle", "F1"), ("Follicle", "F2")]
    said = hands("scimap_edit_data", rois=[{"category": "Vessel", "delete": True}])
    assert not said["ok"] and "Follicle" in said["error"]["message"]
    assert not hands("scimap_edit_data", rois=[{"delete": True}])["ok"], "everything at once is never meant by nothing"


def test_deleting_rois_is_asked_in_every_mode_and_renaming_is_not(hands, project):
    ask = hands.backend.permission
    assert ask("scimap_edit_data", {"rois": [{"category": "Follicle", "delete": True}]}) == "destructive"
    assert ask("scimap_edit_data", {"rois": [{"category": "Follicle", "to_category": "B"}]}) != "destructive"
    said = _done(hands("scimap_edit_data", rois=[{"name": "F1", "delete": True}]))["rois"]
    assert said["deleted"] == 1 and _drawn(project) == [("Follicle", "F2")]


def test_what_is_out_of_date_runs_again(hands):
    names = [i["name"] for i in _images(hands.world.id)]
    context = store.load(hands.world.id)["context"]
    was = samples.get(context)
    try:
        _done(hands("scimap_edit_data", samples=[{"column": "arm2", "values": {n: "a" if k % 2 else "b" for k, n in enumerate(names)}}]))
        cell = _done(hands("scimap_analyze", tool="composition", params={"split_by": "arm2"}))["cell_id"]
        said = _done(hands("scimap_edit_data", samples=[{"column": "arm2", "values": {names[0]: "a"}}], update_steps=True))
        state = {c["id"]: c["state"] for c in hands.world.cells()}
        assert said["steps"]["updated"] and state[cell] == "done", said
    finally:
        notebooks.save_samples(hands.world.id, was)


def test_the_pixel_size_is_set_and_said_back(hands):
    said = _done(hands("scimap_edit_data", pixel_size={"um_per_pixel": 0.5}))["pixel_size"]
    assert said["um_per_pixel"] == 0.5 and said["images"] == len(_images(hands.world.id))
    assert not hands("scimap_edit_data", pixel_size={"um_per_pixel": 500})["ok"], "a size no image of cells has"


def test_markers_are_renamed_and_put_back(hands):
    markers = notebooks.work_of(store.load(hands.world.id))["markers"]
    said = _done(hands("scimap_edit_data", marker_names={markers[-1].lower(): "aSMA"}))["marker_names"]
    assert said["renamed"] == {markers[-1]: "aSMA"} and said["undo"] == {"aSMA": markers[-1]}
    assert said["written_in"] and 1 in said["out_of_date_now"], "Prepare reads the names, so it is out of date"
    back = _done(hands("scimap_edit_data", marker_names=said["undo"], update_steps=True))
    assert back["marker_names"]["renamed"] == {"aSMA": markers[-1]}
    assert notebooks.work_of(store.load(hands.world.id))["markers"] == markers
    said = hands("scimap_edit_data", marker_names={markers[0]: markers[1]})
    assert not said["ok"] and markers[1] in said["error"]["message"]


def test_a_sample_sheet_is_matched_by_the_column_that_names_the_images_or_the_patients(hands, tmp_path):
    context = store.load(hands.world.id)["context"]
    was = samples.get(context)
    sheet = tmp_path / "patients.csv"
    held = [(was["rows"].get(i["name"]) or {}).get("patient") for i in _images(hands.world.id)]
    keys = held if all(held) else [i["name"] for i in _images(hands.world.id)]
    sheet.write_text("Who,Smoker\n" + "".join(f"{k},{'yes' if n % 2 else 'no'}\n" for n, k in enumerate(dict.fromkeys(keys))))
    try:
        said = _done(hands("scimap_edit_data", sample_sheet=str(sheet)))["sample_sheet"]
        assert set(said["samples"]["Smoker"]) == {"yes", "no"} and said["matched"].startswith("Who to ")
        said = hands("scimap_edit_data", sample_sheet=str(tmp_path / "nope.csv"))
        assert not said["ok"] and "patients.csv" in said["error"]["message"]
    finally:
        notebooks.save_samples(hands.world.id, was)


def test_an_roi_file_is_read_where_its_shapes_lie_on_the_image(hands, tmp_path):
    import json

    image = _images(hands.world.id)[0]

    def write(times):
        ring = [[x * times, y * times] for x, y in ((50, 50), (900, 50), (900, 900), (50, 900), (50, 50))]
        path = tmp_path / f"{image['name']}.geojson"
        path.write_text(json.dumps({"type": "FeatureCollection", "features": [{
            "type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]},
            "properties": {"classification": {"name": "Tumor bed"}, "name": "T1"}}]}))
        return str(path)

    try:
        said = hands("scimap_edit_data", roi_files=[{"path": write(500)}])
        assert not said["ok"] and "scale" in said["error"]["message"] and not service.outlines(image["project"])["features"]
        said = _done(hands("scimap_edit_data", roi_files=[{"path": write(.5), "scale": .5}]))["roi_files"]
        assert said["read"][0]["image"] == image["name"] and said["read"][0]["cells"] > 0 and said["status"] == "done"
        assert _drawn(image["project"]) == [("Tumor bed", "T1")]
    finally:
        ids = [f["id"] for f in service.outlines(image["project"])["features"]]
        if ids:
            service.save_regions(image["project"], delete=ids)


def test_cell_types_are_kept_as_a_template_and_used_by_name(hands):
    said = hands("scimap_edit_data", save_template={"name": "Mine"})
    assert not said["ok"] and "Cell types" in said["error"]["message"]
    markers = ("CD3", "PanCK")
    _done(hands("scimap_edit_data", gates=[{"marker": m, "value": 4} for m in markers]))
    made = _done(hands("scimap_analyze", tool="celltypes", params={"rules": [
        {"parent": "all", "name": "T cell", "rule": "CD3+"}, {"parent": "all", "name": "Tumor", "rule": "PanCK+, CD3-"}]}))
    assert made["status"] == "done", made
    assert _done(hands("scimap_edit_data", save_template={"name": "Mine"}))["template"]["types"] == 2
    assert not hands("scimap_edit_data", save_template={"name": "mine"})["ok"], "one is never written over"
    used = _done(hands("scimap_analyze", tool="celltypes", params={"template": "mine"}))
    assert used["status"] == "done"
    said = hands("scimap_analyze", tool="celltypes", params={"template": "Yours"})
    assert not said["ok"] and "Mine" in said["error"]["message"]


# -- files --------------------------------------------------------------------------------------------------------------


def _file(hands, said):
    got = hands.world.get(f"/files/{said['file']}")
    assert got.status_code == 200 and "attachment" in got.headers["Content-Disposition"]
    assert len(got.data) == said["size"]
    return got.data


def test_a_plot_a_table_and_its_numbers_are_files_the_page_downloads(hands):
    import pandas as pd

    cell = _composition(hands)
    view = next(p["view"] for p in _done(hands("scimap_read_notebook", cell_id=cell))["plots"] if p.get("open"))
    svg = _done(hands("scimap_save_file", what="plot", cell_id=cell, name=view, format="svg"))
    assert b"<svg" in _file(hands, svg)[:2000]
    png = _done(hands("scimap_save_file", what="plot", cell_id=cell, name=view, filename="../../figure 1.png"))
    assert png["file"] == "figure_1.png" and _file(hands, png)[:4] == b"\x89PNG"
    again = _done(hands("scimap_save_file", what="plot", cell_id=cell, name=view, filename="figure 1"))
    assert again["file"] == "figure_1-2.png", "a file that is there is never written over"
    table = _done(hands("scimap_save_file", what="table", cell_id=cell))
    assert len(pd.read_csv(io.BytesIO(_file(hands, table)))) == table["rows"] > 0
    files = [e for e in hands.world.events(hands.conversation)["events"] if e["event"] == "file"]
    assert [f["name"] for f in files] == [svg["file"], png["file"], again["file"], table["file"]]
    said = hands("scimap_save_file", what="plot", cell_id=cell)
    assert not said["ok"] and view in said["error"]["message"]


def test_the_cells_the_data_and_the_notebook(hands, tmp_path):
    import anndata as ad
    import pandas as pd

    work = notebooks.work_of(store.load(hands.world.id))
    said = _done(hands("scimap_save_file", what="cells", columns=["phenotype", work["markers"][0]]))
    frame = pd.read_csv(io.BytesIO(_file(hands, said)))
    assert len(frame) == work["n_cells"] and {"phenotype", work["markers"][0], work["image_column"]} <= set(frame.columns)
    refused = hands("scimap_save_file", what="cells", columns=["nothing"])
    assert not refused["ok"] and "phenotype" in refused["error"]["message"]
    said = _done(hands("scimap_save_file", what="data"))
    (tmp_path / "copy.h5ad").write_bytes(_file(hands, said))
    assert ad.read_h5ad(tmp_path / "copy.h5ad").n_obs == work["n_cells"]
    report = _done(hands("scimap_save_file", what="notebook"))
    assert report["file"].endswith(".html") and b"<html" in _file(hands, report)[:500].lower()
    assert not list(pystep.files_of(hands.world.id).glob("*.part"))


def test_a_scripts_table_is_saved_with_every_row(hands):
    import pandas as pd

    made = _done(hands("scimap_analyze", tool="python", why_script="composition counts types, not cells", params={
        "title": "Every cell", "code": "numbers = cells.reset_index(drop=True).assign(n=range(len(cells)))[['n']]"}))
    said = _done(hands("scimap_save_file", what="table", cell_id=made["cell_id"]))
    frame = pd.read_csv(io.BytesIO(_file(hands, said)))
    assert len(frame) == said["rows"] == notebooks.work_of(store.load(hands.world.id))["n_cells"] > 500
    assert list(frame["n"]) == list(range(len(frame)))


def test_nothing_outside_the_folder_is_served(hands):
    for name in ("..%2Fnotebook.json", "%2Fetc%2Fpasswd", "absent.csv", ".."):
        assert hands.world.get(f"/files/{name}").status_code in (400, 404), name
