"""WP37g (BIOLOGIST-R5-08, plexora-2a's recheck of WP37d/e): SCIMAP Pro's failed-parent rule needs more signal
than its control markers and cells that are no other lineage's (assignment version 11), and the "Check these" line
names at most three negative parent markers, ending "or n more".
"""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.server import install, labelbasis, lineage, notebooks

LABEL = "ct"


def _found(marks, types=(("Plasma cell", 338), ("CD8 T cell", 120))):
    return {"cells": 60000, "spatial": None, "unmeasured": [], "conflicts": None,
            "parentNegative": sum(c for _, c in types),
            "parentNegativeTypes": [{"type": n.lower(), "name": n, "label": f"{n} (likely)", "cells": c,
                                     "markers": list(marks)} for n, c in types],
            "parentNegativeMarkers": [{"marker": m, "id": "m:" + m.lower(), "channels": [m + "_ch"], "cells": 1}
                                      for m in marks],
            "noOwnMarker": []}


def test_biologist_r5_08_wp37g_parent_negative_line_ends_or_n_more_past_three_markers():
    """Five negative parent markers: the first three are named and the line says "or 2 more" (it used to drop
    them silently); no single gate is linked."""
    line = labelbasis.parent_negative_line(_found(["CD45", "CD3", "CD19", "CD11b", "PanCK"]))
    assert line["text"].startswith("Likely calls, named from their own markers although CD45, CD3, CD19 or 2 more read negative: ")
    assert "CD11b" not in line["text"] and "marker" not in line


@pytest.mark.parametrize("marks, said", [(["CD45"], "Likely calls, named from their own markers although CD45 reads negative"),
                                         (["CD45", "CD3", "CD19"], "Likely calls, named from their own markers although CD45 or CD3 or CD19 reads negative")])
def test_biologist_r5_08_wp37g_parent_negative_line_up_to_three_markers_is_unchanged(marks, said):
    line = labelbasis.parent_negative_line(_found(marks))
    assert line["text"].startswith(said) and "more read" not in line["text"]
    assert (line.get("marker") == "CD45_ch") == (len(marks) == 1)


def test_biologist_r5_08_wp37g_a_cell_types_run_from_the_wp37f_rules_is_computed_again(monkeypatch):
    """WP37g moved SCIMAP Pro's assignment to version 11 (the failed-parent guards): a Cell types run kept from
    WP37f's rules (version 10) is not put back as "Same settings"."""
    sm = pytest.importorskip("scimappro")
    if not hasattr(sm.hl.markerGraph, "engine") or int(sm.hl.markerGraph.engine()["version"]) < 11:
        pytest.skip("this SCIMAP Pro predates WP37g")
    install.engine_version.cache_clear()
    assert int(install.engine_version()) >= 11
    document = {"cells": []}
    auto = {"key": "tl.autoPhenotype", "kwargs": {"label": LABEL}}
    current = notebooks._identity(document, auto)
    monkeypatch.setattr(install, "engine_version", lambda: "10")
    kept = {"run_id": "r1", "status": "done", "identity": notebooks._identity(document, auto)}
    assert lineage.same_identity([kept], {"run_id": "r2", "identity": current}) == []
    monkeypatch.undo()
    install.engine_version.cache_clear()
