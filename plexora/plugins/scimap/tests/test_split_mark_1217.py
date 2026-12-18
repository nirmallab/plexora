"""An image split into tissue pieces says so (owner, 2026-12-17: "deactivate the original project, have at
least a tag that it has been split"). The original stays a project of its own; its record names the pieces
(`splitInto`), its library card carries "Split into N pieces", and the viewer's notice reads the same record.
The pieces never inherit the mark, a piece deleted from the library stops counting, and deleting the notebook
takes the mark off."""
from __future__ import annotations

import pytest

import plexora
from plexora import api
from plexora.plugins.scimap.server import pieceprojects
from plexora.plugins.scimap.tests.test_pieces_carry_1217 import _image, _working, library  # noqa: F401


def _cards(client):
    response = client.get("/projects")
    assert response.status_code == 200
    return {c["name"]: c for c in response.get_json()}


def _split_notebook(library):  # noqa: F811
    from plexora.plugins.scimap.server import notebooks, store

    parent, frame = _image(library)
    path = _working(library, frame)
    renamed = {"img_s1": "img", "img_s2": "img"}
    work = {"path": str(path), "images": ["img_s1", "img_s2"], "image_pieces": renamed, "image_column": "imageid",
            "cell_column": "CellID", "x_column": "X_centroid", "y_column": "Y_centroid"}
    document = notebooks.create("project", parent, data="ask")
    made = pieceprojects.make(document, work, renamed)
    store.mutate(document["id"], lambda doc: doc.__setitem__("working", {**work, "piece_projects": made}))
    marked = pieceprojects.mark_split(store.load(document["id"]) | {"id": document["id"]}, work, renamed, made)
    return parent, document, work, renamed, made, marked


def test_the_image_is_marked_split_and_its_pieces_are_not(library):  # noqa: F811
    parent, document, _work, _renamed, made, marked = _split_notebook(library)
    assert marked == {parent: sorted(made.values())}
    client = plexora.app.test_client()
    cards = _cards(client)
    assert cards[parent]["split"] == {"pieces": sorted(made.values()), "by": [document["title"]]}
    assert all(cards[p]["split"] is None for p in made.values())

    # The viewer's notice reads the same record, with each piece's title.
    body = client.get(f"/plugins/scimap/api/split?project={parent}").get_json()
    assert [p["project"] for p in body["split"]["pieces"]] == sorted(made.values())
    assert client.get(f"/plugins/scimap/api/split?project={made['img_s1']}").get_json()["split"] is None
    assert client.get("/plugins/scimap/api/split?project=nothing").get_json()["split"] is None

    # A piece deleted from the library stops counting; with none left the image is not split.
    api.delete_project(made["img_s1"])
    assert _cards(client)[parent]["split"]["pieces"] == [made["img_s2"]]
    api.delete_project(made["img_s2"])
    assert _cards(client)[parent]["split"] is None


def test_a_piece_made_from_a_marked_image_does_not_carry_the_mark(library):  # noqa: F811
    parent, document, work, renamed, made, _marked = _split_notebook(library)
    # A piece project deleted from the library is made again, copied from the image, which is marked now.
    api.delete_project(made["img_s1"])
    again = pieceprojects.make(document, {**work, "piece_projects": made}, renamed)
    assert again["img_s1"] in api.list_projects()
    from plexora.server.models.project import Project

    assert pieceprojects.MARK in Project.find(parent).extra
    assert pieceprojects.MARK not in Project.find(again["img_s1"]).extra


def test_undoing_the_split_and_deleting_the_notebook_take_the_mark_off(library):  # noqa: F811
    from plexora.plugins.scimap.server import notebooks

    parent, document, work, renamed, made, _marked = _split_notebook(library)
    client = plexora.app.test_client()
    # Undone: one sample again, no piece projects.
    pieceprojects.mark_split(document, work, {}, {})
    assert _cards(client)[parent]["split"] is None
    pieceprojects.mark_split(document, work, renamed, made)
    assert _cards(client)[parent]["split"] is not None
    notebooks.delete_notebooks([document["id"]])
    assert _cards(client)[parent]["split"] is None
    from plexora.server.models.project import Project

    assert pieceprojects.MARK not in Project.find(parent).extra


def test_a_notebook_split_before_the_mark_marks_its_image_when_opened(library):  # noqa: F811
    from plexora.plugins.scimap.server import notebooks

    parent, document, work, _renamed, made, _marked = _split_notebook(library)
    pieceprojects.mark_split(document, work, {}, {})          # as a split made before the mark existed
    client = plexora.app.test_client()
    assert _cards(client)[parent]["split"] is None
    pieceprojects._MARKED.clear()  # noqa: SLF001 -- a new process
    notebooks.view(document["id"], check=True)               # the notebook page opening
    assert _cards(client)[parent]["split"]["pieces"] == sorted(made.values())
