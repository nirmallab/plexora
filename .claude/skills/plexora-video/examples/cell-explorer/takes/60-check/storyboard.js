// Chapter 6: check a label against its marker. Only the CD8 T cells (white, from the last
// take), as outlines over the CD8a stain, in the field with the most of them; their row
// toggled off and on to compare. Narration g01-g02.
PV.story({
  duration: 13.5, hd: true,
  async setup(h) {
    await UI.channels(h, [HOECHST, CD8], 1);
    document.querySelector(UI.hideAll)?.click();
    UI.row("CD8 T cell")()?.click();
    await UI.mode0("outlines");
  },
  hud: hud(LABEL, N, [[0.4, 6, "Check a label"]], 13.5),
  screenPoses: { WIDE: [790, 545, 1.22] },
  screenCam: [[0, "WIDE"], [13.5, "WIDE"]],
  imagePoses: { whole: [1033, 1033, 3110], cd8: [1500, 1300, 640] },
  imageCam: [[0, "whole"], [0.8, "whole"], [2.8, "cd8"]],
  voice: [[0.4, "g01"], [7.4, "g02"]],
  cues: [
    [0, { do: "cursor", show: true }],
    [3.4, { do: "ring", sel: UI.row("CD8 T cell"), dur: 2.4 }],
    [3.5, { do: "move", to: off(UI.rowLabel("CD8 T cell"), 60, 0), dur: 0.9 }],
    ...PV.tap(8.6, UI.rowLabel("CD8 T cell"), { move: 0.2, ring: false }),
    ...PV.tap(10.2, UI.rowLabel("CD8 T cell"), { move: 0.2, ring: false }),
    [11.4, { do: "move", to: [1700, 900], dur: 1.0 }],
  ],
});
