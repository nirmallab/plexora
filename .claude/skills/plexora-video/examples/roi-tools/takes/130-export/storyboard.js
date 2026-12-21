// Part 2, chapter 3: export. Export downloads <project>_rois.geojson. Narration n01.
PV.story({
  duration: 7.6, hd: true,
  async setup(h) { await UI.channels(h, [HOECHST, PANCK_G], 1); },
  hud: hud(P2, 5, [[0.4, 3, "Export"]], 7.6),
  screenPoses: { PANEL: [200, 600, 1.9] },
  screenCam: [[0, "F"], [0.3, "F"], [1.1, "PANEL"], [7.0, "PANEL"]],
  imagePoses: { whole: [1033, 1033, 3110] },
  imageCam: [[0, "whole"]],
  voice: [[0.4, "n01"]],
  captions: [[2.6, 6.8, "sample_01_rois.geojson"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(1.0, UI.exportBtn, { move: 0.9 }),
  ],
});
