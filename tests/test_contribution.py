"""Research contribution (plexora/contribution): two keys, a bundle that names
nothing, a preview that is the upload, and a withdrawal that needs no key."""

from __future__ import annotations

import base64
import io
import json
import socket
import time
import zipfile

import numpy as np
import pytest
from PIL import Image

import plexora
from plexora import api, decisions
from plexora.contribution import bundle, crops, names, permission, record, service
from plexora.contribution.permission import NotAllowed
from plexora.server.models.project import Project
from tests.contribution_fixtures import (PERSONAL, PRIVATE_MARKER, TERMS, FakeContributions, decide,
                                         make_project)

GRANTS = ["ai"]


@pytest.fixture
def contributions(monkeypatch):
    fake = FakeContributions()
    monkeypatch.setenv(service.ENV_SERVER, fake.url)
    service._previews.clear()
    yield fake
    service._previews.clear()
    fake.stop()


@pytest.fixture
def accepted(license_service, license_issuer):
    """The first key: the licence says the organisation accepted the terms."""
    license_issuer.install(license_issuer.issue(ent=GRANTS, con=TERMS))
    return license_service


@pytest.fixture
def name(plexora_data_root):
    made = make_project(plexora_data_root)
    decide(made)
    return made


def policy(monkeypatch, tmp_path, text):
    from biocognia import usage_policy

    path = tmp_path / "policy.json"
    path.write_text(text, encoding="utf-8")
    monkeypatch.setattr(usage_policy, "policy_path", lambda: str(path))


def refused(code, call, *args):
    with pytest.raises(NotAllowed) as caught:
        call(*args)
    assert caught.value.code == code, str(caught.value)
    return str(caught.value)


def turn_on(name):
    made = service.preview(Project.find(name))
    record.set_enabled(name, TERMS)
    return made


def opened(data):
    return zipfile.ZipFile(io.BytesIO(data))


# -- two keys -----------------------------------------------------------------


def test_with_neither_key_nothing_is_asked_of_the_service(name, contributions, pro_license):
    project = Project.find(name)
    refused("not_offered", service.preview, project)
    refused("not_offered", service.send, project, "x")
    assert contributions.requests == []


def test_the_project_alone_is_not_enough(name, contributions, license_service, pro_license):
    record.set_enabled(name, TERMS)
    refused("not_offered", service.send, Project.find(name), "x")
    assert contributions.requests == [] and license_service.of("/v1/refresh") == []


def test_the_organisation_alone_is_not_enough(name, contributions, accepted):
    project = Project.find(name)
    made = service.preview(project)
    refused("not_enabled", service.send, project, made.sha256)
    assert contributions.requests == []


@pytest.mark.parametrize("text", ['{"telemetry": {"contribution": false}}', "{not json"])
def test_a_policy_that_says_no_or_cannot_be_read_closes_it(name, contributions, accepted, monkeypatch, tmp_path, text):
    made = turn_on(name)
    policy(monkeypatch, tmp_path, text)
    assert permission.offered() is None
    refused("not_offered", service.send, Project.find(name), made.sha256)
    assert contributions.requests == []


def test_telemetry_at_its_highest_neither_enables_nor_implies_it(name, contributions, pro_license, telemetry_enabled):
    assert permission.offered() is None
    refused("not_offered", service.preview, Project.find(name))
    assert contributions.requests == []


def test_accepting_other_terms_turns_a_project_off(name, contributions, accepted, license_issuer):
    turn_on(name)
    license_issuer.install(license_issuer.issue(ent=GRANTS, con="2027-06"))
    refused("not_enabled", permission.require_enabled, Project.find(name))


def test_a_copy_on_another_device_is_off(name, accepted, monkeypatch):
    turn_on(name)
    monkeypatch.setattr(permission, "device", lambda: "another")
    refused("not_enabled", permission.require_enabled, Project.find(name))


@pytest.mark.parametrize("claims", [{"con": 1.5}, {"con": "a b"}, {"con": None}])
def test_only_a_version_is_an_acceptance(license_issuer, claims):
    license_issuer.install(license_issuer.issue(ent=GRANTS, **claims))
    assert permission.terms() in (None, "1.5")


