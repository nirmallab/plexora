"""Mask correction and Revert, against the stand-in worker (fake_worker.py).

What is tested is Plexora's half: which run may be corrected, the page's
edits turned into sm.im.editMask calls, SCIMAP Pro's refusal passed on as it
is, the counts, the run's files rewritten and the project pointed at them
again; and Revert deleting only the run's own files, taking them off the
project and putting an earlier pair back.
"""

import json
import time
from pathlib import Path

import pytest

from plexora.plugins.segquant.server import attach, edit, jobs
from plexora.plugins.segquant.tests.test_segquant_routes import client, post, wait_attached  # noqa: F401 - fixture

# The fake run's labels: 12 px squares on a 16 px grid from (2, 2); id 1 is at
# x, y 2..13, id 2 at 18..29 on the same row. Squares never touch.
INSIDE_1 = (6.5, 6.5)


def run_attached(c, **body):
    c.post("/settings/segquant", json={"tableFormat": "csv"})
    done = wait_attached(c, post(c, "run", **body).get_json()["id"])
    assert done["attached"]["state"] == "attached", done
    return done


def wait_mask(c, job_id, seconds=30):
    """The project's mask is converted in the background after an attach."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        reply = c.get(f"/plugins/segquant/api/edit/{job_id}/at?x={INSIDE_1[0]}&y={INSIDE_1[1]}")
        if reply.status_code == 200:
            return reply.get_json()
        time.sleep(0.1)
    raise AssertionError(f"the mask never became readable: {reply.get_json()}")


def apply(c, job_id, edits):
    return c.post(f"/plugins/segquant/api/edit/{job_id}/apply", json={"datasource": "synth", "edits": edits})


def table_ids(path):
    lines = Path(path).read_text().strip().splitlines()[1:]
    return sorted(int(line.split(",")[0]) for line in lines)


# -- the page's edits as editMask calls -------------------------------------------------


def test_edits_become_one_call_and_a_second_for_the_other_target():
    calls = edit.calls([
        {"kind": "delete", "ids": [4, 4]},
        {"kind": "merge", "ids": [9, 8]},
        {"kind": "split", "id": 3, "seeds": [[1, 1], [2, 2]]},
        {"kind": "add", "target": "nuclei", "points": [[0, 0], [5, 0], [5, 5]]},
        {"kind": "add", "target": "cells", "points": [[10, 10], [15, 10], [15, 15]]},
    ], ["cells", "nuclei"])
    assert calls[0]["delete"] == [4] and calls[0]["merge"] == [[8, 9]]
    assert calls[0]["split"] == [{"id": 3, "seeds": [[1.0, 1.0], [2.0, 2.0]]}]
    assert calls[0]["addTarget"] == "cells" and len(calls[0]["add"]) == 1
    assert calls[1] == {"add": [[[0.0, 0.0], [5.0, 0.0], [5.0, 5.0]]], "addTarget": "nuclei"}


def test_grown_cells_are_never_drawn():
    assert edit.draw_targets({"target": "nuclei", "cellExpansion": 5.0}) == (["nuclei"], True)
    assert edit.draw_targets({"target": "both"}) == (["cells", "nuclei"], False)
    with pytest.raises(edit.EditRefused, match="grown from the nuclei"):
        edit.calls([{"kind": "add", "target": "cells", "points": [[0, 0], [5, 0], [5, 5]]}], ["nuclei"])


def test_counts_say_what_was_drawn_split_deleted_and_merged():
    calls = [{"delete": [5], "merge": [[1, 2]], "split": [{"id": 3}], "add": [[]], "addTarget": "cells"}]
    results = [{"removed": [3, 5], "added": [40, 41, 42], "merged": [[1, 2]], "split": [[3, [40, 41]]], "changed": []}]
    assert edit.counts(results, calls) == {"cells": 1, "nuclei": 0, "split": 1, "deleted": 1, "merged": 1, "reshaped": 0}


# -- correcting a run ----------------------------------------------------------------------


def test_a_run_in_the_project_can_be_corrected(client):  # noqa: F811
    c, _ = client
    done = run_attached(c, target="both")
    info = c.get(f"/plugins/segquant/api/edit/{done['id']}").get_json()
    assert info["editable"] is True and info["targets"] == ["cells", "nuclei"]
    hit = wait_mask(c, done["id"])
    assert hit["id"] == 1
    assert [6, 2, 14] in hit["runs"] and hit["area"] == 144


def test_apply_runs_the_edits_and_reattaches_the_same_files(client):  # noqa: F811
    c, _ = client
    done = run_attached(c, target="both")
    wait_mask(c, done["id"])
    before = table_ids(done["files"]["table"])
    reply = apply(c, done["id"], [
        {"kind": "delete", "ids": [1]},
        {"kind": "merge", "ids": [2, 3]},
        {"kind": "split", "id": 4, "seeds": [[52.5, 4.5], [52.5, 11.5]]},
        {"kind": "add", "target": "cells", "points": [[100, 100], [110, 100], [110, 110], [100, 110]]},
    ])
    body = reply.get_json()
    assert reply.status_code == 200, body
    assert body["counts"] == {"cells": 1, "nuclei": 0, "split": 1, "deleted": 1, "merged": 1, "reshaped": 0}
    assert body["applied"] == 1 and body["of"] == 1
    after = table_ids(done["files"]["table"])
    assert 1 not in after and 3 not in after and 4 not in after and len(after) == len(before) - 1 - 1 - 1 + 2 + 1
    seen = json.loads((edit.folder(done["id"]) / "seen.json").read_text())
    assert seen["cells"] == done["files"]["cells"] and seen["store"] is None
    assert seen["quantify"]["imageId"] == "synth" and seen["quantify"]["pixelSize"] == pytest.approx(0.5)
    record = attach.read(jobs.root() / done["id"])
    assert record["state"] == "attached" and record["mask"] == done["files"]["cells"]
    info = c.get(f"/plugins/segquant/api/edit/{done['id']}").get_json()
    assert info["cells"] == len(after) and len(info["applied"]) == 1
    # The working store is found again the second time.
    again = apply(c, done["id"], [{"kind": "delete", "ids": [5]}]).get_json()
    assert again["quantified"] == "update"
    assert json.loads((edit.folder(done["id"]) / "seen.json").read_text())["store"].endswith("fake.masks.zarr")


def test_a_refused_edit_says_scimappros_reason_and_changes_nothing(client):  # noqa: F811
    c, _ = client
    done = run_attached(c, target="both")
    wait_mask(c, done["id"])
    before = Path(done["files"]["table"]).read_text()
    reply = apply(c, done["id"], [{"kind": "split", "id": 1, "seeds": [[60, 60], [6, 6]]}])
    assert reply.status_code == 422
    assert reply.get_json()["error"].startswith("split of 1: seed (60, 60) lies outside object 1")
    assert Path(done["files"]["table"]).read_text() == before
    assert not edit.state(done["id"]).get("applied")


def test_only_the_run_the_project_shows_can_be_corrected(client):  # noqa: F811
    c, _ = client
    first = run_attached(c)
    run_attached(c)
    info = c.get(f"/plugins/segquant/api/edit/{first['id']}").get_json()
    assert info["editable"] is False and "another mask" in info["reason"]
    assert apply(c, first["id"], [{"kind": "delete", "ids": [1]}]).status_code == 422


# -- Revert -------------------------------------------------------------------------------------


def test_revert_deletes_only_the_runs_files_and_takes_them_off_the_project(client, monkeypatch):  # noqa: F811
    c, made = client
    done = run_attached(c)
    folder = Path(made["image_path"]).parent
    neighbour = folder / "notes.txt"
    neighbour.write_text("the person's own")
    plan = c.get(f"/plugins/segquant/api/jobs/{done['id']}/revert").get_json()
    paths = sorted(item["path"] for item in plan["delete"])
    assert paths == sorted([done["files"]["cells"], done["files"]["nuclei"], done["files"]["table"]])
    assert plan["projectChange"] == {"project": "synth", "mask": True, "table": True, "restore": {}}
    assert c.post(f"/plugins/segquant/api/jobs/{done['id']}/revert", json={}).status_code == 400
    assert Path(done["files"]["cells"]).exists()
    from plexora.api import features

    reread = []
    monkeypatch.setattr(features, "reload_if_loaded", lambda name: reread.append(name) or True)
    reply = c.post(f"/plugins/segquant/api/jobs/{done['id']}/revert", json={"confirm": True})
    assert reply.status_code == 200, reply.get_json()
    for path in paths:
        assert not Path(path).exists()
    # The server re-reads the project, or it goes on serving the deleted table.
    assert reread == ["synth"]
    assert neighbour.exists() and Path(made["image_path"]).exists()
    now = attach.current("synth")
    assert now == {"mask": None, "table": None}
    job = c.get(f"/plugins/segquant/api/jobs/{done['id']}").get_json()
    assert job["attached"]["state"] == "reverted"
    assert (jobs.root() / done["id"] / "reverted.json").exists()
    assert c.get(f"/plugins/segquant/api/edit/{done['id']}").get_json()["editable"] is False
    assert c.get(f"/plugins/segquant/api/jobs/{done['id']}/revert").status_code == 409


def test_revert_takes_the_corrections_with_it(client):  # noqa: F811
    c, _ = client
    done = run_attached(c)
    wait_mask(c, done["id"])
    assert apply(c, done["id"], [{"kind": "delete", "ids": [1]}]).status_code == 200
    plan = c.get(f"/plugins/segquant/api/jobs/{done['id']}/revert").get_json()
    assert plan["corrections"] == 1
    assert str(edit.folder(done["id"])) in [item["path"] for item in plan["delete"]]
    c.post(f"/plugins/segquant/api/jobs/{done['id']}/revert", json={"confirm": True})
    assert not edit.folder(done["id"]).exists()


def test_revert_puts_the_earlier_pair_back(client):  # noqa: F811
    c, _ = client
    first = run_attached(c)
    second = run_attached(c)
    assert second["attached"]["previous"] == {"mask": first["files"]["cells"], "table": first["files"]["table"]}
    plan = c.get(f"/plugins/segquant/api/jobs/{second['id']}/revert").get_json()
    assert plan["projectChange"]["restore"] == {"mask": first["files"]["cells"], "table": first["files"]["table"]}
    reply = c.post(f"/plugins/segquant/api/jobs/{second['id']}/revert", json={"confirm": True}).get_json()
    assert reply["project"]["mask"] == "restored" and reply["project"]["table"] == "restored"
    now = attach.current("synth")
    assert now["mask"] == first["files"]["cells"]
    # Plexora reads a CSV table from its own copy: the first run's table, copied again.
    assert Path(now["table"]).read_text() == Path(first["files"]["table"]).read_text()
    assert Path(first["files"]["cells"]).exists() and not Path(second["files"]["cells"]).exists()


def test_revert_keeps_files_a_later_run_wrote_over(client):  # noqa: F811
    c, _ = client
    first = run_attached(c)
    second = run_attached(c, ifExists="replace")
    assert second["files"]["cells"] == first["files"]["cells"]
    plan = c.get(f"/plugins/segquant/api/jobs/{first['id']}/revert").get_json()
    assert plan["delete"] == []
    assert {item["path"] for item in plan["keep"]} == {first["files"]["cells"], first["files"]["nuclei"],
                                                      first["files"]["table"]}
    assert plan["projectChange"]["mask"] is False   # the same path, but the later run's now
    c.post(f"/plugins/segquant/api/jobs/{first['id']}/revert", json={"confirm": True})
    assert Path(second["files"]["cells"]).exists()
    assert attach.current("synth")["mask"] == second["files"]["cells"]


# -- Review: the hover, the kept original, Undo all corrections, the sweep ------------------


def test_a_hover_names_the_cell_and_its_row_of_the_table(client):  # noqa: F811
    c, _ = client
    done = run_attached(c, target="both")
    wait_mask(c, done["id"])
    cell = c.get(f"/plugins/segquant/api/edit/{done['id']}/cell?x={INSIDE_1[0]}&y={INSIDE_1[1]}").get_json()
    assert cell["id"] == 1 and cell["inTable"] is True
    # The table's Area is in pixels (144 px², a 12 px square); the card shows µm² through
    # the run's own pixel size (0.5 µm), never the pixel count under a µm² label.
    assert cell["units"] == "um" and cell["area"] == 144 * 0.5 * 0.5
    assert abs(cell["x"] - 7.5) < 1 and abs(cell["y"] - 7.5) < 1
    # Every cell has 1.0 in every marker: all tie at the middle, so the table's order stays.
    assert [name for name, _, _ in cell["markers"]] == done.get("markers", [n for n, _, _ in cell["markers"]])
    assert {place for _, _, place in cell["markers"]} <= {0.5}
    assert c.get(f"/plugins/segquant/api/edit/{done['id']}/cell?x=a&y=1").status_code == 400
    info = c.get(f"/plugins/segquant/api/edit/{done['id']}").get_json()
    assert info["maxId"] >= 1 and info["original"] is None and info["saving"] is None


def test_the_preview_says_what_drawn_cells_leave_of_the_cells_they_cover(client):  # noqa: F811
    """The page draws waiting outlines as Save will leave the mask: a covered
    cell keeps what lies outside the outline; one covered whole goes."""
    c, _ = client
    done = run_attached(c, target="both")
    wait_mask(c, done["id"])
    url = f"/plugins/segquant/api/edit/{done['id']}/preview"
    # Cells are 12 px squares: cell 1 at x, y 2..13, cell 2 at x 18..29, y 2..13.
    half = c.post(url, json={"datasource": "synth", "adds": [
        {"target": "cells", "points": [[8, 0], [24, 0], [24, 16], [8, 16]]}]}).get_json()
    assert half["hide"] == [1, 2] and half["replaces"] == [None]
    drawn = {o["id"]: o["runs"] for o in half["draw"]}
    assert drawn[1] == [[y, 2, 8] for y in range(2, 14)] and drawn[2] == [[y, 24, 30] for y in range(2, 14)]
    (new,) = [k for k in drawn if k not in (1, 2)]
    assert drawn[new] == [[y, 8, 24] for y in range(16)]           # pixel centres inside, as editMask paints
    whole = c.post(url, json={"datasource": "synth", "adds": [
        {"target": "cells", "points": [[0, 0], [16, 0], [16, 16], [0, 16]]},
        {"target": "cells", "points": [[8, 0], [24, 0], [24, 16], [8, 16]]}]}).get_json()
    drawn = {o["id"]: o["runs"] for o in whole["draw"]}
    assert whole["hide"] == [1, 2] and 1 not in drawn                # cell 1 covered whole: gone
    first, second = sorted(k for k in drawn if k != 2)
    assert drawn[first] == [[y, 0, 8] for y in range(16)]            # the later outline takes from the earlier
    bad = c.post(url, json={"datasource": "synth", "adds": [{"target": "cells", "points": [[0, 0], [1, 1]]}]})
    assert bad.status_code == 409


def test_an_area_picks_the_cells_mostly_inside_it(client, monkeypatch):  # noqa: F811
    """A drag round an area with Select or Delete takes every object with at
    least half of its pixels inside; a wide area is counted at a coarser level."""
    from plexora.plugins.segquant.server import edit

    c, _ = client
    done = run_attached(c, target="both")
    wait_mask(c, done["id"])
    url = f"/plugins/segquant/api/edit/{done['id']}/within"
    # Cells are 12 px squares: cell 1 at x, y 2..13, cell 2 at x 18..29, y 2..13.
    box = lambda x1: {"points": [[0, 0], [x1, 0], [x1, 16], [0, 16]]}
    assert c.post(url, json=box(20)).get_json() == {"ids": [1], "coarse": False}   # 2 of cell 2's 12 columns
    assert c.post(url, json=box(24)).get_json()["ids"] == [1, 2]                      # 6 of 12: half counts
    assert c.post(url, json={"points": [[40, 40], [44, 40], [44, 44]]}).get_json()["ids"] == []
    assert c.post(url, json={"points": [[0, 0], [1, 1]]}).status_code == 409
    monkeypatch.setattr(edit, "WITHIN_SIDE", 16)
    coarse = c.post(url, json=box(30)).get_json()
    assert coarse == {"ids": [1, 2], "coarse": True}


def test_the_page_grows_cells_as_scimappro_does():
    """grow_window is SCIMAP Pro's growWindow + nearestLabels, so a regrown
    cell on the page is the cell Save grows."""
    expand = pytest.importorskip("scimappro._segment.expand")
    import numpy as np

    from plexora.plugins.segquant.server import edit

    rng = np.random.default_rng(3)
    for trial in range(30):
        window = np.zeros((70, 80), np.uint32)
        for k in range(1, int(rng.integers(2, 12))):
            y, x = int(rng.integers(0, 65)), int(rng.integers(0, 75))
            window[y:y + int(rng.integers(1, 6)), x:x + int(rng.integers(1, 6))] = k
        radius = float(rng.choice([1, 1.5, 2, 3.7, 6]))
        core = (5, 60, 7, 71) if trial % 2 else None
        assert np.array_equal(edit.grow_window(window, radius, core), expand.growWindow(window, radius, core))


def test_a_nucleus_drawn_in_a_grown_cell_replaces_its_nucleus_and_regrows_it(client, monkeypatch):  # noqa: F811
    """Cells grown from nuclei: drawing a nucleus inside a cell reassigns the
    cell. The nucleus it was grown from goes (Save deletes it first), the new
    one grows outward; nothing of the old cell is left."""
    import numpy as np

    from plexora.agent import render
    from plexora.plugins.segquant.server import edit

    c, _ = client
    done = run_attached(c, target="both")
    wait_mask(c, done["id"])
    nuclei = np.zeros((128, 128), np.uint32)
    nuclei[20:30, 20:30] = 1                 # the old nucleus, off to one side of its cell
    nuclei[20:30, 60:70] = 2
    radius = 8.0
    cells = edit.grow_window(nuclei, radius)

    class Mask:
        def read_region(self, level, box, max_pixels=0):
            x0, y0, x1, y1 = box
            return cells[max(0, y0):y1, max(0, x0):x1]

    monkeypatch.setattr(render, "_mask_for", lambda record: (Mask(), "rendered", None, None))
    monkeypatch.setattr(edit, "_nuclei_window", lambda job, run, box: nuclei[box[1]:box[3], box[0]:box[2]])
    monkeypatch.setattr(edit, "draw_targets", lambda run: (["nuclei"], True))
    monkeypatch.setattr(edit, "_grown_px", lambda run: radius)
    # A nucleus drawn inside cell 1, overlapping only a corner of its old nucleus.
    outline = [[26, 26], [36, 26], [36, 36], [26, 36]]
    got = c.post(f"/plugins/segquant/api/edit/{done['id']}/preview", json={
        "datasource": "synth", "adds": [{"target": "nuclei", "points": outline}]}).get_json()
    assert got["replaces"] == [1] and 1 in got["hide"]
    assert set(got["hide"]) == {o["id"] for o in got["draw"] if o["id"] in (1, 2)} | {1}   # a neighbour that grows is redrawn, so hidden
    drawn = {o["id"]: o["runs"] for o in got["draw"]}
    assert 1 not in drawn                                   # the old cell is gone, not left as slivers
    (new,) = drawn
    expected = nuclei.copy()
    expected[expected == 1] = 0
    expected[26:36, 26:36] = 99
    grown = edit.grow_window(expected, radius)
    assert drawn[new] == edit._runs(grown == 99, 0, 0)
    # Save says the same: delete nucleus 1, then draw the outline.
    assert edit.calls([{"kind": "add", "target": "nuclei", "points": outline}], ["nuclei"], [1]) == [
        {"delete": [1], "add": [outline], "addTarget": "nuclei"}]
    # A nucleus drawn mostly in the background replaces nothing.
    assert edit.replaced_object(cells, np.pad(np.ones((4, 4), bool), ((0, 124), (100, 24)))) is None


def test_the_page_fills_an_outline_as_editmask_does():
    """Pixel centres inside, even-odd, half-open: a pixel whose centre lies on the
    right or lower edge is outside (scimappro._kernels.maskEdits.fillPolygon)."""
    from plexora.plugins.segquant.server import edit

    square = edit.fill_polygon([2, 6, 6, 2], [2, 2, 6, 6], 0, 0, (8, 8))
    assert square.sum() == 16 and square[2:6, 2:6].all()
    half = edit.fill_polygon([2.5, 6.5, 6.5, 2.5], [2, 2, 6, 6], 0, 0, (8, 8))
    assert half[2:6, 2:6].all() and not half[:, 6].any()


def test_a_cells_markers_are_ranked_by_where_it_sits_among_the_images_cells(tmp_path):
    """50 channels: the card's first lines are the markers this cell is bright
    in for this image, not the table's first columns."""
    import numpy as np
    import pandas as pd

    from plexora.plugins.segquant.server import edit

    rng = np.random.default_rng(0)
    n = 500
    columns = {"CellID": np.arange(1, n + 1)}
    columns.update({f"M{j}": rng.normal(100 + j * 10, 5, n) for j in range(50)})   # later = brighter overall
    columns.update({f"M{j}_nuclear": np.zeros(n) for j in range(50)})               # another layer
    columns.update({"X_centroid": 1.0, "Y_centroid": 1.0, "Area": 100.0, "Eccentricity": 0.5})
    frame = pd.DataFrame(columns)
    frame.loc[6, "M3"] = 1e6        # cell 7: brightest of all in M3, dimmest in M49
    frame.loc[6, "M49"] = -1e6
    path = tmp_path / "t.csv"
    frame.to_csv(path, index=False)

    table = edit._table(str(path))
    assert table["markers"] == [f"M{j}" for j in range(50)]       # no layer, centroid or shape column
    ranked = edit.rank_markers(table["markers"], table["read"](6), table["grid"])
    assert len(ranked) == 50
    assert ranked[0][0] == "M3" and ranked[0][2] > 0.999      # the cell is the grid's top: half a tie
    assert ranked[-1][0] == "M49" and ranked[-1][2] < 0.001
    places = [place for _, _, place in ranked]
    assert places == sorted(places, reverse=True)


