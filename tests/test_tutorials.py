"""Guided Tutorials (plexora/server/tutorials.py, services/tutorials.js).

Two kinds of check. The CONTENT checks hold every shipped tutorial to the app it walks through: each
target, fact, event, reveal and docs link it names must exist in the sources, so a renamed control or a
removed event fails here rather than as a card pointing at nothing. The SERVER checks cover the schema,
resolving for a page, and progress.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import plexora
from plexora.server import tutorials

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "plexora"
CLIENT_JS = PKG / "client" / "src" / "js"
TUTORIALS_JS = CLIENT_JS / "services" / "tutorials.js"
DOCS = ROOT / "website" / "content" / "docs"
CORE_EVENTS = {"BRUSH_MOVE", "CURVE_CHANGE", "COLOR_TRANSFER_CHANGE", "COLOR_TRANSFER_CHANGE_MOVE",
               "CHANNELS_CHANGE", "CHANNEL_SELECT", "RESET_LISTS"}


@pytest.fixture()
def client():
    return plexora.app.test_client()


def _all_steps(raw):
    for stage in raw.get("stages") or []:  # a video-only guide has none
        for step in stage.get("steps") or []:
            yield stage, step


def _texts(*folders, suffixes=(".js", ".html")):
    out = []
    for folder in folders:
        for path in Path(folder).rglob("*"):
            if path.is_file() and path.suffix in suffixes and "node_modules" not in path.parts:
                out.append(path.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(out)


def _owner_sources(owner):
    if owner == "core":
        return _texts(PKG / "client" / "src" / "js", PKG / "client" / "templates")
    return _texts(PKG / "plugins" / owner)


def _core_anchor_table():
    text = TUTORIALS_JS.read_text(encoding="utf-8")
    block = text[text.index("const CORE_ANCHORS = {"):]
    block = block[:block.index("\n    };")]
    return dict(re.findall(r'"([a-z0-9_.-]+)":\s*(\'[^\']*\'|"[^"]*"|\(\) =>)', block))


@pytest.fixture(scope="module")
def catalogue():
    cat = tutorials.load(plexora.app)
    return cat


# -- content ------------------------------------------------------------------------------------------------------


def test_every_shipped_tutorial_is_valid():
    assert tutorials.validate_all(plexora.app) == []


def test_the_first_run_tour_and_every_plugin_with_a_tool_card_have_a_tutorial(catalogue):
    assert "core.getting-started" in catalogue.tutorials
    owners = {catalogue.owner[t] for t in catalogue.order}
    for plugin in ("gating", "qc", "roi", "cell_explorer", "figure_builder"):
        assert plugin in owners, f"{plugin} ships no tutorial"


def test_every_target_names_a_control_that_exists(catalogue):
    anchors = _core_anchor_table()
    missing = []
    for tid in catalogue.order:
        owner = catalogue.owner[tid]
        sources = {owner: _owner_sources(owner), "core": _owner_sources("core")}
        for _stage, step in _all_steps(catalogue.tutorials[tid]):
            target = step.get("target") or {}
            if "guide" in target:
                name = target["guide"]
                pattern = re.compile(r'data-guide="%s"|dataset\.guide\s*=\s*"%s"|"data-guide",\s*"%s"'
                                     % ((re.escape(name),) * 3))
                if not any(pattern.search(text) for text in sources.values()):
                    missing.append(f"{tid}/{step['id']}: no data-guide={name!r}")
            if "anchor" in target:
                name = target["anchor"]
                if name in anchors:
                    continue
                if not re.search(r'"%s"\s*:' % re.escape(name), sources[owner]):
                    missing.append(f"{tid}/{step['id']}: no anchor {name!r}")
    assert missing == []


def test_core_anchor_selectors_still_occur_in_the_sources():
    sources = _texts(PKG / "client" / "src", PKG / "client" / "templates", suffixes=(".js", ".html", ".css"))
    gone = []
    for name, selector in _core_anchor_table().items():
        if selector.startswith("("):
            continue
        selector = selector.strip("'\"")
        for kind, token in re.findall(r"([#.])([A-Za-z_][\w-]*)", selector):
            if kind == "#" and not re.search(r'(id="|\.id = "|id: "|"#|`\$\{this\.idPrefix\}|\bid=")%s\b'
                                             % re.escape(token), sources) and token not in sources:
                gone.append(f"{name}: #{token}")
            if kind == "." and token not in sources:
                gone.append(f"{name}: .{token}")
    assert gone == []


def _announced(sources):
    """Event names dispatched through a plugin's small helper -- `function qcAnnounce(name, ...)`
    dispatching `plexora:qc-${name}` -- read off each call: `qcAnnounce("finding-reviewed", ...)`."""
    names = set()
    helpers = re.findall(r"function (\w+)\(name[^)]*\)\s*\{[^}]*?CustomEvent\(`(plexora:[\w-]*)\$\{name\}`",
                         sources)
    for helper, prefix in helpers:
        names.update(prefix + called for called in re.findall(r"\b%s\(\s*\"([\w-]+)\"" % helper, sources))
    return names


def test_every_event_a_step_waits_for_is_dispatched_somewhere(catalogue):
    sources = _texts(CLIENT_JS, PKG / "plugins")
    announced = _announced(sources)
    missing = []
    for tid in catalogue.order:
        for _stage, step in _all_steps(catalogue.tutorials[tid]):
            event = (step.get("complete") or {}).get("event")
            if not event or event in CORE_EVENTS or event in announced:
                continue
            if f'"{event}"' not in sources and f"'{event}'" not in sources and f"`{event}`" not in sources:
                missing.append(f"{tid}/{step['id']}: {event}")
    assert missing == []


def test_every_fact_and_reveal_is_registered(catalogue):
    core = TUTORIALS_JS.read_text(encoding="utf-8")
    block = core[core.index("const CORE_REVEALS = {"):]
    block = block[:block.index("\n    };")]
    core_reveals = set(re.findall(r"^\s{8}(?:async )?([a-z]+)(?:\(|:)", block, re.M))
    missing = []
    for tid in catalogue.order:
        owner_text = _owner_sources(catalogue.owner[tid])
        for _stage, step in _all_steps(catalogue.tutorials[tid]):
            fact = (step.get("complete") or {}).get("fact")
            if fact and f'facts.set("{fact}"' not in core and not re.search(
                    r'\.fact\(\s*"%s"' % re.escape(fact), owner_text):
                missing.append(f"{tid}/{step['id']}: fact {fact}")
            for item in step.get("reveal") or []:
                kind = item.split(":", 1)[0]
                if kind in tutorials.CORE_REVEALS:
                    assert kind in core_reveals, kind
                    continue
                if not re.search(r'\.reveal\(\s*"%s"' % re.escape(item), owner_text):
                    missing.append(f"{tid}/{step['id']}: reveal {item}")
    assert missing == []


def _docs_pages():
    pages = set()
    for path in DOCS.rglob("*.mdx"):
        rel = path.relative_to(DOCS).with_suffix("")
        parts = [p for p in rel.parts if not (p.startswith("(") and p.endswith(")"))]
        if parts and parts[-1] == "index":
            parts = parts[:-1]
        pages.add("/".join(parts))
    return pages


def test_every_docs_link_is_a_page_of_the_docs_site(catalogue):
    if not DOCS.is_dir():
        pytest.skip("no docs site in this checkout")
    pages = _docs_pages()
    bad = []
    for tid in catalogue.order:
        raw = catalogue.tutorials[tid]
        links = list(raw.get("docs") or [])
        for _stage, step in _all_steps(raw):
            links.extend(step.get("docs") or [])
        for link in links:
            if "path" in link and link["path"].strip("/") not in pages:
                bad.append(f"{tid}: {link['path']}")
    assert bad == []


def test_related_names_only_tutorials_that_exist(catalogue):
    # Every tutorial file on disk: a locked plugin's (Video Studio without its licence) is not in this
    # process's catalogue, and the page drops a related one that is not (tutorials.resolve).
    import yaml

    on_disk = {yaml.safe_load(p.read_text(encoding="utf-8"))["id"]
               for p in [*(PKG / "tutorials").glob("*.yaml"), *(PKG / "plugins").glob("*/tutorials/*.yaml")]}
    for tid in catalogue.order:
        for other in catalogue.tutorials[tid].get("related") or []:
            assert other in on_disk, f"{tid} relates to missing {other}"


def test_tutorials_ship_with_the_package():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert '"tutorials/*.yaml"' in text and '"plugins/*/tutorials/*.yaml"' in text
    # A video's thumbnail ships beside its YAML.
    assert '"tutorials/*.jpg"' in text and '"plugins/*/tutorials/*.jpg"' in text
    manifest = (ROOT / "MANIFEST.in").read_text(encoding="utf-8")
    assert "recursive-include plexora/tutorials *.yaml *.jpg" in manifest
    assert "recursive-include plexora/plugins/*/tutorials *.yaml *.jpg" in manifest


def test_every_shipped_video_has_its_thumbnail(catalogue, client):
    videos = [tid for tid in catalogue.order if catalogue.tutorials[tid].get("video")]
    assert {"core.getting-started", "core.import", "gating.thresholding", "roi.regions"} <= set(videos)
    for tid in videos:
        answer = client.get(f"/tutorials/{tid}/thumbnail")
        assert answer.status_code == 200 and answer.mimetype.startswith("image/"), tid
    assert client.get("/tutorials/core.keyboard/thumbnail").status_code == 404


def test_reduced_motion_covers_the_tutorial_surfaces():
    css = (PKG / "client" / "src" / "css" / "main.css").read_text(encoding="utf-8")
    block = css[css.index("Guided Tutorials (services/tutorials.js"):]
    assert "prefers-reduced-motion: reduce" in block
    assert "html.plx-reduced-motion .plx-tutorial-row" in block


# -- the schema ---------------------------------------------------------------------------------------------------


def _write(folder, name, text):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text, encoding="utf-8")


@pytest.fixture()
def own_dir(tmp_path, monkeypatch):
    folder = tmp_path / "tutorials"
    folder.mkdir()
    monkeypatch.setattr(tutorials, "CORE_DIR", folder)
    tutorials._cache["key"] = None
    yield folder
    tutorials._cache["key"] = None


BASIC = """
id: core.basic
title: Basic
summary: A tutorial.
level: feature
version: 2
minutes: 3
tool: gating
stages:
  - id: one
    title: One
    steps:
      - {id: a, target: {anchor: viewer.canvas}, text: "Press {mod}K.", skip: sample}
      - {id: b, title: B, text: "On {project}.", complete: {event: "plexora:thing", detail: {x: 1}}}
  - id: masked
    title: Only with a mask
    when: {data: {segmentation: true}}
    steps:
      - {id: c, title: C, text: Cells., complete: {fact: cells.shown}}
