"""Regions from QuPath and OMERO files in the ROI tool (server/external.py).

The reader is the ROI tool's own, because SCIMAP Pro is not part of every
install; the last tests hold it to SCIMAP Pro's `hl.rois.read` -- the reading
the analysis notebook gives the same files -- when SCIMAP Pro is installed.
"""

import json

import pytest

from plexora.plugins.roi.server import external
from plexora.plugins.roi.tests.test_roi_routes import client, post  # noqa: F401 (fixture)

SQUARE = [[10, 10], [60, 10], [60, 60], [10, 60], [10, 10]]
SMALL = [[100, 100], [140, 100], [140, 150], [100, 150], [100, 100]]


def qupath_feature(coords, kind="annotation", name=None, classification=None, fid="a1"):
    properties = {"objectType": kind}
    if name is not None:
        properties["name"] = name
    if classification is not None:
        properties["classification"] = classification
    return {"type": "Feature", "id": fid,
            "geometry": {"type": "Polygon", "coordinates": [coords]}, "properties": properties}


def qupath_export():
    """Two annotations, a detection, a cell and a point, as QuPath 0.4+ writes them."""
    return [
        qupath_feature(SQUARE, name="Tumour bed", fid="u1",
                       classification={"name": "Tumor", "color": [200, 0, 0]}),
        qupath_feature(SMALL, fid="u2", classification={"name": "Stroma", "color": [0, 150, 0]}),
        qupath_feature(SMALL, kind="detection", fid="u3"),
        qupath_feature(SMALL, kind="cell", fid="u4"),
        {"type": "Feature", "id": "u5", "geometry": {"type": "Point", "coordinates": [5, 5]},
         "properties": {"objectType": "annotation"}},
    ]


OMERO_ROWS = (
    '7,Tumor,,Polygon,"10,10 60,10 60,60 10,60"',
    '7,Tumor,,Polygon,"10,10 60,10 60,60 10,60"',
    '8,Box,,Rectangle,"100,100 140,100 140,150 100,150"',
    '9,Oval,,Ellipse,"200,100 240,100 220,90 220,110"',
    '10,Pin,,Point,"5,5"',
)
#: OMERO's own export names each shape's image.
OMERO_CSV = "image_id,image_name,Id,Name,Text,type,all_points\n" + "".join(
    f"1,slide,{row}\n" for row in OMERO_ROWS)
#: The same shapes without the image columns: SCIMAP Pro's `hl.rois.read`
#: refuses a table that names images when no cell table is given to match.
OMERO_CSV_NO_IMAGE = "Id,Name,Text,type,all_points\n" + "".join(f"{row}\n" for row in OMERO_ROWS)


# -- reading -------------------------------------------------------------------

def test_qupath_annotations_are_regions_and_everything_else_is_counted():
    found = external.read("slide.geojson", json.dumps(qupath_export()))
    assert found["tool"] == "qupath"
    assert [r["id"] for r in found["regions"]] == ["u1", "u2"]
    first = found["regions"][0]
    assert (first["name"], first["category"], first["color"]) == ("Tumour bed", "Tumor", "#c80000")
    # Unnamed: called after its category, as SCIMAP Pro calls it.
    assert found["regions"][1]["name"] == "Stroma 1"
    assert first["bounds"] == [10, 10, 60, 60]
    assert found["skipped"] == {"detection": 1, "cell": 1, "no area": 1}


@pytest.mark.parametrize("wrap", [
    lambda fs: {"type": "FeatureCollection", "features": fs},
    lambda fs: fs,
    lambda fs: fs[0],
])
def test_every_shape_of_qupath_export_reads(wrap):
    found = external.read("x.json", json.dumps(wrap(qupath_export())))
    assert found["regions"][0]["id"] == "u1"