def test_ranking_ties_keep_the_column_order_and_a_missing_value_goes_last():
    import numpy as np

    from plexora.plugins.segquant.server import edit

    grid = np.vstack([np.linspace(0, 1, edit.RANK_GRID)] * 3)
    ranked = edit.rank_markers(["a", "b", "c"], [0.5, float("nan"), 0.5], grid)
    assert [r[0] for r in ranked] == ["a", "c", "b"]
    assert ranked[-1][2] is None
    assert edit.rank_markers(["a"], [1.0], None) == [["a", 1.0, None]]


def test_the_first_save_keeps_the_files_and_undo_all_puts_them_back(client):  # noqa: F811
    c, _ = client
    done = run_attached(c, target="both")
    wait_mask(c, done["id"])
    files = done["files"]
    before = {k: Path(files[k]).read_bytes() for k in ("cells", "nuclei", "table")}
    assert apply(c, done["id"], [{"kind": "delete", "ids": [1]}]).status_code == 200
    assert apply(c, done["id"], [{"kind": "delete", "ids": [2]}]).status_code == 200
    info = c.get(f"/plugins/segquant/api/edit/{done['id']}").get_json()
    kept = info["original"]
    assert set(kept["files"]) == {"cells", "nuclei", "table"} and kept["appliedBefore"] == 0
    assert kept["until"] - kept["at"] == edit.KEEP_ORIGINAL_SECONDS
    # Kept once: the second save did not copy the once-corrected files over them.
    assert Path(kept["files"]["table"]["copy"]).read_bytes() == before["table"]
    assert Path(files["table"]).read_bytes() != before["table"]
    assert c.post(f"/plugins/segquant/api/edit/{done['id']}/restore", json={"datasource": "synth"}).status_code == 400
    back = c.post(f"/plugins/segquant/api/edit/{done['id']}/restore", json={"datasource": "synth", "confirm": True})
    assert back.status_code == 200, back.get_json()
    assert back.get_json()["undone"] == 2
    assert {k: Path(files[k]).read_bytes() for k in before} == before
    info = c.get(f"/plugins/segquant/api/edit/{done['id']}").get_json()
    assert info["applied"] == [] and info["editable"] is True
    assert attach.read(jobs.root() / done["id"])["state"] == "attached"
    # Revert deletes the kept copies with the run.
    plan = c.get(f"/plugins/segquant/api/jobs/{done['id']}/revert").get_json()
    assert any(item["kind"] == "original" for item in plan["delete"])


