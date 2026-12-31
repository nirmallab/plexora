"""The exported script reproduces each verdict with SCIMAP Pro alone: it reruns the steps, reads each row again, judges
it, and fails when a word or a number differs from the record."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from plexora.intelligence.record import reproduce

sm = pytest.importorskip("scimappro")
ad = pytest.importorskip("anndata")
np = pytest.importorskip("numpy")
pd = pytest.importorskip("pandas")
from scimappro import evidence  # noqa: E402


def _data(path):
    rng = np.random.default_rng(0)
    rows = []
    for i in range(8):
        arm = "A" if i < 4 else "B"
        shares = [0.2, 0.5, 0.3] if arm == "A" else [0.45, 0.3, 0.25]
        rows += [(f"img{i}", f"pt{i}", arm, t) for t in rng.choice(["T", "Tumor", "Stroma"], size=300, p=shares)]
    obs = pd.DataFrame(rows, columns=["imageid", "patient", "arm", "phenotype"])
    obs.index = obs.index.astype(str)
    data = ad.AnnData(X=rng.random((len(obs), 2)).astype("float32"), obs=obs)
    data.var_names = ["CD3", "CK"]
    data.write_h5ad(path)
    return data


PROGRAM = '''"""A notebook, exported from Plexora."""

import anndata as ad
import scimappro as sm

adata = ad.read_h5ad(r"{path}")
adata = sm.tl.compareGroups(adata, groupBy="arm", what="proportion", values="phenotype", replicateBy="patient",
                            label="cmp", verbose=False)
'''


def _row(frame, feature):
    r = frame.loc[feature]
    return {"label": feature, "unit": "patient", "effect": float(r["effect"]), "p": float(r["pval"]),
            "q": float(r["pval_adj"]), "lo": float(r["ci_low"]), "hi": float(r["ci_high"]), "n": 8, "smallest": 4,
            "test": str(r["test"])}


def _word(row, sign, q_family, family):
    """The notebook's judgement (`questions._verdicts`), written out here so the test does not lean on the module."""
    judged = evidence.verdict.judge({"unit": row["unit"], "mode": "test"}, row["label"],
                                    "enriched" if sign > 0 else "depleted", family_size=family, q_family=q_family,
                                    cohort={"n": row["smallest"], "effect": row["effect"], "p": row["p"],
                                            "q_table": row["q"], "ci_low": row["lo"], "ci_high": row["hi"],
                                            "test": row["test"]})
    return reproduce.JUDGED.get(judged["status"], "unsettled")


def _entries(frame):
    t, tumor, stroma = _row(frame, "T"), _row(frame, "Tumor"), _row(frame, "Stroma")
    family = {"h1": t["p"], "h2": tumor["p"]}
    q = evidence.verdict.familyAdjust(family)
    w1 = _word(t, 1, q["h1"], 2)
    w2 = _word(tumor, 1, q["h2"], 2)  # expects more tumor in B: there is less
    one = {"h3": stroma["p"]}
    w3 = _word(stroma, -1, evidence.verdict.familyAdjust(one)["h3"], 1)
    rerun = lambda f: {"data": "adata", "label": "cmp", "feature": f}  # noqa: E731
    return [
        reproduce.entry(id="h1", question="q1", text="More T cells in B", row=t, sign=1, family=2, q_family=family,
                        word=w1, populations="T", rerun=rerun("T")),
        reproduce.entry(id="h2", question="q1", text="More tumor in B", row=tumor, sign=1, family=2, q_family=family,
                        word=w2, populations="Tumor", rerun=rerun("Tumor")),
        # Held back by the notebook for its design, and recorded so.
        reproduce.entry(id="h3", question="q2", text="Less stroma in B", row=stroma, sign=-1, family=1, q_family=one,
                        word="too_few" if w3 in ("supported", "against") else w3, populations="Stroma",
                        held="patients", rerun=rerun("Stroma")),
    ], (w1, w2)


def _run(tmp_path, text):
    script = tmp_path / "verdicts.py"
    script.write_text(text, encoding="utf-8")
    # The SCIMAP Pro this test imports, wherever the script runs (a relative PYTHONPATH would not follow it).
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(os.path.abspath(p) for p in sys.path if p)}
    return subprocess.run([sys.executable, str(script)], capture_output=True, text=True, cwd=tmp_path, timeout=300,
                          env=env)


@pytest.fixture
def made(tmp_path):
    path = tmp_path / "cells.h5ad"
    data = _data(path)
    data = sm.tl.compareGroups(data, groupBy="arm", what="proportion", values="phenotype", replicateBy="patient",
                               label="cmp", verbose=False)
    return path, data.uns["cmp"]


def test_the_script_reruns_each_step_and_reads_every_verdict_as_the_record_does(tmp_path, made):
    path, frame = made
    entries, (w1, w2) = _entries(frame)
    assert (w1, w2) == ("supported", "against")  # the data plants both
    ran = _run(tmp_path, reproduce.script(entries, title="Arms", program=PROGRAM.format(path=path),
                                          left_out=[("More B cells in B", "untested")]))
    assert ran.returncode == 0, ran.stdout + ran.stderr
    lines = [line.split("\t") for line in ran.stdout.splitlines() if "\t" in line]
    assert [(i, w, how) for i, w, how, _ in lines] == [("h1", "supported", "recomputed"), ("h2", "against", "recomputed"),
                                                       ("h3", entries[2]["word"], "recomputed")]
    assert "all 3 verdicts reproduced" in ran.stdout


def test_without_the_steps_each_verdict_is_judged_from_the_numbers_as_read(tmp_path, made):
    _, frame = made
    entries, _ = _entries(frame)
    ran = _run(tmp_path, reproduce.script(entries, title="Arms"))
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert [line.split("\t")[2] for line in ran.stdout.splitlines() if "\t" in line] == ["as read"] * 3


def test_a_word_or_a_number_that_differs_from_the_record_fails_the_script(tmp_path, made):
    path, frame = made
    entries, _ = _entries(frame)
    entries[0]["word"] = "against"
    entries[1]["row"]["effect"] += 0.5
    ran = _run(tmp_path, reproduce.script(entries, title="Arms", program=PROGRAM.format(path=path)))
    assert ran.returncode == 1
    out = ran.stdout
    assert "the record says against" in out and "recomputed, differs" in out and "1 of 3 verdicts reproduced" in out


def test_the_script_names_what_it_cannot_reproduce_and_imports_only_scimappro():
    text = reproduce.script([], title="Empty", left_out=[("An idea", "untested")])
    assert "An idea (untested)" in text
    compile(text, "verdicts.py", "exec")
    assert "plexora" not in text.split('"""', 2)[2]
