// Leave one out: a bar that crosses the middle. Narration h02. State J2
TOOL = COMP;
PV.story({
  duration: 16.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(7, 16.2, { from: -1 }),
  screenPoses: { SIDE: [1130, 420, 1.3], RES: [950, 400, 1.5] },
  screenCam: [[0, "SIDE"], [4.6, "SIDE"], [5.8, "RES"], [16.2, "RES"]],
  voice: [[0.5, "h02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.view("Volcano")(), label: "the sidebar", max: 60 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 860], dur: 0.05 }],
    ...PV.tap(2.0, UI.view("Leave one\\s*out"), { move: 1.0 }),
    [4.0, { do: "wait", until: drawn(/Without (any )?one patient/), label: "Leave one out", max: 90 }],
    [4.2, { do: "move", to: [1520, 900], dur: 0.9 }],
  ],
});
