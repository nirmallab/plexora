"""The folder commands work in: chosen once, shown and moved, and deleted part by
part -- results kept unless ticked, system files ticked."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from plexora.intelligence import folders


def test_a_folder_is_named_after_its_workspace_and_made_at_once(tmp_path):
    base = tmp_path / "Biocognia"
    first = folders.WorkspaceFolder(tmp_path / "a")
    made = first.define("Tumour / immune niches!", base=base)
    assert made == base / "Tumour-immune-niches" and (made / "results").is_dir() and (made / "system").is_dir()
    assert first.define("Another title", base=base) == made          # chosen once
    second = folders.WorkspaceFolder(tmp_path / "b")
    assert second.define("Tumour / immune niches!", base=base) == base / "Tumour-immune-niches-2"
    third = folders.WorkspaceFolder(tmp_path / "20261101-120000")
    assert third.define("", base=base) == base / "20261101-120000"
    assert folders.WorkspaceFolder(tmp_path / "a").path == made      # the record is in the workspace's directory


def test_the_person_chooses_where_new_workspaces_folders_go(tmp_path):
    assert folders.default_root({}) == Path(folders.DEFAULT_ROOT).expanduser()
    assert folders.default_root({"results_root": str(tmp_path / "mine")}) == tmp_path / "mine"
    entry = folders.preference_entry()
    assert entry["type"] == "folder" and entry["default"] == str(Path(folders.DEFAULT_ROOT).expanduser())


def test_a_folder_moves_where_the_person_says_and_its_listeners_hear(tmp_path):
    folder = folders.WorkspaceFolder(tmp_path / "ws")
    folder.define("t", base=tmp_path / "Biocognia")
    heard = []
    folder.listen(lambda found: heard.append(found.path), key="home")
    folder.listen(lambda found: heard.append(("again", found.path)), key="home")
    chosen = tmp_path / "project" / "analysis"
    assert folder.move(str(chosen)) == chosen.resolve()
    assert heard == [("again", chosen.resolve())] and (chosen / "results").is_dir()
    described = folder.describe(base=tmp_path / "Biocognia")
    assert described["path"] == str(chosen.resolve()) and described["root"] == str(tmp_path / "Biocognia")
    assert [part["id"] for part in described["parts"]] == ["results", "system"] and described["note"] is None
    for refused in ("relative/path", "", str(Path.home()), "/etc/biocognia"):
        with pytest.raises(ValueError):
            folder.move(refused)
    synced = folders.WorkspaceFolder(tmp_path / "ws2")
    synced.define("t", base=tmp_path / "Dropbox")
    assert "syncs to the cloud" in synced.describe()["note"]


def _venv(path):
    path.mkdir(parents=True)
    (path / "pyvenv.cfg").write_text("home = /usr/bin\n")
    return path


def test_the_environments_the_work_made_go_with_its_system_files(tmp_path):
    folder = folders.WorkspaceFolder(tmp_path / "ws")
    path = folder.define("t", base=tmp_path / "Biocognia")
    made = _venv(tmp_path / "virtualenvs" / "t-scanpy")
    (made / "lib.py").write_bytes(b"x" * 100)
    conda = tmp_path / "miniforge3"
    (conda / "conda-meta").mkdir(parents=True)
    (conda / "condabin").mkdir()
    gone = tmp_path / "virtualenvs" / "removed-since"
    for env, kind in ((made, "venv"), (conda, "conda"), (gone, "venv")):
        folder.track(env, kind)
    assert [env["name"] for env in folder.environments()] == ["t-scanpy", "miniforge3"]   # gone is not listed
    system = next(part for part in folder.also() if part["id"] == "system")
    assert system["bytes"] == 116 and "t-scanpy (venv)" in system["what"]
    assert system["environments"] == [str(made), str(conda)]
    # A base installation is never deleted, whatever the record says.
    assert folders.remove(path, ["results"], folder.environments()) == [str(path / "results")]
    assert made.exists()
    assert folders.remove(path, ["system"], folder.environments()) == [str(made), str(path / "system"), str(path)]
    assert not made.exists() and (conda / "conda-meta").is_dir()


def test_deleting_takes_only_the_parts_chosen(tmp_path):
    folder = folders.WorkspaceFolder(tmp_path / "ws")
    path = folder.define("t", base=tmp_path / "Biocognia")
    (path / "results" / "fig.png").write_bytes(b"x" * 10)
    env = path / "system" / "envs" / "v"
    env.mkdir(parents=True)
    (env / "locked").write_text("y")
    os.chmod(env / "locked", 0o400)
    also = {part["id"]: part for part in folder.also()}
    assert also["results"]["bytes"] == 10 and also["results"]["default"] is False
    assert also["system"]["bytes"] == 1 and also["system"]["default"] is True and also["system"]["more"] is False
    with pytest.raises(ValueError):
        folders.remove(path, ["system", "everything"])
    assert folders.remove(path, ["system"]) == [str(path / "system")]
    assert (path / "results" / "fig.png").exists() and not (path / "system").exists()
    assert folders.remove(path, ["results"]) == [str(path / "results"), str(path)]
    assert not path.exists()
