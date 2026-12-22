// Step 3, review: the ROI section's tree (regions, then cells by reason, with counts);
// filled dot = left out, ring = kept and flagged; a click on "In debris or foreign
// object" frames its cells; the debris region's menu (approve as exclude / warn, trace, delete);
// Strictness. Narration f01-f05.
const small = UI.rowStarts("k:seg_small");
const debrisCells = UI.rowStarts("k:region:debris");
const region = UI.rowStarts("r:");
PV.story({
  duration: 35.0, hd: true,
  stepCards: [[0, 2.4, "Step 3", "Review the findings"]],
  async setup(h) {
    await UI.channels(h, [HOECHST], 0); UI.imageCardFolded();
    for (const k of ["stain", "blur", "art", "seg"]) UI.section(k, false);
    UI.section("roi", false);
  },
  tracks(s) { UI.cellMode("outlines"); },
  hud: hud(LABEL, N, [[0.4, 3, CH[3]]], 35.0),
  // low enough that the region menu (to Delete region…) stays in frame
  screenPoses: { TREE: [300, 740, 1.6] },
  screenCam: [[0, "F"], [2.4, "F"], [3.2, "TREE"], [15.4, "TREE"], [16.2, "F"], [19.4, "F"], [20.2, "TREE"], [35.0, "TREE"]],
  imagePoses: { whole: PLACES.whole },
  // "free" from the click on: the app frames the cells itself
  imageCam: [[0, "whole"], [14.4, "free"]],
  voice: [[0.3, "f01"], [8.0, "f02"], [14.0, "f03"], [20.0, "f04"], [28.6, "f05"]],
  cues: [
    [2.2, { do: "cursor", show: true }],
    ...PV.tap(2.6, UI.fold("roi"), { move: 1.0 }),
    [0.6, { do: "call", fn: () => UI.showRegions() }],
    [3.8, { do: "call", fn: () => UI.showRegions() }],
    [4.0, { do: "call", fn: () => UI.treeOpen() }],
    [4.4, { do: "ring", sel: UI.tree, dur: 3.2 }],
    // "A filled dot leaves those cells out. A ring keeps them, flagged."
    [8.4, { do: "move", to: () => debrisCells()?.querySelector(".qc-row-swatch"), dur: 0.9 }],
    [8.6, { do: "ring", sel: debrisCells, dur: 2.4, focus: false }],
    [11.2, { do: "move", to: () => small()?.querySelector(".qc-row-swatch"), dur: 0.9 }],
    [11.4, { do: "ring", sel: small, dur: 2.4, focus: false }],
    // "Click a reason to frame its cells on the image."
    ...PV.tap(14.2, UI.label(debrisCells), { move: 0.6 }),
    [16.6, { do: "move", to: [1150, 560], dur: 1.0 }],
    // "Every finding has a menu..."
    ...PV.tap(20.2, UI.more(region), { move: 1.0 }),
    [21.8, { do: "ring", sel: UI.menu, dur: 5.6, focus: false }],
    [22.6, { do: "move", to: UI.menuItem("Approve as warn"), dur: 0.8 }],
    [24.4, { do: "move", to: UI.menuItem("Trace outline"), dur: 0.6 }],
    [25.8, { do: "move", to: UI.menuItem("Delete region"), dur: 0.6 }],
    key(27.7, "Escape", "esc"),
    // "Strictness sets how much it takes to leave cells out."
    [28.8, { do: "ring", sel: UI.strictness, dur: 4.6 }],
    [29.0, { do: "move", to: UI.preset("lenient"), dur: 0.8 }],
    [30.6, { do: "move", to: UI.preset("standard"), dur: 0.6 }],
    [31.6, { do: "move", to: UI.preset("strict"), dur: 0.6 }],
  ],
});
