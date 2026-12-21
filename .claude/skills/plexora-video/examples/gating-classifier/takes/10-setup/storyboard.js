// Part 1, chapter 1: Tools -> Thresholding, the first-open setup (the cell table's
// ID and X/Y columns, markers vs metadata, log normalisation on), Continue.
// This must be the first time Thresholding opens on Sample_01 (build.sh films it
// before any other app take, on a fresh server). Narration b01-b04.
// UI: #navbarToolsDropdown, a[data-tool="gating"], dialog.requirements-modal.
const field = (label) => () => [...document.querySelectorAll("dialog.requirements-modal .requirement-field")]
  .find((f) => (f.querySelector("label")?.textContent || "").trim().startsWith(label));
PV.story({
  duration: 24.5, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) { await UI.channels(h, [HOECHST]); },
  hud: hud(P1, 9, [[0.5, 1, "Set up"]], 24.5),
  screenPoses: { MODAL: [960, 505, 1.3] },
  screenCam: [[0, "F"], [3.6, "F"], [4.6, "MODAL"], [20.9, "MODAL"], [21.9, "F"]],
  imagePoses: { whole: [1033, 1033, 3110] },
  imageCam: [[0, "whole"]],
  voice: [[0.5, "b01"], [3.9, "b02"], [11.9, "b03"], [19.4, "b04"]],
  cues: [
    [0, { do: "cursor", show: true }],
    // "Open Thresholding from the Tools menu."
    ...PV.tap(0.6, "#navbarToolsDropdown", { move: 0.9 }),
    ...PV.tap(2.0, 'a.dropdown-item[data-tool="gating"]', { move: 0.6, ring: false }),
    // "the cell ID, the X and Y coordinates, and which columns are markers"
    [5.4, { do: "move", to: field("Cell ID"), dur: 0.9 }],
    [5.6, { do: "ring", sel: field("Cell ID"), dur: 1.5 }],
    [7.3, { do: "ring", sel: field("X coordinate"), dur: 1.4 }],
    [7.5, { do: "move", to: field("X coordinate"), dur: 0.5 }],
    [8.0, { do: "ring", sel: field("Y coordinate"), dur: 1.4 }],
    [9.3, { do: "move", to: 'dialog.requirements-modal .column-box[data-group="markers"]', dur: 0.8 }],
    [9.5, { do: "ring", sel: 'dialog.requirements-modal .column-box[data-group="markers"]', dur: 2.2 }],
    // "Turn on log normalisation." (and its help, in the tooltip)
    ...PV.tap(12.0, "dialog.requirements-modal .requirement-inline-check input", { move: 0.9 }),
    [13.4, { do: "ring", sel: "dialog.requirements-modal .requirement-inline", dur: 2.4 }],
    [15.6, { do: "move", to: "dialog.requirements-modal .requirement-help", dur: 0.6 }],
    // "Continue, and the gating panel opens."
    ...PV.tap(19.3, 'dialog.requirements-modal [data-action="save"]', { move: 0.8, ring: false }),
    [21.4, { do: "move", to: [1250, 640], dur: 1.0 }],
  ],
});
