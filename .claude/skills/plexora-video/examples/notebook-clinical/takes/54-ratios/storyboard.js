// Hazard ratios: the actual amounts; CD8 T cells 0.42, and a p that just misses. Narration f05 f06. State P3
TOOL = SURV;
PV.story({
  duration: 31.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 31.8, { from: -1 }),
  screenPoses: { RES: [950, 360, 1.5], SIDE: [1205, 380, 1.4], RAT: [950, 340, 1.6], TOP: [930, 270, 1.8] },
  screenCam: [[0, "RES"], [2.4, "RES"], [3.4, "SIDE"], [5.0, "SIDE"], [6.0, "RAT"], [10.2, "RAT"], [11.4, "TOP"], [31.8, "TOP"]],
  voice: [[0.5, "f05"], [18.7, "f06"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(SURV), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 860], dur: 0.05 }],
    ...PV.tap(3.0, UI.view("Hazard ratios"), { move: 1.0 }),
    [4.6, { do: "wait", until: drawn(/Hazard ratio of each/), label: "Hazard ratios", max: 60 }],
    [5.4, { do: "move", to: [1240, 860], dur: 1.0 }],
    [7.6, { do: "ring", sel: UI.zone("less", 0, -0.02, 0.56, 1.02), dur: 2.4, focus: false }],
    [10.4, { do: "ring", sel: UI.line(SURV, "CD8 T cell"), dur: 7.6, focus: false }],
    [19.0, { do: "ring", sel: UI.pcol, dur: 1.8, focus: false }],
    [21.0, { do: "ring", sel: UI.line(SURV, "CD8 T cell"), dur: 5.0, focus: false }],
  ],
});