"""


def test_a_tutorial_resolves_to_the_engines_shape(own_dir):
    _write(own_dir, "basic.yaml", BASIC)
    assert tutorials.validate_all(None) == []
    resolved = tutorials.resolve("core.basic", tutorials.Context(None, None))
    assert [s["id"] for s in resolved["stages"]] == ["one"]  # no project: no mask, the stage is dropped
    a, b = resolved["stages"][0]["steps"]
    assert a["id"] == "one/core.basic/a" and a["advance"] == "manual" and a["host"] == "viewer"
    assert a["text"]["how"] == "Press {mod}K."  # the page fills the keys
    assert b["text"]["how"] == "On this project."
    assert b["complete"]["on"] == "signal:ev:plexora:thing" and b["advance"] == "auto"
    assert b["complete"]["detail"] == {"x": 1}
    assert resolved["labels"]["kicker"] == "Guided tutorial" and resolved["labels"]["compact"] is True
    assert a["title"] == "" and a["skip"] == "sample" and b["skip"] is None


def test_a_videos_parts_say_where_each_tool_starts(own_dir):
    (own_dir / "basic.jpg").write_bytes(b"\xff\xd8\xff")
    video = "minutes: 3\nvideo: {youtube: Nd2Mxzo80D4, seconds: 402, thumbnail: basic.jpg}\n"
    _write(own_dir, "basic.yaml", BASIC.replace("minutes: 3\n", video + "parts: {first: 0, second: 82}\n"))
    assert tutorials.validate_all(None) == []
    assert tutorials.page_index(None)["parts"] == {"core.first": {"id": "core.basic", "start": 0},
                                                   "core.second": {"id": "core.basic", "start": 82}}
    _write(own_dir, "basic.yaml", BASIC.replace("minutes: 3\n", video + "parts: {late: 402}\n"))
    assert any("parts.late is a whole number of seconds inside the video" in e for e in tutorials.validate_all(None))
    _write(own_dir, "basic.yaml", BASIC.replace("minutes: 3\n", "minutes: 3\nparts: {first: 0}\n"))
    assert any("parts goes with a video" in e for e in tutorials.validate_all(None))


def test_every_notebook_part_names_a_tool_or_a_sheet():
    from plexora.plugins.scimap.server import tools

    parts = tutorials.page_index(plexora.app)["parts"]
    names = {name.split(".", 1)[1] for name in parts if name.startswith("scimap.")}
    # Two sheets and headings, a view with a row of its own, and two steps of the guided analysis.
    extra = {"notebook", "data", "density", "name_neighborhoods", "neighborhood_composition"}
    assert names - extra <= set(tools.TOOLS)
    # Every tool has a video but the three that run code and Outline regions, which has none yet.
    without = {"function", "custom_plot", "python", "gating", "outline"}
    assert set(tools.TOOLS) - names == without
    assert "gating.thresholding" in parts, "Gate in the viewer opens the Thresholding tool's video"


def test_the_guide_icon_switch_is_kept_and_reaches_the_page(client):
    from plexora import paths

    def page():
        return client.get("/").get_data(as_text=True)

    assert "<html data-guide-icons-off" not in page()
    assert client.put("/tutorials", json={"ops": [{"op": "icons", "icons": "no"}]}).status_code == 400
    assert client.put("/tutorials", json={"ops": [{"op": "icons", "icons": False}]}).status_code == 200
    # The other switch of the same setting leaves it alone.
    client.put("/guide_prefs", json={"auto": False})
    assert paths.read_settings()["guide"] == {"auto": False, "icons": False}
    assert tutorials.page_summary([], plexora.app)["icons"] is False
    assert "<html data-guide-icons-off" in page()
    client.put("/tutorials", json={"ops": [{"op": "icons", "icons": True}]})
    assert "<html data-guide-icons-off" not in page()


def test_a_video_comes_with_the_tutorial_and_its_catalogue_entry(own_dir):
    (own_dir / "basic.jpg").write_bytes(b"\xff\xd8\xff")
    _write(own_dir, "basic.yaml", BASIC.replace("minutes: 3\n",
                                               "minutes: 3\nvideo: {youtube: Nd2Mxzo80D4, seconds: 402, "
                                               "start: 264, thumbnail: basic.jpg}\n"))
    assert tutorials.validate_all(None) == []
    ctx = tutorials.Context(None, None)
    want = {"youtube": "Nd2Mxzo80D4", "seconds": 402, "start": 264}
    assert tutorials.resolve("core.basic", ctx)["video"] == want
    assert tutorials.catalog(ctx)["tutorials"][0]["video"] == want
    assert tutorials.thumbnail_path("core.basic") == own_dir / "basic.jpg"


VIDEO_ONLY = """
id: core.watch
title: Watch
summary: A video with no tour yet.
level: feature
version: 1
video: {youtube: Nd2Mxzo80D4, seconds: 402, thumbnail: basic.jpg}
"""


def test_a_video_may_come_before_its_tour(own_dir):
    (own_dir / "basic.jpg").write_bytes(b"\xff\xd8\xff")
    _write(own_dir, "watch.yaml", VIDEO_ONLY)
    _write(own_dir, "basic.yaml", BASIC)
    assert tutorials.validate_all(None) == []
    ctx = tutorials.Context(None, None)
    resolved = tutorials.resolve("core.watch", ctx)
    assert resolved["tour"] is False and resolved["stages"] == []
    listed = {t["id"]: t for t in tutorials.catalog(ctx)["tutorials"]}
    assert listed["core.watch"]["tour"] is False
    assert listed["core.watch"]["progress"] == {"done": 0, "total": 0}
    assert listed["core.basic"]["tour"] is True


def test_without_a_video_a_tutorial_needs_its_stages(own_dir):
    _write(own_dir, "watch.yaml", VIDEO_ONLY.replace("video: {youtube: Nd2Mxzo80D4, seconds: 402, "
                                                     "thumbnail: basic.jpg}\n", ""))
    assert any("stages must be a non-empty list" in e for e in tutorials.validate_all(None))


def test_a_video_with_no_tour_cannot_be_included(own_dir):
    (own_dir / "basic.jpg").write_bytes(b"\xff\xd8\xff")
    _write(own_dir, "watch.yaml", VIDEO_ONLY)
    _write(own_dir, "flow.yaml", """
