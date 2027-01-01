"""Pictures of cells (server/showcells.py): what the live AI test of 2026-12-31 found. CD8 T cells with a CD8 of 1,783 to
3,125 against a background of 200 were called negative from the color of the picture; and a picture of a region was asked
for, its tool was loaded and never called."""

from __future__ import annotations

import io

import numpy as np
import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from PIL import Image  # noqa: E402

from plexora.agent import registry  # noqa: E402
from plexora.plugins.scimap.server import embedding, notebooks, regions, showcells, store, viewertools  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402, F401
from plexora.plugins.scimap.tests.test_forgiving_calls import _done, hands  # noqa: E402, F401


@pytest.fixture
def drawing(monkeypatch, hands):  # noqa: F811
    """The notebook's cells with images behind them: the gallery and the region answer with a tile, and say where."""
    work = notebooks.work_of(store.load(hands.world.id))
    monkeypatch.setattr(regions, "images_of", lambda document, w: [{"name": i, "project": f"p {i}"} for i in work["images"]])
    monkeypatch.setattr(showcells, "_has_image", lambda project: True)
    monkeypatch.setattr(showcells, "_channels", lambda project, markers: {**{m: m for m in markers}, None: "DNA"})
    monkeypatch.setattr(showcells, "_id_column", lambda w: "imageid_number")
    monkeypatch.setattr(showcells, "_ids", lambda path, column: list(range(work["n_cells"])))
    monkeypatch.setattr(viewertools, "capabilities", lambda: {n: type("C", (), {"name": n}) for n in
                                                              ("render_cell_gallery", "render_region")})
    tile = io.BytesIO()
    Image.new("RGB", (40, 30), (255, 214, 10)).save(tile, "PNG")
    asked, real = [], registry.invoke

    def invoke(session, name, arguments=None, **kw):
        if name not in ("render_cell_gallery", "render_region"):
            return real(session, name, arguments, **kw)
        asked.append((name, arguments))
        tiles = [{"cell_id": i, "x": 100.0 + 10 * k, "y": 50.0} for k, i in enumerate(arguments.get("cell_ids") or ())]
        return {"ok": True, "result": {"_images": [tile.getvalue()], "manifest": {"tiles": tiles}}}
    monkeypatch.setattr(registry, "invoke", invoke)
    hands.asked, hands.work = asked, work
    hands.kind = str(next(c for c in work["columns"] if "type" in c["name"].lower())["categories"][0])
    return hands


def test_the_values_of_the_cells_drawn_come_with_the_picture(drawing):
    image = drawing.work["images"][0]
    said = _done(drawing("scimap_show_cells", group=drawing.kind, image=image, n=6))
    ids = drawing.asked[0][1]["cell_ids"]
    first = next(iter(said["colors"]))
    values = embedding.marker_values(drawing.work, first)
    assert len(said["cells"]) == len(ids) == 6
    for line, i in zip(said["cells"], ids):
        assert line.startswith(f"{image} #{i}: {first} {showcells._number(float(values[i]))}") and "at x " in line  # noqa: SLF001
    measured = said["images"][image]["measured"][first]
    assert measured["above_others"].endswith("of 6") and measured["others_median"] and "never from the colors" in said["how_to_read"]


def test_a_bright_artifact_over_some_cells_does_not_hide_that_the_others_are_positive():
    rng = np.random.default_rng(0)
    values = np.concatenate([rng.uniform(1783, 3125, 24), rng.normal(200, 15, 700), np.full(100, 12_000.0)])
    found = showcells._held_against(values, np.arange(24), np.arange(24, 824))  # noqa: SLF001
    assert found["above_others"] == "24 of 24" and found["shown"].startswith("1,")


@pytest.mark.parametrize("group, drawn, first", [
    ("CD8 T cell", ["CD3", "CD8"], "CD8"), ("CD8 T cell", ["CD3", "CD8a"], "CD8a"), ("CD4 T cell", ["CD45", "CD4"], "CD4"),
    ("Macrophage", ["CD68", "CD163"], "CD68"), ("Ki67+ tumor", ["PanCK", "Ki67"], "Ki67")])
def test_the_marker_a_group_is_named_by_is_the_one_in_question(group, drawn, first):
    assert showcells._asked_first(group, drawn)[0] == first  # noqa: SLF001


def test_the_other_marker_is_blue_and_the_nuclei_stay_gray():
    picture = Image.new("RGB", (2, 1))
    picture.putpixel((0, 0), (255, 214, 10))
    picture.putpixel((1, 0), (120, 120, 120))
    blue = showcells._in_blue(picture)  # noqa: SLF001
    assert blue.getpixel((0, 0)) == (10, 214, 255) and blue.getpixel((1, 0)) == (120, 120, 120)


def test_the_region_is_drawn_in_the_same_call_and_is_a_file_of_its_own(drawing):
    image = drawing.work["images"][0]
    said = _done(drawing("scimap_show_cells", cell_type=drawing.kind, image=image, n=6, region=True))  # the name reached for first
    name, given = drawing.asked[-1]
    assert name == "render_region" and given["project"] == f"p {image}"
    box = given["bounds"]
    assert box["x"] <= 100 and box["x"] + box["width"] >= 150 and len(given["channels"]) == 2
    assert said["regions"][0]["image"] == image and said["regions"][0]["file"] != said["file"]
    from plexora.plugins.scimap.server import handson

    assert handson.file_of(drawing.world.id, said["regions"][0]["file"]).is_file()


def test_the_region_tool_names_the_images_of_this_notebook(drawing):
    """Its `project` was "a name `list_projects` returns", a tool the conversation does not have."""
    from plexora.plugins.scimap.server import assistant

    backend = assistant._backend_class()(assistant.service(drawing.world.id), None, None)  # noqa: SLF001
    project = backend.definition("render_region")["input_schema"]["properties"]["project"]["description"]
    assert drawing.work["images"][0] in project and "list_projects" not in project


def test_words_to_remember_are_taken_under_the_name_reached_for_first(hands):  # noqa: F811
    from plexora.plugins.scimap.server import notes

    cap = next(s for s in notes.specs(*_models()) if s["tool_name"] == "scimap_write_down")
    given = cap["input_model"](notebook_id="nb_1", note="These are crypts", quote="these are normal crypts")
    assert given.do == "remember" and given.text == "These are crypts"


def _models():
    from plexora.agent.schemas import AgentModel

    return AgentModel, {}, lambda call: {}