def test_qupath_0_2_names_the_class_in_id_and_packs_the_colour():
    legacy = [
        {"type": "Feature", "id": "PathAnnotationObject",
         "geometry": {"type": "Polygon", "coordinates": [SQUARE]},
         "properties": {"classification": {"name": "Tumor", "colorRGB": -3670016}}},
        {"type": "Feature", "id": "PathDetectionObject",
         "geometry": {"type": "Polygon", "coordinates": [SMALL]}, "properties": {}},
    ]
    found = external.read("old.geojson", json.dumps(legacy))
    assert [r["id"] for r in found["regions"]] == ["qupath-0"]
    assert found["regions"][0]["color"] == "#c80000"
    assert found["skipped"] == {"detection": 1}


def test_a_byte_order_mark_does_not_stop_a_file():
    found = external.read("win.geojson", "\ufeff" + json.dumps(qupath_export()))
    assert len(found["regions"]) == 2


def test_a_plexora_export_is_left_to_the_ordinary_import():
    with pytest.raises(external.NotExternal):
        external.read("mine.geojson", json.dumps({"type": "FeatureCollection", "features": [],
                                                  "plexora": {"schema_version": 1}}))


def test_omero_s_export_reads_each_shape_once_and_skips_what_encloses_nothing():
    found = external.read("rois.csv", OMERO_CSV)
    assert found["tool"] == "omero"
    assert [r["name"] for r in found["regions"]] == ["Tumor", "Box", "Oval"]
    assert found["skipped"] == {"point": 1}
    oval = found["regions"][2]
    assert oval["bounds"] == pytest.approx([200, 90, 240, 110], abs=0.01)
    assert found["images"] == ["1"]


def test_an_omero_table_of_wkt_reads_and_names_each_region_s_image():
    text = ("imageid,Name,geometry\n"
            'a,r1,"POLYGON ((0 0, 50 0, 50 50, 0 50, 0 0))"\n'
            'b,r2,"POLYGON ((10 10, 20 10, 20 20, 10 20, 10 10))"\n'
            "b,r3,POINT (3 3)\n")
    found = external.read("t.csv", text)
    assert [(r["name"], r["image"]) for r in found["regions"]] == [("r1", "a"), ("r2", "b")]
    assert found["images"] == ["a", "b"]
    assert found["skipped"] == {"no area": 1}


def test_an_omero_table_without_a_name_column_says_what_it_has():
    with pytest.raises(ValueError, match="'Name' column"):
        external.read("t.csv", "x,y\n1,2\n")


def test_a_scale_and_offset_place_a_file_drawn_on_a_smaller_copy():
    placed = external.placed({"type": "Polygon", "coordinates": [SQUARE]}, scale=0.5, offset=(5, 5))
    assert placed["coordinates"][0][0] == [10.0, 10.0]
    assert placed["coordinates"][0][1] == [110.0, 10.0]
    with pytest.raises(ValueError, match="positive"):
        external.placed({"type": "Polygon", "coordinates": [SQUARE]}, scale=0)


# -- the routes ----------------------------------------------------------------

def test_reading_a_qupath_file_says_what_it_holds_without_importing(client):  # noqa: F811
    answer = post(client, "import/read", filename="slide.geojson", text=json.dumps(qupath_export()))
    data = answer.get_json()
    assert answer.status_code == 200 and data["success"], data
    assert data["tool"] == "qupath"
    assert [r["category"] for r in data["regions"]] == ["Tumor", "Stroma"]
    assert "geometry" not in data["regions"][0]
    assert data["image_size"] == [256, 256]
    state = client.get("/plugins/roi/api/state?datasource=proj").get_json()
    assert state["features"] == [] and state["revision"] == 0


def test_a_plexora_export_read_answers_plexora(client):  # noqa: F811
    answer = post(client, "import/read", filename="mine.geojson",
                  text=json.dumps({"type": "FeatureCollection", "features": [], "plexora": {}}))
    assert answer.get_json() == {"success": True, "tool": "plexora"}


def test_a_file_with_only_detections_is_refused_with_the_reason(client):  # noqa: F811
    detections = [qupath_feature(SMALL, kind="detection", fid=f"d{i}") for i in range(3)]
    answer = post(client, "import/read", filename="cells.geojson", text=json.dumps(detections))
    assert answer.status_code == 400
    assert "3 detection" in answer.get_json()["error"]


