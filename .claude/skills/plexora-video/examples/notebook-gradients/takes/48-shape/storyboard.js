// The third trap: up, then down, and a trend near zero. Narration e06. State G1, the line opened off film
const ready = show("Against distance", "PD-L1", "CD8 T cell", /against distance/);
PV.story({
  duration: 14.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 14.8, { from: -1 }),
  screenPoses: { RES: [950, 400, 1.5], NEAR: [900, 398, 1.85] },
  screenCam: [[0, "RES"], [4.6, "RES"], [5.8, "NEAR"], [14.8, "NEAR"]],
  voice: [[0.5, "e06"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(TOOL), 110)]]),
  cues: [
    [0.02, { do: "wait", until: ready, label: "the line", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 940], dur: 0.05 }],
    [5.4, { do: "ring", sel: UI.curve("mid", "Median"), dur: 5.0, focus: false }],
  ],
});
