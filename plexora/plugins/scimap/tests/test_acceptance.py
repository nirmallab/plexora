"""The redesign's acceptance checks as tests (WP18a).

`audit/review/r1/principles.yaml` holds 38 acceptance checks under seven principles (PR-1 .. PR-7). Each test here is
named by its check: `test_pr_<principle>_<n>_...` is the n-th check of principle PR-<principle>, in the file's order.
The checks only a browser can see (layout, focus, overlays) are steps of `audit/build/acceptance_cdp.mjs` instead,
and its results are in `audit/build/WP18a-acceptance.md`.

Two notebooks are built once for the module over the HTTP routes the page uses, with the real SCIMAP Pro:

- `one`: a single image of 3,000 cells with four planted kinds, prepared and clustered (k-means, k = 4);
- `three`: three images of 1,500 cells each in one table with a `patient` column, prepared and clustered with
  k = 12 (more than ten groups, so a lexicographic order would show).
"""

from __future__ import annotations

import json
import os
import re
import time

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scimappro")

import plexora  # noqa: E402
from plexora.server import plugins as plugin_registry  # noqa: E402

MARKERS = ["CD3", "CD4", "CD8", "CD20", "CD68", "PANCK"]
BRIGHT = {0: ["CD3", "CD4"], 1: ["CD3", "CD8"], 2: ["CD20"], 3: ["CD68"]}
API = "/plugins/scimap/api/notebooks"


def _frame(n, rng, offset=0):
    kinds = rng.integers(0, 4, n)
    X = rng.gamma(2.0, 30.0, (n, len(MARKERS)))
    for kind, names in BRIGHT.items():
        rows = np.flatnonzero(kinds == kind)
        for name in names:
            X[rows, MARKERS.index(name)] *= 12
    frame = pd.DataFrame(X, columns=MARKERS)
    frame.insert(0, "CellID", np.arange(offset + 1, offset + n + 1))
    frame["X_centroid"] = rng.uniform(0, 1500, n)
    frame["Y_centroid"] = rng.uniform(0, 1500, n)
    return frame


def _ok(response):
    body = response.get_json()
    assert response.status_code == 200, body
    assert body["success"], body
    return body


def _view(client, nb):
    return _ok(client.get(f"{API}/{nb}"))["view"]


def _cell(client, nb, cell_id):
    return next(c for c in _view(client, nb)["notebook"]["cells"] if c["id"] == cell_id)


def _wait(client, nb, cell, timeout=300):
    deadline = time.time() + timeout
    while time.time() < deadline:
        step = _cell(client, nb, cell)
        if step["state"] not in ("queued", "running"):
            return step
        time.sleep(0.2)
    raise AssertionError("step did not finish")


def _add(client, nb, tool, params=None):
    body = _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "add_cell", "tool": tool, "params": params or {}}]}))
    return body["created"][0]


def _run(client, nb, cell, **body):
    _ok(client.post(f"{API}/{nb}/cells/{cell}/run", json=body))
    step = _wait(client, nb, cell)
    assert step["state"] == "done", (step.get("run") or {}).get("error")
    return step


def _remove(client, nb, cell):
    """Take a step out once the runner has finished its figures and summary."""
    from plexora.plugins.scimap.server import runner

    deadline = time.time() + 60
    while runner.active(nb) and time.time() < deadline:
        time.sleep(0.1)
    _ok(client.patch(f"{API}/{nb}", json={"ops": [{"op": "remove_cell", "id": cell}]}))


def _draw(client, nb, cell, view, opts=None):
    return _ok(client.post(f"{API}/{nb}/cells/{cell}/draw", json={"view": view, "opts": opts or {}}))["figure"]


def _point_env(mp, root):
    """What the suite's autouse `plexora_data_root` does, for a module-scoped root: never the real data folder."""
    from plexora import paths

    root.mkdir(parents=True, exist_ok=True)
    mp.setenv("PLEXORA_DATA_PATH", str(root))
    mp.delenv("PLEXORA_SHARED_PATH", raising=False)
    mp.setenv("PLEXORA_LIBRARY_PATH", "")
    mp.setenv("PLEXORA_FEATURES_URL", "off")
    mp.setenv("PLEXORA_TELEMETRY", "off")
    mp.setenv("BIOCOGNIA_MARKER_GRAPH", str(root / "_markergraph"))
    paths.reset()


def _build(root, name, frame, *, k, image_id=None, metadata=()):
    from tests.helpers import ALL_CONFIRMED, csv_spec, image_spec, project

    table = root / "tables" / f"{name}.csv"
    table.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(table, index=False)
    spec = csv_spec(str(table), markers=MARKERS, image_id=image_id, metadata=metadata)
    config = root / "config.json"
    entries = json.loads(config.read_text(encoding="utf-8")) if config.exists() else {}
    entries[name] = project(name, dataset=spec, image=image_spec(channels=("DNA", "CD3"), src=f"/tmp/{name}.ome.tif"),
                            confirmed=ALL_CONFIRMED).to_entry()
    config.write_text(json.dumps(entries), encoding="utf-8")
    client = plexora.app.test_client()
    made = _ok(client.post(API, json={"kind": "project", "ref": name}))
    nb = made["notebook_id"]
    prepare = made["view"]["notebook"]["cells"][0]["id"]
    _run(client, nb, prepare)
    made = {"nb": nb, "prepare": prepare, "root": root, "table": table}
    made["cluster"] = _add(client, nb, "cluster", {"method": "kmeans", "k": k})
    _run(client, nb, made["cluster"])
    column = f"kmeans_k{k}"
    for tool, params in (("markers", {"source": column}), ("distance", {"source": column, "shuffles": 0}),
                         ("interaction", {"source": column, "permutations": 20}),
                         ("composition", {"source": column}), ("quality", {"image_qc": False}),
                         ("neighborhoods", {"source": column, "n": 3})):
        made[tool] = _add(client, nb, tool, params)
        _run(client, nb, made[tool])
    return made


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    from plexora.plugins.scimap.server import runner

    if plugin_registry.find(plexora.app, "scimap") is None:  # pragma: no cover
        pytest.skip("scimap is not installed")
    deadline = time.time() + 120
    while runner.active() and time.time() < deadline:
        time.sleep(0.1)
    root = tmp_path_factory.mktemp("acceptance")
    mp = pytest.MonkeyPatch()
    _point_env(mp, root)
    try:
        rng = np.random.default_rng(0)
        one = _build(root, "tonsil", _frame(3000, rng), k=4)
        parts = []
        for i, name in enumerate(("img1", "img2", "img3")):
            part = _frame(1500, rng, offset=i * 1500)
            part["imageid"] = name
            part["patient"] = "P1" if i < 2 else "P2"
            part["annot"] = np.where(part["X_centroid"] < 750, "cortex", "medulla")
            parts.append(part)
        three = _build(root, "cohort", pd.concat(parts, ignore_index=True), k=12, image_id="imageid",
                       metadata=("patient", "annot"))
        yield {"one": one, "three": three, "root": root}
    finally:
        deadline = time.time() + 120
        while runner.active() and time.time() < deadline:
            time.sleep(0.1)
        mp.undo()