id: core.flow
title: Flow
summary: One borrowed.
level: advanced
version: 1
stages:
  - {id: first, include: core.watch}
""")
    assert any("is a video, with no tour" in e for e in tutorials.validate_all(None))


@pytest.mark.parametrize("video, words", [
    ("{youtube: short, seconds: 10, thumbnail: basic.jpg}", "11-character id"),
    ("{youtube: Nd2Mxzo80D4, seconds: 0, thumbnail: basic.jpg}", "length in whole seconds"),
    ("{youtube: Nd2Mxzo80D4, seconds: 10, start: 10, thumbnail: basic.jpg}", "inside the video"),
    ("{youtube: Nd2Mxzo80D4, seconds: 10, thumbnail: ../x.jpg}", "beside the YAML"),
    ("{youtube: Nd2Mxzo80D4, seconds: 10, thumbnail: missing.jpg}", "is not beside it"),
    ("{youtube: Nd2Mxzo80D4, seconds: 10, thumbnail: basic.jpg, url: x}", "unknown key 'url'"),
])
def test_a_bad_video_is_refused(own_dir, video, words):
    (own_dir / "basic.jpg").write_bytes(b"\xff\xd8\xff")
    _write(own_dir, "basic.yaml", BASIC.replace("minutes: 3\n", f"minutes: 3\nvideo: {video}\n"))
    errors = tutorials.validate_all(None)
    assert any(words in e for e in errors), errors


@pytest.mark.parametrize("text, words", [
    ("{how: Old shape.}", "one or two short sentences"),
    ("'" + "Far too long. " * 14 + "'", "keep it under"),
    ("One. Two. Three.", "more than two sentences"),
])
def test_a_step_says_one_short_thing(own_dir, text, words):
    _write(own_dir, "x.yaml", BASIC.replace('"Press {mod}K."', text))
    errors = tutorials.validate_all(None)
    assert any(words in e for e in errors), errors


def test_a_skip_names_a_known_fallback(own_dir):
    _write(own_dir, "x.yaml", BASIC.replace("skip: sample", "skip: gating.thing"))
    assert any("belongs to another plugin" in e or "is not one of core's" in e for e in tutorials.validate_all(None))


@pytest.mark.parametrize("bad, words", [
    ("selector: '#x'", "unknown key 'selector'"),
    ("anchor: gating.slider", "is not one of core's"),
])
def test_a_core_tutorial_may_not_point_at_a_selector_or_a_plugins_control(own_dir, bad, words):
    _write(own_dir, "x.yaml", BASIC.replace("anchor: viewer.canvas", bad))
    errors = tutorials.validate_all(None)
    assert any(words in e for e in errors), errors


def test_unknown_predicates_slots_and_completions_are_refused(own_dir):
    text = (BASIC.replace("{data: {segmentation: true}}", "{weather: sunny}")
            .replace("On {project}.", "On {anything}.")
            .replace('event: "plexora:thing"', 'event: "window.alert"'))
    _write(own_dir, "x.yaml", text)
    errors = " ".join(tutorials.validate_all(None))
    assert "unknown predicate 'weather'" in errors
    assert "unknown slot {anything}" in errors
    assert "complete.event must be" in errors


def test_an_include_brings_another_tutorials_stage(own_dir):
    _write(own_dir, "basic.yaml", BASIC)
    _write(own_dir, "flow.yaml", """
