// Left against right: eight against five, and the line crosses zero. Narration g05. State K5
TOOL = COMP;
PV.story({
  duration: 14.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 14.8, { from: -1 }),
  screenPoses: { RES: [950, 360, 1.5], TOP: [950, 270, 1.6] },
  screenCam: [[0, "RES"], [6.6, "RES"], [7.8, "TOP"], [14.8, "TOP"]],
  voice: [[0.5, "g05"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(COMP)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [4.6, { do: "ring", sel: UI.text(COMP, /^PD-1 toward PD-L1: mean score/), dur: 2.8, focus: false }],
    [8.2, { do: "ring", sel: UI.data("zero", -0.004, 0.004, -0.4, 0.4), dur: 1.5, focus: false }], [9.8, { do: "ring", sel: UI.pcol, dur: 2.2, focus: false }],
  ],
});