@pytest.fixture
def client(built, plexora_data_root, monkeypatch):
    """The module's root again for this test (the suite's autouse fixture gave it a fresh one)."""
    _point_env(monkeypatch, built["root"])
    return plexora.app.test_client()


# -- helpers over the page's figures ---------------------------------------------------------------------------------


def _natural_key(value):
    return [(0, int(part), "") if part.isdigit() else (1, 0, part.lower()) for part in re.split(r"(\d+)", str(value))]


def _axes(fig):
    """`{axis: [categories in the order drawn]}` for every category axis of a plotly figure, plus `legend`."""
    layout, data = fig.get("layout") or {}, fig.get("data") or []
    out = {}
    for name, axis in layout.items():
        if not re.fullmatch(r"[xy]axis\d*", name) or not isinstance(axis, dict):
            continue
        if axis.get("categoryarray"):
            out[name] = [str(v) for v in axis["categoryarray"]]
            continue
        if axis.get("tickmode") == "array" and axis.get("ticktext"):
            out[name] = [str(v) for v in axis["ticktext"]]
            continue
        letter, ref = name[0], name[1:].replace("axis", "")
        seen = []
        for trace in data:
            if str(trace.get(f"{letter}axis") or letter) != letter + ref:
                continue
            values = trace.get(letter)
            if isinstance(values, list):
                seen += [str(v) for v in values if str(v) not in seen]
        if axis.get("type") == "category" or (seen and not all(_number(v) for v in seen)):
            out[name] = seen
    named = [t for t in data if t.get("name") and t.get("showlegend", True) is not False]
    out["legend"] = [str(t["name"]) for t in sorted(named, key=lambda t: t.get("legendrank", 1000))]
    return out


def _number(text):
    try:
        float(text)
        return True
    except (TypeError, ValueError):
        return False


def _catalogue(client, nb, cell):
    return _ok(client.get(f"{API}/{nb}/cells/{cell}/figures"))["figures"]["catalogue"]["views"]


def _plots(client, b, tools=("cluster", "markers", "distance", "interaction", "composition", "quality",
                             "neighborhoods")):
    """Every plot view of every step, drawn with its defaults: `[(tool, view, entry)]`."""
    out = []
    for tool in tools:
        for view in _catalogue(client, b["nb"], b[tool]):
            if view["kind"] not in ("plot",):
                continue
            out.append((tool, view, _draw(client, b["nb"], b[tool], view["id"])))
    return out


# -- PR-1: what you see is what you get ------------------------------------------------------------------------------


def _svg_labels(svg):
    """The text of an SVG in document order: matplotlib keeps each label as a comment over its glyphs."""
    return [t.strip() for t in re.findall(r"<!--\s*(.*?)\s*-->", svg)] + re.findall(r"<text[^>]*>([^<]*)</text>", svg)


def test_pr_1_1_the_download_draws_the_items_order_and_colours_of_the_page(built, client):
    b = built["three"]
    groups = [str(g) for g in range(12)]
    for view in ("heatmap", "sizes"):
        fig = _draw(client, b["nb"], b["cluster"], view)["figure"]
        axes = _axes(fig)
        shown = next((v for v in axes.values() if set(v) == set(groups)), None)
        assert shown, (view, axes, [{k: t.get(k) for k in ("type", "name", "x", "y")} for t in fig["data"]][:3])
        svg = client.get(f"{API}/{b['nb']}/cells/{b['cluster']}/figures/{view}.svg?view={view}")
        assert svg.status_code == 200
        text = svg.get_data(as_text=True)
        drawn = []
        for label in _svg_labels(text):
            # A cluster's suggested name follows its id on the download ("0 (T cell)"): the id is the label.
            label = label.split(" (", 1)[0]
            if label in groups and label not in drawn:
                drawn.append(label)
        assert drawn in (shown, shown[::-1]), (view, shown, drawn)
        assert ("log" in text.lower()) == (any(a.get("type") == "log" for a in fig["layout"].values()
                                               if isinstance(a, dict)))
        if view == "sizes":
            colours = {str(t["marker"]["color"]).lower() for t in fig["data"]
                       if isinstance((t.get("marker") or {}).get("color"), str)}
            fills = set(re.findall(r"#[0-9a-f]{6}", text.lower()))
            assert colours and colours <= fills, colours - fills


def test_pr_1_2_two_steps_of_one_tool_never_share_a_result(built, client):
    b = built["one"]
    before = client.post(f"{API}/{b['nb']}/cells/{b['cluster']}/draw", json={"view": "heatmap", "opts": {}}).data
    again = _add(client, b["nb"], "cluster", {"method": "kmeans", "k": 4})
    step = _run(client, b["nb"], again)
    first = _cell(client, b["nb"], b["cluster"])
    assert step["run"]["effective"]["label"] != first["run"]["effective"]["label"]
    after = client.post(f"{API}/{b['nb']}/cells/{b['cluster']}/draw", json={"view": "heatmap", "opts": {}}).data
    assert after == before
    _remove(client, b["nb"], again)