def test_a_save_and_undo_all_reread_the_loaded_project_before_the_page_is_told(client, monkeypatch):  # noqa: F811
    """The files change under the same paths. A loaded project still holds the
    old mask and caches its tiles under the current generation, so the page's
    next tiles were the old mask's -- the screen one save behind (seen in a
    browser 2026-12-13). Re-read first, then the open pages are told."""
    from plexora.api import features

    c, _ = client
    done = run_attached(c, target="both")
    wait_mask(c, done["id"])
    order = []
    monkeypatch.setattr(features, "reload_if_loaded", lambda name: order.append(("reread", name)) or True)
    monkeypatch.setattr(attach, "_notify", lambda name, hard=True: order.append(("notify", name, hard)))
    assert apply(c, done["id"], [{"kind": "delete", "ids": [1]}]).status_code == 200
    assert order == [("reread", "synth"), ("notify", "synth", False)]
    order.clear()
    back = c.post(f"/plugins/segquant/api/edit/{done['id']}/restore", json={"datasource": "synth", "confirm": True})
    assert back.status_code == 200, back.get_json()
    assert order == [("reread", "synth"), ("notify", "synth", False)]


def test_the_sweep_deletes_kept_files_after_a_week(client):  # noqa: F811
    c, _ = client
    done = run_attached(c, target="both")
    wait_mask(c, done["id"])
    assert apply(c, done["id"], [{"kind": "delete", "ids": [1]}]).status_code == 200
    kept = c.get(f"/plugins/segquant/api/edit/{done['id']}").get_json()["original"]
    assert edit.sweep(now=kept["at"] + edit.KEEP_ORIGINAL_SECONDS - 60) == []
    assert edit.sweep(now=kept["at"] + edit.KEEP_ORIGINAL_SECONDS + 1) == [done["id"]]
    assert not (jobs.root() / done["id"] / "original").exists()
    info = c.get(f"/plugins/segquant/api/edit/{done['id']}").get_json()
    assert info["original"]["gone"] is True
    refused = c.post(f"/plugins/segquant/api/edit/{done['id']}/restore", json={"datasource": "synth", "confirm": True})
    assert refused.status_code == 409 and "a week" in refused.get_json()["error"]
    # Later saves do not keep the already-corrected files as if they were the original.
    assert apply(c, done["id"], [{"kind": "delete", "ids": [2]}]).status_code == 200
    assert not (jobs.root() / done["id"] / "original").exists()


def test_a_run_that_ended_while_no_server_watched_is_finished_by_adopt(client, monkeypatch):  # noqa: F811
    c, _ = client
    done = run_attached(c, target="both")
    folder = jobs.root() / done["id"]
    (folder / "attached.json").unlink()                  # as if the server had died before attaching
    monkeypatch.setattr(jobs, "_adopted_already", False)
    jobs._finishing.discard(done["id"])                  # noqa: SLF001
    jobs.adopt()
    deadline = time.monotonic() + 20
    while not attach.read(folder) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert attach.read(folder)["state"] == "attached"
