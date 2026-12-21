// Chapter 2: what to colour by. The Overlay column list, scrolled to spatialDomains;
// then Z twice steps back through leiden to phenotype. Narration c01-c02.
PV.story({
  duration: 13.5, hd: true,
  async setup(h) { await UI.channels(h, [HOECHST], 0); },
  hud: hud(LABEL, N, [[0.4, 2, "Choose a column"]], 13.5),
  screenPoses: { PANEL: [300, 520, 1.75], FOOT: [300, 760, 1.75] },
  screenCam: [[0, "F"], [0.3, "F"], [1.0, "PANEL"], [4.6, "PANEL"], [5.4, "F"], [6.6, "F"], [7.4, "FOOT"],
              [11.6, "FOOT"], [12.4, "F"], [13.5, "F"]],
  imagePoses: { whole: [1033, 1033, 3110] },
  imageCam: [[0, "whole"]],
  voice: [[0.4, "c01"], [6.8, "c02"]],
  captions: [[7.4, 11.0, "Z  previous   ·   X  next"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(1.0, UI.column, { move: 0.9 }),
    [2.9, { do: "call", fn: () => UI.reveal("spatialDomains") }],
    ...PV.tap(3.6, UI.option("spatialDomains"), { move: 0.6 }),
    [4.8, { do: "move", to: [1780, 900], dur: 0.9 }],
    [7.6, { do: "ring", sel: UI.footer, dur: 3.6 }],
    [7.8, { do: "move", to: off(UI.footer, -60, 0), dur: 0.9 }],
    [8.9, { do: "key", key: "z" }],
    [10.2, { do: "key", key: "z" }],
  ],
});
