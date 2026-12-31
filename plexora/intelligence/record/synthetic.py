"""A synthetic investigation of a chosen size, for benchmarks and scale tests.

`build(store, nClaims)` makes `nClaims / 10` questions, `nClaims` claims in
chains of `premise_depth` joined by `requires` rules (each conclusion with up
to `fanout` premises), and `evidence_per_claim` evidence records per claim in
distinct independence groups, committed in batches through the ordinary
events. Nothing about it is biological; it exercises the store, the closure
and the rule table at size.
"""

from __future__ import annotations

import random

from . import propagate

BATCH = 50


def _evidence(i: int, j: int, rng: random.Random) -> dict:
    up = rng.random() > 0.3
    ref = f"ex_syn_{i}_{j}"
    return {"id": f"ev_syn_{i}_{j}", "execution_ref": ref, "dataset": "synthetic", "dataset_revision": j,
            "function": "tl.compareGroups", "label": f"r{i}_{j}", "tier": "cohort",
            "analysis_fp": f"fp_{i}_{j}", "independence_group": f"g_{i}_{j}", "unit": "imageid", "n_replicates": 12,
            "cohort_ready": True, "readouts": [{"feature": f"F{i}", "effect": 0.4 if up else -0.4, "q": 0.01}],
            "record": {"per_arm": [6, 6], "arguments": {"i": i, "j": j}, "artifacts": []},
            "validity": "valid", "validity_detail": {"reasons": []}}


def build(store, nClaims: int, *, evidence_per_claim: int = 5, premise_depth: int = 4, fanout: int = 3,
          questions: int | None = None, seed: int = 0) -> dict:
    rng = random.Random(seed)
    questions = questions or max(1, nClaims // 10)
    claims = [f"c_syn_{i}" for i in range(nClaims)]
    asked = [f"q_syn_{q}" for q in range(questions)]

    def make(tx, lo, hi):
        if lo == 0:
            for q in asked:
                tx.emit("question.created", {"id": q, "type": "question", "title": q, "text": q, "props": {},
                                             "by": {"kind": "person", "name": "bench"}})
        for i in range(lo, hi):
            claim = {"normalized": f"F{i} difference response up", "relation": "difference", "subject": f"F{i}",
                     "object": "response", "direction": "up", "scope": {"comparator": "response"},
                     "scope_fp": f"s{i}", "identity_fp": f"id{i}", "tokens": [f"f{i}"], "required_tier": "cohort",
                     "modality": "imaging"}
            tx.emit("claim.created", {"id": claims[i], "type": "claim", "title": f"F{i} is higher in responders",
                                      "text": f"F{i} is higher in responders", "kind": "claim", "props": {},
                                      "by": {"kind": "person", "name": "bench"}, "claim": claim})
            q = asked[i % questions]
            tx.emit("edge.added", {"id": f"ed_m_{i}", "src": q, "dst": claims[i], "relation": "motivates",
                                   "scope": {}, "validation": "asserted"})
            if i % premise_depth:
                premises = sorted({claims[i - 1 - k] for k in range(min(fanout, i % premise_depth))})
                tx.emit("rule.added", {"id": f"ru_{i}", "conclusion": claims[i], "kind": "requires",
                                       "premises": [{"premise": p, "role": "premise"} for p in premises]})
            for j in range(evidence_per_claim):
                record = _evidence(i, j, rng)
                tx.emit("evidence.registered", record)
                readout = record["readouts"][0]
                tx.emit("evidence.linked", {"id": f"ln_{i}_{j}", "evidence_id": record["id"], "claim_id": claims[i],
                                            "role": "supports" if readout["effect"] > 0 else "challenges",
                                            "scope_fp": f"s{i}", "feature": f"F{i}",
                                            "readout": {**readout, "transfer": "native", "reasons": []}})
        propagate.reassess(tx, claims[lo:hi])

    for lo in range(0, nClaims, BATCH):
        store.transact(f"synthetic:{nClaims}:{lo}", lambda tx, lo=lo: make(tx, lo, min(nClaims, lo + BATCH)),
                       actor={"kind": "system", "name": "synthetic"})
    return {"claims": claims, "questions": asked}