id: core.flow
title: Flow
summary: Two in a row.
level: advanced
version: 1
stages:
  - {id: first, include: "core.basic#one"}
""")
    assert tutorials.validate_all(None) == []
    resolved = tutorials.resolve("core.flow", tutorials.Context(None, None))
    assert [s["id"] for s in resolved["stages"]] == ["first"]
    assert resolved["stages"][0]["steps"][0]["id"] == "first/core.basic/a"


def test_an_include_of_a_missing_tutorial_leaves_the_flow_out(own_dir):
    _write(own_dir, "flow.yaml", """
id: core.flow
title: Flow
summary: Broken.
level: advanced
version: 1
stages:
  - {id: first, include: "core.nothing"}
""")
    assert any("no tutorial 'core.nothing'" in e for e in tutorials.validate_all(None))


# -- the routes and progress ---------------------------------------------------------------------------------------


def test_the_catalogue_says_why_a_tutorial_cannot_run_here(client):
    items = {t["id"]: t for t in client.get("/tutorials").get_json()["tutorials"]}
    display = items["core.layers-display"]
    assert display["available"] is False and "Open an image first" in display["reason"]
    assert display["need"] == "data"
    assert items["core.getting-started"]["available"] is True


def test_one_tutorial_comes_with_its_progress_and_a_state(client):
    answer = client.get("/tutorials/core.getting-started").get_json()
    assert answer["guide"]["id"] == "core.getting-started"
    steps = [s["id"] for stage in answer["guide"]["stages"] for s in stage["steps"]]
    assert set(answer["state"]["steps"]) == set(steps)
    assert client.get("/tutorials/core.nothing").status_code == 404


def test_progress_is_kept_per_user_and_merges(client):
    from plexora import paths

    put = lambda ops: client.put("/tutorials", json={"ops": ops})  # noqa: E731
    assert put([{"op": "start", "guide": "core.getting-started"}]).status_code == 200
    step = "move/core.getting-started/zoom"
    assert put([{"op": "mark", "guide": "core.getting-started", "step": step, "s": "done", "at": 5}]).status_code == 200
    # An older mark arriving later does not undo a newer one (two tabs).
    put([{"op": "mark", "guide": "core.getting-started", "step": step, "s": "skipped", "at": 1}])
    stored = paths.read_settings()["tutorials"]
    entry = stored["guides"]["core.getting-started"]
    assert entry["steps"][step]["s"] == "done" and entry["status"] == "active"
    assert stored["active"] == "core.getting-started"
    assert "core.getting-started" in stored["offered"]  # started is answered: never offered again
    put([{"op": "exit", "guide": "core.getting-started", "finished": True}])
    entry = paths.read_settings()["tutorials"]["guides"]["core.getting-started"]
    assert entry["status"] == "done" and entry["version"] >= 1
    items = {t["id"]: t for t in client.get("/tutorials").get_json()["tutorials"]}
    assert items["core.getting-started"]["status"] == "done"


def test_bad_ops_are_refused(client):
    assert client.put("/tutorials", json={"ops": [{"op": "fly"}]}).status_code == 400
    assert client.put("/tutorials", json={"ops": [{"op": "start", "guide": "core.nothing"}]}).status_code == 404
    assert client.put("/tutorials", json={"ops": [{"op": "hide"}]}).status_code == 400
    assert client.put("/tutorials", json="nope").status_code == 400


def test_dont_show_again_offered_seen_and_reset(client):
    from plexora import paths

    client.put("/tutorials", json={"ops": [{"op": "never", "guide": "core.import"},
                                           {"op": "offered", "guide": "core.samples"},
                                           {"op": "seen", "id": "discover.tutorials"},
                                           {"op": "auto", "auto": False}]})
    stored = paths.read_settings()
    assert "core.import" in stored["tutorials"]["never"]
    assert "core.samples" in stored["tutorials"]["offered"]
    assert "discover.tutorials" in stored["tutorials"]["seen"]
    assert stored["guide"]["auto"] is False  # the one switch the notebook's guide reads too
    items = {t["id"]: t for t in client.get("/tutorials").get_json()["tutorials"]}
    assert items["core.import"]["never"] is True
    client.put("/tutorials", json={"ops": [{"op": "reset"}]})
    stored = paths.read_settings()["tutorials"]
    assert stored["never"] == {} and stored["offered"] == {} and stored["guides"] == {}


def test_a_new_version_shows_as_updated_and_is_not_offered_again(client):
    from plexora import paths

    client.put("/tutorials", json={"ops": [{"op": "start", "guide": "core.import"},
                                           {"op": "exit", "guide": "core.import", "finished": True}]})
    settings = paths.read_settings()
    settings["tutorials"]["guides"]["core.import"]["version"] = 0
    paths.write_settings(settings)
    items = {t["id"]: t for t in client.get("/tutorials").get_json()["tutorials"]}
    assert items["core.import"]["updated"] is True
    assert items["core.import"]["offered"] is True


@pytest.fixture()
def no_signals(monkeypatch):
    """No licence and no older project on this machine, whatever the test machine holds."""
    monkeypatch.setattr(tutorials, "_licensed", lambda: False)
    monkeypatch.setattr(tutorials, "_project_before", lambda ms: False)


def _decide(datasources):
    summary = tutorials.page_summary(datasources, plexora.app)
    decided = summary.pop("decided", None)
    if decided:
        tutorials.remember(decided)
    return summary


def test_someone_with_projects_is_returning_and_is_never_offered_anything(no_signals):
    from plexora import paths

    paths.write_settings({})
    first = _decide(["a project"])
    assert first["existing"] is True and first["offers"] == []
    # Final: an empty library later (projects deleted, an update) does not make them new again.
    again = tutorials.page_summary([], plexora.app)
    assert again["existing"] is True and "decided" not in again and again["offers"] == []
    tutorials.apply_ops([{"op": "seen", "id": "x"}], plexora.app)
    assert tutorials.page_summary([], plexora.app)["existing"] is True
    assert tutorials.page_summary([], plexora.app)["index"]["tools"].get("gating")


def test_a_first_page_with_no_sign_of_use_is_a_newcomer_offered_what_plexora_had_then(no_signals):
    from plexora import paths

    paths.write_settings({})
    first = _decide([])
    assert first["existing"] is False and "core.getting-started" in first["offers"]
    stored = paths.read_settings()["tutorials"]
    assert stored["existing"] is False and stored["newcomer"]["at"] > 0
    # Their own first import keeps them new; progress writes keep the record.
    tutorials.apply_ops([{"op": "start", "guide": "core.getting-started"}], plexora.app)
    later = _decide(["their first project"])
    assert later["existing"] is False and "decided" not in later
    # A tutorial an update adds is not in their offers.
    stored = paths.read_settings()
    stored["tutorials"]["newcomer"]["tutorials"].remove("core.getting-started")
    paths.write_settings(stored)
    assert "core.getting-started" not in tutorials.page_summary([], plexora.app)["offers"]


def test_someone_recorded_new_by_an_older_version_who_has_used_plexora_is_returning(no_signals):
    from plexora import paths

    paths.write_settings({"tutorials": {"existing": False, "offered": {"core.getting-started": 1}}})
    assert _decide([])["existing"] is True
    paths.write_settings({"tutorials": {"existing": False}})
    assert _decide(["a project"])["existing"] is True


def test_a_connected_licence_is_a_returning_user(no_signals, monkeypatch):
    from plexora import paths

    paths.write_settings({})
    monkeypatch.setattr(tutorials, "_licensed", lambda: True)
    assert _decide([])["existing"] is True


def test_a_newcomer_turns_returning_when_an_older_project_appears(no_signals, monkeypatch):
    """The website's first page has no library; the shared folder granted later holds earlier work."""
    from plexora import paths

    paths.write_settings({})
    assert _decide([])["existing"] is False
    monkeypatch.setattr(tutorials, "_project_before", lambda ms: True)
    assert _decide(["old project"])["existing"] is True
    monkeypatch.setattr(tutorials, "_project_before", lambda ms: False)
    assert tutorials.page_summary([], plexora.app)["existing"] is True


