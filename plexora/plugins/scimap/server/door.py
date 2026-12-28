"""The door between a notebook and its study's record: a notebook as the session SCIMAP Pro's record reads.

SCIMAP Pro's investigation reads a session through one module (`scimappro.ai._inquiry.journal`): a log of finished
runs, the table each run's result is in, and which results are out of date. `Door` answers those from a notebook, so
the record works on notebook steps unchanged. A step made by hand and one the assistant made are the same to it.

    sync(notebook_id)        offer every finished step to the record: evidence registered, hypotheses reassessed,
                             results that went out of date set aside and ones that are current again counted again
    vocabulary(notebook_id)  the data's names and design, from what Prepare and the samples table already know
    seen_before(...)         the results that were on the page at a moment: what suggested an idea cannot test it
    leave(...)               the notebook leaves a study

What is evidence:

- a step's result, as it is shown now. An earlier version of a step is not: the notebook says what its steps say, and
  a version put back counts again;
- a step that also tests its result across samples (interaction does) gives two records, the images' and the samples'
  own (`<run>.<label>`), on the same patients, so they count once;
- a summary with no SCIMAP Pro call behind it (Cell composition) is an observation: a description, never a test.

Reading is lazy, like the page's own summaries: `sync` runs when the questions, the study or the assistant ask, and
costs one look at the notebook when nothing changed. It never holds up a run: while a step writes the file, the
results in it wait for the next time.
"""

from __future__ import annotations

import logging
import threading

log = logging.getLogger("plexora.scimap.door")

#: Steps that prepare the data rather than find something.
SETUP = frozenset({"prepare", "subset", "gate", "gating", "normalize", "regions"})
MAX_LEVELS = 40
#: Seconds a read waits for a step that is writing the file.
WAIT = 2.0
_lock = threading.RLock()
#: `{(record path, notebook): what was read}`: a sync with nothing new costs one look at the notebook.
_seen: dict = {}


def dataset_of(notebook_id, data_id=None) -> str:
    return f"{notebook_id}.{data_id or 'main'}"


def ref_of(notebook_id, run_id) -> str:
    """A run's name in the record. A copied notebook keeps its runs' ids, so the notebook is part of the name."""
    return f"{notebook_id}:{run_id}"


def _stamp(shown) -> tuple:
    from plexora.plugins.scimap.server import lineage

    cells = shown["notebook"]["cells"]
    return tuple((c["id"], (lineage.shown_run(c) or {}).get("run_id"), c.get("state")) for c in cells)


