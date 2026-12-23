// Step 3, last part: the notebook after a few more steps (prep build: Name groups, UMAP,
// Cell composition, Cell-cell interaction). Collapse all; a click on Cell composition's
// title opens it; the notebook's title renamed (real); Name groups' step menu, View in
// tissue (pressed, not sent: prep view does it before take 45). Narration f01-f04.
const STEPS = () => document.querySelector(".sm-cell[data-cell]")?.parentElement;
PV.story({
  duration: 16.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 16.8, 0),
  screenPoses: { TOP: [960, 300, 1.25], TITLE: [760, 220, 1.6], MENU: [1250, 330, 1.45] },
  screenCam: [[0, "F"], [0.4, "F"], [1.2, "TOP"], [8.4, "TOP"], [9.0, "TITLE"], [12.6, "TITLE"], [13.4, "MENU"], [16.8, "MENU"]],
  voice: [[0.3, "f01"], [4.2, "f02"], [8.9, "f03"], [12.9, "f04"]],
  cues: [
    [0.1, { do: "cursor", show: true }],
    [1.2, { do: "ring", sel: STEPS, dur: 2.4, focus: false }],
    ...PV.tap(4.0, UI.collapseAll, { move: 0.8 }),
    ...PV.tap(6.3, inStep("Cell composition", ".sm-cell-title"), { move: 0.8 }),
    ...PV.tap(8.5, UI.title, { move: 0.8 }),
    keycap(10.0, "Meta+a", "⌘A"),
    [10.5, { do: "type", text: "CRC immune cells", cps: 12 }],
    keycap(12.1, "Enter"),
    ...PV.tap(12.6, UI.menuBtn("Name groups"), { move: 0.7 }),
    ...PV.tap(14.2, UI.menuItem("View in tissue"), { move: 0.8, press: true }),
  ],
});
