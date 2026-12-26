// A line for each group: a look, no test. Narration g01. State G1, the line opened off film
const ready = show("Against distance", "PD-L1", "Macrophage", /against distance/);
PV.story({
  duration: 13.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 13.4),
  screenPoses: { SIDE: [1130, 420, 1.3], MENU: [1205, 610, 1.35], RES: [950, 400, 1.5] },
  screenCam: [[0, "SIDE"], [2.0, "SIDE"], [3.2, "MENU"], [6.4, "MENU"], [7.5, "RES"], [13.4, "RES"]],
  voice: [[0.5, "g01"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(TOOL), 110)]]),
  cues: [
    [0.02, { do: "wait", until: ready, label: "the line", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 940], dur: 0.05 }],
    ...PV.tap(3.6, UI.side("Group images by"), { move: 0.9 }), ...PV.tap(5.0, UI.opt("MMR"), { move: 0.6, ring: false }),
    [6.0, { do: "wait", until: drawn(/by MMR/), label: "grouped", max: 90 }], [6.2, { do: "move", to: [1240, 940], dur: 0.8 }],
  ],
});
