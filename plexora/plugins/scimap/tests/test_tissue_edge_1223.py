"""Check quality's Tissue edge finding says the rule the installed SCIMAP Pro used."""

from plexora.plugins.scimap.server import qcfindings


def _edge(**position):
    eff = {"label": "quality", "checks": {"position": {"metrics": "quality_qc", **position}}}
    return next(f for f in qcfindings.findings(eff, {"image_column": "imageid"}) if f["id"] == "edge")


def test_the_rule_is_the_one_the_run_used():
    assert "outline" in _edge(edge_rule="outline")["rule"]
    assert "2%" in _edge(edge_rule="hull")["rule"]
    assert "2%" in _edge()["rule"]  # a run made before the rule was kept


def test_the_edge_is_kept_unless_the_image_or_the_step_says_otherwise():
    found = _edge(edge_rule="outline")
    assert found["suggest"] == "keep" and "bright" in found["suggest_why"] and "bright" in found["cause"]
    assert _edge(edge_rule="outline", edge=True)["suggest"] == "exclude"