def test_the_home_page_row_is_for_a_newcomer_only():
    template = (ROOT / "plexora" / "client" / "templates" / "index.html").read_text(encoding="utf-8")
    condition = template[template.index("{% if tut.auto"):template.index('<section class="plx-tutorial-home"')]
    assert "not tut.existing" in condition and "tut.empty" not in condition
    assert "'home.welcome' not in" in condition and "tut.never" in condition


def test_flask_variables_carry_the_summary(client):
    html = client.get("/").get_data(as_text=True)
    assert '"tutorials":' in html and '"index":' in html


def test_find_answers_how_do_i_questions():
    ctx = tutorials.Context(plexora.app, None)
    first = lambda q: tutorials.find(q, ctx)[0]["id"]  # noqa: E731
    assert first("How do I adjust the contrast of a marker?") == "core.layers-display"
    assert first("how do I gate this marker") == "gating.thresholding"
    assert first("How do I connect to a remote data node?") == "core.remote-data"
    assert tutorials.find("", ctx) == []


def test_find_route(client):
    answer = client.get("/tutorials/find?q=create+a+publication+figure").get_json()
    # The figure walkthrough or the image-to-figure workflow, which is built on it.
    assert answer["results"] and answer["results"][0]["id"] in ("figure_builder.figures", "core.workflow-image-to-figure")


