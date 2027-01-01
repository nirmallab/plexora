# Intelligence engine: what is not built

Against the plan of 2026-12-30 (one scientific intelligence in the Plexora Notebook). Kept current as the build
goes. Branch `feature/intelligence-engine` in `plexora-intel`, `scimappro-intel` and (new on 12-31)
`spatialagents-intel`; nothing committed. Run Plexora's tests with absolute `PYTHONPATH` entries, the intel trees
first: `plexora-intel`, `scimappro-intel`, `spatialagents-intel/src`, then `spatialbridge/src` and
`biocognia-markers/src`. The conda env's SCIMAP Pro has no `scimappro.catalog`, and its spatialagents has no runner
hooks.

Last updated: 2026-12-31.

## Built on 2026-12-31

| Item | What |
|---|---|
| 9 | The agenda (`plexora/intelligence/agenda/`): moves in tiers (first look, fix, tell apart, firm up, fill in), with no weights. Only pins and dismissals are kept. The stop rules are budget, settled, waiting on the person, the data cannot answer, and nothing moved. Framing counts as a change, so a question with no hypotheses is no longer stopped after two moves. There is a first-look recipe, and rivals with predictions declared before their test runs: a test whose rivals expect opposite results runs first. `runs._next` is replaced. Code moves (a declared test, a rerun, a check with a named rule-out) run as steps with no model and no credits. Model moves are told exactly what to do, plus the guide section for their kind, found from the profile. The notebook side is `server/agenda.py`, with `GET/POST …/agenda` and `POST …/agenda/act` |
| 9 | "Settled" is one rule for runs, the Research this offer and the stop rules. A question answered by a description, with no hypothesis, is settled, as the ledger already said |
| 11 | Run ledger (`loop/ledger.py`, `move.recorded`), one entry per run move (code, analyst or critic), ordinary turn and critic call. Cost by role and move is read from `trace.sqlite` (`loop/usage.py`). Lessons come from a person's corrections, by code (`lessons.py`). They are shared across studies only after two studies keep them or a person promotes them. At most three go into the card and into per-tool retrieval. The `lessons` job is real and free. Routes: `GET /usage`, `GET/POST /lessons` |
| 8, 10 | `spatialagents` runner hooks: `ChatProfile.summarize` (the study card in place of compacted turns: wired) and `ChatProfile.check_answer` with one retry and a `revising` event (wired, on since the page boards of 12-31: `assistant.ANSWER_RETRY`) |
| 7 | Page, to the approved boards (Conversation, SetAside): a first answer its steps do not hold is set aside ("Checking its answer again: …", then "First answer set aside: …" with Show it), from `revising` and the plugin's `set_aside` event; "Doubts about this answer" under an answer; "Needs another look" as a tag on answers and summary cells; a task the assistant leaves shows as a card where it was left (`task` event), with For you's own controls; the "Research this" sheet offers patients set aside for confirmation, saved as the person's decision when Start is pressed |
| 7 | Page, the rest: Study home "What this study is" (each line corrected in place, its source on hover; a coverage gap with Look it up); "Usage and lessons" (by role; lessons promote and forget); Research this sheet: patients set aside for confirmation, saved on Start; the conversation: doubts with the answer, the answer check on (`ANSWER_RETRY = True`) with the first answer set aside and its reason, For you cards inline, "Needs another look" on answers and summaries |
| 5 | "Needs another look" on decisions, lessons and the answers in a conversation (`record/lookagain.py`; `look_again` on `cites` events). Patients set aside for confirmation: at least 12 per group, 30% with a fixed seed, a person's decision, a standing exclusion that only a declared confirmatory test may lift. The sheet's data is on `?offer=1` |
| 5 | Known limits fixed: declared-before is now read from `declared_at` against the run's start; the kind agrees with the word; "None of them" must be chosen alone; leave-one-out no longer reopens a stopped question; merging claims keeps the merged claim's doubts; the cohort check survives a restart |
| 4 | `identify`/`mapping` load SCIMAP Pro only when used; the ontology and sample readers are public (`scimappro.catalog.ontology`, `.samples`) |
| 6 | `findings`/`notice` no longer import `_plans` or `_harness/tasks` (the model packets moved to `_harness/packets.py`). The exported verdict script (`record/reproduce.py`; export formats `verdicts` and `verdicts.json`) reran the demo cohort's verdict with SCIMAP Pro alone |
| 12 | The app is gone from `serve.sh` PYTHONPATHs and from `docs/internal`; SCIMAP Pro's messages point to the Plexora Notebook |
| M6 | `test_nothing_legacy_remains.py` in both packages; the wheel check runs when `SCIMAPPRO_WHEEL` is set; `tools/fresh_install_check.sh` is written but not run |
| — | `backendRoutes.js` needs no loader change: only the website loads it; `shell.js` stamps it with the site version (`stamped`), and the service worker's own import is served `no-cache` (`static_build.FRESH`, held by `tests/test_static_build.py`). The desktop never loads it |
| 7 | Page, to the approved boards (canvas `27b7df66…`), one line per row (owner, 12-31: no secondary text; why, cost, rule-outs and reasons are tooltips): "Next" on Research (up to three moves with tier, pin, "Not now", Run for code moves, Start for model moves, "N hidden. Bring back"); each question's next line is the agenda's first move for it (`questions._next` is gone: one adviser, and the assistant's hint reads the same); "3 of 41 comparisons passed." in the first tested question's card, a live test counting as passed only where its word says it held (`belief.attempts`, from `shown.word`); "Seen first" on a hypothesis chosen after its result was on the page; "Repeated" among the kind words; on the Why page, objections with Run or Find a check and what became of each, and "Needs another look" on decisions |
| 5 | One memory (M2). One status path: the notebook's verdict rules moved to the engine (`record/verdicts.py`: `settle`, `judge`, `JUDGED`, `HELD`, seen first, out of date, turns); what a declared test earned is kept on its claim (`props.verdict`, `record.keep_verdicts`), and the word is decided once, from the record (`belief/shown.py`: `word(reader, claim)`). The page, the "N of M" count (`attempts`), the critic's gate, the record's views and model cards (`word` beside `status`), the planner's frontier and the exported script (its maps imported from `record.verdicts`) all read it; `words.py` only says words (`of`, `of_record` gone). No meta copy: an old notebook's `questions` meta is taken in once and the key deleted (`store.drop_meta`); the record needs no SCIMAP Pro to hold questions. No `props.book`: each part's fields are named props (`record.FIELDS`; an unknown field is refused). No idea mirror: ideas, dismissed, started and past are opportunity nodes (`record.IDEA_PROPS`), `ideas.load` reads them there and keeps only the round in progress, papers, searches, the switch and "checked" in meta; an old meta is taken in once. `record.put` merges by id; join carries ideas. Tests: `test_one_memory.py` (one word everywhere, a gate change marks statements and summaries, replay equals snapshot, ideas from the record only, old meta taken in once) |
| 2 | Defect 8: a Python step's test is evidence of its own kind (`notebook.python`). It is read by code from a table the run left in the test shape (`pystep.TEST_COLUMNS`: first column the row compared, `group`, `reference`, `mean_group`, `mean_reference`, `p`, `unit`, `n_group`, `n_reference`; optional `effect`, `padj`, `lo`, `hi`). The unit must be the image column or a patient/sample column of the cells, and the counts must fit in it. It is an attempt in "N of M" and in the family adjustment; a rerun replaces it and the old version still counts. It is cohort tier only when declared as the hypothesis's test before the run, with nothing seen first and one image a patient; otherwise it is descriptive. Any other output is an observation. The contract is in the step's `how` and its limits. `questions._declared` takes `tool: "python"` with a `group` |
| 2 | Defect 12, all three parts. Output cap: already fixed here; the notebook sends `chat.turn`'s declared cap (`assistant._turn_tokens`), and the runner's 8,192 is only a default for other callers. Cache marks: a marked tool result now keeps its mark on OpenRouter and SayGM (`workers/ai/src/ai/translate.ts` `toolContent`). Used in 30 days: the notebook asks for the caller's own usage (`ai/credits.py`, `mine=1`); the ring's share still uses the organization's (`org=1`). The gateway's `/v1/ai/usage` now defaults to the caller, with `org=1` for the organization total. The platform parts are on `fix/defect-12` in `biocognia-platform-d12` (commit `a5bd387`), not deployed. The notebook part works with the gateway as deployed today |

## Needs you

| What | Why | To unblock |
|---|---|---|
| Try the built pages (item 7) | Built 12-31 to the approved boards: Research Next, study card, usage and lessons, set-aside, doubts and revised answer, For you inline, Needs another look. Checked in the demo; never with a real model or the real cohort | Use them; say what reads wrong |
| Critic switch and experiment A2-A4 (item 10) | Never run with a real model; needs runs (the `claude` CLI over MCP first, no credits) | Your yes to run the arms |
| Gateway `research` run type; removing `scimappro.chat.*`/`.plan.*` (item 13) | Prices come from live runs; released SCIMAP Pro still calls the 19 tasks | After live runs and the SCIMAP Pro retirements |
| `plexora.chat.critic` in production | Written 2026-12-31 (32 tasks, `sha256:7d55505b…`). `chat.arrange` is on main, not in production; a sync from main removes `critic` | Land this branch before any sync |
| Live runs on credits | A small amount allowed once everything is built | Your go |
| Versions | Plexora needs SCIMAP Pro 0.1.48 (`scimappro[ai,bridge,search]>=0.1.48,<0.2`, `install.MIN_VERSION`), the first with `scimappro.catalog.dataset`, and spatialagents 0.3 (`>=0.3,<0.4`). `uv.lock` still pins the released ones | Release spatialagents 0.3.0 and SCIMAP Pro 0.1.48 first, then `uv lock` |
| Literature survey | Stopped by safeguards on 12-30 | Rerun if wanted |
| Defect 12 platform deploy | Tool-result cache marks and the usage default, on `fix/defect-12` (`a5bd387`). No D1 change | Land it, then deploy `workers/ai` |

## Not done

| Item | What | Why |
|---|---|---|
| 12 | Retirements in SCIMAP Pro (MCP research tools, host and runner, `_inquiry`, `sm.ai.ask/plan`, `improve`, the `ai` root), the app, the `spatialagents` workspace and page, the `biocognia` command | Unblocked now that the agenda exists, not started. The evidence modules and `artifacts` still live in `_harness/` and must move first |
| M6 | Fresh installs | Need the network; the script is ready |
| — | Benchmark: three seeds per task, and arms A1 and A2 against A0 | Not run this round |

## What left with the app registration

SCIMAP Pro: its entry in the app, the app attaching SCIMAP Pro workspaces, and SCIMAP Pro's license paying for
the app's model calls. `ddgs` and `pypdf` now come only with the `search` extra.

Plexora:

The app's catalogue of Plexora tools, Plexora's license paying for a conversation in the app, and labelling or
handing over an image added in the app. `import_image` stays.

## Known limits of what is built

- A first answer that the check sets aside can show for a moment as written: the `text` event comes before
  `revising`, and the page sets it aside when the next poll brings that (usually the same one).
- The set-aside choice groups by the first sample column that can take it; the sheet offers no choice of column.

- A standing exclusion (and so a set-aside patient) is honored by notebook steps; a Python step can still read
  every cell, so a declared test in a script can include set-aside patients. Its counts are checked against the
  unit's values, not against who was set aside.
- A script's test is checked for its shape, unit and counts; its arithmetic is not redone. A unit kept only in the
  samples table, not on the cells, is not read as one.
- The cohort check skips paired comparisons, three or more groups, mixed model, association and survival.
- A run does not make the first look by itself (a quality check changes what later steps read); "Next" offers it.
- Code moves count as changed when they keep a step, so a run of first-look or check steps does not stop as "no
  progress" for having moved no word.
- The unknown-patient guard works only when the model says the sample is unknown. If it names the image column
  itself, nothing stops it.
- Content stamps of large columns (above about 1 million cells) are sampled, so a small edit made outside Plexora
  can be missed (spatialbridge `stamp()`).
- Evidence recorded before today names no individuals, so old studies are not regrouped by shared patients.
- `scimap_show_cells` may match `CellID` values against row positions on projects that do have images: not confirmed.
- The critic's list of tools it may name is every ready step with a SCIMAP Pro call; steps without one are left out.

## Benchmark (Sonnet through the `claude` CLI, no credits, one run per task)

| Run | Right of 13 |
|---|---|
| Today's code | 8 |
| Branch, first run | 10 |
| Branch, after the three fixes | 11, 1 partly, 1 wrong |
| Branch, the two reruns | 13 (`needs_person` and `difference` rerun alone) |

`needs_person` was a bug: the Compare tool answered "no column 'unknown'" before the guard, and the model then
counted images as patients. Fixed. `difference` varies between "yes" and "a trend" from run to run: the model
sometimes sets the screen's adjusted p against the declared test. One run per task is noise; the plan asks
three seeds.

## From the plan of 2026-12-27, not in the 12-30 roadmap

Public data (find and get), the index across studies, the dossier and study export, usage counts and the trace
switch, Data Library, private copies. Four background jobs are switches that say "comes with…": read new files,
re-rate, lessons, public data.

## 2026-12-31: the critic became a reviewer

The critic (fixed brief, gates, list of rivals) is removed. A conclusion is now read by a second scientist before it is
final, and the assistant leads its own runs. See `SCIENTIFIC_AGENT.md`. The reviewer uses the gateway task `chat.critic`.
Mentions of the critic above describe what was built before that.
