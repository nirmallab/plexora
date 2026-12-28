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

## The limits, gone through 2026-12-28
20. A run counted what the open conversation had cost before it as its own: 24.3 credits shown for 7.6 spent. Budgets ran
    out early and the monthly limit was over-counted. The "12.9 credits" background job of 12-27 had cost about 3.1.
    `runs._loop` measures from where the open conversation stood.
21. A turn checked its credit limit only after passing it. Another analysis now needs room for the two calls that follow
    (`Turn.refusal`). Live: 8.2 of a 10-credit budget, two questions answered, the third not started.
22. A tab behind others counted as away after 5 minutes. It now says it is open (`/here {hidden}`): jobs leave it alone
    for an hour (`HIDDEN_S`), and a run does not pause as "page closed".
23. A comparison whose groups are also batches: "Weak" although nothing can be told, and no word on the step or in the
    sidebar. Now "Too little data" with the reason, and one line on the step, in Found so far and in Findings
    (`designcheck.could_be`). People working by hand see it too.
24. Found so far was the full statistics line. Now a plain line per step (`story.line`), the full one on hover; a step a
    settled hypothesis covers is not said twice. Distances, composition and neighborhoods read plainly in Findings too.
25. A second tab never showed what was asked in the first. It follows on the page's existing poll (`assistant.stamp`).
26. Paper search returned this month's loosely related reviews. It leads with the most cited papers that have the words in
    title or abstract, then recent ones (`lookups._papers`). Live: the same question found and cited Kamada 2019.
27. The change card said "Did not run" of a first test; `id` for `source` cost a failed call; the model is told that a
    share ratio is not one median divided by the other.

Checked and fine: the `$ref` fix live (first call ran, no failed call); 900 px (the plot sidebar is a drawer, closes on a
click, never opens by itself); Guided mode (setup owns the page until the data is prepared; the assistant is not held by
the locks after it); report, script and .ipynb export; `--held`; two messages from two tabs at once (the second waits).

## Limits and open points
- With Plexora open and a notebook closed, or its tab unseen for an hour, "Work on open questions" may start a paid run
  by itself, up to 10 credits a run and 100 a month. By design (owner, 2026-12-27); the switch is in Background jobs.
- "Supported in one cohort" can stand beside an adjusted p above 0.05: a test declared before the run is held to its own
  p, the table to all its rows. The page and the answer both say which.
- A stopped budget is checked between calls, so one long answer can still pass it by a little.
- The scripted gateway's prices are unrealistic: budgets in the demo say nothing about real ones.
- The local scimappro checkout holds old compiled files that hide its newer source: test against a clean export.
