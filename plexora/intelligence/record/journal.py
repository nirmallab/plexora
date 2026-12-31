"""The one door between a `Session` and the investigation.

Everything here reads the session -- its journal rows, the result each row
left in its dataset (`_inspect.evidenceFor`, the `_params` stamp, the CSV the
artifacts step wrote), the dataset card -- and hands the rest of the package
plain values. `_mcp` is imported lazily, inside functions, so `_inquiry` stays
importable without it.

    collect(session, row, reader)   the evidence record for one journal row,
                                    or None when it is not evidence (a plot,
                                    a failed run, bookkeeping)
    facts(session, dataset)         the dataset's vocabulary: markers,
                                    populations, columns and their levels,
                                    samples, modality, what it measures; and
                                    what a cohort's profile compares (resolution,
                                    platform, size, patient column, the panel,
                                    the question's words)
    staleRefs(session, refs)        which of `refs` the journal now says are stale
    record(session, store, row)     register a finished row: cohort, evidence,
                                    links, invalidation, reassessment, one revision;
                                    a run whose data moved while it ran (`live`) is
                                    held back (quarantined) for a person to rebase;
                                    a new valid record gets the descriptive claim of
                                    what it computed (`observe.describe`)
    importExisting(session, store)  every finished row the store has not seen
    settle(session, store, dataset) evidence brought in line with what the
                                    session says is stale now, both ways: a
                                    result that is current again counts again

A host whose steps are not a journal (Plexora's notebook) stands behind the
same door by answering three things itself, each optional: `staleRefs(refs)`
(which results are out of date and why, in `_lineage.stale`'s shape),
`describe(row)` (a run's one line in the host's own words, or None for none) and
`individualsOf(dataset)` (`{sample: patient}`). A host's script step is
evidence of its own kind (`SCRIPT`): the test table the host read from what
the run left, by code, in `row["script"]`; without one it is an observation.
"""

from __future__ import annotations

from . import cohorts, mapping, observe, planner, propagate
from . import evidence as _evidence
from ._text import digest, tokens

SKIP_NAMESPACES = ("pl.", "io.", "hl.")
SYSTEM = ("checkpoint.restore", "session.reload", "workspace.restore")
MAX_LEVELS = 40


def _registry(function):
    from .._scimappro import _registry

    try:
        return _registry.get(function)
    except KeyError:
        return None


def isObservation(row: dict) -> bool:
    """A look rather than a computation -- an image viewed, a guest product's
    result read -- that its caller labelled: descriptive evidence that it was
    seen, with nothing to read from a table."""
    return bool(row.get("observation")) and row.get("status") == "ok" and bool(row.get("label"))


#: Code the model wrote (`run_snippet`), journaled as `custom.snippet`.
CUSTOM = "custom."


def isCustom(row: dict) -> bool:
    """A snippet's row: evidence of a description only, whatever unit it names."""
    return str(row.get("function") or "").startswith(CUSTOM)


#: A host's own script step, whose result the host read by code into `row["script"]`: the table of a test (its
#: columns and rows, which hold `p`, `effect`, `group`, optional `padj`, `lo`, `hi`, `mean_group`, `mean_reference`),
#: `unit`, `n`, `per_group`, `groups` ([group, reference]), `individuals` and `declared` (the claim's own test,
#: written down before the run). Never a SCIMAP Pro function: its tier is cohort only when declared.
SCRIPT = "notebook.python"
SCRIPT_SCHEMA = {"contract": SCRIPT, "columns": {"feature": "_index", "effect": "effect", "p": "p", "q": "padj",
                                                 "group": "group", "ci": ["lo", "hi"]}}


def isScript(row: dict) -> bool:
    return row.get("function") == SCRIPT and isinstance(row.get("script"), dict) and row.get("status") == "ok"


def isEvidence(row: dict) -> bool:
    function = str(row.get("function") or "")
    if isObservation(row) or isScript(row):
        return True
    if row.get("status") != "ok" or not row.get("label") or row.get("system"):
        return False
    if function.startswith(SKIP_NAMESPACES) or function in SYSTEM:
        return False
    return isCustom(row) or _registry(function) is not None