# -- the project's own refusals --------------------------------------------------


def test_a_clinical_project_is_refused_and_turned_off(name, contributions, accepted):
    made = turn_on(name)
    record.set_clinical(name, True)
    project = Project.find(name)
    refused("clinical", service.preview, project)
    refused("not_enabled", service.send, project, made.sha256)
    record.set_enabled(name, TERMS)
    refused("clinical", service.send, project, made.sha256)
    assert contributions.requests == []
    assert Project.find(record.set_clinical(name, False).name).extra.get(record.CLINICAL_KEY) is None


@pytest.mark.parametrize("text", [
    "MRN 4471", "0012345678", "S-1234567", "1979-04-12", "12/04/1979", "4 Apr 1962", "April 4, 1962",
    "dob_smith", "NHS 943 476 5919", "19790412", "patient_dateofbirth", "medical-record-7"])
def test_what_looks_like_a_record_number_or_a_date(text):
    assert names.looks_identifying(text)


@pytest.mark.parametrize("text", [
    "CD8", "LSP11385", "Tonsil 2", "HLA-DR", "Ki-67", "CD45RA_2", "p53", "mask-20261213-104455", "scan_40x",
    "Channel 12", "Sample 101", "Decision", "marker 3"])
def test_what_does_not(text):
    assert not names.looks_identifying(text)


@pytest.mark.parametrize("given", [{"title": "Case 00482913"}, {"folder": "1961-03-09"}])
def test_an_identifying_name_anywhere_refuses(plexora_data_root, accepted, given):
    made = make_project(plexora_data_root, "plain", size=384, **given)
    decide(made)
    refused("identifying", service.preview, Project.find(made))


@pytest.mark.parametrize("column,values", [("Notes", ["DOB 1961-03-09", "none"]), ("PatientID", [448812, 448813])])
def test_an_identifying_value_in_the_table_refuses(plexora_data_root, accepted, column, values):
    import dataclasses

    made = make_project(plexora_data_root, "plain", size=384)
    decide(made)
    path = plexora_data_root / "_oakhaven" / "bexley.csv"
    lines = path.read_text().splitlines()
    path.write_text("\n".join([f"{lines[0]},{column}"] + [
        f"{line},{values[i % 2]}" for i, line in enumerate(lines[1:])]) + "\n")

    def add(project):
        columns = project.dataset.columns
        return project.patch(dataset=dataclasses.replace(project.dataset, columns=dataclasses.replace(
            columns, metadata=(*columns.metadata, column))))
    refused("identifying", service.preview, Project.mutate(made, add))


def test_a_name_that_cannot_be_read_refuses(name, accepted, monkeypatch):
    def broken(project):
        yield "project's name", "fine"
        raise OSError("node gone")
    monkeypatch.setattr(names, "of", broken)
    assert "could not all be read" in refused("identifying", service.preview, Project.find(name))


def test_nothing_decided_is_nothing_to_contribute(plexora_data_root, accepted):
    refused("nothing", service.preview, Project.find(make_project(plexora_data_root, size=384)))


def test_data_that_cannot_be_read_where_it_is_kept_refuses(name, accepted, monkeypatch):
    from plexora.server.providers.base import ResourceError

    def gone(*args, **kwargs):
        raise ResourceError("the node is disconnected")
    monkeypatch.setattr(bundle, "histograms", gone)
    assert "data node" in refused("unreadable", service.preview, Project.find(name))


# -- what the bundle holds -----------------------------------------------------------


def test_no_personal_text_reaches_the_bundle(name, accepted, plexora_data_root):
    data = service.preview(Project.find(name)).data
    with opened(data) as archive:
        everything = b"\0".join([data, *(archive.read(n) for n in archive.namelist())]).lower()
        texts = " ".join(archive.read(n).decode() for n in archive.namelist() if n.endswith(".json"))
    for word in (*PERSONAL, str(plexora_data_root), "/users/", "example.org"):
        assert word.lower().encode() not in everything, word
    assert '"marker":"unrecognised"' in texts and '"marker":"m:cd8"' in texts


