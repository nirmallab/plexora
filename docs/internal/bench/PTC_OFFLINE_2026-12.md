# Scripted tool calls, offline benchmark (2026-12-26)

Question: how much does an analysis cost when the assistant writes one short script that
calls the tools, instead of calling them one at a time?

**Answer: about half.** Over six workflows a script used 62% fewer model calls, 69% fewer
input tokens and cost 48% less than one call per turn. Against a model that already
batches its calls it cost 33% less, and 20% less when the first script fails.

No model was called. A stand-in model followed fixed sequences. Tool calls, compute and
request payloads were real; tokens, latency and price were modelled from recorded sessions.
**Not measured:** how often a live model writes a correct script, picks the right tool, or
reaches the right conclusion.

## Arms

| Arm | What happens |
|---|---|
| single | One tool call per turn |
| batched | Independent calls share a turn |
| plan | `plan_workflow` then `run_plan` |
| program | One `run_program` script |
| retry | The first script fails, the second works |

## Results

Model calls / input tokens / modelled model seconds / cost.

| Workflow | single | batched | plan | program | retry |
|---|---|---|---|---|---|
| W1 QC, cluster, name | 9 / 81,420 / 32 / $0.065 | same | 9 / 98,261 / 33 / $0.079 | 5 / 39,886 / 19 / $0.044 | 6 / 49,837 / 24 / $0.051 |
| W2 composition by group | 9 / 78,441 / 31 / $0.063 | 8 / 69,504 / 28 / $0.059 | 7 / 64,544 / 25 / $0.058 | 5 / 40,847 / 20 / $0.045 | 6 / 51,576 / 26 / $0.055 |
| W3 interaction by group | 7 / 64,870 / 26 / $0.059 | same | 8 / 79,591 / 30 / $0.068 | 5 / 40,287 / 20 / $0.045 | 6 / 50,173 / 26 / $0.054 |
| W4 spatial RNA | 14 / 140,125 / 49 / $0.094 | 12 / 118,080 / 43 / $0.085 | 9 / 106,991 / 34 / $0.089 | 5 / 40,310 / 21 / $0.046 | 6 / 50,682 / 27 / $0.056 |
| W5 resolution sweep | 24 / 258,486 / 84 / $0.149 | 9 / 85,846 / 38 / $0.084 | 21 / 425,920 / 77 / $0.350 | 5 / 40,562 / 20 / $0.046 | 6 / 52,012 / 26 / $0.057 |
| W6 inspect 40 columns | 16 / 138,378 / 54 / $0.091 | 5 / 38,966 / 21 / $0.048 | – | 5 / 37,547 / 18 / $0.042 | 6 / 46,618 / 23 / $0.048 |
| **Total** | **79 / 761,720 / 276 / $0.520** | **50 / 458,686 / 189 / $0.400** | five only | **30 / 239,439 / 118 / $0.268** | **36 / 300,898 / 152 / $0.321** |

On the five workflows a plan can run: plan $0.644, single $0.430, batched $0.352, program $0.226.

After 100,000 tokens of earlier conversation the script saves 59% against single and 38%
against batched.

Every arm left the same results, and every analysis call was journaled.

## Where it does not help

- Independent reads the model already batches (W6): 13% cheaper, level after one failure.
- A single step. The script is overhead.

## In the notebook

`tools/poc_notebook_program.py` runs a script as notebook steps: 3 model calls, 1 approval
that shows the script, 12 inner calls, 4 ordinary steps, all editable and rerunnable.

| Resolution | Clusters | Smallest | Silhouette |
|---|---|---|---|
| 0.2 | 5 | 197 | 0.166 |
| 0.5 | 12 | 55 | 0.128 |
| 1.0 | 18 | 26 | 0.105 |

## Hosted by Anthropic (read, not run)

Results would be sent to Anthropic's container and kept for up to 30 days, and the gateway
rejects the needed content blocks today. The local tool keeps results on the machine.

## Found on the way

- `run_plan` returns the whole plan state. W5 needed 21 calls and 3 compactions. It should return digests.
- Tool results are cut at 60,000 characters even for a script. SCIMAP Pro needs an uncut reader that only scripts can call; the benchmark uses a prototype.
- `scimap_run_step` returns a queued job, so chat spends an extra call waiting. A script waits by itself.
- `tl.compareGroups` with three or more groups measures against the alphabetically first unless told otherwise. The assistant must name the reference.

## Method

- 3.1 characters per token, 205 output tokens of talk per turn, 1.18 s per call plus 0.00896 s per output token, from recorded sessions.
- Prices per million tokens: $2 input, $2.50 cache write, $0.20 cache read, $10 output.
- Compute seconds are in the JSON. The machine was busy, so they are not compared between arms.
- Numbers: `PTC_OFFLINE_2026-12.json`.

```bash
PYTHONPATH=~/softwares/biocognia/spatialagents-ptc/src \
  ~/miniconda3/envs/plexora/bin/python tools/bench_ptc.py --all --jobs 4 --timeout 300 --out <folder>
```

The benchmark scripts were removed with SCIMAP Pro's harness on 2026-12-31; they are in git history before that.