def test_pr_1_4_a_plot_that_draws_fewer_cells_says_n_of_m(built, client, monkeypatch):
    from plexora.plugins.scimap.server import figures

    monkeypatch.setattr(figures, "SPREAD_POINTS", 200)
    b = built["one"]
    entry = _draw(client, b["nb"], b["cluster"], "violin", {"markers": ["CD20"], "log": True})
    assert re.search(r"200 of (up to )?[\d,]+ cells", entry["note"]), entry["note"]
    # The tissue map draws every cell (the page's WebGL scatter): nothing to say.
    from plexora.plugins.scimap.server import views

    assert not hasattr(views, "TISSUE_POINTS") or "TISSUE_POINTS" not in _source_uses(views)


def _source_uses(module):
    import inspect

    text = inspect.getsource(module)
    return text.replace("TISSUE_POINTS = ", "", 1)


def test_pr_1_5_every_views_call_reproduces_its_figure_in_a_clean_kernel(built, client, tmp_path):
    import shutil
    import subprocess
    import sys

    b = built["one"]
    work = _view(client, b["nb"])["working"]
    copy = tmp_path / "copy.h5ad"
    shutil.copy(work["path"], copy)
    calls = []
    for tool in ("cluster", "markers", "distance", "interaction", "composition"):
        for view in _catalogue(client, b["nb"], b[tool]):
            if view["kind"] not in ("plot", "compute"):
                continue
            entry = _draw(client, b["nb"], b[tool], view["id"])
            assert entry.get("call"), (tool, view["id"])
            calls.append((f"{tool}/{view['id']}", entry["call"]))
    script = ["import json, sys, warnings", "warnings.simplefilter('ignore')", "import matplotlib",
              "matplotlib.use('Agg')", "import anndata as ad", "import scimappro as sm",
              f"base = ad.read_h5ad({str(copy)!r})", "failed = {}"]
    for name, call in calls:
        body = "\n".join("    " + line for line in call.splitlines())
        script += ["adata = base.copy()", "try:", body, "except Exception as exc:",
                   f"    failed[{name!r}] = repr(exc)[:200]"]
    script.append("print(json.dumps(failed))")
    path = tmp_path / "views.py"
    path.write_text("\n".join(script))
    env = {**os.environ, "MPLBACKEND": "Agg"}
    done = subprocess.run([sys.executable, str(path)], capture_output=True, text=True, env=env, timeout=600)
    assert done.returncode == 0, done.stderr[-2000:]
    assert json.loads(done.stdout.strip().splitlines()[-1]) == {}


def test_pr_1_6_the_title_and_colour_bar_name_the_statistic_drawn(built, client):
    b = built["one"]
    for standard, word in (("column", "z-score"), ("row", "z-score"), ("none", "mean")):
        entry = _draw(client, b["nb"], b["cluster"], "heatmap", {"standard": standard})
        trace = entry["figure"]["data"][0]
        bar = ((trace.get("colorbar") or {}).get("title") or {}).get("text", "")
        assert word in bar.lower(), (standard, bar)
        if standard == "none":
            assert "z-score" not in bar.lower()
        assert "mean" in entry["title"].lower()


# -- PR-2: the user drives -------------------------------------------------------------------------------------------


def _choices_of_done(client, nb):
    return {c["id"]: (dict(c.get("params") or {}), dict(c.get("choice_defaults") or {}))
            for c in _view(client, nb)["notebook"]["cells"] if c["state"] == "done"}


def test_pr_2_2_no_steps_input_default_is_its_own_output(built, client):
    from plexora.plugins.scimap.server import store, tools

    for key in ("one", "three"):
        b = built[key]
        document = store.load(b["nb"])
        for cell in _view(client, b["nb"])["notebook"]["cells"]:
            mine = tools.own_outputs(next(c for c in document["cells"] if c["id"] == cell["id"]))
            for field, value in (cell.get("choice_defaults") or {}).items():
                assert value not in mine, (cell["tool"], field, value)
                assert not set(cell["choices"].get(field) or []) & mine, (cell["tool"], field)


def test_pr_2_3_a_skipped_quality_check_is_named_in_the_headline(built, client):
    b = built["three"]
    result = _ok(client.get(f"{API}/{b['nb']}/cells/{b['quality']}/result"))["result"]
    text = result["headline"]["strong"] + result["headline"]["rest"]
    assert "nuclear stain" in text


def test_pr_2_3_a_nuclear_channel_left_out_at_prepare_is_named_with_the_skipped_check():
    from plexora.plugins.scimap.server import results, tools

    work = {"markers": ["CD3", "CD8"], "markers_dropped": ["DNA1"], "columns": [{"name": "Area", "kind": "number"}],
            "images": ["a"], "image_column": "imageid"}
    before, checks = [], {}
    tools._cell_checks({}, work, "q", "imageid", before, lambda *a: None, checks, 1.0)
    note = results._quality_checks_note({"checks": checks})
    assert "DNA1" in note and "nucle" in note, note


def test_pr_2_5_new_step_defaults_that_differ_from_the_tools_own_show_on_the_step(built, client):
    from plexora.plugins.scimap.server import install, notebooks

    said = {"edge": "edge cells suggested out", "on_log": "matrix log", "shuffles": "shuffles", "reach": "within",
            "engine": None}
    assert {k for v in notebooks.NEW_STEP_PARAMS.values() for k in v} <= set(said)
    b = built["three"]
    distance = _add(client, b["nb"], "distance", {"source": "kmeans_k12"})
    _run(client, b["nb"], distance)
    for tool, cell in (("quality", b["quality"]), ("cluster", b["cluster"]), ("distance", distance)):
        chips = " ".join(_cell(client, b["nb"], cell)["chips"]).lower()
        for key in notebooks.NEW_STEP_PARAMS[tool]:
            if key == "reach" and not install.has_param("sp.spatialDistance", "within"):
                continue  # an older SCIMAP Pro keeps no share within a distance, and the step says none
            assert said[key] in chips, (tool, key, chips)
    _remove(client, b["nb"], distance)


# -- PR-3: the whole answer is visible by default --------------------------------------------------------------------


def test_pr_3_1_a_violin_opens_on_the_steps_top_markers_and_names_them(built, client):
    b = built["one"]
    entry = _draw(client, b["nb"], b["cluster"], "violin")
    shown = re.search(r"Spread of (.*) by group", entry["title"]).group(1).split(", ")
    result = _ok(client.get(f"{API}/{b['nb']}/cells/{b['cluster']}/result"))["result"]
    tops = [str(t[0]) for t in result["top_markers"] if t]
    assert shown and set(shown) <= set(tops) | set(sum((list(t) for t in result["top_markers"]), [])), shown
    # Not the first markers of the panel by position.
    assert shown != MARKERS[:len(shown)]
    assert "CD20" in shown or "CD68" in shown


