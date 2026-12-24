"""A table-only project has no picture under its cells: every map says so the same way (owner, 2026-12-10).

Server: one definition of "this image has a picture" (`context.has_image`, read from the record) feeds the frame,
which answers before any heavy read; the per-image `pictures` (in `/embedding`); `tissue.linked`, on which step views
offer their Image overlay; and the QC review. A dataset of a project with an image and one without is answered per
image.

Page: `ScimapUi.segmented` takes a disabled choice with its reason, and `ScimapTissue.imageChoice` (every map's
"Tissue map | Image overlay") disables Image overlay on an image with no picture, offers "Link an image…" for its
project, and keeps the person's choice for the next image that has one.
"""

from __future__ import annotations

import contextlib
import json
import shutil
import subprocess

import pytest

from plexora.plugins.scimap.server import context, embedding, images, notebooks, tissue, views
from plexora.plugins.scimap.tests.test_wp26_subset_views import STATIC

WORK = {"exists": True, "path": "/nowhere/work.h5ad", "mtime": 1.0, "image_column": "imageid",
        "images": ["img", "tab"], "columns": []}


def _doc(*projects):
    return {"id": "nb", "context": {"kind": "dataset", "id": "d", "name": "d", "projects": list(projects)}}


@pytest.fixture
def mixed(monkeypatch):
    """A dataset of `img` (an image) and `tab` (a cell table, no image); the working file's images are named
    after them."""
    monkeypatch.setattr(context, "has_image", lambda name: name == "img")
    return _doc("img", "tab"), dict(WORK)


# -- one definition ----------------------------------------------------------------------------------------------


def test_a_project_has_a_picture_only_when_its_record_names_an_image_file(monkeypatch):
    infos = {"img": {"image": {"src": "/x.ome.tif", "channels": ["DNA"]}}, "table": {"image": None},
             "nosrc": {"image": {"src": "", "channels": []}}}
    monkeypatch.setattr(context, "_info", lambda name: infos[name])
    assert context.has_image("img") and not context.has_image("table") and not context.has_image("nosrc")
    assert context.images_missing(["img", "table"]) == ["table"]


def test_pictures_are_said_per_image_in_a_dataset_of_both(mixed):
    document, work = mixed
    found = tissue.pictures(document, work)
    assert found["img"] == {"project": "img", "picture": True}
    assert found["tab"] == {"project": "tab", "picture": False, "none": tissue.no_picture("tab"), "link": True}
    assert tissue.linked(document, work) is True
    assert tissue.linked(document, work, "img") is True and tissue.linked(document, work, "tab") is False


def test_no_picture_anywhere_no_linked_map(monkeypatch):
    monkeypatch.setattr(context, "has_image", lambda name: False)
    document, work = _doc("tab"), {**WORK, "images": ["tab"]}
    assert tissue.linked(document, work) is False
    # Cells from a file, not a project: nothing to link an image to.
    assert tissue.pictures(_doc(), work) == {"tab": {"project": None, "picture": False, "none": tissue.NO_PROJECT}}


def test_step_views_offer_the_image_overlay_only_where_an_image_has_a_picture(monkeypatch):
    def offered(linked):
        c = views.Ctx(tool="cluster", label="kmeans", source=None, image="imageid", images=["tab"], markers=["CD3"],
                      columns={}, layer="raw", log=None, x="X_centroid", y="Y_centroid", group="kmeans")
        c.linked = linked
        return [v.id for v in views.offered("cluster", c)]

    monkeypatch.setattr(context, "has_image", lambda name: False)
    document, work = _doc("tab"), {**WORK, "images": ["tab"]}
    without = offered(tissue.linked(document, work))
    assert "overlay" not in without and "tissue" in without
    monkeypatch.setattr(context, "has_image", lambda name: True)
    with_picture = offered(tissue.linked(document, work))
    assert "overlay" in with_picture and "tissue" not in with_picture


# -- the frame answers before anything is read ---------------------------------------------------------------------


def test_the_frame_of_a_table_only_project_answers_from_the_record_with_the_link(mixed, monkeypatch):
    document, work = mixed
    monkeypatch.setattr(notebooks, "_embedding_work", lambda notebook_id, cell_id, data_id=None: (document, work))

    def never(*a, **k):
        raise AssertionError("a table-only project's frame reads nothing")

    stamped = []

    def stamp(project):
        stamped.append(project)
        raise OSError("not here")

    monkeypatch.setattr(tissue, "_image_stamp", stamp)
    monkeypatch.setattr(tissue, "_fit", never)
    monkeypatch.setattr(embedding, "positions", never)
    monkeypatch.setattr(embedding, "identity", never)
    assert tissue.frame("nb", "tab") == {"none": tissue.no_picture("tab"), "link": True, "project": "tab"}
    assert stamped == []
    # The image with a picture goes on to be read (here: its stamp, which fails: said, with the link to fix it).
    said = tissue.frame("nb", "img")
    assert stamped == ["img"] and said["link"] is True and said["project"] == "img" and "cannot be opened" in said["none"]


