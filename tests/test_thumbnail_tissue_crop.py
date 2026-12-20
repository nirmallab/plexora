"""A split piece's card shows its own tissue, as the viewer opens on it (2026-12-20).

The thumbnail is a coarse level of the whole image; a piece project records the
box of its cells (`tissueBox`), and the card is that box with a margin -- a
slice of the array already read, nothing more.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from plexora.server.models import data_model


def _project(box, width=1000, height=500):
    return SimpleNamespace(extra={"tissueBox": box} if box is not None else {},
                           image=SimpleNamespace(width=width, height=height))


def test_a_piece_card_is_cut_to_its_box_with_a_margin():
    plane = np.zeros((50, 100))                         # a tenth of 1000 x 500
    out = data_model._crop_to_tissue(plane, _project([100, 100, 300, 300]))
    # 6% of the box's 200 px larger side = 12 px each way, then a tenth.
    assert out.shape == (23, 23) or out.shape == (24, 24)
    rgb = np.zeros((50, 100, 3))
    assert data_model._crop_to_tissue(rgb, _project([100, 100, 300, 300])).shape[2] == 3


def test_the_whole_image_when_there_is_no_usable_box():
    plane = np.zeros((50, 100))
    for project in (_project(None), _project([0, 0, 1000, 500]), _project([5, 5, 5, 5]),
                    _project(["a", 1, 2, 3]), _project([1, 2, 3]), _project([100, 100, 300, 300], width=None)):
        assert data_model._crop_to_tissue(plane, project) is plane
