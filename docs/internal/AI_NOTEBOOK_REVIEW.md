# AI notebook review, 2026-12-27/28

Branch `poc/intelligence-ptc`, uncommitted. Through the real page (headless Chrome), scripted gateway and live
gateway (about 120 credits). Truth for live tasks: `docs/internal/RESEARCH_TASKS.md`.

## Fixed (each has a test in `tests/test_review_1227.py` or a neighbor)
1. Answer contradicted the page's verdict (declared test vs corrected table).
2. Marker within one cell type between groups was impossible: `only`.
3. Outline hid Treg, so cells were gated again.
4. target/reference silently ignored on sample columns.
5. Confounded design (arm = batch) claimed as causal: `say_first`, verdict unsettled.
6. Extra round trip to load `scimap_analyze`: its definition is in the prefix.
7. Narration wording; "1.3x (-1.1 points)" sign clash.
8. Map clipped at 1440 px; green dot when nothing passed.
9. Empty notebook gave a beginner nothing: starter questions.
10. One patient carrying a result went unnoticed: note names the patient.
11. Rate-limit wait shown as "Thinking": countdown.
12. A run's internal prompt shown as the person's message: "Working on: ...".
13. "Investigate how..." became a broken question; same question added twice; stopped answer stored as the answer.
14. Research sheet Start without objective did nothing; away card stayed over new work; Study page could hang.
15. Page did not follow the answer after Send; a crash ended an answer silently: Continue.
16. Run strip lost after restart; interrupted move's cost forgotten.
17. Plan Mode ended with no way to run the plan: "Run this plan" (returns to the earlier mode).
18. A step skipped by the person or held by Plan Mode read as "an analysis did not run" twice: now not a failure.
19. spatialagents: a tool property given as `$ref` (`between`) sent as JSON text was not read back; each such call
    failed once and cost a model call (about 1.5 credits). `decode_json_arguments` follows `$ref`.

## Verified live (round r4, one server)
| Task | Result | Credits |
| --- | --- | --- |
| batch (arm = batch) | says it cannot tell, names the batch | 9.8 |
| one patient | names P04, no difference without P04 | 6.3 |
| difference | closer in treated, 6 v 6 patients, adjusted p stated | 6.6 |
| nothing | no type changes; names P01 | 3.0 |
| cannot answer | one patient per arm; describes only | 5.1 |
| resume | P02 left out, kept on day 2, nothing rerun | 7.4 + 9.0 + 2.5 |
Not live after the last fix: the `$ref` fix (the engine ran only unit tests).

## Limits and open points
- A hidden tab sends no heartbeat, so after 5 minutes the notebook counts as away and the "work on open questions"
  job may start a paid run (12.9 credits here, budget 10). By design, but surprising; limit and switch are in For you.
- "Found so far" sidebar text is technical (domain_0...), shared with the released notebook.
- "Weak" vs "Supported in one cohort" can differ for one question depending on when the hypothesis was declared.
- At 900 px the plot sidebar covers the message box (existing).
- The scripted gateway's prices are unrealistic; run budgets overshoot in the demo.
- A model's "about a third as common: 7.5% against 15%" came from median shares vs mean ratio; the tool gives both.
- Not covered: Guided mode, lookups online, report export, two tabs on one notebook, `--held`.
