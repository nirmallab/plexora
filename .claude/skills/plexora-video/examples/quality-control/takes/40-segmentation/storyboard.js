// Step 2, Segmentation: Run (a real wait, cut), Under / Over; the Cell size tab (Large,
// Small, Irregular); then on the tissue, a close-up where a large and an irregular label
// sit (cells 1034,1115 and 924,948), outlined in their own colours. Narration e01-e02.
PV.story({
  duration: 21.0, hd: true,
  async setup(h) {
    await UI.channels(h, [HOECHST], 0); UI.imageCardFolded();
    UI.section("stain", false); UI.section("roi", false); UI.section("seg", false);
  },
  tracks(s) { UI.cellMode(s < 13.0 ? "none" : "outlines"); },
  hud: hud(LABEL, N, [[0.4, 2, CH[2]]], 21.0),
  screenPoses: { PANEL: [300, 460, 1.75] },
  screenCam: [[0, "F"], [0.5, "F"], [1.2, "PANEL"], [12.6, "PANEL"], [13.4, "F"], [21.0, "F"]],
  imagePoses: { whole: PLACES.whole, cells: [985, 1035, 760] },
  imageCam: [[0, "whole"], [13.2, "whole"], [15.0, "cells", 1.3], [21.0, "cells"]],
  voice: [[0.4, "e01"], [8.2, "e02"]],
  captions: [[5.0, 8.4, () => `Segmentation · checked in ${UI.secs("segmentation")}`]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(0.8, UI.run("seg"), { move: 1.0 }),
    [2.4, { do: "wait", label: "Segmentation QC", max: 300,
            until: () => document.querySelector("#qc_tool_seg")?.getAttribute("data-state") === "done"
              && /%/.test(document.querySelector("#qc_seg_summary")?.textContent || "") }],
    [2.5, { do: "call", fn: UI.runTime("segmentation") }],
    [2.6, { do: "call", fn: () => UI.section("seg", true) }],
    // "...cells merged together, or split in two. Very few here."
    [4.6, { do: "ring", sel: UI.segRows("errors"), dur: 3.0 }],
    // "Cell size flags cells much larger, smaller, or more ragged than the rest of the mask."
    ...PV.tap(8.2, UI.segTab("size"), { move: 0.9 }),
    [10.0, { do: "ring", sel: UI.segRows("size"), dur: 2.6 }],
    [13.6, { do: "move", to: [1150, 700], dur: 1.0 }],
    [16.4, { do: "move", to: UI.at(1080, 1150), dur: 1.2 }],
  ],
});
