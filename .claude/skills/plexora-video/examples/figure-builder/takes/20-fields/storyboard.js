// Chapter 1, on: into the tumour edge; C, a smaller frame drawn round it, S. Then C again
// and the same frame carried into the stroma beside it, S: two fields of the same size.
// Narration c01-c02.
PV.story({
  duration: 15.0, hd: true,
  async setup(h) { await UI.channels(h, LOOK, 2); },
  hud: hud(LABEL, N, [[0.4, 1, "Capture"]], 15.0),
  screenPoses: { IMG: [1000, 580, 1.15], DOCK: [1660, 260, 2.0] },
  screenCam: [[0, "F"], [2.6, "F"], [3.3, "IMG"], [12.3, "IMG"], [13.0, "DOCK"], [14.4, "DOCK"], [15.0, "DOCK"]],
  imagePoses: { whole: [1033, 1033, 3110], fields: [1580, 1260, 2150] },
  imageCam: [[0, "whole"], [0.8, "whole"], [2.6, "fields"]],
  voice: [[0.5, "c01"], [7.0, "c02"]],
  cues: [
    [0, { do: "cursor", show: true }],
    [0.6, { do: "move", to: [1300, 640], dur: 1.0 }],
    key(3.4, "c"),
    ...drag(4.0, corner(FIELDS.edge, 0, 0), corner(FIELDS.edge, 1, 1), { move: 0.8, carry: 1.2 }),
    key(7.1, "s"),
    key(8.6, "c"),
    ...drag(9.0, corner(FIELDS.edge, 0.5, 0.5), corner(FIELDS.stroma, 0.5, 0.5), { move: 0.7, carry: 1.3 }),
    key(11.8, "s"),
    [12.4, { do: "move", to: [1500, 760], dur: 0.8 }],
  ],
});
