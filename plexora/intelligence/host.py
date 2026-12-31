"""What a host gives the engine.

The engine never knows where it runs. A host (the notebook, a script, the
benchmark) hands it two things, and the engine asks for nothing else:

    Journal     what has been run, and what each run read and found. The
                record reads evidence through it (`record.journal`).
    Workbench   the tools that can be run, and a way to run one as a step.
                The cycle acts through it.

The notebook's `door.Door` is the first `Journal`. Both are structural
(`typing.Protocol`): a host implements the methods, it does not subclass.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Protocol, runtime_checkable


@runtime_checkable
class Journal(Protocol):
    """Finished runs, as the record reads them.

    `log` is one row per finished run: `execution_id`, `function`,
    `arguments`, `dataset`, `label`, `inputs` (each `{key, stamp, producer}`:
    the content it read and the run that made it), `outputs`, `status`.
    A stamp is of content, so the same data read twice is the same input and
    a changed gate, label or table is a different one.
    """

    log: list
    root: Path
    artifacts: Path

    def tableFor(self, dataset: str) -> Any:
        """The table a dataset's results are in, or None while it is being written."""

    def get(self, execution_id: str) -> dict | None:
        """One row of the log."""

    def revision(self) -> Any:
        """A value that changes whenever the log does."""

    def staleRefs(self) -> Iterable[str]:
        """The runs whose result no longer matches what they read."""

    def individualsOf(self, dataset: str) -> dict:
        """`{sample: individual}`: which patient each sample is from."""


@runtime_checkable
class Workbench(Protocol):
    """The tools a host can run, each run a step a person can see, edit and undo."""

    def tools(self) -> list:
        """One record per tool: what it needs, gives, tests and is not for."""

    def check(self, tool: str, params: dict) -> list:
        """What is wrong with these settings, before anything runs. Empty when nothing is."""

    def run(self, tool: str, params: dict, *, why: str = "") -> dict:
        """Run a tool as a step. Returns `{step, run, state}`; a step already there is used, not repeated."""

    def result(self, step: str) -> dict:
        """A step's result as it is shown now: headline, table rows, warnings, what was noticed."""

    def journal(self) -> Journal:
        """The runs so far."""

    def facts(self) -> dict:
        """What the data is: modality, samples, groups, markers, design warnings."""