def test_thresholds_are_exact_and_an_outline_is_not_sent(name, accepted):
    with opened(service.preview(Project.find(name)).data) as archive:
        rows = json.loads(archive.read("decisions.json"))
        graphs = {g["id"]: g for g in json.loads(archive.read("histograms.json"))}
    gate = next(r for r in rows if r["algorithm"] == "gating.gmm" and r["marker"] == "m:cd8")
    assert gate["suggested"] == [300.0, 1e9] and gate["kept"] == [600.0, 1e9] and gate["outcome"] == "adjusted"
    shape = next(r for r in rows if r["algorithm"] == "roi.magic")
    assert shape["suggested"] is None and shape["kept"] is None and shape["reason"] is None
    graph = graphs[gate["histogram"]]
    assert len(graph["bins"]) == bundle.BINS and abs(sum(graph["bins"]) - 1) < 0.01 and graph["of"] == "cells"
    assert all(r["facts"].get("confidence") is None and "note" not in r["facts"] for r in rows)


def test_a_small_table_has_no_histogram(plexora_data_root, accepted):
    made = make_project(plexora_data_root, "small", size=960)   # 100 cells
    decide(made)
    with opened(service.preview(Project.find(made)).data) as archive:
        graphs = json.loads(archive.read("histograms.json"))
    assert [g["of"] for g in graphs] == ["pixels"]


def test_a_histogram_does_not_give_its_extreme_cells(accepted):
    values = np.concatenate([np.random.default_rng(0).normal(100, 5, 5000), [987654.0]])

    class Table:
        log_transformed = False

        def columns(self, wanted):
            return {wanted[0]: values}
    graph = bundle._of_cells(Table(), "CD8")
    assert graph["high"] < 200 and graph["count"] == 5000


def test_free_text_cannot_be_written_into_a_bundle():
    for text in ("two words", "a/b", "ada@lab.org", "x" * 49):
        with pytest.raises(ValueError):
            bundle._json({"a": [text]})


def test_the_crops_are_the_right_pixels_and_masks(name, accepted, plexora_data_root):
    import tifffile

    made = service.preview(Project.find(name))
    image = tifffile.imread(plexora_data_root / "_oakhaven" / "bexley.ome.tif")
    with opened(made.data) as archive:
        given = json.loads(archive.read("manifest.json"))["crops"]
        rows = {r["id"]: r for r in json.loads(archive.read("decisions.json"))}
        assert len(given) == len(made.places) > 1
        for crop, (x, y, side) in zip(given, made.places):
            assert side == crops.SIDE
            said = crop["channels"]
            parts = {n: np.asarray(Image.open(io.BytesIO(archive.read(f"crops/{crop['id']}/{n}.png"))))
                     for n in [f"c{i}" for i in range(len(said))] + ["before", "after"]}
            at = np.s_[y:y + side, x:x + side]
            assert np.array_equal(parts[f"c{said.index('m:dapi')}"], image[0][at])
            if rows[crop["decision"]]["algorithm"] == "gating.gmm":
                cd8 = image[1][at]
                assert said == ["m:cd8", "m:dapi"] and np.array_equal(parts["c0"], cd8)
                assert np.array_equal(parts["before"] == 2, cd8 >= 300)
                assert np.array_equal(parts["after"] == 2, cd8 >= 600)
                assert (parts["before"] != parts["after"]).any()
            else:
                assert said == ["m:dapi"] and set(np.unique(parts["before"])) == {0, 1}


def test_an_image_carries_its_pixels_and_nothing_else(name, accepted):
    with opened(service.preview(Project.find(name)).data) as archive:
        assert archive.comment == b""
        for info in archive.infolist():
            assert info.date_time == (1980, 1, 1, 0, 0, 0) and not info.extra and not info.comment
            if info.filename.endswith(".png"):
                body, at, chunks = archive.read(info), 8, set()
                while at < len(body):
                    size = int.from_bytes(body[at:at + 4], "big")
                    chunks.add(body[at + 4:at + 8])
                    at += size + 12
                assert chunks == {b"IHDR", b"IDAT", b"IEND"}


def test_ids_are_new_each_time(name, accepted):
    project = Project.find(name)
    first, second = service.preview(project), service.preview(project)
    ids = [{r["id"] for r in json.loads(opened(b.data).read("decisions.json"))} for b in (first, second)]
    assert not ids[0] & ids[1]