def test_pr_3_2_on_a_dataset_every_summary_of_several_images_says_how(built, client):
    b = built["three"]
    how = re.compile(r"pooled|mean of|each image|per image|one image|of 3 images|image by image|averaged|compared inside \d+ of \d+", re.I)
    missing = []
    for tool, view, entry in _plots(client, b):
        if entry.get("error") or entry.get("unavailable"):
            continue
        if not how.search(" ".join([entry.get("note") or "", entry.get("title") or ""])):
            missing.append(f"{tool}/{view['id']}: {entry.get('note')!r}")
    assert not missing, missing


#: The controls that pick which item a plot shows: one image, one group, one target, one pair of markers.
SELECTORS = {"image", "group", "target", "markerA", "markerB", "feature", "groupby", "split"}


def test_pr_3_3_every_control_that_picks_what_a_plot_shows_is_on_its_own_bar(built, client):
    off = []
    for key in ("one", "three"):
        b = built[key]
        for tool in ("cluster", "markers", "distance", "interaction", "composition", "quality", "neighborhoods"):
            for view in _catalogue(client, b["nb"], b[tool]):
                picks = [c for c in view["controls"] if c in SELECTORS]
                if view["id"] == "violin" or view["id"] == "histograms":
                    picks.append("markers")
                off += [f"{tool}/{view['id']}:{c}" for c in picks if c not in view["quick"]]
    assert not sorted(set(off)), sorted(set(off))


def test_pr_3_4_sample_groups_come_only_from_the_sample_table(built, client):
    b = built["three"]
    compare = _add(client, b["nb"], "compare", {})
    cell = _cell(client, b["nb"], compare)
    written = {c["run"]["effective"].get("label") for c in _view(client, b["nb"])["notebook"]["cells"]
               if (c.get("run") or {}).get("effective")}
    flags = {"spatialOutlier"}
    assert not set(cell["choices"]["by"]) & (written | flags), cell["choices"]["by"]
    _remove(client, b["nb"], compare)
    # A view grouped by a sample column offers only sample columns.
    for view in _catalogue(client, b["nb"], b["composition"]):
        if "groupby" in view["controls"]:
            assert not set(view.get("defaults", {}).get("groupby") or []) & written


def test_pr_3_5_top_markers_opens_on_every_group(built, client):
    b = built["three"]
    entry = _draw(client, b["nb"], b["markers"], "ranked")
    assert entry["title"] == "Top markers of each group"
    assert "groups=None" in entry["call"] or "groups=" not in entry["call"]


# -- PR-4: same kind of thing, same capabilities and same words ------------------------------------------------------


def test_pr_4_1_one_natural_order_on_every_axis_and_legend(built, client):
    b = built["three"]
    groups = {str(g) for g in range(12)}
    wrong = []
    for tool, view, entry in _plots(client, b):
        if entry.get("error") or "figure" not in entry or view.get("defaults", {}).get("order") == "cluster":
            continue
        for axis, values in _axes(entry["figure"]).items():
            if len(values) >= 3 and set(values) <= groups and values != sorted(values, key=_natural_key) \
                    and values[::-1] != sorted(values, key=_natural_key):
                wrong.append(f"{tool}/{view['id']} {axis}: {values}")
    assert not wrong, wrong


def test_pr_4_2_a_category_keeps_its_colour_through_name_groups(built, client):
    b = built["one"]
    before = {c["name"]: c for c in _view(client, b["nb"])["working"]["columns"]}["kmeans_k4"]["colors"]
    named = _add(client, b["nb"], "name_groups", {"source": "kmeans_k4",
                                                  "names": {"0": "T", "1": "T", "2": "B", "3": "Mac"}})
    step = _run(client, b["nb"], named)
    column = step["run"]["effective"]["label"]
    after = {c["name"]: c for c in _view(client, b["nb"])["working"]["columns"]}[column]["colors"]
    assert after["B"] == before["2"] and after["Mac"] == before["3"]
    assert after["T"] in (before["0"], before["1"])


def test_pr_4_3_every_panel_of_a_step_reads_the_same_markers_and_layer_and_says_which(built, client):
    b = built["one"]
    reads = set()
    for view in ("heatmap", "violin"):
        entry = _draw(client, b["nb"], b["cluster"], view)
        found = re.search(r"Reads ([^·]*)", entry.get("note") or "")
        assert found, (view, entry.get("note"))
        reads.add(found.group(1).strip())
    assert len(reads) == 1, reads


def test_pr_4_4_every_category_view_offers_the_drill_menu_and_each_action_draws(built, client):
    b = built["three"]
    failed = []
    for tool in ("cluster", "markers", "distance", "interaction", "composition"):
        for view in _catalogue(client, b["nb"], b[tool]):
            axes = view.get("axes") or {}
            if view["kind"] != "plot" or not any(a.get("column") for a in axes.values()):
                continue
            for axis in axes.values():
                if not axis.get("column") or not axis.get("opt"):
                    continue
                value = "1" if axis["role"] in ("group", "from", "to") else None
                if value is None:
                    continue
                entry = _draw(client, b["nb"], b[tool], view["id"], {axis["opt"]: [value]})  # "Only"
                if entry.get("error"):
                    failed.append(f"{tool}/{view['id']} only {axis['opt']}: {entry['error']}")
            for action in view.get("actions") or []:
                pick = {"marker": ["CD3"], "image": ["img2"]}.get((axes.get("x") or {}).get("role"), ["1"])
                opts = {k: (pick if v == "x" else v) for k, v in (action.get("set") or {}).items()}
                target = action.get("view") or view["id"]
                entry = _draw(client, b["nb"], b[tool], target, {k: v for k, v in opts.items() if v is not None})
                if entry.get("error"):
                    failed.append(f"{tool}/{view['id']} -> {target}: {entry['error']}")
    assert failed == [], failed


