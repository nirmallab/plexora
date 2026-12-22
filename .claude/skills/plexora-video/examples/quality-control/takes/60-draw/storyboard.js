// Step 4, mark what the checks miss: the bright arc no check flagged. Add ROIs -> the
// picker (QC's five categories) -> Tissue / acquisition artifact; the draw bar's freehand
// tool; a real drag round the arc (ARC); Done. The region joins the tree, its cells left
// out. Narration g01-g04.
// ARC (a closed ring) begun at its left-side point, and closed there
const RING = [...ARC.slice(3, -1), ...ARC.slice(0, 4)];
PV.story({
  duration: 28.0, hd: true,
  stepCards: [[0, 2.4, "Step 4", "Mark what they miss"]],
  async setup(h) {
    await UI.channels(h, [HOECHST], 0); UI.imageCardFolded();
    for (const k of ["stain", "blur", "art", "seg"]) UI.section(k, false);
    UI.section("roi", true);
  },
  tracks(s) { UI.cellMode(s < 22.4 ? "none" : "outlines"); },
  hud: hud(LABEL, N, [[0.4, 4, CH[4]]], 28.0),
  screenPoses: { PANEL: [300, 520, 1.6], BAR: [1150, 110, 1.9] },
  screenCam: [[0, "F"], [6.6, "F"], [7.4, "PANEL"], [12.8, "PANEL"], [13.4, "BAR"], [15.0, "BAR"], [15.8, "F"], [28.0, "F"]],
  imagePoses: { whole: PLACES.whole, arc: PLACES.arc, draw: [1560, 640, 2000] },
  // drawing: wide enough that the arc's top (y 40) sits below the draw bar
  imageCam: [[0, "whole"], [2.0, "whole"], [3.6, "arc"], [13.4, "arc"], [15.0, "draw"], [28.0, "draw"]],
  voice: [[0.3, "g01"], [7.0, "g02"], [13.4, "g03"], [21.2, "g04"]],
  cues: [
    [2.4, { do: "cursor", show: true }],
    // "Say you judge this bright arc to be an artifact."
    [3.8, { do: "move", to: UI.at(1380, 330), dur: 0.9 }],
    [4.8, { do: "move", to: UI.at(1390, 900), dur: 1.4 }],
    // "Press Add ROIs, and say what you are marking."
    ...PV.tap(7.1, UI.addRoi, { move: 0.9 }),
    [8.6, { do: "ring", sel: UI.menu, dur: 3.4, focus: false }],
    ...PV.tap(11.4, UI.menuItem("Tissue / acquisition artifact"), { move: 0.6 }),
    // "Pick freehand, and draw round it."
    ...PV.tap(13.5, UI.drawTool("freehand"), { move: 0.7 }),
    // starts on the arc's left side, once the screen camera is back (15.8): a target read
    // mid-zoom is a stale page point
    ...drag(16.0, UI.at(...RING[0]), RING.slice(1).map((p) => UI.at(...p)), { move: 0.7, carry: 4.0 }),
    // "Press Done. The cells inside are now left out..."
    ...PV.tap(21.2, UI.drawDone, { move: 0.9 }),
    [23.4, { do: "move", to: [1100, 640], dur: 1.0 }],
  ],
});