def test_a_qupath_import_lands_in_its_classifications_placed_and_traced(client):  # noqa: F811
    answer = post(client, "import", base_revision=0, source={
        "filename": "slide.geojson", "text": json.dumps(qupath_export()),
        "scale": 0.5, "offset": [0, 0], "ids": ["u1"]})
    data = answer.get_json()
    assert answer.status_code == 200 and data["success"], data
    assert data["imported"] == 1 and data["created_categories"] == 1
    operation = data["operation"]
    assert operation["categories"][0]["label"] == "Tumor"
    assert operation["categories"][0]["color"] == "#c80000"
    feature = operation["features"][0]
    assert feature["name"] == "Tumour bed"
    assert feature["geometry"]["coordinates"][0][:2] == [[20.0, 20.0], [120.0, 20.0]]
    assert feature["origin"] == {"source": "qupath", "file": "slide.geojson", "id": "u1"}
    assert feature["flags"]["method"] == "imported"


def test_an_unclassified_region_lands_in_a_category_named_for_its_tool(client):  # noqa: F811
    answer = post(client, "import", base_revision=0, source={"filename": "rois.csv", "text": OMERO_CSV})
    data = answer.get_json()
    assert data["success"], data
    assert [c["label"] for c in data["operation"]["categories"]] == ["OMERO"]
    assert data["imported"] == 3


def test_a_second_file_reuses_a_category_by_its_label(client):  # noqa: F811
    first = post(client, "import", base_revision=0,
                 source={"filename": "a.geojson", "text": json.dumps(qupath_export()), "ids": ["u1"]})
    revision = first.get_json()["revision"]
    second = post(client, "import", base_revision=revision,
                  source={"filename": "b.geojson", "text": json.dumps(qupath_export()), "ids": ["u1"]})
    assert second.get_json()["created_categories"] == 0


def test_only_the_chosen_image_s_regions_of_an_omero_table_are_imported(client):  # noqa: F811
    text = ("imageid,Name,geometry\n"
            'a,r1,"POLYGON ((0 0, 50 0, 50 50, 0 50, 0 0))"\n'
            'b,r2,"POLYGON ((10 10, 20 10, 20 20, 10 20, 10 10))"\n')
    answer = post(client, "import", base_revision=0,
                  source={"filename": "t.csv", "text": text, "image": "b"})
    data = answer.get_json()
    assert data["imported"] == 1
    assert data["operation"]["features"][0]["name"] == "r2"


def test_a_bad_scale_is_refused_and_stores_nothing(client):  # noqa: F811
    answer = post(client, "import", base_revision=0,
                  source={"filename": "a.geojson", "text": json.dumps(qupath_export()), "scale": -1})
    assert answer.status_code == 400
    assert "positive" in answer.get_json()["error"]


# -- the same regions as SCIMAP Pro's reader ----------------------------------------

def _scimappro_read():
    rois = pytest.importorskip("scimappro.hl.rois")
    return rois.read


@pytest.mark.parametrize("name,text,tool", [
    ("slide.geojson", json.dumps(qupath_export()), "qupath"),
    ("rois.csv", OMERO_CSV_NO_IMAGE, "omero"),
])
def test_the_same_regions_as_scimap_pro_reads(tmp_path, name, text, tool):
    read = _scimappro_read()
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    theirs = read(str(path), tool=tool, vertexBudget=0)
    ours = external.read(name, text)
    assert [r["id"] for r in ours["regions"]] == [r["id"] for r in theirs["regions"]]
    assert [r["name"] for r in ours["regions"]] == [r["name"] for r in theirs["regions"]]
    assert [r["category"] for r in ours["regions"]] == [r["category"] for r in theirs["regions"]]
    for mine, other in zip(ours["regions"], theirs["regions"]):
        assert mine["bounds"] == pytest.approx(other["bounds"], abs=1e-6)
    # SCIMAP Pro counts what an OMERO table skips in its log, not in `skipped`.
    if tool == "qupath":
        assert ours["skipped"] == theirs["skipped"]
