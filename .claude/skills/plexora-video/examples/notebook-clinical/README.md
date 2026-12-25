# Outcomes and survival (narrated tutorial)

Video 8 of the notebook series: what happened to the patients. Association with outcome (yes or no) and Survival (how
soon), on cell types and neighborhoods, then whether it is the cells at all (sample groups, Adjusted for). This folder
rebuilds it with the skill's kit (`../../kit`). Re-run it after a UI change. When a control moves, fix its selector in
`ui.js` or in the take.

```bash
PLEXORA_PYTHON=<plexora env python> [PV_SCIMAPPRO=<a newer SCIMAP Pro>] \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --scenes-only --no-join   # side by side with --apps-only --no-join, then --join-only
  bash build.sh <work dir> --only 52-curves      # re-record a take, then join
```

It starts where the last video ended: its demo folder (`/Users/Shared/PlexoraCompare`) and its states N and VN. Build
`../notebook-compare` in the same work dir first, or link its `snaps`, `home` and `lic`. Needs a SCIMAP Pro with sample
groups in Survival (after 0.1.47). Port 8797.

Length 6:04. Chapters: 0:33 what happened, 1:05 yes or no, 2:02 spatial results, 2:24 how soon, 4:07 is it the cells,
5:14 what you can say.

## Story

Pick your question first. Ask what else could explain it. Then check it in new patients.

| Take | Chapter | What happens | Voice | State |
|---|---|---|---|---|
| 00-intro | (scene) | 33 patients: 23 came back, 12 died. Two ways to ask. | a01-a04 | |
| 10-sheet | 1 What happened | The outcomes imported in Sample details; time, event, "censored". | b01-b03 | N |
| 20-assoc | 2 Yes or no | Association with outcome: Recurred, each patient once, yes. | c01-c02 | O |
| 22-sep, 24-samples | 2 | Separation, read against a coin toss; the patients behind CD8 T cells. | c03-c05 | P1 |
| 30-nbh | 3 Spatial results | The B cell and CD4 T cell neighborhood passes. | d01 | P2 |
| 32-clear, 34-back | 3 | It, in pink, in a patient of each outcome. | d02-d03 | VN |
| 40-time | (scene) | 26 days and 4 years, both a yes; a no followed for 204 days. | e01-e03 | |
| 50-surv | 4 How soon | Survival: the time and the event. | f01 | P2 |
| 52-curves | 4 | The curves: steps, ticks, halves, the numbers under them. | f02-f04 | P3 |
| 54-ratios | 4 | Hazard ratios: CD8 T cells 0.42, p 0.052. | f05-f06 | P3 |
| 60-group, 61-mmr | 5 Is it the cells? | A curve for each repair status. | g01-g02 | P3, P4 |
| 62-puzzle | 5 (scene) | The T cells, or the repair? | g03 | |
| 64-adjust, 66-adjusted | 5 | Adjusted for MMR: 0.54, p 0.2. | g04-g06 | P3, P5 |
| 70-death | 6 What you can say | Time to death: nothing passes, 12 deaths. | h01 | P6 |
| 75-claim | 6 (scene) | What may be said; the line that moves until p looks good. | h02-h03 | |
| 90-end | (scene) | The three things to remember, then the logo card. | z01 | |

## State between takes

`outcomes.py` writes the patient sheet with outcomes. `states.sh` makes O and P1 to P6 from N through the app's own
steps; `snap.sh` saves and loads them.

## Facts on screen

- 33 patients, 23 recurred, 12 died. Recurrence from 26 days (P07) to 1,481 (P31); P40 followed for 204 days.
- Recurred, yes or no: B cell 0.85 and CD8 T cell 0.83, adjusted p 0.019 both, 2 of 11. Neighborhoods: B cell + CD4 T
  cell 0.84, 0.017, 1 of 8.
- Time to recurrence, per SD: CD8 T cell 0.42 (0.23 to 0.76), adjusted p 0.052; none of 11. Halves: half of the low
  back by day 314, of the high by day 1,481; 1 of the low still followed after 1,000 days.
- MMR: 0 of 5 dMMR recurred, 23 of 28 pMMR. CD8 T cells: 7.1% of cells in dMMR, 1.9% in pMMR (medians).
- Adjusted for MMR: CD8 T cell 0.54, adjusted p 0.2. Death: none of 11, 12 events.
- 75-claim: the log-rank p of splitting the 33 at each place, uncorrected: 0.0017 at the best, 0.17 at a poor one.

## Traps found while filming

- The published clinical file's `PFSCensor` and `OSCensor` are 1 when the event did NOT happen.
- A step's settings open in the state of the step: Adjusted for is under More settings, one column per press.
- The viewer holds one project at a time: open the images one after another, never side by side.
- A picker of several columns (Adjusted for) runs off the bottom of a close shot: move the camera down to it first.
- Sample details loads for half a second after its press: the `wait` cue comes right after the press, not later.