class Door:
    """One notebook, as `scimappro.ai._inquiry.journal` reads a session."""

    def __init__(self, notebook_id, shown=None):
        from plexora.plugins.scimap.server import notebooks, store, study

        self.notebook_id = notebook_id
        self.shown = shown or notebooks.view(notebook_id, guide=False)
        self.document = store.load(notebook_id)
        self.root = self.artifacts = study.folder(study.of(notebook_id)) / "read"
        self._tables, self._facts, self._words, self._refused = {}, {}, None, set()
        self.log = self._rows()
        self._by_ref = {r["execution_id"]: r for r in self.log}

    # -- the log --------------------------------------------------------------------------------

    def _rows(self) -> list:
        from plexora.plugins.scimap.server import lineage

        states = {c["id"]: c for c in self.shown["notebook"]["cells"]}
        cells = [(c, lineage.shown_run(c)) for c in self.document["cells"] if c["tool"] not in SETUP]
        cells = [(c, r) for c, r in cells if r and c["id"] in states and (c.get("by") or {}).get("role") != "check"]
        writers, out = {}, []
        for cell, run in sorted(cells, key=lambda cr: cr[1].get("finished_at") or 0):
            effective, line = run.get("effective") or {}, run.get("lineage") or {}
            later = {c.get("label"): c for c in effective.get("after") or () if c.get("unit") and c.get("key")}
            apart = {name for c in later.values() for name in c.get("writes") or ()}
            wrote = {f"{w['slot']}:{w['name']}": w.get("stamp") for w in line.get("writes") or ()}
            base = {"cell_id": cell["id"], "dataset": dataset_of(self.notebook_id, cell.get("data_id")),
                    "status": "ok", "writes": True, "by": (cell.get("by") or {}).get("kind") or "person",
                    "seconds": run.get("seconds"), "warnings": [str(w)[:200] for w in run.get("warnings") or ()],
                    "started_at": run.get("started_at"), "tool": cell["tool"], "run_id": run["run_id"]}
            ref = ref_of(self.notebook_id, run["run_id"])
            reads = [{"key": key, "producer": writers.get((key, r.get("stamp"))), "stamp": r.get("stamp")}
                     for r in line.get("reads") or () for key in [f"{r['slot']}:{r['name']}"]]
            row = {**base, "n": len(out) + 1, "execution_id": ref, "function": effective.get("key"),
                   "arguments": effective.get("kwargs") or {}, "label": effective.get("label"), "inputs": reads,
                   "outputs": sorted(set(run.get("outputs") or ()) | (set(wrote) - apart))}
            if row["function"] is None:
                row.update(function=f"notebook.{cell['tool']}", observation=True, label=cell["tool"], outputs=[],
                           arguments={k: v for k, v in (run.get("params") or {}).items() if k != "confirmed"})
            out.append(row)
            for label, call in later.items():
                out.append({**base, "n": len(out) + 1, "execution_id": f"{ref}.{label}", "label": label,
                            "function": call["key"], "arguments": call.get("kwargs") or {},
                            "inputs": [{"key": f"uns:{row['label']}", "producer": ref,
                                        "stamp": wrote.get(f"uns:{row['label']}")}],
                            "outputs": sorted(call.get("writes") or ()), "of": ref})
            for key, stamp in wrote.items():
                writers[(key, stamp)] = ref
        return out

    def rows_of(self, cell_id) -> list:
        return [r for r in self.log if r["cell_id"] == cell_id]

    def staleRefs(self, refs) -> dict:  # noqa: N802 -- SCIMAP Pro's name
        """Which of these results no longer stand, and why in the notebook's own words."""
        states = {c["id"]: c for c in self.shown["notebook"]["cells"]}
        out = {}
        for ref in refs:
            row = self._by_ref.get(ref)
            if row is None:
                out[ref] = {"stale": True, "superseded_by": self._instead(ref), "reasons": [
                    {"text": "Its step was run again." if self._instead(ref) else "Its step was removed."}]}
            elif (states.get(row["cell_id"]) or {}).get("state") == "outdated":
                why = ((states[row["cell_id"]].get("stale") or {}).get("reason")) or "Something it reads has changed."
                out[ref] = {"stale": True, "reasons": [{"text": why}], "superseded_by": None}
            else:
                out[ref] = {"stale": False, "reasons": [], "superseded_by": None}
        return out

    def _instead(self, ref) -> str | None:
        """The result that took the place of an earlier version's."""
        if not hasattr(self, "_history"):
            from plexora.plugins.scimap.server import store

            self._history = {r["run_id"]: r["cell_id"] for r in store.runs(self.notebook_id)}
        run_id, _, label = ref.partition(":")[2].partition(".")
        rows = self.rows_of(self._history.get(run_id))
        return next((r["execution_id"] for r in rows if bool(r.get("of")) == bool(label)), None)

    # -- the data -------------------------------------------------------------------------------

    def tableFor(self, dataset):  # noqa: N802 -- SCIMAP Pro's name
        """The file a dataset's results are in, open to read. `close` lets go of it."""
        from scimappro._store import openTable

        from plexora.plugins.scimap.server import notebooks, working

        if dataset in self._refused:
            raise TimeoutError("A step is writing the file.")
        if dataset not in self._tables:
            data_id = dataset.partition(".")[2]
            path = notebooks.work_of(self.document, None if data_id == "main" else data_id).get("path")
            if not path:
                raise FileNotFoundError(dataset)
            held = working.reading(path, timeout=WAIT)
            try:
                held.__enter__()
            except TimeoutError:
                self._refused.add(dataset)
                raise
            try:
                self._tables[dataset] = (openTable(str(path), path="", writable=False), held)
            except BaseException:
                held.__exit__(None, None, None)
                raise
        return self._tables[dataset][0]

    def close(self) -> None:
        for table, held in self._tables.values():
            try:
                table.close()
            finally:
                held.__exit__(None, None, None)
        self._tables = {}

    def readable(self, dataset) -> bool:
        try:
            self.tableFor(dataset)
        except Exception:  # noqa: BLE001 -- being written, or gone: its results wait for the next time
            return False
        return True

    def facts(self, dataset=None) -> dict:
        dataset = dataset or dataset_of(self.notebook_id)
        if dataset not in self._facts:
            self._facts[dataset] = vocabulary(self.notebook_id, dataset.partition(".")[2], self.document)
        return self._facts[dataset]

    def individualsOf(self, dataset) -> dict:  # noqa: N802 -- SCIMAP Pro's name
        return self.facts(dataset)["patients"]

    # -- in words -------------------------------------------------------------------------------

    def describe(self, row) -> str | None:
        """A result in the page's own words (story.py). A step's per-image half says nothing the other does not."""
        from plexora.plugins.scimap.server import notebooks, store, story

        if not row.get("of") and any(r.get("of") == row["execution_id"] for r in self.log):
            return None
        if self._words is None:
            self._words = {}
            for cell_id in dict.fromkeys(r["cell_id"] for r in self.log):
                if store.get_result(self.notebook_id, self.rows_of(cell_id)[0]["run_id"]) is None:
                    try:
                        notebooks.summary(self.notebook_id, cell_id)
                    except Exception:  # noqa: BLE001 -- a result that cannot be read has no words
                        continue
            for h in story.highlights(self.notebook_id, self.shown):
                self._words.setdefault(h["cell_id"], []).append(h)
        said = self._words.get(row["cell_id"]) or []
        return "; ".join([f"{said[0]['title']}. {said[0]['detail'] or ''}".strip(), *(h["title"] for h in said[1:])]) \
            if said else None