# Was an expected failure: SCIMAP Pro's per-image interaction matrix raised on a phenotype subset. Fixed in
# SCIMAP Pro (result-text audit, 2026-12-06).
def test_pr_4_4_the_per_image_interaction_drill_only_from_one_kind_draws(built, client):
    b = built["three"]
    entry = _draw(client, b["nb"], b["interaction"], "byimage", {"from": ["1"]})
    assert not entry.get("error"), entry.get("error")


def test_pr_4_5_notes_and_hints_describe_only_what_the_plot_can_do():
    import pathlib

    from plexora.plugins.scimap.server import views

    texts = []
    for family in views.CATALOGUE.values():
        for view in family:
            texts.append((view.id, view.hint))
    guides = pathlib.Path(views.__file__).parent.parent / "guides"
    for path in guides.rglob("*.yaml"):
        texts.append((path.name, path.read_text(encoding="utf-8")))
    said = [name for name, text in texts if re.search(r"drag the (line|gate)", str(text), re.I)
            and name not in ("gate", "gate.yaml", "gating.yaml")]
    assert not said, said


def test_pr_4_6_axis_titles_match_the_axis_contents(built, client):
    b = built["three"]
    images = {"img1", "img2", "img3"}
    wrong = []
    for tool, view, entry in _plots(client, b):
        if "figure" not in entry:
            continue
        layout = entry["figure"].get("layout") or {}
        for axis, values in _axes(entry["figure"]).items():
            if axis == "legend" or not values:
                continue
            title = str(((layout.get(axis) or {}).get("title") or {}).get("text") or "")
            if set(values) <= images and title and "image" not in title.lower():
                wrong.append(f"{tool}/{view['id']} {axis}: {title!r} over images")
    assert not wrong, wrong


# -- PR-5: show only encodings that carry information ----------------------------------------------------------------


def test_pr_5_1_one_image_has_no_default_panel_of_images(built, client):
    b = built["one"]
    wrong = []
    for tool in ("cluster", "markers", "distance", "interaction", "composition", "quality", "neighborhoods"):
        figs = _ok(client.get(f"{API}/{b['nb']}/cells/{b[tool]}/figures"))["figures"]
        views = {v["id"]: v for v in figs["catalogue"]["views"]}
        for figure in figs["figures"]:
            view = views.get(figure["view"]) or {}
            roles = {a.get("role") for a in (view.get("axes") or {}).values()}
            if "image" in roles or figure["view"] in ("byimage", "perimage", "pies", "similarity"):
                wrong.append(f"{tool}/{figure['view']}")
    assert not wrong, wrong


def test_pr_5_2_every_distance_axis_and_colour_bar_has_a_quantity_and_unit(built, client):
    b = built["one"]
    for tool in ("distance",):
        for view in _catalogue(client, b["nb"], b[tool]):
            if view["kind"] != "plot" or view["id"] == "tissue":
                continue
            entry = _draw(client, b["nb"], b[tool], view["id"])
            if "figure" not in entry:
                continue
            fig = entry["figure"]
            texts = [entry["title"]]
            texts += [str((((a.get("title") or {}).get("text")) or "")) for k, a in fig["layout"].items()
                      if re.fullmatch(r"[xy]axis\d*", k) and isinstance(a, dict)]
            texts += [str(((t.get("colorbar") or {}).get("title") or {}).get("text") or "") for t in fig["data"]]
            texts += [str(((((fig["layout"].get("coloraxis") or {}).get("colorbar")) or {}).get("title") or {})
                          .get("text") or "")]
            assert any(re.search(r"\b(px|µm)\b", t) for t in texts), (view["id"], texts)
    # Every colour bar of the step's other views names what it shows.
    for tool in ("interaction", "cluster"):
        entry = _draw(client, b["nb"], b[tool], "matrix" if tool == "interaction" else "heatmap")
        bar = str(((entry["figure"]["data"][0].get("colorbar") or {}).get("title") or {}).get("text") or "")
        assert bar.strip(), tool


def _luminance(hex_colour):
    rgb = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def test_pr_5_3_every_categorical_colour_stands_3_to_1_against_the_plot():
    """WP35 (owner D11): SCIMAP Pro's shades are darkened along their hue, so every one stands 3:1 on the white
    figure and on the dark surface (the floating map, the viewer); so are the notebook's free colours."""
    from scimappro.pl._theme import DARK_BACKGROUND, categoryColors

    from plexora.plugins.scimap.server import overlay, palette

    dark = _luminance(DARK_BACKGROUND)
    weak = set()
    shades = []
    for n in (6, 8, 12, 20, 28, 40):
        series = pd.Series(pd.Categorical([str(i) for i in range(n)]))
        shades += list(categoryColors(series, verbose=False).values())
    shades += palette.pool()[:120] + list(palette.OKABE_ITO) + list(overlay.PALETTE)
    for colour in shades:
        lum = _luminance(colour)
        if (1.0 + 0.05) / (lum + 0.05) < 3.0 or (lum + 0.05) / (dark + 0.05) < 3.0:
            weak.add(colour)
    assert not weak, sorted(weak)


def _trace_colors(fig):
    """`{category: colour}` from a plotly figure's named traces (bars, scatter groups)."""
    out = {}
    for trace in fig.get("data") or []:
        colour = (trace.get("marker") or {}).get("color")
        if trace.get("name") is not None and isinstance(colour, str):
            out[str(trace["name"])] = colour.lower()
    return out


