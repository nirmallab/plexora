// Part 2, chapter 1: why CD68 needs the classifier (its threshold, about where Auto
// puts it, outlines the cells the macrophages wrap around), the cog -> Single Cell
// Classifier, the wand (40 + 40 examples, train, call every cell: a real job, cut
// with a wait), reading the calls and a hover card. Narration l01-l05.
// UI: #gating_mode_button, #clf_run_button, #clf_summary.
const HOVER = [1568, 1089];                     // a cell the wand calls positive, with its own CD68
PV.story({
  duration: 39.4, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    await UI.channels(h, [HOECHST, ["CD68", "#ff2b2b", [454, 1500]]], 1);
    await UI.gate(h, "CD68", [6.06, full(h, "CD68")]);
    UI.outlines(h);
    UI.imageCardOpen(false);
  },
  hud: hud(P2, 4, [[0.4, 1, "Train on examples"]], 39.4),
  screenPoses: { PANEL: [600, 420, 1.6] },
  screenCam: [[0, "F"], [10.6, "F"], [11.6, "PANEL"], [19.6, "PANEL"], [20.6, "F"], [24.5, "F"], [25.3, "PANEL"],
              [28.6, "PANEL"], [29.4, "F"]],
  imagePoses: { whole: [1033, 1033, 3110], field: CLF.FIELD },
  imageCam: [[0, "whole"], [0.8, "whole"], [3.4, "field"]],
  voice: [[0.4, "l01"], [10.4, "l02"], [16.8, "l03"], [24.4, "l04"], [33.4, "l05"]],
  cues: [
    [0, { do: "cursor", show: true }],
    [1.0, { do: "move", to: [1250, 600], dur: 1.2 }],
    [5.2, { do: "move", to: UI.cell(1417, 1112), dur: 1.0 }],
    [7.0, { do: "move", to: UI.cell(1447, 998), dur: 0.9 }],
    // "Press the cog, and switch the card to Single Cell Classifier."
    ...PV.tap(12.4, "#gating_mode_button", { move: 0.9 }),
    ...PV.tap(14.2, UI.menuItem("Single Cell Classifier"), { move: 0.6, ring: false }),
    // the wand: pick, train, call every cell (a real run, cut)
    ...PV.tap(17.6, "#clf_run_button", { move: 0.9 }),
    [19.1, { do: "wait", until: () => /Positive cells/.test(document.querySelector("#clf_summary")?.textContent || "")
             && !/…/.test(document.querySelector("#clf_status")?.textContent || ""), label: "Training", max: 120 }],
    [20.6, { do: "move", to: [1250, 640], dur: 1.0 }],
    // "Positive cells are outlined in white. Amber cells are uncertain"
    [25.4, { do: "ring", sel: "#clf_summary", dur: 3.0 }],
    // "Hover over a cell to see its score"
    [33.4, { do: "move", to: UI.cell(...HOVER), dur: 1.1 }],
  ],
});
