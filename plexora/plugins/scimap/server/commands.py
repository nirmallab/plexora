"""Commands and files on this computer, for the notebook's assistant.

An analysis is a step, and code of the assistant's own is a `python` step
(pystep.py): both stay on the page and can be undone. What lies around the
analysis -- downloading a table, unpacking an archive, running a program that
is not Python -- needs the computer itself. BioCognia Intelligence has those
tools (`biocognia_intelligence.computer`); this puts them in a notebook:

* the shell starts in the notebook's files folder (`pystep.files_of`), which
  is what a `python` step reads, so a file fetched here is used there;
* who is asked is theirs to say (`ComputerTools.permission`): routine work is
  not asked about, what reaches beyond it always is. One thing is added: a
  command that names the notebook's own records or data is asked about, since
  only a step changes those;
* Stop ends a command that is running, not only the turn.

Not offered on the website (there is no computer behind it), with
`BIOCOGNIA_COMPUTER=0`, or where the person switched it off for the notebook.
"""

from __future__ import annotations

import logging
import os
import re
import time
import uuid
from pathlib import Path

log = logging.getLogger(__name__)

RUN = "computer.run_command"

#: The catalog's lines (assistant.IN_SHORT says why they are short).
IN_SHORT = {
    "computer.environments": "the Pythons, conda and environments on this computer",
    "computer.run_command": "run a shell command on this computer, starting in the notebook's files folder",
    "computer.jobs": "the commands running in the background",
    "computer.command_output": "a background command's state and output",
    "computer.stop_command": "stop a background command",
    "computer.read_file": "read a text file or an image on this computer",
    "computer.list_files": "find files by name",
    "computer.search_files": "find text in files",
    "computer.write_file": "write a text file",
    "computer.edit_file": "change a text file",
}

#: In front of the definitions, which are written for a workspace.
HERE = ("The workspace is this notebook and its folder the notebook's files folder: a `python` step opens what is in it "
        "through `files`. What an answer rests on comes from a step, never from a command's output alone. Never change "
        "the notebook's data with a command.\n\n")


def available() -> bool:
    """Whether this Plexora can act on the computer it runs on."""
    from plexora import _work

    if _work.mode() == "cooperative":
        return False
    try:
        from biocognia_intelligence import computer
    except ImportError:
        return False
    return bool(computer.enabled())


def tools_for(notebook_id, conversation, *, stopped=lambda: False):
    """The tools for one conversation of `notebook_id`; None where they are not offered."""
    if not available():
        return None
    from plexora.plugins.scimap.server import store

    return _class()(store.notebook_dir(notebook_id), notebook_id=notebook_id, folder=_folder(notebook_id),
                    conversation=conversation, stopped=stopped)


def forget(notebook_id) -> None:
    """The notebook is being deleted: end what its commands left running."""
    from plexora.plugins.scimap.server import store

    root = store.notebook_dir(notebook_id)
    if not (root / "computer" / "jobs").is_dir():
        return
    try:
        from biocognia_intelligence import computer

        computer.stop_all(root)
    except Exception:  # noqa: BLE001 -- the notebook goes either way
        log.warning("a background command could not be stopped", exc_info=True)


def _folder(notebook_id):
    from biocognia_intelligence.folders import WorkspaceFolder

    from plexora.plugins.scimap.server import pystep, store

    class Files(WorkspaceFolder):
        """The notebook's files folder: always there, and not the person's to move."""

        @property
        def path(self):
            return pystep.files_of(notebook_id)

    return Files(store.notebook_dir(notebook_id))


def _class():
    from biocognia_intelligence import computer

    class NotebookComputer(computer.ComputerTools):
        def __init__(self, root, *, notebook_id, stopped, **options):
            super().__init__(root, **options)
            self.notebook_id = notebook_id
            self._stopped = stopped

        def catalog(self, policy):
            return [{**entry, "purpose": IN_SHORT.get(entry["tool"], entry["purpose"])} for entry in super().catalog(policy)]

        def definition(self, tool):
            said = super().definition(tool)
            return {**said, "description": HERE + said["description"]} if tool == RUN else said

        # -- who is asked

        def permission(self, tool, arguments):
            said = super().permission(tool, arguments)
            if said in ("read", "destructive"):
                return said
            given = dict(arguments or {})
            if tool == RUN:
                named = " ".join(str(given.get(k) or "") for k in ("command", "cwd"))
            else:
                named = str(given.get("path") or "")
            return "destructive" if self._ours(named) else said

        def _ours(self, text) -> bool:
            """Whether `text` names what only a step may change: the notebook's records, or its data."""
            from plexora.plugins.scimap.server import store

            root, files = str(self.root), str(self.workspace_folder.path)
            text = re.sub(r"~(?=/)|\$HOME\b|\$\{HOME\}", lambda _: str(Path.home()), text)
            left = text.replace(os.path.realpath(files), "").replace(files, "")
            if root in left or os.path.realpath(root) in left:
                return True
            try:
                work = (store.load(self.notebook_id).get("working") or {}).get("path")
            except Exception:  # noqa: BLE001 -- nothing prepared yet
                work = None
            return bool(work) and re.search(r"(?<![\w.-])" + re.escape(Path(work).name) + r"(?![\w-])", text) is not None

        # -- running, for as long as the turn is wanted

        def _run_command(self, command, description="", cwd=None, timeout_s=None, background=False):
            if background:
                return super()._run_command(command, description, cwd, timeout_s, True)
            command = str(command or "").strip()
            if not command:
                raise computer.Refused("invalid_input", "an empty command")
            before = self.cwd()
            where = self._directory(cwd) if cwd else before
            making = computer.creates(command, where)
            limit = computer._number(timeout_s, computer.TIMEOUT_S, 1.0, computer.MAX_TIMEOUT_S)  # noqa: SLF001
            name = f"cmd_{uuid.uuid4().hex[:10]}"
            marker, whole = self.state() / f"cwd-{name}", self.logs() / f"{name}.log"
            began, why = time.monotonic(), None
            with open(whole, "wb") as handle:  # the command holds its own copy of the file
                process = computer._spawn(command, cwd=where, stdout=handle, cwd_file=marker)  # noqa: SLF001
            while process.poll() is None and why is None:
                time.sleep(0.05)
                why = "stopped" if self._stopped() else "timed_out" if time.monotonic() - began > limit else None
            if why:
                computer._stop(process)  # noqa: SLF001
            if making:
                self._keep_made(making)
            shown, cut = computer.bounded(computer.clean(whole.read_bytes()))
            out = {"command": command, "cwd": str(where), "exit_code": process.poll(),
                   "seconds": round(time.monotonic() - began, 2), "output": shown}
            now = self._ended_in(marker)
            if now is not None and now != before:
                out["now_in"] = str(now)
            if cut:
                out["log"] = str(whole)
                out["note"] = "the output was cut; computer.read_file or computer.search_files reads the whole log"
            else:
                whole.unlink(missing_ok=True)
            if why:
                out[why] = True
                out["note"] = "the person stopped it" if why == "stopped" else (
                    f"stopped after {limit:g} s; run it again with background: true and follow it with "
                    "computer.command_output")
            return out

        def _command_output(self, job_id, wait_s=None, offset=None):
            until = time.monotonic() + computer._number(wait_s, 0.0, 0.0, computer.MAX_WAIT_S)  # noqa: SLF001
            while True:
                said = super()._command_output(job_id, 0, offset)
                if said["status"] != "running" or time.monotonic() >= until or self._stopped():
                    return said
                time.sleep(0.5)

    return NotebookComputer
