// Step 4: the Samples page (File -> Samples...) holds the image just added.
// Then a dataset: New Dataset... -> Browse -> the explorer (opens in the last
// folder; up to PlexoraDemo by its breadcrumb) -> Dataset -> Choose folder;
// Plexora pairs each image in it with its mask and data. Create 3 samples is
// real work (a `wait` cue, not filmed). Open dataset opens another page, so
// its press is the last beat. Everything after the step card is laid out
// from 0 and shifted by D. Narration v13-v16.
// UI it depends on: a.project-card-link, #dataset-create, dialog [data-role="browse"],
// .plx-explorer-crumb, .plx-explorer-name, .plx-explorer-primary ("Choose folder"),
// [data-role="table"], [data-act="primary"] ("Create N samples"), [data-act="open-dataset"].
const name = (n) => () => [...document.querySelectorAll(".plx-explorer-name")].find((e) => e.textContent.trim() === n);
const crumb = (n) => () => [...document.querySelectorAll(".plx-explorer-crumb")].find((e) => e.textContent.trim() === n);
const card = () => document.querySelector('a.project-card-link[href$="/sample_01"]');
const create = '[data-act="primary"]';
const D = 2.4;                       // the step card
const sh = (list) => list.map(([t, ...r]) => [t + D, ...r]);
PV.story({
  duration: 16.8 + D, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  stepCards: [[0, D, "Step 4", "Build a dataset"]],
  screenPoses: { TOP: [760, 300, 1.7], DLG: [960, 545, 1.45], DSB: [960, 545, 1.5] },
  screenCam: [[0, "TOP"], ...sh([[3.2, "TOP"], [4.0, "DLG"], [10.0, "DLG"], [10.6, "DSB"]])],
  voice: [[0.3, "v13"], ...sh([[4.2, "v14"], [10.5, "v15"], [14.1, "v16"]])],
  cues: sh([
    [0.3, { do: "ring", sel: card, dur: 1.8 }],
    [0.6, { do: "cursor", show: true }],
    ...PV.tap(1.8, "#dataset-create", { move: 1.0 }),
    ...PV.tap(4.1, 'dialog [data-role="browse"]', { move: 0.8 }),
    ...PV.tap(5.5, crumb("PlexoraDemo"), { move: 0.8 }),
    ...PV.tap(6.9, name("Dataset"), { move: 0.8 }),
    ...PV.tap(8.3, ".plx-explorer-primary", { move: 0.8 }),
    [9.6, { do: "wait", label: "scan Dataset", max: 300,
            until: () => { const b = document.querySelector(create); return b && !b.disabled && /create/i.test(b.textContent); } }],
    [10.4, { do: "ring", sel: '[data-role="table"]', dur: 3.2, focus: false }],
    ...PV.tap(13.4, create, { move: 0.8 }),
    [14.6, { do: "wait", label: "create 3 samples", max: 900, until: () => !!document.querySelector('[data-act="open-dataset"]') }],
    ...PV.tap(15.0, '[data-act="open-dataset"]', { move: 0.9, press: true }),
  ]),
});