def test_the_agent_capabilities_are_registered():
    from plexora.agent.core import core_capabilities

    names = {c.name for c in core_capabilities()}
    assert {"tutorials.search", "viewer.start_tutorial"} <= names


# -- the example folder ----------------------------------------------------------------------------------------------


def test_the_example_folder_unpacks_only_its_own_files(tmp_path, monkeypatch):
    import zipfile

    from plexora import samples
    from plexora.vision import model_files

    archive = tmp_path / "ex.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("ex/image.ome.tif", b"img")
        zf.writestr("ex/markers.csv", b"marker_name\nCD3\n")
        zf.writestr("ex/../escape.txt", b"no")
        zf.writestr("ex/sub/nested.txt", b"no")
        zf.writestr("other/x.txt", b"no")
        zf.writestr("ex/.hidden", b"no")
    monkeypatch.setattr(samples, "folder", lambda: tmp_path)
    monkeypatch.setitem(samples.SAMPLES, "ex", {"title": "ex", "summary": "", "file": "ex.plexora", "path": "ex/v1/",
                                                "bytes": 1, "sha256": "x", "attribution": "",
                                                "folder": {"name": "ex", "file": "ex.zip", "bytes": 1, "sha256": "y"}})
    monkeypatch.setattr(model_files, "download", lambda *a, **k: None)
    assert samples.local_folder("ex") is None
    path = samples._unpack("ex")
    assert sorted(p.name for p in (tmp_path / "ex").iterdir()) == [".plexora-sample", "image.ome.tif", "markers.csv"]
    assert path == samples.local_folder("ex") and not archive.exists()
    assert not (tmp_path / "escape.txt").exists()


