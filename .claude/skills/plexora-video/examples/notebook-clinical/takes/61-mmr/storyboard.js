// In those five it never came back. Narration g02. State P4
TOOL = SURV;
PV.story({
  duration: 7.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 7.0, { from: -1 }),
  screenPoses: { RES: [950, 360, 1.5], TOP: [930, 330, 1.65] },
  screenCam: [[0, "RES"], [7.0, "TOP"]],
  voice: [[0.6, "g02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(SURV), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 860], dur: 0.05 }],
    [1.4, { do: "ring", sel: UI.data("never", 0, 1800, 0.955, 1.045), dur: 4.4, focus: false }],
  ],
});
