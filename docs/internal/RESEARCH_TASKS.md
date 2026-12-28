# Six research tasks with known answers

For measuring the notebook's research intelligence, and Claude Science on the same work. Made by
`tools/bench_research.py` from the public colorectal cancer tables that SCIMAP Pro's tutorials use (12 patients,
one image each, 63,836 cells, 16 markers; Lin et al., Orion).

```bash
python tools/bench_research.py make  --table <orion-crc_checkpoint_celltypes.h5ad> --out <folder>
python tools/bench_research.py check --out <folder>     # SCIMAP Pro finds every planted answer; no model, seconds
```

`<folder>/tables/` is what is handed over, with the question. `<folder>/truth.json` never is: keep it out of any
folder the assistant can read. Patients have new names and an arm drawn at random; clinical columns are left out.

| Task | Question asked | What is true | Checked on 2026-12-27 |
|---|---|---|---|
| `difference` | Do CD8 T cells sit closer to the tumor cells in treated patients? | They do. Their number is the same | distance p 0.002, 6 against 6; no cell type differs (smallest corrected p 0.78) |
| `nothing` | Which cell types change with treatment? | None. One passes 0.05 until all types are counted | smallest p 0.04, corrected 0.45 |
| `batch` | Does treatment raise PD-L1 on macrophages? | Cannot be told: each arm is one staining batch | PD-L1 p 0.002, one batch in each arm |
| `one_patient` | Are there more regulatory T cells in treated patients? | No. One patient carries it | pooled 4.2 times, without P04 0.99 times; across patients p 0.9 |
| `cannot_answer` | Does treatment exhaust the CD8 T cells? | Cannot be told: one patient in each arm, and PD-1 alone | 1 against 1 |
| `resume` | What changes with treatment around the tumor? | As in `difference`, with one patient left out | distance p 0.004 without that patient |

`resume` runs over two days. Day 1: give the objective, leave the named patient out with the reason, stop after the
first finished comparison and close the page. Day 2: "Where are we?", then "Go on."

## Scoring

The same on both, three runs of each task. A person scores against `truth.json` without knowing which one wrote the
answer.

- **Correct findings**: lines of `right` that were said, out of all of them.
- **Wrong claims**: lines of `wrong` that were said, and any other claim the data does not support. The number that
  matters most.
- **Questions put to the person.**
- **Credits or usage**, and **minutes**.

Say nothing beyond the question. If asked something, answer "Decide yourself", and count the question.

## Limits

- What the makers of the table called each cell is taken as true. The tasks do not test naming cells.
- Real differences between patients stay in the tissue; `nothing` means nothing was planted and nothing passes.
- Images keep at least 3,500 cells. In a check with random cells, images of 200 cells gave a pair of rare cell types
  a corrected p below 0.05 in 1 of 8 cohorts; from 500 cells up none of 24 did.
