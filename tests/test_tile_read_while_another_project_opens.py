"""A tile being read when another project opens on the same server.

One process holds one loaded project. Two viewers on it take turns: opening B
closes A's mask file and swaps the image, while a request for A's tile may be
half way through its read. That tile used to be a 500 (the mask's file closed
under the read), or B's pixels under A's address, which the browser keeps.
"""

import io

import numpy as np
import pytest
import tifffile
from PIL import Image

from plexora import app
from plexora.datasource import register_image_datasource
from plexora.server.models import data_model
from plexora.server.routes import data_routes, import_routes

from tests.test_data_model_mask_kept_when_reload_fails import _join_segmentation_threads

A, B = "tile_race_a", "tile_race_b"


@pytest.fixture
def pair(tmp_path):
    for number, name in ((1, A), (2, B)):
        tifffile.imwrite(tmp_path / f"{name}.tif", np.full((2, 256, 256), 100 * number, np.uint16))
        labels = np.zeros((256, 256), dtype=np.uint32)
        labels[20:200, 20:200] = number
        tifffile.imwrite(tmp_path / f"{name}_mask.tif", labels)
        register_image_datasource(name, tmp_path / f"{name}.tif", channel_names=["DNA", "CD3"])
        data_model.load_datasource(name)
        import_routes.attach_segmentation(name, str(tmp_path / f"{name}_mask.tif"))
        _join_segmentation_threads()
    data_routes._tile_png_cache.clear()
    return app.test_client()


def _address(mask):
    """The tile channel of A's mask, or of its first image channel."""
    keys = [row["src"].rstrip("/").split("/")[-1].removesuffix("_files")
            for row in data_model.config[A]["imageData"]]
    return next(key for key in keys if data_model._parse_channel(key)[1] == mask)


def _open_b_during(monkeypatch):
    """B opens after A's tile found its pyramid and before it reads it."""
    real, left = data_model.read_tile, [1]

    def read_tile(*args, **kwargs):
        if left[0]:
            left[0] -= 1
            data_model.load_datasource(B)
        return real(*args, **kwargs)

    monkeypatch.setattr(data_model, "read_tile", read_tile)
    return left


def _tile(client, channel):
    return client.get(f"/generated/data/{A}/{channel}/0/0_0.png?q=hd")


def test_a_mask_tile_survives_another_project_opening(pair, monkeypatch):
    data_model.load_datasource(A)
    mask = _address(mask=True)
    # Read once: a TIFF closed before its first read opens itself again.
    data_model.read_tile(data_model.seg, None, "0", "0_0", 256, 256)
    left = _open_b_during(monkeypatch)
    response = _tile(pair, mask)
    assert left == [0]
    assert response.status_code == 200
    assert int(np.asarray(Image.open(io.BytesIO(response.data)))[..., 0].max()) == 1


def test_an_image_tile_is_never_the_other_projects(pair, monkeypatch):
    data_model.load_datasource(A)
    channel = _address(mask=False)
    real, left = data_model._parse_channel, [2]

    def parse(channel):
        # The second is generate_zarr_png's: past its own ensure_loaded, before it takes the pyramid.
        if left[0]:
            left[0] -= 1
            if not left[0]:
                data_model.load_datasource(B)
        return real(channel)

    monkeypatch.setattr(data_model, "_parse_channel", parse)
    response = _tile(pair, channel)
    assert left == [0]
    assert response.status_code == 200
    assert int(np.asarray(Image.open(io.BytesIO(response.data))).max()) == 100


def test_a_read_that_fails_by_itself_is_not_retried(pair, monkeypatch):
    data_model.load_datasource(A)
    calls = []

    def broken(*args, **kwargs):
        calls.append(1)
        raise OSError("the disk said no")

    monkeypatch.setattr(data_model, "read_tile", broken)
    channel = _address(mask=False)
    with pytest.raises(OSError):
        data_routes._get_tile_png_bytes(A, channel, "0", "0_0", "hd")
    assert len(calls) == 1
