// Three groups: By group, one p a row, three pass. Narration g03 g04. State N5
TOOL = COMP;
PV.story({
  duration: 27.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 27.8, { from: -1 }),
  screenPoses: { RES: [950, 380, 1.5], MAP: [960, 400, 1.7], SIDE: [1178, 430, 1.3] },
  screenCam: [[0, "RES"], [6.4, "RES"], [7.6, "MAP"], [23.4, "MAP"], [24.6, "SIDE"], [27.8, "SIDE"]],
  voice: [[0.5, "g03"], [14.0, "g04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1525, 940], dur: 0.05 }], sidebar,
    [6.6, { do: "ring", sel: UI.xnames, dur: 3.6, focus: false }], [11.2, { do: "ring", sel: UI.pcol, dur: 2.6, focus: false }],
    [16.0, { do: "ring", sel: UI.line(COMP, "B cell area"), dur: 3.4, focus: false }], [16.9, { do: "ring", sel: UI.line(COMP, "T cell area"), dur: 2.5, focus: false }], [17.8, { do: "ring", sel: UI.line(COMP, "Tumor center"), dur: 1.7, focus: false }],
    [20.0, { do: "ring", sel: UI.pcol, dur: 3.4, focus: false }],
    ...PV.tap(25.2, UI.view("Samples"), { move: 1.0 }), [26.9, { do: "wait", until: drawn(/in each patient/), label: "Samples", max: 60 }],
  ],
});