def test_interpretation_r5_06_one_cluster_one_colour_on_every_plot_and_export(built, client):
    """WP35: the same cluster is one colour in the data card, the composition bars, Neighborhoods' "What each
    holds", the heatmap's labels, the tissue map's legend, the viewer overlay and the HTML report."""
    from plexora.plugins.scimap.server import overlay

    b = built["three"]
    column = "kmeans_k12"
    kept = {c["name"]: c for c in _view(client, b["nb"])["working"]["columns"]}[column]["colors"]
    kept = {k: v.lower() for k, v in kept.items()}
    assert len(set(kept.values())) == len(kept)
    stacked = _trace_colors(_draw(client, b["nb"], b["composition"], "stacked")["figure"])
    holds = _trace_colors(_draw(client, b["nb"], b["neighborhoods"], "holds")["figure"])
    assert stacked and holds
    for name, colour in {**stacked, **holds}.items():
        if name in kept:
            assert colour == kept[name], (name, colour, kept[name])
    assert set(kept) & set(stacked) and set(kept) & set(holds)
    heat = _draw(client, b["nb"], b["cluster"], "heatmap")["figure"]
    ticks = next(a.get("ticktext") for k, a in heat["layout"].items()
                 if re.fullmatch(r"[xy]axis\d*", k) and isinstance(a, dict) and a.get("ticktext"))
    for text in ticks:
        # The group's square, its id, then its suggested name when it has one (muted, in a span of its own).
        name = re.sub(r" <span[^>]*>\(.*\)</span>$", "", text.split("</span> ", 1)[1])
        assert kept[name] in text.lower(), text
    from plexora.plugins.scimap.server import embedding, notebooks, store

    # The tissue map's legend and the page's WebGL scatter read the same colours.
    legend = embedding.legend(notebooks.work_of(store.load(b["nb"])), column, "img1") or {}
    assert legend.get("kind") == "category"
    assert {c: k.lower() for c, k in zip(legend["categories"], legend["colors"])} == \
        {c: kept[c] for c in legend["categories"]}
    _ok(client.post(f"{API}/{b['nb']}/overlay", json={"column": column}))
    record = overlay.get()
    assert {k: v.lower() for k, v in (record.get("colors") or {}).items()} == kept
    report = client.get(f"{API}/{b['nb']}/export?format=html").get_data(as_text=True)
    assert any(f"background:{v}" in report.lower() for v in kept.values())
    script = client.get(f"{API}/{b['nb']}/export?format=py").get_data(as_text=True)
    assert "COLORS = {" in script and column in script
    # A .scimap bundle carries the map, so the imported notebook keeps every colour.
    from plexora.plugins.scimap.server import export, palette

    payload = client.get(f"{API}/{b['nb']}/export?format=scimap").get_data()
    made = export.import_native(payload)
    assert {k: v.lower() for k, v in palette.stored(made["id"])[column].items()} == kept


def test_pr_5_4_top_markers_lists_only_higher_markers_and_no_constant_column(built, client):
    b = built["three"]
    result = _ok(client.get(f"{API}/{b['nb']}/cells/{b['markers']}/result"))["result"]
    keys = [c["key"] for c in result["table"]["columns"]]
    rows = result["table"]["rows"]
    for i, key in enumerate(keys):
        if key in ("group", "rank", "marker"):
            continue
        assert len({row[i] for row in rows}) > 1, f"{key} is the same on every row"
    for group, tops in result["tops"].items():
        for marker in tops:
            row = next(r for r in rows if r[0] == group and r[2] == marker)
            assert row[keys.index("auroc")] > 0.5, (group, marker, row)


def test_pr_5_5_scaled_colours_are_sequential_and_diverging_ones_centred(built, client):
    b = built["one"]
    for standard in ("column", "row", "none"):
        trace = _draw(client, b["nb"], b["cluster"], "heatmap", {"standard": standard})["figure"]["data"][0]
        lo, hi = trace.get("zmin"), trace.get("zmax")
        diverging = trace.get("zmid") is not None
        if diverging:
            assert trace["zmid"] == 0 and lo is not None and abs(lo + hi) < 1e-9, (standard, lo, hi)
        else:
            scale = trace["colorscale"]
            assert _luminance(scale[0][1]) != _luminance(scale[-1][1])
    trace = _draw(client, b["nb"], b["interaction"], "matrix")["figure"]["data"][0]
    assert trace.get("zmid") == 0


def test_pr_5_6_a_share_that_rounds_to_zero_is_shown_with_its_count():
    from plexora.plugins.scimap.server import headlines

    text = headlines.share_text(24, 300_000)
    assert text == "24 cells (<0.1%)"
    assert headlines.share_text(3000, 30_000) == "10.0%"
    said = headlines.labels({"groups": [{"id": "0", "count": 299_976}, {"id": "1", "count": 24}],
                             "n_cells": 300_000, "largest_pct": 99.992, "smallest_pct": 0.008}, "cluster")
    assert "the smallest 24 cells (<0.1%)" in said["headline"]["rest"]


# -- PR-6: ask only what only the user knows -------------------------------------------------------------------------


def test_pr_6_1_compare_never_preselects_the_column_to_compare(built, client):
    b = built["three"]
    _ok(client.put(f"{API}/{b['nb']}/samples", json={"samples": {"columns": ["patient", "arm"], "rows": {
        "img1": {"patient": "P1", "arm": "A"}, "img2": {"patient": "P1", "arm": "B"},
        "img3": {"patient": "P2", "arm": "B"}}}}))
    compare = _add(client, b["nb"], "compare", {})
    cell = _cell(client, b["nb"], compare)
    # Nothing is chosen for the person: the strip proposes and waits for a confirmation (RC-5).
    assert not cell["params"].get("by")
    confirm = cell.get("confirm") or {}
    assert "Confirm before the first run" in confirm.get("text", "")
    # The replicate is never proposed as the thing to compare.
    assert confirm.get("by") not in ("patient", confirm.get("replicate"), "imageid")
    _remove(client, b["nb"], compare)


def test_pr_6_2_the_nuclear_stain_field_offers_only_nuclear_channels(built, client):
    from plexora.plugins.scimap.server import tools

    work = {"markers": ["DNA1", "CD3", "DAPI2", "CD8"]}
    assert tools.nuclear_choices(work) == ["DNA1", "DAPI2"]
    b = built["three"]
    cell = _cell(client, b["nb"], b["quality"])
    assert cell["choices"]["nuclear"] == []
    assert not cell["choice_defaults"].get("nuclear")
    field = next(f for f in tools.TOOLS["quality"]["fields"] if f["name"] == "nuclear")
    assert "nuclear" in (field.get("empty") or "").lower()


def test_pr_6_3_label_columns_from_the_file_are_offered_and_marked(built, client):
    b = built["three"]
    cell = _cell(client, b["nb"], b["composition"])
    assert "annot" in cell["choices"]["source"]
    assert "annot" in (cell.get("from_file") or [])
    assert "kmeans_k12" not in (cell.get("from_file") or [])


