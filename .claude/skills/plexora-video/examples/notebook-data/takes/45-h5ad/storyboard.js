// Step 3: an AnnData file. New notebook's start page (?new=1); the .h5ad's path is typed; Found
// says AnnData, its cells and columns, "becomes a project"; Create notebook is pressed, not sent
// (prep.mjs tables h5). Narration h01-h02.
const H5 = "/Users/Shared/PlexoraNotebookData/AnnData/example.h5ad";
PV.story({
  duration: 15.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 15.6, 2.4),
  stepCards: [[0, 2.4, "Step 3", "An AnnData file"]],
  screenPoses: { CARD: [960, 600, 1.75] },
  screenCam: [[0, "F"], [2.4, "F"], [3.0, "CARD"], [14.8, "CARD"], [15.6, "CARD"]],
  voice: [[0.3, "h01"], [6.8, "h02"]],
  captions: [[7.2, 13.4, "An AnnData file: features and metadata are already apart"]],
  cues: [
    [2.4, { do: "cursor", show: true }],
    ...PV.tap(2.6, UI.path, { move: 0.8 }),
    [3.9, { do: "type", text: H5, cps: 30 }],
    [5.8, { do: "wait", until: () => !!document.querySelector(".sm-start-found .sm-start-table"), label: "the file is read", max: 60 }],
    [6.2, { do: "move", to: off(() => document.querySelector(".sm-start-found .sm-start-table-meta"), 0, 36), dur: 0.9 }],
    [7.4, { do: "ring", sel: () => document.querySelector(".sm-start-found .sm-start-table"), dur: 2.6, focus: false }],
    [10.4, { do: "ring", sel: () => document.querySelector(".sm-start-found-head .sm-start-quiet"), dur: 2.0 }],
    ...PV.tap(12.6, UI.foundGo, { move: 0.9, press: true }),
  ],
});
