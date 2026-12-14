"""Fine-tune model, against the stand-in worker (fake_worker.py).

What is tested is Plexora's half: a box segmented with the page's settings
into a working store with a margin, its objects (taught or cut by the edge),
corrections applied at once and counted, the boxes kept per dataset or image,
the held-out box, and the training run handed to the job store with what
sm.im.trainingSet and sm.im.fineTune need.
"""

import json
from pathlib import Path

from plexora.plugins.segquant.server import jobs, training
from plexora.plugins.segquant.tests.test_segquant_routes import client, post, wait  # noqa: F401 - fixture


def get(c, path):
    return c.get(f"/plugins/segquant/api/{path}?datasource=synth")


def test_a_box_is_segmented_with_a_margin_and_only_whole_objects_count(client):  # noqa: F811
    c, made = client
    reply = post(c, "train/box", box=[64, 64, 192, 192], model="instanseg-fluorescence", target="cells")
    assert reply.status_code == 200, reply.get_json()
    state = reply.get_json()
    [box] = state["boxes"]
    assert box["box"] == [64, 64, 192, 192]
    assert box["read"] == [0, 0, 256, 256]                    # the margin, clipped to the image
    assert box["targets"] == ["cells"]
    # Fake squares sit on a 16 px grid from 2: eight a side lie wholly inside the box.
    assert box["counts"] == {"cells": 64}
    assert state["objects"] == 64 and state["model"] == "instanseg-fluorescence"
    seen = json.loads((Path(box["store"]) / "trainbox.json").read_text())
    assert seen["region"] == [0, 0, 256, 256] and "cellExpansion" not in seen
    assert seen["label"] == box["label"] and seen["label"].startswith("train-")

    found = get(c, f"train/box/{box['id']}/objects").get_json()["cells"]
    assert len(found) == 225 and sum(o["inside"] for o in found) == 64


def test_a_correction_is_applied_at_once_and_counted(client):  # noqa: F811
    c, _ = client
    box = post(c, "train/box", box=[64, 64, 192, 192]).get_json()["boxes"][0]
    inside = next(o for o in get(c, f"train/box/{box['id']}/objects").get_json()["cells"] if o["inside"])
    reply = post(c, f"train/box/{box['id']}/edit", edits=[{"kind": "delete", "ids": [inside["id"]]}])
    assert reply.status_code == 200, reply.get_json()
    body = reply.get_json()
    assert all(o["id"] != inside["id"] for o in body["objects"]["cells"])
    assert body["state"]["boxes"][0]["counts"] == {"cells": 63}
    assert body["state"]["boxes"][0]["edits"] == 1
    refused = post(c, f"train/box/{box['id']}/edit", edits=[{"kind": "delete", "ids": [99999]}])
    assert refused.status_code == 409 and "99999" in refused.get_json()["error"]


def test_boxes_too_close_too_small_or_from_another_model_are_refused(client):  # noqa: F811
    c, _ = client
    assert post(c, "train/box", box=[64, 64, 192, 192]).status_code == 200
    close = post(c, "train/box", box=[0, 0, 60, 60])
    assert close.status_code == 409 and "too close" in close.get_json()["error"]
    assert "too small" in post(c, "train/box", box=[0, 0, 20, 20]).get_json()["error"]
    other = post(c, "train/box", box=[0, 0, 60, 60], model="cellpose")
    assert other.status_code == 409 and "fine-tuned from one model" in other.get_json()["error"]


def test_training_holds_the_last_box_out_and_reports_before_and_after(client, monkeypatch):  # noqa: F811
    c, _ = client
    monkeypatch.setattr(training, "PAD", 0)
    first = post(c, "train/box", box=[0, 0, 112, 112]).get_json()["boxes"][0]
    state = post(c, "train/box", box=[128, 128, 256, 256]).get_json()
    second = state["boxes"][1]
    assert [b["checking"] for b in state["boxes"]] == [False, True]   # the last, chosen for the person
    assert state["objects"] == first["counts"]["cells"]                # the held-out box teaches nothing

    started = post(c, "train/start", name="crc-cells")
    assert started.status_code == 200, started.get_json()
    run = started.get_json()["run"]
    assert run["kind"] == "train"
    done = wait(c, run["id"])
    assert done["state"] == "done" and done["report"]["after"]["cells"]["f1"] == 0.77
    spec = json.loads((jobs.root() / run["id"] / "job.seen.json").read_text())
    assert spec["name"] == "crc-cells" and spec["model"] == "instanseg-fluorescence"
    assert [b["heldOut"] for b in spec["boxes"]] == [False, True]
    assert spec["boxes"][1]["masks"] == second["store"] and spec["boxes"][1]["label"] == second["label"]
    assert spec["boxes"][0]["targets"] == "cells"
    assert spec["setPath"].endswith("set.training.zarr")
    # A training run is not one of the image's segmentation runs.
    assert all(j.get("kind") != "train" for j in get(c, "jobs").get_json()["jobs"])
    assert get(c, "train").get_json()["run"]["report"]["model"] == "crc-cells"


def test_a_box_chosen_to_check_the_model_replaces_the_automatic_one(client, monkeypatch):  # noqa: F811
    c, _ = client
    monkeypatch.setattr(training, "PAD", 0)
    first = post(c, "train/box", box=[0, 0, 112, 112]).get_json()["boxes"][0]
    post(c, "train/box", box=[128, 128, 256, 256])
    state = post(c, f"train/box/{first['id']}", heldOut=True).get_json()
    assert [b["checking"] for b in state["boxes"]] == [True, False]
    assert [b["auto"] for b in state["boxes"]] == [False, False]


def test_training_needs_a_box_to_learn_from_and_a_good_name(client):  # noqa: F811
    c, _ = client
    assert "Draw a box" in post(c, "train/start").get_json()["error"]
    box = post(c, "train/box", box=[64, 64, 192, 192]).get_json()["boxes"][0]
    post(c, f"train/box/{box['id']}", heldOut=True)
    assert "keep at least one" in post(c, "train/start").get_json()["error"]
    post(c, f"train/box/{box['id']}", heldOut=False)
    assert "letters, digits" in post(c, "train/start", name="my model!").get_json()["error"]


def test_deleting_and_clearing_boxes(client):  # noqa: F811
    c, _ = client
    box = post(c, "train/box", box=[64, 64, 192, 192]).get_json()["boxes"][0]
    assert c.delete(f"/plugins/segquant/api/train/box/{box['id']}", json={"datasource": "synth"}).get_json()["boxes"] == []
    box = post(c, "train/box", box=[64, 64, 192, 192]).get_json()["boxes"][0]
    assert Path(box["store"]).exists()
    assert post(c, "train/clear").get_json()["boxes"] == []
    assert not Path(box["store"]).exists()


def test_the_estimate_follows_the_model_family():
    assert training.estimate("instanseg-fluorescence")["minutes"] == 4.5
    assert training.estimate("cellpose-cpsam")["family"] == "Cellpose-SAM"
    assert training.estimate("my-own.onnx")["minutes"] is None
    assert training.default_name("instanseg-fluorescence").startswith("instanseg-fluorescence-ft-")
