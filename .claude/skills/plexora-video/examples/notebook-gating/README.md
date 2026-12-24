# Cell types by gating (narrated tutorial)

Video 4 of the notebook series (1 `../notebook-tour`, 2 `../notebook-data`, 3 `../notebook-quality`, 5
`../notebook-clustering`). This folder rebuilds it from nothing with the skill's kit (`../../kit`). Re-run it after a
UI change. When a control moves, fix its selector in `ui.js` or in the take's storyboard.

```bash
PLEXORA_DEMO_ORION=<Orion tutorial bundle> PLEXORA_PYTHON=<plexora env python> [PV_SCIMAPPRO=<a newer SCIMAP Pro>] \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --scenes-only --no-join   # side by side with --apps-only --no-join, then --join-only
  bash build.sh <work dir> --only 60-result      # re-record a take, then join
```

The output goes in the work dir: `Plexora-Notebook-Gating-1080p.mp4`, a `-720p.mp4` send copy, and a `.vtt` of
the narration. One build at a time per work dir: two joins at once cut each other's file short.

"Combine with their types" needs SCIMAP Pro a53a8da or later. Until a release has it, point `PV_SCIMAPPRO` at a
checkout.

The video is 6:48. Chapters: 0:23 Add Gate on the data, 0:39 log normalization, 0:54 CD3, 1:15 CD163, 1:45 the next image, 2:12 finish in the notebook, 2:46 the knowledge base, 3:31 cell types, 4:18 your own type, 4:49 spillover, 5:19 the result, 6:19 the tissue.

## Story

Gate on the image, one image after the other, as people do it: the gates come along to the next image and are
fine-tuned there. The notebook fills in what is left. The cell types start from the ready-made ones, and are changed.

| Take | Chapter | What happens | Voice | State |
|---|---|---|---|---|
| 00-intro | (scene) | One real cell read marker by marker: CD45, CD3, CD4. | a01-a03 | |
| 10-gate | 1 Add the gates | Gate on the data added; Gate on the image pressed. | b01-b02 | A |
| 20-setup | 1 | The values are raw: log normalization on. | b03 | A |
| 22-cd3e | 2 Gate on the image | A clear marker: Auto, outlines against stain. | c01-c03 | B |
| 24-cd163 | 2 | A harder one: Auto stops at the bright macrophages, the gate comes down for the faint ones. | c04-c07 | B |
| 27-next | 2 | The rest of the panel, then N. | n01 | C |
| 28-carried | 2 | CRC_06: twelve gates carried over; CD3 is dimmer here, so its gate comes down. Done. | n02-n04 | C |
| 30-data | 3 Finish in the notebook | Auto gate the four markers left; CD45RO in CRC_27 dragged to the dip; Apply gates. | d01-d05 | D |
| 45-kb | 4 The knowledge base (scene) | The graph as it ships, the papers, the setting, what the panel cannot see. | e01-e05 | |
| 50-celltypes | 5 Cell types | Colon, colorectal cancer, the matches; Automatic, a type's rule and paper; Custom with a subtype for dividing tumor cells, the library, Run. | f01-f10 | E |
| 55-conflict | 5 (scene) | A T cell with a tumor cell's keratin. | g01-g04 | |
| 60-result | 6 Check the result | The heatmap, Check these, and the CD45 gate behind it. | h01-h06 | F |
| 64-again | 6 | The missing types are back; likely calls combined. | (h06), i01 | G |
| 80-tissue | 6 | View in tissue, on CRC_37. | (i01), i02-i03 | H |
| 90-end | (scene) | The three things to remember, then the logo card. | z01 | |

## State between takes

`state.sh` makes state A (thirteen images linked, the quality step applied), `states.sh` the rest, each through the
app's own screens; `snap.sh` saves and loads them. So a take that runs something for real can be filmed again.

`snap.sh` also keeps the notebook's results folder, and the scratch home's `spatialbridge` record of what each step
wrote. Without them, a step loaded from an earlier state reads "Needs fixing: changed by another notebook".

## Facts on screen

Thirteen crops of the public Orion colorectal cancer images, 75,862 cells, 16 markers. `gates.json` holds the
reviewed gates of twelve markers in each image. PD-1, PD-L1, Ki67 and CD45RO are left to Auto gate.

- CRC_04's CD163: Auto 6.21, by hand 5.68. CRC_06's CD3e: carried over at 6.22, by hand 5.98.
- `fix.json`: the gates corrected after the first result. CRC_39 is a lymphoid follicle; its CD45 gate at 7.0 cuts
  into the immune cells, so T cells, B cells and macrophages could not be called there. At 6.6 T and B cells are.
- Two notes stay after the correction, and are left on screen: CD163 in CRC_16 and CD68 in CRC_39.

The knowledge base's numbers are read from the `biocognia_markers` package as it ships (`scenes/make_assets.py`,
`shipped()`): 911 markers, 146 families, 354 states, 4,505 evidence entries, over 2,400 papers.

## Traps found while filming

- A native range drag dies when the recorder takes its screenshot; `slide()` in `ui.js` carries the handle.
- `biocognia_markers.load()` adds a machine's own markers. Use `shipped()` for numbers and pictures.
- Pressing N for real leaves the page and stops the recorder. The take shows its keycap; opening the next image
  carries the gates over just the same.
- A step that opens or finishes moves the page. Let the `wait` cue scroll to the place (`toGate` in 60-result), or a
  click aimed at the old place misses.
