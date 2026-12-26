// Three groups: By group, then which ones differ. Narration g08. State D4
TOOL = COMP;
PV.story({
  duration: 15.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 15.8, { from: -1 }),
  screenPoses: { RES: [950, 400, 1.45], SIDE: [1130, 420, 1.3] },
  screenCam: [[0, "RES"], [9.6, "RES"], [10.6, "SIDE"], [15.8, "SIDE"]],
  voice: [[0.5, "g08"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    sidebar_("Pairs of\\s*groups"), [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [6.9, { do: "ring", sel: UI.pcol, dur: 2.2, focus: false }],
    ...PV.tap(9.9, UI.view("Pairs of\\s*groups"), { move: 1.0 }),
    [11.8, { do: "move", to: [1520, 900], dur: 0.9 }],
  ],
});