def test_a_frame_with_no_project_says_so_without_a_link(monkeypatch):
    document, work = _doc(), {**WORK, "images": ["tab"]}
    monkeypatch.setattr(notebooks, "_embedding_work", lambda notebook_id, cell_id, data_id=None: (document, work))
    said = tissue.frame("nb", "tab")
    assert said == {"none": tissue.NO_PROJECT}


def test_the_embedding_info_carries_each_images_picture(mixed, monkeypatch):
    document, work = mixed
    monkeypatch.setattr(notebooks, "_embedding_work", lambda notebook_id, cell_id, data_id=None: (document, work))
    monkeypatch.setattr(notebooks, "_reading", lambda path: contextlib.nullcontext())
    monkeypatch.setattr(embedding, "catalogue", lambda w: {"embeddings": [], "positions": None, "columns": {}})
    info = notebooks.embedding_info("nb")
    assert info["pictures"]["img"]["picture"] is True
    assert info["pictures"]["tab"] == tissue.pictures(document, work)["tab"]
    assert images.project_of(document, work, "tab") == "tab"


# -- the page: one choice, the same everywhere ---------------------------------------------------------------------

DOM = r"""
const tips = [];
function el(tag) {
    const node = { tagName: String(tag).toUpperCase(), children: [], attrs: {}, style: { props: {}, setProperty(k, v) { this.props[k] = v; } },
        listeners: {}, hidden: false, disabled: false, tabIndex: 0, textContent: "", className: "",
        classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
        setAttribute(k, v) { this.attrs[k] = String(v); }, getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
        removeAttribute(k) { delete this.attrs[k]; },
        append(...kids) { kids.forEach((k) => { if (k) this.children.push(k); }); },
        addEventListener(t, fn) { (this.listeners[t] = this.listeners[t] || []).push(fn); },
        click() { if (this.disabled) return; (this.listeners.click || []).forEach((fn) => fn({ currentTarget: this })); if (this.onclick) this.onclick({ currentTarget: this }); },
        querySelector() { return null; }, focus() {} };
    return node;
}
function h(tag, attrs, ...kids) {
    const [name, ...classes] = tag.split(".");
    const node = el(name || "div");
    node.className = classes.join(" ");
    Object.entries(attrs || {}).forEach(([k, v]) => {
        if (v === null || v === undefined || v === false) return;
        if (k === "onclick") node.onclick = v;
        else if (k === "hidden") node.hidden = Boolean(v);
        else if (k === "type") node.type = v;
        else node.setAttribute(k, v);
    });
    kids.flat().forEach((k) => { if (k !== null && k !== undefined) node.append(typeof k === "string" ? { text: k } : k); });
    return node;
}
const window = globalThis;
globalThis.document = { createElement: (t) => el(t), querySelector: () => null, body: el("body") };
window.ScimapDom = { h, icon: () => null };
const linkCalls = [];
window.__scimap = { id: "ws" };
window.ScimapWorkflow = { linkImage: (ws, project) => linkCalls.push(project) };
"""