# -- the data's names ---------------------------------------------------------------------------


def vocabulary(notebook_id, data_id="main", document=None) -> dict:
    """What a dataset holds, in the shape the record's cohorts and hypotheses read. From what the notebook already
    knows: the file is not opened."""
    from scimappro.ai._inquiry import cohorts, mapping
    from scimappro.ai._inquiry._text import digest, tokens

    from plexora.plugins.scimap.server import notebooks, store, tools

    document = document or store.load(notebook_id)
    work = notebooks.work_of(document, None if data_id == "main" else data_id)
    roles = tools.column_roles(document, work) if work.get("exists") else {}
    columns = {c["name"]: [str(v) for v in c.get("categories") or []] for c in work.get("columns") or []}
    levels = {n: v for n, v in columns.items() if 0 < len(v) <= MAX_LEVELS}
    images = [str(i) for i in work.get("images") or []]
    image = work.get("image_column")
    samples = {str(k): v or {} for k, v in tools._sample_rows(document).items()}  # noqa: SLF001
    rows = {i: samples.get(i) or {} for i in images}
    named = sorted({c for r in rows.values() for c in r if c != image and tools._UNIT_NAME.search(str(c))})  # noqa: SLF001
    patient = next((c for c in named if all(str(r.get(c) or "").strip() for r in rows.values())), None)
    for name in {c for r in rows.values() for c in r}:
        said = sorted({str(r[name]) for r in rows.values() if str(r.get(name) or "").strip()})
        if 0 < len(said) <= MAX_LEVELS:
            levels.setdefault(str(name), said)
    labels = [n for n, role in roles.items() if role == "labels" and n in levels]
    markers = [str(m) for m in work.get("markers") or []]
    context = document.get("context") or {}
    mode = str(work.get("data_mode") or "")
    modality = mapping.datasetModality("transcriptomics" if mode.startswith("st-") else "imaging",
                                       spatial=bool(work.get("x_column")))
    return {"dataset": dataset_of(notebook_id, data_id), "label": document.get("title") or context.get("name"),
            "source": work.get("path"), "markers": markers, "populations": levels.get(labels[0], []) if labels else [],
            "phenotype_column": labels[0] if labels else None, "levels": levels, "columns": sorted(columns),
            "sample_column": image, "sample_ids": images, "unit": patient or image, "patient_column": patient,
            "patients": {i: f"{r[patient]}" for i, r in rows.items()} if patient else {}, "group_by": None,
            "modality": modality, "measurement": mapping.measurementOf(modality), "results": [],
            "measured": sorted({*markers, *columns, *(v for n in labels for v in levels[n])}),
            # The same images of the same dataset, with as many cells, are the same data in any notebook.
            "identity_fp": digest({"of": context.get("id"), "images": sorted(images), "cells": work.get("n_cells"),
                                   "data": None if data_id == "main" else dataset_of(notebook_id, data_id)}, 8),
            "spatial": bool(work.get("x_column")), "resolution": "cell", "platform": None, "cells": work.get("n_cells"),
            "n_samples": len(images), "feature_profile": cohorts.featureProfile(markers), "question_tokens":
            tokens(document.get("title"))[:40]}


def seen_before(notebook_id, when) -> list:
    """The results that were there at `when`: read by whoever wrote a hypothesis then, so never its test."""
    from plexora.plugins.scimap.server import store

    out = []
    for run in store.runs(notebook_id):
        if run.get("status") == "done" and (run.get("started_at") or 0) < when:
            ref = ref_of(notebook_id, run["run_id"])
            out.append(ref)
            out += [f"{ref}.{c['label']}" for c in (run.get("effective") or {}).get("after") or ()
                    if c.get("unit") and c.get("label")]
    return out


# -- keeping the record up to date ---------------------------------------------------------------