def resultFrame(session, row):
    """A run's result table as it was when that run finished (its CSV), else
    the table's own copy while that run is still its latest producer."""
    from .._scimappro import _lineage, _results

    ref, label = row.get("execution_id"), row.get("label")
    if not label:
        return None
    import pandas as pd

    path = session.artifacts / f"{ref}-{label}.csv"
    if path.is_file():
        try:
            return pd.read_csv(path)
        except Exception:  # noqa: BLE001
            return None
    if _lineage.producerOf(session.log, row.get("dataset"), f"uns:{label}") == ref:
        try:
            found = _results._locate(session.tableFor(row["dataset"]), label)
        except Exception:  # noqa: BLE001
            return None
        if found and hasattr(found[1], "reset_index"):
            return found[1].reset_index()
    return None


def _frame(session, row):
    try:
        return resultFrame(session, row)
    except Exception:  # noqa: BLE001 -- no table, no readouts
        return None


def datasetIdentity(session, dataset: str) -> str:
    """A fingerprint of what a dataset is: its source and its cells."""
    try:
        record = session.get(dataset)
        table = session.tableFor(dataset)
        names = list(table.obsNames(rows=slice(0, 50)))
        return digest({"source": str(getattr(record, "source", "") or ""), "n": int(table.nObs),
                       "first": [str(n) for n in names]}, 8)
    except Exception:  # noqa: BLE001
        return digest({"dataset": dataset}, 8)


def facts(session, dataset: str | None) -> dict:
    """The dataset's vocabulary and design, as the investigation uses them."""
    out = {"markers": [], "populations": [], "levels": {}, "columns": [], "sample_column": None, "sample_ids": [],
           "modality": "unknown", "measurement": "unknown", "measured": [], "unit": None, "group_by": None,
           "phenotype_column": None, "dataset": dataset, "identity_fp": None, "label": dataset, "source": None,
           "results": []}
    if not dataset:
        return out
    try:
        from .._scimappro import _context
        from .._scimappro import _inspect

        table = session.tableFor(dataset)
        card = _context.cachedCard(session, dataset)
        study = _context.StudyContext.of(session).get()
    except Exception:  # noqa: BLE001 -- a closed dataset has no facts
        return out
    out["label"] = card.get("label") or dataset
    out["source"] = card.get("source")
    out["markers"] = [str(m) for m in (list(table.varNames)[:400] if hasattr(table, "varNames") else card.get(
        "markers") or [])]
    phenotypes = list((card.get("found") or {}).get("phenotype") or ())
    phenotype = study.get("phenotype_column") or (phenotypes[0] if phenotypes else None)
    sample = study.get("sample_column") or card.get("sample_column")
    group = study.get("group_by")
    columns = [c for c in dict.fromkeys([phenotype, group, sample, *phenotypes, *(_categoricals(session, table))])
               if c]
    import pandas as pd

    for column in columns[:12]:
        try:
            if not table.hasObs(column):
                continue
            levels = pd.Series(table.obsValues(column)).dropna().astype(str).unique()
        except Exception:  # noqa: BLE001
            continue
        if column == sample:
            out["sample_ids"] = sorted(levels.tolist())[:2000]
        if len(levels) <= MAX_LEVELS:
            out["levels"][column] = sorted(levels.tolist())
    out["columns"] = [str(c) for c in table.obsColumnNames()][:200]
    out["populations"] = list(out["levels"].get(phenotype) or ())
    out["phenotype_column"] = phenotype
    out["sample_column"] = sample
    out["group_by"] = group
    out["unit"] = study.get("unit_of_replication") or sample
    hint = _inspect.modality(table)
    out["modality"] = mapping.datasetModality(hint.get("hint"), spatial=bool(hint.get("spatial")),
                                              context=study.get("modality"))
    out["spatial"] = bool(hint.get("spatial"))
    out["measurement"] = mapping.measurementOf(out["modality"])
    out["measured"] = sorted(set(out["markers"]) | set(out["populations"]) | {c for c in out["columns"]})
    out["identity_fp"] = datasetIdentity(session, dataset)
    out["results"] = [k for k in (table.unsKeys() if hasattr(table, "unsKeys") else ()) if not str(k).endswith(
        ("_params", "_samples"))][:100]
    # What a cohort's profile compares beyond the vocabulary (`cohorts.profileOf`).
    out.update(_profileFacts(session, dataset, table))
    asked = study.get("research_question")
    out["question_tokens"] = tokens(asked.get("value") if isinstance(asked, dict) else asked)[:40]
    return out


