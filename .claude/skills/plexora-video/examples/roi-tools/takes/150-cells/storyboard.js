// Part 2, chapter 5: label the cells. Map to cells -> the preview (how many cells fall in a
// region, the two columns) -> Write to file. Narration p01-p02.
PV.story({
  duration: 10.8, hd: true,
  async setup(h) { await UI.channels(h, [HOECHST, PANCK_G], 1); },
  hud: hud(P2, 5, [[0.4, 5, "Label the cells"]], 10.8),
  screenPoses: { PANEL: [200, 600, 1.9], DLG: [960, 540, 1.55] },
  screenCam: [[0, "F"], [0.3, "F"], [1.0, "PANEL"], [2.0, "PANEL"], [2.8, "DLG"], [9.8, "DLG"], [10.6, "F"]],
  imagePoses: { whole: [1033, 1033, 3110] },
  imageCam: [[0, "whole"]],
  voice: [[0.4, "p01"], [5.4, "p02"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(0.9, UI.mapCells, { move: 0.9 }),
    [3.4, { do: "ring", sel: "dialog[open]", dur: 2.6 }],
    ...PV.tap(6.6, UI.dialogBtn("Write to file"), { move: 0.9 }),
  ],
});
