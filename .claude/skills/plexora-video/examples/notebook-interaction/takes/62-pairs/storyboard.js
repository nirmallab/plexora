// Sixty-six pairs, none of which passes. Narration g02 g03. State J2
TOOL = COMP;
PV.story({
  duration: 22.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 22.8, { from: -1 }),
  screenPoses: { RES: [950, 400, 1.45], P: [980, 360, 1.6] },
  screenCam: [[0, "RES"], [8.6, "RES"], [9.8, "P"], [22.8, "P"]],
  voice: [[0.5, "g02"], [11.2, "g03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 900], dur: 0.05 }],
    [0.9, { do: "ring", sel: UI.names, dur: 1.4, focus: false }], [2.6, { do: "ring", sel: UI.zone("right", 0.5, 0, 1, 1), dur: 3.0, focus: false }],
    [6.2, { do: "ring", sel: UI.zone("left", 0, 0, 0.5, 1), dur: 1.8, focus: false }], [8.6, { do: "ring", sel: UI.pcol, dur: 4.4, focus: false }],
  ],
});
