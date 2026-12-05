"""The stability check names the clusters it doubts (owner, 2026-12-04): which a reseed does not re-find,
which sit between others, and which hold up, instead of one blanket sentence for the whole clustering."""
from __future__ import annotations

import pandas as pd

from plexora.plugins.scimap.server import headlines, reading, results

PER = pd.DataFrame({"nCells": [900, 800, 700, 600, 500, 400, 300],
                    "stability": [0.91, 0.88, 0.42, 0.55, 0.83, 0.71, 0.30],
                    "silhouette": [0.2, 0.15, 0.05, -0.1, 0.18, 0.02, 0.01],
                    "negativeShare": [0.1, 0.2, 0.3, 0.62, 0.1, 0.48, 0.3]},
                   index=["1", "2", "3", "4", "5", "6", "10"])
SUMMARY = {"seedAri": 0.44, "separation": 1.2, "nSampled": 5000}


def test_the_verdict_names_loose_between_and_held_clusters_in_natural_order():
    found = results._stability_verdict(SUMMARY, per=PER)
    assert found["loose"] == ["3", "4", "10"] and found["between"] == ["4"] and found["held"] == ["1", "2", "5"]
    assert "Clusters 3, 4 and 10 do not hold together when reseeded" in found["text"]
    assert "Cluster 4 sits between others (62% of its cells" in found["text"]
    assert "Clusters 1, 2 and 5 hold up." in found["text"]
    # In between both cut-offs: neither doubted nor said to hold.
    assert all("6" not in found[k] for k in ("loose", "between", "held"))


def test_the_hypothesis_says_which_clusters_to_check_and_which_hold():
    found = results._stability_verdict(SUMMARY, per=PER)
    said = headlines.doubt_sentence(found)
    assert said.startswith("Check clusters 3, 4 and 10 before naming them")
    assert said.endswith("Clusters 1, 2 and 5 hold up.")
    words = headlines.stability_words(found)
    assert "Cluster 4 sits between others." in words and "Clusters 3, 4 and 10 do not survive a reseed." in words
    texts = [s["text"] for s in reading.stability(found)]
    assert texts[0].startswith("Clusters 3, 4 and 10 do not hold together")
    assert any(t.startswith("Clusters 1, 2 and 5 may be real populations") for t in texts)


def test_the_blanket_sentence_stays_when_nothing_is_named_or_every_cluster_is_doubted():
    assert headlines.doubt_sentence(None) == headlines.DOUBT_ALL
    assert headlines.doubt_sentence({"verdict": "unstable", "seed_ari": 0.3}) == headlines.DOUBT_ALL
    every = results._stability_verdict(SUMMARY, per=PER.assign(stability=0.2))
    assert headlines.doubt_sentence(every) == headlines.DOUBT_ALL


def test_a_stable_clustering_with_one_loose_cluster_names_it():
    per = PER.assign(stability=0.9, negativeShare=0.1)
    per.loc["10", "stability"] = 0.4
    found = results._stability_verdict({"seedAri": 0.9, "separation": 3.1, "nSampled": 5000}, per=per)
    assert found["verdict"] == "separated"
    assert headlines.stability_words(found).endswith("Except cluster 10, which does not hold up.")


def test_neighborhoods_are_named_as_neighborhoods():
    found = results._stability_verdict(SUMMARY, groups="neighborhoods", shuffled="shuffled neighbor mixes",
                                       per=PER)
    assert "Neighborhoods 3, 4 and 10 do not hold together" in found["text"]
    assert "closer to another neighborhood" in found["text"]
    assert headlines.doubt_sentence(found).startswith("Check neighborhoods 3, 4 and 10")
