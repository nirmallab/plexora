// Part 2 card, then step 5: the segmentation mask. The image camera goes in
// close on the tumour edge so the outlines land on cells you can see (the
// tour's one "wow"); Outlines, Filled, None, Outlines again, then T twice.
// Narration v14-v16.
// UI: #cell_display_control, #cell_mode_outlines / _filled / _none; T (imageViewer.js).
const LOOK = [HOECHST, ["AF1", null, null, false], ["CD31", null, null, false],
              ["CD45", "#ff2b2b", [2000, 5200]], ["CD68", null, null, false], ["Pan-CK", "#2ee86b", [200, 3800]]];
PV.story({
  duration: 16.4, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    await UI.channels(h, LOOK, 3);
    // the viewer's own Opacity for the cells, at 50%: Filled at 100% is a white sheet at this zoom
    h.iv.setCellDisplayOpacity?.(0.5);
    window.__plexora.viewerControls?.paintLayerOpacity?.();
  },
  stepCards: [[0, 2.4, "Part 2", "See your cells"]],
  hud: hud([[2.6, 5, "Segmentation mask"]], 16.4),
  screenPoses: { LOW: [700, 640, 1.25] },
  screenCam: [[0, "F"], [2.4, "F"], [3.3, "LOW"]],
  imagePoses: { wide: [1033, 1033, 3150], cells: [1235, 858, 640] },
  imageCam: [[0, "wide"], [2.4, "wide"], [3.9, "cells"]],
  voice: [[2.8, "v14"], [8.8, "v15"], [12.6, "v16"]],
  cues: [
    [2.6, { do: "cursor", show: true }],
    [3.4, { do: "ring", sel: "#cell_display_control", dur: 1.8 }],
    ...PV.tap(4.4, "#cell_mode_outlines", { move: 0.9 }),
    ...PV.tap(8.7, "#cell_mode_filled", { move: 0.6 }),
    ...PV.tap(10.2, "#cell_mode_none", { move: 0.5 }),
    ...PV.tap(11.4, "#cell_mode_outlines", { move: 0.4, ring: false }),
    [13.6, { do: "key", key: "t" }],
    [14.6, { do: "key", key: "t" }],
  ],
});
