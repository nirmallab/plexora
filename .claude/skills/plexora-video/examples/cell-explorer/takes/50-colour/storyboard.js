// Chapter 5: a category's colour. CD8 T cell's swatch -> White; a click beside it closes the picker.
// Narration f01.
PV.story({
  duration: 8.0, hd: true,
  async setup(h) { await UI.channels(h, [HOECHST], 0); },
  hud: hud(LABEL, N, [[0.4, 5, "Colours"]], 8.0),
  screenPoses: { PANEL: [300, 470, 1.9], WIDE: [790, 545, 1.22] },
  screenCam: [[0, "WIDE"], [0.5, "WIDE"], [1.2, "PANEL"], [4.4, "PANEL"], [5.3, "WIDE"], [8.0, "WIDE"]],
  imagePoses: { whole: [1033, 1033, 3110] },
  imageCam: [[0, "whole"]],
  voice: [[0.4, "f01"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(1.0, UI.swatch("CD8 T cell"), { move: 0.9 }),
    ...PV.tap(2.7, UI.swatchOption("White"), { move: 0.7 }),
    ...PV.tap(3.8, "#cell_explorer_toolbar .control-label", { move: 0.5, ring: false }),
    [4.4, { do: "move", to: [1500, 760], dur: 1.0 }],
  ],
});