#: Taken from the validated facts (`_mcp._facts`) when they can be built; None when not.
VALIDATED = ("resolution", "platform", "cells", "n_samples", "patient_column")


def _profileFacts(session, dataset, table) -> dict:
    """`VALIDATED` from the validated facts, and the whole panel as similarity compares it
    (`cohorts.featureProfile`). Kept per dataset, shape and study-context version: an analysis run does not
    change them."""
    out = {name: None for name in VALIDATED}
    try:
        from .._scimappro import _context, _facts

        key = (str(getattr(session, "root", "")), dataset, int(table.nObs), int(table.nVars),
               _context.StudyContext.of(session).version())
        if key in _PROFILES:
            return _PROFILES[key]
        validated = _facts.cached(session, dataset) or {}
    except Exception:  # noqa: BLE001 -- a profile without them compares on the rest
        return out
    out.update({name: validated.get(name) for name in VALIDATED})
    try:
        out["feature_profile"] = cohorts.featureProfile(list(table.varNames))
    except Exception:  # noqa: BLE001
        pass
    if len(_PROFILES) > 32:
        _PROFILES.clear()
    _PROFILES[key] = out
    return out


_PROFILES: dict = {}


def _categoricals(session, table) -> list:
    try:
        from .._scimappro import _planning

        return [c.get("name") if isinstance(c, dict) else c for c in _planning.candidateColumns(table)][:8]
    except Exception:  # noqa: BLE001
        return []


def vocabulary(f: dict) -> dict:
    return {"markers": f.get("markers") or [], "populations": f.get("populations") or [],
            "levels": f.get("levels") or {}, "extra": []}


def collect(session, row: dict, reader, *, factsFor=None) -> dict | None:
    """The evidence record for one finished journal row."""
    if not isEvidence(row):
        return None
    from .._scimappro import _inspect

    dataset = row.get("dataset")
    if isObservation(row):
        f = factsFor(dataset) if factsFor and dataset else {}
        identity = (f or {}).get("identity_fp") or (datasetIdentity(session, dataset) if dataset else None)
        return _evidence.fromRow(row, tier="descriptive", evidence={}, readoutRows=[], datasetIdentity=identity,
                                 family=cohorts.family(reader, dataset) if dataset else "",
                                 modality=(f or {}).get("modality") or "unknown",
                                 measurement=(f or {}).get("measurement") or "unknown")
    if isScript(row):
        return _script(session, row, reader, factsFor)
    record = _registry(row.get("function")) or {}
    evidence = {}
    stages = None
    plan = None
    sampleKeys = []
    try:
        table = session.tableFor(dataset)
        evidence = _inspect.evidenceFor(table, row["label"]) or {}
        stored = table.uns(f"{row['label']}_params") if table.hasUns(f"{row['label']}_params") else {}
        if isinstance(stored, dict):
            plan = {k: stored.get(k) for k in ("planId", "planVersion", "stepId") if stored.get(k)} or None
        # The samples a result rests on are its `_samples` rows (`_params['sampleKeys']` names the columns
        # a `_samples` key is joined from, not samples), each mapped to the individual it came from when the
        # samples nest in one: one patient's images are one patient, whatever the run's unit.
        from .._scimappro import readSamples

        found = readSamples(table, row["label"])
        if found is not None:
            sampleKeys = [str(i) for i in found[0].index][:2000]
            individuals = _individuals(session, dataset, table)
            if individuals:
                sampleKeys = sorted({individuals.get(key, individuals.get(key.rsplit("_s", 1)[0], key))
                                     for key in sampleKeys})
        ledger = table.unsAt(["scimappro", "results", row["label"]]) if hasattr(table, "unsAt") else None
        if isinstance(ledger, dict) and ledger.get("stages"):
            stages = {str(k): (v.get("fingerprint") if isinstance(v, dict) else str(v))
                      for k, v in dict(ledger["stages"]).items()}
    except Exception:  # noqa: BLE001 -- a closed dataset leaves an unrecorded result
        pass
    if row.get("plan_id") and not plan:
        plan = {"planId": row.get("plan_id"), "planVersion": row.get("plan_version"), "stepId": row.get("step")}
    f = factsFor(dataset) if factsFor else {}
    family = cohorts.family(reader, dataset) if dataset else ""
    identity = (f or {}).get("identity_fp") or datasetIdentity(session, dataset)
    frame = _frame(session, row)
    artifacts = []
    path = session.artifacts / f"{row['execution_id']}-{row['label']}.csv" if hasattr(session, "artifacts") else None
    if path is not None and path.is_file():
        artifacts.append({"kind": "table", "path": str(path)})
    if row.get("figure"):
        artifacts.append({"kind": "figure", "path": str(row["figure"])})
    # A snippet's tier is not its to choose: descriptive, whatever unit it named.
    tier = "descriptive" if isCustom(row) else record.get("evidence")
    from .._scimappro import _contracts

    schema = None if isCustom(row) else _contracts.columnsFor(row.get("function"))
    return _evidence.fromRow(row, tier=tier, evidence=evidence,
                             readoutRows=_evidence.readouts(frame, schema=schema), datasetIdentity=identity,
                             family=family,
                             sampleKeys=sampleKeys, stages=stages, plan=plan, artifacts=artifacts,
                             modality=(f or {}).get("modality") or "unknown",
                             measurement=(f or {}).get("measurement") or "unknown")


