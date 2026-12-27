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
| Standing instructions, limits | Limits and instructions |
| Papers, web, marker facts, reading a page; papers an answer made up are flagged | `lookups.py` (2026-12-27) |

## Missing

Order: what makes answers right, then what saves the person work, then the app around it.

### 1. Checks on an answer
- [ ] Every number and claim in an answer held to the steps it cites (`check_claims`, `_claims.py`). Today only cited papers are checked.
- [ ] Reviewer, critic and researcher agents (`scimappro/ai/agents/*.md`). The notebook has unnamed helpers only. Needs three tasks registered on the gateway.
- [ ] What is wrong with the design, said before anyone asks (`notice.py`): too few per group, batch lined up with groups, one sample carrying a result.

### 2. Longer work
- [ ] Plans: steps shown, confirmed, run, resumed (`plans.py`, `run_plan`). Plan mode only proposes in words.
- [ ] A first analysis that runs by itself when data opens, read wave by wave, with a written report (`investigation.py`, `phenotyping.py`).
- [ ] Prototype-then-transfer for cohorts too large to cluster whole (`scale.py`).
- [ ] A few lines of Python where no function fits (`run_snippet`), kept as a step.
- [ ] A helper working on a private copy of the data (`isolate.py`).

### 3. What it knows
- [ ] Notes on how the person likes to work, across notebooks (`remember`, `forget`).
- [ ] What the person says about the data, recorded (`record_decision`): which column is the patient, what a column means.
- [ ] Whether two datasets share patients (`_inquiry/cohorts.py`).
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
- [ ] Commands, files and Python environments on this computer (`computer.py`). Owner to decide: it reaches beyond the notebook.

### 7. Retiring the app
- [ ] `scimappro` and `biocognia` open the notebook. `plexora --start scimap` exists; the SCIMAP Pro name, logo and installer do not.
- [ ] Existing workspaces open as notebooks, or are kept readable.
- [ ] Plexora and SCIMAP Pro depend on the `biocognia-intelligence` package; SCIMAP Pro's web search (`ddgs`) reaches a Plexora install only through it. Move both before removing it.
- [ ] `biocognia connect`, `doctor`, `list` and the Tools menu's product states have a home.
- [ ] Which licence pays for plans; whether SCIMAP Pro Starter includes the notebook.
- [ ] The skill-improvement loop (`_harness/improve`): keep in SCIMAP Pro or drop.