def test_pr_6_4_radius_and_neighbour_count_come_with_a_data_default_and_its_consequence(built, client):
    b = built["three"]
    work = _view(client, b["nb"])["working"]
    spacing = work["spacing"]["median"]
    for tool in ("interaction", "neighborhoods", "quality"):
        made = _add(client, b["nb"], tool, {})
        cell = _cell(client, b["nb"], made)
        radius = cell["params"].get("radius")
        assert radius and abs(radius - 2 * spacing) <= 5, (tool, radius, spacing)
        notes = cell.get("field_notes") or {}
        assert "apart" in notes.get("radius", ""), notes
        if tool != "quality":
            assert "nearest" in notes.get("knn", "").lower(), notes
        _remove(client, b["nb"], made)


def test_pr_6_5_images_without_a_known_pixel_size_ask_once_before_a_distance_step(built, client):
    """Owner D12 (WP29): a distance, interaction or neighborhood step asks for the pixel size only when an image
    has none, once (the card's positions row and the step say it), and runs in pixels meanwhile: never blocked.
    Images in different units are converted per image, or refused (test_wp29_data_facts)."""
    b = built["three"]
    view = _view(client, b["nb"])
    card = view.get("data_card") or {}
    rows = {r.get("key") or r.get("id"): r for r in card.get("rows") or []}
    positions = rows.get("positions") or {}
    ask = positions.get("ask") or {}
    assert ask.get("kind") == "pixel_size" and len(ask.get("images") or []) == 3, positions
    assert ask["text"].startswith("No pixel size for ")
    for tool in ("distance", "interaction", "neighborhoods"):
        assert view["availability"][tool]["enabled"] or "pixel" not in (view["availability"][tool]["reason"] or "")
        made = _add(client, b["nb"], tool, {})
        cell = _cell(client, b["nb"], made)
        assert cell.get("pixel_ask") == ask["text"], cell.get("pixel_ask")
        _remove(client, b["nb"], made)
    # Not asked about anywhere else: an expression step carries no question.
    made = _add(client, b["nb"], "markers", {})
    assert "pixel_ask" not in _cell(client, b["nb"], made)
    _remove(client, b["nb"], made)


# -- PR-2 and PR-1, last: they add steps and change the file ---------------------------------------------------------


def test_pr_2_1_a_later_step_never_changes_a_done_steps_inputs(built, client):
    b = built["one"]
    before = _choices_of_done(client, b["nb"])
    later = _add(client, b["nb"], "cluster", {"method": "kmeans", "k": 5})
    _run(client, b["nb"], later)
    after = _choices_of_done(client, b["nb"])
    for cell_id, kept in before.items():
        assert after[cell_id] == kept, cell_id
    _remove(client, b["nb"], later)


def test_pr_2_4_no_step_reruns_without_a_user_action(built, client):
    b = built["one"]
    runs = {c["id"]: (c.get("run") or {}).get("run_id") for c in _view(client, b["nb"])["notebook"]["cells"]}
    # A changed setting marks the step; it does not run it.
    _ok(client.patch(f"{API}/{b['nb']}", json={"ops": [{"op": "set_params", "id": b["cluster"],
                                                        "params": {"k": 6}}]}))
    time.sleep(1.5)
    view = _view(client, b["nb"])
    assert not view["running"]
    now = {c["id"]: (c.get("run") or {}).get("run_id") for c in view["notebook"]["cells"]}
    assert now == runs
    assert _cell(client, b["nb"], b["cluster"])["state"] not in ("queued", "running")
    _ok(client.patch(f"{API}/{b['nb']}", json={"ops": [{"op": "set_params", "id": b["cluster"],
                                                        "params": {"k": 4}}]}))


def test_pr_1_3_a_result_rewritten_under_the_same_run_is_drawn_again(built, client, monkeypatch):
    """The cache keys carry the content stamps a run wrote (PRINCIPLES-04): a result rewritten under the same
    run (Regions following the viewer) is drawn again, never served from before."""
    from plexora.plugins.scimap.server import figures, store

    b = built["one"]
    _draw(client, b["nb"], b["cluster"], "sizes")
    drawn = []
    real = figures.draw
    monkeypatch.setattr(figures, "draw", lambda *a, **k: drawn.append(a[4]) or real(*a, **k))
    _draw(client, b["nb"], b["cluster"], "sizes")
    assert drawn == []  # from the cache
    document = store.load(b["nb"])
    cell = next(c for c in document["cells"] if c["id"] == b["cluster"])
    writes = cell["run"]["lineage"]["writes"]
    assert writes
    kept = writes[0]["stamp"]
    writes[0]["stamp"] = "rewritten"
    store.save(document)
    try:
        _draw(client, b["nb"], b["cluster"], "sizes")
        assert drawn == ["sizes"]
    finally:
        # The module's notebook is shared: a stamp left rewritten makes every later test's result "missing".
        document = store.load(b["nb"])
        cell = next(c for c in document["cells"] if c["id"] == b["cluster"])
        cell["run"]["lineage"]["writes"][0]["stamp"] = kept
        store.save(document)


# -- WP18 carry-over: every read of the working file holds its lock -------------------------------------------------