def _script(session, row, reader, factsFor) -> dict:
    """The evidence record of a script's test (`SCRIPT`). Its readouts come from the table the host read; the arms'
    means, where given, say which way it went. Undeclared, it is descriptive: linked and counted as an attempt, it
    moves no claim that needs patients."""
    import pandas as pd

    script, dataset = row["script"], row.get("dataset")
    frame = pd.DataFrame(script.get("rows") or [], columns=script.get("columns") or [])
    group, reference = (list(script.get("groups") or []) + [None, None])[:2]
    if {"mean_group", "mean_reference"} <= set(frame.columns) and group and reference:
        frame = frame.rename(columns={"mean_group": f"mean_{group}", "mean_reference": f"mean_{reference}"})
    declared = bool(script.get("declared"))
    f = factsFor(dataset) if factsFor and dataset else {}
    identity = (f or {}).get("identity_fp") or (datasetIdentity(session, dataset) if dataset else None)
    return _evidence.fromRow(row, tier="cohort" if declared else "descriptive",
                             evidence={"unitOfReplication": script.get("unit"), "nReplicates": script.get("n"),
                                       "nPerGroup": script.get("per_group"), "groups": script.get("groups"),
                                       "cohortReady": declared},
                             readoutRows=_evidence.readouts(frame, schema=SCRIPT_SCHEMA), datasetIdentity=identity,
                             family=cohorts.family(reader, dataset) if dataset else "",
                             sampleKeys=script.get("individuals") or (),
                             modality=(f or {}).get("modality") or "unknown",
                             measurement=(f or {}).get("measurement") or "unknown")


def _individuals(session, dataset, table) -> dict:
    """`{sample or section: individual}` when the dataset's samples nest in patients (or animals, donors).
    Kept per dataset, cell count and study-context version: an analysis run does not move a sample."""
    told = getattr(session, "individualsOf", None)
    if told is not None:
        return dict(told(dataset) or {})
    try:
        from .._scimappro import _context, _facts

        key = (str(getattr(session, "root", "")), dataset, int(table.nObs), _context.StudyContext.of(session).version(),
               table.hasObs("section"))
        if key in _INDIVIDUALS:
            return _INDIVIDUALS[key]
        facts = _facts.cached(session, dataset) or {}
    except Exception:  # noqa: BLE001
        return {}
    patientOf = dict(facts.get("patient_of") or {})
    if not patientOf:
        _INDIVIDUALS[key] = {}
        return {}
    if table.hasObs("section") and facts.get("sample_column"):
        try:
            import pandas as pd

            pairs = pd.DataFrame({"section": pd.Series(table.obsValues("section")).astype(str).to_numpy(),
                                  "sample": pd.Series(table.obsValues(facts["sample_column"])).astype(str)
                                  .to_numpy()}).drop_duplicates()
            for section, sample in zip(pairs["section"], pairs["sample"]):
                if sample in patientOf:
                    patientOf.setdefault(section, patientOf[sample])
        except Exception:  # noqa: BLE001
            pass
    if len(_INDIVIDUALS) > 32:
        _INDIVIDUALS.clear()
    _INDIVIDUALS[key] = patientOf
    return patientOf