def sync(notebook_id, shown=None):
    """The study's record, brought up to date with the notebook's steps; None where none can be kept. A step whose
    result cannot be read is left for the next time and never stops the page."""
    from plexora.plugins.scimap.server import lineage, notebooks, study

    if not study.available():
        return None
    shown = shown or notebooks.view(notebook_id, guide=False)
    if study.of(notebook_id) is None and not any(
            lineage.shown_run(c) and c["tool"] not in SETUP for c in shown["notebook"]["cells"]):
        return None
    with _lock:
        held = study.store_of(study.ensure(notebook_id))
        key, stamp = (str(held.path), notebook_id), _stamp(shown)
        if _seen.get(key) == (stamp, held.revision()):
            return held
        try:
            whole = _sync(notebook_id, held, shown)
        except Exception:  # noqa: BLE001 -- the page's own answers do not wait for the record
            log.exception("record of %s", notebook_id)
            return held
        if whole:
            _seen[key] = (stamp, held.revision())
        return held


def _sync(notebook_id, held, shown) -> bool:
    from scimappro.ai._inquiry import journal, mapping

    door = Door(notebook_id, shown)
    whole = True
    try:
        for dataset in sorted({e["dataset"] for e in held.evidenceList() if _of(e["dataset"], notebook_id)}):
            journal.settle(door, held, dataset, aliasesFor=lambda c: mapping.aliasesFor(held, c))
        for row in door.log:
            if held.evidenceByRef(row["execution_id"]) is not None or not journal.isEvidence(row) \
                    or door.staleRefs([row["execution_id"]])[row["execution_id"]]["stale"]:
                continue
            if not door.readable(row["dataset"]):
                whole = False
                continue
            journal.record(door, held, row, factsFor=door.facts, aliasesFor=lambda c: mapping.aliasesFor(held, c))
    finally:
        door.close()
    _link_tests(notebook_id, held, door)
    return whole


def _of(dataset, notebook_id) -> bool:
    return str(dataset or "").partition(".")[0] == notebook_id


def _link_tests(notebook_id, held, door) -> None:
    """Each hypothesis's own test linked to it, whatever its words matched: the step it was declared to run."""
    from scimappro.ai._inquiry import propagate

    from plexora.plugins.scimap.server import record

    wanted = []
    for h in record.read(held, notebook_id)["hypotheses"].values():
        ran, test = h.get("ran") or {}, h.get("test")
        if not test or h.get("error"):
            continue
        # A test between groups is the comparison alone: the step it compared says nothing about the groups.
        for cell_id in dict.fromkeys([ran.get("answer"), *([] if test.get("between") else [ran.get("cell")])]):
            for row in door.rows_of(cell_id):
                if (row["started_at"] or 0) >= test["declared_at"]:
                    wanted.append((h["id"], row["execution_id"]))

    def work(tx):
        seeds = []
        for claim_id, ref in wanted:
            found, claim = tx.evidenceByRef(ref), tx.claim(claim_id)
            if found is None or claim is None or found["validity"] not in ("valid", "duplicate") \
                    or tx.links(claim=claim_id, evidence=found["id"], retired=True):
                continue
            if propagate.linkTo(tx, found, claim, force=True) is not None:
                seeds.append(claim_id)
        if seeds:
            because = {"kind": "tests", "notebook": notebook_id}
            propagate.finish(tx, propagate.reassess(tx, seeds, because=because), because)

    if wanted:
        held.transact(f"tests:{notebook_id}:{held.revision()}", work, actor={"kind": "system", "name": "scimappro"})


def leave(notebook_id, study_id) -> None:
    """A notebook leaves a study: its questions go with it, its results stop counting there."""
    from plexora.plugins.scimap.server import record, study

    if not study.available():
        return
    held = study.store_of(study_id)
    mine = [e for e in held.evidenceList() if _of(e["dataset"], notebook_id) and e["validity"] in ("valid", "duplicate")]

    def work(tx):
        from scimappro.ai._inquiry import propagate

        record.write(tx, notebook_id, record.read(tx, notebook_id), record.empty())
        record.write_ideas(tx, notebook_id, {})
        seeds = []
        for e in mine:
            tx.emit("evidence.invalidated", {"id": e["id"], "validity": "stale", "detail": {
                "reasons": ["Its notebook is no longer in this study."]}})
            seeds += [link["claim_id"] for link in tx.links(evidence=e["id"])]
        because = {"kind": "left", "notebook": notebook_id}
        propagate.finish(tx, propagate.reassess(tx, list(dict.fromkeys(seeds)), because=because), because,
                         raiseConsults=False)

    held.transact(f"left:{notebook_id}:{held.revision()}", work, actor={"kind": "system", "name": "scimappro"})
    with _lock:
        _seen.pop((str(held.path), notebook_id), None)
