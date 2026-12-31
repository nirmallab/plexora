"""A small investigation over the example cohort, for the `test_ai_inquiry_*` files.

`Rig(tmp_path, adata)` opens a session on a 16-image, 8-patient cohort
(responders P01-P03), an investigation store beside it, and runs functions
the way a workspace does: the journal row, the artifacts, then
`journal.record`. Nothing here calls a model.
"""

from __future__ import annotations

import numpy as np

from scimappro.catalog import artifacts
from scimappro.catalog import execution as _execution
from scimappro.catalog import session as _session

from plexora.intelligence.record import actions, journal, mapping, propagate, views
from plexora.intelligence.record.store import InquiryStore

Session = _session.Session


def cohortTable(adata):
    adata = adata.copy()
    index = np.arange(adata.n_obs)
    patient = np.array([f"P{(i % 16) // 2 + 1:02d}" for i in index])
    adata.obs["imageid"] = [f"{p}_{'pre' if i % 2 else 'post'}" for p, i in zip(patient, index)]
    adata.obs["patient"] = patient
    adata.obs["response"] = np.where(np.isin(patient, ["P01", "P02", "P03"]), "R", "NR")
    return adata


class Rig:
    def __init__(self, tmp_path, adata, *, name="cohort.h5ad", table=cohortTable):
        path = tmp_path / name
        table(adata).write_h5ad(path)
        self.session = Session(root=tmp_path / "session")
        self.record = self.session.open(str(path))
        self.dataset = self.record.id
        self.store = InquiryStore.of(self.session)
        self.store.transact("mappings:seed", mapping.sync)
        self.published = []

    def facts(self, dataset=None):
        return journal.factsCached(self.session, dataset or self.dataset)

    def shared(self, dataset=None):
        f = self.facts(dataset)
        return {"vocabulary": journal.vocabulary(f), "context": {"group_by": "response",
                                                                 "unit_of_replication": "imageid"},
                "modality": f["modality"]}

    def aliases(self, claim):
        return mapping.aliasesFor(self.store, claim)

    def ask(self, text, choice=None, *, hypotheses=None, by="user", dataset=None, target=None):
        intake = actions.ask(self.store, text, by=by, dataset=dataset or self.dataset, **self.shared(dataset))
        choice = choice or (intake["decision"] if intake["decision"] in actions.CHOICES else "create")
        done = actions.confirm(self.store, intake["intake_id"], choice, target=target or intake.get("target"),
                               hypotheses=hypotheses, by=by, aliasesFor=self.aliases, **self.shared(dataset))
        return {**done, "intake": intake}

    def claim(self, text, *, question=None, fields=None, kind="claim", by="user", dataset=None):
        def work(tx):
            made = actions.addClaim(tx, text, by=by, fields=fields, kind=kind, dataset=dataset or self.dataset,
                                    **self.shared(dataset))
            if question:
                actions._edge(tx, question, made["id"], "motivates")
            actions.linkExisting(tx, made, aliasesFor=self.aliases)
            diff = propagate.reassess(tx, [made["id"]])
            propagate.finish(tx, diff)
            return made["id"]
        made, _ = self.store.transact(f"claim:{text}:{question}:{kind}", work)
        return made

    def question(self, text):
        def work(tx):
            return actions.addQuestion(tx, text, by="user")
        made, _ = self.store.transact(f"q:{text}", work)
        return made

    def run(self, key, dataset=None, **arguments):
        result = _execution.execute(self.session, key, dataset or self.dataset, arguments)
        assert result.get("status") == "ok", result
        row = self.session.entry(result["execution_ref"])
        artifacts.fromExecution(self.session, row, result)
        published = journal.record(self.session, self.store, row, factsFor=lambda d: journal.factsCached(
            self.session, d), aliasesFor=self.aliases)
        self.published.append(published)
        return row["execution_id"]

    def status(self, claim_id):
        claim = self.store.claim(claim_id)
        found = self.store.assessment(claim_id, claim["scope_fp"])
        return found["status"] if found else "untested"

    def reasons(self, claim_id):
        claim = self.store.claim(claim_id)
        return (self.store.assessment(claim_id, claim["scope_fp"]) or {}).get("reasons") or []

    def state(self, question_id):
        return views.ledgerRow(self.store, question_id)["state"]

    def close(self):
        self.store.close()


