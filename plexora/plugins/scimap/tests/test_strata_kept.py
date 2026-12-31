"""The cohort check is kept with the notebook, so after a restart the word reads with it at once."""

from plexora.plugins.scimap.server import store, strata


def test_a_check_is_kept_with_the_notebook_and_read_back(monkeypatch):
    meta = {}
    monkeypatch.setattr(store, "get_meta", lambda nb, key, default=None: meta.get((nb, key), default))

    def update(nb, key, change, default=None):
        meta[(nb, key)] = change(meta.get((nb, key), default))
        return meta[(nb, key)]

    monkeypatch.setattr(store, "update_meta", update)
    key = ("nb", "c1", "r1", 12.0, "abc")
    assert strata._stored("nb", key) is strata._MISSING  # noqa: SLF001
    strata._store("nb", key, {"column": "cohort", "text": "Lower in A, higher in B."})  # noqa: SLF001
    strata._store("nb", ("nb", "c2", "r2", 13.0, "def"), None)  # noqa: SLF001
    assert strata._stored("nb", key)["column"] == "cohort"  # noqa: SLF001
    assert strata._stored("nb", ("nb", "c2", "r2", 13.0, "def")) is None    # "nothing found" is kept too  # noqa: SLF001
    for n in range(strata._MOST_KEPT + 5):  # noqa: SLF001
        strata._store("nb", ("nb", f"x{n}", "r", 0, "h"), None)  # noqa: SLF001
    assert len(meta[("nb", strata.META_KEY)]) == strata._MOST_KEPT  # noqa: SLF001