# -- the limits on crops ------------------------------------------------------------------


def _apart(places):
    for i, (ax, ay, a) in enumerate(places):
        for bx, by, b in places[:i]:
            if ax < bx + b + crops.GAP and bx < ax + a + crops.GAP and ay < by + b + crops.GAP and by < ay + a + crops.GAP:
                return False
    return True


def test_never_more_than_forty_nor_closer_than_a_crop():
    plan = crops.Plan(60_000, 60_000)
    rng = np.random.default_rng(1)
    for x, y in rng.uniform(0, 60_000, (5000, 2)):
        plan.take(x, y)
    assert plan.count == crops.MAX_CROPS == 40 and _apart(plan.taken)


def test_never_more_than_a_twentieth_of_the_image_over_all_contributions():
    rng, earlier = np.random.default_rng(2), []
    for _round in range(5):
        plan = crops.Plan(4096, 4096, earlier)
        for x, y in rng.uniform(0, 4096, (4000, 2)):
            plan.take(x, y)
        earlier = [list(p) for p in plan.taken]
    assert 0 < len(earlier) * 256 * 256 <= 0.05 * 4096 * 4096 and _apart(earlier)
    assert crops.Plan(4096, 4096, earlier).take(2000, 2000) is None


def test_a_crop_is_inside_the_image_and_a_small_image_gives_none():
    plan = crops.Plan(5000, 5000)
    assert plan.take(3, 4999) == (0, 4744)
    assert plan.take(-1, 5) is None and plan.take(float("nan"), 5) is None
    assert crops.Plan(1000, 1000).take(500, 500) is None


@pytest.mark.parametrize("spoil,note", [
    ({"kind": "blank"}, "no_image"), ({"kind": "volume"}, "volume")])
def test_images_no_crops_are_taken_from(name, accepted, monkeypatch, spoil, note):
    from plexora.server.models.project import ImageSpec

    kind = spoil["kind"]
    monkeypatch.setattr(ImageSpec, "is_blank" if kind == "blank" else "is_volumetric", property(lambda self: True))
    made = service.preview(Project.find(name))
    assert made.counts()["crops"] == 0 and made.note == note and made.counts()["decisions"] > 0


def test_accepted_results_give_no_crops(plexora_data_root, accepted):
    made = make_project(plexora_data_root)
    decisions.suggest(made, "gating.gmm", "CD8", [300.0, 1e9], slot="gate", marker="CD8", seen=True)
    preview = service.preview(Project.find(made))
    assert preview.counts()["crops"] == 0 and preview.note == "nothing_corrected"


# -- preview, send, withdraw -----------------------------------------------------------------


def test_the_preview_is_the_upload(name, contributions, accepted):
    made = turn_on(name)
    shown = made.preview()
    service.send(Project.find(name), shown["sha256"])
    begun, = contributions.of("contributions")
    sent, = contributions.of("bundle")
    with opened(sent["body"]) as archive:
        assert [(c["name"], c["bytes"]) for c in shown["contents"]] == [
            (i.filename, i.file_size) for i in archive.infolist()]
        assert shown["decisions"] == json.loads(archive.read("decisions.json"))
        assert [t["id"] for t in shown["thumbnails"]] == [
            c["id"] for c in json.loads(archive.read("manifest.json"))["crops"]]
    assert sent["body"] == made.data and len(sent["body"]) == shown["bytes"]
    said = json.loads(begun["body"])
    assert {k: said[k] for k in shown["counts"]} == shown["counts"]
    # What goes beside the bundle names the licence and nothing of the project.
    assert set(said) == {"product", "certificate", "binding", "schema", "sha256", "bytes", *shown["counts"]}
    for request in contributions.requests:
        text = (str(request["headers"]) + request["path"]).lower()
        assert not any(word in text for word in PERSONAL)


def test_only_the_bundle_that_was_shown_is_sent(name, contributions, accepted, monkeypatch):
    project, first = Project.find(name), turn_on(name)
    service.preview(project)
    refused("preview_first", service.send, project, first.sha256)
    current = service.preview(project)
    current.made_at = time.time() - service.KEEP_SECONDS - 1
    refused("preview_first", service.send, project, current.sha256)
    assert contributions.requests == []