def test_wp18_file_lock_audit_every_read_of_the_working_file_holds_its_lock(built, client, monkeypatch):
    """HDF5 will not open a file for writing while this process holds a read handle on it (QA-STATE-05), so
    every reader of a runner-written .h5ad takes `working`'s lock first. This opens the page's every read
    route with h5py and anndata watched, and lists any open of the working file made without the lock."""
    import traceback

    import anndata
    import h5py

    from plexora.plugins.scimap.server import working

    b = built["one"]
    path = os.path.realpath(_view(client, b["nb"])["working"]["path"])
    unlocked = []

    def check(target):
        try:
            if os.path.realpath(str(target)) != path:
                return
        except TypeError:
            return
        if not working._file_lock(path)._is_owned():
            frames = [f"{os.path.basename(f.filename)}:{f.lineno} {f.name}" for f in traceback.extract_stack()[:-2]
                      if "/plexora/" in f.filename and "/tests/" not in f.filename
                      and not f.filename.endswith(("app.py", "routes.py"))]
            unlocked.append(" < ".join(reversed(frames[-4:])) or "?")

    real_init, real_read = h5py.File.__init__, anndata.read_h5ad

    def init(self, name, *args, **kwargs):
        check(name)
        real_init(self, name, *args, **kwargs)

    def read_h5ad(name, *args, **kwargs):
        check(name)
        return real_read(name, *args, **kwargs)

    # The class stays the class (anndata dispatches on it); only its opening is watched.
    monkeypatch.setattr(h5py.File, "__init__", init)
    monkeypatch.setattr(anndata, "read_h5ad", read_h5ad)
    nb, cluster = b["nb"], b["cluster"]
    gets = [f"{API}/{nb}", f"{API}/{nb}/plan", f"{API}/{nb}/column?name=kmeans_k4", f"{API}/{nb}/data",
            f"{API}/{nb}/settings", f"{API}/{nb}/regions/setup", f"{API}/{nb}/gate/setup",
            f"{API}/{nb}/objects/check", f"{API}/{nb}/dataview/structure",
            f"{API}/{nb}/dataview/column?name=kmeans_k4", f"{API}/{nb}/embedding",
            f"{API}/{nb}/cells/{cluster}/colors?column=kmeans_k4", f"{API}/{nb}/cells/{cluster}/history",
            f"{API}/{nb}/cells/{cluster}/figures/heatmap.svg?view=heatmap&opts=%7B%22order%22%3A%22name%22%7D",
            f"{API}/{nb}/embedding/coords?key=spatial", f"{API}/{nb}/embedding/coords?key=spatial&image=tonsil",
            f"{API}/{nb}/embedding/identity", f"{API}/{nb}/embedding/color?column=kmeans_k4",
            f"{API}/{nb}/embedding/color?column=CD3", f"{API}/{nb}/gate/values?marker=CD3",
            f"{API}/{nb}/gate/gmm?marker=CD3", f"{API}/{nb}/celltypes/markers", f"{API}/{nb}/runs",
            f"{API}/{nb}/export/estimate", f"{API}/{nb}/export?format=py", f"{API}/{nb}/samples",
            f"{API}/{nb}/workflow/skip-effects", f"{API}/{nb}/guide/state"]
    for tool in ("cluster", "markers", "distance", "interaction", "composition", "quality", "neighborhoods"):
        gets += [f"{API}/{nb}/cells/{b[tool]}/result", f"{API}/{nb}/cells/{b[tool]}/figures"]
    for url in gets:
        client.get(url)
    _draw(client, nb, cluster, "violin", {"markers": ["CD8"], "layer": "raw"})
    _draw(client, nb, b["quality"], "tissue", {"points": 1.3})
    client.post(f"{API}/{nb}/dataview/table", json={"rows": [0, 50]})
    client.get(f"{API}/{nb}/dataview/features")
    client.post(f"{API}/{nb}/dataview/distribution",
                json={"features": ["CD3", "CD8"], "group_by": "kmeans_k4", "layer": "raw", "rows": [0, 1, 2]})
    client.post(f"{API}/{nb}/subset/count", json={"where": {"kmeans_k4": ["0"]}})
    # A run and its summary and figures, made on the runner while watched.
    for tool in ("markers", "composition"):
        extra = _add(client, nb, tool, {"source": "kmeans_k4"})
        _run(client, nb, extra)
        client.get(f"{API}/{nb}/cells/{extra}/result")
        client.get(f"{API}/{nb}/cells/{extra}/figures")
        _remove(client, nb, extra)
    assert not sorted(set(unlocked)), sorted(set(unlocked))


# -- WP18a: the viewer route's progress on Cell types ---------------------------------------------------------------


def _status(**gated):
    return {m: {"gated": ["p1"] if ok else [], "missing": [] if ok else ["p1"], "low": None, "by": None,
                "status": None} for m, ok in gated.items()}


def test_wp18a_viewer_route_counts_gated_markers_and_sets_aside_unmatched_ones(monkeypatch):
    from plexora.plugins.scimap.server import gates, guide

    document = {"cells": [{"id": "c1", "tool": "celltypes", "params": {"matches": {"PD1": "not", "KI67": ""}}}],
                "context": {"kind": "project", "projects": ["p1"]}}
    work = {"markers": ["CD3", "CD8", "CD20", "PD1", "KI67"]}
    status = _status(CD3=True, CD8=True, CD20=False, PD1=False, KI67=False, DNA1=True)
    made = gates.progress(document, work, status)
    assert made["text"] == "2 of 3 markers gated" and not made["done"] and made["missing"] == ["CD20"]
    status["CD20"] = _status(CD20=True)["CD20"]
    assert gates.progress(document, work, status)["done"]
    # A marker gated in one project of two is not done.
    status["CD3"]["missing"] = ["p2"]
    # Two projects: the gates left to set, one per channel on each (owner 2026-12-16).
    assert gates.progress(document, work, status)["text"] == "1/4 channels need gating across 2 images"

    # The guide's `gates: {all: true}` (the viewer route's done_when) follows the same count.
    monkeypatch.setattr(gates, "marker_status", lambda doc, work=None: status)
    monkeypatch.setattr(gates, "state", lambda doc: {m: ["p1"] for m in status})
    ctx = guide._Ctx(document, work, {"roles": {}, "cells": document["cells"]})
    assert guide.evaluate({"gates": {"all": True}}, ctx)[0] is False
    status["CD3"]["missing"] = []
    ctx = guide._Ctx(document, work, {"roles": {}, "cells": document["cells"]})
    assert guide.evaluate({"gates": {"all": True}}, ctx)[0] is True
    assert guide.evaluate({"gates": {"min": 1}}, ctx)[0] is True


# -- PR-7 (the server side of the browser checks) --------------------------------------------------------------------


def test_pr_7_3_a_notebook_with_results_opens_custom_without_the_question(built, client):
    """The Guided or Custom question opens only on a notebook without results (PRINCIPLES-23): one an agent or
    a script filled opens on its results, as Custom. The browser half is acceptance_cdp.mjs (PR-7.3)."""
    b = built["one"]
    assert _view(client, b["nb"])["workflow"]["mode"] == "custom"
    fresh = _ok(client.post(API, json={"kind": "project", "ref": "tonsil", "data": "copy"}))
    assert fresh["view"]["workflow"]["mode"] is None
