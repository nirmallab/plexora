// Chapter 8: what is inside a region. Back to phenotype; Overlay ROI opens the ROI tool
// beside Cell Explorer (two regions, made before filming: regions.geojson); resting on
// Stroma 1, then Tumour 1, shows each one's cells by phenotype; Use as selection.
// Narration i01-i03.
PV.story({
  duration: 16.0, hd: true,
  async setup(h) { await UI.channels(h, [HOECHST], 0); UI.cex()?.select("phenotype"); },
  hud: hud(LABEL, N, [[0.4, 8, "Regions"]], 16.0),
  screenPoses: { PANEL: [300, 560, 1.6] },
  screenCam: [[0, "F"], [16.0, "F"]],
  imagePoses: { whole: [1033, 1033, 3110] },
  imageCam: [[0, "whole"]],
  voice: [[0.4, "i01"], [5.0, "i02"], [10.4, "i03"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(1.0, UI.openRoi, { move: 0.9 }),
    [5.2, { do: "move", to: UI.at(560, 1640), dur: 1.1 }],
    [7.6, { do: "move", to: UI.at(1620, 330), dur: 1.0 }],
    [9.8, { do: "move", to: UI.at(1640, 360), dur: 0.3 }],
    ...PV.tap(10.6, UI.useSelection, { move: 0.8 }),
    [12.4, { do: "move", to: [1700, 950], dur: 1.0 }],
  ],
});
