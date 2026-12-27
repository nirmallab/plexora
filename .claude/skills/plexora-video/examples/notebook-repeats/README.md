# Several images per patient (narrated tutorial)

Video 25 of the notebook series: can two images of one patient both count? Compare groups with each image counted, then each
patient; Mixed model, which keeps every image; Fold change, which sets one sample beside another. This folder rebuilds it with
the skill's kit (`../../kit`). Re-run it after a UI change. When a control moves, fix its selector in `ui.js` or in the take.

```bash
PLEXORA_PYTHON=<plexora env python> [PV_SCIMAPPRO=<a newer SCIMAP Pro>] \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --scenes-only --no-join   # side by side with --apps-only --no-join, then --join-only
  bash build.sh <work dir> --only 42-diff        # re-record a take, then join
```

It starts from the Compare groups video: its demo folder (`/Users/Shared/PlexoraCompare`) and its state A (cells named). Build
`../notebook-compare` in the same work dir first, or link its `snaps`, `home` and `lic`. SCIMAP Pro 0.1.47 is enough.

## Story

Ten of the 33 patients gave two images, and all five MMR-deficient patients did: count images, and that group is ten. For CD8 T
cells it makes no difference to the answer, and the video says so. Then it shows why it could have: with the labels dealt out
at random, counting images gives twice the false alarms. The one case where the answer changes was looked for, and the voice
says that too. A mixed model keeps every image and knows whose each one is; it does not make more patients.

| Take | Chapter | What happens | Voice | State |
|---|---|---|---|---|
| 00-intro | (scene) | Two images of P34; 33 patients, 43 images; five patients, ten images. | a01-a04 | |
| 20-add, 22-image | 1 Count the images | Compare groups on MMR, Count each = imageid. | b01-b02 | A, C1 |
| 24-patient, 26-same | 2 Count the patients | Count each = patient, run as v2; the answer holds. | c01-c02 | C1, C2 |
| 30-shuffle | 3 Why it matters (scene) | The labels dealt out at random; two images of a patient look alike. | d01-d02 | |
| 34-three | 3 | Three groups: Epithelial passes by image, not by patient. | d03 | G3 |
| 38-base | 4 (scene) | What an average hides, and what a mixed model keeps. | e01 | |
| 40-add, 42-diff, 44-images | 4 Keep every image | Mixed model: added, its differences, its images. | f01-f04 | C2, M |
| 50-which | 5 Which one to use (scene) | One image each or the same number: Compare groups. | g01 | |
| 60-fold, 62-ratio | 6 One sample against another | Fold change, CRC_35 to CRC_35b. | h01-h02 | M, F |
| 75-claim | 7 What you can say (scene) | What may be said, and what may not. | i01-i02 | |
| 90-end | (scene) | The three things to remember, then the logo card. | z01 | |

Length 5:11. Chapters: 0:00 the question, 0:49 count the images, 1:20 count the patients, 1:42 why it matters, 2:11 when the
answer changes, 2:23 what an average hides, 2:46 the mixed model, 3:22 every image, 3:37 which one to use, 3:57 one sample
against another, 4:32 what you can say, 4:57 to remember.

## State between takes

`states.sh` makes C1, C2, G3, M and F from A through the app's own steps (its header says what each holds); `snap.sh` saves and
loads them.

## Facts on screen

`check/shares.py` writes each image's shares from the notebook's data; `check/model.py` holds the numbers against them.

- 33 patients, 43 images, 204,829 cells, 11 types. Two images each: 5 of 5 dMMR patients, 5 of 28 pMMR.
- P34: CD8 T cells are 10.98% of CRC_34 and 12.72% of CRC_34b. P35: 10.57% and 4.88%. P23: 10.77% and 11.17%.
- CD8 T cells, dMMR against pMMR: by image 3.1 times, adjusted p 0.0065 (10 against 33); by patient 3.6 times, adjusted p 0.03
  (5 against 28); mixed model +5.1 points (95% interval +2.4 to +7.8), adjusted p 0.0064.
- "T cell" passes in the mixed model only (+1.0 points, adjusted p 0.018; 0.16 by patient).
- Three groups, Epithelial: adjusted p 0.011 by image, 0.11 by patient. Looked for, and said so. In a mixed model over the
  three groups none of 22 differences passes (Epithelial 0.052).
- 4,000 shuffles of which five patients are dMMR (seed 1), false alarms at 0.05 for CD8 T cells: 11.2% by image, 5.0% by
  patient, 4.6% with the mixed model. Over all 11 types the mean is 7.8%, 4.5% and 4.6%.
- Fold change, CRC_35b against CRC_35: CD8 T cells 0.46 times (4.9% against 10.6%), T cell 2.7 times.
- The mixed model against two independent fits: `statsmodels` (`check/model.py`) and R's `lme4` with REML (`check/lme4.R`)
  give the same effects, errors and p. Kenward-Roger degrees of freedom change no answer.

## Traps found while filming

- Never rebase or edit Python in the checkout while takes record: each take restarts the server from it.
- A tap presses `move` + 0.3 s after its time. A wait placed before that holds for ever: the recorder is still on that frame.
- Two steps of the same name: `nth(-2, ...)` and `nth(-1, ...)` read the one before the last, and the last.
- The Fold change pickers hold 43 images: type to find one, and wait for the list to shorten before the press.
- After a new SUMMARY_VERSION the first look at each step makes its summary again.
- The narration's times come from the pauses in the voice; a new voice moves them.
