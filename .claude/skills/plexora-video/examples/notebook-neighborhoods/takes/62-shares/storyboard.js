// Two groups: Differences, then Samples for the T cell area. None passes. Narration g02. State N4
TOOL = COMP;
PV.story({
  duration: 23.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 23.2, { from: -1 }),
  screenPoses: { RES: [950, 350, 1.6], ALL: [1178, 430, 1.3], DOT: [945, 390, 1.65] },
  screenCam: [[0, "RES"], [8.0, "RES"], [9.2, "ALL"], [13.4, "ALL"], [14.4, "DOT"], [23.2, "DOT"]],
  voice: [[0.5, "g02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1525, 900], dur: 0.05 }], sidebar,
    [1.2, { do: "ring", sel: UI.names, dur: 3.2, focus: false }], [5.0, { do: "ring", sel: UI.zone("right", 0.525, 0, 1, 1), dur: 3.4, focus: false }],
    ...PV.tap(8.8, UI.view("Samples"), { move: 1.0 }),
    [10.4, { do: "wait", until: () => drawn(/in each patient/)() && !!UI.side("Neighborhood")(), label: "Samples", max: 60 }],
    ...PV.tap(10.7, UI.side("Neighborhood"), { move: 0.6 }), ...PV.tap(12.0, UI.opt("T cell area"), { move: 0.5, ring: false }),
    [13.1, { do: "wait", until: drawn(/Share of T cell area/), label: "T cell area", max: 60 }],
    [13.2, { do: "move", to: [1525, 940], dur: 0.9 }],
  ],
});
