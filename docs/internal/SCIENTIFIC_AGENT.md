# The assistant as a scientific agent

Branch `feature/scientific-agent`, 2026-12-31. This note says how the intelligence works after the refactor, what each
hardcoded rule became, and how to extend it without adding rules.

## The principle

Code checks what can be checked. The model judges everything else.

- **Code owns facts:** numbers, direction of a difference, whether a test ran, data integrity, provenance, budgets,
  permissions.
- **The model owns science:** what to run next, what a result means, what confounds it, how sure to be, when the work
  is done.
- **A failed check is feedback.** It goes back to the model as something to look into. It never deletes evidence or
  rewrites an answer by itself.
- **A failure seen once is never answered with a rule for that case.** Make the evidence visible in a tool's reply, or
  improve a principle in `assistant.WORK`.

## The loop

One loop serves a person's message and a background run (`spatialagents.runner._loop`, hooks in
`plugins/scimap/server/assistant.py`).

1. **Reason and act.** The model picks tools freely. Nothing fixes the method or the order.
2. **Observe.** Each tool reply states facts: what was found, over how many samples, what the design cannot separate,
   what the second look noticed. No reply tells the model how to word its answer.
3. **Verify (code, free).** `answercheck.check` audits the draft. Only what the results contradict comes back, with an
   invitation to find out which side is right.
4. **Review (model).** A conclusion drawn from new evidence is read by a second scientist who did not write it
   (`intelligence/review.py`, `server/review.py`). It judges what matters: a point is raised only when it would change
   the conclusion or how sure it is, and a check is named only when the record does not settle the point. The writer
   runs a named check, or says why it does not matter; points with no check are told once and ask for no analysis. What
   the reader says of the data is its claim, verified in the record before it is repeated. The first answer stays on
   the page while its checks run ("Checking: ..."), and after Stop ("Not checked").
5. **Go on or finish.** The loop reopens after steps 3 and 4: the model may run more analyses before the answer is
   final. An answer is sent back twice a turn at most, whatever sends it (`SENT_BACK` in
   `assistant.py`), and read a second time only after a new step that tested something (`READ`); what is still open
   after that is shown beside the answer.

### A run

A run (`server/runs.py`) is the same loop, repeated in stretches.

- The model is told the objective, where each question stands, what the record shows as open and what is left to spend.
- It decides what to do. It goes on for as long as its answer ends with `[next] ...`, and ends the run by leaving that
  out.
- Code does only what needs no judgment: it reruns outdated steps and runs tests already written down (free), holds
  the budget and permissions, and stops a run whose last two stretches left nothing behind.
- A result code made is always read by the model before a run ends.

## What the model can see

| Source | Where |
|---|---|
| Shared evidence and results | the notebook's steps, `scimap_read_notebook`, the outline |
| Execution history | the outline, the study card (`intelligence/context/cards.py`), what was tried |
| Scientific knowledge | paper search, marker graph, SCIMAP Pro skills |
| Persistent memory | the study record, lessons, `scimap_write_down` |
| Open doubts | `noticed` (second look), `not_settled` (review points nobody settled) |

## What code still decides, and why

