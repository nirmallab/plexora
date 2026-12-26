// Leave one out: nothing changes direction. Narration g07. State N5
TOOL = COMP;
PV.story({
  duration: 12.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 12.6, { from: -1 }),
  screenPoses: { SIDE: [1178, 430, 1.3], RES: [950, 340, 1.6] },
  screenCam: [[0, "SIDE"], [3.0, "SIDE"], [4.2, "RES"], [12.6, "RES"]],
  voice: [[0.6, "g07"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    sidebar, [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1525, 760], dur: 0.05 }],
    ...PV.tap(0.5, UI.view("Leave one\\s*out"), { move: 1.0 }),
    [2.4, { do: "wait", until: drawn(/Without (any )?one patient/), label: "Leave one out", max: 90 }],
    [2.6, { do: "move", to: [1525, 940], dur: 0.9 }],
    [6.0, { do: "ring", sel: UI.zone("zero", 0.505, 0, 0.565, 1), dur: 2.6, focus: false }],
  ],
});