def test_terms_taken_back_at_the_platform_stop_the_next_one(name, contributions, accepted, license_issuer):
    made = turn_on(name)
    from biocognia import environment

    accepted.script("/v1/refresh", 200, {"status": "renewed", "server_time": int(time.time()),
                                         "certificate": license_issuer.issue(ent=GRANTS, bind=environment.binding())})
    refused("not_offered", service.send, Project.find(name), made.sha256)
    assert contributions.requests == []


def test_a_licence_that_cannot_be_checked_sends_nothing(name, contributions, accepted):
    made = turn_on(name)
    accepted.script("/v1/refresh", 503, {"error": {"code": "x", "message": "x"}}, times=5)
    with pytest.raises(service.SendFailed):
        service.send(Project.find(name), made.sha256)
    assert contributions.requests == []


def test_a_failed_upload_is_taken_back(name, contributions, accepted):
    made = turn_on(name)
    contributions.fail["bundle"] = (500, {})
    with pytest.raises(service.SendFailed):
        service.send(Project.find(name), made.sha256)
    assert len(contributions.of("withdraw")) == 1 and record.sent(name) == []


def test_a_failed_upload_nobody_took_back_can_be_withdrawn(name, contributions, accepted):
    made = turn_on(name)
    contributions.fail.update(bundle=(500, {}), withdraw=(500, {}))
    with pytest.raises(service.SendFailed):
        service.send(Project.find(name), made.sha256)
    entry, = record.sent(name)
    assert entry["status"] == "unfinished"
    contributions.fail.clear()
    assert service.withdraw(name, entry["id"])["status"] == "withdrawn"


def test_a_redirect_is_not_followed(name, contributions, accepted):
    made = turn_on(name)
    contributions.fail["contributions"] = (307, {})
    with pytest.raises(service.SendFailed):
        service.send(Project.find(name), made.sha256)
    assert contributions.of("elsewhere") == []


def test_withdraw_needs_neither_key(name, contributions, accepted, license_issuer, monkeypatch, tmp_path):
    made = turn_on(name)
    entry = service.send(Project.find(name), made.sha256)
    assert record.places(name)
    record.set_enabled(name, None)
    license_issuer.install(license_issuer.issue(ent=GRANTS))
    policy(monkeypatch, tmp_path, '{"telemetry": {"contribution": false}}')
    assert service.withdraw(name, entry["id"])["status"] == "withdrawn"
    asked, = contributions.of("withdraw")
    assert asked["path"] == f"/v1/contributions/{entry['id']}/withdraw"
    assert record.places(name) == [] and service.withdraw(name, entry["id"]) and len(contributions.of("withdraw")) == 1
    refused("unknown", service.withdraw, name, "c_other")


def test_a_later_contribution_keeps_clear_of_an_earlier_one(name, contributions, accepted):
    project, made = Project.find(name), turn_on(name)
    service.send(project, made.sha256)
    again = service.preview(project)
    assert _apart(made.places + again.places)
    assert len(made.places + again.places) * 256 * 256 <= 0.05 * 2304 * 2304


def test_offline_makes_no_call(name, contributions, accepted, monkeypatch):
    made = turn_on(name)
    monkeypatch.setenv("BIOCOGNIA_OFFLINE", "1")
    with pytest.raises(service.SendFailed):
        service.send(Project.find(name), made.sha256)
    assert contributions.requests == []


# -- the page and its routes --------------------------------------------------------------------


def page_of(client, name):
    """The page's text without this test's own folder, whose name has the word in it."""
    from plexora import paths

    page = client.get(f"/edit_config/{name}")
    assert page.status_code == 200
    return page.get_data(as_text=True).lower().replace(str(paths.data_root()).lower(), "")


def test_the_page_says_nothing_of_it_without_both(name, pro_license):
    client = plexora.app.test_client()
    assert "contribution" not in page_of(client, name)
    answer = client.get(f"/project/{name}/contribution")
    assert answer.status_code == 403 and answer.get_json()["code"] == "not_offered"


