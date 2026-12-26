// Three groups: By group, then which ones differ. Narration g07. State J4
TOOL = COMP;
PV.story({
  duration: 16.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 16.6, { from: -1 }),
  screenPoses: { RES: [950, 400, 1.45], SIDE: [1130, 420, 1.3] },
  screenCam: [[0, "RES"], [8.0, "RES"], [9.2, "SIDE"], [16.6, "SIDE"]],
  voice: [[0.5, "g07"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 900], dur: 0.05 }],
    [6.6, { do: "ring", sel: UI.pcol, dur: 2.2, focus: false }],
    ...PV.tap(8.8, UI.view("Pairs of\\s*groups"), { move: 1.0 }),
    [11.0, { do: "move", to: [1520, 900], dur: 0.9 }],
  ],
});
