"""Commands on this computer from a notebook's assistant (server/commands.py): what they are given, who is asked, that a
file they fetch is what a script reads, and that Stop and the switch hold."""

from __future__ import annotations

import json
import threading
import time

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")
pytest.importorskip("plexora.intelligence.computer")

from plexora.plugins.scimap.server import agentsteps, assistant, commands, notebooks, pystep, store  # noqa: E402
from plexora.plugins.scimap.tests import demo_assistant  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import kinds, made, world  # noqa: E402,F401

pytestmark = pytest.mark.skipif(__import__("os").name == "nt", reason="the commands here are a POSIX shell's")
RUN = commands.RUN


@pytest.fixture
def backend(world):
    chat = assistant.service(world.id)
    cid = chat.start(chat.policy(), title="commands")["conversation_id"]
    return assistant._backend_class()(chat, cid, chat.session)  # noqa: SLF001


@pytest.fixture
def theirs(tmp_path, monkeypatch):
    """A folder of the person's: pytest's own lie in the temporary folder, where deleting is routine."""
    from plexora.intelligence import computer

    monkeypatch.setattr(computer, "_temp_dirs", lambda: ())
    return tmp_path


def _call(backend, tool, **arguments):
    said = backend.invoke(tool, arguments, policy=backend.chat.policy())
    return said["result"] if said.get("ok") else said["error"]


def test_the_catalog_has_them_each_in_a_short_line(world, backend):
    from spatialagents.tools import one_line

    there = {e["tool"]: e["purpose"] for e in backend.catalog(backend.chat.policy()) if e["tool"].startswith("computer.")}
    assert there == commands.IN_SHORT and all(one_line(w) == w for w in there.values())
    assert "through `files`" in backend.definition(RUN)["description"]


def test_a_file_a_command_makes_is_what_a_script_reads(world, backend):
    said = _call(backend, RUN, command="mkdir -p in && printf 'patient,age\\nP1,61\\nP2,48\\n' > in/ages.csv && cd in")
    assert said["exit_code"] == 0 and said["now_in"].endswith("files/in")
    # The next command starts where that one ended.
    assert "ages.csv" in _call(backend, RUN, command="ls")["output"]
    made = agentsteps.analyze(world.id, "python", {"code": (
        'ages = pd.read_csv(files / "in" / "ages.csv")\nnumbers = {"Ages": ages}')}, confirm=True)
    assert made["status"] == "done" and "61" in json.dumps(made), made


def test_routine_work_is_not_asked_about_and_what_reaches_further_is(world, backend, theirs):
    files, work = pystep.files_of(world.id), notebooks.work_of(store.load(world.id))["path"]
    assert backend.permission(RUN, {"command": "ls -la"}) == "read"
    assert backend.permission(RUN, {"command": "curl -L https://example.org/a.csv -o a.csv"}) == "reversible_write"
    assert backend.permission(RUN, {"command": f"python make.py {files}/a.csv"}) == "reversible_write"
    for command in (f"rm -rf {theirs}", "sudo ls", f"python change.py {work}", f"cp a.csv {store.notebook_dir(world.id)}/b",
                    f"python -c \"open('../../{work.rsplit('/', 1)[-1]}', 'w')\""):
        assert backend.permission(RUN, {"command": command}) == "destructive", command
    for path, expected in ((files / "notes.txt", "reversible_write"), (work, "destructive")):
        assert backend.permission("computer.write_file", {"path": str(path), "content": "x"}) == expected
    # Not asked, not run: a call that needs a yes is refused without one.
    keep = theirs / "keep.txt"
    keep.write_text("mine")
    assert _call(backend, RUN, command=f"rm {keep}")["code"] == "permission_required" and keep.exists()
    assert backend.asking(RUN, {"command": "x", "description": "Delete the old export"}) == "Delete the old export"


def test_stop_ends_a_command_and_time_does_too(world, backend):
    answer = {}
    began = time.monotonic()
    worker = threading.Thread(target=lambda: answer.update(_call(backend, RUN, command="echo started; sleep 60")))
    worker.start()
    time.sleep(0.6)
    backend.chat.store.set_control(backend.cid, stopped=True)
    worker.join(15)
    assert answer["stopped"] and "started" in answer["output"] and time.monotonic() - began < 15
    backend.chat.store.set_control(backend.cid, stopped=False)
    late = _call(backend, RUN, command="sleep 30", timeout_s=1)
    assert late["timed_out"] and late["seconds"] < 10


def test_a_long_output_is_cut_and_kept_whole(world, backend):
    said = _call(backend, RUN, command="seq 1 30000")
    assert "note" in said and len(said["output"]) < 40_000
    assert "29999" in _call(backend, "computer.search_files", path=said["log"], pattern="^29999$")["matches"][0]


def test_a_background_command_is_ended_with_the_notebook(world, backend):
    job = _call(backend, RUN, command="sleep 120", background=True)
    assert _call(backend, "computer.command_output", job_id=job["job_id"], wait_s=1)["status"] == "running"
    commands.forget(world.id)
    assert _call(backend, "computer.command_output", job_id=job["job_id"])["status"] != "running"


def test_it_can_be_switched_off_and_is_not_on_the_website(world, backend, monkeypatch):
    def has():
        return any(e["tool"] == RUN for e in backend.catalog(backend.chat.policy()))

    state = world.get("/assistant").json
    assert has() and state["can_command"] and state["settings"]["commands"] is True
    assert world.client.patch(world.base + "/assistant", json={"commands": False}).json["settings"]["commands"] is False
    assert not has()
    world.client.patch(world.base + "/assistant", json={"commands": True})
    assert has()
    monkeypatch.setenv("BIOCOGNIA_COMPUTER", "0")
    assert not commands.available()
    monkeypatch.delenv("BIOCOGNIA_COMPUTER")
    from plexora import _work

    monkeypatch.setattr(_work, "mode", lambda: "cooperative")
    assert not commands.available()


def test_a_risky_command_waits_for_the_person_even_when_it_works_by_itself(world, theirs):
    gone = theirs / "old"
    gone.mkdir()

    def script(body, turns):
        if turns == 0:
            return demo_assistant.call("", (RUN, {"command": f"rm -r {gone}", "description": "Delete the old folder"}))
        return "It is gone."

    demo_assistant.SCRIPTS.insert(0, (r"delete the old folder", script))
    try:
        world.client.patch(world.base + "/assistant", json={"mode": "auto"})
        cid = world.ask("Please delete the old folder")
        said = world.settled(cid)
        asked = next(e for e in said["events"] if e["event"] == "approval_requested")
        assert asked["tool"] == RUN and asked["purpose"] == "Delete the old folder" and gone.exists()
        world.post("/assistant/approve", conversation=cid, approval=asked["approval_id"], decision="approve")
        until = time.monotonic() + 30
        while "turn_finished" not in kinds(world.events(cid)) and time.monotonic() < until:
            time.sleep(0.05)
        assert not gone.exists()
    finally:
        demo_assistant.SCRIPTS.pop(0)


def test_a_broken_install_of_the_computer_tools_is_said_not_hidden(monkeypatch):
    """They are Plexora's own: one that cannot be imported is a fault, not "this computer has none"."""
    import sys

    from plexora import intelligence

    monkeypatch.delattr(intelligence, "computer", raising=False)
    monkeypatch.setitem(sys.modules, "plexora.intelligence.computer", None)
    with pytest.raises(ImportError):
        commands.available()
