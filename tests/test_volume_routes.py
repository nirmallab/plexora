"""A volume end to end: registered, loaded, and served through the app.

What a project records about a z-stack, what comes down the tile route for
each view, and -- the half that is easy to lose -- that a planar project's
tiles, keys and ETags are exactly what they were.
"""

import io

import numpy as np
import pytest
import tifffile

import plexora
from plexora.datasource import register_image_datasource
from plexora.server.models import data_model
from tests import volume_fixtures as vf


def _png16(payload):
    """A `q=hd` tile: 16-bit grey PNG, decoded."""
    from PIL import Image

    return np.asarray(Image.open(io.BytesIO(payload)))


@pytest.fixture()
def client():
    return plexora.app.test_client()


def _register_volume(tmp_path, name="vol", **kwargs):
    path, data = vf.write_ome_volume(tmp_path / f"{name}.ome.tif", axes="CZYX",
                                     channels=3, depth=5, levels=2, **kwargs)
    entry = register_image_datasource(name, path)
    return entry, data


def _tile(client, name, channel, level="0", tile="0_0.png", **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return client.get(f"/generated/data/{name}/{name}.ome.tif_{channel}/{level}/{tile}"
                      + (f"?{query}" if query else ""))


def _channel_key(entry, index):
    return entry["imageData"][index]["src"].rstrip("/").rsplit("/", 1)[-1]


# -- registration --------------------------------------------------------


def test_registering_a_z_stack_records_a_volume(tmp_path):
    entry, _ = _register_volume(tmp_path)
    assert entry["num_channels"] == 3
    assert len(entry["imageData"]) == 3
    assert entry["imageShape"] == {"t": 1, "c": 3, "z": 5, "y": 96, "x": 80}
    assert entry["imageAxes"] == "czyx"
    assert entry["imageDefaultView"] == "z2"
    assert entry["imageZSemantics"] == "depth"
    # The file states the z step, so nothing is copied into the project.
    assert "pixelSizeZ" not in entry


def test_a_multi_channel_stack_with_no_z_step_registers_as_cycles(tmp_path):
    path, _ = vf.write_ome_volume(tmp_path / "cyc.ome.tif", axes="CZYX", channels=3,
                                  depth=4, physical_z=None)
    entry = register_image_datasource("cyc", path)
    assert entry["num_channels"] == 12
    assert entry["imageZSemantics"] == "cycle"
    assert "imageShape" not in entry


def test_a_planar_image_records_nothing_new(tmp_path):
    path = tmp_path / "flat.ome.tif"
    tifffile.imwrite(path, np.zeros((3, 64, 64), dtype=np.uint16), ome=True)
    entry = register_image_datasource("flat", path)
    for key in ("imageShape", "imageAxes", "imageDefaultView", "imageZSemantics",
                "imageTSemantics", "pixelSizeZ", "imageViews"):
        assert key not in entry


def test_an_imaris_file_registers(tmp_path):
    path, data = vf.write_ims(tmp_path / "v.ims", channels=2, depth=6,
                              names=["DAPI", "CD8"])
    entry = register_image_datasource("ims", path)
    assert entry["image_kind"] == "ims"
    assert entry["num_channels"] == 2
    assert entry["imageShape"]["z"] == 6
    assert [c["fullname"] for c in entry["imageData"]] == ["DAPI", "CD8"]


# -- serving -------------------------------------------------------------


def test_each_view_serves_its_own_pixels(tmp_path, client):
    entry, data = _register_volume(tmp_path)
    key = _channel_key(entry, 1)
    base = f"/generated/data/vol/{key}/0/0_0.png?q=hd"

    default = _png16(client.get(base).data)
    assert np.array_equal(default, data[0, 1, 2])

    plane = _png16(client.get(base + "&view=z4").data)
    assert np.array_equal(plane, data[0, 1, 4])

    mip = _png16(client.get(base + "&view=z1-3max").data)
    assert np.array_equal(mip, data[0, 1, 1:4].max(0))

    mean = _png16(client.get(base + "&view=zmean").data)
    assert np.array_equal(mean, np.rint(data[0, 1].mean(0)).astype(np.uint16))

    section = _png16(client.get(base + "&view=xzy10").data)
    rows = round(5 * 2.0 / 0.5)
    assert section.shape == (rows, 80)
    assert np.array_equal(section[0], data[0, 1, 0, 10])


def test_a_volume_shares_one_window_across_its_planes(tmp_path, client):
    entry, data = _register_volume(tmp_path)
    data_model.load_datasource("vol")
    name = entry["imageData"][0]["fullname"]
    window = data_model.get_channel_quantization_window(name, "vol")
    assert window == (0.0, float(data[0, 0].max()))
    std = data_model.get_channel_quantization_window(name, "vol", "std")
    assert std == (0.0, float(np.ceil(data[0, 0].max() / 2)))
    # The default WebP tile of every plane is quantized with the same window.
    key = _channel_key(entry, 0)
    a = client.get(f"/generated/data/vol/{key}/0/0_0.png?view=z0")
    b = client.get(f"/generated/data/vol/{key}/0/0_0.png?view=z4")
    assert a.status_code == b.status_code == 200
    assert a.data != b.data


def test_bad_views_are_refused(tmp_path, client):
    entry, _ = _register_volume(tmp_path)
    key = _channel_key(entry, 0)
    for view in ("z9", "zz", "z0-3sum", "xzy96", "t1z0"):
        response = client.get(f"/generated/data/vol/{key}/0/0_0.png?view={view}")
        assert response.status_code == 400, view
        assert response.get_json()["error"]


def test_a_planar_image_refuses_a_view_and_keeps_its_etag(tmp_path, client):
    path = tmp_path / "flat.ome.tif"
    tifffile.imwrite(path, np.arange(3 * 64 * 64, dtype=np.uint16).reshape(3, 64, 64),
                     ome=True)
    entry = register_image_datasource("flat", path)
    key = _channel_key(entry, 0)
    response = client.get(f"/generated/data/flat/{key}/0/0_0.png?q=hd")
    assert response.status_code == 200
    # The generation and the file's content version, then the address: no view.
    assert response.headers["ETag"].startswith(f'"{data_model.load_generation}.')
    assert response.headers["ETag"].endswith(f'-flat-{key}-0-0_0.png-hd"')
    assert client.get(f"/generated/data/flat/{key}/0/0_0.png?view=z1").status_code == 400


def test_a_views_etag_names_the_view(tmp_path, client):
    entry, _ = _register_volume(tmp_path)
    key = _channel_key(entry, 0)
    plain = client.get(f"/generated/data/vol/{key}/0/0_0.png?q=hd")
    viewed = client.get(f"/generated/data/vol/{key}/0/0_0.png?q=hd&view=z1-3max")
    assert plain.headers["ETag"].endswith('-hd"')
    assert viewed.headers["ETag"].endswith('-hd-z1-3max"')


# -- info and state ------------------------------------------------------


def test_volume_info(tmp_path, client):
    _register_volume(tmp_path)
    info = client.get("/volume/vol/info").get_json()
    assert info["volumetric"] is True
    assert info["depth"] == 5 and info["channels"] == 3
    assert info["spacing"]["z"] == {"value": 2.0, "unit": "µm", "source": "metadata"}
    assert info["anisotropy"] == pytest.approx(4.0)
    assert info["default_view"] == "z2"
    assert [level["width"] for level in info["levels"]] == [80, 40]


def test_volume_info_for_a_planar_image(tmp_path, client):
    path = tmp_path / "flat.ome.tif"
    tifffile.imwrite(path, np.zeros((2, 32, 32), dtype=np.uint16), ome=True)
    register_image_datasource("flat", path)
    assert client.get("/volume/flat/info").get_json()["volumetric"] is False


def test_the_edit_page_reads_planes_on_z_either_way(tmp_path, client):
    """No z step stated: a multi-channel stack imports as cycles (3 x 5 = 15
    channels). The edit page offers the other reading, and choosing it re-reads
    the same file as 3 channels over 5 planes -- and back again."""
    from plexora.server.models.project import Project

    _register_volume(tmp_path, physical_z=None, name="noz")
    project = Project.find("noz")
    assert project.image.z_semantics == "cycle"
    assert project.image.num_channels == 15
    page = client.get("/edit_config/noz").get_data(as_text=True)
    assert 'id="edit_z_semantics"' in page and 'data-stored="cycle"' in page

    assert client.post("/project/noz", json={"zSemantics": "depth"}).status_code == 200
    project = Project.find("noz")
    assert project.image.z_semantics == "depth"
    assert project.image.num_channels == 3 and project.image.depth == 5
    assert client.get("/volume/noz/info").get_json()["depth"] == 5

    assert client.post("/project/noz", json={"zSemantics": "cycle"}).status_code == 200
    project = Project.find("noz")
    assert project.image.z_semantics == "cycle" and project.image.num_channels == 15


def test_the_edit_page_reads_time_points_either_way(tmp_path, client):
    """An ImageJ time series that states no frame interval: its time points
    import as cycles (2 x 4 = 8 channels), the import says so, and the edit
    page offers time -- which re-reads it as 2 channels over 4 frames, the
    timeline's -- and back again."""
    from plexora.server.models.project import Project

    path = tmp_path / "tl.tif"
    data = np.arange(4 * 2 * 32 * 32, dtype=np.uint16).reshape(4, 2, 32, 32)
    tifffile.imwrite(path, data, imagej=True, metadata={"axes": "TCYX"})
    register_image_datasource("tl", path)
    project = Project.find("tl")
    assert project.image.frames == 1 and project.image.num_channels == 8
    page = client.get("/edit_config/tl").get_data(as_text=True)
    assert 'id="edit_t_semantics"' in page and "a series of 4 frames" in page

    assert client.post("/project/tl", json={"tSemantics": "time"}).status_code == 200
    project = Project.find("tl")
    assert project.image.t_semantics == "time"
    assert project.image.num_channels == 2 and project.image.frames == 4
    assert client.get("/volume/tl/info").get_json()["frames"] == 4

    assert client.post("/project/tl", json={"tSemantics": "cycle"}).status_code == 200
    project = Project.find("tl")
    assert project.image.frames == 1 and project.image.num_channels == 8


def test_a_flat_image_offers_no_planes_choice(tmp_path, client):
    path = tmp_path / "flat.ome.tif"
    tifffile.imwrite(path, np.zeros((3, 32, 32), dtype=np.uint16), ome=True)
    register_image_datasource("flat", path)
    page = client.get("/edit_config/flat").get_data(as_text=True)
    assert "edit_z_semantics" not in page and "edit_t_semantics" not in page
    # And a stray value changes nothing.
    assert client.post("/project/flat", json={"zSemantics": "depth"}).status_code == 200


def test_setting_the_z_step(tmp_path, client):
    _register_volume(tmp_path)
    response = client.post("/set_pixel_size", json={"datasource": "vol", "value": 1.5,
                                                     "axis": "z"})
    assert response.get_json()["pixel_size"]["value"] == 1.5
    info = client.get("/volume/vol/info").get_json()
    assert info["spacing"]["z"]["source"] == "manual"
    assert info["spacing"]["z"]["value"] == 1.5
    metadata = client.get("/get_ome_metadata?datasource=vol").get_json()
    assert metadata["physical_size_z"] == 1.5
    assert metadata["pixel_size_z_source"] == "manual"


def test_view_state_round_trips_and_is_clamped(tmp_path, client):
    _register_volume(tmp_path)
    assert client.get("/view_state/vol").get_json() == {}
    put = client.put("/view_state/vol", json={
        "z": 99, "mode": "slab", "slab": {"z0": 4, "z1": 1, "op": "mean"},
        "layout": "nonsense"})
    stored = put.get_json()["state"]
    assert stored["z"] == 4
    assert stored["slab"]["z0"] == 1 and stored["slab"]["z1"] == 4
    assert stored["layout"] == "single"
    assert client.get("/view_state/vol").get_json()["mode"] == "slab"
    assert client.put("/view_state/vol", data="nope",
                      content_type="application/json").status_code == 400


def test_viewer_prefs_are_the_users_merged_and_clamped(client):
    """The section panes' sizes and the motion switch: stored once for the
    user (the settings file), each PUT merged over what is there."""
    from plexora import paths

    turn = {"speed": 30.0, "axis": "screen", "direction": 1}
    handles = {"visible": True, "opacity": 0.55}
    area = {"screen": 320}
    playback = {"fps": 10, "loop": True}
    cells = {"table_only": True}
    notebook = {"focus": "spotlight", "ai_fold": True, "ai_message": True}
    paths.write_settings({"data_dir": "/somewhere"})
    grid = {"on": False, "faces": "walls", "step": "auto", "opacity": 0.18, "labels": True}
    assert client.get("/viewer_prefs").get_json() == {
        "sections": {"xz": None, "yz": None}, "motion": "on", "grid": grid, "rotate": turn,
        "handles": handles, "area": area,
        "playback": playback, "cells": cells, "notebook": notebook}
    client.put("/viewer_prefs", json={"sections": {"xz": 0.4}})
    stored = client.put("/viewer_prefs", json={"motion": "off"}).get_json()["prefs"]
    assert stored == {"sections": {"xz": 0.4, "yz": None}, "motion": "off", "grid": grid,
                      "rotate": turn, "handles": handles, "area": area,
        "playback": playback, "cells": cells, "notebook": notebook}
    # Out of bounds is clamped; nonsense reads as the default.
    stored = client.put("/viewer_prefs", json={
        "sections": {"yz": 9, "xz": True}, "motion": "sometimes"}).get_json()["prefs"]
    assert stored == {"sections": {"xz": None, "yz": 0.9}, "motion": "on", "grid": grid,
                      "rotate": turn, "handles": handles, "area": area,
        "playback": playback, "cells": cells, "notebook": notebook}
    client.put("/viewer_prefs", json={"sections": {"yz": 0.0}})
    assert client.get("/viewer_prefs").get_json()["sections"]["yz"] == 0.05
    # The rest of the settings file is left alone.
    assert paths.read_settings()["data_dir"] == "/somewhere"
    assert client.put("/viewer_prefs", data="nope",
                      content_type="application/json").status_code == 400


def test_the_3d_grid_preference_is_merged_and_repaired(client):
    """The 3-D view's grid (views/volumeRenderer.js): one field at a time
    merged over what is stored, each checked on its own."""
    from plexora import paths
    from plexora.server.routes.volume_routes import normalize_grid

    paths.write_settings({})
    client.put("/viewer_prefs", json={"grid": {"on": True}})
    stored = client.put("/viewer_prefs", json={"grid": {"faces": "floor", "step": 25}}).get_json()["prefs"]
    assert stored["grid"] == {"on": True, "faces": "floor", "step": 25.0, "opacity": 0.18,
                              "labels": True}
    # Another preference leaves the grid as it was.
    client.put("/viewer_prefs", json={"motion": "off"})
    assert client.get("/viewer_prefs").get_json()["grid"]["faces"] == "floor"
    # Bounds are clamped; what does not parse reads as the default.
    assert normalize_grid({"opacity": 7, "step": 1e9})["opacity"] == 1.0
    assert normalize_grid({"step": 1e9})["step"] == 1e6
    assert normalize_grid({"opacity": 0.0})["opacity"] == 0.05
    assert normalize_grid({"on": "yes", "faces": "ceiling", "step": -5, "opacity": True,
                           "labels": 1}) == {
        "on": False, "faces": "walls", "step": "auto", "opacity": 0.18, "labels": True}
    assert normalize_grid({"step": "auto"})["step"] == "auto"
    assert normalize_grid({"step": float("nan")})["step"] == "auto"
    assert normalize_grid("nonsense")["on"] is False


def test_the_rotation_preference_is_merged_and_clamped(client):
    """How Play turns the stack in 3-D: merged field by field, the speed held
    to ROTATE_SPEED, nonsense read as the default -- and never whether it is
    turning, which a page must not open in."""
    from plexora import paths

    paths.write_settings({})
    stored = client.put("/viewer_prefs", json={"rotate": {"speed": 45}}).get_json()["prefs"]
    assert stored["rotate"] == {"speed": 45.0, "axis": "screen", "direction": 1}
    stored = client.put("/viewer_prefs", json={"rotate": {"axis": "z", "direction": -1}}).get_json()["prefs"]
    assert stored["rotate"] == {"speed": 45.0, "axis": "z", "direction": -1}
    stored = client.put("/viewer_prefs", json={"rotate": {"speed": 900, "axis": "w",
                                                          "direction": True, "on": True}}).get_json()["prefs"]
    assert stored["rotate"] == {"speed": 90.0, "axis": "screen", "direction": 1}
    stored = client.put("/viewer_prefs", json={"rotate": {"speed": 1}}).get_json()["prefs"]
    assert stored["rotate"]["speed"] == 5.0
    assert "on" not in client.get("/viewer_prefs").get_json()["rotate"]


def test_the_handles_preference_is_merged_and_clamped(client):
    """The 3-D view's cut handles: shown or not, their strength -- the
    user's, for every image, merged field by field."""
    from plexora import paths

    paths.write_settings({})
    stored = client.put("/viewer_prefs", json={"handles": {"visible": False}}).get_json()["prefs"]
    assert stored["handles"] == {"visible": False, "opacity": 0.55}
    stored = client.put("/viewer_prefs", json={"handles": {"opacity": 0.9}}).get_json()["prefs"]
    assert stored["handles"] == {"visible": False, "opacity": 0.9}
    stored = client.put("/viewer_prefs", json={"handles": {"opacity": 7, "visible": "no"}}).get_json()["prefs"]
    assert stored["handles"] == {"visible": True, "opacity": 1.0}
    stored = client.put("/viewer_prefs", json={"handles": {"opacity": 0}}).get_json()["prefs"]
    assert stored["handles"]["opacity"] == 0.15


def test_the_3d_cut_is_kept_and_repaired(tmp_path, client):
    """How the 3-D view is cut (`inspect`, image units) round-trips through
    the view state, repaired: a known mode, axes with one on, ranges ordered,
    z inside the stack -- and a state saved without one comes back without
    one (the client then opens whole, or migrates an old clip range). What
    only the section and slab cuts had (a slab's thickness and composite,
    the planes' opacity, the context, the linked panes) is not kept, and the
    view state has no section position."""
    _register_volume(tmp_path)
    plain = client.put("/view_state/vol", json={"z": 2, "mode": "volume"}).get_json()["state"]
    assert "inspect" not in plain
    assert "section" not in plain
    stored = client.put("/view_state/vol", json={
        "z": 2, "mode": "volume", "volume": {"interpolation": "nearest"},
        "section": {"x": 400, "y": 120},
        "inspect": {"mode": "crop", "tool": "cutaway", "axes": {"x": True, "z": True, "y": "yes"},
                    "crop": {"x": [600, 100], "z": [9, -2], "y": [1, 2, 3]},
                    "cutaway": {"z": {"at": 99, "keep": "sideways"}},
                    "slab": {"thickness": {"z": 0, "x": 12}, "composite": "median"},
                    "opacity": 4, "context": -1, "face": "true", "linkPanes": True}}).get_json()["state"]
    assert "section" not in stored
    inspect = stored["inspect"]
    assert inspect["mode"] == "crop"
    assert inspect["tool"] == "crop"                   # a tool that is on is the mode
    assert inspect["axes"] == {"x": True, "y": False, "z": True}
    assert inspect["crop"]["x"] == [100.0, 600.0]
    assert inspect["crop"]["z"] == [0, 4]              # the stack's 5 planes
    assert "y" not in inspect["crop"]
    assert inspect["cutaway"]["z"] == {"at": 4, "keep": "hi"}
    assert inspect["face"] is False
    for gone in ("slab", "opacity", "context", "linkPanes"):
        assert gone not in inspect, gone
    assert stored["volume"]["interpolation"] == "nearest"
    again = client.get("/view_state/vol").get_json()
    assert again["inspect"] == inspect
    nothing = client.put("/view_state/vol", json={"mode": "volume", "inspect": {"axes": {}}}).get_json()["state"]
    assert nothing["inspect"]["mode"] == "full" and nothing["inspect"]["tool"] == "cutaway"
    assert nothing["inspect"]["axes"] == {"x": True, "y": False, "z": False}


def test_the_area_preference_is_a_side_on_screen_kept_in_bounds(client):
    """The Area tool's square: its side on screen, CSS pixels, the user's,
    for every image, kept in bounds; a side saved in microns or image pixels
    (before the square kept its size on screen) reads as the default."""
    from plexora import paths

    paths.write_settings({})
    assert client.get("/viewer_prefs").get_json()["area"] == {"screen": 320}
    stored = client.put("/viewer_prefs", json={"area": {"screen": 200.4}}).get_json()["prefs"]
    assert stored["area"] == {"screen": 200}
    stored = client.put("/viewer_prefs", json={"area": {"screen": 2}}).get_json()["prefs"]
    assert stored["area"] == {"screen": 64}
    stored = client.put("/viewer_prefs", json={"area": {"screen": 1e9}}).get_json()["prefs"]
    assert stored["area"] == {"screen": 4096}
    for bad in ({"screen": "lots"}, {"screen": True}, {"um": 150, "px": 1024}, "everything"):
        stored = client.put("/viewer_prefs", json={"area": bad}).get_json()["prefs"]
        assert stored["area"] == {"screen": 320}, bad


def test_viewer_prefs_keep_plays_rate_and_loop(client):
    """A time series' Play: the rate asked for, rounded and clamped to
    1-60, and whether it loops; each PUT merged over what is there."""
    from plexora import paths

    paths.write_settings({})
    assert client.get("/viewer_prefs").get_json()["playback"] == {"fps": 10, "loop": True}
    stored = client.put("/viewer_prefs", json={"playback": {"fps": 20.4}}).get_json()["prefs"]
    assert stored["playback"] == {"fps": 20, "loop": True}
    stored = client.put("/viewer_prefs", json={"playback": {"loop": False}}).get_json()["prefs"]
    assert stored["playback"] == {"fps": 20, "loop": False}
    stored = client.put("/viewer_prefs", json={"playback": {"fps": 500}}).get_json()["prefs"]
    assert stored["playback"]["fps"] == 60
    stored = client.put("/viewer_prefs", json={"playback": {"fps": 0}}).get_json()["prefs"]
    assert stored["playback"]["fps"] == 1
    for bad in ({"fps": "fast", "loop": "yes"}, {"fps": True}, "always"):
        paths.write_settings({})
        stored = client.put("/viewer_prefs", json={"playback": bad}).get_json()["prefs"]
        assert stored["playback"] == {"fps": 10, "loop": True}, bad


def test_the_3d_area_is_kept_and_saved_areas_are_not(tmp_path, client):
    """`volume.area` -- the part of the image the 3-D view draws -- round-trips,
    its corner never negative and its sides more than nothing (the browser cuts
    it to the image). Saved areas were retired for bookmarks (Figure Builder
    captures): a stored `volume.saved` is dropped."""
    _register_volume(tmp_path)
    plain = client.put("/view_state/vol", json={"mode": "volume"}).get_json()["state"]
    assert plain["volume"]["area"] is None and "saved" not in plain["volume"]
    stored = client.put("/view_state/vol", json={"mode": "volume", "volume": {
        "area": {"x": -5, "y": 10.5, "width": 300, "height": 200}}}).get_json()["state"]
    assert stored["volume"]["area"] == {"x": 0.0, "y": 10.5, "width": 300.0, "height": 200.0}
    assert client.get("/view_state/vol").get_json()["volume"]["area"] == stored["volume"]["area"]
    for bad in ({"x": 0, "y": 0, "width": 0, "height": 5}, {"x": "a", "y": 0, "width": 5, "height": 5},
                {"x": 0, "y": 0, "width": float("nan"), "height": 5}, [1, 2, 3, 4], "everything"):
        state = client.put("/view_state/vol", json={"mode": "volume", "volume": {"area": bad}}).get_json()
        assert state["state"]["volume"]["area"] is None, bad
    old = client.put("/view_state/vol", json={"mode": "volume", "volume": {"saved": [
        {"id": "a", "name": "first", "area": {"x": 0, "y": 0, "width": 10, "height": 10}}]}}).get_json()
    assert "saved" not in old["state"]["volume"]


def test_a_cutaway_is_along_one_axis(tmp_path, client):
    """A cut saved over two or three axes (the corner, removed 2026-10-21)
    opens on its first, x before y before z; a crop keeps every axis."""
    _register_volume(tmp_path)
    cut = client.put("/view_state/vol", json={"mode": "volume", "inspect": {
        "mode": "cutaway", "axes": {"x": False, "y": True, "z": True},
        "axesBy": {"cutaway": {"x": True, "z": True}, "crop": {"x": True, "y": True}}}}).get_json()["state"]["inspect"]
    assert cut["axes"] == {"x": False, "y": True, "z": False}
    assert cut["axesBy"]["cutaway"] == {"x": True, "y": False, "z": False}
    assert cut["axesBy"]["crop"] == {"x": True, "y": True, "z": False}


def test_each_cut_tool_keeps_its_own_axes(tmp_path, client):
    """`tool` is the tool last chosen, kept while the cut is off; `axesBy`
    holds each tool's axes as last left. Both repaired leniently: an unknown
    tool reads as the cutaway, a tool's axes with none on as its starting
    ones -- a cutaway on X, a crop on X, Y and Z."""
    _register_volume(tmp_path)
    off = client.put("/view_state/vol", json={"mode": "volume", "inspect": {
        "mode": "full", "tool": "crop", "axes": {"y": True},
        "axesBy": {"cutaway": {"z": True, "x": "yes"}, "crop": {"x": False, "y": False}}}}).get_json()["state"]
    inspect = off["inspect"]
    assert inspect["mode"] == "full" and inspect["tool"] == "crop"
    assert inspect["axes"] == {"x": False, "y": True, "z": False}
    assert inspect["axesBy"] == {"cutaway": {"x": False, "y": False, "z": True},
                                 "crop": {"x": True, "y": True, "z": True}}
    assert client.get("/view_state/vol").get_json()["inspect"] == inspect
    odd = client.put("/view_state/vol", json={"mode": "volume", "inspect": {
        "mode": "full", "tool": "wedge", "axesBy": "nonsense"}}).get_json()["state"]["inspect"]
    assert odd["tool"] == "cutaway" and odd["axes"] == {"x": True, "y": False, "z": False}
    assert odd["axesBy"] == {"cutaway": {"x": True, "y": False, "z": False},
                             "crop": {"x": True, "y": True, "z": True}}
    # With no axes saved, the current tool's starting axes.
    crop = client.put("/view_state/vol", json={"mode": "volume", "inspect": {
        "mode": "crop"}}).get_json()["state"]["inspect"]
    assert crop["tool"] == "crop" and crop["axes"] == {"x": True, "y": True, "z": True}


def test_a_cut_saved_as_a_section_or_slab_opens_whole(tmp_path, client):
    """The section and slab cuts are gone: a view state saved with one reads
    as the whole stack, its tool the cutaway, and nothing of the old cut's
    own settings survives."""
    _register_volume(tmp_path)
    for mode in ("section", "slab"):
        stored = client.put("/view_state/vol", json={"mode": "volume", "inspect": {
            "mode": mode, "axes": {"z": True}, "slab": {"thickness": {"z": 3}, "composite": "mean"},
            "opacity": 0.5, "context": 0.3, "linkPanes": True}}).get_json()["state"]
        inspect = stored["inspect"]
        assert inspect["mode"] == "full" and inspect["tool"] == "cutaway", mode
        assert inspect["axes"] == {"x": False, "y": False, "z": True}
        for gone in ("slab", "opacity", "context", "linkPanes"):
            assert gone not in inspect, (mode, gone)


# -- whole levels and section geometry -------------------------------------


def test_a_whole_level_comes_back_as_quantized_voxels(tmp_path, client):
    entry, data = _register_volume(tmp_path)
    data_model.load_datasource("vol")
    name = entry["imageData"][1]["fullname"]
    response = client.get(f"/volume/vol/level?channel={name}&level=1")
    assert response.status_code == 200
    shape = tuple(int(v) for v in response.headers["X-Plexora-Shape"].split(","))
    assert shape == (5, 48, 40)
    voxels = np.frombuffer(response.data, dtype=np.uint8).reshape(shape)
    qmin, qmax = (float(v) for v in response.headers["X-Plexora-Window"].split(","))
    expected = np.clip(np.rint((data[0, 1, :, ::2, ::2].astype(np.float32) - qmin)
                               / (qmax - qmin) * 255), 0, 255).astype(np.uint8)
    assert np.array_equal(voxels, expected)


def test_auto_picks_the_finest_level_under_the_budget(tmp_path, client):
    entry, _ = _register_volume(tmp_path)
    name = entry["imageData"][0]["fullname"]
    full = client.get(f"/volume/vol/level?channel={name}")
    assert full.headers["X-Plexora-Level"] == "0"
    # 5 x 96 x 80 = 38400 voxels: a 1 MiB floor still fits level 0, so ask
    # for less texture side instead.
    small = client.get(f"/volume/vol/level?channel={name}&max_side=60")
    assert small.headers["X-Plexora-Level"] == "1"


def test_a_level_of_a_planar_image_is_refused(tmp_path, client):
    path = tmp_path / "flat.ome.tif"
    tifffile.imwrite(path, np.zeros((2, 32, 32), dtype=np.uint16), ome=True)
    entry = register_image_datasource("flat", path)
    name = entry["imageData"][0]["fullname"]
    assert client.get(f"/volume/flat/level?channel={name}").status_code == 400


def test_section_geometry(tmp_path, client):
    _register_volume(tmp_path)
    geometry = client.get("/volume/vol/section?view=xzy10").get_json()
    # 5 planes 2.0 um apart over 0.5 um pixels: 20 rows at level 0.
    assert geometry["height"] == 20 and geometry["width"] == 80
    assert geometry["level_shapes"] == [[20, 80], [10, 40]]
    assert client.get("/volume/vol/section?view=z1").status_code == 400


def test_the_notebooks_focus_is_merged_and_repaired(client):
    """Settings > General, Notebook focus: each control saves its own value and leaves the others."""
    from plexora import paths

    paths.write_settings({})
    client.put("/viewer_prefs", json={"notebook": {"focus": "follow"}})
    stored = client.put("/viewer_prefs", json={"notebook": {"ai_fold": False}}).get_json()["prefs"]["notebook"]
    assert stored == {"focus": "follow", "ai_fold": False, "ai_message": True}
    stored = client.put("/viewer_prefs", json={"notebook": {"focus": "loud", "ai_fold": "no"}}).get_json()["prefs"]["notebook"]
    assert stored == {"focus": "spotlight", "ai_fold": True, "ai_message": True}