| Kept | Why it is not a judgment |
|---|---|
| A number must be in the evidence (unresolved, never blocks). A tested row's effect and interval count on every scale they can be told on (times, a share more, log2, log10, ln): the row states its scale (`questions.tested_rows`), and a column its base | read off the result |
| A direction told backwards (sent back), only where the row says which way its number runs (`way`: amount or distance) | read off the result |
| Significance where no test ran (sent back). A test over few samples is a test: the reply gives the count | whether a test ran is a fact |
| A claim's own row given the page's word for one that holds, above its ceiling (unresolved: read from words, shown beside the answer) | the ceiling is the owner's decision |
| An open objection, recorded by a person or the assistant, keeps a claim at "Weak" | somebody judged it; what the second look noticed is numbers and holds nothing by itself |
| An untested premise keeps its conclusion at "Weak" | logic |
| What the second look noticed in what a claim rests on is shown beside a word that holds ("Worth checking", with the numbers), until somebody records an objection or looks at it | a fact told beside the verdict is shown beside it; it lowers nothing |
| A claim that carries "Worth checking" is not listed as established, and an answer that cites a step behind it is told the page's word once in its turn (`answercheck.page_word`, within `SENT_BACK`) | whether the answer holds it lower is the model's to record; code lowers nothing |
| Two numbers told side by side under a citation, found in one row of another step and in no row of the cited one, are said to be from that step, and the sentence reads as that step does (tested or not) | read off the tables; a number alone is matched nowhere |
| Too few samples per arm gives "Too little data" | the test cannot run |
| A test on enough samples that did not pass gives "Not shown" (near the line and the expected way: "Weak") | whether a test ran and passed is a fact; it is not ruled out |
| A hypothesis of no difference (`expect: same`) reads "Against" when a difference passes, either way, and "Not shown" otherwise; never supported | a test that finds nothing shows nothing |
| The Research page lists a question only with a hypothesis, or when a person or the assistant wrote it down on purpose | a step's purpose and a message are not research questions; nothing is read from their words |
| Groups that are each their own batch give "Too little data", only for a column a person listed as a batch (the card's Batches line, or said in chat and recorded with their own words: `scimap_write_down`, `do: design`) | a person said what it is; the rest is logic |
| Another column that splits the samples exactly as the groups do, which nobody said anything of, gives "Weak" and is named | read off the values, whatever the column is called; a person's list of batches that leaves it out lifts it |
| A column that sits inside the groups (finer, several images a value) lowers nothing: the count is given | what it is (a patient, a block) is the model's to read, or a person's to say |
| A hypothesis with a declared test is what the test says (row, groups, direction); its sentence is not read | structure, not words |
| A typed sentence that states no relation is `unknown`: it needs no tier and is judged on its results alone | nothing is guessed |
| A test counts only if written down before it ran | provenance |
| Budgets, permissions, what needs a yes | safety and cost |

The ceiling is one-way. The model may say less than the page's word, with a reason, and never more. A lower reading reaches
the page as an objection: the reply to a declared test gives each hypothesis's id and says so (`asked.HOW_TO_READ`),
the assistant records it with `scimap_record_question` (kind `critique`), and every place that shows the claim (the
question's row, the study's home, the map, "In short", what the ideas' writer is shown) reads the one word of
`questions.ledger`.

## What changed, by rule

| Before | Now |
|---|---|
| Code picked every move of a run and told the model what to do | The model leads; the agenda is information |
| A run stopped when no claim's word moved, even with new steps | New steps count as progress; the model says when it is done |
| "Mend this and only this. Run nothing new." | A contradiction is investigated before the answer is given again |
| Regex rules for cause, comparison, under-claiming, missing warnings | Gone. The reviewer reads such drafts (`reach`) |
| A critic with a fixed brief and a list of rivals | A reviewer with general questions; no checklist of what goes wrong |
| Any untested rival capped a claim at "Weak" | A rival is named with the claim and lowers nothing |
| 25 house rules mixing method, markers and past failures | `WORK` (how to work) and `TOOLS` (what the tools do) |
| A script was refused until it named the closest analysis | It runs; the reply lists analyses that do the same |
| "Open the answer with that", "Nothing can be concluded" | The fact is stated; the wording is the model's |
| Adjusted p hidden under 6 samples, "a trend" forced | Shown, with how little stands behind it |
| A hypothesis guessed from the words of a question | Only the model states a hypothesis, before a run |
| Forced verdict agreement ("the answer agrees with them") | The verdict is the most the evidence carries |
| Every tested step was read a second time | A turn whose tests found nothing is not read: there is no finding to overstate (`review._found_nothing`) |
| Sample columns listed with counts a group only | How they cross is stated too (`agentsteps.design`): equal counts were read as one split |
| Any part of an image under 200 cells was a fragment | Never the image's largest part (`pieces.fragment_finding`) |

A test in `test_assistant.py` fails if `WORK` names a method, a marker or a way data goes wrong.

## Extending it

- **A new kind of analysis:** add the tool and its card. Do not add a rule about when to use it.
- **A new way data goes wrong:** make a tool reply show the evidence (a count, a table, a noticed doubt). Do not
  tell the model what to conclude.
- **A new deterministic check:** only if the property is objectively testable. Decide whether it is `contradicted`
  or `unresolved`. Contradicted needs proof in the results.
- **A new scientific domain:** knowledge goes in skills, the marker graph or lessons. The loop does not change.

## Not done

- A call is still read as it was meant (`agentsteps`: `inside_images`, `_parts_compared`, `_compares_samples`,
  `_within_plot`, `_by_number`, `_test_of`, `_said_otherwise`, `_switched_on`). Each one that changes which analysis
  ran or a setting that changes numbers records `{asked: ran}` through `agentsteps.rerouted`, and `scimap_analyze`
  returns it in `read_as` (`test_reroutes_told.py`). A new re-route calls `_read_otherwise`.
- `headlines.py`: a judgment word from a cutoff carries its number or the cutoff. Its name lists (`NOT_A_TYPE`,
  `_WHOLE`) pick what a headline leads with and which clusters get a split offer; every row stays in the table.
- Removed as unused (no importer outside tests), with their tests:
  - `intelligence/claims/` (`gate.py`, `sentences.py`): the live answer check is `scimap/server/answercheck.py`.
  - `intelligence/record/planner.py`: nothing called `compute`, so no proposal or planner stop was ever written.
  - `intelligence/record/identify.py`: called only by the planner.
  - `intelligence/record/dossier.py`, `investigations.py`, `packets.py` and `intelligence/host.py`.
  - The reads of proposals, identifiability and planner stops in `views`, `compile`, `propagate`, `journal`, `actions`.
- `record/store.py` still has the `proposals` and `identifiability` tables, their readers and event handlers: nothing
  writes them. `record/graph.py` still names a `proposal` node and a `recommends` edge. `record/synthetic.py` has no
  importer outside tests.
- `questions._patients` still finds the patient by a column's name (`tools._UNIT_NAME`) where nobody named one, and
  that holds a test that counted images. A person's unit (the card's Design line) comes first, and a column of any
  name that the images share is counted in the verdict's sentence. Proposed: the model passes the column as the
  test's `between.replicate`, and the name fallback goes.
- Column names still pick defaults that cap nothing: the patient counted in `few_patients`, `profile/infer._design`
  (the card's guess), the preselection in `tools.py`.
- A hypothesis with no declared test, and the record's own intake, are still read by the keyword tables of
  `record/identity.py`: the relation where a word matches (and through it the tier and the kind "Reading"), the
  direction, and the scope's condition, tissue and outcome. Proposed: the tier from the data's own names only, else
  unknown.
- The generalized stress test (unseen composed faults, reviewer on against off) is specified but not yet run.

## What a person says in chat about the design

"Plate is a batch", "the patient is in MRN": the assistant records it with `scimap_write_down` (`do: design`; `unit`,
`batches`, `not_batches`, and `quote`, the person's own words from the conversation, checked by code). It is written
where the study card writes it (`profile.correct`), so the card shows it as said by the person and every verdict reads
it (`designcheck.declared`). Columns are checked against the sample details. Batches are added to the card's list and
taken off it one by one; the reply names a pair of columns that lost its hold because the new list leaves one out.
In Manual mode the call waits on a card like any other write, and the card is the question (`assistant.MANUAL`).

## Execution mode

A setting of the assistant (Settings, per notebook; `assistant.WORK_MODES`), apart from how much it asks first
(Auto, Co-working, Manual, Plan). Intelligence mode is the default and is everything above. In Execution mode the
assistant works out the steps a request takes and runs them, and the person reads the results:

- a finished analysis tells the model only that it is there (`assistant.made_only`), so no result is read back;
- each message carries `JUST_RUN` in place of `BRIEFLY`: one line of reply, no `[next]`;
- the answer is not checked, marked or read by the second scientist;
- Ideas does not start after a turn, and the jobs in `jobs.AI_JOBS` are off.

A step that fails is told whole, so it can be mended. A message that itself asks what a result shows is answered.
What it saves has not been measured on real calls yet: no number goes on the page until it has.
