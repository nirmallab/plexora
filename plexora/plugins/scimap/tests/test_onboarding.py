"""Getting a table in (the 2026-12-17 onboarding audit).

Marker names across tables (panel.py): written differently is matched, a
possible synonym is only suggested, two columns of one table are never one.
Reading a table SCIMAP Pro's reader refuses as written (another separator, a
blank column name, text among a marker's numbers) from a clean copy, said in
words. The start page's look at a folder: no cells, a file cut off, two copies
of one file. A refusal keeps the reason that follows its colon. Finding tissue
pieces never fails Prepare.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import errors, panel, pieces, table_inspect, working


# -- marker names across tables -------------------------------------------------------------------------------


def test_names_written_differently_are_matched_to_the_name_most_tables_use():
    out = panel.plan({"a": ["CD3", "Ki67", "PanCK"], "b": ["cd3", "Ki-67", "PanCK"], "c": ["CD3", "Ki67", "PanCK"]},
                     suggest=False)
    assert out["common"] == ["CD3", "Ki67", "PanCK"]
    assert out["renames"] == {"b": {"cd3": "CD3", "Ki-67": "Ki67"}}
    assert out["left_out"] == []
    assert {m["to"]: m["names"] for m in out["matched"]} == {"CD3": ["cd3"], "Ki67": ["Ki-67"]}


def test_spaces_around_a_name_are_trimmed_and_said():
    out = panel.plan({"a": ["CD8a ", "CD3"], "b": ["CD8a", "CD3"]}, suggest=False)
    assert out["common"] == ["CD8a", "CD3"]
    assert out["renames"]["a"] == {"CD8a ": "CD8a"}
    assert {"to": "CD8a", "names": ["CD8a "]} in out["matched"]


def test_two_columns_of_one_table_are_never_made_one():
    out = panel.plan({"a": ["CD3", "cd3"], "b": ["CD3"]}, suggest=False)
    assert out["renames"] == {}
    assert out["left_out"] == ["cd3"]


def test_kept_apart_names_are_not_matched():
    out = panel.plan({"a": ["CD3"], "b": ["cd3"]}, keep_apart=["cd3"], suggest=False)
    assert out["common"] == []
    assert out["matched"] == []


def test_the_persons_rename_comes_first():
    out = panel.plan({"a": ["aSMA", "CD3"], "b": ["SMA", "CD3"]}, rename={"SMA": "aSMA"}, suggest=False)
    assert out["common"] == ["aSMA", "CD3"]
    assert out["renames"] == {"b": {"SMA": "aSMA"}}


def test_a_measurement_word_is_a_suggestion_never_a_match():
    out = panel.plan({"a": ["CD68", "CD3"], "b": ["CD68_mean", "CD3"]})
    assert out["left_out"] == ["CD68", "CD68_mean"]
    [hint] = out["suggest"]
    assert hint["to"] == "CD68" and hint["names"] == ["CD68_mean"] and hint["complete"]


def test_no_suggestion_where_one_name_already_reaches_every_table():
    out = panel.plan({"a": ["CD68", "CD68_mean"], "b": ["CD68"]})
    assert out["suggest"] == []


# -- reading what the reader refuses as written -------------------------------------------------------------


def _table(path, sep=",", blank=False, text=False):
    frame = pd.DataFrame({"CellID": range(1, 7), "X_centroid": np.arange(6.0), "Y_centroid": np.arange(6.0),
                          "CD3": [1.5, 2.0, 3.0, 4.0, 5.0, 6.0]})
    if text:
        frame["CD3"] = frame["CD3"].astype(object)
        frame.loc[2, "CD3"] = "<LOD"
    if blank:
        frame.insert(0, "", range(6))
    frame.to_csv(path, sep=sep, index=False)
    return path


def test_a_plain_comma_table_is_read_as_it_is(tmp_path):
    assert not working.needs_copy(_table(tmp_path / "t.csv"))


def test_another_separator_or_a_blank_name_is_read_from_a_copy(tmp_path):
    semi = _table(tmp_path / "semi.csv", sep=";")
    assert working.needs_copy(semi)
    copied, notes = working.reader_copy(semi)
    assert list(pd.read_csv(copied).columns) == ["CellID", "X_centroid", "Y_centroid", "CD3"]
    blank = _table(tmp_path / "blank.csv", blank=True)
    assert working.needs_copy(blank)
    copied, notes = working.reader_copy(blank)
    assert pd.read_csv(copied).columns[0] == "column_1"
    assert any("no name" in n for n in notes)


def test_text_among_a_markers_numbers_is_read_as_missing_and_said(tmp_path):
    copied, notes = working.reader_copy(_table(tmp_path / "t.csv", text=True), numeric=["CD3"])
    values = pd.read_csv(copied)["CD3"]
    assert values.isna().sum() == 1 and values.dropna().tolist() == [1.5, 2.0, 4.0, 5.0, 6.0]
    assert any("CD3" in n and "<LOD" in n and "read as missing" in n for n in notes)


# -- the start page's look at a folder ----------------------------------------------------------------------


def _write(path, rows=40, cut=False):
    frame = pd.DataFrame({"CellID": range(1, rows + 1), "X_centroid": np.arange(rows, dtype=float),
                          "Y_centroid": np.arange(rows, dtype=float), "CD3": np.linspace(1, 9, rows)})
    text = frame.to_csv(index=False)
    if cut:
        text = text.rstrip("\n") + "\n41,3.0"
    path.write_text(text)
    return path


def test_a_folder_says_what_is_wrong_with_each_file(tmp_path):
    _write(tmp_path / "good.csv")
    _write(tmp_path / "copy.csv")
    _write(tmp_path / "cut.csv", rows=41, cut=True)
    (tmp_path / "empty.csv").write_text("CellID,X_centroid,Y_centroid,CD3\n")
    found = table_inspect.inspect(str(tmp_path))
    tables = {t["name"]: t for t in found["tables"]}
    assert "no cells" in tables["empty"]["error"]
    assert tables["copy"].get("duplicate_of") or tables["good"].get("duplicate_of")
    warnings = " ".join(found["plan"]["warnings"])
    assert "cut off" in warnings and "cut.csv" in warnings
    assert "holds the same cells as" in warnings


# -- refusals keep their reason ------------------------------------------------------------------------------


def test_a_line_ending_in_a_colon_keeps_the_lines_after_it():
    text = "None of the 1 feature table(s) could be read:\n  t.csv: column 'CD3' holds text\nmore"
    assert errors.first_sentence(text) == ("None of the 1 feature table(s) could be read: t.csv: column 'CD3' "
                                           "holds text more")
    assert errors.first_sentence("One line.\nAnother.") == "One line."


# -- tissue pieces are a look -------------------------------------------------------------------------------


def test_pieces_not_found_never_fail_prepare(tmp_path, monkeypatch):
    import anndata as ad

    xy = np.random.default_rng(0).uniform(0, 100, (20, 2))
    xy[3, 0] = np.nan
    obs = pd.DataFrame({"X_centroid": xy[:, 0], "Y_centroid": xy[:, 1],
                        "imageid": pd.Categorical(["a"] * 20)}, index=[str(i) for i in range(20)])
    path = tmp_path / "w.h5ad"
    ad.AnnData(X=np.zeros((20, 1), dtype=np.float32), obs=obs).write_h5ad(path)
    from plexora.plugins.scimap.server import adapter, install

    monkeypatch.setattr(install, "has_function", lambda name: True)

    def refuse(*args, **kwargs):
        raise ValueError("data must be finite, check for nan or inf values")

    monkeypatch.setattr(adapter, "execute", refuse)
    found = pieces.detect(path, "imageid", "X_centroid", "Y_centroid")["pieces_found"]
    assert "1 cells have no position" in found["skipped"]
    obs["X_centroid"] = np.nan_to_num(obs["X_centroid"])
    ad.AnnData(X=np.zeros((20, 1), dtype=np.float32), obs=obs).write_h5ad(path)
    found = pieces.detect(path, "imageid", "X_centroid", "Y_centroid")["pieces_found"]
    assert found["skipped"].startswith("Tissue pieces not checked: SCIMAP Pro could not find them")


@pytest.mark.parametrize("name", ["CD3", "cd3 ", "CD-3"])
def test_trivial_key_ignores_case_spaces_and_punctuation(name):
    assert panel.trivial_key(name) == panel.trivial_key("CD3")


def test_columns_missing_the_same_number_say_it_once(tmp_path):
    path = tmp_path / "t.csv"
    path.write_text("CellID,X_centroid,Y_centroid,CD3,CD4\n1,1,1,2,3\n2,2,2,,\n3,3,3,4,5\n")
    copied, notes = working.reader_copy(path, numeric=["CD3", "CD4"])
    assert notes == ["CD3, CD4: 1 value each empty or 'N/A', read as missing."]


def test_a_refusal_for_a_cut_off_file_says_so(tmp_path):
    path = tmp_path / "cut.csv"
    path.write_text("CellID,X_centroid,Y_centroid,CD3\n1,1,1,2\n2,2,2,3\n3,3")
    error = working.nonfinite_offer(str(path), {"markers": ["CD3"]}, original=str(path))
    assert error.message.startswith("1 cell has missing or infinite values: CD3 (1).")
    assert "cut.csv: its last row has 2 of 4 values; the file looks cut off" in error.message
    assert error.action["label"] == "Leave that cell out"


def _cells(images, ids):
    import anndata as ad

    obs = pd.DataFrame({"CellID": ids, "imageid": images}, index=[f"t_{i}" for i in ids])
    return ad.AnnData(X=np.zeros((len(ids), 1), dtype=np.float32), obs=obs)


def test_images_numbering_their_cells_from_one_get_their_own_names():
    adata = _cells(["a", "a", "b", "b"], [1, 2, 1, 2])
    assert working._unique_cells(adata, {"project": "p", "file": "t.csv"}, "CellID") is None
    assert list(adata.obs_names) == ["a_1", "a_2", "b_1", "b_2"]


def test_an_id_given_twice_in_one_image_is_numbered_and_said():
    adata = _cells(["a", "a", "a"], [1, 1, 2])
    note = working._unique_cells(adata, {"project": "p", "file": "t.csv"}, "CellID")
    assert adata.obs_names.is_unique
    assert note.startswith("t.csv: 2 cells share a cell ID")


# -- hundreds of tables, thousands of markers ----------------------------------------------------------------


def _rebuild(rows):
    """What scimapApi.js withRows does."""
    out = []
    for row in rows:
        row = dict(row)
        if "same_as" in row:
            base = rows[row["same_as"]]
            for k in ("marker_names", "columns", "metadata"):
                d = (row.get("delta") or {}).get(k)
                if d is None:
                    row[k] = base[k]
                else:
                    lst = [x for x in base[k] if x not in set(d["drop"])]
                    for i, x in d["add"]:
                        lst.insert(i, x)
                    row[k] = lst
            row.pop("delta", None)
            row.pop("same_as")
        out.append(row)
    return out


def test_the_data_view_sends_each_tables_lists_as_a_change_and_rebuilds_them_exactly():
    from plexora.plugins.scimap.server import data

    base = [f"M{i}" for i in range(1000)]
    rows = []
    for t in range(50):
        names = [n for i, n in enumerate(base) if i not in (t, t + 100)] + [f"extra_{t % 3}"]
        rows.append({"project": f"p{t}", "marker_names": names, "columns": ["CellID", *names, "X"],
                     "metadata": ["CellID", "X"]})
    rows.append({"project": "other", "marker_names": ["A"], "columns": ["A"], "metadata": []})
    sent = data.compact({"rows": rows})
    assert len(str(sent)) < len(str(rows)) / 10
    assert _rebuild(sent["rows"]) == rows


def test_a_group_save_keeps_each_tables_own_markers(monkeypatch):
    from plexora.plugins.scimap.server import data

    tables = {"a": {"markers": ["CD3", "CD4"], "metadata": ["CellID", "X"]},
              "b": {"markers": ["CD3", "CD8"], "metadata": ["CellID", "X"]}}
    monkeypatch.setattr(data.ctx, "table_of", lambda n: tables[n])
    monkeypatch.setattr(data, "columns_of", lambda info: {"columns": ["CellID", *info["markers"], "X"]})
    # The group's lists are a's, with CD4 moved to metadata.
    assert data._own_lists("b", ["CD3"], ["CellID", "X", "CD4"]) == (["CD3", "CD8"], ["CellID", "X"])
    assert data._own_lists("a", ["CD3"], ["CellID", "X", "CD4"]) == (["CD3"], ["CellID", "CD4", "X"])
