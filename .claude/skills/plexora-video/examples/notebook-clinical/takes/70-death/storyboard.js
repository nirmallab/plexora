// Time to death: nothing passes, and twelve deaths cannot say. Narration h01. State P6
TOOL = SURV;
PV.story({
  duration: 13.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 13.0),
  screenPoses: { RES: [950, 360, 1.5], SAY: [950, 400, 1.55] },
  screenCam: [[0, "RES"], [7.4, "RES"], [8.6, "SAY"], [13.0, "SAY"]],
  voice: [[0.6, "h01"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(SURV), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 860], dur: 0.05 }],
    [0.02, { do: "wait", until: drive(() => press(UI.view("Hazard ratios")()), drawn(/Hazard ratio of each/), () => true), label: "the hazard ratios", max: 60 }],
    [4.4, { do: "ring", sel: UI.pcol, dur: 3.0, focus: false }],
    [8.8, { do: "ring", sel: UI.text(SURV, /^A higher share of .*not a finding\.$/s), dur: 3.6, focus: false }],
  ],
});
