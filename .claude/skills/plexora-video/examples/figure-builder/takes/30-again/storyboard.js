// Chapter 1, last: capture 2 clicked in the strip, the viewer goes back to it and the
// frame locks on (that click also arms capture mode, so Esc leaves it). Closer in, on the
// CD8 T cells at the edge; C opens a frame in the middle of the view, the size of the last
// one (560 px: the view is wide enough to hold it), and S takes it.
// Then Figure Canvas -> Create new figure, and the canvas opens with the four captures
// (chapter 2 starts).
// (Not Cell Explorer: the exporter re-renders image channels only, so a capture coloured
// by a tool would print without its colours.)
// Narration d01-d04.
PV.story({
  duration: 25.6, hd: true,
  async setup(h) {
    await UI.channels(h, LOOK, 2);
    window.PlexoraViewerScene.fitRegion(h.iv, { x: 1580 - 1075, y: 1260 - 717, width: 2150, height: 1433 }, { immediately: true });
  },
  hud: hud(LABEL, N, [[0.4, 1, "Capture"], [22.0, 2, "Arrange"]], 25.6),
  screenPoses: { DOCK: [1660, 300, 1.9], IMG: [1000, 580, 1.15] },
  screenCam: [[0, "F"], [0.4, "F"], [1.0, "DOCK"], [2.4, "DOCK"], [3.1, "F"], [7.8, "F"], [8.4, "IMG"],
              [15.2, "IMG"], [15.8, "F"], [16.9, "F"], [17.6, "DOCK"], [20.3, "DOCK"], [21.0, "F"], [25.6, "F"]],
  // free while the app flies back to capture 2 (it fits twice the region), then closer
  imagePoses: { back: [1740, 1100, 1675], close: [1800, 1190, 1150] },
  imageCam: [[0, "free"], [5.6, "back"], [7.6, "close"]],
  voice: [[0.5, "d01"], [5.8, "d02"], [14.2, "d03"], [16.8, "d04"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(0.8, UI.capture(2), { move: 1.0 }),
    key(4.6, "Escape", "esc"),
    [5.4, { do: "move", to: [1150, 640], dur: 0.9 }],
    key(9.6, "c"),
    [10.4, { do: "move", to: UI.at(1800, 1300), dur: 0.9 }],
    key(14.6, "s"),
    ...PV.tap(17.2, UI.canvasBtn, { move: 1.0 }),
    ...PV.tap(19.8, UI.createNew, { move: 0.8 }),
    [21.8, { do: "move", to: [960, 760], dur: 1.0 }],
  ],
});