_INDIVIDUALS: dict = {}


def staleRefs(session, refs) -> dict:
    from .._scimappro import _lineage

    if not refs:
        return {}
    told = getattr(session, "staleRefs", None)
    if told is not None:
        return {ref: verdict for ref, verdict in told(list(refs)).items() if verdict.get("stale")}
    return {ref: verdict for ref, verdict in _lineage.stale(session.log, list(refs)).items() if verdict.get("stale")}


def record(session, store, row: dict, *, factsFor=None, aliasesFor=None, stamp: dict | None = None,
           live: bool = False, labelsFor=None, targetsFor=None) -> dict | None:
    """Register one finished row as one revision: its dataset as a cohort,
    its evidence, what it made stale. The published revision, or None. The
    evidence is every chat's; it links to claims in the lens of the chat
    that ran it (`row["lens"]`), whichever view `store` is.

    `labelsFor(dataset)`: the proposed names of its clusters and the ones set
    aside (`{names, exclude}`), so the run's description reads in names.
    `targetsFor(row)`: claims the run was started to test (a hypothesis
    test the investigation runner drafted), linked even outside their comparison."""
    if hasattr(store, "base"):
        store = store.base.view(row.get("lens"))
    f = factsFor(row.get("dataset")) if factsFor and row.get("dataset") else None
    candidate = collect(session, row, store, factsFor=factsFor) if isEvidence(row) else None
    if candidate is not None and stamp:
        # What the record was made under (the harness version), kept with it, never rewritten.
        candidate["record"] = {**candidate["record"], **stamp}
    if live and candidate is not None and candidate["validity"] == "valid":
        moved = staleRefs(session, [row.get("execution_id")])
        if moved:
            # The data it read changed while it ran: held back until a person rebases or discards it.
            verdict = moved[row.get("execution_id")]
            candidate = {**candidate, "validity": "quarantined", "validity_detail": {
                **candidate["validity_detail"], "reasons": [f"basis_moved:{verdict.get('current_revision')}"],
                "based_on_revision": verdict.get("based_on_revision")}}
    invalidating = bool(row.get("writes")) and row.get("dataset")
    if candidate is None and not invalidating and not row.get("imported"):
        return None
    live = store.evidenceList(dataset=row.get("dataset"), validity="valid") + store.evidenceList(
        dataset=row.get("dataset"), validity="duplicate") if invalidating else []
    stale = staleRefs(session, [e["execution_ref"] for e in live if e["execution_ref"] != row.get("execution_id")])
    if candidate is None and not stale and not (f and row.get("imported")):
        return None
    summary = None
    # A description is the shared graph's, like the evidence; an incognito chat's lens keeps only its reading.
    if candidate is not None and candidate["validity"] == "valid" and not row.get("lens"):
        try:
            labels = labelsFor(row.get("dataset")) if labelsFor and row.get("dataset") else None
            told = getattr(session, "describe", None)
            summary = (told(row) or None) if told is not None else observe.summaryOf(session, row, labels=labels)
        except Exception:  # noqa: BLE001 -- the evidence stands without its sentence
            summary = None

    def work(tx):
        seeds, notes, replaced = [], [], []
        because = {"kind": "execution", "execution_ref": row.get("execution_id"), "function": row.get("function")}
        if f is not None:
            cohorts.register(tx, row["dataset"], f)
        for ref, verdict in sorted(stale.items()):
            held = tx.evidenceByRef(ref)
            if held is None or held["validity"] not in ("valid", "duplicate"):
                continue
            superseded = verdict.get("superseded_by")
            rerun = candidate is not None and superseded == row.get("execution_id") \
                and held["analysis_fp"] == candidate["analysis_fp"]
            tx.emit("evidence.superseded" if rerun else "evidence.invalidated", {
                "id": held["id"], "validity": "superseded" if rerun else "stale", "detail": {
                "reasons": [r.get("text") for r in verdict.get("reasons") or ()][:5], "superseded_by": superseded,
                "based_on_revision": verdict.get("based_on_revision"),
                "current_revision": verdict.get("current_revision"), "by": row.get("execution_id")}})
            tx.store.count("invalidations")
            seeds += [l["claim_id"] for l in tx.links(evidence=held["id"])]
            if rerun:
                replaced += observe.describedBy(tx, held["id"])
        if candidate is not None:
            force = proposalTargets(tx, row) + list((targetsFor(row) if targetsFor else None) or ())
            made = propagate.registerEvidence(tx, candidate, force=force, aliasesFor=aliasesFor)
            if made.get("existing"):
                return None
            because["evidence_id"] = candidate["id"]
            seeds += [l["claim_id"] for l in made["links"]]
            if made["duplicate_of"]:
                notes.append(f"the same analysis as {made['duplicate_of']}: counted once")
            elif not made["links"] and not summary:
                notes.append("no claim is about what this result reports; filed as evidence")
            if summary and not made["duplicate_of"]:
                described = observe.describe(tx, row, made["evidence"], summary=summary, superseded=replaced)
                if described:
                    seeds.append(described)
            _markGroups(tx, seeds, candidate)
        tx.store.maxCounter("invalidation_fanout", len(seeds))
        diff = propagate.reassess(tx, seeds, because=because)
        diff["notes"] = notes
        if candidate is not None:
            diff.setdefault("nodes", [])
        return propagate.finish(tx, diff, because)

    published, revision = store.transact(f"ev:{row.get('execution_id')}", work,
                                         actor={"kind": "system", "name": "scimappro"},
                                         basis={"journal_n": len(session.log), "dataset": row.get("dataset"),
                                                "dataset_revision": row.get("dataset_revision_after"),
                                                "workspace_revision": row.get("workspace_revision")})
    return published


