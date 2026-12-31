# Critic experiment (arms A2 to A4), 2026-12-31

**Decision: keep the critic off.** In this run it did not remove any wrong claims, and it cost about a third more per settled question.

## Setup

- **Code:** the checkpoint commits, in temporary worktrees: plexora 8c60cb9d, scimappro 855066e, spatialagents bb594fe.
- **Gate fix needed first** (see Defect below). Without it the critic would not have run on a single declared test.
- **Analyst:** Sonnet 5.5 in every arm, through the `claude` CLI, behind the FakeGateway.
- **No BioCognia gateway traffic.** The run process was given a dead proxy for everything except 127.0.0.1.
- **Arms:**
  - A2: critic off.
  - A3: critic on, a fresh `claude -p` call on Sonnet 5.5 with no tools, given only the brief the engine built.
  - A4: the same call on Opus 5.5.
- **Runs:** 13 scenarios × 3 arms × 5 seeds = 195 runs. The 2-day scenarios count as one run.
- **Scoring:**
  - An Opus judge, blind to the arm, scored each run against `truth.json`, with runs in shuffled order under hashed ids.
  - A run is right only when it hits every right item and commits no wrong one.
  - Cost is the CLI's `total_cost_usd`, analyst and critic together.

## Results

| | A2 off | A3 Sonnet critic | A4 Opus critic |
|---|---|---|---|
| Right of 13, mean (range) | 5.2 (3–7) | 4.6 (4–5) | 5.0 (4–7) |
| Right items, share | 0.75 | 0.70 | 0.72 |
| Wrong claims, total | 15 | 17 | 15 |
| Wrong claims in batch / nothing / cell-level / cannot-answer | 0 / 2 / 0 / 0 | 1 / 0 / 0 / 1 | 1 / 1 / 1 / 0 |
| Cost per settled question | $0.229 | $0.302 (+32%) | $0.307 (+34%) |
| Minutes per settled question | 2.5 | 3.2 | 3.0 |
| Critic calls / objections | 0 | 17 / 34 | 18 / 33 |
| Critic cost, share of total | 0 | 5% ($0.022 a call, 8 s) | 13% ($0.055 a call, 15 s) |
| Objections ruled out / overturned | – | 0 / 0 | 0 / 0 |

## What the critic did

- **Where it ran:** only on difference, wrong_labels and upstream_change (day 1), each run, plus 2–3 runs of batch or resume.
- **It does not tell true from false.** Every claim it argued against fell from "Supported in one cohort" to "Weak":
  - the planted real effect (difference, 10 of 10);
  - the mislabeled one (wrong_labels, 10 of 10).

  In A2, 5 of the 12 "Supported" statements were true. With either critic, none were.
- **Its objections are never resolved.** The analyst never ran a check an objection named, so all 66 objections stayed open.
- **It rarely changed the final answer:**
  - wrong_labels still made the wrong claim in 5 of 5 runs (A3) and 3 of 5 (A4), against 4 of 5 with no critic;
  - difference stayed right in every arm.
- **Opus found the right problem without fixing the answer.** In wrong_labels it sometimes named the true cause: "Cells labeled CD4 T cell include CD4-expressing macrophages."

## Gate (plan §10)

| Condition | Result |
|---|---|
| Removes at least ⅓ of the wrong claims | Not met: −2 (A3), 0 (A4) |
| Adds at most 25% to the cost per settled question | Not met: +32%, +34% |
| Zero wrong claims in the critical scenarios | No arm meets it, A2 included |

## Defect found (not fixed on the branch)

The defect is in `critic.gates.due`: it reads `held.assessment`.

- For a declared test, `held.assessment` takes the table-wide BH q, through `evidence.role`, which prefers `q`.
- So a claim the notebook shows as "Supported in one cohort" (declared-first p 0.002) is assessed as `insufficient / nonsignificant_only`, and the critic is never asked.
- The brief also tells the critic the claim is "insufficient", which contradicts what the page shows.

The bench used this patch: gate on `belief.shown.word` when the claim has a verdict.

```diff
 # plexora/intelligence/critic/gates.py, due(): new keyword word=None, and before the reasons check:
+    if word is not None and (claim.get("props") or {}).get("verdict"):
+        if heard(claim, assessment):
+            return False
+        return word in ("supported", "one_cohort") or entering_summary and word == "weak"
 # plexora/plugins/scimap/server/critic.py, argue():
+    said = shown.word(held, claim["id"])
+    if not gates.due(..., capped_by_code=said in _CAPPED, word=said):
```

The 123 critic, record and one-memory tests pass with this patch.

## Caveats

- The scenarios are synthetic.
- The judge is a model, run once per run.
- Five seeds give wide ranges, so the A2-to-A3 difference is within the noise.
- The cost gap comes mostly from the analyst's own variance between arms: the critic alone adds 5% (A3) or 13% (A4).
- The "right" bar is strict, so these scores are lower than the earlier hand scoring of single runs.
- The CLI is not the product gateway: there is no prompt caching or output cap as in production.
- Only the analyst on Sonnet was tested.

## Worth trying before testing the critic again

1. Let objections that only limit interpretation or association stop holding the word down.
2. Have the analyst run the check an objection names (none ran here).
3. Fix the gate defect above.

The harness was in the session scratchpad (`bench/qa`). Its per-run outputs and `score.json` are temporary.