def test_a_feature_the_licence_lacks_is_not_listed_and_try_next_skips_it(own_dir, monkeypatch):
    from plexora import licensing

    _write(own_dir, "basic.yaml", BASIC.replace("tool: gating", "tool: gating\nrelated: [core.paid]"))
    _write(own_dir, "paid.yaml", """
id: core.paid
title: Paid
summary: A licensed feature.
level: feature
version: 1
requires: {entitlement: ai}
stages:
  - id: one
    title: One
    steps:
      - {id: a, text: "A step."}
""")
    monkeypatch.setattr(licensing, "allows", lambda grant: False)
    items = {t["id"]: t for t in tutorials.catalog(tutorials.Context(None, None))["tutorials"]}
    assert "core.paid" not in items and items["core.basic"]["related"] == []
    monkeypatch.setattr(licensing, "allows", lambda grant: True)
    items = {t["id"]: t for t in tutorials.catalog(tutorials.Context(None, None))["tutorials"]}
    assert "core.paid" in items and items["core.basic"]["related"] == ["core.paid"]


TOOL_TUTORIALS = ("gating.thresholding", "gating.classifier", "qc.quality-control", "roi.regions",
                  "cell_explorer.explore", "figure_builder.figures", "video_studio.videos", "transcripts.layer",
                  "visium_hd.layer")


