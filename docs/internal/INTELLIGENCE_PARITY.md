# What the notebook still needs before Biocognia Intelligence retires

Decision (2026-12-26, confirmed 2026-12-27): everything built in Biocognia
Intelligence moves into the notebook, then the app retires. Read from the code
of `biocognia-intelligence`, `scimappro/ai` and `spatialagents` (tools, agents,
page) against `plexora/plugins/scimap` on `poc/intelligence-ptc`.

## In the notebook

| Biocognia Intelligence | In the notebook |
|---|---|
| Conversation, approvals, autonomy, stop, credit pauses | Message box (`assistant.py`) |
| All SCIMAP Pro functions, search over them | `scimap_analyze`, function steps |
| Questions, hypotheses, declared tests, verdicts, graph | Questions, Summary, Map |
| Findings, what to test next, ideas from papers | Summary (`story.py`, `ideas.py`) |
| Gating on the images | `scimap_gate`, watched live |
| Results, figures, tables, stale marks, versions and branches of a run | Steps and their history |
| Notebook, script and report export | Export |
| Scripts that call tools | `run_program` |
| Coding agent on the same work | Plexora's MCP server (`scimap_*` tools) |
| Standing instructions, limits, Intelligence or Execution mode | Settings |
| Papers, web, marker facts, reading a page; papers an answer made up are flagged | `lookups.py` (2026-12-27) |
| Research on its own within a budget, steered, paused, finished | "Research this", the run strip (`runs.py`, 2026-12-27) |
| Study home, opportunities, what changed, why a claim stands | Study home, Research view, Why page (`research.py`, `opportunities.py`, `words.py`, 2026-12-27) |
| Human tasks: what only the person can do, and pending approvals | For you (`tasks.py`, 2026-12-27) |
| Background jobs, a month limit, what happened while away | Background jobs, "While you were away" (`jobs.py`, 2026-12-27); reading new files, re-rating, lessons and public data not available yet |

## Missing

Order: what makes answers right, then what saves the person work, then the app around it.

### 1. Checks on an answer
- [x] Every number and claim in an answer held to the steps it cites (`answercheck.py`, 2026-12-27). The assistant is told; the page shows it once the boards are approved.
- [ ] Reviewer, critic and researcher agents (`scimappro/ai/agents/*.md`). The notebook has unnamed helpers only. Needs three tasks registered on the gateway.
- [x] What is wrong with the design, said before anyone asks (`designcheck.py`, 2026-12-27): too few per group, batch lined up with groups. The assistant is told; on the page once the boards are approved.
- [ ] One sample carrying a result (`notice.py`, `single-sample-influence`).

### 2. Longer work
- [ ] Plans: steps shown, confirmed, run, resumed (`plans.py`, `run_plan`). Plan mode only proposes in words.
- [ ] A first analysis that runs by itself when data opens, read wave by wave, with a written report (`investigation.py`, `phenotyping.py`).
- [ ] Prototype-then-transfer for cohorts too large to cluster whole (`scale.py`).
- [x] Python where no function fits: the `python` step (`pystep.py`, 2026-12-29), a full script as a visible step with versions and undo, its packages in a venv of its own.
- [ ] A helper working on a private copy of the data (`isolate.py`).

### 3. What it knows
- [x] Notes on how the person likes to work, across notebooks (`notes.py`, 2026-12-27). No page to read or remove them yet, except by asking.
- [ ] What the person says about the data, recorded (`record_decision`): which column is the patient, what a column means. Decisions with their reason are kept (`notes.py`); a column's meaning does not change the analysis yet.
- [x] Whether two datasets share patients (`notes.py`, `/study`, 2026-12-27). No page for it yet.
- [ ] Changes to the marker graph proposed and checked from the conversation.

### 4. Data
- [ ] Give the conversation a file or folder: found, grouped, imported (`discover_sources`, `import_dataset`). The notebook imports by hand.
- [ ] The Data Library: every file by type, "Do not use".

### 5. Conversations
- [ ] Edit a sent message or ask again.
- [ ] Rename, and search across conversations.
- [ ] Incognito conversations, and promoting what one found.
- [ ] The conversation in the exported report.

### 6. The rest of Plexora and the computer
- [ ] Plexora's AI quality check, drawing regions and moving the viewer, from the conversation. It only reads these today.
- [x] Commands and files on this computer (`commands.py` over `plexora.intelligence.computer`, owner 2026-12-29; moved out of the app 2026-12-30). Routine work runs unasked, risky work asks, a switch in the assistant's settings.

### 7. Retiring the app
- [ ] `scimappro` and `biocognia` open the notebook. `plexora --start scimap` exists; the SCIMAP Pro name, logo and installer do not.
- [ ] Existing workspaces open as notebooks, or are kept readable.
- [x] Plexora and SCIMAP Pro no longer depend on the `biocognia-intelligence` package or register in the app (2026-12-30): the computer tools live in `plexora.intelligence`, and Plexora names SCIMAP Pro's `search` extra itself for `ddgs`.
- [ ] `biocognia connect`, `doctor`, `list` and the Tools menu's product states have a home.
- [ ] Which licence pays for plans; whether SCIMAP Pro Starter includes the notebook.
- [ ] The skill-improvement loop (`_harness/improve`): keep in SCIMAP Pro or drop.
