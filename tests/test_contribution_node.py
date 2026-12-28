"""A contribution from a project whose image, mask and table are on a data node
(a real second process): the same bundle as from local files, or a clear no."""

from __future__ import annotations

import io
import json
import zipfile

import numpy as np
import pytest
from PIL import Image

from plexora.contribution import crops, service
from plexora.contribution.permission import NotAllowed
from plexora.server.models.project import Project
from tests.contribution_fixtures import TERMS, decide, make_project
from tests.node_harness import node_process, register  # noqa: F401 - fixture


def test_a_project_on_a_data_node_gives_the_same_bundle_and_a_stopped_node_is_said(
        plexora_data_root, license_issuer, node_process):  # noqa: F811
    import tifffile

    from plexora import nodes

    license_issuer.install(license_issuer.issue(ent=["ai"], con=TERMS))
    name = make_project(plexora_data_root)
    folder = plexora_data_root / "_oakhaven"
    decide(name)
    local = service.preview(Project.find(name))
    node = node_process(f"image:slide={folder / 'bexley.ome.tif'}", f"segmentation:cells={folder / 'bexley-mask.tif'}",
                        f"table:table={folder / 'bexley.csv'}")
    register("far", node)
    nodes.attach_image(name, node="far", resource_id="slide", channel_names=Project.find(name).image.channel_names)
    nodes.attach_segmentation(name, node="far", resource_id="cells")
    nodes.attach_table(name, node="far", resource_id="table")
    project = Project.find(name)
    assert {project.resource(kind).node for kind in ("image", "segmentation", "table")} == {"far"}

    made = service.preview(project)
    assert made.counts() == local.counts() and made.counts()["masks"] > 2
    image = tifffile.imread(folder / "bexley.ome.tif")
    with zipfile.ZipFile(io.BytesIO(made.data)) as archive:
        for crop, (x, y, side) in zip(json.loads(archive.read("manifest.json"))["crops"], made.places):
            pixels = np.asarray(Image.open(io.BytesIO(archive.read(f"crops/{crop['id']}/c0.png"))))
            at = 1 if crop["channels"][0] == "m:cd8" else 0
            assert side == crops.SIDE and np.array_equal(pixels, image[at, y:y + side, x:x + side])
    node.stop()
    with pytest.raises(NotAllowed) as caught:
        service.preview(Project.find(name))
    assert caught.value.code in ("unreadable", "identifying")
