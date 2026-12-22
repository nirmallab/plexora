// Step 5, what QC does and what leaves it: a cell inside the hand-drawn region hovered
// (its card says Excluded and why); the Tissue / acquisition cells' menu with "Counts
// toward exclusions" (pointed at, not changed); the download menu (cells, regions,
// provenance, findings) and "Save into CSV file…" (pointed at). Narration h01-h02, i01-i02.
const cat = UI.row("q:tissue_acquisition");
PV.story({
  duration: 30.6, hd: true,
  stepCards: [[0, 2.4, "Step 5", "Leave out and export"]],
  async setup(h) {
    await UI.channels(h, [HOECHST], 0); UI.imageCardFolded();
    for (const k of ["stain", "blur", "art", "seg"]) UI.section(k, false);
    UI.section("roi", true);
    UI.treeOpen();
  },
  tracks(s) {
    UI.cellMode("outlines");
    holdHover(s, [[4.4, 9.4, 1395, 640]]);
  },
  hud: hud(LABEL, N, [[0.4, 5, CH[5]]], 30.6),
  screenPoses: { TREE: [300, 640, 1.6], DL: [300, 300, 1.7] },
  screenCam: [[0, "F"], [9.6, "F"], [10.4, "TREE"], [16.6, "TREE"], [17.4, "DL"], [30.6, "DL"]],
  imagePoses: { whole: PLACES.whole, close: PLACES.arcClose },
  imageCam: [[0, "whole"], [1.6, "whole"], [3.2, "close"], [30.6, "close"]],
  voice: [[0.3, "h01"], [10.0, "h02"], [17.4, "i01"], [24.6, "i02"]],
  cues: [
    // regions start hidden on each load (ui.js showRegions); before the image closes in
    [0.6, { do: "call", fn: () => UI.showRegions() }],
    [2.0, { do: "call", fn: () => UI.showRegions() }],
    [2.4, { do: "cursor", show: true }],
    [3.4, { do: "move", to: UI.at(1395, 640), dur: 0.9 }],
    // "Change your mind about a category? Untick Counts toward exclusions..."
    ...PV.tap(10.4, UI.more(cat), { move: 1.0 }),
    [12.0, { do: "move", to: UI.menuItem("Counts toward exclusions"), dur: 0.7 }],
    [12.2, { do: "ring", sel: UI.menuItem("Counts toward exclusions"), dur: 4.0 }],
    key(16.4, "Escape", "esc"),
    // "...download the result."
    ...PV.tap(17.4, UI.download, { move: 0.9 }),
    [19.0, { do: "ring", sel: UI.menu, dur: 5.0, focus: false }],
    [19.4, { do: "move", to: UI.menuItem("Cells (CSV)"), dur: 0.6 }],
    [20.8, { do: "move", to: UI.menuItem("Regions (GeoJSON)"), dur: 0.6 }],
    [22.2, { do: "move", to: UI.menuItem("Provenance (JSON)"), dur: 0.6 }],
    // "Or save QC's columns straight into the table this image came from."
    [24.8, { do: "move", to: UI.menuItem("Save into"), dur: 0.7 }],
    [25.0, { do: "ring", sel: UI.menuItem("Save into"), dur: 3.6 }],
    key(29.0, "Escape", "esc"),
  ],
});