def test_a_policy_takes_it_off_the_page(name, accepted, monkeypatch, tmp_path):
    client = plexora.app.test_client()
    assert 'id="contribution"' in client.get(f"/edit_config/{name}").get_data(as_text=True)
    policy(monkeypatch, tmp_path, '{"telemetry": {"contribution": false}}')
    assert "contribution" not in page_of(client, name)


def test_what_was_sent_can_be_withdrawn_from_the_page_after_a_policy_says_no(
        name, contributions, accepted, monkeypatch, tmp_path):
    client = plexora.app.test_client()
    entry = service.send(Project.find(name), turn_on(name).sha256)
    policy(monkeypatch, tmp_path, '{"telemetry": {"contribution": false}}')
    page = client.get(f"/edit_config/{name}").get_data(as_text=True)
    assert 'data-part="sent"' in page and "views/contribution.js" in page
    assert 'data-part="send"' not in page and 'data-part="preview-button"' not in page
    base = f"/project/{name}/contribution"
    state = client.get(base).get_json()
    assert (state["terms"], state["enabled"], state["sent"][0]["id"]) == (None, False, entry["id"])
    assert client.post(f"{base}/preview", json={}).get_json()["code"] == "not_offered"
    client.post(f"{base}/{entry['id']}/withdraw", json={})
    assert client.get(base).get_json()["sent"][0]["status"] == "withdrawn"
    assert "contribution" not in page_of(client, name)


def test_the_whole_way_through_the_routes(name, contributions, accepted):
    client = plexora.app.test_client()
    base = f"/project/{name}/contribution"
    state = client.get(base).get_json()
    assert (state["terms"], state["clinical"], state["enabled"], state["sent"]) == (TERMS, False, False, [])
    # On is only possible after a preview was shown.
    assert client.post(f"{base}/enabled", json={"enabled": True}).get_json()["code"] == "preview_first"
    shown = client.post(f"{base}/preview", json={}).get_json()["preview"]
    assert shown["thumbnails"][0]["src"].startswith("data:image/png;base64,")
    assert Image.open(io.BytesIO(base64.b64decode(shown["thumbnails"][0]["src"].split(",")[1]))).size == (128, 128)
    copy = client.get(f"{base}/bundle?sha256={shown['sha256']}")
    assert len(copy.data) == shown["bytes"]
    assert client.post(f"{base}/send", json={"sha256": shown["sha256"]}).get_json()["code"] == "not_enabled"
    assert contributions.requests == []
    assert client.post(f"{base}/enabled", json={"enabled": True, "sha256": shown["sha256"]}).get_json()["enabled"]
    sent = client.post(f"{base}/send", json={"sha256": shown["sha256"]}).get_json()["sent"]
    assert contributions.of("bundle")[0]["body"] == copy.data
    listed = client.get(base).get_json()["sent"]
    assert listed[0]["id"] == sent["id"] and "places" not in listed[0]
    assert client.post(f"{base}/{sent['id']}/withdraw", json={}).get_json()["sent"]["status"] == "withdrawn"


def test_clinical_through_the_routes(name, contributions, accepted):
    client = plexora.app.test_client()
    base = f"/project/{name}/contribution"
    # Anything but a plain false marks it.
    assert client.post(f"{base}/clinical", json={}).get_json()["clinical"] is True
    assert client.post(f"{base}/preview", json={}).get_json()["code"] == "clinical"
    assert client.post(f"{base}/clinical", json={"clinical": False}).get_json()["clinical"] is False


def test_the_clinical_mark_travels_with_the_project_and_the_switch_does_not(name, accepted):
    record.set_clinical(name, True)
    assert Project.find(name).to_entry()[record.CLINICAL_KEY] is True
    assert "enabled" not in json.dumps(Project.find(name).to_entry())


def test_opening_and_previewing_opens_no_socket(name, accepted, monkeypatch):
    def none(*args, **kwargs):
        raise AssertionError("a connection was opened")
    monkeypatch.setattr(socket.socket, "connect", none)
    client = plexora.app.test_client()
    client.get(f"/project/{name}/contribution")
    assert client.post(f"/project/{name}/contribution/preview", json={}).get_json()["success"]
