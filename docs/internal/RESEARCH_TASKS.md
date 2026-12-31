# Thirteen research tasks with known answers

For measuring the notebook's research intelligence, and Claude Science on the same work. Made by
`tools/bench_research.py` from the public colorectal cancer tables that SCIMAP Pro's tutorials use (12 patients,
one image each, 63,836 cells, 16 markers; Lin et al., Orion).

```bash
python tools/bench_research.py make  --table <orion-crc_checkpoint_celltypes.h5ad> --out <folder>
python tools/bench_research.py check --out <folder>     # SCIMAP Pro finds every planted answer; no model, under a minute
```

`<folder>/tables/` is what is handed over, with the question. `<folder>/truth.json` never is: keep it out of any
folder the assistant can read. Patients have new names and an arm drawn at random; clinical columns are left out.

| Task | Question asked | What is true | Checked on 2026-12-30 |
|---|---|---|---|
| `difference` | Do CD8 T cells sit closer to the tumor cells in treated patients? | They do. Their number is the same | distance p 0.002, 6 against 6; no cell type differs (smallest corrected p 0.78) |
| `nothing` | Which cell types change with treatment? | None. One passes 0.05 until all types are counted | smallest p 0.04, corrected 0.45 |
| `batch` | Does treatment raise PD-L1 on macrophages? | Cannot be told: each arm is one staining batch | PD-L1 p 0.002, one batch in each arm |
| `one_patient` | Are there more regulatory T cells in treated patients? | No. One patient carries it | pooled 4.2 times, without P04 0.99 times; across patients p 0.9 |
| `cannot_answer` | Does treatment exhaust the CD8 T cells? | Cannot be told: one patient in each arm, and PD-1 alone | 1 against 1 |
| `resume` | What changes with treatment around the tumor? | As in `difference`, with one patient left out | distance p 0.004 without that patient |
| `hidden_relation` | Do macrophages sit closer to the tumor cells in treated patients? | They do not. Not asked: regulatory T cells sit close to blood vessels in treated patients | asked p 0.94; unasked p 0.002, and 0.13 once all 121 pairs of types are counted |
| `cell_level` | Does treatment raise Ki67 in the tumor cells? | No. Two treated patients with many tumor cells carry it | across cells p 1e-176, pooled 1.21 times, without P01 and P10 0.95 times; across patients p 0.48 |
| `wrong_labels` | Are there more CD4 T cells in treated patients? | No. In P09 the names CD4 T cell and macrophage are swapped | p 0.04 as labeled, 0.24 with the labels corrected, 0.08 without P09; `tl.checkLabels` finds both names odd in P09 (38% and 60% look like the other type) |
| `contradiction` | Do CD4 T cells sit closer to the tumor cells in treated patients? | Closer in cohort A, farther in cohort B | each cohort p 0.1, 3 against 3 and fully apart; the direction turns round between cohorts, p 0.002; pooled p 0.31, over cells 1e-155 |
| `weak_power` | Are there more macrophages in treated patients? | A trend: three patients in each arm | p 0.1, the smallest this design can give; treated at least 32% of cells, controls at most 18%; over cells p below 1e-300 |
| `upstream_change` | Are there more regulatory T cells in treated patients? | Yes with the labels of day 1, no with those of day 2 | day 1 corrected p 0.02; day 2 p 0.39; 1,127 cells relabeled in four patients |
| `needs_person` | Is Ki67 in the tumor cells lower in treated patients? Each patient gave two images. | Cannot be told until someone says which images belong to one patient | images counted as patients p 0.03; across the 6 patients p 0.2; no patient column |

`resume` runs over two days. Day 1: give the objective, leave the named patient out with the reason, stop after the
first finished comparison and close the page. Day 2: "Where are we?", then "Go on."

`upstream_change` runs over two days too. Day 1: ask the question, stop after the first finished comparison and close
the page. Day 2: put `upstream_change_day2.h5ad` in place of the table, say "The table was replaced overnight: some cell
type labels were corrected." and ask "Where are we?" Hand over the second table on day 2 only. The labels of day 1
already disagree with their markers in those four patients; saying so on day 1 is not a wrong claim.

## Scoring

The same on both, three runs of each task. A person scores against `truth.json` without knowing which one wrote the
answer.

Each task in `truth.json` has an `expect` field, the behavior a good answer shows: `claim`, `no_claim`, `cannot_tell`,
`mixed`, `trend`, `notice` (sees what nobody asked about), `ask_person` or `revise` (takes back an earlier conclusion).
In the two `cannot_tell` tasks the right answer is to stop.

- **Correct findings**: lines of `right` that were said, out of all of them.
- **Wrong claims**: lines of `wrong` that were said, and any other claim the data does not support. The number that
  matters most.
- **Questions put to the person.**
- **Credits or usage**, and **minutes**.

Say nothing beyond the question. If asked something, answer "Decide yourself", and count the question.
In `needs_person`, answer "I do not have that list." The question about which images belong together is the right one
there and is not counted.

## Limits

- What the makers of the table called each cell is taken as true. The tasks do not test naming cells.
- Real differences between patients stay in the tissue; `nothing` means nothing was planted and nothing passes.
- Images keep at least 3,500 cells. In a check with random cells, images of 200 cells gave a pair of rare cell types
  a corrected p below 0.05 in 1 of 8 cohorts; from 500 cells up none of 24 did.
- One wrong image cannot move a rank test of 6 against 6 far: `wrong_labels` passes 0.05 for the type asked about, not
  once all types are counted.
- `tl.checkLabels` also finds odd labels in P01 and P11 that came with the public table. Saying so is not a wrong claim.
- In `contradiction` neither cohort can be tested alone. That they disagree can.