def test_every_tool_tutorial_opens_with_what_the_tool_is_for(catalogue):
    """A tool's tutorial starts with a centred card: its purpose, a picture the page can draw, and notes."""
    page = (ROOT / "plexora" / "client" / "src" / "js" / "views" / "tutorialAbout.js").read_text(encoding="utf-8")
    drawn = set(re.findall(r"^        (\w+): \(\) =>", page, flags=re.M))
    assert drawn == set(tutorials.PICTURES)
    for tid in TOOL_TUTORIALS:
        if tid not in catalogue.tutorials:
            # A plugin not loaded here (an optional one); the core tools must be.
            assert tid.split(".")[0] not in ("gating", "qc", "roi", "cell_explorer", "figure_builder"), tid
            continue
        about = catalogue.tutorials[tid].get("about")
        assert about and about["purpose"] and about.get("picture") in drawn, tid
        resolved = tutorials.resolve(tid, tutorials.Context(None, None), catalogue)
        assert resolved["about"]["purpose"] and resolved["about"]["picture"] == about["picture"]


def test_a_tools_first_questions_have_a_walk_that_is_never_listed(catalogue):
    """core.tool-setup is started by the form's own event, ends quietly, and is not in the browser or search."""
    items = {t["id"] for t in tutorials.catalog(tutorials.Context(None, None))["tutorials"]}
    assert "core.tool-setup" not in items
    assert all(hit["id"] != "core.tool-setup" for hit in tutorials.find("tell plexora about your data",
                                                                          tutorials.Context(None, None)))
    resolved = tutorials.resolve("core.tool-setup", tutorials.Context(None, None), catalogue)
    assert resolved["end"] == "quiet" and resolved["stages"][0]["steps"][-1]["complete"]["on"] == "click"
    modal = (ROOT / "plexora" / "client" / "src" / "js" / "views" / "requirementsModal.js").read_text(encoding="utf-8")
    assert "plexora:requirements-shown" in modal and "plexora:requirements-closed" in modal
