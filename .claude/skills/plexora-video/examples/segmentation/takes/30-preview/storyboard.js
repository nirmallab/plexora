// Step 2, Preview: the camera flies to the tumour edge; Preview this view (the real wait
// cut, its length in the caption); the outlines; Nuclei / Cells / Both; Auto-optimize
// tries seed thresholds (cut), the grid, its suggestion taken; Fine-tune named; on to Run.
// Narration d01-d07.
const sq = () => UI.sq()?.state || {};
PV.story({
  duration: 46.0, hd: true,
  async setup(h) { await UI.channels(h, LOOK, 0); },
  stepCards: [[0, 2.4, "Step 2", "Preview a small region"]],
  hud: hud(LABEL, N, [[2.6, 2, "Preview"]], 46.0),
  screenPoses: { TOP: [1600, 300, 1.8], IMG: [900, 560, 1.55], LIST: [1600, 520, 1.8] },
  screenCam: [[0, "F"], [9.6, "F"], [10.2, "TOP"], [13.0, "TOP"], [13.8, "IMG"], [18.0, "IMG"], [18.7, "LIST"],
              [20.0, "LIST"], [20.6, "F"], [46.0, "F"]],
  imagePoses: { whole: WHOLE, edge: EDGE },
  imageCam: [[0, "whole"], [3.6, "whole"], [6.0, "edge"]],
  voice: [[2.7, "d01"], [10.0, "d02"], [14.4, "d03"], [20.6, "d04"], [25.2, "d05"], [32.6, "d06"], [37.8, "d07"]],
  captions: [[13.6, 17.4, () => `Previewed in ${mmss(((sq().previews || [])[0]?.seconds || 0) * 1000 || PV.state.held[0]?.ms || 0)}`],
             [28.4, 31.8, () => `${(sq().optimise?.result?.trials || []).length || "Several"} settings tried`]],
  cues: [
    [0, { do: "cursor", show: true }],
    [3.0, { do: "move", to: [960, 560], dur: 1.2 }],
    [6.6, { do: "ring", sel: vis(".sq-cap-right .sq-pill", "2048"), dur: 2.4, focus: false }],
    ...PV.tap(10.3, UI.hero, { move: 0.9 }),
    [12.8, { do: "wait", label: "preview", max: 900, until: () => (sq().previews || []).length > 0 && !sq().previewing }],
    [13.2, { do: "move", to: [1100, 620], dur: 0.8 }],
    [18.8, { do: "ring", sel: UI.item, dur: 1.8, focus: false }],
    ...PV.tap(20.8, UI.opt("Nuclei"), { move: 0.8 }),
    ...PV.tap(22.2, UI.opt("Cells"), { move: 0.5 }),
    ...PV.tap(23.6, UI.opt("Both"), { move: 0.5 }),
    ...PV.tap(25.8, UI.autoOpt, { move: 0.9 }),
    [27.6, { do: "wait", label: "auto-optimize", max: 1800, until: () => !!document.querySelector(".sq-grid") }],
    [28.2, { do: "move", to: [960, 760], dur: 0.8 }],
    [32.8, { do: "ring", sel: UI.gridSuggested, dur: 2.6, focus: false }],
    [32.7, { do: "move", to: UI.gridSuggested, dur: 0.8 }],
    ...PV.tap(35.6, UI.gridUse, { move: 0.9 }),
    [37.2, { do: "wait", label: "apply", max: 600, until: () => !sq().previewing && !document.querySelector(".sq-grid") }],
    [38.2, { do: "ring", sel: UI.fineTune, dur: 3.0, focus: false }],
    [38.1, { do: "move", to: UI.fineTune, dur: 0.9 }],
    ...PV.tap(43.0, UI.primary, { move: 0.9 }),
  ],
});