def fake(rig, rows, *, function="tl.compareGroups", label="cmp", unit="imageid", n=16, perArm=(10, 6),
         samples=None, arguments=None, dataset=None, inputs=None, means=None):
    """A finished row whose result is `rows` (`(feature, effect, q)`), as if
    `function` had run: its CSV, its `_params` stamp, then `journal.record`."""
    import pandas as pd

    dataset = dataset or rig.dataset
    table = rig.session.tableFor(dataset, writable=True)
    params = {"unitOfReplication": unit, "nReplicates": n, "sampleBy": unit or "imageid"}
    if perArm is not None:
        params["nPerGroup"] = list(perArm)
    table.writeUns(f"{label}_params", params)
    if samples is not None:
        # The samples a result rests on are its `_samples` rows, as every cohort function writes them.
        from scimappro._samples import writeSamples

        writeSamples(table, label, pd.DataFrame({r[0]: [r[1]] * len(samples) for r in rows},
                                                index=[str(x) for x in samples]), unit or "imageid")
    entry = rig.session.record({"function": function, "dataset": dataset, "status": "ok", "label": label,
                                "outputs": [f"uns:{label}", f"uns:{label}_params"],
                                "inputs": inputs if inputs is not None else [{"key": "obs:response", "producer": None}],
                                "arguments": {"groupBy": "response", "replicateBy": unit, "label": label,
                                              **(arguments or {})}})
    frame = {"feature": [r[0] for r in rows], "effect": [r[1] for r in rows], "pval_adj": [r[2] for r in rows]}
    if len(rows[0]) > 3:
        frame["ci_low"] = [r[3] for r in rows]
        frame["ci_high"] = [r[4] for r in rows]
    for level, values in (means or {}).items():
        frame[f"mean_{level}"] = values
    pd.DataFrame(frame).to_csv(rig.session.artifactPath(label, ".csv", ref=entry["execution_id"]), index=False)
    published = journal.record(rig.session, rig.store, entry, factsFor=lambda d: journal.factsCached(rig.session, d),
                               aliasesFor=rig.aliases)
    rig.published.append(published)
    return entry["execution_id"]


RNA_SYMBOLS = ("CD274", "CD68", "CD163", "ITGAX", "PDCD1", "CD8A", "FOXP3", "ISG15", "IFIT1", "MX1", "STAT1",
               "HLA-DRA", "IL10", "MRC1")


def rnaTable(*, donors, nCells=600, nGenes=2100, seed=0, response=None):
    """A small single-cell RNA cohort: sparse counts, forced marker symbols,
    `donor`, `response` and `cellType`, and no coordinates."""
    import anndata as ad
    import pandas as pd
    import scipy.sparse as sp

    rng = np.random.default_rng(seed)
    genes = list(RNA_SYMBOLS) + [f"GENE{i:04d}" for i in range(nGenes - len(RNA_SYMBOLS))]
    counts = sp.random(nCells, nGenes, density=0.05, format="csr", random_state=seed,
                       data_rvs=lambda n: rng.poisson(3, n) + 1).astype("float32")
    donor = np.array([donors[i % len(donors)] for i in range(nCells)])
    responders = set(response or donors[: max(1, len(donors) // 3)])
    obs = pd.DataFrame({"donor": donor, "response": np.where(np.isin(donor, list(responders)), "R", "NR"),
                        "cellType": rng.choice(["Myeloid", "T cell", "Tumour"], nCells)},
                       index=[f"cell{i}" for i in range(nCells)])
    return ad.AnnData(X=counts, obs=obs, var=pd.DataFrame(index=genes))


def openRna(rig, tmp_path, *, name, donors, seed=0):
    path = tmp_path / f"{name}.h5ad"
    rnaTable(donors=donors, seed=seed).write_h5ad(path)
    dataset = rig.session.open(str(path)).id
    from plexora.intelligence.record import cohorts

    f = rig.facts(dataset)
    rig.store.transact(f"cohort:{dataset}", lambda tx: cohorts.register(tx, dataset, f))
    for other in list(rig.session.datasets):
        if other != dataset and rig.store.cohort(other) is None:
            g = rig.facts(other)
            rig.store.transact(f"cohort:{other}", lambda tx, other=other, g=g: cohorts.register(tx, other, g))
    return dataset
