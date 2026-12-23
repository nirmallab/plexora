// Step 5: the top bar (scimapWorkspace.js header). The chip's menu (the dataset's images);
// View data (the working file) and ROIs (draw or import), each closed by Escape; Subsets:
// Add a subset, Cell type or cluster -> cell_type -> Immune, Macrophage, CD4 T cell, Treg,
// Add the condition, named "Immune", Done (real: a subset just made is used for analysis at
// once, scimapSubsetSheet.js use(..., {stay})); the sheet's Done; the data picker and the
// chip now say Immune, 11K cells; Image viewer pressed, not sent. Narration i01-i06.
const textEl = (scope, text) => () => [...document.querySelectorAll(scope + " *")]
  .find((e) => e.offsetParent && e.children.length === 0 && e.textContent.trim() === text);
const card = (scope, text) => () => textEl(scope, text)()?.closest("section, .sm-card, [class*=card]");
const row = (re) => vis("button.sbb-checkrow", re);
PV.story({
  duration: 42.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 42.0, 2.4, [[6.2, 42.0]]),
  stepCards: [[0, 2.4, "Step 5", "The top bar"]],
  screenPoses: { CHIP: [330, 260, 1.7], VD: [960, 480, 1.4], ROI: [560, 380, 1.45], ED: [690, 430, 1.35] },
  screenCam: [[0, "F"], [2.4, "F"], [3.0, "CHIP"], [6.0, "CHIP"], [6.6, "F"], [7.6, "F"], [8.2, "VD"], [11.6, "VD"], [12.2, "F"],
              [13.2, "F"], [13.8, "ROI"], [16.6, "ROI"], [17.2, "F"], [19.4, "F"], [20.0, "ED"],
              [33.6, "ED"], [34.4, "F"], [42.0, "F"]],
  voice: [[0.3, "i01"], [6.6, "i02"], [12.2, "i03"], [19.4, "i04"], [28.3, "i04b"], [33.9, "i05"], [39.6, "i06"]],
  cues: [
    [2.4, { do: "cursor", show: true }],
    ...PV.tap(2.5, UI.chip, { move: 0.8 }),
    [4.0, { do: "move", to: off(UI.menuItem("Sample_02"), 20, 0), dur: 0.7 }],
    keycap(5.9, "Escape", "Esc"),
    // View data: the working file
    ...PV.tap(6.4, UI.viewData, { move: 0.8 }),
    [8.4, { do: "ring", sel: card(".sm-workspace", "Cells per image"), dur: 1.4, focus: false }],
    [10.0, { do: "ring", sel: card(".sm-workspace", "Results"), dur: 1.4, focus: false }],
    keycap(11.7, "Escape", "Esc"),
    // ROIs
    ...PV.tap(12.0, UI.rois, { move: 0.8 }),
    [14.0, { do: "ring", sel: UI.btn("Import from external tools"), dur: 1.4 }],
    [15.6, { do: "ring", sel: UI.btn("Start drawing"), dur: 1.4 }],
    [17.0, { do: "ring", sel: "canvas.sm-rg-ink", dur: 1.3, focus: false }],
    keycap(18.7, "Escape", "Esc"),
    // Subsets: a new one, the immune cell types
    ...PV.tap(19.0, UI.subsets, { move: 0.8 }),
    ...PV.tap(20.4, "button.sb-add-first", { move: 0.7 }),
    ...PV.tap(21.8, vis("button.sbb-kind", "Cell type or cluster"), { move: 0.7 }),
    ...PV.tap(23.2, vis("button.sbb-row", /^cell_type/), { move: 0.6 }),
    ...PV.tap(24.5, row(/^Immune/), { move: 0.5, pause: 0.2 }),
    ...PV.tap(25.4, row(/^Macrophage/), { move: 0.4, pause: 0.2 }),
    ...PV.tap(26.2, row(/^CD4 T cell/), { move: 0.4, pause: 0.2 }),
    ...PV.tap(27.0, row(/^Treg/), { move: 0.4, pause: 0.2 }),
    ...PV.tap(28.0, vis("button.sbb-btn", "Add the condition"), { move: 0.6 }),
    ...PV.tap(29.4, "input.sb-card-name", { move: 0.7 }),
    keycap(30.6, "Meta+a", "⌘A"),
    [31.0, { do: "type", text: "Immune", cps: 10 }],
    keycap(31.9, "Enter"),
    ...PV.tap(32.3, vis("button.sbb-btn.is-primary", /^Done$/), { move: 0.7 }),
    // used for analysis at once: the tree's In use, the sheet's Done, the top bar
    [34.4, { do: "ring", sel: () => textEl(".sm-workspace", "In use")()?.closest("[class*=node], [class*=card]"), dur: 1.4, focus: false }],
    ...PV.tap(35.6, "button.sb-done", { move: 0.8 }),
    [36.9, { do: "move", to: [1000, 330], dur: 0.6 }],
    [37.6, { do: "ring", sel: UI.dataPick, dur: 1.2 }],
    [38.6, { do: "ring", sel: UI.chip, dur: 1.0, focus: false }],
    ...PV.tap(39.6, UI.viewer, { move: 0.9, press: true }),
  ],
});
