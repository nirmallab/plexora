// Step 1, continued: the start page (scimapStart.js). The path field, Browse and the
// File/Folder switch, the formats line, the two kinds of input (a caption), then Already in
// Plexora and Recent. Nothing is clicked. Narration b02-b06.
PV.story({
  duration: 32.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 32.0, 0.2),
  screenPoses: { CARD: [960, 600, 1.75], ALT: [960, 700, 1.75] },
  screenCam: [[0, "F"], [0.6, "F"], [1.4, "CARD"], [25.4, "CARD"], [26.2, "ALT"], [30.8, "ALT"], [31.6, "F"], [32.0, "F"]],
  voice: [[0.4, "b02"], [5.6, "b03"], [9.6, "b04"], [16.0, "b05"], [25.8, "b06"]],
  captions: [[16.4, 25.4, "CSV · TSV · Parquet: you sort the columns   ·   .h5ad · .zarr: the file says"]],
  cues: [
    [0.2, { do: "cursor", show: true }],
    [1.0, { do: "ring", sel: UI.startCard, dur: 1.6, focus: false }],
    [2.6, { do: "move", to: leftOf(UI.path, 120), dur: 0.9 }],
    [2.8, { do: "ring", sel: UI.field, dur: 2.2, focus: false }],
    [5.8, { do: "move", to: off(UI.browse, 0, 26), dur: 0.8 }],
    [6.0, { do: "ring", sel: UI.browse, dur: 1.6 }],
    [7.6, { do: "ring", sel: UI.kind, dur: 1.8 }],
    [9.8, { do: "move", to: off(UI.startCard, 400, 30), dur: 0.9 }],
    [10.2, { do: "ring", sel: UI.formats, dur: 4.6, focus: false }],
    [26.2, { do: "ring", sel: UI.alt, dur: 2.4, focus: false }],
    [26.0, { do: "move", to: off(UI.alt, 0, 30), dur: 0.9 }],
    [28.8, { do: "ring", sel: UI.recent, dur: 2.0, focus: false }],
  ],
});