def proposalTargets(reader, row: dict) -> list:
    """The claims a started proposal for this run was meant to test."""
    out = []
    arguments = row.get("arguments") or {}
    for question in reader.nodes("question"):
        for proposal in reader.proposals(question["id"], state="started"):
            item = proposal.get("proposal") or {}
            if item.get("function") != row.get("function"):
                continue
            if all(str(arguments.get(k)) == str(v) for k, v in (item.get("arguments") or {}).items()):
                out += list(item.get("targets") or ())
    return sorted(set(out))


def _markGroups(tx, seeds, candidate) -> None:
    """Remember which independence groups each affected question has seen
    (so a planner's stop can tell genuinely new evidence)."""
    for claim_id in seeds:
        for question_id in tx.questionsOf(claim_id):
            node = tx.node(question_id) or {}
            seen = list((node.get("props") or {}).get("groups_seen") or ())
            if candidate["independence_group"] not in seen and not (node.get("props") or {}).get("planner_stop"):
                tx.emit("node.updated", {"id": question_id, "fields": {"props": {
                    "groups_seen": seen + [candidate["independence_group"]]}}})


def importExisting(session, store, *, factsFor=None, aliasesFor=None) -> int:
    """Register every finished row the store has not seen (idempotent)."""
    made = 0
    for row in list(session.log):
        if row.get("status") != "ok":
            continue
        key = f"ev:{row.get('execution_id')}"
        if store.seen(f"lens:{row['lens']}:{key}" if row.get("lens") else key):
            continue
        if record(session, store, row, factsFor=factsFor, aliasesFor=aliasesFor) is not None:
            made += 1
    return made


