// Step 2: the tools (the left bar, scimapWorkspace.js paintToolList). The groups; "/" to
// search ("umap"), Escape; a dimmed tool's tooltip (Cell composition: needs cell labels);
// the "Not for this data" fold; Advanced analysis (the library dialog), Escape; "[" hides
// the list and "[" brings it back. Narration c01-c06.
const LIST = () => document.querySelector("aside.sm-sidebar .sm-tools");
const SC = scrollEl(LIST, [[0, 0], [15.0, 0], [15.4, () => LIST().scrollHeight]], 0.9);
PV.story({
  duration: 28.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 28.6, 2.4, [[2.4, 28.6]]),
  tracks(s) { SC(s); },
  stepCards: [[0, 2.4, "Step 2", "The tools"]],
  screenPoses: { TOP: [420, 360, 1.65], LOW: [420, 720, 1.65], DLG: [960, 540, 1.25] },
  screenCam: [[0, "F"], [2.4, "F"], [3.2, "TOP"], [4.4, "TOP"], [5.4, "LOW"], [6.0, "LOW"], [6.6, "TOP"], [10.8, "TOP"],
              [11.6, "LOW"], [20.0, "LOW"], [20.9, "DLG"], [24.0, "DLG"], [24.8, "F"], [28.6, "F"]],
  voice: [[0.3, "c01"], [6.1, "c02"], [11.6, "c03"], [15.6, "c04"], [20.4, "c05"], [24.4, "c06"]],
  captions: [[7.0, 10.6, "/  search  ·  Enter  add  ·  Esc  clear"]],
  cues: [
    [2.4, { do: "cursor", show: true }],
    [2.6, { do: "move", to: [250, 420], dur: 1.0 }],
    [3.4, { do: "ring", sel: UI.group("QC"), dur: 1.2, focus: false }],
    [5.4, { do: "ring", sel: UI.group("Statistics"), dur: 1.2, focus: false }],
    keycap(6.9, "/"),
    [7.4, { do: "type", text: "umap", cps: 9 }],
    [8.4, { do: "ring", sel: UI.tool("umap"), dur: 1.8, focus: false }],
    keycap(10.2, "Escape", "Esc"),
    // a dimmed row: Cell composition needs cell labels; its reason is the tooltip
    [11.8, { do: "move", to: off(UI.tool("composition"), -40, 0), dur: 1.0 }],
    [12.4, { do: "ring", sel: UI.tool("composition"), dur: 2.6 }],
    ...PV.tap(16.2, UI.fold, { move: 0.9 }),
    [17.4, { do: "ring", sel: UI.foldBody, dur: 2.0, focus: false }],
    ...PV.tap(20.4, UI.library, { move: 0.8 }),
    [22.0, { do: "move", to: [1300, 760], dur: 0.9 }],
    keycap(23.6, "Escape", "Esc"),
    [24.4, { do: "move", to: [700, 520], dur: 0.8 }],
    keycap(25.2, "[", "["),
    keycap(27.0, "[", "["),
  ],
});
