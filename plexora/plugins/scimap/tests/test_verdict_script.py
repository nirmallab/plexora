"""The notebook's verdicts download as a script that reproduces them with SCIMAP Pro alone (server/reproduce.py)."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

pytest.importorskip("scimappro")

import plexora  # noqa: E402
from plexora.plugins.scimap.server import agentsteps, asked, export, questions, reproduce  # noqa: E402
from plexora.plugins.scimap.tests import demo_cohort  # noqa: E402
from tests.helpers import use_data_root  # noqa: E402


def _planted(path, **kw):
    import anndata as ad

    demo_cohort_write(path, **kw)
    table = ad.read_h5ad(path)
    n = table.obs["patient"].astype(str).str[1:].astype(int)
    table.obs["group"] = (n % 2 == 1).map({True: "g2", False: "g1"}).astype("category")
    # One column for the split: two that split the samples alike hold the word at Weak (designcheck).
    table.obs = table.obs.drop(columns=[c for c in ("arm",) if c in table.obs.columns])
    table.write_h5ad(path)
    return path


demo_cohort_write = demo_cohort.write


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    root = tmp_path_factory.mktemp("verdicts")
    with pytest.MonkeyPatch.context() as patch:
        use_data_root(patch, root)
        patch.setenv("PLEXORA_TELEMETRY", "off")
        patch.setattr(demo_cohort, "write", _planted)
        with plexora.app.app_context():
            yield demo_cohort.notebook(root, cells=400), root


@pytest.fixture
def notebook(made, monkeypatch):
    use_data_root(monkeypatch, made[1])
    with plexora.app.app_context():
        nid = made[0]
        if not questions.load(nid)["hypotheses"]:
            by = {"kind": "assistant"}
            held = asked.Expected(nid, by, tool="composition", params=None, between={"by": "group"},
                                  question="Are macrophages fewer in group two?",
                                  hypotheses=[{"text": "Macrophages are fewer in group two", "row": ["Macrophage"],
                                               "expect": "less", "group": "g2"}])
            out = agentsteps.analyze(nid, "composition", {}, between={"by": "group"}, confirm=True, by=by,
                                     on_step=held.heard())
            held.ended(out)
            questions.record(nid, "question", text="Is there anything else?", by={"kind": "person"})
        yield nid


def test_each_judged_hypothesis_is_an_entry_with_the_word_the_page_reads(notebook):
    entries, left = reproduce.verdicts(notebook)
    shown = {h["id"]: h for q in questions.ledger(notebook)["questions"] for h in q["hypotheses"]}
    assert len(entries) == 1
    one = entries[0]
    assert one["word"] == shown[one["id"]]["status"] == "supported"
    assert one["expect"] == "depleted" and one["row"]["label"] and one["rerun"]["label"]
    name, mimetype, payload = export.build(notebook, "verdicts.json")
    assert name.endswith("-verdicts.json") and mimetype == "application/json"
    assert json.loads(payload)["verdicts"] == json.loads(json.dumps(entries, default=str))


def _run(script, cwd, **env):
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(os.path.abspath(p) for p in sys.path if p), **env}
    return subprocess.run([sys.executable, str(script)], capture_output=True, text=True, cwd=cwd, env=env, timeout=600)


def test_the_script_reruns_the_steps_on_the_data_and_reads_each_verdict_as_the_page_does(notebook, made, tmp_path):
    import shutil

    name, mimetype, payload = export.build(notebook, "verdicts")
    assert name.endswith("-verdicts.py") and mimetype == "text/x-python"
    (tmp_path / "data").mkdir()
    shutil.copy(made[1] / "cohort.h5ad", tmp_path / "data" / "demo.h5ad")  # the file the notebook was made from
    script = tmp_path / name
    script.write_text(payload, encoding="utf-8")
    ran = _run(script, tmp_path, SCIMAP_EXPORT_ROOT=str(tmp_path))
    assert ran.returncode == 0, ran.stdout[-2000:] + ran.stderr[-2000:]
    entries, _left = reproduce.verdicts(notebook)
    line = next(line for line in ran.stdout.splitlines() if line.startswith(entries[0]["id"] + "\t"))
    assert line.split("\t")[:3] == [entries[0]["id"], "supported", "recomputed"]
    assert "all 1 verdicts reproduced" in ran.stdout and "Is there anything else" not in ran.stdout


def test_without_the_steps_the_judgement_is_checked_from_the_numbers_as_read(notebook, tmp_path):
    from plexora.intelligence.record import reproduce as engine

    entries, _left = reproduce.verdicts(notebook)
    script = tmp_path / "v.py"
    script.write_text(engine.script(entries, title="t"), encoding="utf-8")
    ran = _run(script, tmp_path)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert ran.stdout.splitlines()[0].split("\t")[:3] == [entries[0]["id"], "supported", "as read"]


def test_a_hypothesis_of_no_difference_reads_against_in_the_script_as_on_the_page(notebook, tmp_path):
    """The same row, supposed to show no difference: the difference that passes is against it, in the script too."""
    from plexora.intelligence.record import reproduce as engine

    entries, _left = reproduce.verdicts(notebook)
    script = tmp_path / "v.py"
    script.write_text(engine.script([{**entries[0], "same": True, "held": None, "word": "against"}], title="t"), encoding="utf-8")
    ran = _run(script, tmp_path)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert ran.stdout.splitlines()[0].split("\t")[:3] == [entries[0]["id"], "against", "as read"]
