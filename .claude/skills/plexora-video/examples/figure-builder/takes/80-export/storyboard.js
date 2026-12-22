// Chapter 4: export. P previews the page as it exports, Esc goes back; Export, PDF at
// 300 DPI with a provenance page (the defaults), Export: the panels are rendered again
// from the image, and Download appears. Narration h01-h03.
PV.story({
  duration: 17.0, hd: false,
  hud: hud(LABEL, N, [[0.4, 6, "Export"]], 17.0),
  screenPoses: { TOP: [1640, 200, 2.0], DLG: [960, 600, 1.6] },
  screenCam: [[0, "F"], [5.0, "F"], [5.6, "TOP"], [6.6, "TOP"], [7.3, "DLG"], [16.2, "DLG"], [17.0, "DLG"]],
  voice: [[0.5, "h01"], [5.4, "h02"], [11.2, "h03"]],
  cues: [
    [0, { do: "cursor", show: true }],
    [0.2, { do: "move", to: [1450, 980], dur: 0.6 }],
    [0.5, { do: "key", key: "Escape" }],
    key(1.0, "p"),
    key(4.0, "Escape", "Esc"),
    ...PV.tap(5.4, UI.exportOpen, { move: 0.9 }),
    [7.6, { do: "ring", sel: UI.exportFormat, dur: 1.6 }],
    [8.6, { do: "ring", sel: UI.exportDpi, dur: 1.6 }],
    ...PV.tap(9.6, UI.exportStart, { move: 0.8 }),
    [13.0, { do: "ring", sel: UI.download, dur: 2.6 }],
    [13.2, { do: "move", to: off(UI.download, 0, 46), dur: 0.9 }],
  ],
});
