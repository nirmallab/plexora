"""A dataset's default results folder sits above its images' folders, not
inside the first image's; the first image's folder only when they share no
real ancestor."""

from pathlib import Path

import pytest

from plexora.plugins.scimap.server import context as ctx


@pytest.fixture
def tables(monkeypatch):
    """Point each project name at a table folder of the test's choosing."""
    where = {}

    def table_of(name):
        if name not in where:
            raise ctx.ContextError("no such project")
        return {"has_table": True, "folder": str(where[name])}

    monkeypatch.setattr(ctx, "table_of", table_of)
    monkeypatch.setattr(ctx, "source_folder", lambda name: None)
    return where


def results(projects):
    return Path(ctx.default_results_dir({"name": "ds", "projects": projects}))


def test_dataset_results_sit_above_the_image_folders(tmp_path, tables):
    for name in ("img1", "img2", "img3"):
        tables[name] = tmp_path / "experiment" / name / "quantification"
        tables[name].mkdir(parents=True)
    assert results(["img1", "img2", "img3"]) == tmp_path / "experiment" / ctx.RESULTS_DIRNAME


def test_images_in_one_folder_keep_that_folder(tmp_path, tables):
    tables["a"] = tables["b"] = tmp_path
    assert results(["a", "b"]) == tmp_path / ctx.RESULTS_DIRNAME


def test_single_project_keeps_its_own_folder(tmp_path, tables):
    tables["a"] = tmp_path / "img1"
    tables["a"].mkdir()
    assert results(["a"]) == tmp_path / "img1" / ctx.RESULTS_DIRNAME


@pytest.mark.parametrize("shared", ["/", "/Users", "/Volumes", "/home"])
def test_no_real_ancestor_falls_back_to_the_first_image(shared):
    assert ctx.common_folder([f"{shared.rstrip('/')}/a/x", f"{shared.rstrip('/')}/b/y"]) is None


def test_home_is_no_common_ancestor():
    home = Path.home()
    assert ctx.common_folder([home / "Downloads" / "a", home / "Documents" / "b"]) is None
    assert ctx.common_folder([home / "data" / "a", home / "data" / "b"]) == home / "data"


def test_first_image_when_folders_share_nothing(tmp_path, tables, monkeypatch):
    tables["a"] = tmp_path / "one"
    tables["b"] = tmp_path / "two"
    for p in tables.values():
        p.mkdir()
    monkeypatch.setattr(ctx, "common_folder", lambda folders: None)
    assert results(["a", "b"]) == tmp_path / "one" / ctx.RESULTS_DIRNAME


def test_unwritable_ancestor_falls_back_to_the_first_image(tmp_path, tables, monkeypatch):
    import os

    tables["a"] = tmp_path / "exp" / "one"
    tables["b"] = tmp_path / "exp" / "two"
    for p in tables.values():
        p.mkdir(parents=True)
    real = os.access
    monkeypatch.setattr(os, "access", lambda p, m: False if Path(p) == tmp_path / "exp" else real(p, m))
    assert results(["a", "b"]) == tmp_path / "exp" / "one" / ctx.RESULTS_DIRNAME
