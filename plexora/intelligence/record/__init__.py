"""The investigation: questions, claims and the evidence that moves them.

A workspace keeps one investigation graph (`store.InquiryStore`, one SQLite
file at `<session>/workspace/inquiry.sqlite`). It is not a transcript and not
a biological network: it holds what was asked, what is claimed, what each
completed native analysis showed about which claim, and what follows.

    question      what a person (or the assistant) asked, verbatim
    claim         an assessable proposition with a scientific scope; a
                  hypothesis is a claim with `kind: hypothesis`
    prediction    what a claim implies that a SCIMAP Pro function can measure
    unknown       what cannot be inferred yet (a missing marker, a cohort
                  whose relation to another is not known)
    assumption    a premise a person raised (a confound, say)
    evidence      one journal row's result, as recorded: unit, replicates,
                  tier, readouts; never something a model said
    contribution  what a person said about a node, with its kind
    decision      a person's choice the investigation waits on

Rules this package keeps, whatever calls it:

- Evidence comes only from journal rows (`journal.collect`); one row is one
  evidence record, however many claims it bears on, and a rerun with the
  same inputs is the same evidence (`evidence.analysisFingerprint`).
- A claim's status is a rule table (`assess`), never a number: untested,
  insufficient, weak, mixed, supported, contradicted, each with the reason
  codes that put it there. Status is kept per scope (`scope_fp`), so one
  cohort's result never overwrites another's.
- Change moves only along whitelisted dependencies (`graph.PROPAGATES`):
  evidence links, multi-premise inference rules, specialisation (reason
  codes only), and competition: a claim stays at most weak while an
  explanation competing with it has not been contradicted. `relevant_to` and the other navigation edges never move a
  status. Cycles are refused or collapsed, never amplified.
- Every change is an event in an append-only log, applied by a pure function;
  one transaction is one graph revision, idempotent on its key, and
  `replay()` rebuilds every projection from the log.
- What a model sees is a compiled view (`compile`): deterministic cards that
  keep the strongest contrary evidence, never the graph.
- Nothing here calls a model, and nothing imports `_mcp`, `_harness`,
  spatialagents or mcp at module scope: `journal` is the one module that
  reads a `Session`, lazily. The two packets (`packets`) are built and
  checked here and sent by the harness.
"""

from __future__ import annotations

SCHEMA_VERSION = 6
RULE_VERSION = "3"
GENERATOR_VERSION = "1"
