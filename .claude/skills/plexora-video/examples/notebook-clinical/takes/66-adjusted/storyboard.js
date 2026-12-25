// Adjusted: CD8 T cells still point the same way, less surely. Narration g05 g06. State P5
TOOL = SURV;
PV.story({
  duration: 24.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 24.6, { from: -1 }),
  screenPoses: { RES: [950, 360, 1.5], TOP: [930, 280, 1.8] },
  screenCam: [[0, "RES"], [0.6, "RES"], [1.8, "TOP"], [14.0, "TOP"], [15.4, "RES"], [24.6, "RES"]],
  voice: [[0.6, "g05"], [14.4, "g06"]],
  captions: [[4.6, 9.2, "Before: 0.42, p 0.052"], [18.6, 23.8, "About 10 events for each"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(SURV), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 860], dur: 0.05 }],
    [0.9, { do: "ring", sel: UI.line(SURV, "CD8 T cell"), dur: 9.6, focus: false }],
  ],
});