def settle(session, store, dataset: str, *, aliasesFor=None) -> dict | None:
    """Bring `dataset`'s evidence in line with what the session says now, as
    one revision: what went out of date stops counting, and a result that is
    current again (an older version put back, a changed column restored) counts
    again. The published revision, or None when nothing moved.

    `record` marks what a new run made stale; this is for everything that is
    not a run: a step removed, a version made current, a column edited. When
    the counted one of two identical results goes, the other counts instead."""
    if hasattr(store, "base"):
        store = store.base
    held = [e for e in store.evidenceList(dataset=dataset) if e["validity"] in ("valid", "duplicate", "stale",
                                                                               "superseded")]
    now = staleRefs(session, [e["execution_ref"] for e in held])
    gone, back = [], []
    for e in held:
        verdict = now.get(e["execution_ref"])
        if verdict and e["validity"] in ("valid", "duplicate"):
            gone.append((e, verdict))
        elif verdict is None and e["validity"] in ("stale", "superseded") and \
                "discarded_by_person" not in ((e.get("validity_detail") or {}).get("reasons") or ()):
            back.append(e)
    if not gone and not back:
        return None

    def work(tx):
        seeds = []
        for e, verdict in gone:
            tx.emit("evidence.invalidated", {"id": e["id"], "validity": "stale", "detail": {
                "reasons": [r.get("text") for r in verdict.get("reasons") or ()][:5],
                "superseded_by": verdict.get("superseded_by")}})
        for e in back:
            # The same analysis run again since then still counts once.
            twin = next((o for o in tx.evidenceByFingerprint(e["analysis_fp"]) if o["id"] != e["id"]), None)
            tx.emit("evidence.revalidated", {"id": e["id"], "validity": "duplicate" if twin else "valid", "detail": {
                "reasons": ["current_again"], **({"duplicate_of": twin["execution_ref"]} if twin else {})}})
        for e, _ in gone:
            twin = next(iter(tx.evidenceByFingerprint(e["analysis_fp"], validity="duplicate")), None)
            if e["validity"] != "valid" or twin is None or tx.evidenceByFingerprint(e["analysis_fp"]):
                continue
            tx.emit("evidence.revalidated", {"id": twin["id"], "validity": "valid", "detail": {
                "reasons": ["counts_instead"], "instead_of": e["execution_ref"]}})
            twin = tx.evidence(twin["id"])
            tested = {l["claim_id"] for l in tx.links(evidence=e["id"])}
            for claim in tx.claims():
                if not tx.links(claim=claim["id"], evidence=twin["id"]):
                    link = propagate.linkTo(tx, twin, claim, aliases=aliasesFor(claim) if aliasesFor else (),
                                            force=claim["id"] in tested)
                    seeds += [link["claim_id"]] if link else []
        for e in [*(g[0] for g in gone), *back]:
            seeds += [l["claim_id"] for l in tx.links(evidence=e["id"])]
        because = {"kind": "settle", "dataset": dataset, "stale": [g[0]["execution_ref"] for g in gone],
                   "current": [e["execution_ref"] for e in back]}
        return propagate.finish(tx, propagate.reassess(tx, list(dict.fromkeys(seeds)), because=because), because)

    published, _ = store.transact(f"settle:{dataset}:{store.revision()}", work,
                                  actor={"kind": "system", "name": "scimappro"})
    return published


class Probe(planner.Probe):
    """The planner's questions about the data, answered by `_mcp._planning` on the open table."""

    def __init__(self, session, dataset):
        self.session = session
        self.dataset = dataset

    def _table(self):
        return self.session.tableFor(self.dataset) if self.dataset else None

    def prerequisites(self, function, arguments):
        from .._scimappro import _planning

        try:
            table = self._table()
            if table is None:
                return {"ok": True, "missing": [], "requiredParamsMissing": []}
            return _planning.checkPrerequisites(table, function, dict(arguments or {}))
        except Exception as problem:  # noqa: BLE001 -- an unreadable requirement blocks the candidate
            return {"ok": False, "missing": [{"key": str(problem)[:80]}], "requiredParamsMissing": []}

    def cost(self, function, arguments):
        from .._scimappro import _planning

        try:
            table = self._table()
            return _planning.estimateCost(table, function, dict(arguments or {})) if table is not None else {}
        except Exception:  # noqa: BLE001
            return {"estimatedSeconds": None}


_FACTS: dict = {}


def factsCached(session, dataset):
    """`facts`, kept per session, dataset, revision and study-context version."""
    try:
        revision = session.revision(dataset) if dataset else None
        from .._scimappro import _context

        version = _context.StudyContext.of(session).version()
    except Exception:  # noqa: BLE001
        revision, version = None, None
    key = (str(getattr(session, "root", "")), dataset, revision, version)
    found = _FACTS.get(key)
    if found is None:
        found = facts(session, dataset)
        if len(_FACTS) > 32:
            _FACTS.clear()
        _FACTS[key] = found
    return found