def page(script: str):
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    program = (DOM + (STATIC / "scimapUi.js").read_text(encoding="utf-8") + "\n"
               + (STATIC / "scimapTissue.js").read_text(encoding="utf-8") + "\n"
               + "const opts = (seg) => seg.node.children.filter((c) => c.className === 'sm-ui-seg-opt');\n"
               + "(async () => {\n" + script + "\n})().catch((e) => { console.error(e); process.exit(1); });")
    done = subprocess.run(["node", "-"], input=program, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_a_segmented_choice_can_be_disabled_with_its_reason_and_is_never_taken():
    got = page("""
        const changes = [];
        const seg = window.ScimapUi.segmented({ value: "a", onChange: (v) => changes.push(v),
            choices: [{ value: "a", label: "A" }, { value: "b", label: "B", tip: "Bee" }, { value: "c", label: "C", disabled: "Not here" }] });
        const [a, b, c] = opts(seg);
        const first = { disabled: c.disabled, tip: c.getAttribute("data-tooltip") };
        c.click();
        const keys = seg.node.listeners.keydown[0];
        keys({ key: "ArrowRight", preventDefault() {} });   // a -> b
        keys({ key: "ArrowRight", preventDefault() {} });   // b -> skips c -> a
        seg.setDisabled("b", "Not now");
        const off = { disabled: b.disabled, tip: b.getAttribute("data-tooltip") };
        seg.setDisabled("b", null);
        process.stdout.write(JSON.stringify({ first, changes, off, back: { disabled: b.disabled, tip: b.getAttribute("data-tooltip") } }));
    """)
    assert got["first"] == {"disabled": True, "tip": "Not here"}
    assert got["changes"] == ["b", "a"], "the disabled choice is neither clicked nor reached by the arrows"
    assert got["off"] == {"disabled": True, "tip": "Not now"}
    assert got["back"] == {"disabled": False, "tip": "Bee"}, "enabled again, its own tip comes back"


def test_the_image_choice_falls_back_to_the_map_keeps_the_choice_and_offers_the_link():
    got = page("""
        const T = window.ScimapTissue;
        const said = [];
        const choice = T.imageChoice({ value: "overlay", onChange: (v) => said.push(v) });
        const [map, overlay] = opts({ node: choice.node });
        const info = { pictures: { img: { project: "img", picture: true },
                                   tab: { project: "tab", picture: false, none: "tab has a cell table and no image.", link: true } } };
        choice.setPicture(T.pictureOf(info, "tab"));
        const onTab = { value: choice.value, wanted: choice.wanted, disabled: overlay.disabled,
                        tip: overlay.getAttribute("data-tooltip"), checked: map.getAttribute("aria-checked"),
                        link: !choice.linkNode.hidden };
        overlay.click();
        choice.linkNode.listeners.click[0]();
        choice.setPicture(T.pictureOf(info, "img"));
        const onImg = { value: choice.value, disabled: overlay.disabled, checked: overlay.getAttribute("aria-checked"),
                        link: !choice.linkNode.hidden };
        // A frame that says there is none, for an image /embedding did not list.
        choice.setPicture(T.pictureOf({ none: "The image is not where the project says.", link: true, project: "img" }));
        const fromFrame = { value: choice.value, tip: overlay.getAttribute("data-tooltip") };
        const nothingSaid = T.pictureOf({}, "x").picture;
        const unknown = T.pictureOf({ pictures: { only: { project: null, picture: false, none: "No project." } } }, null);
        process.stdout.write(JSON.stringify({ onTab, onImg, fromFrame, said, links: linkCalls, nothingSaid, unknown }));
    """)
    assert got["onTab"] == {"value": "map", "wanted": "overlay", "disabled": True, "checked": "true",
                            "tip": "tab has a cell table and no image.", "link": True}
    assert got["said"] == [], "the disabled overlay cannot be chosen"
    assert got["links"] == ["tab"], "Link an image… opens the notebook's one dialog for the image's project"
    assert got["onImg"] == {"value": "overlay", "disabled": False, "checked": "true", "link": False}
    assert got["fromFrame"] == {"value": "map", "tip": "The image is not where the project says."}
    assert got["nothingSaid"] is True
    assert got["unknown"]["picture"] is False and got["unknown"]["link"] is False


def test_every_map_of_positions_uses_the_one_choice():
    for name in ("scimapEmbed.js", "scimapRegionSheet.js", "scimapSubsetMap.js"):
        js = (STATIC / name).read_text(encoding="utf-8")
        assert "ScimapTissue.imageChoice(" in js, name
        assert 'label: "Image overlay"' not in js and 'label: "Image", tip' not in js, name
    for name in ("scimapEmbed.js", "scimapRegionSheet.js", "scimapSubsetMap.js"):
        js = (STATIC / name).read_text(encoding="utf-8")
        # The link flag is a yes or no, never words: the reason is `none`.
        assert "frame.link ?" not in js and "frame.link)" not in js and "link: err.message" not in js, name
    for name in ("scimapDataSpatial.js", "scimapRegions.js", "scimapRegionSheet.js", "scimapQc.js"):
        assert "askImageFirst(" in (STATIC / name).read_text(encoding="utf-8"), name
    flow = (STATIC / "scimapWorkflow.js").read_text(encoding="utf-8")
    assert "ScimapTissue.linked(target)" in flow and "Gating and View in tissue need the image." not in flow


def test_the_viewer_opens_on_a_sample_that_has_an_image(mixed, monkeypatch):
    """2026-12-23: View in tissue on five samples, one with an image, asked to link the first sample's image."""
    from plexora import api

    opened = {"tab": "2026-12-23T10:00:00", "img": "2026-12-01T10:00:00"}
    monkeypatch.setattr(api, "project_info", lambda name: {"last_opened_at": opened.get(name)})
    assert context.last_viewed(["tab", "img"]) == "img"
    # None has one: the last opened, whose image the page asks for.
    assert context.last_viewed(["tab", "other"]) == "tab"
    # Opened by name (Image viewer, Gate on the image): the page picks the same way.
    source = (STATIC / "scimapWorkspace.js").read_text()
    assert "open.includes(this.lastProject) ? this.lastProject : open[0]" in source


def test_the_shared_image_starts_on_a_sample_with_a_picture():
    """The page names its shared image to View in tissue: it starts on one with a tissue image; a kept choice stands."""
    program = """
        const store = {}; global.window = { ScimapDom: { h: () => null, icon: () => null },
            localStorage: { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = v; } } };
        %s
        const ws = (id) => ({ notebookId: id, view: { working: { images: ["a", "b", "c"] }, images_missing: ["a", "c"],
            notebook: { context: { projects: ["a", "b", "c"] } } } });
        const Pick = window.ScimapImagePick, got = [];
        Pick.bind(ws("one")); got.push(Pick.get()); Pick.set("c"); Pick.bind(ws("one")); got.push(Pick.get());
        const none = ws("two"); none.view.images_missing = ["a", "b", "c"]; Pick.bind(none); got.push(Pick.get());
        console.log(JSON.stringify(got));
    """ % (STATIC / "scimapImagePick.js").read_text(encoding="utf-8")
    done = subprocess.run(["node", "-"], input=program, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == ["b", "c", "a"]
